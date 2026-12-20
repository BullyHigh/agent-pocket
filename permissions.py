"""Display-only sandbox facts. Never resume a thread or use these to grant access."""

import hashlib
import json
import os
import tempfile
import time
from pathlib import Path

STORE = Path.home() / ".local/share/codex-web/permissions"
SESSIONS = Path(os.environ.get("CODEX_HOME", Path.home() / ".codex")) / "sessions"
MODES = {
    "workspace-write": "workspaceWrite",
    "read-only": "readOnly",
    "danger-full-access": "dangerFullAccess",
}


def _recent_context(path, tid, turn, cwd):
    if not path:
        return None, None
    file = Path(path).resolve(strict=True)
    if (
        not file.is_relative_to(SESSIONS.resolve(strict=True))
        or not file.match(f"rollout-*-{tid}.jsonl")
        or not file.is_file()
    ):
        return None, None
    previous = None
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
                if b'"turn_context"' not in line[:128]:
                    continue
                try:
                    entry = json.loads(line)
                except (ValueError, RecursionError):
                    continue
                if not isinstance(entry, dict) or entry.get("type") != "turn_context":
                    continue
                ctx = entry.get("payload")
                if not isinstance(ctx, dict) or not ctx.get("turn_id"):
                    continue
                policy = ctx.get("sandbox_policy")
                mode = (
                    MODES.get(str(policy.get("type")))
                    if isinstance(policy, dict)
                    else None
                )
                if ctx["turn_id"] == turn:
                    if ctx.get("cwd") == cwd:
                        return mode, previous
                    # A project move can leave the last turn under the old cwd.
                    # It only describes the previous environment.
                    return None, mode if ctx.get("cwd") else None
                if not previous and ctx.get("cwd") == cwd:
                    previous = mode
    return None, previous


def _key(tid, turn, cwd):
    return hashlib.sha256(os.fsencode(f"{tid}\0{turn}\0{cwd}")).hexdigest()


def _read(key):
    try:
        mode = (STORE / key).read_text()
        if mode in MODES.values():
            return mode
    except (OSError, UnicodeError):
        pass
    return None


def _write(key, mode):
    try:
        STORE.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=STORE) as temp:
            file = Path(temp) / key
            with file.open("w") as stream:
                os.fchmod(stream.fileno(), 0o600)
                stream.write(mode)
            os.replace(file, STORE / key)
    except OSError:
        pass


class Permissions:
    def __init__(self):
        self.latest = {}

    def remember(self, tid, turn, cwd, mode):
        if mode not in MODES.values():
            return
        key = _key(tid, turn, cwd)
        self.latest[tid] = (key, {"sandbox": mode}, 0)
        _write(key, mode)
        _write(_key(tid, "", cwd), mode)

    def lookup(self, thread, turn, refresh=False):
        tid, cwd = thread["id"], thread["cwd"]
        key = _key(tid, turn, cwd)
        old, result, retry = self.latest.get(tid, (None, {}, 0))
        if key == old and (
            "sandbox" in result or (not refresh and time.monotonic() < retry)
        ):
            return result
        mode = _read(key) if turn else None
        previous = None
        if turn and not mode:
            try:
                mode, previous = _recent_context(thread.get("path"), tid, turn, cwd)
            except (OSError, ValueError, RuntimeError, TypeError):
                pass
            if mode:
                self.remember(tid, turn, cwd, mode)
                return {"sandbox": mode}
        if mode:
            # Older installations saved only the per-turn key.
            last_key = _key(tid, "", cwd)
            if not _read(last_key):
                _write(last_key, mode)
            result = {"sandbox": mode}
            self.latest[tid] = (key, result, 0)
            return result

        # A missing context is common just after another client starts a turn.
        # The fallback must never become a confirmation for this turn.
        last = previous or _read(_key(tid, "", cwd))
        result = {"lastSandbox": last} if last else {}
        self.latest[tid] = (key, result, time.monotonic() + 30)
        return result
