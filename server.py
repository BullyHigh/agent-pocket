"""Single-process Agent Pocket service. The origin never forwards arbitrary RPC."""

import asyncio
import hashlib
import json
import logging
import os
import re
import time
from collections import OrderedDict
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass, field
from ipaddress import ip_address
from pathlib import Path
from typing import Literal
from urllib.parse import quote, urlsplit
from uuid import UUID, uuid4

import jwt
from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, StrictBool
from websockets.exceptions import WebSocketException

import agent_reports
import attachments
import bridge
import desktop
import projects
import rollout
from approvals import Inbox
from file_access import LocalFile, Scope
from permissions import Permissions
from projection import MODEL_CONNECTION_ERROR
from recovery import NetworkChecks
from side_chat import SideSession

COMPACT_POLL_SECONDS = 3
LOG = logging.getLogger("codexweb")
ROOT = Path(__file__).resolve().parent
CLI_ICON = Path.home() / ".config/agent-pocket/codex.png"
STREAMS = Path.home() / ".local/share/codex-web/streams"
RPC_ERRORS = (
    bridge.RpcError,
    WebSocketException,
    OSError,
    ValueError,
    KeyError,
    TypeError,
)


def rpc_hint(exc):
    if isinstance(exc, bridge.RpcError):
        return exc.hint
    if isinstance(
        exc, (ConnectionError, FileNotFoundError, WebSocketException, TimeoutError)
    ):
        return "无法连接 agentbox 上的 Codex 服务，请检查服务状态。"
    return None


@dataclass
class Settings:
    origin: str
    projects: dict[str, Path]
    write: bool = False
    team: str = ""
    audience: str = ""
    email: str = ""
    serve_socket: Path | None = None
    serve_login: str = ""
    serve_ips: tuple[str, ...] = ()
    project_ids: dict[str, str] = field(default_factory=dict)
    all_chats: bool = False
    all_files: bool = field(
        default_factory=lambda: os.getenv("AGENT_POCKET_ALL_FILES") == "1"
    )

    def validate_projects(self):
        if self.write and self.all_chats:
            self.projects, self.project_ids = projects.existing_projects(
                self.projects, self.project_ids
            )
        elif not self.projects:
            raise ValueError("请指定已有项目目录")
        if any(not p.is_absolute() or not p.is_dir() for p in self.projects.values()):
            raise ValueError("请指定已有项目目录")

    def __post_init__(self):
        self.keys = None
        self.validate_projects()
        if self.serve_socket or self.serve_login or self.serve_ips:
            if (
                self.team
                or self.audience
                or self.email
                or not re.fullmatch(r"https://[a-z0-9.-]+\.ts\.net", self.origin)
                or not self.serve_socket
                or not self.serve_socket.is_absolute()
                or not self.serve_login.strip()
                or not self.serve_ips
            ):
                raise ValueError(
                    "Tailscale Serve 需要独立的 HTTPS 域名、套接字、登录名和设备地址"
                )
            parent = self.serve_socket.parent.stat()
            if parent.st_uid != os.getuid() or parent.st_mode & 0o077:
                raise ValueError("Serve 套接字目录必须仅当前用户可访问")
            self.serve_ips = tuple(str(ip_address(addr)) for addr in self.serve_ips)
        elif (
            self.team or self.audience or self.email or self.origin.startswith("https:")
        ):
            if not (
                re.fullmatch(r"https://[a-zA-Z0-9.-]+", self.origin)
                and re.fullmatch("[a-zA-Z0-9-]+", self.team)
                and self.audience
                and self.email
            ):
                raise ValueError("必须完整配置 Cloudflare Access 身份校验")
            self.issuer = f"https://{self.team}.cloudflareaccess.com"
            self.keys = jwt.PyJWKClient(
                self.issuer + "/cdn-cgi/access/certs", timeout=5
            )
        elif not re.fullmatch(r"http://127\.0\.0\.1:[0-9]+", self.origin):
            raise ValueError("本机模式仅支持回环地址")

    async def authorize(self, req):
        h = req.headers
        host = urlsplit(self.origin).netloc
        if self.serve_socket:
            # Serve proxies over a private Unix socket, replacing Host with
            # localhost and providing the original host and peer identity.
            if (
                req.client is not None
                or h.getlist("host") not in (["localhost"], [host])
                or h.getlist("x-forwarded-host") != [host]
                or h.getlist("x-forwarded-proto") != ["https"]
                or h.getlist("tailscale-user-login") != [self.serve_login]
                or len(h.getlist("x-forwarded-for")) != 1
                or h.get("x-forwarded-for") not in self.serve_ips
                or "tailscale-funnel-request" in h
            ):
                return 0
        elif h.getlist("host") != [host]:
            return 0
        if (
            req.scope["type"] == "websocket"
            or req.method not in ("GET", "HEAD")
            or "origin" in h
        ) and h.getlist("origin") != [self.origin]:
            return 0
        if h.get("sec-fetch-site") == "cross-site" and req.url.path.startswith("/api/"):
            return 0
        if self.serve_socket:
            return float("inf")
        if not self.keys:
            if (
                req.client is None
                or req.client.host != "127.0.0.1"
                or any(
                    x in h
                    for x in (
                        "cf-connecting-ip",
                        "x-forwarded-for",
                        "forwarded",
                        "x-forwarded-host",
                    )
                )
            ):
                return 0
            return float("inf")
        token = h.get("cf-access-jwt-assertion", "")
        if not token:
            return 0
        try:
            key = await asyncio.to_thread(self.keys.get_signing_key_from_jwt, token)
            claims = jwt.decode(
                token,
                key.key,
                algorithms=["RS256"],
                issuer=self.issuer,
                audience=self.audience,
                options={"require": ["exp", "email", "sub"]},
            )
            if claims["email"].casefold() == self.email.casefold():
                return float(claims["exp"])
        except (jwt.PyJWTError, OSError, ValueError, AttributeError, TypeError):
            pass
        return 0


class QuotaReset(BaseModel):
    request: UUID
    confirmed: StrictBool


class OpenProject(BaseModel):
    path: str | None = None
    name: str | None = Field(default=None, max_length=80)


class DirectoryQuery(BaseModel):
    path: str | None = None


class RemoveProject(BaseModel):
    path: str
    projectId: str
    confirmed: StrictBool


class TrashDirectory(BaseModel):
    path: str
    identity: str
    projectId: str | None
    confirmed: StrictBool


class Submit(BaseModel):
    id: UUID | None = None
    project: str
    text: str = Field(default="", max_length=100000)
    attachments: list[UUID] = Field(default_factory=list, max_length=8)
    title: str = Field(default="", max_length=80)
    request: UUID
    choice: bridge.ModelChoice | None = None
    sandbox: Literal["readOnly", "workspaceWrite", "dangerFullAccess"] | None = None
    approval: Literal["manual", "auto", "never"] | None = None
    mode: Literal["start", "queue", "steer"] = "start"
    turn: str | None = Field(default=None, min_length=1, max_length=128)


class TurnTarget(BaseModel):
    id: UUID
    turn: str = Field(min_length=1, max_length=128)


class CancelCompact(BaseModel):
    id: UUID
    request: UUID


class Receipt(BaseModel):
    id: UUID
    revision: str


class Decision(TurnTarget):
    token: UUID
    decision: str
    answers: dict[str, str] = Field(default_factory=dict)


class QueueAction(BaseModel):
    id: UUID
    item: str = Field(min_length=1, max_length=256)
    version: str
    action: Literal["cancel", "edit", "steer", "up", "down"]
    neighbor: str | None = Field(default=None, min_length=1, max_length=256)
    turn: str | None = None
    text: str = Field(default="", max_length=100000)


@dataclass
class Compaction:
    # Only a waiting request has a cancellation token.
    request: UUID | None = None

    @property
    def status(self):
        return "queued" if self.request else "running"


@dataclass
class Run:
    ready: asyncio.Future
    fingerprint: bytes
    created: float = field(default_factory=time.monotonic)
    done: bool = False


@dataclass
class Preview:
    message: dict | None = None

    # One prefix generation per uninterrupted, append-only assistant message.
    # Keep no replay log: the latest snapshot already contains all missed text.
    prefix: str = ""

    def publish(self, msg):
        old = self.message
        if not (
            old
            and msg["role"] == "assistant"
            and msg["text"].startswith(old["text"])
            and dict(msg, text=old["text"]) == old
        ):
            self.prefix = uuid4().hex
        self.message = msg.copy()

    def frame(self, base):
        msg = self.message
        text = msg["text"]
        cursor = f"{self.prefix}.{len(text)}"
        if base and msg["role"] == "assistant":
            prefix, _, size = base.partition(".")
            if prefix == self.prefix and re.fullmatch(r"[0-9]{1,10}", size):
                offset = int(size)
                if offset <= len(text):
                    return {"base": base, "cursor": cursor, "append": text[offset:]}
        return {"cursor": cursor, "item": msg}


def digest(value):
    return hashlib.sha256(
        json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()
    ).hexdigest()


def stream_marker(cfg, tid, turn, cwd):
    return STREAMS / digest([cfg.origin, cfg.serve_login or cfg.email, tid, turn, cwd])


def mark_stream(marker, running):
    # An empty, turn-specific file survives losing the submitting connection.
    # Never let a cache failure change the result of a successful turn/start.
    try:
        if running:
            marker.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            marker.touch(mode=0o600)
        else:
            marker.unlink(missing_ok=True)
    except OSError:
        LOG.warning("Could not update Codex stream marker")


class PageVersions:
    """Only remember item fingerprints, never chat bodies. One user per app."""

    def __init__(self):
        self.versions = OrderedDict()

    def reply(self, page, base, append=False):
        fingerprints = [digest(item) for item in page["items"]]
        thread = page["thread"]
        version = digest([thread, page["next"], fingerprints])
        if base == version:
            return Response(status_code=204)
        previous = self.versions.get((thread["id"], base))
        # Legacy turn pagination can return arbitrarily long pages.
        if len(fingerprints) <= 128:
            key = (thread["id"], version)
            self.versions[key] = {
                item["id"]: (i, fp, len(item["text"]))
                for i, (item, fp) in enumerate(zip(page["items"], fingerprints))
            }
            self.versions.move_to_end(key)
            if len(self.versions) > 64:
                self.versions.popitem(last=False)
        if previous:
            # The new order is authoritative even if entries were removed,
            # edited in place, or rolled off the first page.
            patch = []
            for fp, item in zip(fingerprints, page["items"]):
                old = previous.get(item["id"])
                if old:
                    index, prior, size = old
                    if prior == fp:
                        patch.append(index)
                        continue
                    # Check the entire old item, including phase and attachments.
                    if (
                        append
                        and item["role"] == "assistant"
                        and size < len(item["text"])
                        and digest(dict(item, text=item["text"][:size])) == prior
                    ):
                        patch.append({"index": index, "append": item["text"][size:]})
                        continue
                patch.append(item)
            return JSONResponse(
                {
                    "thread": thread,
                    "next": page["next"],
                    "version": version,
                    "base": base,
                    "patch": patch,
                }
            )
        return JSONResponse(dict(page, version=version))


class FileDownload(StreamingResponse):
    def __init__(self, stream, headers):
        self.stream = stream
        chunks = iter(lambda: stream.read(256 * 1024), b"")
        super().__init__(chunks, media_type="application/octet-stream", headers=headers)

    async def __call__(self, scope, receive, send):
        # A client can disconnect before the first chunk is requested.
        with self.stream:
            await super().__call__(scope, receive, send)


def create_app(cfg: Settings):
    catalog = projects.Catalog(cfg)
    project_lock = asyncio.Lock()
    can_create = cfg.write and cfg.all_chats
    checked_at = None

    def files_for(cwd: Path, tid: str):
        return Scope(
            cwd,
            tid,
            project_files=cwd in cfg.projects.values(),
            all_files=cfg.all_files,
        )

    async def sync_projects(force=False):
        nonlocal checked_at
        if not can_create or (
            not force and checked_at is not None and time.monotonic() - checked_at < 30
        ):
            return
        try:
            async with (
                asyncio.timeout(2),
                project_lock,
                bridge.connect(experimental=True) as rpc,
            ):
                entries = await projects.registered(rpc)
                catalog.restore(entries)
                checked_at = time.monotonic()
        except RPC_ERRORS:
            LOG.warning("Codex project list unavailable")
            if force:
                raise HTTPException(502, "项目列表同步失败，请重试。")

    side_sessions: dict[str, SideSession] = {}
    side_jobs = set()

    @asynccontextmanager
    async def lifespan(_app):
        await sync_projects()
        yield
        for session in list(side_sessions.values()):
            session.close()
        await asyncio.gather(*side_jobs, return_exceptions=True)

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.add_middleware(GZipMiddleware, minimum_size=800, compresslevel=4)
    versions = PageVersions()
    permissions = Permissions()
    # A successful turn/steer only acknowledges the request. Keep its preview
    # across page reloads until the corresponding user item reaches history.
    inserts = OrderedDict()

    def remember_insert(p, message):
        if message is None:
            return
        key = (str(p.id), p.turn, message["clientId"])
        inserts[key] = {k: message[k] for k in ("clientId", "text", "files")}
        if len(inserts) > 128:
            inserts.popitem(last=False)

    active: dict[str, Preview] = {}
    display = os.getenv("AGENT_POCKET_DESKTOP", "") if cfg.write else ""
    if display and not re.fullmatch(r":[0-9]+(?:\.[0-9]+)?", display):
        raise ValueError("AGENT_POCKET_DESKTOP 需指定本机 X11 显示器，如 :99")
    viewers = asyncio.Semaphore(2)
    network = NetworkChecks(cfg.write and os.getenv("AGENT_POCKET_NETWORK_SOCKET"))
    compactions: dict[str, Compaction] = {}
    compact_results = OrderedDict()
    inboxes: dict[tuple[str, str], Inbox] = {}
    requests: dict[UUID, Run] = {}
    jobs = set()
    start_lock = asyncio.Lock()
    reset_lock = asyncio.Lock()

    @app.middleware("http")
    async def guard(request: Request, call_next):
        if not await cfg.authorize(request):
            return JSONResponse(
                {"detail": "未授权，请重新登录"},
                status_code=403,
                headers={"Cache-Control": "no-store"},
            )
        try:
            response = await call_next(request)
        except RPC_ERRORS as exc:
            LOG.warning("Codex read error %s", type(exc).__name__)
            response = JSONResponse(
                {"detail": rpc_hint(exc) or "未能读取 Codex 数据，请检查服务或刷新。"},
                status_code=502,
            )
        # Vite fingerprints built scripts/styles. Keep HTML and all private
        # responses fresh, including errors for missing bundles.
        static = response.status_code == 200 and re.fullmatch(
            r"/assets/[\w.-]+-[\w-]{8,}\.(js|css)", request.url.path
        )
        response.headers["Cache-Control"] = (
            "private, max-age=31536000, immutable" if static else "no-store"
        )
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; img-src 'self' blob: data:; media-src blob:; style-src 'self' 'unsafe-inline'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
        )
        response.headers["Referrer-Policy"] = "no-referrer"
        return response

    @app.get("/api/config")
    async def config(refreshProjects: bool = False):
        scope = hashlib.sha256(
            (cfg.origin + (cfg.serve_login or cfg.email)).encode()
        ).hexdigest()[:16]
        await sync_projects(force=refreshProjects)
        return {
            **(
                catalog.options()
                if can_create
                else {"projects": list(cfg.projects), "unregistered": {}}
            ),
            "writable": cfg.write,
            "canSetPermissions": cfg.write,
            "canSideChat": cfg.write,
            "canDesktop": bool(display),
            "hasCliIcon": CLI_ICON.is_file(),
            "scope": scope,
            "canCreateProject": can_create,
            "canBrowse": can_create,
        }

    @app.get("/api/cli-icon")
    def cli_icon():
        if not CLI_ICON.is_file():
            raise HTTPException(404, "未设置图标")
        return FileResponse(CLI_ICON, media_type="image/png")

    @app.post("/api/directories")
    def directories(query: DirectoryQuery):
        return projects.browse(cfg, query.path)

    @app.post("/api/directories/trash")
    async def trash_directory(target: TrashDirectory):
        if not can_create:
            raise HTTPException(403, "当前服务未开放目录管理")
        if not target.confirmed:
            raise HTTPException(400, "请先确认要移到回收站的目录。")
        async with project_lock, start_lock:
            warning = await catalog.trash(target, active.keys() | compactions.keys())
            options = catalog.options()
            if warning:
                options["warning"] = warning
            return options

    @app.post("/api/projects")
    async def open_project(p: OpenProject):
        if p.path is None and p.name is None:
            raise HTTPException(400, "请选择目录。")
        async with project_lock:
            path = p.path if p.path is not None else "~/projects"
            return {"name": await catalog.open(path, p.name)}

    @app.post("/api/projects/remove")
    async def remove_project(target: RemoveProject):
        if not can_create:
            raise HTTPException(403, "当前服务未开放项目管理")
        if not target.confirmed:
            raise HTTPException(400, "请先确认要移除的项目。")
        async with project_lock, start_lock:
            await catalog.remove(target)
            return catalog.options()

    @app.get("/api/models")
    async def models():
        async with bridge.connect() as rpc:
            return await bridge.models(rpc)

    @app.get("/api/usage")
    async def usage(credits: bool = False):
        async with bridge.connect() as rpc:
            return await bridge.usage(rpc, credits=credits)

    @app.post("/api/usage/reset")
    async def reset_quota(p: QuotaReset):
        if not cfg.write:
            raise HTTPException(403, "只读模式")
        if not p.confirmed:
            raise HTTPException(400, "请先确认使用重置卡")
        if reset_lock.locked():
            raise HTTPException(409, "额度正在重置")
        try:
            async with reset_lock, bridge.connect() as rpc:
                result = await rpc.call(
                    "account/rateLimitResetCredit/consume",
                    idempotencyKey=str(p.request),
                )
            outcome = result["outcome"]
            if outcome not in (
                "reset",
                "nothingToReset",
                "noCredit",
                "alreadyRedeemed",
            ):
                raise ValueError("Unknown reset outcome")
            return {"outcome": outcome}
        except RPC_ERRORS as exc:
            raise HTTPException(502, "重置结果未确认，请刷新额度核对") from exc

    @app.get("/api/threads")
    async def threads(
        search: str = "", project: str = "", cursor: str = "", fullText: bool = False
    ):
        if project and project not in cfg.projects:
            raise HTTPException(404, "项目不存在")
        paths = (
            [str(cfg.projects[project])]
            if project
            else list(map(str, cfg.projects.values()))
        )
        unrestricted = cfg.all_chats and not project
        params = {"limit": 30, "sortKey": "recency_at"}
        if search:
            params["searchTerm"] = search
        if cursor:
            params["cursor"] = cursor
        snippets = {}
        async with bridge.connect(experimental=fullText) as rpc:
            if fullText and search.strip():
                # thread/search has no cwd filter. Recheck every hit against
                # the same account, project and source scope as the list.
                try:
                    hits = await rpc.call(
                        "thread/search",
                        sourceKinds=[],
                        currentAccountOnly=cfg.all_chats,
                        **params,
                    )
                except bridge.RpcError as exc:
                    if exc.code in (-32601, -32600):
                        raise HTTPException(501, "当前 Codex 不支持全文搜索") from exc
                    raise
                snippets = {
                    hit["thread"]["id"]: hit["snippet"]
                    for hit in hits["data"]
                    if unrestricted or hit["thread"].get("cwd") in paths
                }
                if not snippets:
                    return {"threads": [], "next": hits.get("nextCursor")}
                params = {"includedThreadIds": list(snippets), "limit": len(snippets)}
            if not unrestricted:
                params["cwd"] = paths
            if cfg.all_chats:
                page = await bridge.chat_list(rpc, **params)
            else:
                page = await rpc.call("thread/list", sourceKinds=[], **params)
        receipts = page.get("readStates") or {}
        rows = {
            t["id"]: bridge.describe(
                dict(t, readState=receipts.get(t["id"])), cfg.projects
            )
            for t in page["data"]
            if unrestricted or t.get("cwd") in paths
        }
        if snippets:
            return {
                "threads": [
                    dict(rows[k], snippet=v) for k, v in snippets.items() if k in rows
                ],
                "next": hits.get("nextCursor"),
            }
        return {"threads": list(rows.values()), "next": page.get("nextCursor")}

    @app.post("/api/read-state")
    async def mark_read(p: Receipt):
        if not cfg.write:
            raise HTTPException(403, "只读模式")
        tid = str(p.id)
        async with bridge.connect(experimental=True) as rpc:
            t = await bridge.inspect_thread(
                rpc, tid, cfg.projects, all_chats=cfg.all_chats
            )
            state = t.get("readState") or {}
            if state.get("revision") != p.revision or not state.get("firstUnread"):
                return {"marked": False}
            await rpc.call(
                "thread/readState/update",
                threadId=tid,
                expectedRevision=p.revision,
                operation={"type": "read"},
            )
            return {"marked": True}

    @app.get("/api/threads/{thread}")
    async def read(
        request: Request, thread: UUID, cursor: str = "", checkPermission: bool = False
    ):
        tid = str(thread)
        # Never let an older in-flight read clear a newly submitted insert.
        checking = [key for key in inserts if key[0] == tid]
        async with bridge.connect(experimental=True) as rpc:
            t = await bridge.inspect_thread(
                rpc, tid, cfg.projects, all_chats=cfg.all_chats
            )
            turn = await bridge.latest(rpc, tid)
            summary = bridge.describe(t, cfg.projects, turn)
            if not cursor:
                restore_stream(t, turn)
            root = Path(t["cwd"])
            data = await bridge.history(
                rpc, tid, cursor, files_for(root, tid), t.get("path")
            )
            if not cursor:
                run = active.get(tid)
                preview = run.message if run else None
                if (
                    preview
                    and preview.get("compacting")
                    and summary["turn"]
                    and preview["id"].startswith(summary["turn"] + "/")
                ):
                    summary["autoCompacting"] = True
                if cfg.write:
                    if job := compactions.get(tid):
                        summary["compact"] = job.status
                        if job.request:
                            summary["compactRequest"] = str(job.request)
                    elif tid in compact_results:
                        status, expires = compact_results[tid]
                        if expires > time.monotonic():
                            summary["compact"] = status
                    summary["queue"] = await bridge.queued(rpc, tid, root)
                summary["tasks"] = await bridge.running_tasks(
                    rpc, t, cfg.projects, all_chats=cfg.all_chats
                )
        if not cursor:
            network.annotate(summary)
            refresh = checkPermission or not request.headers.get("x-page-version")
            summary.update(
                await asyncio.to_thread(
                    permissions.lookup, t, summary["latest"], refresh
                )
            )
        if not cursor and cfg.write and summary["turn"]:
            inbox = inboxes.get((tid, summary["turn"]))
            if inbox and inbox.pending:
                summary["approvals"] = inbox.summaries()
                summary["state"] = "attention"
        if checking:
            recorded = {m.get("clientId") for m in data["items"] if m["role"] == "user"}
            for key in checking:
                if key[2] in recorded or (not cursor and key[1] != summary["turn"]):
                    inserts.pop(key, None)
                elif not cursor and key in inserts:
                    summary.setdefault("inserts", []).append(inserts[key])
        reports = await asyncio.to_thread(agent_reports.load, tid)
        if reports:
            agent_reports.attach(reports, data["items"], None if cursor else summary)
        page = dict(thread=summary, **data)
        if cursor:
            return page
        return versions.reply(
            page,
            request.headers.get("x-page-version"),
            append=request.headers.get("x-page-append") == "1",
        )

    @app.get("/api/threads/{thread}/agent")
    async def agent(thread: UUID, task: str, turn: str = ""):
        async with bridge.connect(experimental=True) as rpc:
            return await bridge.agent_detail(
                rpc, str(thread), task, turn, cfg.projects, all_chats=cfg.all_chats
            )

    @app.get("/api/threads/{thread}/command")
    async def command(thread: UUID, item: str):
        tid = str(thread)
        async with bridge.connect(experimental=True) as rpc:
            await bridge.inspect_thread(rpc, tid, cfg.projects, all_chats=cfg.all_chats)
            return await bridge.command(rpc, tid, item)

    @app.post("/api/uploads")
    async def upload(
        request: Request, project: str, name: str, thread: UUID | None = None
    ):
        if not cfg.write:
            raise HTTPException(403, "只读模式")
        if thread:
            async with bridge.connect() as rpc:
                t = await bridge.inspect_thread(
                    rpc, str(thread), cfg.projects, all_chats=cfg.all_chats
                )
            root = Path(t["cwd"])
        else:
            root = catalog.selected(project)
        body = bytearray()
        async for chunk in request.stream():
            if len(body) + len(chunk) > attachments.MAX_FILE:
                raise HTTPException(413, "单个附件不能超过 25 MiB")
            body.extend(chunk)
        return await asyncio.to_thread(attachments.save, root, name, body)

    @app.get("/api/threads/{thread}/media")
    async def media(
        thread: UUID,
        item: str,
        index: int,
        download: bool = False,
        version: str | None = None,
    ):
        tid = str(thread)
        async with bridge.connect(experimental=True) as rpc:
            t = await bridge.inspect_thread(
                rpc, tid, cfg.projects, all_chats=cfg.all_chats
            )
            root = Path(t["cwd"])
            asset = await bridge.media(
                rpc,
                tid,
                item,
                index,
                files_for(root, tid),
                t.get("path"),
                version=version,
            )
        disposition = "attachment" if download or not asset.image else "inline"
        headers = {
            "Content-Disposition": f"{disposition}; filename*=UTF-8''{quote(asset.name, safe='')}",
            "Cross-Origin-Resource-Policy": "same-origin",
        }
        if download and isinstance(asset.source, LocalFile):
            stream = await asyncio.to_thread(asset.open_file, download=True)
            return FileDownload(stream, headers)
        data, mime = await asyncio.to_thread(asset.read)
        return Response(data, media_type=mime, headers=headers)

    async def perform(p, run):
        created = []
        tid = None
        preview = Preview()
        failure = None
        try:
            # Codex gates thread/start's projectId behind the experimental API.
            paths = cfg.projects
            project_id = cfg.project_ids.get(p.project) if not p.id else None
            async with bridge.connect(
                experimental=p.mode == "queue" or project_id is not None
            ) as rpc:
                async with start_lock:
                    if p.mode != "start":
                        result, message = await bridge.followup(
                            rpc, p, cfg.projects, all_chats=cfg.all_chats
                        )
                        remember_insert(p, message)
                        run.ready.set_result((200, result))
                        return
                    if str(p.id) in active or str(p.id) in compactions:
                        raise HTTPException(409, "仍有任务运行，请核对进度。")
                    if not p.id and catalog.selected(p.project) != paths.get(p.project):
                        raise HTTPException(409, "项目已变化，请重新选择目录。")
                    tid, turn, sandbox, approval, cwd, path = await bridge.begin(
                        rpc,
                        p,
                        paths,
                        created,
                        project_id,
                        all_chats=cfg.all_chats,
                    )
                    active[tid] = preview
                    network.by_thread.pop(tid, None)
                    inbox = inboxes[tid, turn] = Inbox(turn)
                    marker = stream_marker(cfg, tid, turn, cwd)
                    await asyncio.to_thread(mark_stream, marker, True)
                    await asyncio.to_thread(
                        permissions.remember,
                        tid,
                        turn,
                        cwd,
                        sandbox,
                        approval,
                    )
                    run.ready.set_result(
                        (200, {"id": tid, "turn": turn, "sandbox": sandbox})
                    )
                await bridge.stream(
                    rpc,
                    tid,
                    turn,
                    preview.publish,
                    inbox,
                    scope=files_for(Path(cwd), tid),
                    path=path,
                    diagnose=(lambda: network.start(tid, turn))
                    if network.path and rpc.turn_provider == "openai"
                    else None,
                )
                await asyncio.to_thread(mark_stream, marker, False)
        except HTTPException as exc:
            run.ready.set_result((exc.status_code, {"detail": exc.detail}))
        except RPC_ERRORS as exc:
            LOG.warning("Codex worker error %s", type(exc).__name__)
            failure = rpc_hint(exc)
            if (
                network.path
                and isinstance(exc, bridge.RpcError)
                and exc.method == "turn/start"
                and failure == MODEL_CONNECTION_ERROR
                and rpc.turn_provider == "openai"
            ):
                network.start(str(p.id) if p.id else next(iter(created), None), None)
                failure = "提交时模型连接失败，已请求检查主机网络。消息未自动重发。"
            if not isinstance(exc, bridge.RpcError) and failure:
                failure += "发送结果未确认，请先核对会话记录。"
        finally:
            if not run.ready.done():
                run.ready.set_result(
                    (
                        502,
                        {
                            "detail": failure
                            or "发送结果未确认，请先刷新核对，避免重复发送。",
                            "thread": next(iter(created), None),
                        },
                    )
                )
            if tid and active.get(tid) is preview:
                del active[tid]
                inboxes.pop((tid, turn)).close()
            run.done = True

    @app.post("/api/send")
    async def send(p: Submit):
        if not cfg.write:
            raise HTTPException(403, "项目不可写")
        if not p.id:
            catalog.selected(p.project)
        if not p.text.strip() and not p.attachments:
            raise HTTPException(400, "消息不能为空")
        if p.mode != "start" and (
            not p.id or not p.turn or p.choice or p.sandbox or p.approval
        ):
            raise HTTPException(400, "插入和排队需指定会话与轮次，并沿用模型与权限。")
        if p.mode == "start" and p.turn:
            raise HTTPException(400, "普通发送不接受目标轮次。")
        now = time.monotonic()
        for k in list(requests):
            if requests[k].done and now - requests[k].created > 600:
                del requests[k]
        fp = hashlib.sha256(p.model_dump_json().encode()).digest()
        run = requests.get(p.request)
        if run is None:
            run = Run(asyncio.get_running_loop().create_future(), fp)
            requests[p.request] = run
            task = asyncio.create_task(perform(p, run))
            jobs.add(task)
            task.add_done_callback(jobs.discard)
        elif run.fingerprint != fp:
            raise HTTPException(409, "请求 ID 已用于其他消息")
        status, body = await asyncio.shield(run.ready)
        return JSONResponse(body, status_code=status)

    @app.post("/api/queue")
    async def queue_action(p: QueueAction):
        if not cfg.write:
            raise HTTPException(403, "只读模式")
        async with bridge.connect(experimental=True) as rpc, start_lock:
            try:
                message = await bridge.change_queue(
                    rpc, p, cfg.projects, all_chats=cfg.all_chats
                )
                remember_insert(p, message)
            except RPC_ERRORS as exc:
                raise HTTPException(
                    502, "操作结果未确认，请核对队列和会话记录，避免重复发送。"
                ) from exc
        return {"ok": True}

    async def approval_target(p):
        if not cfg.write:
            raise HTTPException(403, "只读模式")
        tid = str(p.id)
        async with bridge.connect() as rpc:
            t = await bridge.inspect_thread(
                rpc, tid, cfg.projects, all_chats=cfg.all_chats
            )
            turn = await bridge.latest(rpc, tid)
            if not turn or turn["status"] != "inProgress" or turn["id"] != p.turn:
                raise HTTPException(409, "轮次已变化，请刷新会话。")
            restore_stream(t, turn)
        return t

    def restore_stream(t, turn):
        # Only reconnect our own submission. Browsing a desktop turn must not
        # subscribe to its approval requests or resume an unloaded thread.
        tid = t["id"]
        if (
            not cfg.write
            or tid in active
            or t["status"]["type"] != "active"
            or not turn
            or turn["status"] != "inProgress"
            or (tid, turn["id"]) in inboxes
        ):
            return
        marker = stream_marker(cfg, tid, turn["id"], t["cwd"])
        try:
            if not marker.is_file():
                return
        except OSError:
            return
        # Reserve both slots before yielding to another tab or a simultaneous GET.
        preview = active[tid] = Preview()
        inbox = inboxes[tid, turn["id"]] = Inbox(turn["id"])
        task = asyncio.create_task(join_pending(t, inbox, preview, marker))
        jobs.add(task)
        task.add_done_callback(jobs.discard)

    async def join_pending(t, inbox, preview=None, marker=None):
        tid = t["id"]
        try:
            async with bridge.connect() as rpc:
                if preview:
                    current = await bridge.inspect_thread(
                        rpc, tid, cfg.projects, all_chats=cfg.all_chats
                    )
                    if (
                        current["status"]["type"] != "active"
                        or current["cwd"] != t["cwd"]
                    ):
                        return
                    recent = await bridge.latest(rpc, tid)
                    if (
                        not recent
                        or recent["id"] != inbox.turn
                        or recent["status"] != "inProgress"
                    ):
                        return
                result = await rpc.call(
                    "thread/resume", threadId=tid, excludeTurns=True
                )
                if result["thread"]["id"] != tid or result["cwd"] != t["cwd"]:
                    return
                turn = await bridge.latest(rpc, tid)
                if turn and turn["id"] == inbox.turn and turn["status"] == "inProgress":
                    await bridge.stream(
                        rpc,
                        tid,
                        inbox.turn,
                        preview.publish if preview else lambda _: None,
                        inbox,
                        scope=files_for(Path(t["cwd"]), tid) if preview else None,
                        path=t.get("path"),
                    )
                    if marker:
                        await asyncio.to_thread(mark_stream, marker, False)
        except (HTTPException, *RPC_ERRORS) as exc:
            LOG.warning("Codex rejoin error %s", type(exc).__name__)
        finally:
            if preview and active.get(tid) is preview:
                del active[tid]
            inbox.close()
            inboxes.pop((tid, inbox.turn), None)

    @app.post("/api/approvals/connect")
    async def connect_approvals(p: TurnTarget):
        async with start_lock:
            t = await approval_target(p)
            key = (t["id"], p.turn)
            inbox = inboxes.get(key)
            if not inbox:
                if not t["status"].get("activeFlags"):
                    raise HTTPException(409, "请求已结束，请刷新会话。")
                inbox = inboxes[key] = Inbox(p.turn)
                task = asyncio.create_task(join_pending(t, inbox))
                jobs.add(task)
                task.add_done_callback(jobs.discard)
        try:
            await asyncio.wait_for(inbox.ready.wait(), 5)
        except TimeoutError:
            pass
        if not inbox.pending:
            raise HTTPException(409, "尚未收到待处理请求，请刷新或稍后重试。")
        return {"ok": True}

    @app.post("/api/approvals/respond")
    async def respond(p: Decision):
        t = await approval_target(p)
        inbox = inboxes.get((t["id"], p.turn))
        if not inbox:
            raise HTTPException(409, "请求已结束，请刷新会话。")
        await inbox.respond(str(p.token), p.decision, p.answers)
        return {"ok": True}

    @app.get("/api/threads/{thread}/context")
    async def context(thread: UUID):
        async with bridge.connect() as rpc:
            t = await bridge.inspect_thread(
                rpc, str(thread), cfg.projects, all_chats=cfg.all_chats
            )
        return await asyncio.to_thread(rollout.context_usage, t)

    def finish_compact(tid, status):
        # The settings panel or the HTTP request can outlive one another.
        # Let a fresh read recover the result for either kind of request.
        del compactions[tid]
        compact_results[tid] = (status, time.monotonic() + 60)
        if len(compact_results) > 128:
            compact_results.popitem(last=False)

    async def compact_when_idle(tid, cwd, job):
        status = "failed"
        try:
            while True:
                await asyncio.sleep(COMPACT_POLL_SECONDS)
                if compactions.get(tid) is not job:
                    return
                if tid in active:
                    continue
                async with bridge.connect() as rpc:
                    thread = await bridge.inspect_thread(
                        rpc, tid, cfg.projects, all_chats=cfg.all_chats
                    )
                    if thread["cwd"] != cwd:
                        return
                    if thread["status"]["type"] == "active":
                        continue
                    async with start_lock:
                        # Cancellation or requeueing may have won during inspection.
                        if compactions.get(tid) is not job:
                            return
                        turn = await bridge.latest(rpc, tid)
                        if not turn:
                            return
                        try:
                            if not await bridge.try_compact(
                                rpc, thread, turn, cfg.projects, all_chats=cfg.all_chats
                            ):
                                continue
                        except RPC_ERRORS:
                            # A lost acknowledgement can still mean native start.
                            # Invalidate cancellation before releasing the lock.
                            job.request = None
                            raise
                        job.request = None
                    status = await bridge.compact_result(rpc, tid, turn["id"])
                    return
        except HTTPException:
            return
        except RPC_ERRORS as exc:
            # A lost acknowledgement must not submit a second native request.
            LOG.warning("Queued compaction error %s", type(exc).__name__)
            status = "unknown"
        finally:
            if compactions.get(tid) is job:
                finish_compact(tid, status)

    @app.post("/api/compact/cancel")
    async def cancel_compact(p: CancelCompact):
        if not cfg.write:
            raise HTTPException(403, "只读模式")
        tid = str(p.id)
        async with bridge.connect() as rpc:
            await bridge.inspect_thread(rpc, tid, cfg.projects, all_chats=cfg.all_chats)
        async with start_lock:
            job = compactions.get(tid)
            if not job or job.request != p.request:
                raise HTTPException(409, "该压缩请求已不在排队中。")
            del compactions[tid]
        return {"ok": True}

    @app.post("/api/compact")
    async def compact(p: TurnTarget):
        if not cfg.write:
            raise HTTPException(403, "只读模式")
        tid = str(p.id)
        async with bridge.connect() as rpc:
            async with start_lock:
                thread = await bridge.inspect_thread(
                    rpc, tid, cfg.projects, all_chats=cfg.all_chats
                )
                if tid in compactions:
                    return {"status": compactions[tid].status}
                turn = await bridge.latest(rpc, tid)
                if not turn or turn["id"] != p.turn:
                    raise HTTPException(409, "会话已更新，请核对后重试。")
                compact_results.pop(tid, None)
                if tid in active or not await bridge.try_compact(
                    rpc, thread, turn, cfg.projects, all_chats=cfg.all_chats
                ):
                    job = compactions[tid] = Compaction(request=uuid4())
                    task = asyncio.create_task(
                        compact_when_idle(tid, thread["cwd"], job)
                    )
                    jobs.add(task)
                    task.add_done_callback(jobs.discard)
                    return {"status": "queued"}
                compactions[tid] = Compaction()
            status = "unknown"
            try:
                status = await bridge.compact_result(rpc, tid, p.turn)
                return {"status": status}
            finally:
                finish_compact(tid, status)

    @app.post("/api/stop")
    async def stop(p: TurnTarget):
        if not cfg.write:
            raise HTTPException(403, "只读模式")
        tid = str(p.id)
        async with bridge.connect() as rpc:
            await bridge.inspect_thread(rpc, tid, cfg.projects, all_chats=cfg.all_chats)
            turn = await bridge.latest(rpc, tid)
            if not turn or turn["status"] != "inProgress" or turn["id"] != p.turn:
                raise HTTPException(409, "目标轮次已经结束或发生变化")
            await rpc.call("turn/interrupt", threadId=tid, turnId=p.turn)
        return {"requested": True}

    async def run_side(session):
        try:
            async with bridge.connect(experimental=True) as rpc:
                await session.run(rpc, cfg)
        except HTTPException as exc:
            session.publish({"error": exc.detail})
        except RPC_ERRORS as exc:
            session.publish({"error": rpc_hint(exc) or "侧问连接失败，请重试。"})
        finally:
            side_sessions.pop(session.key, None)
            session.close()

    @app.websocket("/api/live/side/{thread}")
    async def side_chat(ws: WebSocket, thread: UUID, session: str | None = None):
        expiry = await cfg.authorize(ws)
        if not cfg.write or not expiry:
            await ws.close(code=1008)
            return
        await ws.accept()
        try:
            try:
                async with asyncio.timeout(expiry - time.time()):
                    if session is None:
                        side = SideSession(str(thread))
                        side_sessions[side.key] = side
                        task = asyncio.create_task(run_side(side))
                        side_jobs.add(task)
                        task.add_done_callback(side_jobs.discard)
                    else:
                        side = side_sessions.get(session)
                        if side is None or side.parent != str(thread) or side.closed:
                            raise HTTPException(404, "临时侧问已过期。")
                        # Recheck access before replaying any text. The worker may
                        # be receiving a reply, so never read its RPC connection.
                        async with bridge.connect() as rpc:
                            await side.inspect(rpc, cfg)
                        if side.closed:
                            raise HTTPException(404, "临时侧问已过期。")
                    await side.attach(ws)
            except HTTPException as exc:
                await ws.send_json({"error": exc.detail})
            except TimeoutError:
                # A fresh WebSocket can reauthorize and rejoin this fork.
                await ws.close(code=1008)
                return
            except RPC_ERRORS as exc:
                await ws.send_json({"error": rpc_hint(exc) or "侧问连接失败，请重试。"})
            await ws.close()
        except (WebSocketDisconnect, OSError):
            pass

    @app.websocket("/api/live/desktop")
    async def remote_desktop(ws: WebSocket):
        expiry = await cfg.authorize(ws)
        if not display or expiry <= time.time():
            return await ws.close(code=1008)
        await ws.accept()
        if viewers.locked():
            return await ws.close(code=1013)
        try:
            async with viewers, asyncio.timeout(expiry - time.time()):
                code = await desktop.stream(ws, display)
        except WebSocketDisconnect:
            return
        except TimeoutError:
            code = 1008
        except OSError:
            code = 1011
        with suppress(WebSocketDisconnect, OSError):
            await ws.close(code=code)

    @app.websocket("/api/live/{thread}")
    async def live(ws: WebSocket, thread: UUID):
        tid = str(thread)
        expiry = await cfg.authorize(ws)
        if not expiry:
            await ws.close(code=1008)
            return
        try:
            async with bridge.connect() as rpc:
                t = await bridge.inspect_thread(
                    rpc, tid, cfg.projects, all_chats=cfg.all_chats
                )
                if cfg.write and tid not in active and t["status"]["type"] == "active":
                    restore_stream(t, await bridge.latest(rpc, tid))
        except (HTTPException, *RPC_ERRORS):
            await ws.close(code=1008)
            return
        await ws.accept()
        incremental = ws.query_params.get("delta") == "1"
        base = ws.query_params.get("since") if incremental else None
        last = None
        previous_run = None
        try:
            while time.time() < expiry:
                run = active.get(tid)
                msg = run.message if run else None
                # A failed turn may end before producing even one preview.
                finished = previous_run is not None and run is not previous_run
                previous_run = run
                if msg is not last or (msg is None and (base or finished)):
                    if incremental and msg is not None:
                        frame = run.frame(base)
                        base = frame["cursor"]
                        await ws.send_json(frame)
                    else:
                        # A turn may have finished while the client was offline.
                        base = None
                        await ws.send_json(msg)
                    last = msg
                try:
                    if (await asyncio.wait_for(ws.receive(), 0.12))[
                        "type"
                    ] == "websocket.disconnect":
                        return
                except TimeoutError:
                    pass
            await ws.close(code=1008)
        except (WebSocketDisconnect, OSError):
            pass

    app.mount("/", StaticFiles(directory=ROOT / "dist", html=True))
    return app


if __name__ == "__main__":
    import argparse

    import uvicorn

    parser = argparse.ArgumentParser()
    parser.add_argument("projects", nargs="*", type=Path)
    parser.add_argument(
        "--codex-project",
        nargs=3,
        action="append",
        default=[],
        metavar=("DIRECTORY", "NAME", "ID"),
    )
    parser.add_argument("--port", type=int, default=8787)
    parser.add_argument("--write", action="store_true")
    parser.add_argument(
        "--all-chats",
        action="store_true",
        help="按当前账号访问所有目录的普通会话，写入由 --write 控制",
    )
    parser.add_argument("--serve-socket", type=Path)
    parser.add_argument("--serve-login", default="")
    parser.add_argument("--serve-ip", action="append", default=[])
    args = parser.parse_args()
    ids = {name: pid for _, name, pid in args.codex_project}
    dirs = {name: Path(path).resolve() for path, name, _ in args.codex_project}
    dirs.update({p.resolve().name: p.resolve() for p in args.projects})
    if (
        "" in dirs
        or len(dirs) != len(args.projects) + len(args.codex_project)
        or len(set(dirs.values())) != len(dirs)
    ):
        parser.error("项目目录名需唯一且非空")
    settings = Settings(
        os.getenv("WEB_ORIGIN", f"http://127.0.0.1:{args.port}"),
        dirs,
        args.write,
        os.getenv("ACCESS_TEAM", ""),
        os.getenv("ACCESS_AUD", ""),
        os.getenv("ACCESS_EMAIL", ""),
        serve_socket=args.serve_socket,
        serve_login=args.serve_login,
        serve_ips=tuple(args.serve_ip),
        project_ids=ids,
        all_chats=args.all_chats,
    )
    uvicorn.run(
        create_app(settings),
        host="127.0.0.1",
        port=args.port,
        uds=str(settings.serve_socket) if settings.serve_socket else None,
        proxy_headers=False,
        access_log=False,
    )
