"""Browse work directories and open them as native Codex projects."""

import os
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

from fastapi import HTTPException
from websockets.exceptions import WebSocketException

import bridge
import directory_trash

HOME = Path.home()


def visible(name):
    return bool(name) and not name.startswith(".") and name.isprintable()


def browsable(path):
    return (
        path != HOME
        and path.is_relative_to(HOME)
        and all(map(visible, path.relative_to(HOME).parts))
    )


def existing_projects(paths, ids):
    # A directory may have been trashed before startup or by another listener.
    paths = {
        name: path
        for name, path in paths.items()
        if not browsable(path) or path.exists()
    }
    return paths, {name: pid for name, pid in ids.items() if name in paths}


@contextmanager
def directory(cfg, label):
    if not cfg.write or not cfg.all_chats:
        raise HTTPException(403, "当前服务未开放目录选择")
    root, *parts = label.split("/")
    if root != "~" or not all(map(visible, parts)):
        raise HTTPException(400, "请选择主目录下的可见文件夹。")
    # Pin each component so a replaced symlink cannot redirect a listing.
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    try:
        fd = os.open(HOME, flags)
        try:
            for part in parts:
                child = os.open(part, flags, dir_fd=fd)
                os.close(fd)
                fd = child
            yield fd, HOME.joinpath(*parts)
        finally:
            os.close(fd)
    except OSError:
        raise HTTPException(409, "目录已移动或无法访问，请重新选择。")


def browse(cfg, label):
    if label is None:
        parent = HOME / "projects"
        label = "~/projects" if parent.is_dir() and not parent.is_symlink() else "~"
    with directory(cfg, label) as (fd, path), os.scandir(fd) as entries:
        names = sorted(
            (
                e.name
                for e in entries
                if visible(e.name) and e.is_dir(follow_symlinks=False)
            ),
            key=str.casefold,
        )
        identity = directory_trash.identity(os.fstat(fd))
    project = next(
        (k for k, v in cfg.projects.items() if v == path and k in cfg.project_ids), None
    )
    result = {"path": label, "directories": names, "project": project}
    if path != HOME:
        result["trash"] = {
            "path": label,
            "identity": identity,
            "projectId": cfg.project_ids.get(project),
        }
    return result


async def registered(rpc):
    cursor = None
    result = []
    while True:
        page = await rpc.call("project/list", cursor=cursor)
        result.extend(page["data"])
        cursor = page.get("nextCursor")
        if not cursor:
            return result


def label_for(path):
    return "~/" + str(path.relative_to(HOME))


def unique_name(name, taken):
    if name not in taken:
        return name
    index = 2
    while f"{name} ({index})" in taken:
        index += 1
    return f"{name} ({index})"


class Catalog:
    def __init__(self, cfg):
        self.cfg = cfg
        self.fixed = cfg.projects.copy()
        self.ids = cfg.project_ids.copy()

    def restore(self, entries):
        self.fixed, self.ids = existing_projects(self.fixed, self.ids)
        # A restored folder may have been re-registered after project/delete.
        registered_roots = {
            (entry["id"], Path(root["path"]))
            for entry in entries
            for root in entry["roots"]
        }
        self.ids = {
            name: pid
            for name, pid in self.ids.items()
            if (pid, self.fixed[name]) in registered_roots
            or not browsable(self.fixed[name])
        }
        paths, ids = self.fixed.copy(), self.ids.copy()
        aliases = {path: name for name, path in paths.items()}
        # Project list order changes with recent activity. Keep aliases
        # stable when multiple projects have the same display name.
        for entry in sorted(entries, key=lambda e: (e.get("createdAt", 0), e["id"])):
            for root in entry["roots"]:
                path = Path(root["path"])
                if path == HOME or not path.is_relative_to(HOME):
                    continue
                try:
                    with directory(self.cfg, label_for(path)):
                        pass
                except HTTPException:
                    continue
                name = aliases.get(path)
                if name is None:
                    title = entry["name"]
                    if len(entry["roots"]) > 1:
                        title += " · " + path.name
                    name = unique_name(title, paths)
                    paths[name] = path
                    aliases[path] = name
                ids.setdefault(name, entry["id"])
        self.cfg.projects, self.cfg.project_ids = paths, ids

    def unregistered(self):
        return {
            name: label_for(path)
            for name, path in self.fixed.items()
            if name not in self.cfg.project_ids and browsable(path)
        }

    def options(self):
        # Startup arguments are also folder shortcuts. Once unregistered,
        # a shortcut must not bring a project back on the next restart.
        shortcuts = self.unregistered()
        names = [name for name in self.cfg.projects if name not in shortcuts]
        paths = {
            name: label_for(self.cfg.projects[name])
            for name in names
            if browsable(self.cfg.projects[name])
        }
        available = set(shortcuts.values())
        try:
            folders = browse(self.cfg, "~/projects")
        except HTTPException:
            pass  # The conventional projects folder is optional.
        else:
            available.update("~/projects/" + name for name in folders["directories"])
        return {
            "projects": names,
            "unregistered": shortcuts,
            "projectPaths": paths,
            "projectIds": {
                name: self.cfg.project_ids[name]
                for name in paths
                if name in self.cfg.project_ids
            },
            "availableDirectories": sorted(
                available.difference(paths.values()), key=str.casefold
            ),
        }

    def check_registration(self, entries, path, expected_id):
        matches = [
            entry
            for entry in entries
            if any(Path(root["path"]) == path for root in entry["roots"])
        ]
        if len(matches) > 1 or (matches and len(matches[0]["roots"]) > 1):
            raise HTTPException(409, "目录关联多个项目或工作目录，请先在电脑上确认。")
        if (matches[0]["id"] if matches else None) != expected_id:
            self.restore(entries)
            raise HTTPException(409, "项目登记已变化，请刷新后重新确认。")

    async def remove(self, target):
        with directory(self.cfg, target.path) as (_, path):
            if path == HOME:
                raise HTTPException(400, "请选择项目目录。")
        async with bridge.connect(experimental=True) as rpc:
            entries = await registered(rpc)
            self.check_registration(entries, path, target.projectId)
            try:
                await rpc.call("project/delete", projectId=target.projectId)
            except (bridge.RpcError, WebSocketException, OSError):
                raise HTTPException(502, "项目移除结果未确认，请刷新项目列表核对。")
            self.restore([e for e in entries if e["id"] != target.projectId])

    async def trash(self, target, running):
        with directory(self.cfg, target.path) as (fd, path):
            if path == HOME:
                raise HTTPException(409, "不能将主目录移到回收站。")
            if directory_trash.identity(os.fstat(fd)) != target.identity:
                raise HTTPException(409, "目录已变化，请重新打开并确认。")
        async with bridge.connect(experimental=True) as rpc:
            entries = await registered(rpc)
            project_id = target.projectId
            self.check_registration(entries, path, project_id)
            if any(
                path in Path(root["path"]).parents
                for entry in entries
                for root in entry["roots"]
            ):
                raise HTTPException(409, "目录内还有其他 Codex 项目，请先单独处理。")
            await bridge.check_directory_idle(rpc, path, running)
            parent = target.path.rsplit("/", 1)[0]
            with directory(self.cfg, parent) as (fd, _):
                directory_trash.move(fd, path, target.identity)
            # Even if the delete acknowledgement is lost, the old directory
            # must no longer be selectable. Never retry a filesystem move.
            self.restore([e for e in entries if e["id"] != project_id])
            if project_id:
                try:
                    await rpc.call("project/delete", projectId=project_id)
                except (bridge.RpcError, WebSocketException, OSError):
                    return (
                        "目录已移到回收站，Codex 项目移除结果未确认，请核对项目列表。"
                    )

    def selected(self, name):
        path = self.cfg.projects.get(name)
        if path is None:
            raise HTTPException(403, "项目不可写")
        if self.cfg.all_chats and self.cfg.write and browsable(path):
            with directory(self.cfg, label_for(path)):
                pass
        return path

    async def open(self, label, folder=None):
        if folder is not None:
            folder = folder.strip()
            if not visible(folder) or "/" in folder or len(folder.encode()) > 255:
                raise HTTPException(
                    400, "请输入有效的文件夹名称，不能以点开头或包含斜杠。"
                )
        elif label == "~":
            raise HTTPException(400, "请先进入一个文件夹。")

        with directory(self.cfg, label) as (_, parent):
            path = parent / folder if folder else parent
        async with bridge.connect(experimental=True) as rpc:
            entries = await registered(rpc)
            matches = [
                e for e in entries if any(r["path"] == str(path) for r in e["roots"])
            ]
            fixed = next((n for n, p in self.fixed.items() if p == path), None)
            pinned = self.ids.get(fixed)
            if any(e["id"] == pinned for e in matches):
                matches = [e for e in matches if e["id"] == pinned]
            if len(matches) > 1:
                raise HTTPException(
                    409, "此目录属于多个 Codex 项目，请先在电脑上确认。"
                )
            if folder:
                with directory(self.cfg, label) as (fd, _):
                    try:
                        os.mkdir(folder, mode=0o700, dir_fd=fd)
                    except FileExistsError:
                        raise HTTPException(409, "同名目录或文件已存在，请换个名称。")
                    except OSError:
                        raise HTTPException(409, "无法创建文件夹，请检查目录权限。")
            with directory(self.cfg, label_for(path)):
                pass
            if matches:
                entry = matches[0]
            else:
                taken = {e["name"] for e in entries} | (self.fixed.keys() - {fixed})
                title = unique_name(fixed or path.name, taken)
                try:
                    result = await rpc.call(
                        "project/create",
                        name=title,
                        roots=[{"path": str(path)}],
                        idempotencyKey=str(uuid4()),
                    )
                except bridge.RpcError:
                    raise HTTPException(502, "未能注册 Codex 项目，请重新打开该目录。")
                entry = result["project"]
                if entry["roots"] != [{"path": str(path)}]:
                    raise HTTPException(502, "项目目录与预期不符，请刷新核对。")
                entries.append(entry)
            self.restore(entries)
            for name, root in self.cfg.projects.items():
                if root == path and self.cfg.project_ids.get(name) == entry["id"]:
                    return name
            raise HTTPException(409, "目录已变化，请重新选择。")
