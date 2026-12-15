from datetime import UTC, datetime

import pytest

from app.core.exceptions import InvalidGenerationParamsError
from app.services.admin.review_cursor import (
    decode_review_cursor,
    encode_review_cursor,
)


def test_review_cursor_round_trips_tied_timestamp_position_and_status():
    detected_at = datetime(2026, 12, 10, 12, tzinfo=UTC)
    cursor = encode_review_cursor(
        detected_at=detected_at,
        case_id="review_02",
        status="open",
        query=" case ",
    )

    assert decode_review_cursor(cursor, status="open", query="CASE") == (detected_at, "review_02")


def test_review_cursor_rejects_reuse_for_another_status():
    cursor = encode_review_cursor(
        detected_at=datetime(2026, 12, 10, tzinfo=UTC),
        case_id="review_02",
        status="open",
        query=None,
    )

    with pytest.raises(InvalidGenerationParamsError):
        decode_review_cursor(cursor, status="resolved", query=None)


@pytest.mark.parametrize("cursor", ["", "bad cursor", "e30"])
def test_review_cursor_rejects_malformed_values(cursor: str):
    with pytest.raises(InvalidGenerationParamsError):
        decode_review_cursor(cursor, status="open", query=None)
