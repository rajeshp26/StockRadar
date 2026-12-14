"""Planner Loop — Periodically checks each scheduler and enqueues jobs.

One query per tick: all scheduler rows are read in a single round trip and
compared in memory, instead of one SELECT per registered scheduler.
"""

import asyncio
import logging
import random
import time
from collections.abc import Callable, Coroutine
from datetime import UTC, datetime, timedelta
from typing import Any

from infrastructure.repositories.scheduler_repository import SchedulerRepository
from shared.time_utils import now_utc, parse_db_timestamp

logger = logging.getLogger(__name__)

PlanFunction = Callable[[], Coroutine[Any, Any, list[dict[str, Any]]]]

PLAN_TIMEOUT_SECONDS = 300  # 5 minutes max for a plan() call

# A failing planner used to retry on every 60s tick forever (next_due_at was
# never advanced on the error path), producing ~1,440 tracebacks/day per
# scheduler and hammering a provider that was already down. Failures now back
# off exponentially, capped at one hour and never beyond the scheduler's own
# interval.
FAILURE_BACKOFF_BASE_SECONDS = 300
FAILURE_BACKOFF_MAX_SECONDS = 3600

# Every scheduler registered within the same second of process start, so all
# ten fell due at the same instant. A small stable jitter spreads the herd
# without changing the interval in any way a caller can observe.
SCHEDULER_JITTER_SECONDS = 60


def to_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


class SchedulerPlanner:
    def __init__(self, scheduler_repo: SchedulerRepository | None = None):
        self._repo = scheduler_repo or SchedulerRepository()
        self._schedulers: dict[str, dict[str, Any]] = {}
        self._planner_interval = 60
        self._plan_timeout = PLAN_TIMEOUT_SECONDS
        self._failure_backoff_base_seconds = FAILURE_BACKOFF_BASE_SECONDS
        self._failure_backoff_max_seconds = FAILURE_BACKOFF_MAX_SECONDS
        self._jitter_seconds = SCHEDULER_JITTER_SECONDS

    def register(
        self,
        name: str,
        plan_fn: PlanFunction,
        interval_hours: float | None = None,
        interval_minutes: float | None = None,
        enabled: bool = True,
    ) -> None:
        if interval_hours is None and interval_minutes is None:
            raise ValueError("Either interval_hours or interval_minutes is required")
        if interval_hours is not None and interval_minutes is not None:
            raise ValueError("Only one of interval_hours or interval_minutes should be provided")

        if interval_minutes is not None:
            interval_hours = interval_minutes / 60.0

        self._schedulers[name] = {
            "name": name,
            "plan_fn": plan_fn,
            "interval_hours": interval_hours,
            "enabled": enabled,
        }

        if interval_hours >= 1:
            logger.info(
                "[PLANNER] Registered scheduler '%s' (interval=%dh, enabled=%s)",
                name, int(interval_hours), enabled,
            )
        else:
            logger.info(
                "[PLANNER] Registered scheduler '%s' (interval=%.0fmin, enabled=%s)",
                name, interval_hours * 60, enabled,
            )

    async def run_planner_loop(self) -> None:
        logger.info("[PLANNER] Starting planner loop (check interval=%ds)", self._planner_interval)
        try:
            while True:
                await self._check_and_plan()
                await asyncio.sleep(self._planner_interval)
        except asyncio.CancelledError:
            logger.info("[PLANNER] Planner loop stopped")

    # ------------------------------------------------------------------
    # Tick
    # ------------------------------------------------------------------

    async def _load_states(self) -> dict[str, dict[str, Any]]:
        try:
            rows = await asyncio.to_thread(self._repo.get_all_scheduler_states)
        except Exception as e:
            logger.error("[PLANNER] Could not read scheduler_state: %s", e)
            return {}
        return {
            row["scheduler_name"]: row
            for row in (rows or [])
            if isinstance(row, dict) and row.get("scheduler_name")
        }

    async def _check_and_plan(self) -> None:
        now = now_utc()
        states = await self._load_states()

        for name, config in list(self._schedulers.items()):
            if not config["enabled"]:
                continue

            state = states.get(name) or {}
            if state.get("enabled") is False:
                # Operator kill switch: a row set to enabled=false pauses the
                # scheduler without a redeploy. Previously ``enabled`` was
                # read by nothing and overwritten on every successful run.
                logger.info("[PLANNER] %s disabled in scheduler_state; skipping", name)
                continue

            try:
                next_due = None
                if state.get("next_due_at"):
                    try:
                        next_due = to_utc(parse_db_timestamp(state["next_due_at"]))
                    except (ValueError, TypeError):
                        next_due = None

                if next_due is not None and now < next_due:
                    continue

                plan_start = time.monotonic()
                try:
                    jobs = await asyncio.wait_for(
                        config["plan_fn"](),
                        timeout=self._plan_timeout,
                    )
                except Exception as e:
                    await self._record_failure(name, config, e, now)
                    continue

                duration_ms = int((time.monotonic() - plan_start) * 1000)

                enqueued = 0
                for job in jobs or []:
                    if await asyncio.to_thread(self._repo.enqueue_job, **job):
                        enqueued += 1

                next_due_at = (now + self._next_delay(config)).isoformat()
                await asyncio.to_thread(self._repo.upsert_scheduler_state, {
                    "scheduler_name": name,
                    "last_planned_at": now.isoformat(),
                    "last_status": "succeeded",
                    "last_error": None,
                    "next_due_at": next_due_at,
                    "interval_hours": config["interval_hours"],
                })

                await asyncio.to_thread(
                    self._repo.record_planner_run,
                    scheduler_name=name,
                    jobs_enqueued=enqueued,
                    status="succeeded",
                    duration_ms=duration_ms,
                )

                if enqueued > 0:
                    logger.info("[PLANNER] %s: planned %d jobs in %dms", name, enqueued, duration_ms)

            except Exception as e:
                # One scheduler's bookkeeping failure must not stop the tick
                # for every other scheduler.
                await self._record_failure(name, config, e, now)

    def _next_delay(self, config: dict[str, Any]) -> timedelta:
        interval = timedelta(hours=config["interval_hours"])
        if self._jitter_seconds <= 0:
            return interval
        # Never jitter more than 5% of the interval (so a 1-minute scheduler
        # cannot be pushed into the next minute).
        cap = min(self._jitter_seconds, interval.total_seconds() * 0.05)
        return interval + timedelta(seconds=random.uniform(0, max(0.0, cap)))

    async def _record_failure(
        self,
        name: str,
        config: dict[str, Any],
        exc: Exception,
        now: datetime,
    ) -> None:
        try:
            prior_failures = await asyncio.to_thread(
                self._repo.count_consecutive_failures, name
            )
        except Exception:
            prior_failures = 0

        interval_seconds = max(60.0, float(config["interval_hours"]) * 3600)
        backoff_seconds = self._failure_backoff_base_seconds * (2 ** min(prior_failures, 5))
        backoff_seconds = min(
            interval_seconds,
            self._failure_backoff_max_seconds,
            backoff_seconds,
        )
        backoff_seconds = max(1.0, backoff_seconds)
        next_due_at = (now + timedelta(seconds=backoff_seconds)).isoformat()

        logger.error(
            "[PLANNER] Failed to plan scheduler '%s' (consecutive failures=%d); "
            "retrying in %.0fs: %s",
            name, prior_failures + 1, backoff_seconds, exc, exc_info=True,
        )

        error_text = str(exc)[:500]
        try:
            await asyncio.to_thread(self._repo.update_scheduler_state, name, {
                "last_status": "failed",
                "last_error": error_text,
                "next_due_at": next_due_at,
            })
            await asyncio.to_thread(
                self._repo.record_planner_run,
                scheduler_name=name,
                jobs_enqueued=0,
                status="failed",
                error=error_text,
            )
        except Exception as record_exc:
            logger.error("[PLANNER] Could not record failure for '%s': %s", name, record_exc)

    # ------------------------------------------------------------------
    # Janitor
    # ------------------------------------------------------------------

    async def run_janitor_loop(self) -> None:
        logger.info("[JANITOR] Starting janitor loop (interval=5min)")
        try:
            while True:
                await asyncio.sleep(300)
                await self._janitor_cycle()
        except asyncio.CancelledError:
            logger.info("[JANITOR] Janitor loop stopped")

    async def _janitor_cycle(self) -> None:
        """Run one maintenance cycle off the event loop.

        Every call here uses the synchronous Supabase client; running them in
        the loop froze the planner and worker pool for the duration.
        """
        try:
            reclaimed = await asyncio.to_thread(self._repo.reclaim_expired_leases)
            if reclaimed > 0:
                logger.info("[JANITOR] Reclaimed %d expired job leases", reclaimed)

            pruned = await asyncio.to_thread(self._repo.prune_old_records)
            total_pruned = sum(pruned.values())
            if total_pruned > 0:
                logger.debug("[JANITOR] Pruned records: %s", pruned)

            zombie_count = await asyncio.to_thread(self._repo.prune_zombie_heartbeats)
            if zombie_count > 0:
                logger.info("[JANITOR] Pruned %d zombie heartbeats", zombie_count)

            expired_locks = await asyncio.to_thread(self._repo.release_expired_scheduler_locks)
            if expired_locks > 0:
                logger.info("[JANITOR] Released %d expired scheduler locks", expired_locks)

        except Exception as e:
            logger.error("[JANITOR] Cycle failed: %s", e, exc_info=True)
