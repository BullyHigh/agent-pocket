"""Read the current Kimi CLI turn of an already scoped live worker."""

import io
import json
import os
import re
from pathlib import Path

from file_access import open_owned
from projection import agent_text

HOME = Path.home() / ".kimi-code"
WIRE_LIMIT = 16 * 1024 * 1024


def _object(path, limit):
    with open_owned(HOME, path) as f:
        data = f.read(limit + 1)
    if len(data) > limit:
        raise ValueError
    result = json.loads(data)
    if not isinstance(result, dict):
        raise TypeError
    return result


def locks():
    """Index once per procfs snapshot. A lock on its own grants no access."""
    result = {}
    try:
        for path in (HOME / "locks/sessions").glob("session_*.lock"):
            if not re.fullmatch(r"session_[a-f0-9-]{36}", path.stem):
                continue
            try:
                lock = _object(path, 4096)
            except (OSError, ValueError, TypeError, RecursionError):
                continue
            pid, started = lock.get("pid"), lock.get("startedAt")
            if (
                type(pid) is int
                and type(started) is int
                and lock.get("hostname") == os.uname().nodename
                and lock.get("clientIdentity") == "kimi_code_cli"
            ):
                result.setdefault(str(pid), []).append((path, started))
    except OSError:
        pass
    return result


def _usage(data):
    if not isinstance(data, dict):
        return
    values = [
        data.get(k, 0) for k in ("inputOther", "inputCacheRead", "inputCacheCreation")
    ]
    output = data.get("output")
    if "inputOther" in data and all(
        type(n) is int and n >= 0 for n in (*values, output)
    ):
        return {"input": sum(values), "output": output}


def _model(value):
    if (
        isinstance(value, str)
        and re.fullmatch(r"[\w.-]+(?:/[\w.-]+)?", value)
        and len(value) <= 100
    ):
        return agent_text(value.removeprefix("kimi-code/"))


def _turn(wire, started, detail):
    # Resumes append to an existing transcript. Only the model binding can
    # carry over from an earlier invocation. Never expose injected context.
    model = effort = turn = usage = None
    prompt = ""
    parts = []
    markers = (b'"profile.bind"', b'"turn.prompt"', b'"usage.record"')
    for line in wire:
        if not line.endswith(b"\n"):
            continue
        # Skip large tool results and reasoning before decoding JSON.
        header = line[:256]
        if not any(key in header for key in markers) and not (
            detail
            and b'"context.append_loop_event"' in header
            and b'"content.part"' in header
            and b'"text"' in header
        ):
            continue
        try:
            row = json.loads(line)
        except (ValueError, RecursionError):
            continue
        if not isinstance(row, dict) or row.get("agentId") != "main":
            continue
        kind = row.get("type")
        if kind == "profile.bind":
            model = _model(row.get("modelAlias"))
            effort = row.get("thinkingEffort")
            continue
        if type(row.get("time")) is not int or row["time"] < started:
            continue
        if kind == "turn.prompt":
            origin = row.get("origin")
            if not isinstance(origin, dict) or origin.get("kind") != "user":
                continue
            turn = row.get("turnId")
            prompt = "\n".join(
                part["text"]
                for part in row.get("input", [])
                if isinstance(part, dict)
                and part.get("type") == "text"
                and isinstance(part.get("text"), str)
            )
            parts.clear()
            usage = None
        elif (
            kind == "usage.record"
            and row.get("usageScope") == "turn"
            and turn is not None
        ):
            model = _model(row.get("model")) or model
            usage = _usage(row.get("usage"))
        elif detail and kind == "context.append_loop_event" and turn is not None:
            event = row.get("event")
            if not isinstance(event, dict) or str(event.get("turnId")) != str(turn):
                continue
            part = event.get("part")
            if (
                event.get("type") == "content.part"
                and isinstance(part, dict)
                and part.get("type") == "text"
                and isinstance(part.get("text"), str)
            ):
                parts.append(part["text"])
    if turn is None and not model:
        return
    return {
        "model": model,
        "effort": effort,
        "input": agent_text(prompt),
        "output": agent_text("\n\n".join(parts)),
        "lastUsage": usage,
    }


def read(worker, index, *, detail):
    pid = worker.process.name
    # Linux boot time has whole-second precision. Never accept a stale lock
    # from a previous process that used this PID.
    matches = [(p, t) for p, t in index.get(pid, ()) if t >= worker.started_ms]
    if len(matches) != 1:
        return
    lock, started = matches[0]
    try:
        cwd = str((worker.process / "cwd").readlink())
        folders = list((HOME / "sessions").glob("*/" + lock.stem))
        if len(folders) != 1:
            return
        folder = folders[0]
        state = _object(folder / "state.json", 1024 * 1024)
        if state.get("id") != lock.stem or state.get("cwd") != cwd:
            return
        with open_owned(HOME, folder / "agents/main/wire.jsonl") as wire:
            size = os.fstat(wire.fileno()).st_size
            if size > WIRE_LIMIT:
                wire.seek(size - WIRE_LIMIT)
            snapshot = io.BytesIO(wire.read(WIRE_LIMIT))
        if size > WIRE_LIMIT:
            snapshot.readline()
        result = _turn(snapshot, started, detail)
        current = _object(lock, 4096)
        if current.get("pid") == int(pid) and current.get("startedAt") == started:
            return result
    except (OSError, ValueError, TypeError, RecursionError):
        return
