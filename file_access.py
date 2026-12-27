"""Filesystem policy for references in an already authorized conversation."""

import hashlib
import os
import re
import stat
from dataclasses import dataclass
from pathlib import Path


def codex_home():
    return Path(os.environ.get("CODEX_HOME", Path.home() / ".codex"))


STORE = Path.home() / ".local/share/codex-web"
VISUALIZATIONS = codex_home() / "visualizations"
UPLOAD_ID = re.compile(r"[a-f0-9-]{36}")
SENSITIVE = re.compile(
    r"(?i)(?:^|[._-])(?:auth|secrets?|credentials?|passwords?|tokens?|id_rsa|id_ed25519|private[_-]?key)(?:[._-]|$)|\.(?:pem|p12|pfx|key|kdbx)$"
)


def upload_dir(project):
    return STORE / "uploads" / hashlib.sha256(os.fsencode(project)).hexdigest()[:24]


def delivery_path(thread_id, path):
    """An explicitly exported copy belongs to one conversation."""
    return (
        STORE / "deliveries" / thread_id / hashlib.sha256(os.fsencode(path)).hexdigest()
    )


def _visible_file(parts, *, project_link):
    # Only the container is hidden. Require a visible worktree name and
    # at least one file component below it, never a sibling in .tmp.
    if project_link and parts[:2] == (".tmp", "worktrees") and len(parts) >= 4:
        parts = parts[2:]
    return bool(parts) and not any(part.startswith(".") for part in parts)


def open_owned(root, path, *, project_link=False):
    # Resolve every component relative to a pinned directory. Reject symlinks,
    # devices, pipes and hard links even if a file changed since rendering.
    parts = path.relative_to(root).parts
    if not _visible_file(parts, project_link=project_link):
        raise FileNotFoundError
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    # A registered directory or one of its parents might have been replaced.
    if root.is_absolute():
        parts = root.parts[1:] + parts
        root = Path("/")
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


def sensitive(path):
    return any(SENSITIVE.search(part) for part in path.parts)


def open_regular(path):
    # Inspect the pinned inode before opening it for I/O. Following a symlink
    # is fine in personal mode, opening a device or blocking on a FIFO is not.
    fd = os.open(path, os.O_PATH)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise IsADirectoryError
        return open(f"/proc/self/fd/{fd}", "rb")
    finally:
        os.close(fd)


@dataclass(frozen=True)
class LocalFile:
    root: Path | None
    path: Path
    preview: Path | None = None
    project_link: bool = False

    def open(self, *, download=False):
        if self.root is None:
            return open_regular(self.path)
        path = self.path
        if not download and self.preview and self.preview.is_file():
            path = self.preview
        return open_owned(self.root, path, project_link=self.project_link)


@dataclass(frozen=True)
class Scope:
    project: Path
    thread_id: str
    project_files: bool = False
    all_files: bool = False

    def path(self, value):
        if not isinstance(value, str) or not value or "\x00" in value:
            return None
        if value.startswith("~/"):
            path = Path.home() / value[2:].lstrip("/")
        else:
            path = self.project / value
        if not path.is_absolute() or not path.name:
            return None
        if not self.all_files and ".." in path.parts:
            return None
        return path

    def upload(self, path, *, migrated=False):
        root = upload_dir(self.project)
        bucket, token = path.parent.parent, path.parent.name
        if not UPLOAD_ID.fullmatch(token) or path.name.startswith("."):
            return None
        if bucket != root:
            # Old paths identify a copy in the current bucket only.
            if (
                not migrated
                or bucket.parent != root.parent
                or not re.fullmatch("[0-9a-f]{24}", bucket.name)
            ):
                return None
            path = root / token / path.name
            if not path.is_file():
                return None
        return LocalFile(root, path)

    def resolve(self, path, kind, image):
        if path.is_relative_to(STORE / "uploads"):
            if uploaded := self.upload(path, migrated=kind == "userMessage"):
                return uploaded
            if kind == "userMessage":
                return None

        if kind == "agentMessage" and self.thread_id:
            copy = delivery_path(self.thread_id, path)
            if copy.is_file() and (
                self.all_files
                or (
                    not sensitive(path)
                    and _visible_file(path.parts, project_link=False)
                )
            ):
                preview = (
                    copy.with_suffix(".preview")
                    if path.suffix.lower() in (".html", ".htm")
                    else None
                )
                return LocalFile(STORE, copy, preview)

        # Personal mode is independent of the project catalog and write access.
        if self.all_files:
            return LocalFile(None, path)

        if path.is_relative_to(VISUALIZATIONS):
            parts = path.relative_to(VISUALIZATIONS).parts
            if not (
                kind in ("agentMessage", "imageView")
                and image
                and len(parts) >= 5
                and parts[3] == self.thread_id
                and re.fullmatch(r"\d{4}/\d{2}/\d{2}", "/".join(parts[:3]))
            ):
                return None
            root = VISUALIZATIONS
        elif kind == "agentMessage" and path.is_relative_to(STORE / "outbox"):
            root = STORE / "outbox"
        elif self.project_files and path.is_relative_to(self.project):
            root = self.project
        elif self.project_files and path.is_relative_to("/mnt/data"):
            root = Path("/mnt/data")
        else:
            return None
        relative = path.relative_to(root)
        project_link = root == self.project and kind == "agentMessage"
        if not _visible_file(relative.parts, project_link=project_link) or sensitive(
            relative
        ):
            return None
        return LocalFile(root, path, project_link=project_link)
