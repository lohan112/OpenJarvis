"""Human approval for tools that change things.

``[security] require_approval`` lists tool names (for example ``file_write``,
``apply_patch``, ``shell_exec``) that must be approved by a person before each
call, in addition to tools whose spec sets ``requires_confirmation``.

Entry points without a terminal (the HTTP server, scheduled tasks, managed
agents) ask through the approval queue that the web UI's approval bell shows:
the call waits until the request is approved or denied there, and is denied
if nobody answers within ``approval_timeout_seconds``.
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Callable, FrozenSet, Iterable, Optional

logger = logging.getLogger(__name__)

ACTION_TYPE = "tool_approval"

_lock = threading.Lock()
_required: Optional[FrozenSet[str]] = None
_timeout_seconds: float = 300.0


def set_required_tools(
    names: Iterable[str], *, timeout_seconds: Optional[float] = None
) -> None:
    """Set the tools that need approval for this process."""
    global _required, _timeout_seconds
    with _lock:
        _required = frozenset(n.strip() for n in names if n and n.strip())
        if timeout_seconds is not None and timeout_seconds > 0:
            _timeout_seconds = float(timeout_seconds)


def _load_from_config() -> None:
    try:
        from openjarvis.core.config import load_config

        sec = load_config().security
        set_required_tools(
            getattr(sec, "require_approval", []) or [],
            timeout_seconds=getattr(sec, "approval_timeout_seconds", None),
        )
    except Exception as exc:  # config is optional for embedded use
        logger.debug("Could not read require_approval from config: %s", exc)
        set_required_tools([])


def required_tools() -> FrozenSet[str]:
    """Return the configured tools that need approval (read once from config)."""
    if _required is None:
        _load_from_config()
    return _required or frozenset()


def requires_approval(tool_name: str) -> bool:
    """Whether *tool_name* must be approved by a person before it runs."""
    return tool_name in required_tools()


def approval_enabled() -> bool:
    return bool(required_tools())


def ui_approval_callback(
    store=None,
    *,
    timeout_seconds: Optional[float] = None,
    poll_seconds: float = 1.0,
) -> Callable[[str], bool]:
    """Return a confirm callback that waits for a decision in the approval bell.

    Must run off the event loop (agents already run in worker threads).
    """
    from openjarvis.tools.approval_store import (
        STATUS_APPROVED,
        STATUS_DENIED,
        STATUS_EXECUTED,
        STATUS_EXPIRED,
        STATUS_PENDING,
        TIER_HIGH,
        ApprovalStore,
    )

    def confirm(prompt: str) -> bool:
        s = store or ApprovalStore()
        limit = timeout_seconds or _timeout_seconds
        action = s.queue_action(
            action_type=ACTION_TYPE,
            description=prompt if len(prompt) <= 300 else prompt[:297] + "...",
            payload={"prompt": prompt},
            permission_key=f"{ACTION_TYPE}:{prompt[:200]}",
            tier=TIER_HIGH,
            ttl_hours=max(1, int(limit // 3600) + 1),
        )
        logger.info("Waiting for approval %s: %s", action.id, prompt)
        deadline = time.monotonic() + limit
        while time.monotonic() < deadline:
            current = s.get_action(action.id)
            status = current.status if current else STATUS_DENIED
            if status == STATUS_APPROVED:
                # Mark it done so nothing else treats it as an approved action.
                s.update_status(action.id, STATUS_EXECUTED)
                return True
            if status != STATUS_PENDING:
                return False
            time.sleep(poll_seconds)
        s.update_status(action.id, STATUS_EXPIRED)
        logger.info("Approval %s timed out after %ss; denied", action.id, limit)
        return False

    return confirm


def server_confirm_callback() -> Callable[[str], bool]:
    """Confirm callback for entry points without a terminal.

    With ``require_approval`` configured, every confirmation goes to the
    approval bell. Otherwise tools the user put in the agent's toolkit count
    as pre-approved, as before.
    """
    if approval_enabled():
        return ui_approval_callback()
    return lambda _prompt: True


__all__ = [
    "ACTION_TYPE",
    "approval_enabled",
    "required_tools",
    "requires_approval",
    "server_confirm_callback",
    "set_required_tools",
    "ui_approval_callback",
]
