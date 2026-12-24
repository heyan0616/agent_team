"""Shared fixtures for the Nexus backend verification suite.

Every test gets an isolated tempfile workspace, a fresh Platform and its own
FastAPI TestClient. Nothing here reads or writes the repository workspace.
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from app.main import create_app  # noqa: E402
from app.platform import Platform  # noqa: E402
from app.services import bootstrap_services  # noqa: E402

API = "/api/v1"


def node(nid: str, ntype: str, name: str | None = None, **extra) -> dict:
    return {"id": nid, "type": ntype, "name": name or nid, **extra}


def edge(source: str, target: str, **extra) -> dict:
    return {"id": f"{source}->{target}", "source": source, "target": target, **extra}


def linear_workflow(env: "Env", slug: str, *, task_template: str = "hello {{ task }}", **extra) -> dict:
    """start -> transform -> end, using only `task` in the template."""
    nodes = [
        node("start", "start"),
        node("t", "transform", "Greet", config={"template": task_template}),
        node("end", "end"),
    ]
    edges = [edge("start", "t"), edge("t", "end")]
    return env.workflow(slug, nodes, edges, **extra)


def new_platform_app(root: Path):
    """A second Platform/App on the same workspace directory (simulated restart)."""
    platform = Platform(
        workspace_dir=root,
        overrides={
            "runtime": {"demo_pacing_ms": 0},
            "safety": {"workspace_allowlist": [str(root)]},
        },
    )
    bootstrap_services(platform, seed=False)
    app = create_app(platform=platform, seeded=False, start_scheduler=False)
    return platform, app


class Env:
    def __init__(self, root: Path, platform, client: TestClient):
        self.root = root
        self.platform = platform
        self.client = client

    # ---- HTTP ---------------------------------------------------------
    def get(self, path: str, params: dict | None = None):
        return self.client.get(f"{API}{path}", params=params)

    def post(self, path: str, json=None):
        return self.client.post(f"{API}{path}", json=json)

    def put(self, path: str, json=None):
        return self.client.put(f"{API}{path}", json=json)

    def patch(self, path: str, json=None):
        return self.client.patch(f"{API}{path}", json=json)

    def delete(self, path: str):
        return self.client.delete(f"{API}{path}")

    # ---- definitions --------------------------------------------------
    def agent(self, slug: str, **extra) -> dict:
        payload = {"slug": slug, "name": slug.replace("-", " ").title(), **extra}
        r = self.post("/agents", payload)
        assert r.status_code == 201, r.text
        return r.json()

    def tool(self, slug: str, handler: str, **extra) -> dict:
        payload = {
            "slug": slug,
            "name": slug.replace("-", " ").title(),
            "implementation_type": "builtin",
            "handler": handler,
            **extra,
        }
        r = self.post("/tools", payload)
        assert r.status_code == 201, r.text
        return r.json()

    def workflow(self, slug: str, nodes: list, edges: list, **extra) -> dict:
        payload = {"slug": slug, "name": extra.pop("name", slug), "nodes": nodes, "edges": edges, **extra}
        r = self.post("/workflows", payload)
        assert r.status_code == 201, r.text
        return r.json()

    def hive(self, slug: str, **extra) -> dict:
        payload = {"slug": slug, "name": slug.replace("-", " ").title(), **extra}
        r = self.post("/hives", payload)
        assert r.status_code == 201, r.text
        return r.json()

    # ---- runs ---------------------------------------------------------
    def start(self, kind: str, target: str, task: str = "verify this", **extra) -> dict:
        payload = {"orchestration_type": kind, "target_slug": target, "task": task, **extra}
        r = self.post("/runs", payload)
        assert r.status_code == 201, r.text
        return r.json()

    def start_workflow(self, slug: str, task: str = "verify this") -> dict:
        return self.start("workflow", slug, task)

    def run(self, run_id: str) -> dict:
        r = self.get(f"/runs/{run_id}")
        assert r.status_code == 200, r.text
        return r.json()

    def events(self, run_id: str, after_sequence: int = 0, limit: int | None = None) -> dict:
        params: dict = {"after_sequence": after_sequence}
        if limit is not None:
            params["limit"] = limit
        r = self.get(f"/runs/{run_id}/events", params=params)
        assert r.status_code == 200, r.text
        return r.json()

    def poll(self, run_id: str, *, until=None, timeout: float = 12.0, interval: float = 0.02) -> dict:
        """Poll a run snapshot until `until(snapshot)` is truthy (or it is terminal)."""
        deadline = time.monotonic() + timeout
        last = None
        while time.monotonic() < deadline:
            last = self.run(run_id)
            if until is not None:
                if until(last):
                    return last
            elif last.get("is_terminal"):
                return last
            time.sleep(interval)
        status = last.get("status") if last else None
        raise AssertionError(f"Timed out after {timeout}s waiting for run {run_id} (status={status})")

    def wait_terminal(self, run_id: str, timeout: float = 12.0) -> dict:
        return self.poll(run_id, timeout=timeout)

    def wait_running_step(self, run_id: str, node_id: str, timeout: float = 8.0) -> dict:
        def until(snap: dict) -> bool:
            if snap.get("status") != "RUNNING":
                return False
            return any(s.get("node_id") == node_id and s.get("status") == "RUNNING" for s in snap.get("steps", []))

        return self.poll(run_id, until=until, timeout=timeout)

    def wait_waiting_approval(self, run_id: str, timeout: float = 8.0) -> dict:
        def until(snap: dict) -> bool:
            return (snap.get("waiting_for") or {}).get("type") == "approval"

        return self.poll(run_id, until=until, timeout=timeout)

    def wait_event(self, run_id: str, event_type: str, *, timeout: float = 8.0, predicate=None) -> dict:
        deadline = time.monotonic() + timeout
        seen: list[str] = []
        while time.monotonic() < deadline:
            items = self.events(run_id)["items"]
            seen = [e["event_type"] for e in items]
            for ev in items:
                if ev["event_type"] == event_type and (predicate is None or predicate(ev)):
                    return ev
            time.sleep(0.02)
        raise AssertionError(f"Timed out waiting for event {event_type} on run {run_id}; seen={seen}")

    def approve(self, run_id: str, approval_id: str, decision: str = "approve", note: str = ""):
        return self.post(f"/runs/{run_id}/approvals/{approval_id}", {"decision": decision, "note": note})

    def control(self, run_id: str, action: str, note: str = ""):
        return self.post(f"/runs/{run_id}/control", {"action": action, "note": note})

    def cancel_and_wait(self, run_id: str) -> dict:
        r = self.control(run_id, "cancel")
        assert r.status_code == 200, r.text
        return self.poll(run_id, until=lambda s: s.get("is_terminal"), timeout=8.0)


@pytest.fixture()
def env(tmp_path: Path):
    root = tmp_path.resolve()
    platform = Platform(
        workspace_dir=root,
        overrides={
            "runtime": {"demo_pacing_ms": 0},
            "safety": {"workspace_allowlist": [str(root)]},
        },
    )
    bootstrap_services(platform, seed=False)
    app = create_app(platform=platform, seeded=False, start_scheduler=False)
    with TestClient(app) as client:
        yield Env(root, platform, client)
