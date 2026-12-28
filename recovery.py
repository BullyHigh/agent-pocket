"""Optional host connectivity checks for Agent Pocket submissions."""

import asyncio
import time
from collections import OrderedDict
from contextlib import closing
from dataclasses import dataclass

from projection import MODEL_CONNECTION_ERROR

HINTS = {
    "checking": "正在检查主机到模型服务的连接…",
    "connecting": "模型服务无法访问，正在连接 Astrill VPN…",
    "reachable": "主机目前能访问模型服务。",
    "offline": "主机网络异常，未切换 VPN。",
    "vpn-present": "检测到 VPN 正在运行，模型服务仍无法访问。",
    "restored": "Astrill VPN 已连接，主机已能访问模型服务。",
    "failed": "Astrill VPN 未能连接，请检查客户端。",
    "cooldown": "已尝试连接 Astrill VPN，请稍后再试。",
    "unknown": "未能确认主机网络状态，请检查模型连接和 VPN。",
}


@dataclass
class Check:
    started: float
    status: str = "checking"

    async def run(self, path):
        # Send no thread data. Only a small fixed vocabulary can reach the UI.
        try:
            async with asyncio.timeout(185):
                reader, writer = await asyncio.open_unix_connection(path, limit=64)
                with closing(writer):
                    while line := await reader.readline():
                        token = line.strip().decode("ascii")
                        if token == "connecting":
                            self.status = token
                        else:
                            self.status = (
                                token
                                if token in HINTS and token != "checking"
                                else "unknown"
                            )
                            return
        except (OSError, ValueError):
            pass
        self.status = "unknown"


class NetworkChecks:
    def __init__(self, path):
        self.path = path
        self.task = None
        self.by_thread = OrderedDict()

    def start(self, tid, turn):
        if not self.path:
            return
        now = time.monotonic()
        if self.task is None or self.task.done():
            # Share a live probe, but never reuse another turn's old result.
            previous = self.by_thread.get(tid)
            if (
                turn
                and previous
                and previous[0] == turn
                and now - previous[1].started < 30
            ):
                return
            self.current = Check(now)
            self.task = asyncio.create_task(self.current.run(self.path))
        if tid:
            self.by_thread[tid] = turn, self.current
            self.by_thread.move_to_end(tid)
            if len(self.by_thread) > 128:
                self.by_thread.popitem(last=False)

    def annotate(self, summary):
        entry = self.by_thread.get(summary["id"])
        if not entry:
            return
        turn, check = entry
        if time.monotonic() - check.started > 300:
            return
        if turn is None:
            # A rejected submission has no turn ID. Hide it once a turn starts.
            if summary["turn"]:
                return
        elif turn != summary["latest"] or summary["state"] not in ("active", "failed"):
            return
        status = check.status
        if turn and summary["state"] == "failed":
            if summary.get("replyError") != MODEL_CONNECTION_ERROR:
                return
            summary["replyError"] = "AI 回复失败。" + HINTS[status] + "消息未自动重发。"
        elif status != "reachable" or turn is None:
            summary["networkHint"] = HINTS[status]
        if status in ("checking", "connecting"):
            summary["networkChecking"] = True
