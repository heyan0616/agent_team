"""Optional Redis job queue with atomic Lua claim/lease semantics.

Redis keeps every job as a JSON string plus sorted-set/set indexes.  All
state transitions are single Lua scripts so multiple worker processes cannot
claim the same lease or lose a sequence of updates.  The run repository stays
the source of truth for run state; this module only delivers ``run.execute``
tokens.
"""
from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from typing import Any

from app.core.errors import AppError
from app.core.utils import new_id
from app.runtime.job_queue import STATUSES, JobQueue, QueueJob, resolve_queue_scope

UTC = timezone.utc

# Shared Lua snippets.  The scripts receive ``prefix`` as ARGV[1] and compute
# their own keys: standalone Redis only (no Redis Cluster cross-slot access).
_ENQUEUE = """
local p = ARGV[1]
local id = ARGV[2]
if ARGV[5] ~= '' then
  local existing = redis.call('HGET', p .. ':idem', ARGV[5])
  if existing then
    local raw = redis.call('GET', p .. ':job:' .. existing)
    if raw then return {0, existing, raw} end
  end
end
redis.call('SET', p .. ':job:' .. id, ARGV[7])
redis.call('ZADD', p .. ':queued', ARGV[3], id)
redis.call('ZADD', p .. ':index', ARGV[4], id)
if ARGV[5] ~= '' then redis.call('HSET', p .. ':idem', ARGV[5], id) end
if ARGV[6] ~= '' then
  redis.call('HSET', p .. ':run', ARGV[6], id)
  redis.call('SADD', p .. ':runjobs:' .. ARGV[6], id)
end
return {1, id, ARGV[7]}
"""

_CLAIM = """
local p = ARGV[1]
local now = tonumber(ARGV[2])
local limit = tonumber(ARGV[3])
local lease_ms = tonumber(ARGV[4])
local worker = ARGV[5]
local concern = tonumber(ARGV[6])
local now_iso = ARGV[7]
local lease_iso = ARGV[8]
local expired = redis.call('ZRANGEBYSCORE', p .. ':leased', '-inf', now)
for _, id in ipairs(expired) do
  local raw = redis.call('GET', p .. ':job:' .. id)
  redis.call('ZREM', p .. ':leased', id)
  if raw then
    local job = cjson.decode(raw)
    if job.status == 'leased' then
      job.updated_at = now_iso
      job.lease_owner = nil
      job.lease_expires_at = nil
      if tonumber(job.attempts) >= tonumber(job.max_attempts) then
        job.status = 'failed'
        job.error = 'Lease expired before the job completed'
        job.finished_at = now_iso
        redis.call('SET', p .. ':job:' .. id, cjson.encode(job))
        redis.call('SADD', p .. ':status:failed', id)
      else
        job.status = 'queued'
        job.available_at = now_iso
        redis.call('SET', p .. ':job:' .. id, cjson.encode(job))
        redis.call('ZADD', p .. ':queued', now, id)
      end
    end
  end
end
if concern > 0 then
  local current = redis.call('ZCARD', p .. ':leased')
  if current >= concern then return {} end
  if limit > concern - current then limit = concern - current end
end
if limit <= 0 then return {} end
local ids = redis.call('ZRANGEBYSCORE', p .. ':queued', '-inf', now, 'LIMIT', 0, limit)
local out = {}
for _, id in ipairs(ids) do
  local raw = redis.call('GET', p .. ':job:' .. id)
  if raw then
    local job = cjson.decode(raw)
    job.attempts = (tonumber(job.attempts) or 0) + 1
    job.status = 'leased'
    job.lease_owner = worker
    job.lease_expires_at = lease_iso
    job.updated_at = now_iso
    redis.call('SET', p .. ':job:' .. id, cjson.encode(job))
    redis.call('ZREM', p .. ':queued', id)
    redis.call('ZADD', p .. ':leased', now + lease_ms, id)
    table.insert(out, id)
  else
    redis.call('ZREM', p .. ':queued', id)
  end
end
return out
"""

_HEARTBEAT = """
local p = ARGV[1]
local id = ARGV[2]
local now = tonumber(ARGV[3])
local lease_ms = tonumber(ARGV[4])
local worker = ARGV[5]
local now_iso = ARGV[6]
local expires_iso = ARGV[7]
local raw = redis.call('GET', p .. ':job:' .. id)
if not raw then return 0 end
local job = cjson.decode(raw)
if job.status ~= 'leased' or job.lease_owner ~= worker then return 0 end
local expires = now + lease_ms
job.lease_expires_at = expires_iso
job.updated_at = now_iso
redis.call('SET', p .. ':job:' .. id, cjson.encode(job))
redis.call('ZADD', p .. ':leased', expires, id)
return 1
"""

_COMPLETE = """
local p = ARGV[1]
local id = ARGV[2]
local worker = ARGV[3]
local iso = ARGV[4]
local raw = redis.call('GET', p .. ':job:' .. id)
if not raw then return 0 end
local job = cjson.decode(raw)
if job.status ~= 'leased' or job.lease_owner ~= worker then return 0 end
job.status = 'completed'
job.updated_at = iso
job.finished_at = iso
job.lease_owner = nil
job.lease_expires_at = nil
redis.call('SET', p .. ':job:' .. id, cjson.encode(job))
redis.call('ZREM', p .. ':leased', id)
redis.call('SADD', p .. ':status:completed', id)
return 1
"""

_FAIL = """
local p = ARGV[1]
local id = ARGV[2]
local worker = ARGV[3]
local error_text = ARGV[4]
local now = tonumber(ARGV[5])
local retry_ms = tonumber(ARGV[6])
local iso = ARGV[7]
local retry_iso = ARGV[8]
local raw = redis.call('GET', p .. ':job:' .. id)
if not raw then return '' end
local job = cjson.decode(raw)
if job.status ~= 'leased' or job.lease_owner ~= worker then return '' end
job.error = string.sub(error_text, 1, 2000)
job.updated_at = iso
job.lease_owner = nil
job.lease_expires_at = nil
redis.call('ZREM', p .. ':leased', id)
if tonumber(job.attempts) >= tonumber(job.max_attempts) then
  job.status = 'failed'
  job.finished_at = iso
  redis.call('SET', p .. ':job:' .. id, cjson.encode(job))
  redis.call('SADD', p .. ':status:failed', id)
  return 'failed'
end
job.status = 'queued'
job.available_at = retry_iso
redis.call('SET', p .. ':job:' .. id, cjson.encode(job))
redis.call('ZADD', p .. ':queued', now + retry_ms, id)
return 'queued'
"""

_RELEASE = """
local p = ARGV[1]
local id = ARGV[2]
local worker = ARGV[3]
local error_text = ARGV[4]
local iso = ARGV[5]
local now = tonumber(ARGV[6])
local raw = redis.call('GET', p .. ':job:' .. id)
if not raw then return 0 end
local job = cjson.decode(raw)
if job.status ~= 'leased' or job.lease_owner ~= worker then return 0 end
job.status = 'queued'
job.updated_at = iso
job.available_at = iso
if error_text ~= '' then job.error = string.sub(error_text, 1, 2000) end
job.lease_owner = nil
job.lease_expires_at = nil
redis.call('SET', p .. ':job:' .. id, cjson.encode(job))
redis.call('ZREM', p .. ':leased', id)
redis.call('ZADD', p .. ':queued', now, id)
return 1
"""

_CANCEL_FOR_RUN = """
local p = ARGV[1]
local run_id = ARGV[2]
local iso = ARGV[3]
local ids = redis.call('SMEMBERS', p .. ':runjobs:' .. run_id)
local count = 0
for _, id in ipairs(ids) do
  local raw = redis.call('GET', p .. ':job:' .. id)
  if raw then
    local job = cjson.decode(raw)
    if job.status == 'queued' or job.status == 'leased' then
      job.status = 'cancelled'
      job.updated_at = iso
      job.finished_at = iso
      job.lease_owner = nil
      job.lease_expires_at = nil
      if job.error == nil then job.error = 'Run cancelled' end
      redis.call('SET', p .. ':job:' .. id, cjson.encode(job))
      redis.call('ZREM', p .. ':queued', id)
      redis.call('ZREM', p .. ':leased', id)
      redis.call('SADD', p .. ':status:cancelled', id)
      count = count + 1
    end
  end
end
return count
"""


def _now_ms() -> int:
    return int(time.time() * 1000)


def _iso_now() -> str:
    return datetime.now(UTC).isoformat()


def _job_from_raw(raw: Any) -> QueueJob | None:
    if raw is None:
        return None
    if isinstance(raw, bytes):
        raw = raw.decode()
    data = json.loads(raw)
    data.setdefault("payload", {})
    for field in ("attempts", "max_attempts"):
        data[field] = int(data.get(field) or 0)
    known = set(QueueJob.__dataclass_fields__)
    data = {key: value for key, value in data.items() if key in known}
    for field in (
        "idempotency_key", "available_at", "lease_owner", "lease_expires_at",
        "error", "created_at", "updated_at", "finished_at",
    ):
        data.setdefault(field, None)
    data.setdefault("tenant_id", "general")
    data.setdefault("app_id", "general")
    return QueueJob(**data)


class RedisJobQueue(JobQueue):
    backend = "redis"

    def __init__(self, url: str, prefix: str = "nexus:queue", client: Any | None = None) -> None:
        if not url and client is None:
            raise AppError("queue_unavailable", "Redis queue selected but runtime.queue.redis_url is empty", 503)
        if client is None:
            try:
                import redis.asyncio as aioredis
            except ImportError as exc:  # pragma: no cover - optional dependency
                raise AppError(
                    "queue_unavailable",
                    "Redis queue requires the optional redis package (uv sync --extra redis)",
                    503,
                ) from exc
            self.client = aioredis.Redis.from_url(url, decode_responses=True)
        else:
            self.client = client
        self.url = url
        self.prefix = prefix.rstrip(":")

    async def _eval(self, script: str, *args: Any) -> Any:
        return await self.client.eval(script, 0, *[str(a) for a in args])

    async def enqueue(
        self, kind: str, run_id: str = "", *, payload: dict[str, Any] | None = None,
        idempotency_key: str | None = None, max_attempts: int | None = None,
        available_at: datetime | None = None,
        tenant_id: str | None = None, app_id: str | None = None,
    ) -> tuple[QueueJob, bool]:
        tenant_id, app_id = resolve_queue_scope(tenant_id, app_id)
        if available_at is not None:
            if available_at.tzinfo is None:
                available_at = available_at.replace(tzinfo=UTC)
            available_ms = int(available_at.timestamp() * 1000)
        else:
            available_ms = _now_ms()
        now_ms = _now_ms()
        job_id = new_id("job")
        now = datetime.fromtimestamp(now_ms / 1000, tz=UTC)
        job = QueueJob(
            id=job_id,
            kind=kind,
            run_id=run_id,
            payload=payload or {},
            status="queued",
            attempts=0,
            max_attempts=max(1, int(max_attempts or 3)),
            idempotency_key=idempotency_key,
            available_at=datetime.fromtimestamp(available_ms / 1000, tz=UTC).isoformat(),
            lease_owner=None,
            lease_expires_at=None,
            error=None,
            created_at=now.isoformat(),
            updated_at=now.isoformat(),
            finished_at=None,
            tenant_id=tenant_id,
            app_id=app_id,
        )
        raw = json.dumps(job.as_dict(), ensure_ascii=False)
        # The Redis idempotency hash stores one entry per client key.  Include
        # the scope so the same key in two Apps cannot suppress the second job.
        scoped_idempotency_key = (
            f"{tenant_id}:{app_id}:{idempotency_key}" if idempotency_key else ""
        )
        result = await self._eval(
            _ENQUEUE,
            self.prefix,
            job.id,
            available_ms,
            now_ms,
            scoped_idempotency_key,
            run_id,
            raw,
        )
        created = int(result[0]) == 1
        result_raw = result[2] if len(result) > 2 else None
        stored = _job_from_raw(result_raw)
        if stored is None:
            stored = await self.get(str(result[1]))
        assert stored is not None
        return stored, created

    async def claim(
        self, worker_id: str, *, limit: int = 1, lease_seconds: float = 30.0,
        concurrency_limit: int | None = None,
    ) -> list[QueueJob]:
        now_ms = _now_ms()
        lease_ms = max(1, int(lease_seconds * 1000))
        now_iso = datetime.fromtimestamp(now_ms / 1000, tz=UTC).isoformat()
        lease_iso = datetime.fromtimestamp((now_ms + lease_ms) / 1000, tz=UTC).isoformat()
        ids = await self._eval(
            _CLAIM,
            self.prefix,
            now_ms,
            max(1, int(limit)),
            lease_ms,
            worker_id,
            int(concurrency_limit or 0),
            now_iso,
            lease_iso,
        )
        jobs: list[QueueJob] = []
        for job_id in ids or []:
            job = await self.get(str(job_id))
            if job is not None:
                jobs.append(job)
        return jobs

    async def heartbeat(self, job_id: str, worker_id: str, lease_seconds: float = 30.0) -> bool:
        now_ms = _now_ms()
        lease_ms = max(1, int(lease_seconds * 1000))
        now_iso = datetime.fromtimestamp(now_ms / 1000, tz=UTC).isoformat()
        expires_iso = datetime.fromtimestamp((now_ms + lease_ms) / 1000, tz=UTC).isoformat()
        result = await self._eval(
            _HEARTBEAT, self.prefix, job_id, now_ms, lease_ms, worker_id, now_iso, expires_iso,
        )
        return bool(int(result or 0))

    async def complete(self, job_id: str, worker_id: str) -> bool:
        result = await self._eval(_COMPLETE, self.prefix, job_id, worker_id, _iso_now())
        return bool(int(result or 0))

    async def fail(
        self, job_id: str, worker_id: str, error: str, *, retry_delay: float = 0.0,
    ) -> str:
        now_ms = _now_ms()
        retry_ms = max(0, int(retry_delay * 1000))
        now_iso = datetime.fromtimestamp(now_ms / 1000, tz=UTC).isoformat()
        retry_iso = datetime.fromtimestamp((now_ms + retry_ms) / 1000, tz=UTC).isoformat()
        result = await self._eval(
            _FAIL, self.prefix, job_id, worker_id, error, now_ms,
            retry_ms, now_iso, retry_iso,
        )
        return str(result or "")

    async def release(self, job_id: str, worker_id: str, error: str | None = None) -> bool:
        result = await self._eval(
            _RELEASE, self.prefix, job_id, worker_id, error or "", _iso_now(), _now_ms(),
        )
        return bool(int(result or 0))

    async def cancel_for_run(self, run_id: str) -> int:
        result = await self._eval(_CANCEL_FOR_RUN, self.prefix, run_id, _iso_now())
        return int(result or 0)

    async def get(self, job_id: str) -> QueueJob | None:
        raw = await self.client.get(f"{self.prefix}:job:{job_id}")
        return _job_from_raw(raw)

    async def get_by_run(self, run_id: str) -> QueueJob | None:
        job_id = await self.client.hget(f"{self.prefix}:run", run_id)
        if not job_id:
            return None
        return await self.get(str(job_id))

    async def list_jobs(self, status: str | None = None, limit: int = 100) -> list[QueueJob]:
        if status in ("queued", "leased"):
            ids = await self.client.zrange(f"{self.prefix}:{status}", 0, -1)
        elif status in ("completed", "failed", "cancelled"):
            ids = list(await self.client.smembers(f"{self.prefix}:status:{status}"))
        elif status is None:
            ids = await self.client.zrevrange(f"{self.prefix}:index", 0, max(0, int(limit)) - 1)
        else:
            return []
        jobs: list[QueueJob] = []
        for job_id in ids or []:
            job = await self.get(str(job_id))
            if job is not None:
                jobs.append(job)
        jobs.sort(key=lambda job: job.created_at or "", reverse=True)
        return jobs[: max(0, int(limit))]

    async def stats(self) -> dict[str, Any]:
        queued = int(await self.client.zcard(f"{self.prefix}:queued"))
        leased = int(await self.client.zcard(f"{self.prefix}:leased"))
        counts = {"queued": queued, "leased": leased}
        for status in ("completed", "failed", "cancelled"):
            counts[status] = int(await self.client.scard(f"{self.prefix}:status:{status}"))
        oldest_ids = await self.client.zrange(f"{self.prefix}:queued", 0, 0)
        oldest = await self.get(str(oldest_ids[0])) if oldest_ids else None
        expired = int(await self.client.zcount(f"{self.prefix}:leased", "-inf", _now_ms()))
        return {
            "backend": self.backend,
            "counts": {status: counts.get(status, 0) for status in STATUSES},
            "pending": queued,
            "leased": leased,
            "expired_leases": expired,
            "oldest_queued_at": oldest.created_at if oldest else None,
        }

    async def close(self) -> None:
        close = getattr(self.client, "aclose", None) or getattr(self.client, "close", None)
        if close is not None:
            await close()
