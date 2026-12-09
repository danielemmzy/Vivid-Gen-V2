"""Pure fade maths: xfade offsets, output duration, and approved limits."""
from __future__ import annotations

import pytest

from app.services.media.fade_schedule import (
    MAX_FADE_SECONDS,
    FadeScheduleError,
    build_fade_schedule,
    clip_output_duration,
    total_output_duration,
)


def test_hard_cuts_sum_clip_durations() -> None:
    schedule = build_fade_schedule([5, 5, 5])

    assert schedule.output_duration == 15
    assert [item.duration for item in schedule.transitions] == [0, 0]
    assert [item.offset for item in schedule.transitions] == [5, 10]


def test_one_fade_shortens_output_and_uses_xfade_offset() -> None:
    schedule = build_fade_schedule([5, 5, 5], [0.5, 0])

    assert schedule.output_duration == 14.5
    assert schedule.transitions[0].offset == 4.5
    assert schedule.transitions[1].offset == 9.5


def test_two_fades_compose_offsets_correctly() -> None:
    schedule = build_fade_schedule([5, 5, 5], [0.5, 0.5])

    assert schedule.output_duration == 14.0
    assert schedule.transitions[0].offset == 4.5
    assert schedule.transitions[1].offset == 9.0


def test_fade_at_the_neighbour_limit_is_allowed() -> None:
    schedule = build_fade_schedule([1, 1], [0.45])

    assert schedule.output_duration == 1.55
    assert schedule.transitions[0].duration == 0.45


def test_fade_above_half_a_second_is_rejected() -> None:
    with pytest.raises(FadeScheduleError) as error:
        build_fade_schedule([10, 10], [MAX_FADE_SECONDS + 0.01])

    assert any("between 0 and" in message for message in error.value.errors)


def test_fade_above_45_percent_of_a_neighbour_is_rejected() -> None:
    with pytest.raises(FadeScheduleError) as error:
        build_fade_schedule([1, 10], [0.5])

    assert any("45%" in message for message in error.value.errors)


def test_transition_count_must_match_clip_count() -> None:
    with pytest.raises(FadeScheduleError) as error:
        build_fade_schedule([5, 5], [0.1, 0.1])

    assert any("expected 1 transition" in message for message in error.value.errors)


@pytest.mark.parametrize("duration", [0, -1, float("inf"), float("nan")])
def test_invalid_clip_durations_are_rejected(duration) -> None:
    with pytest.raises(FadeScheduleError):
        build_fade_schedule([duration, 5])


def test_empty_timeline_has_zero_output() -> None:
    schedule = build_fade_schedule([])

    assert schedule.output_duration == 0
    assert schedule.transitions == ()


def test_clip_output_duration_applies_trims() -> None:
    assert clip_output_duration(8, 0.5, 1.0) == 6.5
    assert total_output_duration([8, 4], [0.5]) == 11.5


@pytest.mark.parametrize(
    "args",
    [(0, 0, 0), (5, -1, 0), (5, 0, 5), (5, 3, 3), (float("nan"), 0, 0)],
)
def test_clip_output_duration_rejects_invalid_values(args) -> None:
    with pytest.raises(ValueError):
        clip_output_duration(*args)
