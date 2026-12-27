"""storage_spend.py — theStudio spend reservations (V016, V019, V021, build-out PR 6).

A generation job reserves its expected cost before it calls a provider and
settles with the actual cost after (``storage_productions.record_asset`` with a
``reservation_id``). A reservation is released only when nothing was sent or the
provider certainly billed nothing; a job sent and lost settles at its estimate.
``mark_submitted`` records the moment a job goes out. Open
reservations count against both the production's cap and the studio-wide
monthly cap (``STUDIO_MONTHLY_CAP_USD``), so jobs running in parallel cannot
overspend either. Text calls (writing, review, the Producer chat) reserve and
settle the same way (``reserve_text``, ``settle_text``). Reservations are serialized with one transaction-scoped
advisory lock, which is cheap at the studio's job rate.
"""

from __future__ import annotations

import logging
import math
import os
from datetime import UTC, datetime
from typing import Any, Final

from . import sample_mode
from .settings import Settings
from .storage_core import get_connection
from .studio import production_records as pr

LOGGER = logging.getLogger(__name__)

_LOCK_KEY: Final[int] = 0x57D10_5BE4D  # "studio spend"
MONTHLY_CAP_ENV: Final[str] = "STUDIO_MONTHLY_CAP_USD"
RESERVABLE_STATUSES: Final[frozenset[str]] = frozenset(
    {"brief_locked", "in_production", "in_review"}
)


class SpendRefused(pr.ProductionError):
    """A reservation would pass the production's cap or the monthly cap."""

    def __init__(self, message: str, *, scope: str) -> None:
        super().__init__(message)
        self.scope = scope  # "production" or "monthly"


def current_period(now: datetime | None = None) -> str:
    """The spend period a reservation belongs to: the UTC calendar month."""
    return (now or datetime.now(UTC)).strftime("%Y-%m")


def monthly_cap() -> float | None:
    """The studio-wide monthly cap in USD, or None when unset.

    ``$1,500`` reads as 1500. A value that is not an amount counts as a cap of zero:
    a typing mistake must stop spending, never remove the limit.
    """
    raw = os.getenv(MONTHLY_CAP_ENV, "").strip()
    if not raw:
        return None
    try:
        value = float(raw.removeprefix("$").replace(",", ""))
    except ValueError:
        value = math.nan
    if math.isfinite(value) and value >= 0:
        return value
    LOGGER.warning("%s is not an amount in USD; nothing is generated until it is", MONTHLY_CAP_ENV)
    return 0.0


def _num(value: Any) -> float:
    return float(value) if value is not None else 0.0


def _month_committed(cur: Any, period: str) -> float:
    cur.execute(
        """
        SELECT COALESCE(SUM(CASE WHEN status = 'settled' THEN actual_usd ELSE amount_usd END), 0)
        FROM studio_spend_reservations
        WHERE period = %s AND status IN ('reserved', 'settled')
        """,
        (period,),
    )
    return _num(cur.fetchone()[0])


def reserve(
    settings: Settings,
    production_id: str,
    amount_usd: float,
    *,
    purpose: str = "generation",
    cap_usd: float | None = None,
) -> dict[str, Any]:
    """Reserve ``amount_usd`` for one job, or raise ``SpendRefused``.

    ``cap_usd`` overrides the monthly cap from the environment (tests, tools).
    """
    return _reserve(
        settings, production_id, amount_usd, purpose=purpose, cap_usd=cap_usd, any_status=False
    )


def reserve_text(
    settings: Settings, production_id: str | None, amount_usd: float, *, purpose: str
) -> dict[str, Any]:
    """Reserve one writing or review call, or raise ``SpendRefused``.

    The Producer and Legal work on drafts, so the production may have any status. Without
    a production (the benchmark) only the monthly cap applies.
    """
    return _reserve(
        settings, production_id, amount_usd, purpose=purpose, cap_usd=None, any_status=True
    )


def _reserve(
    settings: Settings,
    production_id: str | None,
    amount_usd: float,
    *,
    purpose: str,
    cap_usd: float | None,
    any_status: bool,
) -> dict[str, Any]:
    amount = pr.clean_money(amount_usd, "amount_usd") or 0.0
    month_cap = cap_usd if cap_usd is not None else monthly_cap()
    period = current_period()
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT pg_advisory_xact_lock(%s)", (_LOCK_KEY,))
        if production_id is not None:
            _check_production_cap(cur, production_id, amount, any_status=any_status)
        if month_cap is not None:
            committed = _month_committed(cur, period)
            if committed + amount > month_cap + 1e-9:
                raise SpendRefused(
                    f"this ${amount:,.2f} job would pass the ${month_cap:,.2f} monthly cap "
                    f"(${committed:,.2f} committed in {period}); it is set with {MONTHLY_CAP_ENV}",
                    scope="monthly",
                )
        reservation_id = pr.new_id("rsv")
        cur.execute(
            """
                INSERT INTO studio_spend_reservations
                    (reservation_id, production_id, purpose, amount_usd, period)
                VALUES (%s, %s, %s, %s, %s)
                """,
            (
                reservation_id,
                production_id,
                pr.clean_text(purpose, 60) or "generation",
                amount,
                period,
            ),
        )
    return {
        "reservation_id": reservation_id,
        "production_id": production_id,
        "amount_usd": amount,
        "period": period,
        "status": "reserved",
    }


def _check_production_cap(cur: Any, production_id: str, amount: float, *, any_status: bool) -> None:
    """Raise unless the production exists, may spend now and has ``amount`` left.

    Every media job and every text call for a production passes here, so this is also where
    a sample film is kept from real providers and the other way round.
    """
    cur.execute(
        """
            SELECT status, cost_cap_usd, cost_actual_usd, metadata_json FROM productions
            WHERE production_id = %s FOR UPDATE
            """,
        (production_id,),
    )
    row = cur.fetchone()
    if not row:
        raise LookupError("production not found")
    sample_mode.check_same_mode(sample_mode.is_sample(row[3]))
    status, cap, actual = row[0], row[1], _num(row[2])
    if not any_status and status not in RESERVABLE_STATUSES:
        raise pr.ProductionError(f"nothing is generated while the production is {status}")
    cur.execute(
        """
            SELECT COALESCE(SUM(amount_usd), 0) FROM studio_spend_reservations
            WHERE production_id = %s AND status = 'reserved'
            """,
        (production_id,),
    )
    held = _num(cur.fetchone()[0])
    if cap is not None and actual + held + amount > float(cap) + 1e-9:
        raise SpendRefused(
            f"this ${amount:,.2f} job would pass the production's ${float(cap):,.2f} cap "
            f"(${actual:,.2f} spent, ${held:,.2f} reserved)",
            scope="production",
        )


def settle_text(settings: Settings, reservation_id: str, actual_usd: float) -> bool:
    """Close a text call with its real cost; one that cost nothing is released."""
    cost = pr.clean_money(actual_usd, "actual_usd") or 0.0
    if cost <= 0:
        return release(settings, reservation_id)
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            """
                UPDATE studio_spend_reservations
                SET status = 'settled', actual_usd = %s, settled_at = NOW()
                WHERE reservation_id = %s AND status = 'reserved'
                RETURNING production_id
                """,
            (cost, reservation_id),
        )
        row = cur.fetchone()
        if row is None:
            return False
        if row[0] is not None:
            cur.execute(
                """
                    UPDATE productions
                    SET cost_actual_usd = cost_actual_usd + %s, updated_at = NOW()
                    WHERE production_id = %s
                    """,
                (cost, row[0]),
            )
        return True


def mark_submitted(settings: Settings, reservation_id: str, provider: str) -> bool:
    """Record that a paid job is about to be sent. Returns False if the reservation is closed.

    A second order on the same reservation (a rewritten prompt) replaces the first, which
    has ended by then.
    """
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            """
                UPDATE studio_spend_reservations
                SET submitted_at = clock_timestamp(), provider = %s, provider_job_id = NULL
                WHERE reservation_id = %s AND status = 'reserved'
                """,
            (pr.clean_text(provider, 60), reservation_id),
        )
        return bool(cur.rowcount == 1)


def save_provider_job(settings: Settings, reservation_id: str, provider_job_id: str) -> bool:
    """Keep the provider's id for a sent job, to find it on the provider's bill."""
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            """
                UPDATE studio_spend_reservations SET provider_job_id = %s
                WHERE reservation_id = %s AND submitted_at IS NOT NULL
                """,
            (pr.clean_text(provider_job_id, 200), reservation_id),
        )
        return bool(cur.rowcount == 1)


def release(settings: Settings, reservation_id: str) -> bool:
    """Release an open reservation after a failed job. Returns False if it was not open."""
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            """
                UPDATE studio_spend_reservations
                SET status = 'released', actual_usd = 0, settled_at = NOW()
                WHERE reservation_id = %s AND status = 'reserved'
                """,
            (reservation_id,),
        )
        return bool(cur.rowcount == 1)


def settle_in_transaction(
    cur: Any, production_id: str, reservation_id: str, actual_usd: float
) -> None:
    """Settle an open reservation inside the caller's transaction (``record_asset``)."""
    cur.execute(
        """
        UPDATE studio_spend_reservations
        SET status = 'settled', actual_usd = %s, settled_at = NOW()
        WHERE reservation_id = %s AND production_id = %s AND status = 'reserved'
        """,
        (actual_usd, reservation_id, production_id),
    )
    if cur.rowcount != 1:
        raise pr.ProductionError("the spend reservation is not open for this production")


def settle_without_asset(
    settings: Settings, production_id: str, reservation_id: str, actual_usd: float, *, note: str
) -> bool:
    """Charge a job the provider billed but that left no usable asset.

    A clip generated and then lost (object storage refused it, the database
    write failed) or a provider job that may still finish on the provider's
    side was paid for, so its cost settles against both caps instead of being
    released as if nothing was spent. Returns False if the reservation was
    not open.
    """
    cost = pr.clean_money(actual_usd, "actual_usd") or 0.0
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            """
                UPDATE studio_spend_reservations
                SET status = 'settled', actual_usd = %s, settled_at = NOW(),
                    purpose = LEFT(purpose || ' (no asset: ' || %s || ')', 200)
                WHERE reservation_id = %s AND production_id = %s AND status = 'reserved'
                """,
            (cost, pr.clean_text(note, 80) or "lost", reservation_id, production_id),
        )
        if cur.rowcount != 1:
            return False
        if cost > 0:
            cur.execute(
                """
                    UPDATE productions
                    SET cost_actual_usd = cost_actual_usd + %s, updated_at = NOW()
                    WHERE production_id = %s
                    """,
                (cost, production_id),
            )
        return True


# A job holds its reservation for at most this long: the longest provider poll
# (about ten minutes) plus storing and recording, with room to spare.
INTERRUPTED_AFTER_S: Final[int] = 30 * 60


def settle_interrupted(
    settings: Settings,
    *,
    production_id: str | None = None,
    older_than_s: int = INTERRUPTED_AFTER_S,
) -> int:
    """Close reservations left open by a job that died (restart, crash).

    Nothing settles or releases those reservations, so they would count
    against both caps forever. Whether the provider billed the lost job is
    unknown, so each one settles at its reserved amount: the caps stay on the
    safe side and the spend record says why. Takes still marked running from
    the same time are marked failed. Returns how many reservations closed.
    """
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT pg_advisory_xact_lock(%s)", (_LOCK_KEY,))
        cur.execute(
            """
                UPDATE studio_spend_reservations
                SET status = 'settled', actual_usd = amount_usd, settled_at = NOW(),
                    purpose = LEFT(purpose || ' (interrupted; counted as reserved)', 200)
                WHERE status = 'reserved'
                  AND created_at < NOW() - make_interval(secs => %s)
                  AND (%s::text IS NULL OR production_id = %s)
                RETURNING production_id, amount_usd
                """,
            (older_than_s, production_id, production_id),
        )
        closed = cur.fetchall()
        charged: dict[str, float] = {}
        for pid, amount in closed:
            if pid is None:
                continue  # studio work outside a production: the monthly total has it
            charged[pid] = charged.get(pid, 0.0) + _num(amount)
        for pid, amount in charged.items():
            if amount > 0:
                cur.execute(
                    """
                        UPDATE productions
                        SET cost_actual_usd = cost_actual_usd + %s, updated_at = NOW()
                        WHERE production_id = %s
                        """,
                    (amount, pid),
                )
        cur.execute(
            """
                UPDATE production_takes
                SET status = 'failed', updated_at = NOW(),
                    review_notes = COALESCE(review_notes || ' ', '') || '(interrupted)'
                WHERE status = 'running'
                  AND updated_at < NOW() - make_interval(secs => %s)
                  AND (%s::text IS NULL OR production_id = %s)
                """,
            (older_than_s, production_id, production_id),
        )
    return len(closed)


def spend_summary(settings: Settings, period: str | None = None) -> dict[str, Any]:
    """Settled and reserved spend for one month against the monthly cap."""
    month = period or current_period()
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            """
                SELECT
                    COALESCE(SUM(actual_usd) FILTER (WHERE status = 'settled'), 0),
                    COALESCE(SUM(amount_usd) FILTER (WHERE status = 'reserved'), 0),
                    COUNT(*) FILTER (WHERE status = 'settled'),
                    COUNT(*) FILTER (WHERE status = 'reserved')
                FROM studio_spend_reservations WHERE period = %s
                """,
            (month,),
        )
        settled, reserved, settled_jobs, open_jobs = cur.fetchone()
    cap = monthly_cap()
    committed = _num(settled) + _num(reserved)
    return {
        "period": month,
        "settled_usd": round(_num(settled), 4),
        "reserved_usd": round(_num(reserved), 4),
        "settled_jobs": int(settled_jobs),
        "open_jobs": int(open_jobs),
        "monthly_cap_usd": cap,
        "remaining_usd": None if cap is None else round(max(0.0, cap - committed), 4),
    }


def production_budget(settings: Settings, production_id: str) -> dict[str, Any]:
    """What a production may still spend: under its own cap and under the monthly one."""
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            """
                SELECT p.cost_cap_usd, p.cost_actual_usd, COALESCE((
                    SELECT SUM(r.amount_usd) FROM studio_spend_reservations r
                    WHERE r.production_id = p.production_id AND r.status = 'reserved'
                ), 0)
                FROM productions p WHERE p.production_id = %s
                """,
            (production_id,),
        )
        row = cur.fetchone()
    if not row:
        raise LookupError("production not found")
    spent, held = _num(row[1]), _num(row[2])
    cap = None if row[0] is None else float(row[0])
    return {
        "cost_cap_usd": cap,
        "spent_usd": round(spent, 4),
        "reserved_usd": round(held, 4),
        "left_usd": None if cap is None else round(max(0.0, cap - spent - held), 4),
        "monthly_left_usd": spend_summary(settings)["remaining_usd"],
    }
