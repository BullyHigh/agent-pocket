"""Attachments are resolved from authenticated Codex items, never a URL path."""

import base64
import binascii
import hashlib
import os
import re
import stat
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import unquote
from uuid import uuid4

from fastapi import HTTPException

if TYPE_CHECKING:
    from recorded_images import Picture

STORE = Path.home() / ".local/share/codex-web"
CODEX_HOME = Path(os.environ.get("CODEX_HOME", Path.home() / ".codex"))
VISUALIZATIONS = CODEX_HOME / "visualizations"
MAX_FILE = 25 * 1024 * 1024
MARKER = "\n\n[Codex Web 附件]\n"
IMAGE_SUFFIXES = {".png", ".jpeg", ".jpg", ".gif", ".webp"}
LINK = re.compile(r"!?\[([^\[\]\n]*)\]\((?:<([^>\n]+)>|((?:[^()\n]|\([^()\n]*\))+))\)")
SENSITIVE = re.compile(
    r"(?i)(?:^|[._-])(?:auth|secrets?|credentials?|passwords?|tokens?|id_rsa|id_ed25519|private[_-]?key)(?:[._-]|$)|\.(?:pem|p12|pfx|key|kdbx)$"
)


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


def upload_dir(project):
    return STORE / "uploads" / hashlib.sha256(os.fsencode(project)).hexdigest()[:24]


def delivery_path(thread_id, path):
    """Only an explicitly exported copy can restore a link outside the roots."""
    return (
        STORE / "deliveries" / thread_id / hashlib.sha256(os.fsencode(path)).hexdigest()
    )


def save(project, name, data):
    name = re.sub(
        r'[\x00-\x1f\x7f-\x9f/\\<>:"|?*\u2028-\u202e\u2066-\u2069]', "_", name
    ).strip(" .")
    if not name or len(name.encode()) > 240:
        raise HTTPException(400, "文件名为空或太长")
    token = uuid4()
    STORE.mkdir(mode=0o700, parents=True, exist_ok=True)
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


def open_owned(root, path):
    # Resolve every component relative to a pinned directory. Reject symlinks,
    # devices, pipes and hard links even if a file changed since rendering.
    parts = path.relative_to(root).parts
    if not parts or any(part.startswith(".") for part in parts):
        raise FileNotFoundError
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    fd = os.open(root, flags | os.O_DIRECTORY)
    try:
        for part in parts[:-1]:
            child = os.open(part, flags | os.O_DIRECTORY, dir_fd=fd)
            os.close(fd)
            fd = child
        f = os.open(parts[-1], flags, dir_fd=fd)
    finally:
        os.close(fd)
    info = os.fstat(f)
    if (
        not stat.S_ISREG(info.st_mode)
        or info.st_nlink != 1
        or info.st_uid != os.getuid()
    ):
        os.close(f)
        raise FileNotFoundError
    return os.fdopen(f, "rb")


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


@dataclass
class Asset:
    name: str
    image: bool
    path: Path | None = None
    root: Path | None = None
    data: str = ""
    index: int | None = None
    source: str | None = None
    recording: "Picture | None" = None
    delivery: Path | None = None

    def summary(self):
        return {"name": self.name, "image": self.image}

    def read(self, *, download=False):
        try:
            if self.root and self.path:
                path = self.delivery or self.path
                if (
                    self.delivery
                    and not download
                    and self.path.suffix.lower() in (".html", ".htm")
                ):
                    preview = path.with_suffix(".preview")
                    if preview.is_file():
                        path = preview
                with open_owned(self.root, path) as f:
                    data = f.read(MAX_FILE + 1)
            else:
                encoded = self.recording.read() if self.recording else self.data
                if encoded.startswith("data:"):
                    encoded = encoded.partition(",")[2]
                data = base64.b64decode(encoded, validate=True)
        except (ValueError, OSError, binascii.Error) as exc:
            raise HTTPException(404, "附件不可用或原文件已移除") from exc
        if len(data) > MAX_FILE:
            raise HTTPException(413, "文件超过 25 MiB")
        mime = image_type(data) if self.image else None
        if self.image and not mime:
            raise HTTPException(404, "无可用图片")
        return data, mime or "application/octet-stream"


def _roots(path, kind, image, project, projects, registered_home, thread_id):
    """Explicit deliveries and recordings do not widen the project's file scope."""
    if path.is_relative_to(VISUALIZATIONS):
        parts = path.relative_to(VISUALIZATIONS).parts
        if (
            kind in ("agentMessage", "imageView")
            and image
            and len(parts) >= 5
            and parts[3] == thread_id
            and re.fullmatch(r"\d{4}/\d{2}/\d{2}", "/".join(parts[:3]))
        ):
            yield VISUALIZATIONS
        return

    configured = project in projects.values()
    if configured or kind == "agentMessage":
        yield STORE / "outbox"
    if configured:
        yield Path("/mnt/data")
        yield project
        if image:
            yield from (root for root in projects.values() if root != project)
            yield Path("/tmp")
            yield Path.home() / "scratch"
            yield CODEX_HOME / "attachments"
            yield CODEX_HOME / "generated_images"
    elif (
        registered_home is not None
        and image
        and kind in ("imageView", "agentMessage")
        and path.is_relative_to(project)
    ):
        # Pin ancestors as well if an opened directory is swapped for a link.
        yield registered_home


def collect(
    item,
    project,
    projects,
    visible=None,
    *,
    registered_home=None,
    thread_id=None,
    recording=None,
):
    """Use the same item order for compact history and individual downloads."""
    result = []
    uploads = upload_dir(project) if project is not None else None
    kind = item.get("type")

    def local(value, *, picture=False, upload=False):
        if project is None:
            return False
        if not isinstance(value, str) or not value or "\x00" in value:
            return False
        path = project / value
        if ".." in path.parts or not path.name:
            return False
        # After a project move, history still names the old upload bucket.
        # Only serve a copy already imported into this project's own bucket.
        if (
            kind == "userMessage"
            and path.parent.parent.parent == uploads.parent
            and path.parent.parent != uploads
            and re.fullmatch("[0-9a-f]{24}", path.parent.parent.name)
            and re.fullmatch("[a-f0-9-]{36}", path.parent.name)
        ):
            imported = uploads / path.parent.name / path.name
            if not imported.is_file():
                return False
            path = imported
        image = picture or path.suffix.lower() in IMAGE_SUFFIXES
        for index, asset in enumerate(result, 1):
            if asset.path == path:
                asset.image |= image
                return index
        # A tool snapshot reads only already-returned pixels from this thread.
        # It never authorizes opening an unregistered path on disk.
        if image and recording and not any(SENSITIVE.search(p) for p in path.parts):
            picture = recording(path)
            if picture:
                result.append(Asset(path.name, True, path=path, recording=picture))
                return len(result)
        roots = [uploads]
        if not upload:
            roots.extend(
                _roots(path, kind, image, project, projects, registered_home, thread_id)
            )
        for root in roots:
            if not path.is_relative_to(root):
                continue
            parts = path.relative_to(root).parts
            if not parts or any(p.startswith(".") for p in parts):
                continue
            if root == uploads:
                if len(parts) != 2 or not re.fullmatch("[a-f0-9-]{36}", parts[0]):
                    continue
            elif any(SENSITIVE.search(p) for p in parts):
                continue
            result.append(Asset(path.name, image, path, root))
            return len(result)
        if (
            kind == "agentMessage"
            and thread_id
            and not any(p.startswith(".") or SENSITIVE.search(p) for p in path.parts)
        ):
            copy = delivery_path(thread_id, path)
            if copy.is_file():
                result.append(Asset(path.name, image, path, STORE, delivery=copy))
                return len(result)
        return False

    def inline(data, index=None, source=None, *, original=None):
        # History only needs the name. Check availability when serving the file.
        if original and (visible is not None or original.path.is_file()):
            return
        if not isinstance(data, str) or not data.startswith("data:image/"):
            data = ""
        if data or index is not None:
            if original is None:
                original = Asset(f"image-{len(result) + 1}.png", True)
                result.append(original)
            original.path = None
            original.data = data
            original.index = index
            original.source = source

    if kind == "userMessage":
        content = item.get("content") or []
        text = "\n".join(
            p["text"]
            for p in content
            if isinstance(p, dict)
            and p.get("type") == "text"
            and isinstance(p.get("text"), str)
        )
        body, marker, paths = text.rpartition(MARKER)
        if not marker and text.startswith(MARKER.lstrip()):
            body, marker, paths = text.partition(MARKER.lstrip())
        uploaded = (
            marker
            and paths
            and all(local(path, upload=True) for path in paths.splitlines())
        )
        if uploaded and visible is not None:
            visible["text"] = body
        # inputs() sends one image part per uploaded picture, in upload order.
        # Codex can replay localImage as a resized image or a deferred imageRef.
        # Pair only a complete set from a validated upload list, never filenames.
        pictures = [a for a in result if a.image] if uploaded else []
        parts = [
            i
            for i, p in enumerate(content)
            if isinstance(p, dict) and p.get("type") in ("localImage", "image")
        ]
        mirrors = dict(zip(parts, pictures)) if len(parts) == len(pictures) else {}
        for i, p in enumerate(content):
            if not isinstance(p, dict):
                continue
            if p.get("type") == "localImage":
                local(p.get("path"), picture=True)
            if p.get("type") == "image":
                ref = p.get("imageRef") or {}
                inline(
                    p.get("url"),
                    ref.get("index", i),
                    ref.get("sourceKey"),
                    original=mirrors.get(i),
                )
    elif kind == "agentMessage":

        def link(match):
            raw = match[2] or match[3].strip(" \t")
            if raw.startswith("//") or re.match(
                r"^(?!sandbox:/)[a-zA-Z][\w+.-]*:", raw
            ):
                return match[0]
            path = unquote(raw.removeprefix("sandbox:"))
            if not (Path(path).is_absolute() or Path(path).suffix):
                return match[0]
            number = local(path)
            if not number:
                return match[0]
            label = match[1] or "附件"
            if result[number - 1].image:
                return label
            return f"[{label}](#attachment-{number})"

        text = item.get("text")
        if not isinstance(text, str):
            return []
        # Keep Markdown examples in code blocks and code spans intact.
        parts = re.split(r"(```[\s\S]*?```|`[^`\n]*`)", text)
        body = "".join(
            part if i % 2 else LINK.sub(link, part) for i, part in enumerate(parts)
        )
        if visible is not None and result:
            visible["text"] = body
    elif kind == "imageView":
        local(item.get("path"), picture=True)
    elif kind == "imageGeneration":
        if item.get("result") or item.get("imageRef") or item.get("fileId"):
            ref = item.get("imageRef") or {}
            result.append(
                Asset(
                    "generated.png",
                    True,
                    data=item.get("result") or "",
                    index=0,
                    source=ref.get("sourceKey"),
                )
            )
        else:
            local(item.get("savedPath"), picture=True)
    elif kind in ("dynamicToolCall", "functionCallOutput", "mcpToolCall"):
        if kind == "mcpToolCall":
            response = item.get("result")
            parts = response.get("content") if isinstance(response, dict) else None
        else:
            parts = item.get(
                "output" if kind == "functionCallOutput" else "contentItems"
            )
        if isinstance(parts, list):
            for p in parts:
                if not isinstance(p, dict):
                    continue
                if p.get("type") in ("inputImage", "input_image"):
                    inline(p.get("imageUrl") or p.get("image_url"))
                elif p.get("type") == "image" and isinstance(p.get("data"), str):
                    inline("data:image/png;base64," + p["data"])
    return result
