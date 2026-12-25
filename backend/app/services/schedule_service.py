"""Schedules: validation, crontab/interval/date triggers and process-local jobs."""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.date import DateTrigger
from apscheduler.triggers.interval import IntervalTrigger
from pydantic import BaseModel

from app.core.errors import not_found, validation_error
from app.core.tenancy import Scope, use_scope
from app.core.utils import slugify, utcnow
from app.domain.models import (
    OrchestrationType,
    RunCreate,
    Schedule,
    ScheduleCreate,
)

logger = logging.getLogger("nexus.scheduler")

CRON_FIELDS = {"year", "month", "day", "week", "day_of_week", "hour", "minute", "second"}


def _tz(name: str):
    try:
        return ZoneInfo(name or "Asia/Hong_Kong")
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise validation_error(f"Unknown timezone: {name}") from exc


def _parse_dt(value: Any, tz) -> datetime:
    if isinstance(value, datetime):
        dt = value
    else:
        if not value:
            raise validation_error("trigger_config.run_date is required for a date trigger")
        text = str(value).strip()
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        try:
            dt = datetime.fromisoformat(text)
        except ValueError as exc:
            raise validation_error(f"Invalid run_date (expected ISO-8601): {value}") from exc
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=tz)
    return dt


def build_trigger(schedule: ScheduleCreate | Schedule):
    """Translate a schedule payload into an APScheduler trigger."""
    tz = _tz(getattr(schedule, "timezone", "Asia/Hong_Kong") or "Asia/Hong_Kong")
    cfg = dict(getattr(schedule, "trigger_config", None) or {})
    tt = str(schedule.trigger_type)
    if tt == "date":
        dt = _parse_dt(cfg.get("run_date"), tz)
        return DateTrigger(run_date=dt, timezone=tz)
    if tt == "interval":
        units = ["weeks", "days", "hours", "minutes", "seconds"]
        kwargs = {}
        for unit in units:
            if cfg.get(unit) not in (None, "", 0, "0"):
                try:
                    val = float(cfg[unit])
                except (TypeError, ValueError) as exc:
                    raise validation_error(f"trigger_config.{unit} must be a positive number") from exc
                if val <= 0:
                    raise validation_error(f"trigger_config.{unit} must be a positive number")
                kwargs[unit] = int(val) if float(val).is_integer() else val
        if not kwargs:
            raise validation_error("An interval trigger needs at least one of seconds, minutes, hours, days, weeks")
        try:
            return IntervalTrigger(timezone=tz, **kwargs)
        except Exception as exc:  # noqa: BLE001
            raise validation_error(f"Invalid interval configuration: {exc}") from exc
    if tt == "cron":
        try:
            if cfg.get("cron"):
                text = str(cfg["cron"]).strip()
                parts = text.split()
                if len(parts) != 5:
                    raise ValueError("cron expression must contain five fields (minute hour day month weekday)")
                return CronTrigger.from_crontab(text, timezone=tz)
            kwargs = {k: v for k, v in cfg.items() if k in CRON_FIELDS and v not in (None, "")}
            if not kwargs:
                raise ValueError("provide a cron expression or at least one cron field")
            return CronTrigger(timezone=tz, **kwargs)
        except Exception as exc:  # noqa: BLE001
            raise validation_error(f"Invalid cron configuration: {exc}") from exc
    raise validation_error(f"Unsupported trigger_type: {schedule.trigger_type}")


def compute_next_run(schedule: ScheduleCreate | Schedule, now: datetime | None = None) -> datetime | None:
    trigger = build_trigger(schedule)
    now = now or utcnow()
    tz = _tz(getattr(schedule, "timezone", "Asia/Hong_Kong") or "Asia/Hong_Kong")
    local_now = now.astimezone(tz)
    try:
        nxt = trigger.get_next_fire_time(None, local_now)
    except Exception:  # noqa: BLE001
        nxt = None
    if nxt is None:
        return None
    return nxt.astimezone(timezone.utc)


class ScheduleService:
    def __init__(self, platform: Any) -> None:
        self.platform = platform
        self.store = platform.defs
        self.runs = platform.runs

    # ── read model ─────────────────────────────────────────────────────

    def get(self, schedule_id: str) -> Schedule:
        s = self.store.get("schedules", schedule_id)
        if s is None:
            raise not_found("schedule", schedule_id)
        return self._with_next(s)

    def list(self, *, search: str | None = None, target_type: str | None = None,
             enabled: bool | None = None) -> list[Schedule]:
        items = list(self.store.list("schedules"))
        if search:
            needle = search.lower()
            items = [s for s in items if needle in f"{s.name} {s.description} {s.slug} {s.target_type}".lower()]
        if target_type:
            items = [s for s in items if s.target_type == target_type]
        if enabled is not None:
            items = [s for s in items if bool(s.enabled) == enabled]
        return [self._with_next(s) for s in items]

    def _with_next(self, schedule: Schedule) -> Schedule:
        if not schedule.enabled:
            return schedule.model_copy(update={"next_run_at": None})
        try:
            nxt = compute_next_run(schedule)
        except Exception:  # noqa: BLE001 - a corrupt stored trigger should not kill GET
            nxt = None
        return schedule.model_copy(update={"next_run_at": nxt})

    # ── mutations ──────────────────────────────────────────────────────

    def _validate_target(self, target_type: str, target_id: str) -> None:
        kind = {"agent": "agents", "hive": "hives", "workflow": "workflows"}.get(target_type)
        if kind is None:
            raise validation_error(f"Unsupported schedule target_type: {target_type}")
        target = self.store.get(kind, target_id) or self.store.by_slug(kind, target_id)
        if target is None:
            raise not_found(target_type, target_id)

    def _unique_slug(self, name: str, exclude_id: str | None = None) -> str:
        base = slugify(name) or "schedule"
        existing = {s.slug for s in self.store.list("schedules") if s.id != exclude_id}
        slug = base
        n = 2
        while slug in existing:
            slug = f"{base}-{n}"
            n += 1
        return slug

    def _validate_trigger(self, data: ScheduleCreate, *, for_create: bool = False) -> datetime | None:
        try:
            nxt = compute_next_run(data)
        except Exception as exc:
            from app.core.errors import AppError

            if isinstance(exc, AppError):
                raise
            raise validation_error(f"Invalid schedule trigger: {exc}") from exc
        if for_create and data.trigger_type == "date" and (nxt is None or nxt <= utcnow()):
            raise validation_error("run_date must be in the future")
        return nxt

    def create(self, payload: ScheduleCreate) -> Schedule:
        self._validate_target(payload.target_type, payload.target_id)
        nxt = self._validate_trigger(payload, for_create=True)
        raw = payload.model_dump(mode="json")
        raw["slug"] = self._unique_slug(payload.name)
        raw["next_run_at"] = nxt.isoformat() if nxt else None
        raw.setdefault("last_status", None)
        created = self.store.create("schedules", raw)
        self._sync_scheduler()
        return self._with_next(created)

    def update(self, schedule_id: str, patch: BaseModel | dict[str, Any]) -> Schedule:
        existing = self.store.get("schedules", schedule_id)
        if existing is None:
            raise not_found("schedule", schedule_id)
        changes = patch.model_dump(exclude_unset=True, mode="json") if isinstance(patch, BaseModel) else dict(patch)
        for forbidden in ("id", "created_at", "updated_at", "last_run_at", "last_run_id", "last_status"):
            changes.pop(forbidden, None)
        if "slug" in changes and not changes["slug"]:
            changes.pop("slug")
        elif "slug" in changes and changes["slug"] != existing.slug:
            changes["slug"] = self._unique_slug(str(changes["slug"]), exclude_id=schedule_id)
        merged = existing.model_dump(mode="json")
        merged.update(changes)
        # Ensure `trigger_config` replacement is complete (not shallow mixed).
        if "trigger_config" in changes:
            merged["trigger_config"] = changes["trigger_config"]
        try:
            validated = Schedule.model_validate(merged)
        except Exception as exc:  # noqa: BLE001
            raise validation_error(f"Invalid schedule update: {exc}") from exc
        self._validate_target(validated.target_type, validated.target_id)
        nxt = self._validate_trigger(validated, for_create=False)
        changes["next_run_at"] = nxt.isoformat() if nxt else None
        updated = self.store.update("schedules", schedule_id, changes)
        self._sync_scheduler()
        return self._with_next(updated)

    def delete(self, schedule_id: str) -> Schedule:
        existing = self.store.get("schedules", schedule_id)
        if existing is None:
            raise not_found("schedule", schedule_id)
        if self.platform.scheduler is not None:
            self.platform.scheduler.remove_job(schedule_id)
        return self.store.delete("schedules", schedule_id)

    def _sync_scheduler(self) -> None:
        if self.platform.scheduler is not None and getattr(self.platform.scheduler, "running", False):
            try:
                self.platform.scheduler.sync()
            except Exception:  # noqa: BLE001
                logger.exception("Could not sync scheduler jobs")

    # ── execution ──────────────────────────────────────────────────────

    def active_run_for(self, schedule_id: str):
        for run in self.runs.list():
            if run.source == "schedule" and run.input.get("schedule_id") == schedule_id and not self.platform.run_service.summary(run).is_terminal:
                return run
        return None

    async def run_now(self, schedule_id: str):
        schedule = self.store.get("schedules", schedule_id)
        if schedule is None:
            raise not_found("schedule", schedule_id)
        return await self._start_run(schedule, scheduled_for=utcnow(), source="schedule_manual")

    async def _start_run(self, schedule: Schedule, *, scheduled_for: datetime, source: str = "schedule"):
        target_type = schedule.target_type
        kind = {"agent": "agents", "hive": "hives", "workflow": "workflows"}[target_type]
        target = self.store.get(kind, schedule.target_id) or self.store.by_slug(kind, schedule.target_id)
        if target is None:
            raise not_found(target_type, schedule.target_id)
        orchestration = {"agent": OrchestrationType.AGENT, "hive": OrchestrationType.HIVE, "workflow": OrchestrationType.WORKFLOW}[target_type]
        task = str(schedule.input_template.get("task") or schedule.input_template.get("prompt") or f"Scheduled run: {schedule.name}")
        run_input = {k: v for k, v in schedule.input_template.items() if k not in ("task", "prompt")}
        run_input.update({"schedule_id": schedule.id, "scheduled_for": scheduled_for.isoformat()})
        short = task.replace("\n", " ").strip()
        if len(short) > 60:
            short = short[:57] + "…"
        request = RunCreate(
            orchestration_type=orchestration, target_id=target.id, target_slug=getattr(target, "slug", ""),
            task=task, title=f"{schedule.name}: {short}", input=run_input, source=source,
        )
        run = await self.platform.run_manager.start(request)
        try:
            self.store.update("schedules", schedule.id, {
                "last_run_at": scheduled_for.astimezone(timezone.utc), "last_run_id": run.id,
                "last_status": str(run.status), "next_run_at": None if schedule.trigger_type == "date" else None,
            })
        except Exception:  # noqa: BLE001
            logger.exception("Could not update schedule runtime fields for %s", schedule.id)
        asyncio.create_task(self._watch_run(schedule.id, run.id, retries_left=1 if schedule.failure_policy == "retry" else 0))
        return run

    async def _watch_run(self, schedule_id: str, run_id: str, *, retries_left: int = 0) -> None:
        try:
            run = await self.platform.run_manager.wait_terminal(run_id, timeout=None)
        except Exception:  # noqa: BLE001
            logger.exception("Error waiting for scheduled run %s", run_id)
            return
        status = str(run.status)
        try:
            self.store.update("schedules", schedule_id, {"last_status": status, "last_run_id": run_id})
        except Exception:  # noqa: BLE001
            pass
        if status == "FAILED" and retries_left > 0:
            await asyncio.sleep(1.0)
            schedule = self.store.get("schedules", schedule_id)
            if schedule is None or not schedule.enabled:
                return
            try:
                await self._start_run(schedule, scheduled_for=utcnow(), source="schedule")
            except Exception:  # noqa: BLE001
                logger.exception("Scheduled retry could not start for %s", schedule_id)


class SchedulerRuntime:
    """Small supervisor around AsyncIOScheduler.

    Jobs are intentionally process-local (no external broker) and are restored
    from persisted schedule definitions at startup. Jitter is disabled so the
    displayed next_run_at matches actual fire time.
    """

    def __init__(self, platform: Any) -> None:
        self.platform = platform
        self._scheduler: AsyncIOScheduler | None = None
        self.running = False
        self.started_at: datetime | None = None
        self.last_error: str | None = None
        self.note = "In-process scheduler — jobs run while this server is alive and are re-created on restart."
        self._locks: dict[str, asyncio.Lock] = {}

    async def start(self) -> None:
        if self.running:
            return
        try:
            self._scheduler = AsyncIOScheduler(timezone=timezone.utc, job_defaults={
                "coalesce": True, "max_instances": 1, "misfire_grace_time": 30,
            })
            self._scheduler.start(paused=False)
            self.running = True
            self.started_at = utcnow()
            self.sync()
        except Exception as exc:  # noqa: BLE001
            self.running = False
            self.last_error = str(exc)
            logger.exception("Scheduler could not start")
            raise

    async def shutdown(self) -> None:
        self.running = False
        if self._scheduler is not None:
            try:
                self._scheduler.shutdown(wait=False)
            finally:
                self._scheduler = None
        # Cancel any schedule watcher tasks we own.
        for task in [t for t in asyncio.all_tasks() if t.get_name().startswith("nexus-schedule-watch-")]:
            task.cancel()

    def job_count(self) -> int:
        if self._scheduler is None:
            return 0
        try:
            return len(self._scheduler.get_jobs())
        except Exception:  # noqa: BLE001
            return 0

    def remove_job(self, schedule_id: str) -> None:
        if self._scheduler is None:
            return
        # Schedule ids are globally unique.  Remove every scope-qualified job
        # for this id so an App delete can never leave an orphan timer behind.
        for job in list(self._scheduler.get_jobs()):
            if job.id.startswith("schedule:") and job.id.rsplit(":", 1)[-1] == schedule_id:
                try:
                    self._scheduler.remove_job(job.id)
                except Exception:  # noqa: BLE001
                    pass

    def _scheduled_scopes(self) -> list[Scope | None]:
        """General plus every enabled App — the scheduler is process-wide."""
        scopes: list[Scope | None] = [None]
        security = getattr(self.platform, "security_service", None)
        for app in getattr(getattr(security, "state", None), "apps", []) or []:
            if not getattr(app, "enabled", True) or not getattr(app, "tenant_id", ""):
                continue
            scope = Scope(str(app.tenant_id), str(getattr(app, "app_id", None) or app.id))
            if not scope.is_general and scope not in scopes:
                scopes.append(scope)
        return scopes

    def sync(self) -> None:
        if not self.running or self._scheduler is None:
            return
        desired: set[str] = set()
        # APScheduler jobs have no request context when they fire.  Enumerate
        # each scope explicitly and store it alongside the job so callbacks can
        # restore the same definitions, runs and output directories.
        for scope in self._scheduled_scopes():
            with use_scope(scope):
                for sched in self.platform.defs.list("schedules"):
                    if not sched.enabled:
                        continue
                    job_id = self._job_id(sched.id, sched.tenant_id, sched.app_id)
                    try:
                        trigger = build_trigger(sched)
                        nxt = compute_next_run(sched)
                        if nxt is None:
                            continue
                        # A date trigger in the past should not be scheduled; interval/
                        # cron triggers always yield a future fire time.
                        if sched.trigger_type == "date" and nxt <= utcnow():
                            self.remove_job(sched.id)
                            continue
                        self._scheduler.add_job(
                            self._fire, trigger=trigger, id=job_id, name=f"Schedule: {sched.name}",
                            args=[sched.id, sched.tenant_id, sched.app_id], replace_existing=True,
                        )
                        desired.add(job_id)
                    except Exception as exc:  # noqa: BLE001
                        self.last_error = str(exc)
                        logger.warning("Could not schedule %s: %s", sched.id, exc)
                        self.remove_job(sched.id)
        for job in list(self._scheduler.get_jobs()):
            if job.id.startswith("schedule:") and job.id not in desired:
                try:
                    self._scheduler.remove_job(job.id)
                except Exception:  # noqa: BLE001
                    pass

    @staticmethod
    def _job_id(schedule_id: str, tenant_id: str = "general", app_id: str = "general") -> str:
        return f"schedule:{tenant_id}:{app_id}:{schedule_id}"

    async def _fire(self, schedule_id: str, tenant_id: str = "general", app_id: str = "general") -> None:
        scope = None if (tenant_id == "general" and app_id == "general") else Scope(tenant_id, app_id)
        with use_scope(scope):
            schedule = self.platform.defs.get("schedules", schedule_id)
            if schedule is None or not schedule.enabled:
                return
            svc = self.platform.schedule_service
            active = svc.active_run_for(schedule_id)
            if active is not None:
                if schedule.concurrency_policy == "skip":
                    try:
                        self.platform.defs.update("schedules", schedule_id, {"last_status": "skipped"})
                    except Exception:  # noqa: BLE001
                        pass
                    return
                if schedule.concurrency_policy == "queue":
                    await self.platform.run_manager.wait_terminal(active.id, timeout=None)
            now = utcnow()
            try:
                run = await svc._start_run(schedule, scheduled_for=now, source="schedule")
                logger.info("Schedule %s started run %s", schedule_id, run.id)
            except Exception:  # noqa: BLE001
                self.last_error = "Schedule fire failed"
                logger.exception("Schedule %s failed to start", schedule_id)
                try:
                    self.platform.defs.update("schedules", schedule_id, {"last_status": "error"})
                except Exception:  # noqa: BLE001
                    pass
