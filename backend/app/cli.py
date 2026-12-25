"""Nexus command line entry point: serve, validate and the reserved PG import."""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

from app.core.config import ConfigManager, repo_root
from app.domain.models import TokenCreate
from app.platform import Platform
from app.repositories.postgres import PostgresRepository
from app.services import bootstrap_services


def _set_workspace_env(workspace: str | None) -> None:
    if workspace:
        os.environ["AVT_WORKSPACE_DIR"] = str(workspace)


def _set_agent_engine_env(agent_engine: str | None) -> None:
    if agent_engine:
        os.environ["AVT_AGENT_ENGINE"] = str(agent_engine)


def _validate(workspace: str | None, agent_engine: str | None = None) -> int:
    _set_agent_engine_env(agent_engine)
    platform = Platform(workspace_dir=workspace)
    bootstrap_services(platform, seed=False, start_scheduler=False)
    definitions = platform.defs
    errors: list[dict[str, Any]] = []
    counts: dict[str, int] = {}
    for kind in ("agents", "skills", "tools", "workflows", "hives"):
        items = definitions.list(kind)
        counts[kind] = len(items)
    for workflow in definitions.list("workflows"):
        result = platform.workflow_engine.validate(workflow)
        if not result.get("valid"):
            errors.append({"kind": "workflow", "id": workflow.id, "slug": workflow.slug, "errors": result.get("errors", [])})
    for hive in definitions.list("hives"):
        result = platform.hive_engine.validate(hive)
        if not result.get("valid"):
            errors.append({"kind": "hive", "id": hive.id, "slug": hive.slug, "errors": result.get("errors", [])})
    # Check reference integrity for agent skill/tool references as a usable
    # validation signal without coupling to the model provider.
    for agent in definitions.list("agents"):
        for skill_slug in getattr(agent, "skills", []) or []:
            if definitions.by_slug("skills", skill_slug) is None:
                errors.append({"kind": "agent", "id": agent.id, "slug": agent.slug, "errors": [f"Unknown skill: {skill_slug}"]})
        for tool_slug in getattr(agent, "tools", []) or []:
            if definitions.by_slug("tools", tool_slug) is None:
                errors.append({"kind": "agent", "id": agent.id, "slug": agent.slug, "errors": [f"Unknown tool: {tool_slug}"]})
    print(json.dumps({"workspace": str(platform.workspace), "counts": counts, "valid": not errors, "errors": errors}, indent=2, ensure_ascii=False))
    return 0 if not errors else 1


def _migrate_postgres(args: argparse.Namespace) -> int:
    platform = Platform(workspace_dir=args.workspace)
    repo = PostgresRepository(args.dsn)
    try:
        # The migration source is always the local workspace, even after the
        # config has been switched to PostgreSQL.  Otherwise "migrate" would
        # copy PostgreSQL onto itself and could never seed a fresh database.
        from app.repositories.filesystem import FilesystemDefinitionStore

        source = FilesystemDefinitionStore(platform.workspace)
        plan = repo.import_definition_store(source, dry_run=args.dry_run)
    except Exception as exc:  # noqa: BLE001 - CLI must present a readable failure
        print(f"migrate-postgres failed: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(plan, indent=2, ensure_ascii=False))
    if args.dry_run:
        print("dry-run only: no database connection was opened", file=sys.stderr)
    return 0


def _security_service(workspace: str | None):
    platform = Platform(workspace_dir=workspace)
    bootstrap_services(platform, seed=False, start_scheduler=False)
    return platform


def _create_token(args: argparse.Namespace) -> int:
    platform = _security_service(args.workspace)
    scopes = None
    if args.scopes is not None:
        scopes = [part.strip() for part in args.scopes.split(",") if part.strip()]
    payload = TokenCreate(
        name=args.name,
        user_id=args.user_id,
        workspace_id=args.workspace_id,
        scopes=scopes,
        expires_in_days=args.expires_in_days,
    )
    try:
        created = platform.security_service.create_token(payload)
    except Exception as exc:  # noqa: BLE001 - present a readable CLI failure
        print(f"create-token failed: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(created.model_dump(mode="json"), indent=2, ensure_ascii=False))
    print("This token is shown once. Configure security.auth_enabled=true to enforce it.", file=sys.stderr)
    return 0


def _list_tokens(args: argparse.Namespace) -> int:
    platform = _security_service(args.workspace)
    records = platform.security_service.list_tokens(workspace_id=args.workspace_id)
    print(json.dumps([record.model_dump(mode="json") for record in records], indent=2, ensure_ascii=False))
    return 0


def _revoke_token(args: argparse.Namespace) -> int:
    platform = _security_service(args.workspace)
    try:
        record = platform.security_service.revoke_token(args.token_id)
    except Exception as exc:  # noqa: BLE001
        print(f"revoke-token failed: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(record.model_dump(mode="json"), indent=2, ensure_ascii=False))
    return 0


def _serve(args: argparse.Namespace) -> int:
    _set_workspace_env(args.workspace)
    _set_agent_engine_env(getattr(args, "agent_engine", None))
    if args.workspace:
        os.environ["AVT_WORKSPACE_DIR"] = str(args.workspace)
    if args.no_seed:
        os.environ["AVT_SEED_DEMO"] = "0"
    if args.no_scheduler:
        os.environ["AVT_SCHEDULER_ENABLED"] = "0"
    import uvicorn

    workspace = Path(args.workspace).expanduser().resolve() if args.workspace else Path(
        os.environ.get("AVT_WORKSPACE_DIR") or repo_root() / "workspace"
    )
    config = ConfigManager(workspace)
    host = args.host or os.environ.get("AVT_HOST") or str(config.get("app.host", "127.0.0.1"))
    port = args.port or int(os.environ.get("AVT_PORT") or config.get("app.port", 8000))
    print(f"Crewvane → http://{host}:{port}  (workspace: {workspace})")
    uvicorn.run("app.main:app", host=host, port=port, reload=args.reload, log_level=config.get("app.log_level", "info"))
    return 0


def _mcp_server(args: argparse.Namespace) -> int:
    """Run the read-only Nexus MCP server (stdio by default)."""
    if args.workspace:
        os.environ["AVT_WORKSPACE_DIR"] = str(Path(args.workspace).expanduser().resolve())
    import asyncio

    from app.mcp_server import build_readonly_server
    from app.platform import Platform
    from app.services import bootstrap_services

    if args.transport == "streamable-http" and args.host not in ("127.0.0.1", "localhost", "::1"):
        print("mcp-server HTTP transport is restricted to a loopback host", file=sys.stderr)
        return 2
    platform = Platform(workspace_dir=args.workspace)
    bootstrap_services(platform, seed=False, start_scheduler=False)
    server = build_readonly_server(platform, workspace_id=args.workspace_id)

    async def run() -> None:
        try:
            if args.transport == "streamable-http":
                await server.run_streamable_http_async(
                    host=args.host, port=args.port, streamable_http_path=args.path,
                )
            else:
                await server.run_stdio_async()
        finally:
            await platform.shutdown()

    asyncio.run(run())
    return 0


def _worker(args: argparse.Namespace) -> int:
    """Run a dedicated queue worker (no HTTP listener)."""
    import asyncio
    import signal

    if args.workspace:
        os.environ["AVT_WORKSPACE_DIR"] = str(Path(args.workspace).expanduser().resolve())
    _set_agent_engine_env(getattr(args, "agent_engine", None))
    platform = Platform(workspace_dir=args.workspace)
    if not bool(platform.config.get("runtime.queue.enabled", False)):
        print(
            "Queue mode is disabled. Enable runtime.queue.enabled=true in configs/runtime.yaml first.",
            file=sys.stderr,
        )
        return 2
    if platform.queue_worker is None or platform.queue is None:
        print("Queue backend could not be constructed; check runtime.queue.* configuration.", file=sys.stderr)
        return 2
    bootstrap_services(platform, seed=False, start_scheduler=False)
    worker = platform.queue_worker

    async def run() -> None:
        loop = asyncio.get_running_loop()
        stop = asyncio.Event()
        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                loop.add_signal_handler(sig, stop.set)
            except (NotImplementedError, RuntimeError):
                pass
        await worker.start()
        print(
            json.dumps({
                "worker": worker.worker_id,
                "queue": platform.queue.backend,
                "workspace": str(platform.workspace),
                "status": "started",
            }, ensure_ascii=False),
            flush=True,
        )
        try:
            await stop.wait()
        finally:
            await worker.stop(graceful=True)
            print(json.dumps({"worker": worker.worker_id, "status": "drained"}), flush=True)
            await platform.shutdown()

    try:
        asyncio.run(run())
    except KeyboardInterrupt:
        return 130
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="nexus", description="Crewvane — Virtual Team OS (Phase 1)")
    sub = parser.add_subparsers(dest="command", required=True)

    serve = sub.add_parser("serve", help="Run the API + built SPA")
    serve.add_argument("--host", default=None)
    serve.add_argument("--port", type=int, default=None)
    serve.add_argument("--workspace", default=None, help="Workspace directory (default: ./workspace)")
    serve.add_argument("--reload", action="store_true")
    serve.add_argument("--no-seed", action="store_true")
    serve.add_argument("--no-scheduler", action="store_true")
    serve.add_argument(
        "--agent-engine",
        choices=["native", "copilot"],
        default=None,
        help="Global agent engine for this process (default: runtime.agent_engine)",
    )

    validate = sub.add_parser("validate", help="Validate definitions and references in the workspace")
    validate.add_argument("--workspace", default=None)
    validate.add_argument("--agent-engine", choices=["native", "copilot"], default=None)

    migrate = sub.add_parser("migrate-postgres", help="Validate/local import plan for the reserved PostgreSQL schema")
    migrate.add_argument("--dry-run", action="store_true", help="Print the import plan without connecting")
    migrate.add_argument("--dsn", default=None, help="PostgreSQL DSN (default: DATABASE_URL)")
    migrate.add_argument("--workspace", default=None)

    create_token = sub.add_parser("create-token", help="Bootstrap an API token (shown once) for an admin or member")
    create_token.add_argument("--workspace", default=None, help="Data workspace directory (not the workspace_id)")
    create_token.add_argument("--name", default="CLI token")
    create_token.add_argument("--user-id", default=None)
    create_token.add_argument("--workspace-id", default=None, help="Security workspace id (default ws_default)")
    create_token.add_argument("--scopes", default=None, help="Comma-separated: read,write,run,security:manage")
    create_token.add_argument("--expires-in-days", type=int, default=30)

    list_tokens = sub.add_parser("list-tokens", help="List token metadata (never the secret)")
    list_tokens.add_argument("--workspace", default=None)
    list_tokens.add_argument("--workspace-id", default=None)

    revoke_token = sub.add_parser("revoke-token", help="Revoke a token by id")
    revoke_token.add_argument("token_id")
    revoke_token.add_argument("--workspace", default=None)

    mcp_server = sub.add_parser(
        "mcp-server", help="Run the read-only Crewvane MCP server (stdio by default)",
    )
    mcp_server.add_argument("--workspace", default=None, help="Data workspace directory")
    mcp_server.add_argument("--workspace-id", default="ws_default", help="Security workspace id")
    mcp_server.add_argument(
        "--transport", choices=["stdio", "streamable-http"], default="stdio",
        help="MCP transport (HTTP is loopback-only)",
    )
    mcp_server.add_argument("--host", default="127.0.0.1")
    mcp_server.add_argument("--port", type=int, default=8765)
    mcp_server.add_argument("--path", default="/mcp")

    worker = sub.add_parser("worker", help="Run a dedicated durable queue worker (requires runtime.queue.enabled)")
    worker.add_argument("--workspace", default=None, help="Data workspace directory")
    worker.add_argument("--agent-engine", choices=["native", "copilot"], default=None)

    # Compatibility: `nexus` / `nexus --help` show help but no required error.
    parser.set_defaults(_parser=parser)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "serve":
        return _serve(args)
    if args.command == "validate":
        return _validate(args.workspace, args.agent_engine)
    if args.command == "migrate-postgres":
        return _migrate_postgres(args)
    if args.command == "create-token":
        return _create_token(args)
    if args.command == "list-tokens":
        return _list_tokens(args)
    if args.command == "revoke-token":
        return _revoke_token(args)
    if args.command == "mcp-server":
        return _mcp_server(args)
    if args.command == "worker":
        return _worker(args)
    parser.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
