"""storage_knowledge.py: the knowledge lake's playbooks in PostgreSQL (V018).

``publish`` stores a release's pack once and makes it the active revision; earlier revisions
stay, and going back to an older release makes its revision active again. ``search`` finds the
guides that fit a job, by role, project type, look and tier first and by words second.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from .settings import Settings
from .storage_core import get_connection
from .studio.bible import tokens
from .studio.playbooks import Pack

MAX_QUERY_WORDS = 80
# What the job needs counts for more than words the brief happens to share with a guide.
NEED_WEIGHT = 4.0


def publish(settings: Settings, pack: Pack) -> bool:
    """Make ``pack`` the active revision. Returns False when it already was."""
    revision = pack.revision_id
    with get_connection() as conn, conn.transaction(), conn.cursor() as cur:
        cur.execute(
            "INSERT INTO knowledge_packs (pack_id) VALUES (%s) ON CONFLICT DO NOTHING",
            (pack.pack_id,),
        )
        # The row lock makes two orchestrators starting together publish one after the other.
        cur.execute(
            "SELECT active_revision_id FROM knowledge_packs WHERE pack_id = %s FOR UPDATE",
            (pack.pack_id,),
        )
        if cur.fetchone()[0] == revision:
            return False
        cur.execute(
            """
            INSERT INTO knowledge_revisions (revision_id, pack_id, version, digest)
            VALUES (%s, %s, %s, %s) ON CONFLICT DO NOTHING
            """,
            (revision, pack.pack_id, pack.version, pack.digest),
        )
        if cur.rowcount:
            cur.executemany(
                """
                INSERT INTO knowledge_documents (
                    revision_id, doc_id, kind, title, summary, keywords, body,
                    roles, content_types, visual_styles, tiers
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                [
                    (
                        revision,
                        p.doc_id,
                        p.kind,
                        p.title,
                        p.summary,
                        p.keywords,
                        p.body,
                        list(p.roles),
                        list(p.content_types),
                        list(p.visual_styles),
                        list(p.tiers),
                    )
                    for p in pack.playbooks
                ],
            )
        cur.execute(
            """
            UPDATE knowledge_packs SET active_revision_id = %s, updated_at = NOW()
            WHERE pack_id = %s
            """,
            (revision, pack.pack_id),
        )
    return True


def active_revision(settings: Settings, pack_id: str) -> str | None:
    """The revision agents read now, or None before the first publish."""
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT active_revision_id FROM knowledge_packs WHERE pack_id = %s", (pack_id,))
        row = cur.fetchone()
    return row[0] if row else None


def _any_of(words: Iterable[str]) -> str:
    """A text query matching any of ``words``, which are plain letters and digits."""
    return " | ".join(sorted(words)[:MAX_QUERY_WORDS])


def search(
    settings: Settings,
    pack_id: str,
    *,
    role: str,
    needs: str,
    about: str = "",
    content_type: str = "",
    visual_style: str = "",
    tier: str = "",
    limit: int = 6,
) -> list[dict[str, Any]]:
    """Guides for ``role`` on this kind of production, best first.

    ``needs`` says what the job is and what went wrong so far; ``about`` is the story.
    """
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            """
            WITH scored AS (
                SELECT d.doc_id, d.title, d.body,
                       ts_rank(d.search, to_tsquery('english', %(needs)s)) * %(weight)s
                       + ts_rank(d.search, to_tsquery('english', %(about)s)) AS score
                FROM knowledge_packs p
                JOIN knowledge_documents d ON d.revision_id = p.active_revision_id
                WHERE p.pack_id = %(pack)s
                  AND d.kind = 'guide'
                  AND (d.roles = '{}' OR %(role)s = ANY(d.roles))
                  AND (d.content_types = '{}' OR %(type)s = ANY(d.content_types))
                  AND (d.visual_styles = '{}' OR %(style)s = ANY(d.visual_styles))
                  AND (d.tiers = '{}' OR %(tier)s = ANY(d.tiers))
            )
            SELECT doc_id, title, body, score FROM scored
            WHERE score > 0
            ORDER BY score DESC, doc_id
            LIMIT %(limit)s
            """,
            {
                "needs": _any_of(tokens(needs)),
                "about": _any_of(tokens(about)),
                "weight": NEED_WEIGHT,
                "pack": pack_id,
                "role": role,
                "type": content_type,
                "style": visual_style,
                "tier": tier,
                "limit": limit,
            },
        )
        rows = cur.fetchall()
    return [{"doc_id": r[0], "title": r[1], "body": r[2], "score": float(r[3])} for r in rows]
