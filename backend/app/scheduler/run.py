"""Standalone scheduler process — run with `python -m app.scheduler.run`.
No longer runs inside the FastAPI app's lifespan (see leader.py's
docstring for why: multiple API replicas would each run their own
reconciliation sweep). Run exactly one replica of this in production; if
you do run more than one for redundancy, leader.py's Redis lock ensures
only one is ever active at a time."""
import asyncio

from app.core.config import settings
from app.core.logging import configure_logging, get_logger
from app.scheduler.leader import run_as_leader_or_wait
from app.scheduler.scheduler import run_scheduler_loop

configure_logging(level=settings.log_level, json_output=settings.log_json)
logger = get_logger(__name__)


async def serve(stop_event: asyncio.Event, *, standby_delay_seconds: float = 10.0) -> None:
    """Acquire leadership, sweep while holding it, and step down on lock loss.

    `stop_event` is shutdown: it ends the loop and the process. Losing the lock
    only ends the current sweep loop, after which this returns to acquisition
    so the process can take over again once the lock is free.
    """
    while not stop_event.is_set():
        leadership_lost = asyncio.Event()
        is_leader = await run_as_leader_or_wait(stop_event, leadership_lost)
        if not is_leader:
            logger.info("scheduler_standby", message="another replica holds the leader lock")
            await asyncio.sleep(standby_delay_seconds)
            continue
        await run_scheduler_loop(stop_event, leadership_lost)
        if stop_event.is_set():
            return
        logger.warning(
            "scheduler_stepped_down",
            message="leader lock lost; returning to acquisition",
        )


async def main() -> None:
    stop_event = asyncio.Event()
    await serve(stop_event)


if __name__ == "__main__":
    asyncio.run(main())
