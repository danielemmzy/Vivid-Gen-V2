# Performance baseline record schema (v1)

This is the T01 evidence contract. Records are local, reproducible measurements
only; they do not imply production performance or an SLO. The checked-in sample
is [`baselines/t01-local-baseline-v1.json`](baselines/t01-local-baseline-v1.json).

Each record contains:

| Field | Meaning |
| --- | --- |
| `ticket`, `identifier` | Ticket and endpoint/job/workflow under test. |
| `fixture` | Isolated dataset size, shape, and dataset identity. Include at least small and large fixtures where collection size applies. |
| `repetition_count`, `warm_state` | Number of samples and cold/warm state. |
| `metrics` | One entry for `database`, `redis`, `provider`, `storage_ffmpeg`, and `frontend`. Each entry has `status`: `measured`, `derived`, `hypothesis`, `not applicable`, or `not measured`; applicable counters/durations are kept separate by layer. |
| `procedure` | Exact command or reproducible procedure. |
| `revision` | `kind` and `value`, explicitly distinguishing a commit from an uncommitted worktree. |
| `variance`, `limitations` | Environmental variance and known limitations. |

`not applicable` means the path cannot exercise that layer; `not measured`
means it could exercise it but this run did not collect it. Never substitute
zero for either state. Latencies are milliseconds, counts are integer
operations/statements/requests, and payload sizes are bytes.

The Python test helper (`backend/tests/performance_baseline.py`) validates the
required fields without importing application code or changing request,
ownership, ledger, or state-transition behavior. The records use the existing
query-count harness and fake-provider/isolated fixtures; they do not call paid
providers, production databases, or real object storage.

## Reproduction

From `backend/` with the repository virtualenv active:

```powershell
..\.venv\Scripts\python.exe -m pytest -q tests/test_performance_baseline_schema.py -p no:locust
..\.venv\Scripts\python.exe -m pytest -q tests/integration/test_query_counts.py tests/integration/test_scheduler_query_counts.py -p no:locust
```

Integration tests require the isolated local Postgres fixture described by the
pytest marker. If it is unavailable, report the skipped result and do not
replace it with a production or paid-provider run.
