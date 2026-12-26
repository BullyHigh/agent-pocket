"""Private, local enrollment records. Each deployment uses its own directory."""

import os
import secrets
import sqlite3
import time
from hashlib import sha256
from pathlib import Path


def digest(data: bytes) -> str:
    return sha256(data).hexdigest()


def connect(directory: Path) -> sqlite3.Connection:
    directory.mkdir(parents=True, mode=0o700, exist_ok=True)
    info = directory.stat()
    if directory.is_symlink() or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise PermissionError("授权目录必须归当前用户所有，且仅当前用户可访问")
    path = directory / "browser.sqlite3"
    if not path.exists():
        path.touch(mode=0o600, exist_ok=False)
    if (
        path.is_symlink()
        or not path.is_file()
        or path.stat().st_uid != os.getuid()
        or path.stat().st_mode & 0o077
    ):
        raise PermissionError("浏览器授权库仅限当前用户访问")
    db = sqlite3.connect(path, timeout=4)
    db.executescript("""
    CREATE TABLE IF NOT EXISTS devices(
        id TEXT PRIMARY KEY, pub BLOB NOT NULL UNIQUE, created INTEGER NOT NULL,
        seen INTEGER, disabled INTEGER NOT NULL DEFAULT 0, generation INTEGER NOT NULL DEFAULT 0);
    CREATE TABLE IF NOT EXISTS invite(
        single INTEGER PRIMARY KEY CHECK(single=1), hash TEXT NOT NULL, expire INTEGER NOT NULL);
    """)
    return db


def invite(db: sqlite3.Connection) -> str:
    code = str(secrets.randbelow(9 * 10**15) + 10**15)
    with db:
        db.execute(
            "INSERT OR REPLACE INTO invite VALUES (1,?,?)",
            (digest(code.encode()), int(time.time()) + 900),
        )
    return code


def manage(db: sqlite3.Connection, action: str, reference: str | None = None):
    with db:
        if action == "disable-all":
            db.execute("UPDATE devices SET disabled=1,generation=generation+1")
        elif action in ("disable", "enable", "revoke"):
            rows = db.execute(
                "SELECT id FROM devices WHERE substr(id,1,16)=?", (reference,)
            ).fetchall()
            if len(rows) != 1:
                raise ValueError("未找到唯一匹配的浏览器编号")
            if action == "revoke":
                db.execute("DELETE FROM devices WHERE id=?", rows[0])
            else:
                db.execute(
                    "UPDATE devices SET disabled=?,generation=generation+1 WHERE id=? AND disabled!=?",
                    (action == "disable", rows[0][0], action == "disable"),
                )
        elif action != "cancel":
            raise ValueError("未知的管理操作")
        if action != "enable":
            db.execute("DELETE FROM invite")
