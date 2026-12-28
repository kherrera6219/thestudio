"""What a release tag may publish, in which order, and how the app can tell that it is genuine."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "scripts"
CONSOLE = ROOT / "apps" / "mission-control"
COMMIT = "c" * 40
OWN = (
    "orchestrator",
    "api-gateway",
    "protocol-bus-mcp",
    "dashboard",
    "render-worker",
    "mission-control",
)

sys.path.insert(0, str(SCRIPTS))
import check_windows_installer
import image_manifest
import publish_release
from release_plan import PlanError, plan


def _release(tag: str, *, draft: bool = False, number: int = 1) -> dict[str, Any]:
    return {"id": number, "tag_name": tag, "draft": draft, "prerelease": "-" in tag}


# ── What a tag may publish ────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("tag", "before", "prerelease", "newest"),
    [
        ("v2.4.0", [], False, True),
        ("v2.5.0", ["v2.4.0", "v2.5.0-rc.2"], False, True),
        ("v2.10.0", ["v2.9.0"], False, True),
        ("v2.4.1", ["v2.4.0", "v2.5.0"], False, False),
        ("v2.4.0-rc.1", [], True, False),
        ("v3.0.0-rc.1", ["v2.5.0"], True, False),
    ],
)
def test_a_candidate_or_a_repair_of_an_older_version_never_becomes_the_newest(
    tag, before, prerelease, newest
) -> None:
    decided = plan(tag, map(_release, before))
    assert (decided.prerelease, decided.newest) == (prerelease, newest)
    assert ("latest" in decided.image_tags) is newest


@pytest.mark.parametrize(
    ("tag", "before"),
    [
        ("v2.5.0", ["v2.5.0"]),
        ("v2.5.0-rc.1", ["v2.5.0"]),
        ("v2.5", []),
        ("v2.5.0-beta", []),
        ("v2.5.0-rc.0", []),
        ("2.5.0", []),
    ],
)
def test_a_tag_that_must_not_be_released_is_refused(tag, before) -> None:
    with pytest.raises(PlanError):
        plan(tag, map(_release, before))


def test_a_draft_is_not_a_release() -> None:
    assert plan("v2.5.0", [_release("v2.5.0", draft=True)]).newest


# ── The list of images ────────────────────────────────────────────────────


def _digests() -> dict[str, str]:
    return {name: f"sha256:{hashlib.sha256(name.encode()).hexdigest()}" for name in OWN}


def _manifest(version: str = "2.5.0") -> dict[str, Any]:
    return image_manifest.build(ROOT / "deploy", _digests(), version=version, commit=COMMIT)


def test_every_service_of_the_installed_app_has_an_exact_image() -> None:
    listed = {entry["service"]: entry for entry in _manifest()["images"]}
    compose = yaml.safe_load((ROOT / "deploy/docker-compose.yaml").read_text("utf-8"))
    # The optional ones too: the app downloads those only when they are switched on.
    assert set(listed) == set(compose["services"])
    assert {"postgres", "redis", *OWN} <= set(listed)
    assert all(re.fullmatch(r"sha256:[0-9a-f]{64}", entry["digest"]) for entry in listed.values())
    assert listed["dashboard"]["digest"] == _digests()["dashboard"]
    assert listed["postgres"]["digest"] in compose["services"]["postgres"]["image"]


def test_a_missing_or_unknown_image_stops_the_release() -> None:
    digests = _digests()
    del digests["dashboard"]
    for wrong in (digests, _digests() | {"dashboard": "latest"}, _digests() | {"extra": "x"}):
        with pytest.raises(image_manifest.ManifestError):
            image_manifest.build(ROOT / "deploy", wrong, version="2.5.0", commit=COMMIT)


# ── Publishing ────────────────────────────────────────────────────────────


class World:
    """GitHub and the registry, as far as publish_release.py sees them."""

    def __init__(self, folder: Path, releases: list[dict[str, Any]]) -> None:
        self.releases, self.calls, self.fail, self.moved = releases, [], "", False
        self.tags: dict[str, str] = {}
        self.manifest = folder / "image-manifest.json"
        self.folder = folder / "release"

    def files(self, version: str, *, notice: bool) -> None:
        self.manifest.write_text(json.dumps(_manifest(version)), encoding="utf-8")
        self.folder.mkdir()
        installer = self.folder / f"theStudio-Console-Setup-{version}.exe"
        installer.write_bytes(b"installer")
        digest = hashlib.sha256(b"installer").hexdigest()
        # As PowerShell writes it.
        (self.folder / f"{installer.name}.sha256").write_bytes(
            f"{digest}  {installer.name}\r\n".encode()
        )
        (self.folder / f"release-evidence-{version}.json").write_text("{}", encoding="utf-8")
        if notice:
            (self.folder / "update.json").write_text("{}", encoding="utf-8")

    def run(self, *command: str) -> str:
        line = " ".join(command)
        if self.fail and self.fail in line:
            self.fail = ""
            raise publish_release.PublishError("it broke")
        self.calls.append(line)
        match command:
            case ["gh", "api", "--paginate", *_]:
                return json.dumps([self.releases])
            case ["gh", "api", "--method", "DELETE", url]:
                self.releases = [r for r in self.releases if r["id"] != int(url.rsplit("/", 1)[1])]
            case ["gh", "release", "create", tag, *_]:
                self.releases = [*self.releases, _release(tag, draft=True, number=99)]
            case ["gh", "release", "edit", tag, *_]:
                self.releases = [r for r in self.releases if r["tag_name"] != tag] + [_release(tag)]
            case ["docker", "buildx", "imagetools", "create", "--tag", tag, exact]:
                self.tags[tag] = "sha256:other" if self.moved else exact.split("@")[1]
            case ["docker", "buildx", "imagetools", "inspect", tag, *_]:
                return self.tags[tag]
            case _:
                raise AssertionError(command)
        return ""

    def publish(self, tag: str) -> None:
        publish_release.publish(tag, repository="o/r", manifest=self.manifest, folder=self.folder)

    def names(self) -> set[str]:
        return {tag.rsplit(":", 1)[1] for tag in self.tags}


@pytest.fixture
def world(tmp_path, monkeypatch) -> World:
    world = World(tmp_path, [_release("v2.4.0")])
    monkeypatch.setattr(publish_release, "_run", world.run)
    return world


def test_a_release_becomes_visible_only_after_everything_else(world) -> None:
    world.files("2.5.0", notice=True)
    world.publish("v2.5.0")
    steps = [n for n, call in enumerate(world.calls) if call.startswith("gh release")]
    create, edit = (world.calls[n] for n in steps)
    assert "--draft " in create and "--prerelease=false" in create and "update.json" in create
    assert "release-evidence-2.5.0.json" in create
    assert "--draft=false" in edit and "--latest=true" in edit
    latest = [
        n for n, call in enumerate(world.calls) if "create --tag" in call and ":latest " in call
    ]
    versions = [
        n for n, call in enumerate(world.calls) if "create --tag" in call and ":v2.5.0 " in call
    ]
    assert len(latest) == len(versions) == len(OWN)
    assert steps[0] < min(versions) and max(versions) < steps[1] < min(latest)


def test_a_candidate_leaves_the_stable_version_alone(world) -> None:
    world.files("2.5.0-rc.1", notice=False)
    world.publish("v2.5.0-rc.1")
    assert world.names() == {"v2.5.0-rc.1"}
    edit = world.calls[-1]
    assert "--prerelease=true" in edit and "--latest=false" in edit
    # The notice would offer it to everyone.
    (world.folder / "update.json").write_text("{}", encoding="utf-8")
    world.releases = [_release("v2.4.0")]
    with pytest.raises(publish_release.PublishError, match="expected"):
        world.publish("v2.5.0-rc.1")


@pytest.mark.parametrize("change", ["installer", "notice", "images"])
def test_nothing_is_published_when_a_file_is_not_the_tested_one(world, change) -> None:
    world.files("2.5.0", notice=change != "notice")
    if change == "installer":
        (world.folder / "theStudio-Console-Setup-2.5.0.exe").write_bytes(b"other")
    if change == "images":
        world.manifest.write_text(json.dumps(_manifest("2.4.9")), encoding="utf-8")
    with pytest.raises(publish_release.PublishError):
        world.publish("v2.5.0")
    assert len(world.calls) == 1 and world.tags == {}


def test_an_image_that_changes_on_the_way_stops_the_release(world) -> None:
    world.files("2.5.0", notice=True)
    world.moved = True
    with pytest.raises(publish_release.PublishError, match="not the tested"):
        world.publish("v2.5.0")
    assert not any("release edit" in call for call in world.calls)


@pytest.mark.parametrize("moment", ["dashboard:v2.5.0", "release edit", "dashboard:latest"])
def test_a_run_that_stopped_can_be_started_again(world, moment) -> None:
    world.files("2.5.0", notice=True)
    world.fail = moment
    with pytest.raises(publish_release.PublishError):
        world.publish("v2.5.0")
    world.publish("v2.5.0")
    assert [r["draft"] for r in world.releases if r["tag_name"] == "v2.5.0"] == [False]
    assert sum(tag.endswith(":latest") for tag in world.tags) == len(OWN)


# ── The update notice ─────────────────────────────────────────────────────

SIGN = """
import {{ generateKeyPairSync }} from 'node:crypto';
import {{ notice }} from {script};
import {{ readNotice }} from {feed};
const key = generateKeyPairSync('ed25519').privateKey;
const secret = key.export({{ format: 'pem', type: 'pkcs8' }});
const raw = Buffer.from(key.export({{ format: 'jwk' }}).x, 'base64url').toString('base64');
const [version, installer] = {arguments};
const out = {{}};
const say = (name, make) => {{ try {{ out[name] = make(); }} catch (error) {{ out[name] = error.message; }} }};
const make = (more) => JSON.stringify(notice({{ version, installer, secret, keys: [raw], ...more }}));
say('signed', () => readNotice(make({{}}), [raw]));
say('unsigned', () => readNotice(make({{ secret: '', keys: [] }}), []).proven);
say('noKey', () => make({{ secret: '' }}));
say('wrongKey', () => make({{ keys: ['x'] }}));
say('candidate', () => make({{ version: '2.5.0-rc.1' }}));
console.log(JSON.stringify(out));
"""


def test_the_app_believes_what_the_release_signs(tmp_path) -> None:
    esbuild = CONSOLE / "node_modules" / "esbuild" / "lib" / "main.js"
    if shutil.which("node") is None or not esbuild.is_file():
        pytest.skip("the console's packages are not installed (npm ci in apps/mission-control)")
    installer = tmp_path / "theStudio-Console-Setup-2.5.0.exe"
    installer.write_bytes(b"installer")
    entry, out = tmp_path / "entry.mjs", tmp_path / "out.mjs"
    entry.write_text(
        SIGN.format(
            script=json.dumps(str(SCRIPTS / "update_feed.mjs")),
            feed=json.dumps(str(CONSOLE / "electron" / "update-feed.ts")),
            arguments=json.dumps(["2.5.0", str(installer)]),
        ),
        encoding="utf-8",
    )
    build = (
        f"require({json.dumps(str(esbuild))}).buildSync({{entryPoints: [{json.dumps(str(entry))}], "
        f"outfile: {json.dumps(str(out))}, bundle: true, platform: 'node', format: 'esm'}})"
    )
    subprocess.run(["node", "-e", build], check=True, capture_output=True)
    # Imported, because a script that is started itself reads its arguments.
    start = f"import({json.dumps(out.as_uri())})"
    said = json.loads(
        subprocess.run(["node", "-e", start], check=True, capture_output=True, text=True).stdout
    )
    assert said["signed"]["proven"] is True
    assert said["signed"]["notice"]["sha256"] == hashlib.sha256(b"installer").hexdigest()
    assert said["unsigned"] is False
    assert "UPDATE_SIGNING_KEY is not set" in said["noKey"]
    assert "does not belong" in said["wrongKey"]
    assert "not a finished version" in said["candidate"]


def test_the_owner_makes_the_key_once_and_only_the_public_half_is_in_the_code(tmp_path) -> None:
    if shutil.which("node") is None:
        pytest.skip("Node.js is not installed")
    script = tmp_path / "scripts" / "update_feed.mjs"
    keys = tmp_path / "apps/mission-control/electron/update-keys.json"
    for file in (script, keys):
        file.parent.mkdir(parents=True)
    shutil.copy(SCRIPTS / "update_feed.mjs", script)
    keys.write_text('{"keys": []}', encoding="utf-8")
    secret = tmp_path / "update-key.pem"

    def make() -> int:
        command = ["node", str(script), "new-key", str(secret)]
        return subprocess.run(command, capture_output=True, check=False).returncode

    assert make() == 0
    first = secret.read_text("utf-8")
    [public] = json.loads(keys.read_text("utf-8"))["keys"]
    assert len(public) == 44 and public not in first
    if os.name == "posix":
        assert secret.stat().st_mode & 0o077 == 0
    # A second run never writes over a key that apps rely on.
    assert make() == 1 and secret.read_text("utf-8") == first


# ── The workflow ──────────────────────────────────────────────────────────


def _jobs() -> dict[str, Any]:
    return yaml.safe_load((ROOT / ".github/workflows/release.yml").read_text("utf-8"))["jobs"]


def test_publishing_comes_last_and_after_the_installer_was_tested() -> None:
    jobs = _jobs()
    needs = {
        name: {job["needs"]} if isinstance(job.get("needs"), str) else set(job.get("needs", []))
        for name, job in jobs.items()
    }
    before, new = set(), {"publish"}
    while new:
        before |= new
        new = {needed for name in new for needed in needs[name]} - before
    assert before == set(jobs)
    assert not any("publish" in needed for needed in needs.values())
    assert jobs["installer-test"]["uses"].endswith("/windows-installer.yml")
    assert needs["installer-test"] == {"installer"} and needs["installer"] == {"manifest"}
    last = jobs["publish"]["steps"][-1]
    assert "publish_release.py" in last["run"]
    # Nobody else may write a release, give an image a name or make it "latest".
    for name, job in jobs.items():
        text = yaml.safe_dump(job)
        if name != "publish":
            assert "contents: write" not in text, name
            assert "publish_release" not in text and "UPDATE_SIGNING_KEY" not in text, name
            assert "action-gh-release" not in text, name
    [push] = [s["with"] for s in jobs["images"]["steps"] if "outputs" in (s.get("with") or {})]
    assert "push-by-digest=true" in push["outputs"] and "tags" not in push
    notice = next(s for s in jobs["publish"]["steps"] if "update_feed.mjs" in s.get("run", ""))
    assert notice["if"].endswith("newest == 'true'")


def test_the_windows_check_runs_by_hand_and_in_every_release() -> None:
    path = ROOT / ".github/workflows/windows-installer.yml"
    workflow = yaml.safe_load(path.read_text("utf-8"))
    # YAML reads the word "on" as true.
    assert {"workflow_dispatch", "workflow_call"} == set(workflow[True])
    assert "windows" in workflow["jobs"]["check"]["runs-on"]
    last = workflow["jobs"]["check"]["steps"][-1]["run"]
    assert "scripts/check_windows_installer.py" in last and "--previous" in last


def test_the_windows_check_never_touches_a_pc_that_has_the_studio(tmp_path, monkeypatch) -> None:
    for name in ("USERPROFILE", "APPDATA", "LOCALAPPDATA"):
        monkeypatch.setenv(name, str(tmp_path / name))
    pc = check_windows_installer.Pc()
    ran: list[str] = []

    def run(*command: str) -> subprocess.CompletedProcess[str]:
        ran.append(command[0])
        return subprocess.CompletedProcess(command, 1, stdout="", stderr="")

    monkeypatch.setattr(pc, "run", run)
    pc.data.mkdir(parents=True)
    setup = tmp_path / "theStudio-Console-Setup-2.5.0.exe"
    with pytest.raises(check_windows_installer.CheckError, match="does not run here"):
        check_windows_installer.check(pc, setup, setup, None, starts=False)
    assert set(ran) <= {"reg"}
