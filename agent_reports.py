"""Explicit task reports from detached launchers, scoped to a parent reply."""

from typing import Literal

from pydantic import BaseModel, Field, TypeAdapter

import file_access
from projection import agent_text


class Report(BaseModel):
    id: str = Field(pattern=r"^[a-zA-Z0-9_.-]{1,100}$")
    parent: str = Field(pattern=r"^[^/]+/[^/]+$")
    name: str
    title: str
    info: str = ""
    effort: str = ""
    status: Literal["completed", "inProgress", "failed"]
    process: str = ""
    input: str = ""
    output: str = ""

    @property
    def task(self):
        return "report/" + self.id

    def detail(self):
        return {
            "name": agent_text(self.name),
            "effort": agent_text(self.effort),
            "info": agent_text(self.info),
            "input": agent_text(self.input),
            "output": agent_text(self.output),
            "status": self.status,
        }


_reports = TypeAdapter(list[Report])
MAX_REPORT_BYTES = 2 * 1024 * 1024


def load(tid):
    # Only the verified thread ID selects a file. Report content cannot
    # redirect a read to a script, log, another project or another thread.
    path = file_access.STORE / "agent-reports" / f"{tid}.json"
    try:
        with file_access.open_owned(file_access.STORE, path) as f:
            data = f.read(MAX_REPORT_BYTES + 1)
        if len(data) > MAX_REPORT_BYTES:
            return {}
        reports = _reports.validate_json(data)
        result = {r.task: r for r in reports}
        if len(result) == len(reports):
            return result
    except (OSError, ValueError):
        pass
    return {}


def attach(reports, items, thread):
    parents = {m["id"]: m for m in items if m["role"] == "assistant"}
    processes = {
        task["id"]: task
        for task in (thread or {}).get("tasks", [])
        if task["id"].startswith("proc/")
    }
    aliases = {}
    for report in reports.values():
        turn = report.parent.partition("/")[0]
        title = agent_text(report.title)[:120]
        if parent := parents.get(report.parent):
            parent.setdefault("agentReports", []).append(
                {
                    "id": turn + "/" + report.task,
                    "agentId": report.task,
                    "role": "activity",
                    "text": title,
                    "status": report.status,
                }
            )
        if thread is not None and report.status == "inProgress":
            # A process-bound report enriches an observed worker. It cannot
            # keep the card alive after the worker exits or its PID is reused.
            if report.process:
                task = processes.pop(report.process, None)
                if task is None:
                    continue
                aliases[report.process] = report.task
            else:
                task = {"agent": True}
                thread.setdefault("tasks", []).append(task)
            task.update(id=report.task, preview=title, reportTurn=turn)
            task.setdefault("name", agent_text(report.name))
            task.setdefault("effort", agent_text(report.effort))
    if aliases:
        for task in thread["tasks"]:
            if task.get("parentId") in aliases:
                task["parentId"] = aliases[task["parentId"]]
