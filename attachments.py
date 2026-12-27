"""Translate a single Codex item into ordered attachments and display text."""

import base64
import hashlib
import os
import re
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from fastapi import HTTPException

import file_access
from file_access import LocalFile, Scope, open_owned, upload_dir
from file_links import local_links
from recorded_images import Picture

MAX_FILE = 25 * 1024 * 1024
MARKER = "\n\n[Codex Web 附件]\n"
IMAGE_SUFFIXES = {".png", ".jpeg", ".jpg", ".gif", ".webp"}


def image_type(data):
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def save(project, name, data):
    name = re.sub(
        r'[\x00-\x1f\x7f-\x9f/\\<>:"|?*\u2028-\u202e\u2066-\u2069]', "_", name
    ).strip(" .")
    if not name or len(name.encode()) > 240:
        raise HTTPException(400, "文件名为空或太长")
    token = uuid4()
    file_access.STORE.mkdir(mode=0o700, parents=True, exist_ok=True)
    folder = upload_dir(project) / str(token)
    folder.mkdir(parents=True, mode=0o700)
    path = folder / name
    try:
        with path.open("xb") as f:
            os.fchmod(f.fileno(), 0o600)
            f.write(data)
    except OSError:
        path.unlink(missing_ok=True)
        folder.rmdir()
        raise
    return {"id": str(token), "name": name}


def inputs(payload, project):
    files, images = [], []
    root = upload_dir(project)
    for token in payload.attachments:
        try:
            folder = root / str(token)
            if folder.is_symlink():
                raise FileNotFoundError
            (path,) = folder.iterdir()
            with open_owned(root, path) as f:
                if image_type(f.read(16)):
                    images.append({"type": "localImage", "path": str(path)})
            files.append(str(path))
        except (OSError, ValueError) as exc:
            raise HTTPException(400, "附件不可用，请重新选择") from exc
    text = payload.text
    if files:
        text += MARKER + "\n".join(files)
    return [{"type": "text", "text": text}, *images]


@dataclass(frozen=True)
class ImageRef:
    index: int
    key: str | None = None


@dataclass
class Asset:
    name: str
    image: bool
    source: LocalFile | Picture | ImageRef | str
    mirror: ImageRef | str | None = None

    def summary(self):
        return {"name": self.name, "image": self.image}

    def select_source(self):
        # Do not consult the filesystem while constructing a history page.
        if (
            self.mirror
            and isinstance(self.source, LocalFile)
            and not self.source.path.is_file()
        ):
            return self.mirror
        return self.source

    def open_file(self, *, download=False):
        try:
            return self.source.open(download=download)
        except PermissionError as exc:
            raise HTTPException(403, "主机上的服务账号无权读取此文件。") from exc
        except IsADirectoryError as exc:
            raise HTTPException(422, "只能打开普通文件，不能读取目录或设备。") from exc
        except FileNotFoundError as exc:
            raise HTTPException(404, "文件已移动、删除或当前目录不可用。") from exc
        except OSError as exc:
            raise HTTPException(404, "无法打开文件，请检查路径和访问权限。") from exc

    def read(self):
        try:
            if isinstance(self.source, LocalFile):
                with self.open_file() as f:
                    data = f.read(MAX_FILE + 1)
            else:
                if not isinstance(self.source, (Picture, str)):
                    raise HTTPException(404, "缺少可读取的图片记录")
                encoded = (
                    self.source.read()
                    if isinstance(self.source, Picture)
                    else self.source
                )
                if encoded.startswith("data:"):
                    encoded = encoded.partition(",")[2]
                data = base64.b64decode(encoded, validate=True)
        except OSError as exc:
            raise HTTPException(404, "原文件或图片记录已移除，或无法访问") from exc
        except ValueError as exc:
            raise HTTPException(404, "图片数据不完整，无法预览") from exc
        if len(data) > MAX_FILE:
            raise HTTPException(413, "文件超过 25 MiB 预览上限，请下载原件。")
        mime = image_type(data) if self.image else None
        if self.image and not mime:
            raise HTTPException(404, "文件不是支持的图片格式")
        return data, mime or "application/octet-stream"


def _upload_list(text, scope):
    body, marker, paths = text.rpartition(MARKER)
    if not marker and text.startswith(MARKER.lstrip()):
        body, marker, paths = text.partition(MARKER.lstrip())
    if not marker or not paths:
        return None
    files = []
    for raw in paths.splitlines():
        path = scope.path(raw)
        if not path or not (file := scope.upload(path, migrated=True)):
            return None
        files.append(file)
    return body, files


def _tool_images(item):
    kind = item["type"]
    if kind == "mcpToolCall":
        response = item.get("result")
        parts = response.get("content") if isinstance(response, dict) else None
    else:
        parts = item.get("output" if kind == "functionCallOutput" else "contentItems")
    if not isinstance(parts, list):
        return
    for part in parts:
        if not isinstance(part, dict):
            continue
        if part.get("type") in ("inputImage", "input_image"):
            url = part.get("imageUrl") or part.get("image_url")
            if isinstance(url, str) and url.startswith("data:image/"):
                yield url
        elif part.get("type") == "image" and isinstance(part.get("data"), str):
            yield part["data"]


class MessageAttachments:
    """One numbering scheme for display, previews and downloads."""

    def __init__(self, scope: Scope, kind, recording=None):
        self.scope = scope
        self.kind = kind
        self.recording = recording
        self.files: list[Asset] = []
        self.links: dict[str, int | None] = {}
        self.text: str | None = None
        self._indexes: dict[Path, int] = {}

    def version(self):
        """Invalidate stale indexes without exposing private paths to the client."""
        if not self._indexes:
            return None
        digest = hashlib.sha256()
        for path, index in self._indexes.items():
            # An appended recording may supersede an initially visible disk file.
            source = self.files[index].source
            kind = "record" if isinstance(source, Picture) else "file"
            if isinstance(source, LocalFile) and source.path != path:
                kind = "delivery"
            digest.update(f"{index}:{kind}:".encode() + os.fsencode(path) + b"\0")
        return digest.hexdigest()[:24]

    def _add(self, path, source, image):
        if path in self._indexes:
            index = self._indexes[path]
            self.files[index].image |= image
            return index
        index = len(self.files)
        self.files.append(Asset(path.name, image, source))
        self._indexes[path] = index
        return index

    def local(self, value, *, picture=False):
        path = self.scope.path(value)
        if path is None:
            return None
        image = picture or path.suffix.lower() in IMAGE_SUFFIXES
        # A recording references pixels already returned to this thread.
        # It confers no filesystem access to the original path.
        if (
            image
            and self.recording
            and (self.scope.all_files or not file_access.sensitive(path))
            and (saved := self.recording(path))
        ):
            return self._add(path, saved, True)
        if source := self.scope.resolve(path, self.kind, image):
            return self._add(
                source.path if self.kind == "userMessage" else path, source, image
            )
        return None

    def inline(self, source):
        self.files.append(Asset(f"image-{len(self.files) + 1}.png", True, source))

    def user(self, content):
        parts = [(i, p) for i, p in enumerate(content) if isinstance(p, dict)]
        text = "\n".join(
            p["text"]
            for _, p in parts
            if p.get("type") == "text" and isinstance(p.get("text"), str)
        )
        if uploads := _upload_list(text, self.scope):
            self.text, files = uploads
            for file in files:
                self._add(file.path, file, file.path.suffix.lower() in IMAGE_SUFFIXES)

        # The input and its resized replay describe a single photo only when
        # the complete upload list and the picture parts agree in count/order.
        pictures = [a for a in self.files if a.image]
        images = [(i, p) for i, p in parts if p.get("type") in ("localImage", "image")]
        paired = len(images) == len(pictures)
        for pos, (i, part) in enumerate(images):
            if part["type"] == "localImage":
                self.local(part.get("path"), picture=True)
                continue
            ref = part.get("imageRef") or {}
            url = part.get("url")
            source = (
                url
                if isinstance(url, str) and url.startswith("data:image/")
                else ImageRef(ref.get("index", i), ref.get("sourceKey"))
            )
            if paired:
                pictures[pos].mirror = source
            else:
                self.inline(source)

    def reply(self, text):
        if not isinstance(text, str) or ("[" not in text and "<" not in text):
            return
        for href, path in local_links(text):
            self.links[href] = self.local(path)

    def generated(self, item):
        ref = item.get("imageRef") or {}
        if item.get("result") or ref or item.get("fileId"):
            source = item.get("result") or ImageRef(0, ref.get("sourceKey"))
            self.files.append(Asset("generated.png", True, source))
        else:
            self.local(item.get("savedPath"), picture=True)


def collect(item, scope: Scope, recording=None):
    kind = item.get("type")
    result = MessageAttachments(scope, kind, recording)
    if kind == "userMessage":
        result.user(item.get("content") or [])
    elif kind == "agentMessage":
        result.reply(item.get("text"))
    elif kind == "imageView":
        result.local(item.get("path"), picture=True)
    elif kind == "imageGeneration":
        result.generated(item)
    elif kind in ("dynamicToolCall", "functionCallOutput", "mcpToolCall"):
        for image in _tool_images(item):
            result.inline(image)
    return result
