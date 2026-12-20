"""Pending Codex requests live only as long as the originating RPC connection."""

import asyncio
import json
from uuid import uuid4

from fastapi import HTTPException

from projection import _command_text

COMMAND = "item/commandExecution/requestApproval"
PATCH = "item/fileChange/requestApproval"
PERMISSIONS = "item/permissions/requestApproval"
QUESTION = "item/tool/requestUserInput"
MCP = "mcpServer/elicitation/request"


def _permissions(profile):
    lines = []
    if (profile.get("network") or {}).get("enabled"):
        lines.append("允许访问网络")
    fs = profile.get("fileSystem") or {}
    for key, label in (("read", "读取"), ("write", "写入")):
        for path in fs.get(key) or []:
            lines.append(f"{label} · {path}")
    for entry in fs.get("entries") or []:
        path = entry["path"]
        location = (
            path.get("path")
            or path.get("pattern")
            or json.dumps(path.get("value"), ensure_ascii=False)
        )
        mode = entry["access"]
        label = {"read": "读取", "write": "写入", "deny": "禁止"}.get(mode, mode)
        lines.append(f"{label} · {location}")
    return "\n".join(dict.fromkeys(lines)) or json.dumps(
        profile, ensure_ascii=False, indent=2
    )


def _patch(changes):
    parts = []
    for file in changes:
        kind = file["kind"]
        label = {"add": "新增", "delete": "删除", "update": "修改"}.get(
            kind["type"], "变更"
        )
        target = kind.get("move_path")
        path = file["path"] + (f" → {target}" if target else "")
        parts.append(f"{label} · {path}\n{file.get('diff', '')}")
    return "\n".join(parts)


def _prompt(method, p, changes):
    """Build both the display and the exact replies here. Never forward client RPC."""
    info = {
        "reason": p.get("reason"),
        "cwd": p.get("cwd"),
        "environment": p.get("environmentId"),
    }
    replies = {}
    if method in (COMMAND, PATCH):
        available = p.get("availableDecisions")
        if available is None:
            available = ["accept", "decline", "cancel"]
            if method == PATCH:
                available.append("acceptForSession")
        for decision in ("accept", "acceptForSession", "decline", "cancel"):
            if decision in available:
                replies[decision] = {"decision": decision}
        if method == COMMAND:
            network = p.get("networkApprovalContext")
            info["title"] = (
                "网络访问"
                if network
                else ("终端输入" if p.get("kind") == "writeStdin" else "执行命令")
            )
            info["command"] = p.get("command")
            if network:
                info["network"] = f"{network['protocol']} · {network['host']}"
            if p.get("additionalPermissions"):
                info["permissions"] = _permissions(p["additionalPermissions"])
            if not network and not info["command"]:
                info["note"] = "未收到操作内容，暂时无法核对并批准。"
                replies.pop("accept", None)
                replies.pop("acceptForSession", None)
        else:
            info.update(
                title="文件变更", patch=_patch(changes), root=p.get("grantRoot")
            )
            if not changes:
                info["note"] = "未收到文件变更内容，暂时无法核对并批准。"
                replies.pop("accept", None)
                replies.pop("acceptForSession", None)
    elif method == PERMISSIONS:
        profile = {
            k: p["permissions"][k]
            for k in ("network", "fileSystem")
            if p["permissions"].get(k)
        }
        info.update(title="申请权限", permissions=_permissions(profile))
        replies = {
            "turn": {"permissions": profile, "scope": "turn"},
            "session": {"permissions": profile, "scope": "session"},
            "decline": {"permissions": {}, "scope": "turn"},
        }
    elif method == QUESTION:
        info.update(title="需要你回复", questions=p["questions"])
        replies = {"answer": None, "decline": {"answers": {}}}
    elif method == MCP:
        info.update(
            title="工具请求",
            server=p.get("serverName"),
            reason=p.get("message") or p.get("description"),
        )
        schema = p.get("requestedSchema") or {}
        replies = {"decline": {"action": "decline", "content": None, "_meta": None}}
        if (
            p.get("mode") == "form"
            and not schema.get("properties")
            and not schema.get("required")
        ):
            replies["accept"] = {"action": "accept", "content": {}, "_meta": None}
        else:
            info["note"] = "此工具需要额外表单或身份验证，可在原客户端完成。"
    else:
        return None
    for key, text in list(info.items()):
        if isinstance(text, str):
            info[key] = _command_text(text)
            if info[key] != text:
                info["redacted"] = True
    info["decisions"] = list(replies)
    info["id"] = str(uuid4())
    return info, replies


class Inbox:
    def __init__(self, turn):
        self.turn = turn
        self.pending = {}
        self.changes = {}
        self.ready = asyncio.Event()

    def observe(self, rpc, event):
        method = event.get("method")
        p = event.get("params", {})
        if method == "serverRequest/resolved":
            self.pending.pop(p.get("requestId"), None)
            return
        if p.get("turnId") != self.turn:
            return
        if method == "item/started":
            item = p["item"]
            if item["type"] == "fileChange":
                self.changes[item["id"]] = item.get("changes", [])
        if method == "item/completed":
            item_id = p["item"]["id"]
            self.changes.pop(item_id, None)
            for key, entry in list(self.pending.items()):
                if entry[0] == item_id:
                    self.pending.pop(key)
        if "id" not in event:
            return
        item_id = p.get("itemId")
        prompt = _prompt(method, p, self.changes.get(item_id, []))
        if prompt:
            self.pending[event["id"]] = (item_id, *prompt, rpc)
            self.ready.set()

    def summaries(self):
        return [info for _, info, _, _ in self.pending.values()]

    def close(self):
        self.pending.clear()
        self.changes.clear()
        self.ready.set()

    async def respond(self, token, decision, answers):
        for key, (_, info, replies, rpc) in self.pending.items():
            if info["id"] != token:
                continue
            if decision not in replies:
                raise HTTPException(400, "此请求不支持该选项")
            result = replies[decision]
            if decision == "answer":
                ids = {q["id"] for q in info["questions"]}
                if set(answers) != ids or not all(v.strip() for v in answers.values()):
                    raise HTTPException(400, "请回答所有问题")
                result = {"answers": {k: {"answers": [v]} for k, v in answers.items()}}
            # Claim before yielding. Never retry an ambiguous decision on another request.
            del self.pending[key]
            await rpc.send(id=key, result=result)
            return
        raise HTTPException(409, "该请求已处理或已失效")
