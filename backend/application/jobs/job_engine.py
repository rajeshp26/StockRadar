"""
Job Engine
Core runtime for the DB-backed job queue:
- Atomic job claiming with leases
- Execution dispatch to handler functions
- Lease renewal for long-running jobs
- Retry with classification-based backoff
- Dead letter handling
"""

import asyncio
import contextlib
import logging
import time
import uuid
from collections.abc import Awaitable, Callable
from typing import Any

from config import settings
from infrastructure.repositories.scheduler_repository import SchedulerRepository
from shared import debug_trace

logger = logging.getLogger(__name__)

# Type alias for a job handler — receives job dict, returns result dict
JobHandler = Callable[[dict[str, Any]], Awaitable[dict[str, Any]]]

# A handler with no deadline can hold a worker forever (a stalled provider call
# keeps renewing its own lease, so the janitor never reclaims it). Every job
# gets a ceiling; a per-type override can be registered with the handler.
DEFAULT_JOB_TIMEOUT_SECONDS = int(getattr(settings, "JOB_TIMEOUT_SECONDS", 1800))

# Stop claiming, let in-flight jobs finish, then abort. systemd TimeoutStopSec
# is 300s (BACKGROUND_SCHEDULER_DESIGN.md §5.3), so the drain budget must fit
# inside it.
WORKER_DRAIN_SECONDS = int(getattr(settings, "WORKER_DRAIN_SECONDS", 240))


# ── Backoff classification ────────────────────────────────────────────────────

BACKOFF_RULES: dict[str, dict[str, Any]] = {
    "network_timeout": {"backoff_minutes": 5, "max_attempts": 3},
    "rate_limited": {"backoff_minutes": 15, "max_attempts": 3},
    "provider_5xx": {"backoff_minutes": 60, "max_attempts": 3},
    "data_validation": {"backoff_minutes": None, "max_attempts": 1},  # dead letter
    "code_exception": {"backoff_minutes": 5, "max_attempts": 3},
    "not_found": {"backoff_minutes": None, "max_attempts": 1},  # dead letter
    "bad_request": {"backoff_minutes": None, "max_attempts": 1},  # dead letter
}


def classify_failure(error: str, status_code: int | None = None) -> str:
    """Classify a failure into a backoff category based on error message and status code."""
    import re

    if status_code:
        if status_code == 429:
            return "rate_limited"
        if status_code == 404:
            return "not_found"
        if status_code == 400:
            return "bad_request"
        if 500 <= status_code < 600:
            return "provider_5xx"

    error_lower = error.lower()
    if "timeout" in error_lower or "timed out" in error_lower:
        return "network_timeout"
    if "429" in error_lower or "rate limit" in error_lower:
        return "rate_limited"
    # Ownership/authorisation scope errors are never transient: retrying cannot
    # change who owns a connection. Treat them as terminal (one attempt).
    if "outside the configured personal owner" in error_lower or "ownership" in error_lower:
        return "data_validation"
    # Match standalone 5xx status codes (e.g. "503 Service Unavailable") but NOT
    # Postgres error codes like "23502" which contain "50" as a substring.
    if re.search(r'\b5\d{2}\b', error_lower) or "server error" in error_lower or "unavailable" in error_lower:
        return "provider_5xx"
    if "validation" in error_lower or "invalid" in error_lower:
        return "data_validation"
    if "404" in error_lower or "not found" in error_lower:
        return "not_found"
    if "400" in error_lower or "bad request" in error_lower:
        return "bad_request"
    return "code_exception"


# ── Job Engine ────────────────────────────────────────────────────────────────

class JobEngine:
    """
    Handles the job lifecycle: claim, execute, complete/fail/retry.

    Usage:
        engine = JobEngine(scheduler_repo)
        engine.register_handler("company_refresh", my_handler)
        await engine.run_worker_pool(concurrency=5)
    """

    def __init__(
        self,
        scheduler_repo: SchedulerRepository | None = None,
        worker_id: str | None = None,
    ):
        self._repo = scheduler_repo or SchedulerRepository()
        self._worker_id = worker_id or f"worker:{uuid.uuid4().hex[:8]}"
        self._handlers: dict[str, JobHandler] = {}
        self._job_timeouts: dict[str, int] = {}
        self._default_timeout = DEFAULT_JOB_TIMEOUT_SECONDS
        self._lease_renewal_interval = 60  # seconds
        self._claim_poll_interval = 5  # seconds between poll cycles when queue empty
        self._stopping = asyncio.Event()
        self._worker_tasks: list[asyncio.Task] = []

    def register_handler(
        self,
        job_type: str,
        handler: JobHandler,
        timeout_seconds: int | None = None,
    ) -> None:
        """Register a handler function for a job type.

        ``timeout_seconds`` bounds one execution; omit it to use the process
        default (``JOB_TIMEOUT_SECONDS``).
        """
        self._handlers[job_type] = handler
        if timeout_seconds is not None:
            self._job_timeouts[job_type] = int(timeout_seconds)

    def get_worker_id(self) -> str:
        return self._worker_id

    # ========================================================================
    # Single Job Execution
    # ========================================================================

    async def execute_job(self, job: dict[str, Any]) -> None:
        """Execute one job with a stable trace id bound to all its log records.

        I28: five worker loops share one stderr stream, so interleaved lines
        were unattributable without a per-job correlation id. ``bind_trace_id``
        stores the id in a ContextVar: each async task keeps its own value across
        awaits, and the previous value is restored when the job ends. Binding by
        the DB job id makes the ``[job-<id>]`` field directly greppable against
        the ``[ENGINE] Job <id>`` lifecycle lines.
        """
        with debug_trace.bind_trace_id(f"job-{job.get('id', 'unknown')}", prefix="job"):
            await self._execute_job(job)

    async def _execute_job(self, job: dict[str, Any]) -> None:
        """
        Execute a single claimed job through its lifecycle:
        claim → execute (with lease renewal) → complete/fail
        """
        job_id = job["id"]
        job_type = job.get("job_type", "")
        lease_token = job.get("lease_token", "")
        handler = self._handlers.get(job_type)

        if not handler:
            logger.error(f"[ENGINE] No handler registered for job_type={job_type} (job_id={job_id})")
            self._repo.fail_job(
                job_id=job_id,
                worker_id=self._worker_id,
                lease_token=lease_token,
                error=f"No handler for job_type={job_type}",
                backoff_minutes=0,
            )
            return

        # Record attempt start. ``attempts`` was already incremented by the
        # claim, so it IS this attempt's number; adding one here made the
        # history start at 2 and disagree with jobs.attempts.
        attempt = int(job.get("attempts") or 1)
        self._repo.record_attempt(job_id, attempt, "running")
        start_time = time.monotonic()

        # Lease renewal task
        stop_renewal = asyncio.Event()
        renewal_task = asyncio.create_task(
            self._periodic_lease_renewal(job_id, lease_token, stop_renewal)
        )

        try:
            # Validate payload for company_refresh jobs
            if job_type == "company_refresh":
                payload = job.get("payload") or {}
                scopes = payload.get("scopes", [])
                if "financials" in scopes and (not payload.get("company_id") or not payload.get("ticker_symbol")):
                    raise ValueError(f"company_refresh with financials scope missing company_id or ticker_symbol: {payload}")
                if "market_data" in scopes and (not payload.get("company_id") or not payload.get("ticker_symbol")):
                    raise ValueError(f"company_refresh with market_data scope missing company_id or ticker_symbol: {payload}")

            timeout = self._job_timeouts.get(job_type, self._default_timeout)
            try:
                await asyncio.wait_for(handler(job), timeout=timeout)
            except TimeoutError as exc:
                # Re-raise with a message so classify_failure can see it; the
                # bare asyncio timeout carries no text.
                raise TimeoutError(f"job timed out after {timeout}s") from exc
            duration_ms = int((time.monotonic() - start_time) * 1000)

            self._repo.complete_job(job_id, self._worker_id, lease_token)
            self._repo.record_attempt(
                job_id=job_id,
                attempt=attempt,
                status="succeeded",
                duration_ms=duration_ms,
            )
            logger.info(
                "[ENGINE] Job %s (%s) completed in %dms",
                job_id, job_type, duration_ms,
            )

            # Check for accumulated refresh requests (company_refresh jobs only)
            if job_type == "company_refresh":
                j_payload = job.get("payload", {})
                company_id = j_payload.get("company_id")
                if company_id:
                    pending = self._repo.get_unprocessed_refresh_requests(company_id)
                    if pending:
                        merged_scopes: set = set()
                        merged_reasons: set = set()
                        merged_priority = 0
                        for req in pending:
                            merged_scopes.update(req.get("scopes", []))
                            merged_reasons.update(req.get("reasons", []))
                            merged_priority = max(merged_priority, req.get("priority", 50))
                        self._repo.enqueue_job(
                            job_type="company_refresh",
                            dedupe_key=f"company_refresh:{company_id}",
                            resource_type="company",
                            resource_id=str(company_id),
                            payload={
                                "company_id": company_id,
                                "ticker_symbol": j_payload.get("ticker_symbol"),
                                "scopes": sorted(merged_scopes),
                                "reasons": sorted(merged_reasons),
                            },
                            priority=merged_priority,
                        )
                        self._repo.mark_refresh_requests_processed(company_id)
                        logger.info(
                            "[ENGINE] Emitted follow-up company_refresh job for %s "
                            "with scopes=%s",
                            company_id, sorted(merged_scopes),
                        )

        except Exception as e:
            duration_ms = int((time.monotonic() - start_time) * 1000)
            error_str = str(e)[:500]

            category = classify_failure(error_str)
            rules = BACKOFF_RULES.get(category, BACKOFF_RULES["code_exception"])
            backoff = rules["backoff_minutes"] or 0

            new_status = self._repo.fail_job(
                job_id=job_id,
                worker_id=self._worker_id,
                lease_token=lease_token,
                error=f"[{category}] {error_str}",
                backoff_minutes=backoff,
                # The class cap is part of the retry policy; it used to be
                # declared in BACKOFF_RULES and never read, so a
                # "dead letter immediately" class still retried.
                max_attempts_override=rules["max_attempts"],
            )
            self._repo.record_attempt(
                job_id=job_id,
                attempt=attempt,
                status="failed",
                error=error_str,
                duration_ms=duration_ms,
            )
            logger.warning(
                "[ENGINE] Job %s (%s) failed after %dms: %s → %s",
                job_id, job_type, duration_ms, category, new_status,
            )
            if new_status == "dead_letter":
                logger.error(
                    "[ENGINE] Job %s (%s) moved to dead_letter after %d attempts",
                    job_id, job_type, attempt,
                )

        finally:
            stop_renewal.set()
            renewal_task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await renewal_task

    # ========================================================================
    # Worker Pool
    # ========================================================================

    async def run_worker_pool(self, concurrency: int = 5) -> None:
        """
        Run a pool of worker tasks that continuously claim and execute jobs.

        Runs until cancelled.  Designed to be launched as an asyncio task.
        """
        # I30: pool/loop lines live outside execute_job's job scope, so without
        # this they carried the "-" correlation placeholder. Each task copies
        # the current context at creation, so the worker loops inherit this id
        # and then bind their own per-index id on top.
        with debug_trace.bind_trace_id(f"pool-{self._worker_id}", prefix="pool"):
            logger.info(
                "[WORKER_POOL] Starting with concurrency=%d, worker_id=%s",
                concurrency, self._worker_id,
            )
            self._worker_tasks = [
                asyncio.create_task(self._worker_loop(i)) for i in range(concurrency)
            ]
            try:
                await asyncio.gather(*self._worker_tasks)
            except asyncio.CancelledError:
                logger.info("[WORKER_POOL] Shutting down %d workers", concurrency)
                for w in self._worker_tasks:
                    w.cancel()
                await asyncio.gather(*self._worker_tasks, return_exceptions=True)
            finally:
                self._worker_tasks = []

    def request_stop(self) -> None:
        """Stop claiming new jobs. In-flight jobs keep running."""
        self._stopping.set()

    async def stop(self, drain_timeout_seconds: int | None = None) -> int:
        """Stop claiming, drain in-flight jobs, then cancel stragglers.

        Returns the number of workers still running when the deadline expired.
        The previous shutdown path cancelled the pool immediately, so a handler
        was interrupted mid-write and its job stayed ``running`` with a full
        30-minute lease and no attempt recorded.
        """
        budget = WORKER_DRAIN_SECONDS if drain_timeout_seconds is None else drain_timeout_seconds
        self.request_stop()
        tasks = [t for t in self._worker_tasks if not t.done()]
        if not tasks:
            return 0
        logger.info(
            "[WORKER_POOL] Draining %d in-flight worker(s), budget=%ds",
            len(tasks), budget,
        )
        _done, pending = await asyncio.wait(tasks, timeout=budget)
        for t in pending:
            t.cancel()
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)
            logger.warning(
                "[WORKER_POOL] Drain deadline reached; %d worker(s) aborted",
                len(pending),
            )
        return len(pending)

    async def _worker_loop(self, worker_index: int) -> None:
        """Individual worker: repeatedly claim and execute jobs."""
        # I30: the loop's claim/error lines are outside execute_job's job scope.
        # The index is the only per-worker discriminator (self._worker_id is
        # shared by all five loops of one engine), so it is the correlation id.
        with debug_trace.bind_trace_id(f"worker-{worker_index}", prefix="worker"):
            while not self._stopping.is_set():
                try:
                    job = self._repo.claim_job(
                        worker_id=self._worker_id,
                        lease_ttl_minutes=30,
                    )
                    if job:
                        logger.debug(
                            "[WORKER:%d] Claimed job %s (%s)",
                            worker_index, job.get("id"), job.get("job_type"),
                        )
                        await self.execute_job(job)
                    else:
                        # Interruptible idle: a shutdown must not wait out a
                        # 5-second poll sleep.
                        try:
                            await asyncio.wait_for(
                                self._stopping.wait(),
                                timeout=self._claim_poll_interval,
                            )
                        except TimeoutError:
                            pass
                except asyncio.CancelledError:
                    break
                except Exception as e:
                    logger.error(
                        "[WORKER:%d] Error in worker loop: %s",
                        worker_index, e, exc_info=True,
                    )
                    try:
                        await asyncio.wait_for(
                            self._stopping.wait(),
                            timeout=self._claim_poll_interval,
                        )
                    except TimeoutError:
                        pass
            logger.info("[WORKER:%d] Stopped claiming (shutdown requested)", worker_index)

    # ========================================================================
    # Lease Renewal
    # ========================================================================

    async def _periodic_lease_renewal(
        self,
        job_id: str,
        lease_token: str,
        stop_event: asyncio.Event,
        ttl_minutes: int = 30,
    ) -> None:
        """Renew the job lease periodically during execution."""
        try:
            while not stop_event.is_set():
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(
                        asyncio.sleep(self._lease_renewal_interval),
                        timeout=self._lease_renewal_interval + 5,
                    )
                if stop_event.is_set():
                    break
                renewed = self._repo.renew_job_lease(
                    job_id=job_id,
                    worker_id=self._worker_id,
                    lease_token=lease_token,
                    ttl_minutes=ttl_minutes,
                )
                if not renewed:
                    logger.warning(
                        "[LEASE] Failed to renew lease for job %s — may be taken over",
                        job_id,
                    )
        except asyncio.CancelledError:
            pass
        except Exception as e:
            logger.error(f"[LEASE] Renewal error for job {job_id}: {e}")
