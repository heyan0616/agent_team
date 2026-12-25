from __future__ import annotations

import copy
import json
import logging
import os
import re
from pathlib import Path
from typing import Any

import yaml

logger = logging.getLogger("nexus.config")

_PLACEHOLDER = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?::-([^}]*))?\}")
_SECRET_KEYS = {"api_key", "api_key_env", "secret", "password", "token", "authorization", "access_token"}


def repo_root() -> Path:
    return Path(__file__).resolve().parents[3]

try:
    from dotenv import load_dotenv

    # Local convenience: never override variables already exported by the shell.
    _env_file = repo_root() / ".env"
    if _env_file.is_file():
        load_dotenv(_env_file, override=False)
except ImportError:  # optional convenience, configuration still comes from env/files
    pass


def expand_placeholders(value: Any, env: dict[str, str]) -> Any:
    if isinstance(value, str):
        def repl(match: re.Match[str]) -> str:
            key, default = match.group(1), match.group(2)
            if key in env and env[key] != "":
                return env[key]
            return default if default is not None else ""

        return _PLACEHOLDER.sub(repl, value)
    if isinstance(value, dict):
        return {k: expand_placeholders(v, env) for k, v in value.items()}
    if isinstance(value, list):
        return [expand_placeholders(v, env) for v in value]
    return value


def deep_merge(base: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    result = copy.deepcopy(base)
    for key, value in patch.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = deep_merge(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result


def leaf_paths(data: dict[str, Any], prefix: str = "") -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in data.items():
        path = f"{prefix}.{k}" if prefix else k
        if isinstance(v, dict) and v:
            out.update(leaf_paths(v, path))
        else:
            out[path] = v
    return out


def _mask_secrets(data: Any) -> Any:
    if isinstance(data, dict):
        masked = {}
        for k, v in data.items():
            if any(part in k.lower() for part in _SECRET_KEYS) and v not in (None, ""):
                masked[k] = "***redacted***"
            else:
                masked[k] = _mask_secrets(v)
        return masked
    if isinstance(data, list):
        return [_mask_secrets(v) for v in data]
    return data


def _env_bool(value: str) -> bool:
    return str(value).strip().lower() not in ("0", "false", "no", "off")


class ConfigManager:
    """Layered configuration: YAML defaults → env → online preferences → process overrides.

    Secrets are never stored in YAML files; providers reference an environment
    variable *name*. ``effective()`` returns a redacted, source-annotated view.
    """

    SECTIONS = ["app", "models", "storage", "runtime", "scheduler", "safety", "security", "ui"]

    def __init__(
        self,
        workspace_dir: Path,
        config_dir: Path | None = None,
        env: dict[str, str] | None = None,
        overrides: dict[str, Any] | None = None,
    ):
        self.workspace_dir = Path(workspace_dir)
        self.config_dir = Path(config_dir or os.environ.get("AVT_CONFIG_DIR") or repo_root() / "configs")
        self.env = dict(os.environ if env is None else env)
        self.preferences_path = self.workspace_dir / "preferences.json"
        self._data: dict[str, Any] = {}
        self._sources: dict[str, str] = {}
        # A root manager is shared by every App. When an App request is active
        # the same object transparently delegates to a child manager whose
        # prefs live under workspace/tenants/<tenant>/apps/<app>/preferences.json.
        self._root: "ConfigManager" = self
        self._scope_key: tuple[str, str] | None = None
        self._scoped: dict[tuple[str, str], "ConfigManager"] = {}
        self._overrides: dict[str, Any] = copy.deepcopy(overrides or {})
        self.reload()

    def _read_yaml(self, path: Path, section: str | None = None) -> dict[str, Any]:
        with path.open("r", encoding="utf-8") as fh:
            raw = yaml.safe_load(fh) or {}
        expanded = expand_placeholders(raw, self.env)
        if not isinstance(expanded, dict):
            return {}
        # Some deployment files wrap the whole document in a top-level key
        # matching the section name (`runtime: { ... }`).  Unwrap that legacy
        # shape so `config.get("runtime.demo_pacing_ms")` reads the advertised
        # value instead of silently falling back to a hard-coded default.
        if section and isinstance(expanded.get(section), dict):
            inner = dict(expanded[section])
            # Preserve sibling top-level blocks (e.g. `postgres:` next to
            # `storage:`) inside the same section instead of dropping them.
            for key, value in expanded.items():
                if key != section:
                    inner.setdefault(key, value)
            return inner
        return expanded

    def _active(self) -> "ConfigManager":
        """Return the config manager for the active App scope (or self)."""
        try:
            from app.core.tenancy import current_scope
            scope = current_scope()
        except Exception:  # pragma: no cover - defensive import
            scope = None
        if scope is None or scope.is_general:
            return self
        key = (scope.tenant_id, scope.app_id)
        if self._scope_key == key:
            return self
        root = self._root
        child = root._scoped.get(key)
        if child is None:
            from app.core.tenancy import app_root, use_scope
            # Construct the child without letting its own __init__ look up
            # the active scope again (which would recurse forever).
            with use_scope(None):
                child = ConfigManager(root.workspace_dir, root.config_dir, env=root.env, overrides=root._overrides)
            child._root = root
            child._scope_key = key
            child.preferences_path = app_root(root.workspace_dir, scope) / "preferences.json"
            child.reload()
            root._scoped[key] = child
        return child

    def reload(self, overrides: dict[str, Any] | None = None) -> None:
        active = self._active()
        if active is not self:
            return active.reload(overrides)
        if overrides is not None:
            self._overrides = copy.deepcopy(overrides)
        else:
            overrides = self._overrides
        if self._scope_key is not None:
            # App config = global effective config + this App's own preferences.
            root = self._root
            self._data = copy.deepcopy(root._data)
            self._sources = dict(root._sources)
            if self.preferences_path.exists():
                try:
                    prefs = json.loads(self.preferences_path.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    logger.warning("Ignoring unreadable preferences file %s", self.preferences_path)
                    prefs = {}
                if isinstance(prefs, dict):
                    for section, patch in prefs.items():
                        if isinstance(patch, dict):
                            self._data[section] = deep_merge(self._data.get(section, {}), patch)
                            for key in leaf_paths(patch, section):
                                self._sources[key] = "app/preferences.json"
            # A process-level override (used by tests, images and command-line
            # deployments) must win over both global and per-App preferences.
            for section, patch in root._overrides.items():
                if isinstance(patch, dict):
                    self._data[section] = deep_merge(self._data.get(section, {}), patch)
                    for key in leaf_paths(patch, section):
                        self._sources[key] = "process override"
            return
        self._scoped.clear()
        data: dict[str, Any] = {}
        sources: dict[str, str] = {}
        for section in self.SECTIONS:
            path = self.config_dir / f"{section}.yaml"
            part = self._read_yaml(path, section) if path.exists() else {}
            data[section] = part
            for key in leaf_paths(part):
                sources[key] = f"configs/{section}.yaml"
        if self.preferences_path.exists():
            try:
                prefs = json.loads(self.preferences_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                logger.warning("Ignoring unreadable preferences file %s", self.preferences_path)
                prefs = {}
            if isinstance(prefs, dict):
                for section, patch in prefs.items():
                    if isinstance(patch, dict):
                        data[section] = deep_merge(data.get(section, {}), patch)
                        for key in leaf_paths(patch, section):
                            sources[key] = "workspace/preferences.json"

        env_app = data.get("app", {})
        env_overrides: dict[str, Any] = {}
        mapping = {
            "AVT_HOST": ("host", str),
            "AVT_PORT": ("port", int),
            "AVT_LOG_LEVEL": ("log_level", str),
            "AVT_SEED_DEMO": ("seed_demo", lambda v: str(v).lower() not in ("0", "false", "no")),
            "AVT_SEED_DEMO_RUNS": ("seed_demo_runs", lambda v: str(v).lower() not in ("0", "false", "no")),
        }
        for variable, (key, caster) in mapping.items():
            if self.env.get(variable) not in (None, ""):
                try:
                    env_overrides[key] = caster(self.env[variable])
                    sources[f"{key}"] = f"env:{variable}"
                except ValueError:
                    logger.warning("Invalid %s override ignored", variable)
        if env_overrides:
            data["app"] = deep_merge(env_app, env_overrides)
            env_app = data["app"]
        if self.env.get("AVT_SCHEDULER_ENABLED") not in (None, ""):
            enabled = str(self.env["AVT_SCHEDULER_ENABLED"]).lower() not in ("0", "false", "no")
            data.setdefault("scheduler", {})["enabled"] = enabled
            sources["scheduler.enabled"] = "env:AVT_SCHEDULER_ENABLED"
        if self.env.get("AVT_DEMO_PACING_MS") not in (None, ""):
            try:
                data.setdefault("runtime", {})["demo_pacing_ms"] = int(self.env["AVT_DEMO_PACING_MS"])
                sources["runtime.demo_pacing_ms"] = "env:AVT_DEMO_PACING_MS"
            except ValueError:
                logger.warning("Invalid AVT_DEMO_PACING_MS override ignored")
        # Deployment overrides used by the container images.  The local YAML
        # files remain the source of defaults; these variables only change the
        # switches needed to run an API/worker fleet with shared storage.
        deployment_env: dict[str, tuple[str, Any]] = {
            "AVT_ENVIRONMENT": ("app.environment", str),
            "AVT_POSTGRES_ENABLED": ("postgres.enabled", _env_bool),
            "AVT_DEFINITIONS_BACKEND": ("storage.definitions.backend", str),
            "AVT_RUNTIME_EVENTS_BACKEND": ("storage.runtime_events.backend", str),
            "AVT_QUEUE_ENABLED": ("runtime.queue.enabled", _env_bool),
            "AVT_QUEUE_BACKEND": ("runtime.queue.backend", str),
            "AVT_QUEUE_EMBEDDED_WORKER": ("runtime.queue.embedded_worker", _env_bool),
            "AVT_QUEUE_WORKER_CONCURRENCY": ("runtime.queue.worker_concurrency", int),
            "AVT_QUEUE_MAX_CONCURRENT_JOBS": ("runtime.queue.max_concurrent_jobs", int),
            "AVT_REDIS_URL": ("runtime.queue.redis_url", str),
            "AVT_AUTH_ENABLED": ("security.auth_enabled", _env_bool),
            "AVT_AGENT_ENGINE": ("runtime.agent_engine", str),
        }
        for variable, (path, caster) in deployment_env.items():
            raw_value = self.env.get(variable)
            if raw_value in (None, ""):
                continue
            try:
                value = caster(raw_value)
            except ValueError:
                logger.warning("Invalid %s override ignored", variable)
                continue
            cursor = data
            for part in path.split(".")[:-1]:
                if not isinstance(cursor.get(part), dict):
                    cursor[part] = {}
                cursor = cursor[part]
            cursor[path.rsplit(".", 1)[-1]] = value
            sources[path] = f"env:{variable}"
        if overrides:
            for section, patch in overrides.items():
                if isinstance(patch, dict):
                    data[section] = deep_merge(data.get(section, {}), patch)
                    for key in leaf_paths(patch, section):
                        sources[key] = "process override"
        self._data = data
        self._sources = sources

    def get(self, path: str, default: Any = None) -> Any:
        active = self._active()
        if active is not self:
            return active.get(path, default)
        cur: Any = self._data
        for part in path.split("."):
            if not isinstance(cur, dict) or part not in cur:
                return default
            cur = cur[part]
        return cur

    def section(self, name: str) -> dict[str, Any]:
        active = self._active()
        if active is not self:
            return active.section(name)
        value = self._data.get(name, {})
        return copy.deepcopy(value) if isinstance(value, dict) else {}

    def effective(self, redact: bool = True) -> dict[str, Any]:
        active = self._active()
        if active is not self:
            return active.effective(redact=redact)
        data = copy.deepcopy(self._data)
        if redact:
            data = _mask_secrets(data)
        return {"config": data, "sources": self._sources, "config_dir": str(self.config_dir)}

    def resolve_path(self, value: str | Path) -> Path:
        active = self._active()
        if active is not self:
            return active.resolve_path(value)
        p = Path(value)
        if not p.is_absolute():
            p = repo_root() / p
        return p.resolve()

    def update_preferences(self, patch: dict[str, Any]) -> dict[str, Any]:
        """Validate and persist only the small, safe online-configurable surface."""
        active = self._active()
        if active is not self:
            return active.update_preferences(patch)
        allowed = {
            "runtime": {"demo_pacing_ms": int, "max_inline_payload_chars": int, "max_concurrent_runs": int},
            "ui": {"theme": str, "reduce_motion": bool},
        }
        unknown = set(patch) - set(allowed)
        if unknown:
            from app.core.errors import AppError

            raise AppError("config_not_online_editable", "These settings can only be edited in config files", 400, {"keys": sorted(unknown)})
        clean: dict[str, Any] = {}
        for section, values in patch.items():
            if values is None:
                continue
            if not isinstance(values, dict):
                from app.core.errors import AppError

                raise AppError("validation_error", f"Section {section} must be an object", 400)
            extra = set(values) - set(allowed[section])
            if extra:
                from app.core.errors import AppError

                raise AppError(
                    "config_not_online_editable",
                    f"These keys in {section} are not online-editable",
                    400,
                    {"keys": sorted(extra)},
                )
            clean[section] = {}
            for key, value in values.items():
                if section == "runtime" and key == "demo_pacing_ms":
                    try:
                        value = int(value)
                    except (TypeError, ValueError) as exc:
                        raise ValueError("demo_pacing_ms must be an integer") from exc
                    if not 0 <= value <= 5000:
                        raise ValueError("demo_pacing_ms must be between 0 and 5000")
                if section == "runtime" and key == "max_inline_payload_chars":
                    value = int(value)
                    if not 500 <= value <= 200000:
                        raise ValueError("max_inline_payload_chars must be between 500 and 200000")
                if section == "runtime" and key == "max_concurrent_runs":
                    try:
                        value = int(value)
                    except (TypeError, ValueError) as exc:
                        raise ValueError("max_concurrent_runs must be an integer") from exc
                    if not 1 <= value <= 32:
                        raise ValueError("max_concurrent_runs must be between 1 and 32")
                if section == "ui" and key == "theme" and value not in ("dark", "light", "system"):
                    raise ValueError("theme must be dark, light or system")
                if section == "ui" and key == "reduce_motion" and not isinstance(value, bool):
                    raise ValueError("reduce_motion must be boolean")
                clean[section][key] = value
        existing: dict[str, Any] = {}
        if self.preferences_path.exists():
            try:
                loaded = json.loads(self.preferences_path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    existing = loaded
            except ValueError:
                existing = {}
        merged = deep_merge(existing, clean)
        self.preferences_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.preferences_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(merged, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self.preferences_path)
        self.reload()
        return merged

    def providers(self) -> dict[str, Any]:
        return self.get("models.providers", {}) or {}

    def model_profiles(self) -> dict[str, Any]:
        section = self.get("models", {}) or {}
        # `models.yaml` is authored as `{providers: ..., models: ...}`.  When
        # the file has no outer `models:` wrapper, `_read_yaml` unwraps the
        # section to `{<profile-id>: ..., providers: ...}`.  Accept both
        # normalized layouts instead of silently returning an empty profile
        # map (which would drop per-profile models, pricing and parameters).
        nested = section.get("models")
        if isinstance(nested, dict) and nested:
            return nested
        return {
            key: value
            for key, value in section.items()
            if key != "providers" and isinstance(value, dict)
        }

    def provider_for(self, profile: str) -> tuple[str, dict[str, Any], dict[str, Any]]:
        profile_cfg = self.model_profiles().get(profile) or self.model_profiles().get("default_reasoning") or {}
        provider_id = profile_cfg.get("provider", "studio")
        provider_cfg = self.providers().get(provider_id) or {}
        return provider_id, provider_cfg, profile_cfg

    def validate(self) -> None:
        """Raise ValueError for configuration problems that make startup unsafe."""
        allowed_provider_types = {"studio_demo", "openai_compatible"}
        for pid, provider in self.providers().items():
            if not isinstance(provider, dict):
                raise ValueError(f"Provider {pid} must be an object")
            if provider.get("type") not in allowed_provider_types:
                raise ValueError(f"Provider {pid} has unsupported type {provider.get('type')!r}")
            if provider.get("type") == "openai_compatible" and not provider.get("base_url"):
                raise ValueError(f"Provider {pid} needs base_url")
        for mid, profile in self.model_profiles().items():
            if profile.get("provider") not in self.providers():
                raise ValueError(f"Model profile {mid} references unknown provider {profile.get('provider')!r}")
        for section in ("app", "runtime", "scheduler", "safety", "storage"):
            if not isinstance(self.get(section, {}), dict):
                raise ValueError(f"Config section {section} must be an object")
        if not isinstance(self.get("security", {}), dict):
            raise ValueError("Config section security must be an object")
        auth_enabled = self.get("security.auth_enabled", False)
        if not isinstance(auth_enabled, bool):
            raise ValueError("security.auth_enabled must be a boolean")
        tolerance = self.get("security.webhook_tolerance_seconds", 300)
        if not isinstance(tolerance, int) or tolerance < 1:
            raise ValueError("security.webhook_tolerance_seconds must be a positive integer")
        max_runs = self.get("runtime.max_concurrent_runs", 3)
        if not isinstance(max_runs, int) or max_runs < 1:
            raise ValueError("runtime.max_concurrent_runs must be a positive integer")
        for path in self.get("safety.workspace_allowlist", []) or []:
            candidate = self.resolve_path(path)
            if not candidate.exists():
                candidate.mkdir(parents=True, exist_ok=True)
            if not candidate.is_dir():
                raise ValueError(f"Workspace allowlist path is not a directory: {candidate}")
