"""In-process / standalone worker consuming durable queue jobs."""
from __future__ import annotations

import asyncio
import logging
import os
import socket
import uuid
from collections.abc import Awaitable, Callable
from typing import Any

from app.core.tenancy import GENERAL_SCOPE, Scope, use_scope
from app.runtime.job_queue import JobQueue, QueueJob

logger = logging.getLogger("nexus.queue.worker")


class QueueWorker:
    """Poll a JobQueue, run at most N jobs locally, renew leases and drain.

    ``handler`` defaults to ``RunManager.execute_queued``. Tests may inject a
    callable to exercise retry/drain without a full run.
    """

    def __init__(
        self,
        platform: Any,
        *,
        queue: JobQueue | None = None,
        handler: Callable[[QueueJob], Awaitable[Any]] | None = None,
        worker_id: str | None = None,
    ) -> None:
        self.platform = platform
        self.queue = queue or getattr(platform, "queue", None)
        self.config = platform.config
        self.handler = handler
        self.worker_id = worker_id or f"{socket.gethostname()}:{os.getpid()}:{uuid.uuid4().hex[:8]}"
        self.lease_seconds = max(1.0, float(self.config.get("runtime.queue.lease_seconds", 30)))
        self.heartbeat_seconds = max(
            0.2,
            min(
                self.lease_seconds / 3.0,
                float(self.config.get("runtime.queue.heartbeat_seconds", self.lease_seconds / 3.0)),
            ),
        )
        self.poll_interval = max(0.01, float(self.config.get("runtime.queue.poll_interval_ms", 50)) / 1000.0)
        self.retry_delay = max(0.0, float(self.config.get("runtime.queue.retry_delay_seconds", 0.5)))
        self.drain_timeout = max(0.0, float(self.config.get("runtime.queue.drain_timeout_seconds", 30)))
        self.local_limit = max(
            1,
            int(self.config.get("runtime.queue.worker_concurrency", self.config.get("runtime.max_concurrent_runs", 3))),
        )
        raw_global = int(self.config.get("runtime.queue.max_concurrent_jobs", 0) or 0)
        self.global_limit = raw_global if raw_global > 0 else None
        self._stop = asyncio.Event()
        self._loop_task: asyncio.Task | None = None
        self._active: dict[str, asyncio.Task] = {}
        self._lease_lost: set[str] = set()
        self._handled = 0
        self._failed_attempts = 0
        self._claimed = 0

    @property
    def active_jobs(self) -> list[str]:
        return list(self._active)

    @property
    def running(self) -> bool:
        return bool(self._loop_task and not self._loop_task.done())

    async def start(self) -> None:
        if self.queue is None:
            raise RuntimeError("A queue is required before starting a worker")
        if self.running:
            return
        self._stop.clear()
        self._loop_task = asyncio.create_task(self._run(), name=f"nexus-worker-{self.worker_id}")

    async def _run(self) -> None:
        logger.info("Queue worker %s started (queue=%s)", self.worker_id, self.queue.backend)
        while not self._stop.is_set():
            try:
                await self._tick()
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - keep worker alive
                logger.exception("Queue worker tick failed")
            if self._stop.is_set():
                break
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=self.poll_interval)
            except asyncio.TimeoutError:
                pass

    async def _tick(self) -> None:
        capacity = self.local_limit - len(self._active)
        if capacity <= 0 or self._stop.is_set():
            return
        jobs = await self.queue.claim(
            self.worker_id,
            limit=capacity,
            lease_seconds=self.lease_seconds,
            concurrency_limit=self.global_limit,
        )
        for job in jobs:
            if self._stop.is_set():
                await self.queue.release(job.id, self.worker_id, "Worker is draining")
                continue
            self._claimed += 1
            task = asyncio.create_task(self._run_job(job), name=f"nexus-job-{job.id}")
            self._active[job.id] = task
            task.add_done_callback(lambda _task, job_id=job.id: self._active.pop(job_id, None))

    async def _heartbeat_loop(self, job: QueueJob) -> None:
        while True:
            await asyncio.sleep(self.heartbeat_seconds)
            try:
                ok = await self.queue.heartbeat(job.id, self.worker_id, self.lease_seconds)
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001
                logger.exception("Heartbeat failed for job %s", job.id)
                continue
            if not ok:
                logger.warning("Lease lost for job %s; cancelling its execution task", job.id)
                self._lease_lost.add(job.id)
                task = self._active.get(job.id)
                if task is not None:
                    task.cancel()
                return

    async def _run_job(self, job: QueueJob) -> None:
        hb_task = asyncio.create_task(self._heartbeat_loop(job), name=f"nexus-heartbeat-{job.id}")
        run = self.platform.runs.get(job.run_id) if job.run_id else None
        scope = Scope(getattr(run, "tenant_id", GENERAL_SCOPE), getattr(run, "app_id", GENERAL_SCOPE)) if run else None
        try:
            with use_scope(None if scope is None or scope.is_general else scope):
                if self.handler is not None:
                    await self.handler(job)
                else:
                    runner = getattr(self.platform.run_manager, "execute_queued", None)
                    if runner is None:
                        raise RuntimeError("RunManager.execute_queued is unavailable")
                    await runner(job.run_id)
            if job.id in self._lease_lost:
                return
            completed = await self.queue.complete(job.id, self.worker_id)
            if completed:
                self._handled += 1
            else:
                logger.warning("Job %s could not be completed (lease lost)", job.id)
        except asyncio.CancelledError:
            # Drain, process shutdown, or lease loss. Release only succeeds when
            # this worker still owns the lease; a re-claim is then immediate.
            try:
                await self.queue.release(job.id, self.worker_id, "Worker stopped before completion")
            except Exception:  # noqa: BLE001
                logger.exception("Could not release cancelled job %s", job.id)
            raise
        except Exception as exc:  # noqa: BLE001 - report through durable queue retry
            self._failed_attempts += 1
            logger.exception("Job %s handler failed", job.id)
            try:
                outcome = await self.queue.fail(
                    job.id, self.worker_id, f"{type(exc).__name__}: {exc}", retry_delay=self.retry_delay,
                )
                logger.warning("Job %s failed: outcome=%s", job.id, outcome or "lease_not_owned")
            except Exception:  # noqa: BLE001
                logger.exception("Could not report failure for job %s", job.id)
        finally:
            hb_task.cancel()
            try:
                await hb_task
            except (asyncio.CancelledError, Exception):  # noqa: B014
                pass

    async def stop(self, *, graceful: bool = True) -> None:
        """Stop claiming; wait for active jobs (or cancel) and release leases."""
        self._stop.set()
        if self._loop_task is not None:
            try:
                await asyncio.wait_for(asyncio.shield(self._loop_task), timeout=max(1.0, self.poll_interval * 4 + 1))
            except asyncio.TimeoutError:
                self._loop_task.cancel()
                await asyncio.gather(self._loop_task, return_exceptions=True)
            except Exception:  # noqa: BLE001
                pass
            self._loop_task = None
        if graceful and self._active:
            try:
                await asyncio.wait_for(
                    asyncio.gather(*list(self._active.values()), return_exceptions=True),
                    timeout=self.drain_timeout,
                )
            except asyncio.TimeoutError:
                logger.warning("Graceful drain timed out with active jobs: %s", list(self._active))
        remaining = [task for task in list(self._active.values()) if not task.done()]
        for task in remaining:
            task.cancel()
        if remaining:
            await asyncio.gather(*remaining, return_exceptions=True)
        self._active.clear()

    async def wait_idle(self, timeout: float = 10.0) -> None:
        """Wait until no local job is active (useful for tests/operators)."""
        await asyncio.wait_for(
            asyncio.gather(*list(self._active.values()), return_exceptions=True), timeout=timeout,
        )

    def snapshot(self) -> dict[str, Any]:
        return {
            "worker_id": self.worker_id,
            "running": self.running,
            "active": len(self._active),
            "local_limit": self.local_limit,
            "global_limit": self.global_limit,
            "claimed": self._claimed,
            "handled": self._handled,
            "failed_attempts": self._failed_attempts,
            "lease_seconds": self.lease_seconds,
        }
