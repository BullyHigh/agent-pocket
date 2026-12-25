"""Move one confirmed directory into the user's Linux desktop trash."""

import os
import stat
from datetime import datetime
from pathlib import Path
from urllib.parse import quote
from uuid import uuid4

from fastapi import HTTPException


def identity(info):
    return f"{info.st_dev}:{info.st_ino}:{info.st_ctime_ns}"


def move(parent_fd, path, expected):
    # Write the desktop's .trashinfo before moving anything. Use the pinned
    # source directory, never a recursive copy/delete or a cross-device fallback.
    data = os.environ.get("XDG_DATA_HOME")
    base = Path(data) if data and os.path.isabs(data) else Path.home() / ".local/share"
    trash = base / "Trash"
    files, info = trash / "files", trash / "info"
    try:
        files.mkdir(mode=0o700, parents=True, exist_ok=True)
        info.mkdir(mode=0o700, parents=True, exist_ok=True)
        name = path.name
        if (
            len(os.fsencode(name)) > 240
            or os.path.lexists(files / name)
            or os.path.lexists(info / (name + ".trashinfo"))
        ):
            name = str(uuid4())
        record = info / (name + ".trashinfo")
        stamp = datetime.now().isoformat(timespec="seconds")
        with record.open("x", encoding="utf-8") as f:
            try:
                f.write(
                    f"[Trash Info]\nPath={quote(str(path))}\nDeletionDate={stamp}\n"
                )
                f.flush()
                current = os.stat(path.name, dir_fd=parent_fd, follow_symlinks=False)
                if not stat.S_ISDIR(current.st_mode) or identity(current) != expected:
                    raise HTTPException(409, "目录已变化，请重新打开并确认。")
                os.rename(path.name, files / name, src_dir_fd=parent_fd)
            except (HTTPException, OSError):
                record.unlink(missing_ok=True)
                raise
    except OSError as exc:
        raise HTTPException(409, "无法移到回收站，请检查目录权限和磁盘位置。") from exc
