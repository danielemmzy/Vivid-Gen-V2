from __future__ import annotations

import json

import pytest

from tests.performance_baseline import BaselineRecord, MetricStatus


def test_baseline_record_round_trips_all_layer_metrics() -> None:
    record = BaselineRecord(
        ticket="T01",
        identifier="GET /api/v1/projects",
        fixture={"size": "small", "shape": "5 projects", "dataset": "isolated-fake"},
        repetition_count=5,
        warm_state="warm",
        metrics={
            "database": {"status": MetricStatus.MEASURED, "statements": 1, "duration_ms": 2.5},
            "redis": {"status": MetricStatus.NOT_APPLICABLE, "reason": "endpoint does not use Redis"},
            "provider": {"status": MetricStatus.NOT_APPLICABLE, "reason": "read path"},
            "storage_ffmpeg": {"status": MetricStatus.NOT_APPLICABLE, "reason": "read path"},
            "frontend": {"status": MetricStatus.MEASURED, "requests": 1, "payload_bytes": 792, "duration_ms": 14.0},
        },
        procedure="pytest -q tests/integration/test_query_counts.py",
        revision={"kind": "uncommitted_worktree", "value": "codex/performance-integration"},
        variance="local container load may vary wall-clock duration",
        limitations=["local Postgres runs as superuser"],
    )

    decoded = json.loads(json.dumps(record.to_dict()))
    restored = BaselineRecord.from_dict(decoded)

    assert restored == record
    assert restored.metrics["database"]["statements"] == 1


def test_baseline_record_rejects_missing_layer_status() -> None:
    with pytest.raises(ValueError, match="status"):
        BaselineRecord(
            ticket="T01",
            identifier="worker:complete-task",
            fixture={"size": "large"},
            repetition_count=1,
            warm_state="cold",
            metrics={
                "database": {"duration_ms": 1.0},
                "redis": {"status": MetricStatus.NOT_MEASURED},
                "provider": {"status": MetricStatus.NOT_MEASURED},
                "storage_ffmpeg": {"status": MetricStatus.NOT_MEASURED},
                "frontend": {"status": MetricStatus.NOT_MEASURED},
            },
            procedure="manual",
            revision={"kind": "commit", "value": "abc"},
            variance="none",
            limitations=[],
        )
