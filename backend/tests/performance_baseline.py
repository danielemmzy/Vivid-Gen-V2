"""Versioned, side-effect-free records for local performance evidence.

This module deliberately lives with the test harness: baseline collection must
not add runtime behavior or production dependencies. Records keep each layer's
cost separate so a noisy HTTP number cannot be mistaken for database or
provider work.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from enum import StrEnum
from typing import Any

LAYERS = ("database", "redis", "provider", "storage_ffmpeg", "frontend")


class MetricStatus(StrEnum):
    MEASURED = "measured"
    DERIVED = "derived"
    HYPOTHESIS = "hypothesis"
    NOT_APPLICABLE = "not applicable"
    NOT_MEASURED = "not measured"


@dataclass(frozen=True)
class BaselineRecord:
    ticket: str
    identifier: str
    fixture: dict[str, Any]
    repetition_count: int
    warm_state: str
    metrics: dict[str, dict[str, Any]]
    procedure: str
    revision: dict[str, str]
    variance: str
    limitations: list[str]

    def __post_init__(self) -> None:
        if not self.ticket or not self.identifier or self.repetition_count < 1:
            raise ValueError("ticket, identifier, and positive repetition_count are required")
        missing = [layer for layer in LAYERS if layer not in self.metrics]
        if missing:
            raise ValueError(f"metrics missing layers: {', '.join(missing)}")
        for layer, metric in self.metrics.items():
            if "status" not in metric:
                raise ValueError(f"metrics.{layer}.status is required")
            try:
                MetricStatus(metric["status"])
            except ValueError as exc:
                raise ValueError(f"metrics.{layer}.status is invalid") from exc

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        for metric in data["metrics"].values():
            metric["status"] = str(metric["status"])
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> BaselineRecord:
        metrics = {layer: dict(metric) for layer, metric in data["metrics"].items()}
        for metric in metrics.values():
            metric["status"] = MetricStatus(metric["status"])
        return cls(
            ticket=data["ticket"],
            identifier=data["identifier"],
            fixture=dict(data["fixture"]),
            repetition_count=int(data["repetition_count"]),
            warm_state=data["warm_state"],
            metrics=metrics,
            procedure=data["procedure"],
            revision=dict(data["revision"]),
            variance=data["variance"],
            limitations=list(data["limitations"]),
        )
