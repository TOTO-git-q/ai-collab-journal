#!/usr/bin/env python3
"""Read-only local AI agent log discovery (outputs only paths, file counts, and MB sizes)."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any


def _display_path(path: Path) -> str:
    home = Path.home().resolve()
    try:
        rel = path.resolve().relative_to(home)
        return "~/" + rel.as_posix()
    except Exception:
        return path.name


def _scan_dir_stats(root: Path, extensions: tuple[str, ...]) -> dict[str, Any]:
    if not root.exists() or not root.is_dir():
        return {"exists": False, "file_count": 0, "total_mb": 0.0}
    count = 0
    total_bytes = 0
    skip_dirs = {".git", "node_modules", "__pycache__", ".venv", "venv"}
    stack = [root]
    while stack:
        cur = stack.pop()
        try:
            with os.scandir(cur) as it:
                for entry in it:
                    name_low = entry.name.lower()
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            if entry.name not in skip_dirs:
                                stack.append(Path(entry.path))
                            continue
                        if extensions and not name_low.endswith(extensions):
                            continue
                        if entry.is_file(follow_symlinks=False):
                            total_bytes += entry.stat(follow_symlinks=False).st_size
                            count += 1
                    except OSError:
                        continue
        except OSError:
            continue
    return {
        "exists": True,
        "path": _display_path(root),
        "file_count": count,
        "total_mb": round(total_bytes / (1024 * 1024), 2),
    }


def discover_sources(extra_paths: list[Path] | None = None) -> dict[str, Any]:
    """Locate known local AI agent telemetry directories without reading conversation contents."""
    home = Path.home()
    candidates: dict[str, tuple[list[Path], tuple[str, ...]]] = {
        "claude_code": ([home / ".claude" / "projects"], (".jsonl",)),
        "codex": ([home / ".codex"], (".jsonl", ".sqlite", ".db")),
        "antigravity": ([home / ".gemini" / "antigravity" / "brain"], (".jsonl",)),
        "opencode": (
            [home / ".local" / "share" / "opencode", home / ".opencode"],
            (".jsonl", ".json", ".db", ".sqlite"),
        ),
        "cursor": (
            [
                Path(os.environ.get("APPDATA", "")) / "Cursor" / "User" / "workspaceStorage"
                if os.environ.get("APPDATA")
                else home / ".config" / "Cursor" / "User" / "workspaceStorage",
                home / "Library" / "Application Support" / "Cursor" / "User" / "workspaceStorage",
            ],
            (".vscdb", ".sqlite", ".json"),
        ),
    }

    results: dict[str, Any] = {}
    for name, (roots, exts) in candidates.items():
        found: list[dict[str, Any]] = []
        for root in roots:
            stats = _scan_dir_stats(root, exts)
            if stats["exists"] and stats["file_count"] > 0:
                found.append(stats)
        if found:
            results[name] = {
                "detected": True,
                "builtin_adapter": name in ("claude_code", "codex", "antigravity"),
                "locations": found,
                "total_files": sum(x["file_count"] for x in found),
                "total_mb": round(sum(x["total_mb"] for x in found), 2),
            }

    custom_found: list[dict[str, Any]] = []
    for p in extra_paths or []:
        if p.is_file() and not p.is_symlink():
            try:
                sz = round(p.stat().st_size / (1024 * 1024), 2)
            except OSError:
                sz = 0.0
            custom_found.append({"exists": True, "path": _display_path(p), "file_count": 1, "total_mb": sz})
        elif p.is_dir():
            stats = _scan_dir_stats(p, ())
            if stats["exists"]:
                custom_found.append(stats)

    return {
        "os": sys.platform,
        "detected_tools": results,
        "custom_paths": custom_found,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Discover local AI agent conversation log sources (read-only).")
    parser.add_argument("--scan-path", action="append", default=[], type=Path, help="Optional extra file or folder")
    parser.add_argument("--json", action="store_true", help="Print machine-readable JSON summary")
    args = parser.parse_args(argv)

    summary = discover_sources(args.scan_path)
    if args.json:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0

    tools = summary["detected_tools"]
    if not tools and not summary["custom_paths"]:
        print("No default AI agent log folders found under home directory.")
        print("If you use another tool, pass its folder or file with --scan-path.")
        return 0

    print("Detected local AI agent log directories (counts/sizes only; zero text read):")
    for tool, info in tools.items():
        adapter_note = "built-in adapter" if info["builtin_adapter"] else "custom mapping required"
        locs = ", ".join(loc["path"] for loc in info["locations"])
        print(f"  - {tool} [{adapter_note}]: {info['total_files']} files, {info['total_mb']} MB ({locs})")
    for c in summary["custom_paths"]:
        print(f"  - custom path: {c['file_count']} files, {c['total_mb']} MB ({c['path']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
