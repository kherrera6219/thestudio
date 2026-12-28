"""One production as a zip: what is in it, and that it is made while it is sent."""

from __future__ import annotations

import csv
import dataclasses
import hashlib
import importlib
import io
import json
import sys
import tracemalloc
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests" / "services"))

from test_studio_productions import _make, _plan, client, db, pg_dsn  # noqa: F401

export = importlib.import_module("orchestrator.studio_export")
main = importlib.import_module("orchestrator.main")
object_store = importlib.import_module("orchestrator.object_store")
sp = importlib.import_module("orchestrator.storage_productions")
storage_assets = importlib.import_module("orchestrator.storage_assets")
storage_shots = importlib.import_module("orchestrator.storage_shots")
spend = importlib.import_module("orchestrator.storage_spend")

SETTINGS = SimpleNamespace(object_storage_enabled=True)


@pytest.fixture
def store(monkeypatch):
    kept: dict[str, bytes] = {}

    def open_object(_s, key, byte_range=None, *, chunk_bytes=1 << 20):
        if key not in kept:
            return None
        body = kept[key][int(byte_range[6:-1]) if byte_range else 0 :]
        chunks = (body[n : n + chunk_bytes] for n in range(0, len(body), chunk_bytes))
        return object_store.OpenObject(chunks, len(body), None)

    monkeypatch.setattr(object_store, "open_object", open_object)
    monkeypatch.setattr(object_store, "object_storage_ready", lambda _s: True)
    return kept


def _film(store, title: str = "Paper Boat") -> str:
    pid = _make(None, title=title)["production_id"]
    storage_shots.replace_shot_plan(None, pid, _plan())
    sp.lock_production_brief(None, pid, cost_estimate_usd=16, cost_cap_usd=25)

    def put(name: str, body: bytes, **record) -> None:
        key = f"productions/{pid}/{name}"
        store[key] = body
        storage_assets.record_asset(None, pid, uri=f"s3://studio/{key}", **record)

    put("master/old.mp4", b"first cut", kind="master", role="youtube", mime_type="video/mp4")
    store[f"productions/{pid}/provenance/m.json"] = b'{"made": "by AI"}'
    provenance = {"manifest_uri": f"s3://studio/productions/{pid}/provenance/m.json"}
    put(
        "master/new.mp4",
        b"film " * 1000,
        kind="master",
        role="youtube",
        mime_type="video/mp4",
        metadata={"provenance": provenance},
    )
    put("master/tall.mp4", b"tall", kind="master", role="tiktok", mime_type="video/mp4")
    put("caption/a.srt", b"1\n", kind="caption", role="youtube", mime_type="application/x-subrip")
    put("image/t.png", b"thumb", kind="image", role="thumbnail", mime_type="image/png")
    put("image/r.png", b"not exported", kind="image", role="character_ref")
    paid = spend.reserve(None, pid, 3.0, purpose="=cmd")
    spend.settle_without_asset(None, pid, paid["reservation_id"], 2.5, note="lost")
    return pid


def _open(pid: str) -> tuple[zipfile.ZipFile, str]:
    made = export.prepare(SETTINGS, pid)
    archive = zipfile.ZipFile(io.BytesIO(b"".join(export.write_zip(SETTINGS, made))))
    assert archive.testzip() is None
    return archive, f"{made.folder}/"


def test_the_zip_holds_the_film_and_its_papers(db, store) -> None:
    pid = _film(store)
    archive, top = _open(pid)
    assert {name.removeprefix(top) for name in archive.namelist()} == {
        "Film/youtube.mp4",
        "Film/tiktok.mp4",
        "Provenance/youtube.json",
        "Captions/youtube.srt",
        "Thumbnail.png",
        "Brief.json",
        "Script and shots.txt",
        "Script and shots.json",
        "Creative record.txt",
        "Costs.csv",
        "Activity log.json",
        "Checksums.sha256",
        "Read me.txt",
    }
    assert archive.read(f"{top}Film/youtube.mp4") == b"film " * 1000  # the newest cut
    assert b"Pip drifts past lamps" in archive.read(f"{top}Script and shots.txt")
    costs = list(csv.DictReader(io.StringIO(archive.read(f"{top}Costs.csv").decode())))
    assert [row["charged_usd"] for row in costs] == ["2.5"]
    assert costs[0]["for"].startswith("'=")  # not a formula in a spreadsheet
    log = json.loads(archive.read(f"{top}Activity log.json"))
    assert "brief_locked" in {entry["action"] for entry in log}

    # Every other file is in the checksum list, and in the readable one.
    readme = archive.read(f"{top}Read me.txt").decode()
    sums = dict(
        reversed(line.split("  ", 1))
        for line in archive.read(f"{top}Checksums.sha256").decode().splitlines()
    )
    assert len(sums) == 11
    for name, digest in sums.items():
        assert hashlib.sha256(archive.read(top + name)).hexdigest() == digest
        assert digest in readme and name in readme
    assert "$2.50 of a $25.00 cap" in readme


def test_a_file_that_is_gone_is_named_and_the_rest_exported(db, store) -> None:
    pid = _film(store)
    del store[f"productions/{pid}/master/tall.mp4"]
    archive, top = _open(pid)
    assert f"{top}Film/tiktok.mp4" not in archive.namelist()
    readme = archive.read(f"{top}Read me.txt").decode()
    assert "NOT IN THIS EXPORT" in readme and "Film/tiktok.mp4" in readme


def test_a_broken_connection_is_taken_up_again(db, store, monkeypatch) -> None:
    pid = _film(store)
    whole, asked = object_store.open_object, []

    def breaks(settings, key, byte_range=None, **kwargs):
        opened = whole(settings, key, byte_range, **{**kwargs, "chunk_bytes": 1000})
        if not key.endswith("new.mp4"):
            return opened
        asked.append(byte_range)

        def some():
            yield next(opened.chunks)
            if len(asked) < 4:
                raise ConnectionError("cut off")
            yield from opened.chunks

        return dataclasses.replace(opened, chunks=some())

    monkeypatch.setattr(object_store, "open_object", breaks)
    archive, top = _open(pid)
    assert archive.read(f"{top}Film/youtube.mp4") == b"film " * 1000
    assert asked == [None, "bytes=1000-", "bytes=2000-", "bytes=3000-"]


def test_a_file_that_cannot_be_read_ends_the_export(db, store, monkeypatch) -> None:
    """The browser then says that the download failed, instead of keeping half a zip."""
    pid = _film(store)

    def broken():
        raise ConnectionError("down")
        yield b""

    monkeypatch.setattr(
        object_store,
        "open_object",
        lambda *_a, **_k: object_store.OpenObject(broken(), 10, None),
    )
    with pytest.raises(ConnectionError):
        _open(pid)


def test_a_large_film_is_never_held_in_memory(monkeypatch) -> None:
    block, blocks = b"\0" * (1 << 20), 400
    monkeypatch.setattr(
        object_store,
        "open_object",
        lambda *_a, **_k: object_store.OpenObject(
            (block for _ in range(blocks)), blocks * len(block), None
        ),
    )
    made = export.Export("Long", media=[export.Media("Film/a.mp4", "s3://studio/a", "cut")])
    tracemalloc.start()
    try:
        sent = sum(len(piece) for piece in export.write_zip(SETTINGS, made))
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert sent > blocks * len(block) and peak < 12 * len(block)


@pytest.mark.parametrize(
    ("title", "name"),
    [
        ('A "Boat": <1/2>?', "A Boat 1 2"),
        ("../../etc", "etc"),
        ("nul", "_nul"),
        ("???", "production"),
        ("Zürich 東京.", "Zürich 東京"),
        ("x" * 300, "x" * 100),
    ],
)
def test_the_folder_name_works_on_every_system(title, name) -> None:
    assert export.safe_name(title) == name


def test_the_download_has_a_name(db, client, store, monkeypatch) -> None:
    settings = dataclasses.replace(main.SETTINGS, object_storage_enabled=True)
    monkeypatch.setitem(main.app.state._state, "settings", settings)
    pid = _film(store, "Zürich")
    answer = client.get(f"/internal/productions/{pid}/export")
    assert answer.status_code == 200 and answer.headers["content-type"] == "application/zip"
    assert answer.headers["content-disposition"] == (
        "attachment; filename=\"Zrich.zip\"; filename*=UTF-8''Z%C3%BCrich.zip"
    )
    assert zipfile.ZipFile(io.BytesIO(answer.content)).testzip() is None
    monkeypatch.setattr(object_store, "object_storage_ready", lambda _s: False)
    assert client.get(f"/internal/productions/{pid}/export").status_code == 503
