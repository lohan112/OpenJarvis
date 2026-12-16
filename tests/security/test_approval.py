"""Tests for [security] require_approval and the approval-bell callback."""

from __future__ import annotations

import threading
import time

import pytest

from openjarvis.core.types import ToolCall, ToolResult
from openjarvis.security import approval
from openjarvis.tools._stubs import BaseTool, ToolExecutor, ToolSpec
from openjarvis.tools.approval_store import (
    STATUS_APPROVED,
    STATUS_DENIED,
    STATUS_EXECUTED,
    STATUS_EXPIRED,
    ApprovalStore,
)


class _WriteTool(BaseTool):
    tool_id = "fake_write"

    def __init__(self):
        self.calls = 0

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(name="fake_write", description="writes", parameters={})

    def execute(self, **params) -> ToolResult:
        self.calls += 1
        return ToolResult(tool_name="fake_write", content="written", success=True)


@pytest.fixture(autouse=True)
def _reset_required():
    approval.set_required_tools([])
    yield
    approval.set_required_tools([])


def _call():
    return ToolCall(id="1", name="fake_write", arguments="{}")


def test_unlisted_tool_runs_without_confirmation():
    tool = _WriteTool()
    result = ToolExecutor([tool]).execute(_call())
    assert result.success and tool.calls == 1


def test_listed_tool_fails_closed_without_callback():
    approval.set_required_tools(["fake_write"])
    tool = _WriteTool()
    result = ToolExecutor([tool]).execute(_call())
    assert not result.success
    assert "requires confirmation" in result.content
    assert tool.calls == 0


@pytest.mark.parametrize("answer", [True, False])
def test_listed_tool_follows_callback(answer):
    approval.set_required_tools(["fake_write"])
    tool = _WriteTool()
    seen = []
    ex = ToolExecutor(
        [tool],
        interactive=True,
        confirm_callback=lambda p: seen.append(p) or answer,
    )
    result = ex.execute(_call())
    assert result.success is answer
    assert tool.calls == (1 if answer else 0)
    assert "fake_write" in seen[0]


def test_server_callback_auto_approves_when_nothing_listed():
    assert approval.server_confirm_callback()("anything") is True


def _decide_later(store, status):
    def run():
        for _ in range(200):
            pending = store.list_pending()
            if pending:
                store.update_status(pending[0].id, status)
                return
            time.sleep(0.01)

    t = threading.Thread(target=run)
    t.start()
    return t


def test_ui_callback_waits_for_approval(tmp_path):
    store = ApprovalStore(str(tmp_path / "a.db"))
    t = _decide_later(store, STATUS_APPROVED)
    cb = approval.ui_approval_callback(store, timeout_seconds=5, poll_seconds=0.01)
    assert cb("Allow execution of tool 'fake_write'?") is True
    t.join()
    action = store.list_pending() or None
    assert action is None
    rows = store._conn.execute("SELECT status FROM pending_actions").fetchall()
    assert rows == [(STATUS_EXECUTED,)]


def test_ui_callback_denied(tmp_path):
    store = ApprovalStore(str(tmp_path / "a.db"))
    t = _decide_later(store, STATUS_DENIED)
    cb = approval.ui_approval_callback(store, timeout_seconds=5, poll_seconds=0.01)
    assert cb("Allow?") is False
    t.join()


def test_ui_callback_times_out_as_denied(tmp_path):
    store = ApprovalStore(str(tmp_path / "a.db"))
    cb = approval.ui_approval_callback(store, timeout_seconds=0.05, poll_seconds=0.01)
    assert cb("Allow?") is False
    rows = store._conn.execute("SELECT status FROM pending_actions").fetchall()
    assert rows == [(STATUS_EXPIRED,)]


def test_required_tools_read_from_config(tmp_path, monkeypatch):
    from openjarvis.core.config import JarvisConfig

    cfg = JarvisConfig()
    cfg.security.require_approval = ["file_write", " shell_exec "]
    monkeypatch.setattr("openjarvis.core.config.load_config", lambda *a, **k: cfg)
    approval._required = None
    assert approval.required_tools() == {"file_write", "shell_exec"}
