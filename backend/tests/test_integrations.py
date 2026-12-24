"""Phase 2D: signed webhooks, MCP discovery/import and the read-only MCP server."""
from __future__ import annotations

import asyncio
import json
import stat
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from app.mcp_server import build_readonly_server
from app.services.webhook_service import sign_webhook
from conftest import API, edge, linear_workflow, node


def _post_signed(
    env, trigger_id: str, secret: str, body: bytes, *, timestamp: int | None = None,
    signature: str | None = None,
):
    ts = int(time.time()) if timestamp is None else timestamp
    headers = {
        "Content-Type": "application/json",
        "X-Nexus-Timestamp": str(ts),
    }
    if signature is not None:
        headers["X-Nexus-Signature"] = signature
    elif secret:
        headers["X-Nexus-Signature"] = sign_webhook(secret, str(ts), body)
    return env.client.post(
        f"{API}/webhooks/inbound/{trigger_id}", content=body, headers=headers,
    )


class _Receiver:
    """Tiny localhost receiver so outbound webhooks never touch the internet."""

    def __init__(self) -> None:
        self.requests: list[tuple[dict[str, str], bytes]] = []
        self.calls: list[tuple[str, dict[str, str], bytes]] = []
        receiver = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:  # noqa: N802 - stdlib name
                length = int(self.headers.get("content-length", "0"))
                body = self.rfile.read(length)
                headers = {key.lower(): value for key, value in self.headers.items()}
                receiver.requests.append((headers, body))
                receiver.calls.append((self.path, headers, body))
                self.send_response(204)
                self.end_headers()

            def log_message(self, *args: Any) -> None:
                return

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    @property
    def url(self) -> str:
        host, port = self.server.server_address[:2]
        return f"http://{host}:{port}/events"

    def __enter__(self) -> "_Receiver":
        self.thread.start()
        return self

    def __exit__(self, *exc: Any) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)


def _wait_for(predicate, *, timeout: float = 5.0, interval: float = 0.02):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(interval)
    raise AssertionError("Timed out waiting for condition")


def test_signed_inbound_webhook_starts_a_run_and_rejects_bad_signatures(env):
    workflow = linear_workflow(env, "hooked", task_template="hook: {{ task }}")
    r = env.post(
        "/webhooks/triggers",
        {
            "name": "Form entry",
            "description": "Incoming form submission",
            "target_type": "workflow",
            "target_id": workflow["slug"],
        },
    )
    assert r.status_code == 201, r.text
    created = r.json()
    trigger = created["trigger"]
    secret = created["signing_secret"]
    assert trigger["target_id"] == workflow["id"], "target slug resolves to the canonical id"
    assert secret and secret.startswith("whsec_")
    assert created["signature_header"] == "X-Nexus-Signature"
    assert created["timestamp_header"] == "X-Nexus-Timestamp"

    state = (env.root / "webhooks" / "state.json").read_text()
    assert secret not in state
    secrets_file = env.root / "webhooks" / "secrets.json"
    assert secret in secrets_file.read_text()
    assert stat.S_IMODE(secrets_file.stat().st_mode) == 0o600
    assert secret not in env.get("/webhooks/triggers").text

    body = json.dumps({"task": "ship the signed request", "title": "From the form"}).encode()
    missing = env.client.post(f"{API}/webhooks/inbound/{trigger['id']}", content=body)
    assert missing.status_code == 401
    assert missing.json()["error"]["code"] == "webhook_signature_required"
    bad = _post_signed(env, trigger["id"], secret, body, signature="sha256=deadbeef")
    assert bad.status_code == 401
    assert bad.json()["error"]["code"] == "invalid_webhook_signature"
    stale = _post_signed(env, trigger["id"], secret, body, timestamp=int(time.time()) - 900)
    assert stale.status_code == 401
    assert stale.json()["error"]["code"] == "webhook_timestamp_out_of_window"

    accepted = _post_signed(env, trigger["id"], secret, body)
    assert accepted.status_code == 202, accepted.text
    accepted_body = accepted.json()
    assert accepted_body["accepted"] is True
    run = env.wait_terminal(accepted_body["run_id"])
    assert run["status"] == "COMPLETED", run
    assert run["source"] == "webhook"
    assert run["title"] == "From the form"
    assert run["result"]["text"] == "hook: ship the signed request"

    actions = [entry["action"] for entry in env.get("/security/audit").json()["items"]]
    assert "webhook.trigger_created" in actions
    assert "webhook.trigger_received" in actions

    # A secret referenced by env var is never returned in clear text.
    env.platform.config.env["FORM_HOOK_SECRET"] = "from-environment"
    r = env.post(
        "/webhooks/triggers",
        {
            "name": "Env secret trigger",
            "target_type": "workflow",
            "target_id": workflow["id"],
            "secret_env": "FORM_HOOK_SECRET",
        },
    )
    assert r.status_code == 201, r.text
    assert r.json()["signing_secret"] is None
    assert r.json()["trigger"]["secret_source"] == "env:FORM_HOOK_SECRET"
    assert "from-environment" not in r.text

    missing_env = env.post(
        "/webhooks/triggers",
        {
            "name": "Unset secret",
            "target_type": "workflow",
            "target_id": workflow["id"],
            "secret_env": "NOT_SET_HERE",
        },
    )
    assert missing_env.status_code == 422
    assert missing_env.json()["error"]["code"] == "webhook_secret_missing"


def test_outbound_subscription_blocks_private_targets_and_signs_deliveries(env):
    linear_workflow(env, "notify-me")
    with _Receiver() as receiver:
        blocked = env.post(
            "/webhooks/subscriptions",
            {"url": receiver.url, "events": ["run.completed"]},
        )
        assert blocked.status_code == 422
        assert "public internet address" in blocked.text

        env.platform.config._data["security"]["allow_private_webhook_hosts"] = True
        r = env.post(
            "/webhooks/subscriptions",
            {"url": receiver.url, "events": ["run.completed", "run.completed"]},
        )
        assert r.status_code == 201, r.text
        created = r.json()
        subscription = created["subscription"]
        secret = created["signing_secret"]
        assert secret and secret.startswith("whsec_")
        assert subscription["events"] == ["run.completed"], "duplicate events are de-duplicated"
        assert secret not in env.get("/webhooks/subscriptions").text

        run = env.start_workflow("notify-me", task="send the notification")
        snap = env.wait_terminal(run["id"])
        assert snap["status"] == "COMPLETED", snap
        delivery = _wait_for(
            lambda: next(
                (
                    item for item in env.get("/webhooks/deliveries").json()
                    if item["subscription_id"] == subscription["id"]
                    and item["event"] == "run.completed"
                    and item["status"] != "pending"
                ),
                None,
            )
        )
        assert delivery["status"] == "success", delivery
        assert delivery["response_status"] == 204
        _wait_for(lambda: receiver.requests)
        headers, raw = receiver.requests[0]
        envelope = json.loads(raw)
        assert envelope["event"] == "run.completed"
        assert envelope["delivery_id"] == delivery["id"]
        assert envelope["data"]["id"] == run["id"]
        assert envelope["data"]["status"] == "COMPLETED"
        assert headers["x-nexus-event"] == "run.completed"
        assert headers["x-nexus-delivery"] == delivery["id"]
        assert headers["x-nexus-signature"] == sign_webhook(
            secret, headers["x-nexus-timestamp"], raw,
        )

        # A disabled trigger rejects inbound calls before touching a run.
        trigger = env.post(
            "/webhooks/triggers",
            {
                "name": "Disabled",
                "target_type": "workflow",
                "target_id": "notify-me",
                "enabled": False,
            },
        ).json()
        disabled = _post_signed(
            env, trigger["trigger"]["id"], trigger["signing_secret"], b"{}",
        )
        assert disabled.status_code == 403
        assert disabled.json()["error"]["code"] == "webhook_disabled"

        actions = [entry["action"] for entry in env.get("/security/audit").json()["items"]]
        assert "webhook.subscription_created" in actions
        assert "webhook.delivery_succeeded" in actions


def test_outbound_subscription_delivers_failure_and_cancelled_events(env):
    env.platform.config._data["security"]["allow_private_webhook_hosts"] = True
    with _Receiver() as receiver:
        created = env.post(
            "/webhooks/subscriptions",
            {"url": receiver.url, "events": ["run.failed", "run.cancelled"]},
        )
        assert created.status_code == 201, created.text
        subscription = created.json()["subscription"]
        secret = created.json()["signing_secret"]

        env.tool(
            "needs-path",
            "workspace.read",
            max_retries=0,
            input_schema={
                "type": "object",
                "properties": {"path": {"type": "string"}},
                "required": ["path"],
                "additionalProperties": True,
            },
        )
        env.workflow(
            "will-fail",
            [
                node("start", "start"),
                node("read", "tool", "Bad read", tool="needs-path"),
                node("end", "end"),
            ],
            [edge("start", "read"), edge("read", "end")],
        )
        failed_run = env.start_workflow("will-fail")
        failed = env.wait_terminal(failed_run["id"])
        assert failed["status"] == "FAILED", failed
        fail_delivery = _wait_for(
            lambda: next(
                (
                    item for item in env.get("/webhooks/deliveries").json()
                    if item["subscription_id"] == subscription["id"]
                    and item["event"] == "run.failed"
                    and item["status"] != "pending"
                ),
                None,
            )
        )
        assert fail_delivery["status"] == "success", fail_delivery

        env.workflow(
            "will-cancel",
            [
                node("start", "start"),
                node("gate", "human_approval", "Cancel gate", config={"prompt": "Cancel me"}),
                node("end", "end"),
            ],
            [edge("start", "gate"), edge("gate", "end")],
        )
        cancel_run = env.start_workflow("will-cancel")
        env.wait_waiting_approval(cancel_run["id"])
        cancelled = env.cancel_and_wait(cancel_run["id"])
        assert cancelled["status"] == "CANCELLED", cancelled
        cancel_delivery = _wait_for(
            lambda: next(
                (
                    item for item in env.get("/webhooks/deliveries").json()
                    if item["subscription_id"] == subscription["id"]
                    and item["event"] == "run.cancelled"
                    and item["status"] != "pending"
                ),
                None,
            )
        )
        assert cancel_delivery["status"] == "success", cancel_delivery
        _wait_for(lambda: len(receiver.requests) >= 2)
        envelopes = [json.loads(raw) for _, raw in receiver.requests]
        assert {item["event"] for item in envelopes} == {"run.failed", "run.cancelled"}
        for headers, raw in receiver.requests:
            assert headers["x-nexus-signature"] == sign_webhook(
                secret, headers["x-nexus-timestamp"], raw,
            )


def test_readonly_mcp_server_exposes_annotated_catalog_and_safe_run_views(env):
    workflow = linear_workflow(
        env, "mcp-visible", task_template="mcp says {{ task }}",
    )
    run = env.wait_terminal(env.start_workflow("mcp-visible")["id"])
    assert run["status"] == "COMPLETED"

    server = build_readonly_server(env.platform)
    tools = asyncio.run(server.list_tools())
    assert {tool.name for tool in tools} == {
        "list_definitions", "get_definition", "list_runs", "get_run",
        "list_run_events", "list_run_artifacts",
    }
    assert all(tool.annotations and tool.annotations.read_only_hint for tool in tools)

    listed = asyncio.run(server.call_tool("list_definitions", {"kind": "workflows"}))
    assert not listed.is_error
    payload = listed.structured_content
    assert payload["count"] == 1
    item = payload["items"][0]
    assert item["slug"] == "mcp-visible"
    assert item["node_count"] == 3
    assert "config" not in item and "definition_snapshot" not in item

    run_view = asyncio.run(server.call_tool("get_run", {"run_id": run["id"]}))
    view = run_view.structured_content
    assert view["run"]["id"] == run["id"]
    assert view["run"]["status"] == "COMPLETED"
    assert view["steps"]
    assert "definition_snapshot" not in view["run"]
    assert "input" not in view["run"]
    assert all("storage_uri" not in artifact for artifact in view["artifacts"])

    events = asyncio.run(server.call_tool("list_run_events", {"run_id": run["id"]}))
    event_view = events.structured_content
    assert event_view["last_sequence"] == env.events(run["id"])["last_sequence"]
    assert all("payload" not in event for event in event_view["items"])

    artifacts = asyncio.run(server.call_tool(
        "list_run_artifacts", {"run_id": run["id"]},
    ))
    assert artifacts.structured_content["count"] == len(run["artifacts"])
    assert workflow["id"] == item["id"]


def test_http_connector_recipe_keeps_secret_in_env_and_requests_approval(env):
    env.platform.config._data["safety"]["allowed_http_domains"] = ["127.0.0.1"]
    env.platform.tool_runtime.toolbox.safety["allowed_http_domains"] = ["127.0.0.1"]
    env.platform.config.env["GITHUB_TOKEN"] = "ghp_this-must-never-leak"
    with _Receiver() as receiver:
        created = env.post(
            "/tools",
            {
                "slug": "github-create-issue-recipe",
                "name": "Create a GitHub issue (recipe)",
                "implementation_type": "http",
                "permission": "write",
                "description": "Jira/GitHub-style connector smoke recipe.",
                "config": {
                    "url": receiver.url,
                    "method": "POST",
                    "headers": {
                        "Authorization": "Bearer ${GITHUB_TOKEN}",
                        "Accept": "application/vnd.github+json",
                    },
                },
                "input_schema": {
                    "type": "object",
                    "properties": {"json": {"type": "object"}},
                    "required": ["json"],
                    "additionalProperties": False,
                },
            },
        )
        assert created.status_code == 201, created.text
        assert "ghp_this-must-never-leak" not in created.text
        assert created.json()["config"]["headers"]["Authorization"] == "Bearer ${GITHUB_TOKEN}"

        env.workflow(
            "github-issue-recipe",
            [
                node("start", "start"),
                node(
                    "create",
                    "tool",
                    "Create GitHub issue",
                    tool="github-create-issue-recipe",
                    config={
                        "arguments": {
                            "json": {"title": "MCP connectors deliver", "body": "From Nexus"},
                        },
                    },
                ),
                node("end", "end"),
            ],
            [edge("start", "create"), edge("create", "end")],
        )
        run = env.start_workflow("github-issue-recipe")
        waiting = env.wait_waiting_approval(run["id"])
        approval_id = waiting["waiting_for"]["approval_id"]
        assert env.approve(run["id"], approval_id, "approve").status_code == 200
        snap = env.wait_terminal(run["id"])
        assert snap["status"] == "COMPLETED", (snap.get("error"), snap.get("steps"))

        assert len(receiver.calls) == 1
        path, headers, body = receiver.calls[0]
        assert path == "/events"
        assert headers["authorization"] == "Bearer ghp_this-must-never-leak"
        assert headers["accept"] == "application/vnd.github+json"
        assert json.loads(body) == {
            "title": "MCP connectors deliver",
            "body": "From Nexus",
        }
        assert "ghp_this-must-never-leak" not in json.dumps(snap)
        assert "ghp_this-must-never-leak" not in json.dumps(env.events(run["id"]))


def test_mcp_stdio_discovery_import_and_functional_invocation(env, monkeypatch):
    backend = str(Path(__file__).resolve().parents[1])
    monkeypatch.setenv("PYTHONPATH", backend)
    server_payload = {
        "name": "Nexus readonly",
        "transport": "stdio",
        "command": sys.executable,
        "args": ["-m", "app.cli", "mcp-server", "--workspace", str(env.root)],
        "env_refs": {"PYTHONPATH": "PYTHONPATH"},
    }
    rejected = env.post("/mcp/servers", {**server_payload, "transport": "streamable_http"})
    assert rejected.status_code == 422

    r = env.post("/mcp/servers", server_payload)
    assert r.status_code == 201, r.text
    server = r.json()
    assert server["id"].startswith("mcp_")

    disc = env.post(f"/mcp/servers/{server['id']}/discover")
    assert disc.status_code == 200, disc.text
    discovered = disc.json()
    assert discovered["count"] == 6
    assert {tool["name"] for tool in discovered["tools"]} == {
        "list_definitions", "get_definition", "list_runs", "get_run",
        "list_run_events", "list_run_artifacts",
    }

    r = env.post(
        f"/mcp/servers/{server['id']}/import-tools",
        {
            "options": {"permission": "read", "requires_approval": False, "enabled": True},
            "selected": ["list_definitions"],
        },
    )
    assert r.status_code == 200, r.text
    imported = r.json()
    assert len(imported) == 1
    tool = imported[0]
    assert tool["implementation_type"] == "mcp"
    assert tool["slug"].startswith("mcp-nexus-readonly-list-definitions-")
    assert tool["config"]["server_id"] == server["id"]
    assert tool["config"]["tool_name"] == "list_definitions"
    assert tool["permission"] == "read"
    assert tool["requires_approval"] is False

    # Importing again updates the same definition instead of duplicating it.
    r = env.post(
        f"/mcp/servers/{server['id']}/import-tools",
        {"options": {"permission": "read", "requires_approval": False}, "selected": ["list_definitions"]},
    )
    assert r.status_code == 200, r.text
    assert r.json()[0]["id"] == tool["id"]
    tool_items = env.get("/tools").json()["items"]
    assert len([t for t in tool_items if t["implementation_type"] == "mcp"]) == 1

    # A workflow tool node reaches the MCP server through ToolRuntime's mcp branch.
    wf = env.workflow(
        "mcp-tool-node",
        [
            {"id": "start", "type": "start", "name": "Start"},
            {
                "id": "inspect", "type": "tool", "name": "Inspect definitions",
                "tool": tool["slug"], "config": {"arguments": {"kind": "workflows"}},
            },
            {"id": "end", "type": "end", "name": "End"},
        ],
        [
            {"id": "s->t", "source": "start", "target": "inspect"},
            {"id": "t->e", "source": "inspect", "target": "end"},
        ],
    )
    run = env.start_workflow(wf["slug"], task="inspect through mcp")
    snap = env.wait_terminal(run["id"])
    assert snap["status"] == "COMPLETED", snap
    steps = {step["node_id"]: step for step in snap["steps"]}
    result = steps["inspect"]["output"]["result"]
    assert result["tool"] == "list_definitions"
    assert result["structured_content"]["kind"] == "workflows"

    bad_selection = env.post(
        f"/mcp/servers/{server['id']}/import-tools",
        {"selected": ["does-not-exist"]},
    )
    assert bad_selection.status_code == 422
    assert bad_selection.json()["error"]["code"] == "validation_error"
    assert env.delete(f"/mcp/servers/{server['id']}").status_code == 200
    gone = env.post(f"/mcp/servers/{server['id']}/discover")
    assert gone.status_code == 404


def test_mcp_service_state_survives_reload_and_rejects_invalid_config(env, monkeypatch):
    from app.services.mcp_service import McpService

    rejected = [
        {"name": "no command", "transport": "stdio"},
        {"name": "bad url", "transport": "streamable_http", "url": "ftp://example.com"},
        {"name": "creds", "transport": "streamable_http", "url": "http://u:p@example.com/x"},
        {
            "name": "bad env", "transport": "stdio", "command": "echo",
            "env_refs": {"1BAD": "GOOD"},
        },
        {
            "name": "bad token", "transport": "streamable_http",
            "url": "https://example.com/mcp", "auth_token_env": "not-valid!",
        },
    ]
    for payload in rejected:
        r = env.post("/mcp/servers", payload)
        assert r.status_code == 422, (payload, r.text)

    monkeypatch.setenv("REMOTE_MCP_TOKEN", "super-secret-value")
    r = env.post(
        "/mcp/servers",
        {
            "name": "Remote",
            "transport": "streamable_http",
            "url": "https://example.com/mcp",
            "auth_token_env": "REMOTE_MCP_TOKEN",
        },
    )
    assert r.status_code == 201, r.text
    assert "super-secret-value" not in r.text
    assert r.json()["auth_token_env"] == "REMOTE_MCP_TOKEN"

    reloaded = McpService(env.platform)
    assert [server.name for server in reloaded.list_servers()] == ["Remote"]
    state_file = env.root / "mcp" / "state.json"
    assert "super-secret-value" not in state_file.read_text()
    assert stat.S_IMODE(state_file.stat().st_mode) == 0o600


def test_auth_and_workspace_isolation_apply_to_webhooks_and_mcp(env):
    workflow = linear_workflow(env, "tenant-hook", task_template="tenant {{ task }}")
    r = env.post(
        "/webhooks/triggers",
        {
            "name": "Default workspace hook",
            "target_type": "workflow",
            "target_id": workflow["id"],
        },
    )
    assert r.status_code == 201, r.text
    default_trigger = r.json()

    viewer_token = env.post(
        "/security/tokens", {"name": "read only", "scopes": ["read"]},
    ).json()["token"]
    admin_token = env.post("/security/tokens", {"name": "admin"}).json()["token"]
    env.platform.config._data["security"]["auth_enabled"] = True
    viewer = {"Authorization": f"Bearer {viewer_token}"}
    admin = {"Authorization": f"Bearer {admin_token}"}

    assert env.client.get(f"{API}/webhooks/triggers", headers=viewer).status_code == 200
    assert env.client.get(f"{API}/mcp/servers", headers=viewer).status_code == 200
    denied = env.client.post(
        f"{API}/webhooks/triggers",
        json={
            "name": "Denied", "target_type": "workflow", "target_id": workflow["id"],
        },
        headers=viewer,
    )
    assert denied.status_code == 403
    assert denied.json()["error"]["details"]["required_scope"] == "write"
    denied_mcp = env.client.post(
        f"{API}/mcp/servers",
        json={"name": "Denied", "transport": "stdio", "command": "echo"},
        headers=viewer,
    )
    assert denied_mcp.status_code == 403

    # The inbound webhook route bypasses bearer auth; its HMAC signature is the
    # authentication.  It must still start the run without a token.
    signed = _post_signed(
        env, default_trigger["trigger"]["id"], default_trigger["signing_secret"],
        json.dumps({"task": "no bearer token"}).encode(),
    )
    assert signed.status_code == 202, signed.text
    inbound_run_id = signed.json()["run_id"]
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        rr = env.client.get(f"{API}/runs/{inbound_run_id}", headers=viewer)
        if rr.status_code == 200 and rr.json()["is_terminal"]:
            break
        time.sleep(0.02)
    assert rr.status_code == 200, rr.text
    assert rr.json()["status"] == "COMPLETED"

    # A second workspace cannot see the default workspace's integration state.
    ws2 = env.client.post(
        f"{API}/security/workspaces", json={"name": "Second tenant"}, headers=admin,
    )
    assert ws2.status_code == 201, ws2.text
    ws2_id = ws2.json()["id"]
    ws2_token = env.client.post(
        f"{API}/security/tokens",
        json={"name": "tenant two", "workspace_id": ws2_id},
        headers=admin,
    )
    assert ws2_token.status_code == 201, ws2_token.text
    ws2_headers = {"Authorization": f"Bearer {ws2_token.json()['token']}"}
    visible = env.client.get(f"{API}/webhooks/triggers", headers=ws2_headers).json()
    assert visible == []
    assert env.client.get(f"{API}/mcp/servers", headers=ws2_headers).json() == []
    created_ws2 = env.client.post(
        f"{API}/webhooks/triggers",
        json={
            "name": "Second workspace hook",
            "target_type": "workflow",
            "target_id": workflow["id"],
        },
        headers=ws2_headers,
    )
    assert created_ws2.status_code == 201, created_ws2.text
    ws2_trigger = created_ws2.json()
    assert ws2_trigger["trigger"]["workspace_id"] == ws2_id

    ws2_run = _post_signed(
        env, ws2_trigger["trigger"]["id"], ws2_trigger["signing_secret"],
        json.dumps({"task": "second tenant"}).encode(),
    )
    assert ws2_run.status_code == 202, ws2_run.text
    ws2_run_id = ws2_run.json()["run_id"]
    # Poll using the workspace-2 token; the default admin must not see the run.
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        rr = env.client.get(f"{API}/runs/{ws2_run_id}", headers=ws2_headers)
        if rr.status_code == 200 and rr.json()["is_terminal"]:
            break
        time.sleep(0.02)
    assert rr.status_code == 200, rr.text
    assert rr.json()["workspace_id"] == ws2_id
    assert rr.json()["status"] == "COMPLETED"
    assert env.client.get(f"{API}/runs/{ws2_run_id}", headers=admin).status_code == 404
