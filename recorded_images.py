"""Index tool images in one authorized, append-only Codex rollout.

ImageView contains a path but no imageRef. The matching tool output has the
actual bytes. Keep only positions in memory, never grant access to the path.
"""

import asyncio
import json
import os
from dataclasses import dataclass
from functools import lru_cache, partial
from pathlib import Path
from threading import Lock
from urllib.parse import unquote, urlsplit

import rollout
from file_access import open_owned

# A single tool may return several images. Never load unbounded JSONL records.
MAX_ROW = 64 * 1024 * 1024


def _identity(file):
    info = os.fstat(file.fileno())
    return info.st_dev, info.st_ino


def _images(row, call):
    if not isinstance(row, dict) or row.get("type") != "response_item":
        return []
    p = row.get("payload")
    if (
        not isinstance(p, dict)
        or p.get("type") not in ("custom_tool_call_output", "function_call_output")
        or p.get("call_id") != call
    ):
        return []
    output = p.get("output")
    if not isinstance(output, list):
        return []
    images = [
        item.get("image_url")
        for item in output
        if isinstance(item, dict) and item.get("type") == "input_image"
    ]
    if any(
        not isinstance(url, str) or not url.startswith("data:image/") for url in images
    ):
        return []
    return images


@dataclass(frozen=True)
class Picture:
    file: Path
    identity: tuple
    offset: int
    size: int
    call: str
    count: int
    index: int

    def read(self):
        with open_owned(rollout.SESSIONS, self.file) as f:
            if _identity(f) != self.identity:
                raise FileNotFoundError
            f.seek(self.offset)
            try:
                images = _images(json.loads(f.read(self.size)), self.call)
            except RecursionError as exc:
                raise FileNotFoundError from exc
        if len(images) != self.count:
            raise FileNotFoundError
        return images[self.index]


class Index:
    def __init__(self, file, tid):
        self.file = file
        self.tid = tid
        self.lock = Lock()
        self.reset(None)

    def reset(self, identity):
        self.identity = identity
        self.end = 0
        self.begin_call(None)
        self.views = {}
        self.messages = {}
        self.paths = {}

    def lookup(self, turn, item, path):
        if item["type"] == "imageView":
            return self.views.get((turn, item["id"], path))
        # A reply can refer to an earlier picture from its own turn only.
        before = self.messages.get((turn, item["id"]), 0)
        for picture in reversed(self.paths.get((turn, path), ())):
            if picture.offset < before:
                return picture
        return None

    def begin_call(self, call):
        self.call = call
        self.pending = []

    def finish_call(self, line):
        call, views = self.call, self.pending
        self.begin_call(None)
        if not call or not views:
            return
        # A complete batch in invocation order is required. Never publish part
        # of a mismatched response or carry an unpaired view into another call.
        if len(_images(json.loads(line), call)) != len(views):
            return
        for i, (turn, key, path) in enumerate(views):
            pic = Picture(
                self.file, self.identity, self.end, len(line), call, len(views), i
            )
            self.views[turn, key, path] = pic
            self.paths.setdefault((turn, path), []).append(pic)

    def completed(self, row):
        p = row["payload"]
        if (
            row.get("type") != "event_msg"
            or p.get("type") != "item_completed"
            or p.get("thread_id") != self.tid
        ):
            self.begin_call(None)
            return
        item, turn = p["item"], p["turn_id"]
        if item["type"] == "AgentMessage":
            self.messages[turn, item["id"]] = self.end
        elif item["type"] == "ImageView" and self.call:
            if self.pending and self.pending[0][0] != turn:
                self.begin_call(None)
                return
            value = item["path"]
            if value.startswith("file:///"):
                value = unquote(urlsplit(value).path)
            self.pending.append((turn, item["id"], Path(value)))

    def consume(self, line):
        # Filter envelopes before decoding. Some unrelated rows contain MiB
        # of images repeated in compactions or tool output.
        head = line[:512]
        if b'"response_item"' in head:
            if b'custom_tool_call_output"' in head or b'function_call_output"' in head:
                self.finish_call(line)
            elif b'custom_tool_call"' in head or b'function_call"' in head:
                row = json.loads(line)
                p = row["payload"]
                matched = (
                    row["type"] == "response_item"
                    and p["type"] in ("custom_tool_call", "function_call")
                    and p.get("name") in ("exec", "view_image")
                )
                self.begin_call(p.get("call_id") if matched else None)
        elif (
            b'"event_msg"' in head
            and b'"item_completed"' in head
            and (b'"ImageView"' in head or b'"AgentMessage"' in head)
        ):
            self.completed(json.loads(line))

    def refresh(self):
        with self.lock, open_owned(rollout.SESSIONS, self.file) as f:
            end = os.fstat(f.fileno()).st_size
            identity = _identity(f)
            if self.identity != identity or end < self.end:
                self.reset(identity)
            f.seek(self.end)
            while self.end < end:
                line = f.readline(MAX_ROW + 1)
                if len(line) > MAX_ROW:
                    self.begin_call(None)
                    while line and not line.endswith(b"\n"):
                        line = f.readline(256 * 1024)
                elif line.endswith(b"\n"):
                    try:
                        self.consume(line)
                    except (
                        ValueError,
                        KeyError,
                        TypeError,
                        AttributeError,
                        RecursionError,
                    ):
                        self.begin_call(None)
                if not line.endswith(b"\n"):
                    break
                self.end = f.tell()


@lru_cache(maxsize=12)
def _index(file, tid):
    return Index(file, tid)


def _candidate(item):
    if not item.get("id"):
        return False
    if item.get("type") == "imageView":
        return True
    text = item.get("text")
    return item.get("type") == "agentMessage" and isinstance(text, str) and "](" in text


async def recordings(path, tid, entries):
    if not path:
        return {}
    candidates = [(turn, item) for turn, item in entries if _candidate(item)]
    if not candidates:
        return {}
    file = Path(path)
    if not file.is_relative_to(rollout.SESSIONS) or not file.match(
        f"rollout-*-{tid}.jsonl"
    ):
        return {}
    index = _index(file, tid)
    try:
        await asyncio.to_thread(index.refresh)
    except (OSError, ValueError):
        return {}
    return {
        (turn, item["id"]): partial(index.lookup, turn, item)
        for turn, item in candidates
    }
