"""Bounded reads of metadata for an already scoped Codex thread."""

import json
import os
from pathlib import Path

SESSIONS = Path(os.environ.get("CODEX_HOME", Path.home() / ".codex")) / "sessions"


def recent_entries(path, tid, markers):
    if not path:
        return
    file = Path(path).resolve(strict=True)
    if (
        not file.is_relative_to(SESSIONS.resolve(strict=True))
        or not file.match(f"rollout-*-{tid}.jsonl")
        or not file.is_file()
    ):
        return
    # Scan backwards through at most 16 MiB. Ignore incomplete and oversized rows
    # (in particular embedded images) without assembling them in memory.
    block = 256 * 1024
    with file.open("rb") as f:
        end = f.seek(0, os.SEEK_END)
        rest = b""
        for _ in range(64):
            if not end:
                break
            start = max(0, end - block)
            f.seek(start)
            rows = (f.read(end - start) + rest).split(b"\n")
            if start:
                first = rows.pop(0)
                rest = first if len(first) <= block else b""
            end = start
            for line in reversed(rows):
                if not any(marker in line[:256] for marker in markers):
                    continue
                try:
                    entry = json.loads(line)
                except (ValueError, RecursionError):
                    continue
                if isinstance(entry, dict):
                    yield entry


def context_usage(thread):
    # The last inference describes the occupied window. Cumulative usage
    # includes the same conversation many times and is not a context size.
    try:
        for row in recent_entries(
            thread.get("path"), thread["id"], (b'"token_count"', b'"compacted"')
        ):
            if row.get("type") == "compacted":
                break  # No measurement of the new context yet.
            payload = row.get("payload")
            if row.get("type") != "event_msg" or not isinstance(payload, dict):
                continue
            if payload.get("type") != "token_count":
                continue
            info = payload.get("info")
            if not isinstance(info, dict):
                continue
            last = info.get("last_token_usage")
            used = last.get("total_tokens") if isinstance(last, dict) else None
            limit = info.get("model_context_window")
            if type(used) is int and used >= 0 and type(limit) is int and limit > 0:
                return {"used": used, "limit": limit}
            break
    except (OSError, ValueError, RuntimeError, TypeError):
        pass
    return None
