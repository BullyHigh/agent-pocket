"""Browse work directories and open them as native Codex projects."""

import os
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

from fastapi import HTTPException

import attachments
import bridge

HOME = Path.home()


def visible(name):
    return bool(name) and not name.startswith(".") and name.isprintable()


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
    project = next((k for k, v in cfg.projects.items() if v == path), None)
    return {"path": label, "directories": names, "project": project}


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
        self.downloads = self.fixed

    def restore(self, entries):
        paths, ids = self.fixed.copy(), self.ids.copy()
        downloads = self.fixed.copy()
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
                # Keep the original download scope for projects created by
                # Pocket. Other registered projects have a narrower scope below.
                if (
                    (entry.get("metadata") or {}).get("agentPocket") == "1"
                    and len(entry["roots"]) == 1
                    and path.parent == HOME / "projects"
                    and entry["name"] == path.name
                ):
                    downloads[name] = path
        self.cfg.projects, self.cfg.project_ids = paths, ids
        self.downloads = downloads

    def collect(self, item, project, visible=None, *, thread_id, recording=None):
        registered = project in self.cfg.projects.values()
        return attachments.collect(
            item,
            project,
            self.downloads,
            visible,
            registered_home=HOME if registered else None,
            thread_id=thread_id,
            recording=recording,
        )

    def unregistered(self):
        return {
            name: label_for(path)
            for name, path in self.fixed.items()
            if name not in self.cfg.project_ids
            and path != HOME
            and path.is_relative_to(HOME)
            and all(map(visible, path.relative_to(HOME).parts))
        }

    def selected(self, name):
        path = self.cfg.projects.get(name)
        if path is None:
            raise HTTPException(403, "项目不可写")
        if name not in self.fixed:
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
            if pinned:
                matches = [e for e in matches if e["id"] == pinned]
                if not matches:
                    raise HTTPException(
                        409, "配置的 Codex 项目与目录不匹配，请核对项目。"
                    )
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
                        metadata={"agentPocket": "1" if folder else "opened"},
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
