"""Best-effort Linux discovery of Codex and Kimi Code workers."""

import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import NamedTuple

import kimi_session
from projection import agent_text, cli_args, kimi_args, kimi_card, terminal_tasks

PROC = Path("/proc")


def _stat(process):
    # Fields 4 and 22 follow the parenthesized command, which can contain spaces.
    fields = (process / "stat").read_bytes().rsplit(b") ", 1)[1].split()
    return fields[1].decode(), int(fields[19])


class Scope(NamedTuple):
    tid: str
    session: str
    calls: list[str]


@dataclass
class Worker:
    process: Path
    parent: str
    start: int
    started_ms: int
    scope: Scope
    kimi: bool
    launcher: Scope | None = None

    @property
    def origin(self):
        return self.launcher or self.scope

    def parse(self):
        argv = (self.process / "cmdline").read_bytes().rstrip(b"\0").split(b"\0")
        binary = argv[0].rsplit(b"/", 1)[-1]
        args = [arg.decode(errors="replace") for arg in argv[1:]]
        if self.kimi:
            if binary not in (b"kimi", b"kimi-code"):
                return
            if not args and binary == b"kimi-code":
                # Kimi rewrites its entire argv after startup. Don't guess a
                # prompt from redirected logs, stdin or unrelated sessions.
                if (self.process / "exe").readlink().name not in ("kimi", "kimi-code"):
                    return
                return {"name": "Kimi Code", "info": "", "preview": ""}, ""
            return kimi_args(args, literal=True)
        if binary == b"codex" and args[:1] == ["exec"]:
            return cli_args(args[1:], literal=True)


def _scope(process):
    # Keep only scope identifiers, never the rest of the environment.
    ids = {}
    calls = []
    for entry in (process / "environ").read_bytes().split(b"\0"):
        key, _, value = entry.partition(b"=")
        if key in (b"CODEX_THREAD_ID", b"CODEX_SESSION_ID"):
            ids[key] = value.decode()
        elif key == b"CODEX_TOOL_CALL_ID":
            calls.append(value.decode())
    return Scope(
        ids.get(b"CODEX_THREAD_ID", ""), ids.get(b"CODEX_SESSION_ID", ""), calls
    )


def _workers():
    if not hasattr(os, "getuid"):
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
    for p in processes:
        if not p.name.isdecimal():
            continue
        try:
            if p.stat().st_uid != os.getuid():
                continue
            comm = (p / "comm").read_bytes().strip()
            if comm not in (b"codex", b"kimi", b"kimi-code"):
                continue
            parent, start = _stat(p)
            yield Worker(
                p,
                parent,
                start,
                boot * 1000 + start * 1000 // ticks,
                _scope(p),
                comm != b"codex",
            )
        except (OSError, ValueError, IndexError):
            continue


def _parents(worker, candidates):
    # Walk past shells and launchers, but never cross users or a reused PID.
    pid, start = worker.parent, worker.start
    seen = set()
    while pid not in ("0", "1") and pid not in seen:
        seen.add(pid)
        p = PROC / pid
        if p.stat().st_uid != os.getuid():
            break
        # A shared tmux server can retain the IDs of its very first client.
        # Only processes inside the pane can establish ownership.
        if (p / "comm").read_bytes().strip() == b"tmux: server":
            break
        parent, born = _stat(p)
        if born > start:
            break
        yield p, parent, born
        if pid in candidates:
            break
        pid, start = parent, born


def _launcher(worker, candidates, root=None):
    # A sandbox may clear all IDs and change cwd. For a detached command,
    # follow wrappers with the same scope back to the host project directory.
    nearest = None
    for p, parent, born in _parents(worker, candidates):
        if p.name in candidates:
            break
        scope = _scope(p)
        if nearest and scope != nearest:
            break
        if any(scope):
            if not scope.tid or not scope.calls:
                break
            nearest = scope
        found = nearest and (
            root is None or (p / "cwd").readlink().is_relative_to(root)
        )
        if _stat(p) != (parent, born):
            break
        if found:
            return scope


def _background_call(calls):
    if len(set(calls)) == 1 and re.fullmatch(r"[a-zA-Z0-9_.-]{1,160}", calls[0]):
        return calls[0]


def worker_snapshot():
    workers = list(_workers())
    candidates = {w.process.name for w in workers}
    for w in workers:
        if not any(w.scope):
            try:
                w.launcher = _launcher(w, candidates)
            except (OSError, ValueError, IndexError):
                # An unreadable launcher does not break a parent CLI link.
                pass
    return workers


def _ancestor(worker, candidates):
    for p, _, born in _parents(worker, candidates):
        if p.name in candidates and candidates[p.name].start == born:
            return p.name


def live_tasks(
    thread, rows, detail=None, *, children=(), workers=None, child_calls=None
):
    groups = {row.get("itemId") or row["id"]: terminal_tasks(row) for row in rows}
    tid = thread["id"]
    roots = {t["id"]: Path(t["cwd"]) for t in (thread, *children)}
    terminals = {**(child_calls or {}), tid: groups.keys()}
    candidates = {
        w.process.name: w for w in (worker_snapshot() if workers is None else workers)
    }
    linked = {}
    by_call = {}
    nested = []
    locks = None
    sessions = {}

    # Resolve parent cards before their children regardless of procfs order.
    def link(pid):
        nonlocal locks
        if pid in linked:
            return linked[pid]
        linked[pid] = None
        worker = candidates[pid]
        p = worker.process
        try:
            owner, _, calls = worker.scope
            key = next((k for k in calls if k in terminals.get(owner, ())), None)
            launcher = worker.launcher
            if launcher and launcher.tid in roots:
                matches = set(launcher.calls).intersection(
                    terminals.get(launcher.tid, ())
                )
                if len(matches) == 1:
                    if _launcher(worker, candidates) != launcher:
                        return
                    owner, key = launcher.tid, matches.pop()

            # A detached wrapper can belong to another visible CLI. Keep its
            # parent link even when we can also verify the wrapper directly.
            ancestor = None if launcher and key else _ancestor(worker, candidates)
            parent = link(ancestor) if ancestor else None
            if not key and launcher and launcher.tid in roots:
                owner = launcher.tid
                key = _background_call(launcher.calls)
                if not key or _launcher(worker, candidates, roots[owner]) != launcher:
                    return
                if parent and parent[0] != owner:
                    return
            if owner not in roots:
                owner = parent and parent[0]
            if not owner:
                return
            if not key:
                if not (p / "cwd").readlink().is_relative_to(roots[owner]):
                    return
                if parent and not calls:
                    calls = [parent[1]["terminalId"]]
                key = _background_call(calls)
                if not key:
                    return
            parsed = worker.parse()
            if not parsed:
                return
            task_id = f"proc/{pid}-{worker.start}/{key}"
            if worker.kimi and (not detail or detail in (task_id, key)):
                if locks is None:
                    locks = kimi_session.locks()
                session = kimi_session.read(worker, locks, detail=bool(detail))
                if session:
                    kimi_card(parsed[0], session)
                    sessions[task_id] = session
            if _stat(p) != (worker.parent, worker.start):
                return
        except (OSError, ValueError, IndexError):
            return
        agent, prompt = parsed
        source = "运行进程" if key in terminals.get(owner, ()) or parent else "后台进程"
        if worker.kimi or not agent["preview"]:
            source = f"#{pid} · {source}"
        agent["info"] = " · ".join(filter(None, (agent["info"], source)))
        task = dict(
            agent,
            agent=True,
            id=task_id,
            terminalId=key,
            startedAtMs=worker.started_ms,
        )
        if parent:
            task["parentId"] = parent[1]["id"]
            nested.append(task)
        elif owner != tid:
            task["parentId"] = "agent/" + owner
            nested.append(task)
        else:
            by_call.setdefault(key, []).append(task)
        linked[pid] = owner, task, prompt
        return linked[pid]

    for pid in candidates:
        link(pid)
    if detail:
        # A single foreground CLI retains its original terminal/history ID.
        direct = [] if detail.startswith("proc/") else by_call.get(detail, [])
        target = direct[0]["id"] if len(direct) == 1 else detail
        for result in linked.values():
            if not result or result[1]["id"] != target:
                continue
            _, task, prompt = result
            session = sessions.get(target)
            if target != detail and not session:
                return None
            data = {
                "name": task["name"],
                "info": task["info"],
                "effort": task.get("effort"),
                "input": agent_text(prompt),
                "output": "",
                "status": "inProgress",
            }
            if session:
                data.update(
                    kimiSession=True,
                    input=session["input"] or data["input"],
                    output=session["output"],
                )
                if session["lastUsage"]:
                    data["lastUsage"] = session["lastUsage"]
            return data
        return None
    aliases = {}
    for key, live in by_call.items():
        # Preserve direct links into history and point their children to the
        # same visible card rather than a hidden process ID.
        if key in groups:
            first = groups[key][0]
            if first["agent"] and (len(live) == 1 or first["id"] != key):
                if len(live) == 1 and len(groups[key]) == 1:
                    aliases[live[0]["id"]] = first["id"]
                    if first["name"] == "Kimi Code" and (
                        session := sessions.get(live[0]["id"])
                    ):
                        kimi_card(first, session)
                continue
        groups[key] = live
    for task in nested:
        if task["parentId"] in aliases:
            task["parentId"] = aliases[task["parentId"]]
    return [task for group in groups.values() for task in group] + nested
