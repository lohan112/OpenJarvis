"""List directory tool — read-only folder listing with path validation."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any, List, Optional

from openjarvis.core.registry import ToolRegistry
from openjarvis.core.types import ToolResult
from openjarvis.tools._paths import resolve_allowed_dirs
from openjarvis.tools._stubs import BaseTool, ToolSpec

_DEFAULT_MAX_ENTRIES = 200
_HARD_MAX_ENTRIES = 2000


def _human_size(n: int) -> str:
    size = float(n)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{n} B"


@ToolRegistry.register("list_directory")
class ListDirectoryTool(BaseTool):
    """List the files and folders inside a directory without changing anything.

    Gives agents a read-only way to see what is in a folder, so they do not
    need ``shell_exec`` (which may require approval) just to run ``ls``/``dir``.
    """

    tool_id = "list_directory"

    def __init__(self, allowed_dirs: Optional[List[str]] = None) -> None:
        self._allowed_dirs = [
            Path(d).expanduser().resolve() for d in resolve_allowed_dirs(allowed_dirs)
        ]

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name="list_directory",
            description=(
                "List the files and folders in a directory (read-only). "
                "Shows each entry's type, size and last-modified date. "
                "Use this instead of shell commands like ls or dir."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "Folder to list, e.g. ~/Desktop.",
                    },
                    "show_hidden": {
                        "type": "boolean",
                        "description": "Include hidden entries (default: false).",
                    },
                    "max_entries": {
                        "type": "integer",
                        "description": f"Max entries (default {_DEFAULT_MAX_ENTRIES}).",
                    },
                },
                "required": ["path"],
            },
            category="filesystem",
        )

    def _is_path_allowed(self, path: Path) -> bool:
        if not self._allowed_dirs:
            return True
        resolved = path.resolve()
        return any(
            resolved == d or resolved.is_relative_to(d) for d in self._allowed_dirs
        )

    def execute(self, **params: Any) -> ToolResult:
        raw = params.get("path", "")
        if not raw:
            return ToolResult(
                tool_name="list_directory", content="No path provided.", success=False
            )
        path = Path(raw).expanduser()
        if not path.is_absolute() and self._allowed_dirs:
            path = self._allowed_dirs[0] / path
        if not self._is_path_allowed(path):
            return ToolResult(
                tool_name="list_directory",
                content=f"Access denied: {raw} is outside the allowed directories.",
                success=False,
            )
        if not path.exists():
            return ToolResult(
                tool_name="list_directory",
                content=f"Folder not found: {raw}",
                success=False,
            )
        if not path.is_dir():
            return ToolResult(
                tool_name="list_directory",
                content=f"Not a folder: {raw}",
                success=False,
            )

        show_hidden = bool(params.get("show_hidden", False))
        try:
            limit = int(params.get("max_entries") or _DEFAULT_MAX_ENTRIES)
        except (TypeError, ValueError):
            limit = _DEFAULT_MAX_ENTRIES
        limit = max(1, min(limit, _HARD_MAX_ENTRIES))

        try:
            entries = sorted(
                path.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower())
            )
        except PermissionError:
            return ToolResult(
                tool_name="list_directory",
                content=f"Permission denied: {raw}",
                success=False,
            )
        if not show_hidden:
            entries = [e for e in entries if not e.name.startswith(".")]

        lines: List[str] = []
        for entry in entries[:limit]:
            try:
                st = entry.stat()
                when = datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M")
                if entry.is_dir():
                    lines.append(f"[folder] {entry.name}/  (modified {when})")
                else:
                    size = _human_size(st.st_size)
                    lines.append(f"[file]   {entry.name}  ({size}, modified {when})")
            except OSError:
                lines.append(f"[?]      {entry.name}")
        header = f"{path} — {len(entries)} item(s)"
        if len(entries) > limit:
            header += f", showing the first {limit}"
        body = "\n".join(lines) if lines else "(empty folder)"
        return ToolResult(
            tool_name="list_directory",
            content=f"{header}\n{body}",
            success=True,
            metadata={"path": str(path), "count": len(entries)},
        )


__all__ = ["ListDirectoryTool"]
