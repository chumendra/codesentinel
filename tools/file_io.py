"""Workspace-sandboxed file read and write tools."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from tools.safety import resolve_workspace_path


async def file_read(
    path: str,
    workspace_dir: Path,
    approved: bool = False,
    max_chars: int = 12000,
) -> dict[str, Any]:
    """Read a UTF-8 text file inside workspace_dir (or outside if human-approved)."""
    resolved = resolve_workspace_path(path, workspace_dir, allow_outside=approved)
    if not resolved.exists() or not resolved.is_file():
        raise FileNotFoundError(f"File not found: '{resolved}'")
    content = resolved.read_text(encoding="utf-8", errors="replace")
    return {
        "path": str(resolved),
        "content": content[:max_chars],
        "truncated": len(content) > max_chars,
    }


async def file_write(
    path: str,
    content: str,
    workspace_dir: Path,
    approved: bool = False,
) -> dict[str, Any]:
    """Write UTF-8 text to a file inside workspace_dir (or outside if human-approved)."""
    resolved = resolve_workspace_path(path, workspace_dir, allow_outside=approved)
    resolved.parent.mkdir(parents=True, exist_ok=True)
    resolved.write_text(content, encoding="utf-8")
    return {
        "path": str(resolved),
        "bytes_written": len(content.encode("utf-8")),
    }
