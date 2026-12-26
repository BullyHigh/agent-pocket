"""Filesystem policy for references in an already authorized conversation."""

import hashlib
import os
import re
import stat
from dataclasses import dataclass, field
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
    """Only an explicitly exported copy can restore a link outside the roots."""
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


@dataclass(frozen=True)
class LocalFile:
    root: Path
    path: Path
    preview: Path | None = None
    project_link: bool = False

    def read(self, limit, download):
        path = self.path
        if not download and self.preview and self.preview.is_file():
            path = self.preview
        with open_owned(self.root, path, project_link=self.project_link) as f:
            return f.read(limit)


def _managed(path, entry, home):
    # Only the original single-root projects created under ~/projects by
    # Pocket inherited the same file access as startup-configured projects.
    return (
        (entry.get("metadata") or {}).get("agentPocket") == "1"
        and len(entry["roots"]) == 1
        and path.parent == home / "projects"
        and entry["name"] == path.name
    )


@dataclass(frozen=True)
class FilePolicy:
    """An immutable snapshot. Project display names confer no file access."""

    full: frozenset[Path] = frozenset()
    opened: frozenset[Path] = frozenset()
    home: Path = field(default_factory=Path.home)

    @classmethod
    def from_projects(cls, configured, registered, home):
        full = set(configured)
        opened = set()
        for path, entry in registered:
            if _managed(path, entry, home):
                full.add(path)
            else:
                opened.add(path)
        return cls(frozenset(full), frozenset(opened - full), home)

    def scope(self, project, tid):
        return Scope(project, tid, self)


@dataclass(frozen=True)
class Scope:
    project: Path
    thread_id: str
    policy: FilePolicy = FilePolicy()

    def path(self, value):
        # Do not resolve symlinks or '..' supplied by a transcript.
        if (
            not self.project
            or not isinstance(value, str)
            or not value
            or "\x00" in value
        ):
            return None
        path = self.project / value
        return path if path.name and ".." not in path.parts else None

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

    def _roots(self, path, kind, image):
        if path.is_relative_to(VISUALIZATIONS):
            parts = path.relative_to(VISUALIZATIONS).parts
            if (
                kind in ("agentMessage", "imageView")
                and image
                and len(parts) >= 5
                and parts[3] == self.thread_id
                and re.fullmatch(r"\d{4}/\d{2}/\d{2}", "/".join(parts[:3]))
            ):
                yield VISUALIZATIONS
            return
        full = self.project in self.policy.full
        if full or kind == "agentMessage":
            yield STORE / "outbox"
        if full:
            yield Path("/mnt/data")
            yield self.project
            if image:
                yield from self.policy.full - {self.project}
                yield Path("/tmp")
                yield self.policy.home / "scratch"
                yield codex_home() / "attachments"
                yield codex_home() / "generated_images"
        elif (
            self.project in self.policy.opened
            and image
            and kind in ("imageView", "agentMessage")
            and path.is_relative_to(self.project)
        ):
            # Check ancestors too if an opened project has since been replaced.
            yield self.policy.home

    def resolve(self, path, kind, image):
        if path.is_relative_to(STORE / "uploads"):
            return self.upload(path, migrated=kind == "userMessage")
        for root in self._roots(path, kind, image):
            if not path.is_relative_to(root):
                continue
            relative = path.relative_to(root)
            project_link = (
                kind == "agentMessage"
                and root == self.project
                and root in self.policy.full
            )
            if _visible_file(
                relative.parts, project_link=project_link
            ) and not sensitive(relative):
                return LocalFile(root, path, project_link=project_link)
        if (
            kind == "agentMessage"
            and self.thread_id
            and not sensitive(path)
            and not any(p.startswith(".") for p in path.parts)
        ):
            copy = delivery_path(self.thread_id, path)
            if copy.is_file():
                preview = (
                    copy.with_suffix(".preview")
                    if path.suffix.lower() in (".html", ".htm")
                    else None
                )
                return LocalFile(STORE, copy, preview)
        return None
