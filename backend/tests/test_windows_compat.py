"""Regression coverage for the Windows inline-skill path.

The Job Object calls themselves only exist on Windows; their failure paths and
the parent/child protocol are exercised here with small fake pywin32 modules.
"""
from __future__ import annotations

import copy
import sys
import time
from types import ModuleType

import pytest
from app.runtime import skill_runtime
from conftest import Env
from test_skills import _inline_skill

WINDOWS_LIMIT_FLAGS = 0x4 | 0x100 | 0x200 | 0x2000


class _FakeHandle:
    def __init__(self) -> None:
        self.closed = False

    def Close(self) -> None:
        self.closed = True


def _harness_namespace() -> dict:
    namespace = {"__name__": "nexus_skill_harness_test"}
    exec(compile(skill_runtime._HARNESS_SOURCE, "<skill-harness-test>", "exec"), namespace)
    return namespace


def _install_job_with_fakes(monkeypatch: pytest.MonkeyPatch, fail_at: str | None = None):
    handle = _FakeHandle()
    capture: dict = {"info": None}
    win32job = ModuleType("win32job")
    win32job.JobObjectExtendedLimitInformation = 9
    win32job.CreateJobObject = lambda *_args, **_kwargs: handle

    def query(_job, _kind):
        return {
            "BasicLimitInformation": {"LimitFlags": 0, "PerJobUserTimeLimit": 0},
            "ProcessMemoryLimit": 0,
            "JobMemoryLimit": 0,
        }

    def set_info(_job, _kind, info):
        capture["info"] = copy.deepcopy(info)
        if fail_at == "limit":
            raise PermissionError("simulated limit denial")

    def assign(_job, process):
        capture["process"] = process
        if fail_at == "bind":
            raise PermissionError("simulated binding denial")

    win32job.QueryInformationJobObject = query
    win32job.SetInformationJobObject = set_info
    win32job.AssignProcessToJobObject = assign

    win32process = ModuleType("win32process")
    win32process.GetCurrentProcess = lambda: "trusted-harness-process"
    monkeypatch.setitem(sys.modules, "win32job", win32job)
    monkeypatch.setitem(sys.modules, "win32process", win32process)

    namespace = _harness_namespace()
    error = namespace["_install_windows_job"](4)
    return error, namespace, handle, capture


def test_windows_job_installs_limits_before_running_user_code(monkeypatch: pytest.MonkeyPatch):
    error, namespace, handle, capture = _install_job_with_fakes(monkeypatch)
    assert error == ""
    assert namespace["JOB_HANDLE"] is handle
    assert capture["process"] == "trusted-harness-process"
    info = capture["info"]
    assert info["BasicLimitInformation"]["LimitFlags"] == WINDOWS_LIMIT_FLAGS
    assert info["BasicLimitInformation"]["PerJobUserTimeLimit"] == 4 * 10_000_000
    assert info["ProcessMemoryLimit"] == 384 * 1024 * 1024
    assert info["JobMemoryLimit"] == 384 * 1024 * 1024
    assert handle.closed is False


@pytest.mark.parametrize("fail_at", ["limit", "bind"])
def test_windows_job_setup_failure_is_fail_closed(
    monkeypatch: pytest.MonkeyPatch, fail_at: str
):
    error, namespace, handle, _capture = _install_job_with_fakes(monkeypatch, fail_at=fail_at)
    assert error.startswith("Windows Job Object setup failed: PermissionError")
    assert namespace["JOB_HANDLE"] is None
    assert handle.closed is True


def test_windows_job_without_pywin32_reports_unavailable(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setitem(sys.modules, "win32job", None)
    monkeypatch.setitem(sys.modules, "win32process", None)
    namespace = _harness_namespace()
    error = namespace["_install_windows_job"](4)
    assert error.startswith("pywin32 is unavailable:")
    assert namespace["JOB_HANDLE"] is None


def test_windows_env_keeps_system_root_and_drops_posix_locale(monkeypatch: pytest.MonkeyPatch):
    for name in ("SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT", "PATH", "TEMP", "TMP"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("SYSTEMROOT", r"C:\Windows")
    monkeypatch.setenv("PATH", r"C:\Windows\System32")
    monkeypatch.setenv("SECRET_TOKEN", "must-not-leak")
    monkeypatch.setattr(skill_runtime.sys, "platform", "win32")

    environment = skill_runtime._inline_process_env()

    assert environment["SYSTEMROOT"] == r"C:\Windows"
    assert environment["PATH"] == r"C:\Windows\System32"
    assert "SECRET_TOKEN" not in environment
    assert "LANG" not in environment


def test_unavailable_harness_protocol_returns_runtime_unavailable(
    env: Env, monkeypatch: pytest.MonkeyPatch
):
    old_branch = (
        '    if sys.platform == "win32":\n'
        '        job_error = _install_windows_job(float(sys.argv[4]))\n'
    )
    new_branch = (
        '    if True:\n'
        '        job_error = "simulated Windows Job Object denial"\n'
    )
    assert old_branch in skill_runtime._HARNESS_SOURCE
    monkeypatch.setattr(
        skill_runtime,
        "_HARNESS_SOURCE",
        skill_runtime._HARNESS_SOURCE.replace(old_branch, new_branch),
    )
    body = env.post(
        "/skills/test",
        {"skill": _inline_skill(slug="windows-job-unavailable"), "arguments": {"text": "x"}},
    ).json()
    assert body["ok"] is False
    assert body["code"] == "runtime_unavailable"
    assert "simulated Windows Job Object denial" in body["error"]


def test_inline_skill_infinite_loop_is_terminated(env: Env):
    loop = "def run(args):\n    while True:\n        pass\n"
    draft = _inline_skill(
        slug="inline-loop-limit",
        files=[{"path": "scripts/run.py", "content": loop}],
    )
    started = time.monotonic()
    body = env.post(
        "/skills/test", {"skill": draft, "arguments": {"text": "loop"}}
    ).json()
    elapsed = time.monotonic() - started
    # The POSIX CPU limit may kill the child before the wall-clock timeout;
    # either way execution must stop quickly and report a failure.
    assert body["ok"] is False
    assert body["code"] in {"timeout", "execution_failed"}
    assert elapsed < 6
