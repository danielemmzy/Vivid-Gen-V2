"""Storage usage summaries that keep unverified legacy bytes visible."""

from collections.abc import Iterable


def summarize_storage_usage(
    rows: Iterable[tuple[str, str, int | None, int]],
    *,
    temporary_reserved_bytes: int,
    temporary_upload_count: int,
) -> dict:
    """Summarize grouped inventory rows without treating unknown size as zero.

    ``rows`` contains (category, status, summed_bytes, count) groups. Deleted
    objects are excluded; trash and pending deletion still consume storage.
    """
    categories: dict[str, dict[str, int]] = {}
    persistent_bytes = 0
    persistent_file_count = 0
    known_file_count = 0
    unverified_file_count = 0
    for category, status, size_bytes, count in rows:
        if status == "deleted" or count <= 0:
            continue
        bucket = categories.setdefault(
            category,
            {"bytes": 0, "file_count": 0, "unverified_file_count": 0},
        )
        persistent_file_count += count
        bucket["file_count"] += count
        if size_bytes is None or size_bytes < 0:
            unverified_file_count += count
            bucket["unverified_file_count"] += count
            continue
        persistent_bytes += size_bytes
        known_file_count += count
        bucket["bytes"] += size_bytes

    return {
        "persistent_bytes": persistent_bytes,
        "persistent_file_count": persistent_file_count,
        "known_file_count": known_file_count,
        "unverified_file_count": unverified_file_count,
        "incomplete": unverified_file_count > 0,
        "categories": dict(sorted(categories.items())),
        "temporary_uploads": {
            "reserved_bytes": max(0, int(temporary_reserved_bytes or 0)),
            "count": max(0, int(temporary_upload_count or 0)),
        },
    }
