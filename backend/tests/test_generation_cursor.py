from datetime import UTC, datetime

import pytest

from app.core.exceptions import InvalidGenerationParamsError
from app.services.generation.cursor import decode_generation_cursor, encode_generation_cursor


def test_generation_cursor_round_trips_position_and_active_filters():
    created_at = datetime(2026, 12, 10, 12, tzinfo=UTC)
    cursor = encode_generation_cursor(
        created_at=created_at,
        generation_id="gen_cursor_1",
        query="launch",
        generation_type="text_to_video",
        status="completed",
    )

    assert decode_generation_cursor(
        cursor,
        query="launch",
        generation_type="text_to_video",
        status="completed",
    ) == (created_at, "gen_cursor_1")


@pytest.mark.parametrize("cursor", ["", "not-base64!", "e30"])
def test_generation_cursor_rejects_malformed_values(cursor: str):
    with pytest.raises(InvalidGenerationParamsError):
        decode_generation_cursor(
            cursor, query=None, generation_type=None, status="all",
        )


def test_generation_cursor_rejects_reuse_with_changed_filters():
    cursor = encode_generation_cursor(
        created_at=datetime(2026, 12, 10, tzinfo=UTC),
        generation_id="gen_cursor_1",
        query=None,
        generation_type="text_to_video",
        status="all",
    )

    with pytest.raises(InvalidGenerationParamsError):
        decode_generation_cursor(
            cursor, query=None, generation_type="image_to_video", status="all",
        )
