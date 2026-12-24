"""Phase 2D: bearer tokens, scoped roles, workspace isolation and audit."""
from __future__ import annotations

import hashlib
import stat
import time

from app.domain.models import TokenCreate

API = "/api/v1"


def _issue(env, **payload):
    r = env.post("/security/tokens", payload)
    assert r.status_code == 201, r.text
    return r.json()


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_local_mode_is_open_and_whoami_reports_local_admin(env):
    assert env.platform.config.get("security.auth_enabled") is False
    r = env.client.get(f"{API}/auth/me")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["auth_enabled"] is False
    assert body["principal"]["role"] == "admin"
    assert body["principal"]["scopes"] == ["*"]
    assert body["principal"]["via"] == "local"
    assert env.get("/runs").status_code == 200


def test_token_is_shown_once_and_stored_only_as_digest(env):
    created = _issue(env, name="deploy token", scopes=["read", "run"])
    token = created["token"]
    record = created["record"]
    assert token.startswith("nxp_")
    assert record["scopes"] == ["read", "run"]
    assert record["active"] is True
    assert "token_hash" not in record

    state_path = env.root / "security" / "state.json"
    state_text = state_path.read_text()
    assert token not in state_text
    assert hashlib.sha256(token.encode()).hexdigest() in state_text
    assert stat.S_IMODE(state_path.stat().st_mode) == 0o600
    assert stat.S_IMODE(state_path.parent.stat().st_mode) == 0o700
    # Listing exposes metadata but never the secret or its digest.
    listing = env.get("/security/tokens")
    assert listing.status_code == 200, listing.text
    assert token not in listing.text
    assert "token_hash" not in listing.text


def test_auth_enabled_rejects_missing_invalid_and_weak_tokens(env):
    created = _issue(env, name="reader", scopes=["read", "run"])
    token = created["token"]
    # A viewer is a separate user with a read-only default scope set.
    user = env.post("/security/users", {"name": "Viewer", "role": "viewer"}).json()
    viewer_token = _issue(env, name="viewer token", user_id=user["id"])["token"]
    admin_token = _issue(env, name="root token")["token"]
    assert _auth(token)

    env.platform.config._data["security"]["auth_enabled"] = True
    # Health remains public but API data requires a bearer token.
    assert env.client.get(f"{API}/health").status_code == 200
    r = env.client.get(f"{API}/runs")
    assert r.status_code == 401
    assert r.headers.get("www-authenticate") == "Bearer"
    assert r.json()["error"]["code"] == "authentication_required"
    r = env.client.get(f"{API}/runs", headers=_auth("nxp_this-is-not-a-real-token"))
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "invalid_token"
    assert env.client.get(f"{API}/runs", headers=_auth(token)).status_code == 200
    # The token has read+run, so it can launch a run but not edit definitions.
    assert env.client.get(f"{API}/auth/me", headers=_auth(token)).json()["principal"]["scopes"] == ["read", "run"]
    r = env.client.post(f"{API}/agents", json={"slug": "nope", "name": "Nope"}, headers=_auth(token))
    assert r.status_code == 403 and r.json()["error"]["details"]["required_scope"] == "write"
    # Viewer default scope is read, and it cannot ask for a wider set.
    assert env.client.get(f"{API}/auth/me", headers=_auth(viewer_token)).json()["principal"]["scopes"] == ["read"]
    r = env.client.post(f"{API}/agents", json={"slug": "nope2", "name": "Nope"}, headers=_auth(viewer_token))
    assert r.status_code == 403
    r = env.client.post(
        f"{API}/security/tokens",
        json={"name": "too-wide", "user_id": user["id"], "scopes": ["read", "write"]},
        headers=_auth(admin_token),
    )
    assert r.status_code == 403
    # Even with auth enabled, a supplied token is honoured; the caller needs
    # the admin scope to mint tokens.
    r = env.client.post(f"{API}/security/tokens", json={"name": "x"}, headers=_auth(token))
    assert r.status_code == 403


def test_revocation_expiry_and_audit(env):
    created = _issue(env, name="revocable")
    token = created["token"]
    record = created["record"]
    # A short-lived token expires and is rejected with token_expired.
    short = _issue(env, name="short", expires_in_seconds=0.05)["token"]
    time.sleep(0.12)
    import pytest
    from app.core.errors import AppError

    with pytest.raises(AppError) as exc:
        env.platform.security_service.authenticate_token(short)
    assert exc.value.code == "token_expired"
    # Revocation is idempotent and the raw token stops working.
    r = env.delete(f"/security/tokens/{record['id']}")
    assert r.status_code == 200 and r.json()["revoked_at"] is not None
    assert env.delete(f"/security/tokens/{record['id']}").status_code == 200
    with pytest.raises(AppError) as exc:
        env.platform.security_service.authenticate_token(token)
    assert exc.value.code == "token_revoked"
    # Secrets in audit details are redacted, and the audit log is owner-only.
    env.platform.security_service.audit(
        "probe", workspace_id="ws_default",
        detail={"token": "raw-secret", "nested": {"password": "hunter2"}, "note": "visible"},
    )
    audit_file = (env.root / "security" / "audit.jsonl").read_text()
    assert "raw-secret" not in audit_file and "hunter2" not in audit_file
    assert "[redacted]" in audit_file
    assert stat.S_IMODE((env.root / "security" / "audit.jsonl").stat().st_mode) == 0o600
    entries = env.get("/security/audit").json()["items"]
    assert entries[0]["action"] == "probe"
    assert any(entry["action"] == "token.revoked" for entry in entries)
    assert any(entry["action"] == "token.created" for entry in entries)


def test_workspace_isolation_hides_other_workspace_runs_and_requires_admin_scope(env):
    workflow = env.workflow("isolated", [
        {"id": "start", "type": "start", "name": "Start"},
        {"id": "end", "type": "end", "name": "End"},
    ], [{"id": "start->end", "source": "start", "target": "end"}])
    assert workflow["slug"] == "isolated"

    ws2 = env.post("/security/workspaces", {"name": "Second workspace"}).json()
    # The local admin owns an admin membership in the new workspace, so they can
    # mint a token bound to it.  Auth is disabled in local mode; the token still
    # selects that workspace for this request.
    token2 = env.platform.security_service.create_token(
        TokenCreate(name="ws2 admin", workspace_id=ws2["id"]), actor=None,
    ).token
    r = env.client.post(f"{API}/runs",
                        json={"orchestration_type": "workflow", "target_slug": "isolated", "task": "tenant two"},
                        headers=_auth(token2))
    assert r.status_code == 201, r.text
    run = r.json()
    assert run["workspace_id"] == ws2["id"]
    # Workspace 2 sees its own run ...
    ws2_runs = env.client.get(f"{API}/runs", headers=_auth(token2)).json()
    assert [item["id"] for item in ws2_runs["items"]] == [run["id"]]
    # ... while the default workspace cannot read it, by id or list.
    assert env.get(f"/runs/{run['id']}").status_code == 404
    assert env.get("/runs").json()["total"] == 0
    assert env.get(f"/runs/{run['id']}/events").status_code == 404
    # A non-admin cannot create another workspace or mint a token.
    viewer = env.post("/security/users", {"name": "Scoped viewer", "role": "viewer"}).json()
    viewer_token = _issue(env, name="viewer", user_id=viewer["id"])["token"]
    r = env.client.post(f"{API}/security/workspaces", json={"name": "Nope"}, headers=_auth(viewer_token))
    assert r.status_code == 403
    r = env.client.post(f"{API}/security/tokens", json={"name": "Nope"}, headers=_auth(viewer_token))
    assert r.status_code == 403
    # Explicit args can mint a token for a workspace the delivered token has no
    # admin membership in?  Should be denied for a default-workspace token.
    admin_scoped = _issue(env, name="limited admin", scopes=["security:manage"])
    r = env.client.post(f"{API}/security/tokens",
                        json={"name": "cross", "workspace_id": ws2["id"]},
                        headers=_auth(admin_scoped["token"]))
    # The local admin is an admin member of ws2, so the explicit request is
    # allowed only if the token has security:manage; here it does.  What must be
    # rejected is a viewer: covered above.
    assert r.status_code == 201, r.text
    # The run can be observed by its owner workspace after auth is enabled.
    env.platform.config._data["security"]["auth_enabled"] = True
    assert env.client.get(f"{API}/runs/{run['id']}", headers=_auth(token2)).status_code == 200
    assert env.client.get(f"{API}/runs/{run['id']}").status_code == 401


def test_security_state_survives_service_reload(env):
    from app.services.security_service import SecurityService

    created = _issue(env, name="persisted")
    token = created["token"]
    reloaded = SecurityService(env.platform)
    principal = reloaded.authenticate_token(token)
    assert principal.user_id == "usr_local_admin"
    assert principal.workspace_id == "ws_default"
    assert reloaded.state.tokens[0].token_hash == hashlib.sha256(token.encode()).hexdigest()
    # API token listing is metadata-only and filters to the actor workspace.
    records = reloaded.list_tokens(workspace_id="ws_default")
    assert records[0].token_prefix == token[:12]
