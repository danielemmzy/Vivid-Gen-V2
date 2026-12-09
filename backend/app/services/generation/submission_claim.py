"""A short-lived, database-backed claim for worker-side provider submission.

The `generation` row lock only covers the claim write; it is deliberately
released before the slow provider call. The claim is stored in the existing
`metadata_json` payload so two workers cannot both pass the `queued` guard
after that commit, without adding a schema column or holding a transaction
open across the network.

Claims expire after the worker's maximum job runtime plus a margin. The
reconciliation sweep clears a stale claim and re-enqueues the generation,
so a crashed worker cannot strand it permanently. A live worker is never
pre-empted before its own job timeout.
"""
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from app.core.config import settings

SUBMISSION_CLAIM_KEY = "submission_claim"


def claim_lease_seconds() -> int:
    """Outlive the ARQ job timeout, which is max(300, movie_assembly_max_seconds)."""
    return max(300, settings.movie_assembly_max_seconds) + 60


def _claimed_at(value: object) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def claim_is_active(metadata: dict | None, *, now: datetime | None = None) -> bool:
    """True while another worker's submission claim is still within its lease.

    A missing, malformed, or expired claim is treated as reclaimable rather
    than as a permanent lock.
    """
    claim = (metadata or {}).get(SUBMISSION_CLAIM_KEY)
    if not isinstance(claim, dict):
        return False
    claimed_at = _claimed_at(claim.get("claimed_at"))
    if claimed_at is None:
        return False
    now = now or datetime.now(UTC)
    return now - claimed_at < timedelta(seconds=claim_lease_seconds())


def acquire_submission_claim(
    metadata: dict | None, *, now: datetime | None = None,
) -> dict | None:
    """Return metadata carrying a new claim, or None if a live claim exists.

    Callers must hold the generation row lock across this check and the
    subsequent commit; that is what makes the read-then-write atomic.
    """
    if claim_is_active(metadata, now=now):
        return None
    now = now or datetime.now(UTC)
    return {
        **(metadata or {}),
        SUBMISSION_CLAIM_KEY: {
            "token": uuid4().hex,
            "claimed_at": now.isoformat(),
        },
    }


def release_submission_claim(metadata: dict | None) -> dict:
    """Return metadata without the claim; preserves every other key."""
    return {
        key: value
        for key, value in (metadata or {}).items()
        if key != SUBMISSION_CLAIM_KEY
    }
