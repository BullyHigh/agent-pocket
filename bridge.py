"""Scoped client for the existing local app-server. No shell invocations."""

import asyncio
import hashlib
import json
from collections import deque
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import HTTPException
from pydantic import BaseModel
from websockets.asyncio.client import unix_connect

import agent_reports
import attachments
from file_access import Scope, codex_home
from live_cli import live_tasks, worker_snapshot
from permissions import MODES, approval_mode
from projection import (
    MODEL_CONNECTION_ERROR,
    agent_text,
    child_task,
    cli_detail,
    command_detail,
    error_hint,
    project_item,
)
from recorded_images import recordings

SOCKET = codex_home() / "app-server-control/app-server-control.sock"
MODEL = "gpt-6.3-astra"
RPC_TIMEOUT_SECONDS = 18
STATUS_CHECK_SECONDS = 30


class RpcError(Exception):
    def __init__(self, method, code, hint=None):
        self.method = method
        self.code = code
        self.hint = hint
        super().__init__(f"{method} 请求失败（{code}）")


class Rpc:
    def __init__(self, ws):
        self.ws = ws
        self.seq = 0
        self.events = deque()
        self.turn_provider = None

    async def send(self, **msg):
        await self.ws.send(json.dumps({"jsonrpc": "2.0", **msg}))

    async def receive(self):
        return json.loads(await self.ws.recv())

    async def call(self, method, **params):
        self.seq += 1
        # Notifications may keep arriving even when the requested reply is lost.
        async with asyncio.timeout(RPC_TIMEOUT_SECONDS):
            await self.send(id=self.seq, method=method, params=params)
            while True:
                msg = await self.receive()
                if "method" in msg:
                    self.events.append(msg)
                elif msg.get("id") == self.seq:
                    if "error" in msg:
                        error = msg["error"]
                        raise RpcError(method, error.get("code"), error_hint(error))
                    return msg["result"]

    async def event(self):
        return self.events.popleft() if self.events else await self.receive()


@asynccontextmanager
async def connect(*, experimental=False):
    async with unix_connect(
        SOCKET,
        uri="ws://localhost/rpc",
        open_timeout=6,
        close_timeout=1,
        max_size=32 * 1024 * 1024,
    ) as ws:
        rpc = Rpc(ws)
        await rpc.call(
            "initialize",
            clientInfo={"name": "codex-web", "version": "0.1.0"},
            capabilities={"experimentalApi": experimental},
        )
        await rpc.send(method="initialized")
        yield rpc


def project(thread, projects):
    cwd = thread.get("cwd")
    if cwd:
        for name, path in projects.items():
            if str(path) == cwd:
                return name
    return None


def directory_label(cwd):
    if not cwd:
        return "未分组"
    path = Path(cwd)
    if path == Path.home():
        return "主目录"
    if path.is_relative_to(Path.home() / ".codex/worktrees"):
        return f"{path.name} · 工作树"
    return path.name or "根目录"


def describe(thread, projects, turn=None):
    name = project(thread, projects)
    state = thread["status"]["type"]
    if state == "active" and thread["status"].get("activeFlags"):
        state = "attention"
    if state not in ("active", "attention"):
        state = (turn or {}).get(
            "status", "failed" if state == "systemError" else "idle"
        )
    if state == "inProgress":
        state = "active"
    running = turn if turn and turn["status"] == "inProgress" else None
    receipt = thread.get("readState") or {}
    failure = error_hint((turn or {}).get("error")) if state == "failed" else None
    return {
        **({"replyError": failure} if failure else {}),
        **(
            {"unreadRevision": receipt["revision"]}
            if receipt.get("firstUnread")
            else {}
        ),
        "id": thread["id"],
        "title": thread.get("name")
        or (thread.get("preview") or "")[:48]
        or "未命名会话",
        "project": name or directory_label(thread.get("cwd")),
        "configuredProject": name is not None,
        "updated": thread.get("recencyAt") or thread["createdAt"],
        "state": state,
        "model": thread.get("model"),
        "effort": thread.get("reasoningEffort"),
        "turn": running["id"] if running else None,
        "turnStartedAt": running.get("startedAt") if running else None,
        "latest": turn["id"] if turn else None,
    }


async def _read_thread(rpc, tid):
    result = await rpc.call("thread/read", threadId=tid)
    thread = result["thread"]
    if thread["id"] != tid:
        raise HTTPException(404, "会话不匹配")
    return dict(thread, readState=result.get("readState"))


async def chat_list(rpc, **params):
    # Use the same interactive, unarchived scope for browsing and direct links.
    return await rpc.call(
        "thread/list",
        sourceKinds=[],
        modelProviders=[],
        currentAccountOnly=True,
        **params,
    )


async def inspect_thread(rpc, tid, projects, *, all_chats):
    # Use the same scope for every operation, including direct links and writes.
    if all_chats:
        page = await chat_list(rpc, includedThreadIds=[tid])
        if not any(row["id"] == tid for row in page["data"]):
            raise HTTPException(404, "当前账号下找不到该会话")
    thread = await _read_thread(rpc, tid)
    if not all_chats and project(thread, projects) is None:
        raise HTTPException(404, "找不到会话或不在允许的项目中")
    return thread


async def latest(rpc, tid):
    turns = await rpc.call(
        "thread/turns/list",
        threadId=tid,
        itemsView="notLoaded",
        limit=1,
        sortDirection="desc",
    )
    return next(iter(turns["data"]), None)


def _timed_item(item, entry):
    # Item pages and events can record completion on the envelope. Legacy turn pages
    # only have a turn completion time (in seconds) for the final reply.
    if item.get("type") != "agentMessage" or item.get("completedAtMs") is not None:
        return item
    completed = entry.get("completedAtMs")
    if (
        completed is None
        and item.get("phase") in (None, "final_answer")
        and type(entry.get("completedAt")) is int
    ):
        completed = entry["completedAt"] * 1000
    return dict(item, completedAtMs=completed) if completed is not None else item


async def _items(rpc, tid, cursor, turn=None):
    params = {"threadId": tid, "sortDirection": "desc"}
    if cursor:
        if not cursor.startswith(("i:", "t:")):
            raise HTTPException(400, "历史游标无效")
        params["cursor"] = cursor[2:]
    legacy = cursor.startswith("t:")
    if not legacy:
        try:
            scope = {"turnId": turn} if turn else {}
            r = await rpc.call(
                "thread/items/list", **params, **scope, limit=45, deferImages=True
            )
            entries = [
                (e["turnId"], _timed_item(e["item"], e)) for e in reversed(r["data"])
            ]
        except RpcError as exc:
            if cursor or exc.code not in (-32601, -32600):
                raise
            legacy = True
    if legacy and turn:
        # Older servers cannot filter turns by ID. Walk only metadata, then
        # obtain the opaque cursor just before the one turn whose body we need.
        page = await rpc.call(
            "thread/turns/list", **params, limit=100, itemsView="notLoaded"
        )
        for offset, info in enumerate(page["data"]):
            if info["id"] != turn:
                continue
            if offset:
                before = await rpc.call(
                    "thread/turns/list", **params, limit=offset, itemsView="notLoaded"
                )
                if not before.get("nextCursor"):
                    return [], None
                params["cursor"] = before["nextCursor"]
            result = await rpc.call(
                "thread/turns/list", **params, limit=1, itemsView="full"
            )
            return [
                (t["id"], item)
                for t in result["data"]
                if t["id"] == turn
                for item in t["items"]
            ], None
        token = page.get("nextCursor")
        return [], "t:" + token if token else None
    if legacy:
        r = await rpc.call("thread/turns/list", **params, limit=2, itemsView="full")
        entries = [
            (t["id"], _timed_item(item, t))
            for t in reversed(r["data"])
            for item in t["items"]
        ]
    token = r.get("nextCursor")
    return entries, (("t:" if legacy else "i:") + token) if token else None


async def stored_item(rpc, tid, key):
    turn, _, item_id = key.partition("/")
    if not turn or not item_id:
        raise HTTPException(400, "记录标识无效")
    try:
        page = await rpc.call(
            "thread/items/read", threadId=tid, turnId=turn, itemIds=[item_id]
        )
        for entry in page["data"]:
            item = entry["item"]
            if entry["turnId"] == turn and item.get("id") == item_id:
                return item
        raise HTTPException(404, "未找到这条记录")
    except RpcError as exc:
        if exc.code not in (-32601, -32600):
            raise
    cursor = ""
    seen = set()
    while cursor not in seen:
        seen.add(cursor)
        entries, following = await _items(rpc, tid, cursor, turn)
        for turn_id, item in entries:
            if turn_id == turn and item.get("id") == item_id:
                return item
        if not following:
            break
        cursor = following
    raise HTTPException(404, "未找到这条记录")


async def command(rpc, tid, key):
    item = await stored_item(rpc, tid, key)
    if item.get("type") != "commandExecution":
        raise HTTPException(404, "未找到这条命令记录")
    return command_detail(item)


def _attachments(item, turn, scope, pictures):
    return attachments.collect(item, scope, pictures.get((turn, item.get("id"))))


async def media(rpc, tid, key, index, scope, path, *, version=None):
    item = await stored_item(rpc, tid, key)
    turn = key.partition("/")[0]
    pictures = await recordings(path, tid, [(turn, item)])
    parsed = _attachments(item, turn, scope, pictures)
    if version is not None and version != parsed.version():
        raise HTTPException(409, "附件列表已变化，请刷新会话后再打开")
    if not 0 <= index < len(parsed.files):
        raise HTTPException(404, "未找到该附件")
    asset = parsed.files[index]
    source = asset.select_source()
    if isinstance(source, attachments.ImageRef):
        result = await rpc.call(
            "thread/images/read",
            threadId=tid,
            turnId=turn,
            itemId=item["id"],
            index=source.index,
            sourceKey=source.key,
        )
        source = result.get("url") or result.get("result") or ""
    asset.source = source
    return asset


def _display(item, turn, scope, pictures):
    visible = project_item(item)
    if scope is None or (not visible and item.get("type") != "functionCallOutput"):
        return visible
    result = _attachments(item, turn, scope, pictures)
    if result.links:
        visible["attachmentLinks"] = result.links
    if result.files:
        if not visible:
            visible = {"id": item["id"], "role": "activity", "text": "工具返回图片"}
        if result.text is not None:
            visible["text"] = result.text
        visible["attachments"] = [asset.summary() for asset in result.files]
        if version := result.version():
            visible["attachmentVersion"] = version
    elif item.get("type") == "imageView":
        visible["imageUnavailable"] = True
    return visible


async def history(rpc, tid, cursor, scope=None, path=None):
    entries, following = await _items(rpc, tid, cursor)
    pictures = await recordings(path, tid, entries)
    out = []
    agents = {}
    for turn_id, item in entries:
        # Completion events omit the model. Reuse only this child's earlier
        # metadata in the same turn, without fetching any child transcripts.
        if item.get("type") == "subAgentActivity":
            child = item.get("agentThreadId")
            if isinstance(child, str) and child:
                key = (turn_id, child)
                if item.get("model"):
                    agents[key] = (item["model"], item.get("reasoningEffort"))
                elif key in agents:
                    model, effort = agents[key]
                    item = dict(
                        item,
                        model=model,
                        reasoningEffort=item.get("reasoningEffort") or effort,
                    )
        visible = _display(item, turn_id, scope, pictures)
        if visible:
            visible["id"] = turn_id + "/" + visible["id"]
            out.append(visible)
    return {"items": out, "next": following}


def _accepts_input(thread):
    state = thread["status"]["type"]
    ready = thread.get("canAcceptDirectInput")
    # Codex leaves a failed turn in systemError even when it accepts a new turn.
    if state == "systemError":
        return ready is True
    return state in ("idle", "notLoaded") and ready is not False


async def check_idle(rpc, tid, projects, *, all_chats):
    t = await inspect_thread(rpc, tid, projects, all_chats=all_chats)
    if not _accepts_input(t):
        raise HTTPException(409, "会话正忙或不能直接输入，草稿已保留。")
    return t


async def _resume_idle(rpc, thread):
    tid, cwd = thread["id"], thread["cwd"]
    result = await rpc.call("thread/resume", threadId=tid, excludeTurns=True)
    # After a rename, the live session may still use an alias while the
    # thread already reports the new directory. Never redirect a different cwd.
    if result["thread"]["id"] != tid or result["cwd"] == cwd:
        return result
    try:
        old = Path(result["cwd"])
        if (
            not old.is_absolute()
            or old.resolve(strict=True) != Path(cwd)
            or not old.is_dir()
        ):
            return result
    except (OSError, RuntimeError, TypeError, ValueError):
        return result
    return await rpc.call("thread/resume", threadId=tid, excludeTurns=True, cwd=cwd)


def _compact_ready(thread, turn):
    if thread["status"]["type"] == "active" or turn["status"] == "inProgress":
        return False
    if not _accepts_input(thread):
        raise HTTPException(409, "会话暂时无法压缩。")
    return True


async def try_compact(rpc, thread, turn, projects, *, all_chats):
    # A native compact interrupts an active turn, even between tool calls.
    # Check again after resume, which also subscribes us to completion events.
    if not _compact_ready(thread, turn):
        return False
    tid = thread["id"]
    resumed = await _resume_idle(rpc, thread)
    current = await inspect_thread(rpc, tid, projects, all_chats=all_chats)
    if (
        resumed["thread"]["id"] != tid
        or resumed["cwd"] != thread["cwd"]
        or current["cwd"] != thread["cwd"]
    ):
        raise HTTPException(409, "会话配置已改变，未压缩。")
    recent = await latest(rpc, tid)
    if not recent or recent["id"] != turn["id"] or not _compact_ready(current, recent):
        return False
    await rpc.call("thread/compact/start", threadId=tid)
    return True


async def compact_result(rpc, tid, previous):
    # Acknowledgement of compact/start is not completion. Only accept events
    # for the new compaction, not a delayed completion of the previous turn.
    compact_turn = None
    try:
        async with asyncio.timeout(120):
            while True:
                event = await rpc.event()
                method = event.get("method")
                p = event.get("params", {})
                if p.get("threadId") != tid:
                    continue
                if method == "turn/completed":
                    turn = p["turn"]
                    if turn["id"] != compact_turn:
                        continue
                    if turn["status"] in ("failed", "interrupted"):
                        return "failed"
                    return "completed" if turn["status"] == "completed" else "unknown"
                if not p.get("turnId") or p["turnId"] == previous:
                    continue
                if method == "thread/compacted":
                    return "completed"
                if (
                    method in ("item/started", "item/completed")
                    and p["item"]["type"] == "contextCompaction"
                ):
                    compact_turn = p["turnId"]
    except TimeoutError:
        return "unknown"


async def usage(rpc, *, credits=False):
    result = await rpc.call(
        "account/rateLimits/read", excludeResetCreditDetails=not credits
    )
    buckets = result.get("rateLimitsByLimitId") or {"codex": result.get("rateLimits")}
    windows = []
    for name, bucket in buckets.items():
        if not bucket:
            continue
        for period in ("primary", "secondary"):
            value = bucket.get(period)
            if not value or type(value.get("usedPercent")) not in (int, float):
                continue
            windows.append(
                {
                    "name": bucket.get("limitName")
                    or ("Codex" if name == "codex" else name),
                    "minutes": value.get("windowDurationMins"),
                    "used": value["usedPercent"],
                    "resets": value.get("resetsAt"),
                }
            )
    if not credits:
        return windows  # Older installed clients expect an array.
    summary = result.get("rateLimitResetCredits") or {}
    count = summary.get("availableCount")
    report = {"windows": windows}
    if type(count) is int and count > 0:
        # The detail list can be absent or capped. Never expose credit IDs.
        report["resetCredits"] = {
            "count": count,
            "expirations": [
                card["expiresAt"]
                for card in summary.get("credits") or []
                if card.get("status") == "available" and "expiresAt" in card
            ][:count],
        }
    return report


async def _rows(rpc, method, **params):
    cursor = None
    seen = set()
    while True:
        page = await rpc.call(method, **params, cursor=cursor)
        for entry in page["data"]:
            yield entry
        cursor = page.get("nextCursor")
        if not cursor or cursor in seen:
            return
        seen.add(cursor)


async def check_directory_idle(rpc, path, running):
    async for thread in _rows(
        rpc,
        "thread/list",
        modelProviders=[],
        sourceKinds=[],
        useStateDbOnly=True,
        limit=100,
    ):
        if thread["status"]["type"] != "active" and thread["id"] not in running:
            continue
        if Path(thread["cwd"]).resolve().is_relative_to(path):
            raise HTTPException(409, "目录内还有运行中的任务，请等任务结束后再操作。")


async def _terminals(rpc, thread):
    if thread["status"]["type"] == "notLoaded":
        return []
    terminals = []
    # These methods are optional on older servers. Bound the extra wait and
    # let one source report even if the other is unavailable.
    try:
        async with asyncio.timeout(1):
            async for row in _rows(
                rpc, "thread/backgroundTerminals/list", threadId=thread["id"], limit=100
            ):
                terminals.append(row)
    except (RpcError, TimeoutError):
        pass

    return terminals


async def _children(rpc, thread, projects, workers, all_chats):
    """Follow verified parent links. Session IDs alone never authorize a worker."""
    root = thread["id"]
    owners = {w.origin.tid for w in workers if w.origin.session == root}
    if thread["status"]["type"] == "notLoaded" and not owners - {root}:
        return {}
    seen = {root}
    children = {}
    pending = deque([root])
    try:
        async with asyncio.timeout(1):
            while pending:
                parent = pending.popleft()
                async for child in _rows(
                    rpc,
                    "thread/list",
                    parentThreadId=parent,
                    limit=100,
                    sourceKinds=[
                        "subAgent",
                        "subAgentThreadSpawn",
                        "subAgentReview",
                        "subAgentCompact",
                        "subAgentOther",
                    ],
                ):
                    cid = child["id"]
                    if (
                        cid in seen
                        or child.get("parentThreadId") != parent
                        or (not all_chats and project(child, projects) is None)
                    ):
                        continue
                    seen.add(cid)
                    active = child["status"]["type"] == "active"
                    if active or cid in owners:
                        children[cid] = child
                    if active:
                        pending.append(cid)
    except (RpcError, TimeoutError):
        pass
    return children


async def _live_tasks(rpc, thread, projects, all_chats, detail=None):
    rows = await _terminals(rpc, thread)
    workers = await asyncio.to_thread(worker_snapshot)
    children = await _children(rpc, thread, projects, workers, all_chats)
    # Worker IDs only select which verified children to query. Keep terminal
    # IDs scoped to their owner and never project a child's shell commands.
    owners = {w.origin.tid for w in workers}
    child_calls = {}
    try:
        async with asyncio.timeout(1):
            for cid, child in children.items():
                if cid in owners and child["status"]["type"] == "active":
                    child_calls[cid] = {
                        row.get("itemId") or row["id"]
                        for row in await _terminals(rpc, child)
                    }
    except TimeoutError:
        pass
    live = await asyncio.to_thread(
        live_tasks,
        thread,
        rows,
        detail,
        children=children.values(),
        workers=workers,
        child_calls=child_calls,
    )
    return live, children


async def running_tasks(rpc, thread, projects, *, all_chats=False):
    live, children = await _live_tasks(rpc, thread, projects, all_chats)
    tasks = {task["id"]: task for task in live}
    for child in children.values():
        if child["status"]["type"] != "active":
            continue
        task = child_task(child)
        if child["parentThreadId"] != thread["id"]:
            task["parentId"] = "agent/" + child["parentThreadId"]
        tasks[task["id"]] = task
    return list(tasks.values())


async def agent_detail(rpc, tid, task, turn, projects, *, all_chats=False):
    thread = await inspect_thread(rpc, tid, projects, all_chats=all_chats)
    if task.startswith("report/"):
        reports = await asyncio.to_thread(agent_reports.load, tid)
        report = reports.get(task)
        if report and turn == report.parent.partition("/")[0]:
            parent = await stored_item(rpc, tid, report.parent)
            if parent.get("type") == "agentMessage":
                return report.detail()
        raise HTTPException(404, "未找到这个子 Agent 的任务记录")
    if task.startswith("proc/"):
        data, _ = await _live_tasks(rpc, thread, projects, all_chats, task)
        if data:
            return data
        raise HTTPException(404, "进程已结束或无法读取")
    if task.startswith("agent/"):
        child_id = task.removeprefix("agent/")
        child = await _read_thread(rpc, child_id)
        if child.get("parentThreadId") != tid:
            children = await _children(rpc, thread, projects, [], all_chats)
            if child_id not in children:
                raise HTTPException(404, "未找到这个子 Agent")
            child = children[child_id]
        if not all_chats and project(child, projects) is None:
            raise HTTPException(404, "未找到这个子 Agent")
        agent = child_task(child)
        latest_turn = await latest(rpc, child_id)
        inputs, outputs = [], []
        if latest_turn:
            # Forked children can inherit parent history. Only read their own latest turn.
            target = latest_turn["id"]
            cursor = ""
            seen = set()
            while cursor not in seen:
                seen.add(cursor)
                entries, following = await _items(rpc, child_id, cursor, target)
                for turn_id, item in reversed(entries):
                    if turn_id != target or item.get("type") not in (
                        "userMessage",
                        "agentMessage",
                    ):
                        continue
                    message = project_item(item)
                    if message and (text := agent_text(message["text"])):
                        (inputs if message["role"] == "user" else outputs).append(text)
                if inputs or not following:
                    break
                cursor = following
        running = child["status"]["type"] == "active"
        return {
            "name": agent["name"],
            "info": agent["info"],
            "effort": agent.get("effort"),
            "input": "\n\n".join(reversed(inputs)) or agent_text(child.get("preview")),
            "output": "\n\n".join(reversed(outputs)),
            "status": "inProgress"
            if running
            else (latest_turn or {}).get("status", "completed"),
        }

    index = None
    if task.startswith("batch/"):
        position, _, task = task.removeprefix("batch/").partition("/")
        if (
            not task
            or not position.isascii()
            or not position.isdigit()
            or len(position) > 2
        ):
            raise HTTPException(404, "未找到子 Agent 记录")
        index = int(position)

    async def terminal_detail(row, data):
        if data["status"] == "inProgress" and data["name"] == "Kimi Code":
            live = await asyncio.to_thread(live_tasks, thread, [row], task)
            if live:
                live["input"] = live["input"] or data["input"]
                return live
        return data

    # Running terminals can appear before the command is written into history.
    if turn:
        try:
            item = await stored_item(rpc, tid, f"{turn}/{task}")
        except HTTPException as exc:
            if exc.status_code != 404:
                raise
        else:
            if item.get("type") == "commandExecution" and (
                data := cli_detail(item, index)
            ):
                return await terminal_detail(item, data)
            raise HTTPException(404, "这条记录不是子 Agent")
    async for row in _rows(
        rpc, "thread/backgroundTerminals/list", threadId=tid, limit=100
    ):
        if row.get("itemId") == task and (data := cli_detail(row, index)):
            return await terminal_detail(row, data)
    raise HTTPException(404, "未找到子 Agent 记录")


def queue_entries(rpc, tid):
    return _rows(rpc, "thread/queue/list", threadId=tid)


def input_preview(client_id, content, cwd):
    item = {"id": client_id, "type": "userMessage", "content": content}
    visible = project_item(item)
    # Queue previews only expose filenames, including local images from the CLI.
    scope = Scope(cwd, "", project_files=True)
    parsed = attachments.collect(item, scope)
    files = [a.name for a in parsed.files]
    for part in content:
        if part["type"] in ("skill", "mention"):
            files.append(part["name"])
        elif part["type"] in ("audio", "localAudio"):
            files.append("音频")
    return {
        "clientId": client_id,
        "text": parsed.text if parsed.text is not None else visible["text"],
        "files": files,
    }


def queue_message(entry, cwd):
    client_id = entry.get("clientUserMessageId") or entry["id"]
    return {
        **input_preview(client_id, entry["input"], cwd),
        "id": entry["id"],
        "version": hashlib.sha256(
            json.dumps(entry["input"], sort_keys=True).encode()
        ).hexdigest(),
    }


async def queued(rpc, tid, cwd):
    try:
        items = [queue_message(entry, cwd) async for entry in queue_entries(rpc, tid)]
    except (RpcError, TimeoutError):
        return None
    return {"count": len(items), "items": items}


def edited_input(content, message, text):
    if not text.strip() and not message["files"]:
        raise HTTPException(400, "消息不能为空")
    # Preserve the upload suffix and non-text inputs from the server, never
    # accept local paths supplied by a queue management request.
    parts = [p for p in content if p["type"] != "text"]
    original = "\n".join(p["text"] for p in content if p["type"] == "text")
    # Projection skips empty text parts. Only copy a suffix that was actually
    # removed by attachments.collect, not an arbitrary tail of the old prompt.
    body = message["text"]
    suffix = original.removeprefix(body)
    if not body and suffix.startswith(attachments.MARKER.lstrip()):
        suffix = "\n\n" + suffix
    elif not original.startswith(body + attachments.MARKER):
        suffix = ""
    return [{"type": "text", "text": text + suffix}, *parts]


async def change_queue(rpc, p, projects, *, all_chats):
    tid = str(p.id)
    thread = await inspect_thread(rpc, tid, projects, all_chats=all_chats)
    if p.action != "cancel":
        turn = await latest(rpc, tid)
        active = turn["id"] if turn and turn["status"] == "inProgress" else None
        if active != p.turn or (p.action == "steer" and not active):
            raise HTTPException(409, "轮次已变化，未修改队列。")
        if thread.get("canAcceptDirectInput") is False:
            raise HTTPException(409, "该会话暂不能接收消息。")
    # Reorder needs the complete server list, including any later pages.
    moving = p.action in ("up", "down")
    ids = []
    entry = None
    async for row in queue_entries(rpc, tid):
        ids.append(row["id"])
        if row["id"] == p.item:
            entry = row
            if not moving:
                break
    if entry is None:
        raise HTTPException(409, "这条消息已出队，请核对会话记录。")
    message = queue_message(entry, Path(thread["cwd"]))
    if message["version"] != p.version:
        raise HTTPException(409, "这条消息已改变，请核对最新内容。")
    if moving:
        i = ids.index(p.item)
        j = i + (1 if p.action == "down" else -1)
        if not 0 <= j < len(ids) or ids[j] != p.neighbor:
            raise HTTPException(409, "排队顺序已变化，请核对后再移动。")
        ids[i], ids[j] = ids[j], ids[i]
        # Codex rejects a changed set of IDs and returns {} on success.
        try:
            await rpc.call(
                "thread/queue/reorder", threadId=tid, queuedSubmissionIds=ids
            )
        except RpcError as exc:
            raise HTTPException(409, "未能调整顺序，请核对最新队列。") from exc
        return
    target = {"threadId": tid, "queuedSubmissionId": p.item}
    if p.action == "edit":
        content = edited_input(entry["input"], message, p.text)
        result = await rpc.call("thread/queue/update", **target, input=content)
        if result["queuedSubmission"]["id"] != p.item:
            raise HTTPException(409, "修改结果未确认，请核对队列。")
        return
    # Never steer unless this specific entry was successfully claimed. A
    # concurrent consumer or a repeated request must not send a second copy.
    result = await rpc.call("thread/queue/delete", **target)
    if result["deleted"] is not True:
        raise HTTPException(409, "消息已不在队列中，请核对会话记录。")
    if p.action == "steer":
        try:
            result = await rpc.call(
                "turn/steer",
                threadId=tid,
                expectedTurnId=p.turn,
                clientUserMessageId=entry["clientUserMessageId"],
                input=entry["input"],
            )
        except RpcError as exc:
            raise HTTPException(
                409, "已移出队列，但当前轮次没有接受插入。请核对记录后再发送。"
            ) from exc
        if result.get("turnId") != p.turn:
            raise HTTPException(409, "已移出队列，插入结果未确认，请核对记录。")
        return message


async def followup(rpc, p, projects, *, all_chats):
    tid = str(p.id)
    thread = await inspect_thread(rpc, tid, projects, all_chats=all_chats)
    if thread.get("canAcceptDirectInput") is False:
        raise HTTPException(409, "该会话不能接收消息，请刷新。")
    turn = await latest(rpc, tid)
    if not turn or turn["id"] != p.turn or turn["status"] != "inProgress":
        raise HTTPException(409, "当前轮次已经改变，消息未发送。")
    params = {
        "threadId": tid,
        "clientUserMessageId": str(p.request),
        "input": attachments.inputs(p, Path(thread["cwd"])),
    }
    message = None
    if p.mode == "steer":
        message = input_preview(str(p.request), params["input"], Path(thread["cwd"]))
        result = await rpc.call("turn/steer", expectedTurnId=p.turn, **params)
        if result.get("turnId") != p.turn:
            raise HTTPException(409, "轮次不匹配，请先核对记录。")
    else:
        result = await rpc.call("thread/queue/add", **params)
        if result["queuedSubmission"]["clientUserMessageId"] != str(p.request):
            raise HTTPException(409, "队列状态未确认，请先核对记录。")
    return {"id": tid, "turn": p.turn, "mode": p.mode}, message


async def models(rpc):
    choices = []
    cursor = None
    while True:
        page = await rpc.call("model/list", limit=100, cursor=cursor)
        for model in page["data"]:
            if model.get("hidden"):
                continue
            choices.append(
                {
                    "id": model["model"],
                    "name": model["displayName"],
                    "efforts": [
                        e["reasoningEffort"] for e in model["supportedReasoningEfforts"]
                    ],
                    "defaultEffort": model["defaultReasoningEffort"],
                }
            )
        cursor = page.get("nextCursor")
        if not cursor:
            return choices


class ModelChoice(BaseModel):
    model: str
    effort: str

    async def check(self, rpc):
        if not any(
            m["id"] == self.model and self.effort in m["efforts"]
            for m in await models(rpc)
        ):
            raise HTTPException(409, "模型或推理强度不可用，请重新选择。")


async def begin(rpc, payload, projects, created, project_id=None, *, all_chats):
    choice = payload.choice
    overrides = {}
    if payload.approval == "never":
        overrides["approvalPolicy"] = "never"
    elif payload.approval:
        overrides["approvalPolicy"] = "on-request"
        overrides["approvalsReviewer"] = (
            "user" if payload.approval == "manual" else "auto_review"
        )
    if choice:
        await choice.check(rpc)
    if payload.id:
        tid = str(payload.id)
        thread = await check_idle(rpc, tid, projects, all_chats=all_chats)
        cwd = thread["cwd"]
        content = attachments.inputs(payload, Path(cwd))
        result = await _resume_idle(rpc, thread)
        if result["thread"]["id"] != tid or result["cwd"] != thread["cwd"]:
            raise HTTPException(409, "会话配置已改变，未发送。")
        policy = result.get("approvalPolicy")
        if policy not in ("never", "on-request", "untrusted", "on-failure") and not (
            isinstance(policy, dict) and "granular" in policy
        ):
            raise HTTPException(409, "无法确认会话审批方式，未发送。")
        sandbox = result.get("sandbox", {}).get("type")
        if sandbox not in MODES.values():
            raise HTTPException(409, "无法确认权限，请在原客户端继续。")
        resumed = await check_idle(rpc, tid, projects, all_chats=all_chats)
        if resumed["cwd"] != cwd:
            raise HTTPException(409, "会话目录已改变，未发送。")
    else:
        cwd = str(projects[payload.project])
        content = attachments.inputs(payload, projects[payload.project])
        model = choice.model if choice else MODEL
        sandbox = payload.sandbox or "workspaceWrite"
        overrides.setdefault("approvalPolicy", "on-request")
        result = await rpc.call(
            "thread/start",
            cwd=cwd,
            model=model,
            sandbox=next(k for k, v in MODES.items() if v == sandbox),
            **overrides,
            **({"projectId": project_id} if project_id else {}),
        )
        tid = result["thread"]["id"]
        if (
            result.get("cwd") != cwd
            or (project_id and result["thread"].get("projectId") != project_id)
            or result.get("model") != model
            or result.get("approvalPolicy") != overrides["approvalPolicy"]
            or result.get("sandbox", {}).get("type") != sandbox
            or (
                payload.approval
                and approval_mode(
                    result.get("approvalPolicy"), result.get("approvalsReviewer")
                )
                != payload.approval
            )
        ):
            raise HTTPException(409, "新会话配置不符，未发送。")
        created.append(tid)
        title = (
            payload.title.strip()
            or (payload.text.strip() or "附件消息").splitlines()[0][:40]
        )
        await rpc.call("thread/name/set", threadId=tid, name=title)
    params = {
        "threadId": tid,
        "input": content,
        "clientUserMessageId": str(payload.request),
    }
    if payload.id:
        # Resuming an already loaded thread can ignore configuration overrides.
        # Apply explicit changes atomically with the next direct turn instead.
        params.update(overrides)
        if payload.sandbox:
            params["sandboxPolicy"] = {"type": payload.sandbox}
    if choice:
        params.update(model=choice.model, effort=choice.effort)
    elif not payload.id:
        params["effort"] = "high"
    # Only a direct submission owns this connection and its model events.
    rpc.turn_provider = result.get("modelProvider") or result["thread"].get(
        "modelProvider"
    )
    started = await rpc.call("turn/start", **params)
    approval = payload.approval or approval_mode(
        result.get("approvalPolicy"), result.get("approvalsReviewer")
    )
    return (
        tid,
        started["turn"]["id"],
        payload.sandbox or sandbox,
        approval,
        cwd,
        result["thread"].get("path"),
    )


async def fork_side_chat(rpc, parent, choice=None):
    result = await rpc.call(
        "thread/fork",
        threadId=parent["id"],
        cwd=parent["cwd"],
        modelProvider=parent["modelProvider"],
        model=choice.model if choice else parent.get("model"),
        ephemeral=True,
        excludeTurns=True,
        sandbox="read-only",
        approvalPolicy="never",
    )
    side = result["thread"]
    if (
        not side["id"]
        or side["id"] == parent["id"]
        or side.get("forkedFromId") != parent["id"]
        or not side.get("ephemeral")
        or result["cwd"] != parent["cwd"]
        or result["modelProvider"] != parent["modelProvider"]
        or result["sandbox"]["type"] != "readOnly"
        or result["approvalPolicy"] != "never"
    ):
        raise HTTPException(409, "无法确认临时侧问的会话和权限，未发送。")
    # Place the boundary after inherited history, including any unfinished work.
    await rpc.call(
        "thread/inject_items",
        threadId=side["id"],
        items=[
            {
                "type": "message",
                "role": "developer",
                "content": [
                    {
                        "type": "input_text",
                        "text": (
                            "This is a temporary read-only side chat. Earlier history "
                            "is reference only. Answer questions submitted after this "
                            "boundary. Do not continue the parent task, make changes, "
                            "contact subagents, schedule work or request approvals."
                        ),
                    }
                ],
            }
        ],
    )
    return side["id"], {
        "model": result.get("model") or side.get("model") or parent.get("model"),
        "effort": choice.effort if choice else "medium",
    }


async def side_reply(rpc, tid, turn, send):
    while True:
        event = await rpc.event()
        p = event.get("params", {})
        if p.get("threadId") != tid:
            continue
        method = event.get("method")
        if "id" in event and method:
            raise HTTPException(409, "侧问需要额外操作，请在主对话中处理。")
        if method == "turn/completed" and p["turn"]["id"] == turn:
            if p["turn"]["status"] != "completed":
                return error_hint(p["turn"].get("error")) or "侧问未完成。"
            return None
        if p.get("turnId") != turn:
            continue
        if method == "item/agentMessage/delta":
            await send({"id": p["itemId"], "delta": p["delta"]})
        elif method == "item/completed" and p["item"]["type"] == "agentMessage":
            item = project_item(_timed_item(p["item"], p))
            if item:
                await send(
                    {
                        k: item[k]
                        for k in ("id", "text", "phase", "completedAtMs")
                        if k in item
                    }
                )


async def stream(
    rpc, tid, turn, publish, inbox=None, *, scope=None, path=None, diagnose=None
):
    # The submitting connection belongs to the worker, never to a browser tab.
    current = None
    tools = set()

    def finished(result):
        if (
            diagnose
            and result.get("status") == "failed"
            and error_hint(result.get("error")) == MODEL_CONNECTION_ERROR
        ):
            diagnose()

    loop = asyncio.get_running_loop()
    check_at = loop.time() + STATUS_CHECK_SECONDS
    while True:
        try:
            event = await asyncio.wait_for(rpc.event(), check_at - loop.time())
        except TimeoutError:
            # A missed completion event must not keep this thread busy forever.
            # This is a status check, never a limit on the duration of a turn.
            recent = await latest(rpc, tid)
            if recent and (recent["id"] != turn or recent["status"] != "inProgress"):
                if recent["id"] == turn:
                    finished(recent)
                return
            if diagnose and recent and not tools and not (inbox and inbox.pending):
                diagnose()
            check_at = loop.time() + STATUS_CHECK_SECONDS
            continue
        p = event.get("params", {})
        if p.get("threadId") != tid:
            continue
        method = event.get("method")
        if inbox is not None:
            inbox.observe(rpc, event)
        if method == "turn/completed" and p["turn"]["id"] == turn:
            finished(p["turn"])
            return
        if p.get("turnId") != turn:
            continue
        check_at = loop.time() + STATUS_CHECK_SECONDS
        if method == "error":
            if diagnose and error_hint(p.get("error")) == MODEL_CONNECTION_ERROR:
                diagnose()
        elif method == "item/agentMessage/delta":
            key = turn + "/" + p["itemId"]
            if not current or current["id"] != key:
                current = {"id": key, "role": "assistant", "text": ""}
            current["text"] += p["delta"]
            publish(current)
        elif method in ("item/started", "item/completed"):
            raw = p["item"]
            if method == "item/completed":
                raw = _timed_item(raw, p)
                tools.discard(raw.get("id"))
            elif raw.get("type") in (
                "commandExecution",
                "fileChange",
                "mcpToolCall",
                "dynamicToolCall",
                "collabAgentToolCall",
                "webSearch",
                "imageGeneration",
                "sleep",
            ):
                tools.add(raw.get("id"))
            if method == "item/completed" and scope is not None:
                pictures = await recordings(path, tid, [(turn, raw)])
                item = _display(raw, turn, scope, pictures)
            else:
                item = project_item(raw)
            if not item:
                continue
            item["id"] = turn + "/" + item["id"]
            if raw["type"] == "contextCompaction":
                item["compacting"] = method == "item/started"
                item["status"] = "inProgress" if item["compacting"] else "completed"
            if item["role"] == "activity":
                publish(item)
            elif item["role"] == "assistant" and method == "item/started":
                current = item
            elif item["role"] == "assistant":
                current = None
                publish(item)
