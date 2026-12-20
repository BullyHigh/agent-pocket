"""Create one new directory and register it as a native Codex project."""

import re
from pathlib import Path
from uuid import uuid4

from fastapi import HTTPException

import bridge

PARENT = Path.home() / "projects"


async def registered(rpc):
    cursor = None
    result = []
    while True:
        page = await rpc.call("project/list", cursor=cursor)
        result.extend(page["data"])
        cursor = page.get("nextCursor")
        if not cursor:
            return result


def restore(cfg, entries):
    # Only restore our own single-directory projects. A Codex project can also
    # contain unrelated roots, which must not become file-serving directories.
    for entry in entries:
        name = entry["name"]
        roots = entry["roots"]
        if entry.get("metadata", {}).get("agentPocket") != "1" or len(roots) != 1:
            continue
        path = Path(roots[0]["path"])
        if (
            path.parent == PARENT
            and name == path.name
            and valid_name(name)
            and name not in cfg.projects
            and path not in cfg.projects.values()
            and path.is_dir()
            and not path.is_symlink()
        ):
            cfg.projects[name] = path
            cfg.project_ids[name] = entry["id"]


def valid_name(name):
    return re.fullmatch(r"[\w-][\w .-]{0,79}", name) and len(name.encode()) <= 255


async def create(cfg, name):
    if not cfg.write or not cfg.all_chats:
        raise HTTPException(403, "当前服务未开放新建项目")
    name = name.strip()
    if not valid_name(name):
        raise HTTPException(
            400, "请使用中英文、数字、空格、短横线或下划线，不能以点开头。"
        )
    path = PARENT / name
    async with bridge.connect(experimental=True) as rpc:
        entries = await registered(rpc)
        if (
            name in cfg.projects
            or path in cfg.projects.values()
            or any(
                p["name"] == name or any(r["path"] == str(path) for r in p["roots"])
                for p in entries
            )
        ):
            raise HTTPException(409, "项目已存在，请换个名称。")
        try:
            PARENT.mkdir(mode=0o700, exist_ok=True)
            path.mkdir(mode=0o700)
        except FileExistsError:
            raise HTTPException(409, "同名目录或文件已存在，请换个名称。")
        except OSError:
            raise HTTPException(409, "无法创建项目目录，请检查目录权限。")
        try:
            result = await rpc.call(
                "project/create",
                name=name,
                roots=[{"path": str(path)}],
                metadata={"agentPocket": "1"},
                idempotencyKey=str(uuid4()),
            )
        except bridge.RpcError:
            # Only remove the empty directory we just created on explicit refusal.
            # A dropped connection may follow a successful registration.
            try:
                path.rmdir()
            except OSError:
                pass
            raise HTTPException(502, "Codex 未能创建项目，请稍后重试。")
        if result["project"]["name"] != name or result["project"]["roots"] != [
            {"path": str(path)}
        ]:
            raise HTTPException(502, "项目目录与预期不符，请刷新核对。")
        restore(cfg, [result["project"]])
        if cfg.projects.get(name) != path:
            raise HTTPException(502, "项目目录与预期不符，请刷新核对。")
        return name
