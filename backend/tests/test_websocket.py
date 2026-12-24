"""Cross-check the run WebSocket journal replay against the persisted events."""
from __future__ import annotations

from concurrent.futures import CancelledError
from contextlib import contextmanager

import pytest
from conftest import edge, node
from starlette.websockets import WebSocketDisconnect


@contextmanager
def ws_session(env, url: str):
    """Open a websocket and close it without leaking Starlette TestClient's
    ``CancelledError`` on exit (the session's portal future is cancelled while
    its reader task is still waiting)."""
    manager = env.client.websocket_connect(url)
    ws = manager.__enter__()
    try:
        yield ws
    finally:
        try:
            manager.__exit__(None, None, None)
        except CancelledError:
            pass


def _completed_run(env):
    env.workflow(
        "ws-wf",
        [
            node("start", "start"),
            node("t", "transform", "Echo", config={"template": "ws-{{ task }}"}),
            node("end", "end"),
        ],
        [edge("start", "t"), edge("t", "end")],
    )
    run = env.start_workflow("ws-wf", task="replay")
    snap = env.wait_terminal(run["id"])
    assert snap["status"] == "COMPLETED", snap
    items = env.events(run["id"])["items"]
    assert items and items[-1]["event_type"] == "run.completed"
    return run["id"], snap, items


def test_websocket_replays_every_public_event_in_sequence(env):
    run_id, snap, items = _completed_run(env)
    with ws_session(env, f"/api/v1/ws/runs/{run_id}?last_sequence=0") as ws:
        first = ws.receive_json()
        assert first["type"] == "snapshot"
        assert first["data"]["id"] == run_id
        assert first["data"]["status"] == "COMPLETED"
        assert first["data"]["result"]["text"] == "ws-replay"

        frames = [ws.receive_json() for _ in range(len(items))]
        assert [f["type"] for f in frames] == ["event"] * len(items)
        for frame, expected in zip(frames, items):
            data = frame["data"]
            assert data["sequence"] == expected["sequence"]
            assert data["event_id"] == expected["event_id"]
            assert data["run_id"] == run_id
            assert data["event_type"] == expected["event_type"]
            assert data["summary"] == expected["summary"]
        sequences = [f["data"]["sequence"] for f in frames]
        assert sequences == list(range(1, len(items) + 1))
        assert frames[-1]["data"]["event_type"] == "run.completed"
        assert [f["data"]["event_type"] for f in frames].count("run.completed") == 1

    # A negative cursor is clamped to 0: the socket is accepted and replays from
    # the first event (it must not fail the handshake or skip events).
    with ws_session(env, f"/api/v1/ws/runs/{run_id}?last_sequence=-1") as ws:
        assert ws.receive_json()["type"] == "snapshot"
        first_event = ws.receive_json()
        assert first_event["type"] == "event"
        assert first_event["data"]["sequence"] == items[0]["sequence"] == 1


def test_websocket_replay_resumes_strictly_after_last_sequence(env):
    run_id, _, items = _completed_run(env)
    assert len(items) >= 4

    with ws_session(env, f"/api/v1/ws/runs/{run_id}?last_sequence=3") as ws:
        assert ws.receive_json()["type"] == "snapshot"
        frames = [ws.receive_json() for _ in range(len(items) - 3)]
        assert [f["type"] for f in frames] == ["event"] * (len(items) - 3)
        assert [f["data"]["sequence"] for f in frames] == [e["sequence"] for e in items[3:]]
        assert 1 not in [f["data"]["sequence"] for f in frames]
        assert 2 not in [f["data"]["sequence"] for f in frames]
        assert 3 not in [f["data"]["sequence"] for f in frames]

        # A ping gets a heartbeat even after all events were replayed.
        ws.send_json({"type": "ping"})
        pong = ws.receive_json()
        assert pong["type"] == "heartbeat"
        assert isinstance(pong["ts"], str) and pong["ts"]

    # Cursor at the head: snapshot only, no duplicate event frames.
    last = items[-1]["sequence"]
    with ws_session(env, f"/api/v1/ws/runs/{run_id}?last_sequence={last}") as ws:
        assert ws.receive_json()["type"] == "snapshot"
        ws.send_json({"type": "sync", "last_sequence": last})
        resync = ws.receive_json()
        assert resync["type"] == "snapshot"
        assert resync["data"]["id"] == run_id
        assert resync["data"]["last_sequence"] == last
        ws.send_json({"type": "ping"})
        assert ws.receive_json()["type"] == "heartbeat"


def test_websocket_unknown_run_sends_error_frame_and_closes(env):
    with env.client.websocket_connect("/api/v1/ws/runs/run-that-does-not-exist?last_sequence=0") as ws:
        frame = ws.receive_json()
        assert frame["type"] == "error"
        assert frame["error"]["code"] == "not_found"
        assert "run" in frame["error"]["message"].lower()
        with pytest.raises(WebSocketDisconnect):
            ws.receive_json()
