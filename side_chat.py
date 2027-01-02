"""A temporary read-only fork can outlive a mobile WebSocket reconnect."""

import asyncio
from uuid import uuid4

from fastapi import HTTPException, WebSocketDisconnect

import bridge

RECONNECT_SECONDS = 300


class SideSession:
    def __init__(self, parent):
        self.key = uuid4().hex
        self.parent = parent
        self.cwd = None
        self.settings = None
        self.sequence = 0
        self.replies = {}
        self.running = False
        self.error = None
        self.questions = asyncio.Queue()
        self.stop = asyncio.Event()
        self.outbox = None
        self.expiry = None
        self.closed = False

    async def inspect(self, rpc, cfg):
        parent = await bridge.inspect_thread(
            rpc, self.parent, cfg.projects, all_chats=cfg.all_chats
        )
        if self.cwd is not None and parent["cwd"] != self.cwd:
            raise HTTPException(409, "主对话目录已变化，请重新打开侧问。")
        return parent

    def publish(self, frame):
        if self.outbox is not None:
            self.outbox.put_nowait(frame)

    async def update(self, frame):
        # The page already has all previous turns. Only replay the current one.
        key = frame["id"]
        if "text" in frame:
            self.replies[key] = frame
        else:
            reply = self.replies.setdefault(key, {"id": key, "text": ""})
            reply["text"] += frame["delta"]
        self.publish(frame)

    def close(self):
        if self.expiry:
            self.expiry.cancel()
        if not self.closed:
            self.closed = True
            self.stop.set()
            self.questions.put_nowait(None)
            self.publish(None)

    async def run(self, rpc, cfg):
        side = None
        while (question := await self.questions.get()) is not None:
            if self.closed:
                return
            text, choice = question
            parent = await self.inspect(rpc, cfg)
            if choice:
                try:
                    await choice.check(rpc)
                except HTTPException as exc:
                    # An outdated model list shouldn't cost the user this fork.
                    self.finish(exc.detail)
                    continue
            if side is None:
                side, self.settings = await bridge.fork_side_chat(rpc, parent, choice)
                self.cwd = parent["cwd"]
                if not choice:
                    self.publish({"settings": self.settings})
            if self.stop.is_set():
                self.finish("侧问已停止。")
            else:
                self.finish(await self.answer(rpc, side, text, choice))

    def finish(self, error):
        self.error = error
        self.running = False
        self.publish({"done": True, "error": error})

    async def answer(self, rpc, side, text, choice):
        started = await rpc.call(
            "turn/start",
            threadId=side,
            input=[{"type": "text", "text": text}],
            **(choice.model_dump() if choice else {"effort": self.settings["effort"]}),
        )
        turn = started["turn"]["id"]
        if choice:
            self.settings = choice.model_dump()
            self.publish({"settings": self.settings})
        reply = asyncio.create_task(bridge.side_reply(rpc, side, turn, self.update))
        stop = asyncio.create_task(self.stop.wait())
        finished = False
        try:
            await asyncio.wait((reply, stop), return_when=asyncio.FIRST_COMPLETED)
            if reply.done():
                error = reply.result()
                finished = True
                return error
            return "侧问已停止。"
        finally:
            stop.cancel()
            reply.cancel()
            await asyncio.gather(stop, reply, return_exceptions=True)
            if not finished:
                await rpc.call("turn/interrupt", threadId=side, turnId=turn)

    async def read(self, ws, outbox):
        while True:
            # Assemble on this socket only. A reconnect discards incomplete input.
            frame = await ws.receive_text()
            if frame == "":
                if self.outbox is outbox and self.running:
                    self.stop.set()
                continue
            # The optional choice belongs only to the following question on
            # this socket. A partial upload cannot change a later turn.
            choice = None
            if frame.startswith("@"):
                try:
                    choice = bridge.ModelChoice.model_validate_json(frame[1:])
                except ValueError as exc:
                    raise HTTPException(400, "模型或推理强度格式无效。") from exc
                frame = await ws.receive_text()
            # The public listener limits incoming WebSocket messages to 2 KiB.
            text = ""
            while frame.startswith("+") and len(text) <= 100000:
                text += frame[1:]
                frame = await ws.receive_text()
            text += frame[1:]
            if self.outbox is not outbox or self.closed:
                return
            if not frame.startswith("=") or not text.strip() or len(text) > 100000:
                raise HTTPException(400, "请输入 1 至 100000 个字符。")
            if self.running:
                raise HTTPException(409, "侧问还在回复。")
            self.sequence += 1
            self.running = True
            self.stop.clear()
            self.replies.clear()
            self.error = None
            self.questions.put_nowait((text, choice))

    async def attach(self, ws):
        if self.expiry:
            self.expiry.cancel()
        # A foreground reconnect can beat the old socket's disconnect event.
        self.publish(None)
        outbox = self.outbox = asyncio.Queue()
        self.publish(
            {
                "ready": True,
                "session": self.key,
                "sequence": self.sequence,
                "settings": self.settings,
                "running": self.running,
                "error": self.error,
                "replies": [reply.copy() for reply in self.replies.values()],
            }
        )

        async def write():
            while (frame := await outbox.get()) is not None:
                await ws.send_json(frame)

        reader = asyncio.create_task(self.read(ws, outbox))
        writer = asyncio.create_task(write())
        try:
            done, _ = await asyncio.wait(
                (reader, writer), return_when=asyncio.FIRST_COMPLETED
            )
            for task in done:
                task.result()
        except WebSocketDisconnect as exc:
            if exc.code == 1000 and self.outbox is outbox:
                self.close()
            raise
        finally:
            if self.outbox is outbox:
                self.outbox = None
                if not self.closed:
                    self.expiry = asyncio.get_running_loop().call_later(
                        RECONNECT_SECONDS, self.close
                    )
            reader.cancel()
            writer.cancel()
            await asyncio.gather(reader, writer, return_exceptions=True)
