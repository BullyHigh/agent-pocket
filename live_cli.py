"""Best-effort Linux discovery of Codex CLI workers inside active terminals."""

import os
from pathlib import Path

from projection import agent_text, cli_args, terminal_tasks

PROC = Path("/proc")


def _started(process):
    # Field 22 follows the parenthesized command, which can contain spaces.
    return int((process / "stat").read_bytes().rsplit(b") ", 1)[1].split()[19])


def _workers(tid, terminals):
    if not terminals or not hasattr(os, "getuid"):
        return
    try:
        processes = list(PROC.iterdir())
        ticks = os.sysconf("SC_CLK_TCK")
        boot = next(
            int(line.split()[1])
            for line in (PROC / "stat").read_bytes().splitlines()
            if line.startswith(b"btime ")
        )
    except (OSError, ValueError, StopIteration, IndexError):
        return
    thread = b"CODEX_THREAD_ID=" + tid.encode()
    calls = {b"CODEX_TOOL_CALL_ID=" + key.encode(): key for key in terminals}
    for p in processes:
        if not p.name.isdecimal():
            continue
        try:
            if (
                p.stat().st_uid != os.getuid()
                or (p / "comm").read_bytes() != b"codex\n"
            ):
                continue
            start = _started(p)
            # processId in backgroundTerminals/list is a session handle, not
            # a PID. Codex passes these two IDs through shell and Python wrappers.
            env = (p / "environ").read_bytes().split(b"\0")
            if thread not in env:
                continue
            key = next((calls[e] for e in env if e in calls), None)
            if not key:
                continue
            argv = (p / "cmdline").read_bytes().rstrip(b"\0").split(b"\0")
            if (
                argv[0].rsplit(b"/", 1)[-1] != b"codex"
                or argv[1:2] != [b"exec"]
                or start != _started(p)
            ):
                continue
            yield (
                key,
                f"proc/{p.name}-{start}/{key}",
                boot * 1000 + start * 1000 // ticks,
                [arg.decode(errors="replace") for arg in argv[2:]],
            )
        except (OSError, ValueError, IndexError):
            # The worker may have exited or procfs may restrict access.
            continue


def live_tasks(tid, rows, detail=None):
    groups = {row.get("itemId") or row["id"]: terminal_tasks(row) for row in rows}
    workers = {}
    for key, task_id, started, args in _workers(tid, groups):
        if detail and task_id != detail:
            continue
        if not (parsed := cli_args(args, literal=True)):
            continue
        agent, prompt = parsed
        agent["info"] = " · ".join(filter(None, (agent["info"], "运行进程")))
        if detail:
            return dict(agent, input=agent_text(prompt), output="", status="inProgress")
        workers.setdefault(key, []).append(
            dict(agent, agent=True, id=task_id, terminalId=key, startedAtMs=started)
        )
    if detail:
        return None
    for key, live in workers.items():
        # Preserve static batch IDs and direct CLI links into command history.
        first = groups[key][0]
        if not first["agent"] or (len(live) > 1 and first["id"] == key):
            groups[key] = live
    return [task for group in groups.values() for task in group]
