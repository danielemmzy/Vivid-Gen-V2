from types import SimpleNamespace

import pytest

from app.core.constants import ProductionTaskStatus, ProductionTaskType
from app.jobs import production as production_jobs
from app.jobs import queue
from app.orchestration import scheduler
from app.routers.productions import _task_dict


class _Session:
    def __init__(self, task):
        self.task = task
        self.committed_statuses = []

    async def refresh(self, _task, *, with_for_update=False):
        assert with_for_update is True

    async def commit(self):
        self.committed_statuses.append(self.task.status)


@pytest.mark.asyncio
async def test_queue_admission_failure_keeps_a_recoverable_dispatch_intent(monkeypatch):
    task = SimpleNamespace(
        id="task_dispatch_failure",
        type=ProductionTaskType.VOICE,
        status=ProductionTaskStatus.READY,
        started_at=None,
        output_json=None,
    )
    session = _Session(task)

    async def fail_admission(_job_name, _task_id, *, dispatch_id):
        assert dispatch_id
        raise TimeoutError("queue acknowledgement was lost")

    monkeypatch.setattr("app.jobs.queue.enqueue_production_task", fail_admission)

    with pytest.raises(TimeoutError):
        await scheduler.enqueue_task(session, task)

    assert task.status == ProductionTaskStatus.DISPATCHING
    assert session.committed_statuses == [ProductionTaskStatus.DISPATCHING]


@pytest.mark.asyncio
async def test_production_task_enqueue_uses_a_stable_arq_job_id(monkeypatch):
    submitted = []

    class Pool:
        async def enqueue_job(self, job_name, task_id, **kwargs):
            submitted.append((job_name, task_id, kwargs))
            return object()

    async def get_queue():
        return Pool()

    monkeypatch.setattr(queue, "get_queue", get_queue)

    await queue.enqueue_production_task(
        "run_voice_task", "task_stable_dispatch", dispatch_id="dispatch-stable-1"
    )

    assert submitted == [
        (
            "run_voice_task",
            "task_stable_dispatch",
            {
                "_expires": queue.settings.movie_assembly_max_seconds,
                "_job_id": "production-task:task_stable_dispatch:dispatch-stable-1",
            },
        )
    ]


@pytest.mark.asyncio
async def test_registered_worker_claims_dispatch_and_removes_private_identity():
    task = SimpleNamespace(
        id="task_worker_claim",
        status=ProductionTaskStatus.QUEUED,
        output_json={"_queue_dispatch": {"id": "private-id", "state": "admitted"}},
    )

    class Result:
        def scalar_one_or_none(self):
            return task

    class Session:
        def __init__(self):
            self.commits = 0

        async def execute(self, _statement):
            return Result()

        async def commit(self):
            self.commits += 1

    session = Session()
    claimed = await production_jobs._load_running_task(session, task.id)

    assert claimed is task
    assert task.status == ProductionTaskStatus.RUNNING
    assert task.started_at is not None
    assert task.output_json is None
    assert session.commits == 1


def test_production_api_hides_dispatch_identity():
    task = SimpleNamespace(
        id="task_api",
        type=ProductionTaskType.VOICE,
        scene_number=None,
        status=ProductionTaskStatus.QUEUED,
        shot_id=None,
        render_job_id=None,
        error=None,
        output_json={"_queue_dispatch": {"id": "private-id"}, "result": "safe"},
        started_at=None,
        completed_at=None,
    )

    assert _task_dict(task)["output_json"] == {"result": "safe"}
