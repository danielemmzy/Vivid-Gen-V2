"""Pure fade/transition scheduling for FFmpeg xfade/acrossfade.

The renderer concatenates normalised clips and then overlaps adjacent clips by
the requested fade duration. This module computes the exact xfade `offset` for
each transition and the resulting output duration, with the approved limits:

- fade duration 0..0.5 s;
- never longer than 45% of either adjacent clip, so both clips still contribute
  visible frames around the overlap;
- a timeline with N clips has exactly N-1 possible transitions.

No FFmpeg or app imports, so the maths can be tested without media files.
"""
from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

MAX_FADE_SECONDS = 0.5
MAX_FADE_NEIGHBOUR_RATIO = 0.45
_EPSILON = 1e-9


class FadeScheduleError(ValueError):
    """Raised with every scheduling problem found, not only the first."""

    def __init__(self, errors: Sequence[str]):
        self.errors = tuple(errors)
        super().__init__("; ".join(self.errors))


@dataclass(frozen=True)
class FadeTransition:
    """One xfade/acrossfade between clip `index` and `index + 1`."""

    index: int
    duration: float
    offset: float


@dataclass(frozen=True)
class FadeSchedule:
    durations: tuple[float, ...]
    transitions: tuple[FadeTransition, ...]
    output_duration: float

    @property
    def transition_durations(self) -> tuple[float, ...]:
        return tuple(transition.duration for transition in self.transitions)


def clip_output_duration(
    duration: float,
    trim_start: float = 0.0,
    trim_end: float = 0.0,
) -> float:
    """Source duration minus trims, validated for rendering."""
    for name, value in (("duration", duration), ("trim_start", trim_start), ("trim_end", trim_end)):
        if not math.isfinite(float(value)):
            raise ValueError(f"{name} must be finite")
    if duration <= 0:
        raise ValueError("duration must be positive")
    if trim_start < 0 or trim_end < 0:
        raise ValueError("trims cannot be negative")
    output = float(duration) - float(trim_start) - float(trim_end)
    if output <= 0:
        raise ValueError("trimmed duration must be positive")
    return output


def build_fade_schedule(
    durations: Sequence[float],
    transitions: Sequence[float] | None = None,
) -> FadeSchedule:
    """Compute per-transition offsets.

    `transitions[i]` is the fade after clip `i`; use 0 for a hard cut. Passing
    None means every cut is hard.
    """
    errors: list[str] = []
    checked: list[float] = []
    for index, value in enumerate(durations):
        try:
            finite = math.isfinite(float(value))
        except (TypeError, ValueError):
            finite = False
        if not finite:
            errors.append(f"clip {index} duration is not a finite number")
            continue
        if float(value) <= 0:
            errors.append(f"clip {index} duration must be positive")
            continue
        checked.append(float(value))

    expected = max(0, len(durations) - 1)
    raw_transitions = list(transitions) if transitions is not None else [0.0] * expected
    if len(raw_transitions) != expected:
        errors.append(
            f"expected {expected} transition(s) for {len(durations)} clip(s), "
            f"got {len(raw_transitions)}"
        )
        raise FadeScheduleError(errors)

    checked_transitions: list[float] = []
    for index, value in enumerate(raw_transitions):
        try:
            duration = float(value)
        except (TypeError, ValueError):
            errors.append(f"transition {index} duration is not numeric")
            checked_transitions.append(0.0)
            continue
        if not math.isfinite(duration):
            errors.append(f"transition {index} duration is not finite")
            duration = 0.0
        if duration < 0 or duration > MAX_FADE_SECONDS + _EPSILON:
            errors.append(
                f"transition {index} duration {duration:.3f}s must be between "
                f"0 and {MAX_FADE_SECONDS}s"
            )
        if index + 1 < len(checked):
            limit = MAX_FADE_NEIGHBOUR_RATIO * min(checked[index], checked[index + 1])
            if duration > limit + _EPSILON:
                errors.append(
                    f"transition {index} duration {duration:.3f}s exceeds "
                    f"{MAX_FADE_NEIGHBOUR_RATIO:.0%} of an adjacent clip ({limit:.3f}s max)"
                )
        checked_transitions.append(max(0.0, min(duration, MAX_FADE_SECONDS)))

    if errors:
        raise FadeScheduleError(errors)

    computed: list[FadeTransition] = []
    current = checked[0] if checked else 0.0
    for index, duration in enumerate(checked_transitions):
        offset = current - duration
        computed.append(FadeTransition(index=index, duration=duration, offset=round(offset, 6)))
        current = current + checked[index + 1] - duration

    return FadeSchedule(
        durations=tuple(round(value, 6) for value in checked),
        transitions=tuple(computed),
        output_duration=round(current, 6),
    )


def total_output_duration(
    durations: Sequence[float],
    transitions: Sequence[float] | None = None,
) -> float:
    return build_fade_schedule(durations, transitions).output_duration
