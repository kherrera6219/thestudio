"""storage_assets.py: the media files of a production, as rows."""

from __future__ import annotations

import json
from typing import Any

from . import sample_mode, storage_paging, storage_rows, studio_files
from .settings import Settings
from .storage_core import get_connection
from .studio import production_records as pr
from .studio.shots import slug


def record_asset(
    settings: Settings,
    production_id: str,
    *,
    kind: str,
    uri: str,
    role: str = "clip",
    shot_plan_id: str | None = None,
    content_digest: str | None = None,
    mime_type: str | None = None,
    duration_s: float | None = None,
    width: int | None = None,
    height: int | None = None,
    provider: str | None = None,
    model: str | None = None,
    cost_usd: float | None = None,
    metadata: dict[str, Any] | None = None,
    reservation_id: str | None = None,
) -> dict[str, Any]:
    """Record an asset and charge its cost against the production's cap.

    With a ``reservation_id`` the cost was reserved before the job ran
    (``storage_spend.reserve``): the reservation settles in this transaction and
    the actual cost is charged even if it slightly overruns the reservation,
    because the money is already spent.
    """
    safe_kind = pr.check_asset_kind(kind)
    safe_uri = pr.check_asset_uri(uri)
    cost = pr.clean_money(cost_usd, "cost_usd") or 0.0
    shot_id = pr.scoped_id(production_id, shot_plan_id) if shot_plan_id else None
    with get_connection() as conn, conn.cursor() as cur:
        current = storage_rows.lock_production(cur, production_id)
        sample_mode.check_asset(sample_mode.is_sample(current["metadata"]), provider)
        if shot_id:
            storage_rows.shot_in_production(cur, production_id, shot_id)
        studio_files.check_not_deleted(cur, production_id, safe_uri)
        if reservation_id:
            from .storage_spend import settle_in_transaction

            settle_in_transaction(cur, production_id, reservation_id, cost)
            storage_rows.charge_reserved(cur, production_id, cost)
        else:
            storage_rows.charge(cur, current, production_id, cost)
        cur.execute(
            storage_rows.q(
                """
                INSERT INTO production_assets (
                    asset_id, production_id, shot_id, kind, role, uri, content_digest,
                    mime_type, duration_s, width, height, provider, model, cost_usd, metadata_json
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb)
                RETURNING {cols}
                """,
                cols=storage_rows.ASSET_COLUMNS,
            ),
            (
                pr.new_id("asset"),
                production_id,
                shot_id,
                safe_kind,
                pr.clean_text(role, 60) or "clip",
                safe_uri,
                content_digest,
                mime_type,
                duration_s,
                width,
                height,
                provider,
                model,
                cost,
                json.dumps(metadata if isinstance(metadata, dict) else {}),
            ),
        )
        row = cur.fetchone()
    return storage_rows.row_to_asset(row)


def _asset_filter(production_id: str, kind: str | None) -> tuple[str, list[Any]]:
    where = f"WHERE production_id = %s AND {storage_rows.not_in_trash('production_assets')}"
    if not kind:
        return where, [production_id]
    return f"{where} AND kind = %s", [production_id, pr.check_asset_kind(kind)]


def _select_assets(
    cur: Any, production_id: str, kind: str | None, limit: int | None, cursor: str | None
) -> list[dict[str, Any]]:
    where, params = _asset_filter(production_id, kind)
    if cursor:
        where += " AND (created_at, asset_id) < (%s, %s)"
        params += storage_paging.decode(cursor)
    cur.execute(
        storage_rows.q(
            """
            SELECT {cols} FROM production_assets
            {where}
            ORDER BY created_at DESC, asset_id DESC
            LIMIT %s
            """,
            cols=storage_rows.ASSET_COLUMNS,
            where=where,
        ),
        (*params, limit),
    )
    return [storage_rows.row_to_asset(row) for row in cur.fetchall()]


def list_assets(
    settings: Settings,
    production_id: str,
    *,
    kind: str | None = None,
    limit: int | None = 200,
) -> list[dict[str, Any]]:
    """List a production's assets, newest first, optionally of one kind.

    ``limit=None`` returns all of them. The steps that shoot, review and render need
    that: with a limit, the oldest clips of a long film would silently drop out.
    """
    if limit is not None:
        limit = max(1, min(int(limit), 5000))
    with get_connection() as conn, conn.cursor() as cur:
        return _select_assets(cur, production_id, kind, limit, None)


def page_assets(
    settings: Settings,
    production_id: str,
    *,
    kind: str | None = None,
    limit: int = 200,
    cursor: str | None = None,
) -> dict[str, Any]:
    """One page of a production's assets, how many there are, and where the next one starts."""
    limit = max(1, min(int(limit), 1000))
    with get_connection() as conn, conn.cursor() as cur:
        rows = _select_assets(cur, production_id, kind, limit + 1, cursor)
        where, params = _asset_filter(production_id, kind)
        cur.execute(
            storage_rows.q("SELECT COUNT(*) FROM production_assets {where}", where=where), params
        )
        total = int(cur.fetchone()[0])
    page = rows[:limit]
    more = len(rows) > limit
    return {
        "assets": page,
        "total": total,
        "next_cursor": storage_paging.encode(page[-1]["created_at"], page[-1]["asset_id"])
        if more
        else None,
    }


def get_asset(settings: Settings, production_id: str, asset_id: str) -> dict[str, Any] | None:
    """One of a production's assets."""
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            storage_rows.q(
                "SELECT {cols} FROM production_assets {where} AND asset_id = %s",
                cols=storage_rows.ASSET_COLUMNS,
                where=_asset_filter(production_id, None)[0],
            ),
            (production_id, asset_id),
        )
        row = cur.fetchone()
    return storage_rows.row_to_asset(row) if row else None


def merge_asset_metadata(
    settings: Settings, production_id: str, asset_id: str, patch: dict[str, Any]
) -> None:
    """Merge ``patch`` into one asset's metadata (the Art Reviewer's verdict)."""
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            """
                UPDATE production_assets
                SET metadata_json = metadata_json || %s::jsonb
                WHERE production_id = %s AND asset_id = %s
                """,
            (json.dumps(patch), production_id, asset_id),
        )
        if cur.rowcount != 1:
            raise LookupError("asset not found in this production")


def mark_asset_purged(
    settings: Settings, production_id: str, asset_id: str, *, reason: str, purged_at: str
) -> None:
    """Record that an asset's file was deleted under the storage policy (build-out PR 12b).

    The row stays for the spend history and provenance; its uri says it is gone.
    """
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            """
                UPDATE production_assets
                SET uri = 'purged://' || asset_id,
                    metadata_json = metadata_json || %s::jsonb
                WHERE production_id = %s AND asset_id = %s AND uri LIKE 's3://%%'
                """,
            (
                json.dumps({"purged_at": purged_at, "purge_reason": reason[:200]}),
                production_id,
                asset_id,
            ),
        )


def list_reference_assets(
    settings: Settings,
    *,
    series: str = "",
    exclude_production_id: str | None = None,
    limit: int = 500,
    asset_id: str | None = None,
) -> list[dict[str, Any]]:
    """Stored character and location references across productions, newest first.

    With ``series`` only productions of that series count (recurring characters).
    Each row carries its production's title and series.
    """
    params = (
        asset_id,
        asset_id,
        series,
        series,
        exclude_production_id,
        exclude_production_id,
        exclude_production_id,
        max(1, min(int(limit), 2000)),
    )
    cols = ", ".join(f"a.{c.strip()}" for c in storage_rows.ASSET_COLUMNS.split(",") if c.strip())
    query = storage_rows.q(
        """
        SELECT {cols}, p.title, p.brief_json->>'series', p.brief_json->'characters'
        FROM production_assets a
        JOIN productions p ON p.production_id = a.production_id
        WHERE a.role IN ('character_ref', 'location_ref') AND a.uri LIKE 's3://%%'
          AND p.deleted_at IS NULL
          AND (%s::text IS NULL OR a.asset_id = %s)
          AND COALESCE(a.metadata_json->'art_review'->>'verdict', '') <> 'replaced'
          AND (%s = '' OR lower(p.brief_json->>'series') = lower(%s))
          AND (%s::text IS NULL OR (
            a.production_id <> %s
            -- A sample film's test patterns never become a real film's references.
            AND (p.metadata_json ? 'sample') = COALESCE(
                (SELECT o.metadata_json ? 'sample' FROM productions o WHERE o.production_id = %s),
                false)
          ))
        ORDER BY a.created_at DESC LIMIT %s
        """,
        cols=cols,
    )
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(query, params)
        rows = cur.fetchall()
    found = []
    for row in rows:
        asset = storage_rows.row_to_asset(row[:-3])
        asset["production_title"] = row[-3]
        asset["series"] = row[-2] or ""
        found.append({**asset, **_as_cast(asset, row[-1])})
    return found


def _as_cast(asset: dict[str, Any], characters: Any) -> dict[str, str]:
    """Who or where a reference is, in the words of the film it was made for."""
    meta = asset.get("metadata") or {}
    kind, _, name = str(meta.get("subject") or "").partition(":")
    known = characters if kind == "character" and isinstance(characters, list) else []
    for one in known:
        if isinstance(one, dict) and slug(str(one.get("name") or "")) == name:
            return {
                "kind_of": kind,
                "name": str(one["name"]),
                "description": str(one.get("description") or meta.get("description") or ""),
                "voice": str(one.get("voice") or ""),
            }
    words = name.replace("-", " ")
    return {
        "kind_of": kind,
        "name": words.title() if kind == "character" else words,
        "description": str(meta.get("description") or ""),
        "voice": "",
    }


def library_entry(
    settings: Settings, asset_id: str, for_production_id: str
) -> dict[str, Any] | None:
    """One character or place another film can use, or None."""
    found = list_reference_assets(
        settings, asset_id=asset_id, exclude_production_id=for_production_id
    )
    return found[0] if found else None


def series_style_guide(
    settings: Settings, series: str, exclude_production_id: str
) -> dict[str, Any] | None:
    """The newest style guide of an earlier production in ``series``, if any."""
    if not series.strip():
        return None
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            """
                SELECT metadata_json->'direction'->'style_guide' FROM productions
                WHERE lower(brief_json->>'series') = lower(%s) AND production_id <> %s
                  AND deleted_at IS NULL
                  AND jsonb_typeof(metadata_json->'direction'->'style_guide') = 'object'
                  AND (metadata_json ? 'sample') = COALESCE(
                      (SELECT o.metadata_json ? 'sample' FROM productions o
                       WHERE o.production_id = %s), false)
                ORDER BY created_at DESC LIMIT 1
                """,
            (series.strip(), exclude_production_id, exclude_production_id),
        )
        row = cur.fetchone()
    return row[0] if row and isinstance(row[0], dict) else None
