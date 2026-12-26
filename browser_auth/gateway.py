"""HTTPS entry for a single Agent Pocket ASGI worker. No login cookies."""

import asyncio
import base64
import hmac
import ipaddress
import json
import re
import secrets
import time
from collections import OrderedDict
from pathlib import Path
from urllib.parse import urlsplit

from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
from starlette.datastructures import Headers, MutableHeaders
from starlette.requests import ClientDisconnect, Request
from starlette.responses import HTMLResponse, JSONResponse, Response
from starlette.websockets import WebSocket, WebSocketDisconnect

from .store import connect, digest

BASE = Path(__file__).resolve().parent


def now():
    return int(time.time())


def public_key(der):
    k = serialization.load_der_public_key(der)
    if not isinstance(k, ec.EllipticCurvePublicKey) or not isinstance(
        k.curve, ec.SECP256R1
    ):
        raise TypeError()
    if (
        k.public_bytes(
            serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
        )
        != der
    ):
        raise ValueError()
    return k


def allowed(headers, method, origin):
    if headers.getlist("host") != [urlsplit(origin).netloc]:
        return False
    if headers.getlist("origin") != [origin] and (
        method != "GET" or "origin" in headers
    ):
        return False
    return (
        method == "GET" or headers.get("sec-fetch-site", "same-origin") == "same-origin"
    )


class Rejected(Exception):
    def __init__(self, code=401, message="需要授权当前浏览器。"):
        self.code, self.message = code, message


class StaleNonce(Rejected):
    """Rejected before the request was passed to the application."""


async def read_body(req, limit):
    body = bytearray()
    async with asyncio.timeout(180 if limit > 2**20 else 15):
        async for part in req.stream():
            if len(body) + len(part) > limit:
                raise Rejected(413, "请求内容过大。")
            body.extend(part)
    return bytes(body)


def single(headers, field):
    values = headers.getlist(field)
    if len(values) > 1:
        raise Rejected()
    return values[0] if values else ""


def decode(text):
    return base64.b64decode(text, validate=True)


def target(scope):
    path = scope["raw_path"]
    if scope["query_string"]:
        path += b"?" + scope["query_string"]
    return path.decode("ascii")


class BrowserGate:
    """Outermost authentication middleware, before the app parses any payload.

    Nonces live in one event loop. All SQLite writes are synchronous and short.
    Only a verified request can reach application routes with ap_verified set.
    """

    def __init__(self, app, *, origin, directory, dist, max_upload):
        self.app = app
        self.origin = origin
        self.dist = dist
        self.max_upload = max_upload
        self.db = connect(directory)
        self.pending = OrderedDict()
        self.rates = OrderedDict()
        self.uploads = asyncio.Semaphore(3)
        self.static = {
            path: (BASE / file).read_bytes()
            for path, file in {
                "/_device/key.js": "key.js",
                "/_device/bind.js": "bind.js",
                "/_device/download.js": "download.js",
                "/pocket-worker.js": "worker.js",
                "/_device/bind.css": "bind.css",
            }.items()
        }
        self.page = (BASE / "login.html").read_bytes()

    def index(self):
        html = (self.dist / "index.html").read_text(encoding="utf-8")
        return html.replace(
            "</head>",
            '<script src="/_device/key.js"></script><script src="/_device/download.js"></script></head>',
            1,
        )

    def lookup(self, kid):
        return self.db.execute(
            "SELECT pub,generation FROM devices WHERE id=? AND disabled=0", (kid,)
        ).fetchone()

    def active(self, scope):
        kid, generation = scope["ap_verified"]
        row = self.lookup(kid)
        return row is not None and row[1] == generation

    def rate(self, r, group, limit, cost=1):
        addr = r.client.host if r.client else "local"
        bucket = (
            group,
            now() // 60,
            ipaddress.ip_network(addr + "/64", strict=False) if ":" in addr else addr,
        )
        self.rates[bucket] = self.rates.get(bucket, 0) + cost
        if len(self.rates) > 2048:
            self.rates.popitem(last=False)
        if self.rates[bucket] > limit:
            raise Rejected(429, "操作频繁，请稍后重试。")

    def nonce(self, r):
        # Keep single issuance for already open tabs and old workers. The quota
        # counts individual nonces and the client cannot choose an arbitrary size.
        mode = single(r.headers, "x-agent-pocket")
        if mode not in ("1", "batch"):
            raise Rejected()
        count = 16 if mode == "batch" else 1
        self.rate(r, "nonce", 1200, count)
        t = time.monotonic()
        while self.pending and next(iter(self.pending.values())) < t:
            self.pending.popitem(last=False)
        if len(self.pending) + count > 8192:
            raise Rejected(503, "请稍后重试。")
        tokens = [secrets.token_hex(24) for _ in range(count)]
        for token in tokens:
            self.pending[token] = t + 90
        return JSONResponse({"nonces": tokens} if count > 1 else {"nonce": tokens[0]})

    def verify(self, scope, proof, method, der=None):
        if len(proof) > 300:
            raise Rejected()
        kid, nonce, checksum, sig = proof.split(".")
        if not (
            re.fullmatch("[0-9a-f]{64}", kid) and re.fullmatch("[0-9a-f]{64}", checksum)
        ):
            raise Rejected()
        if self.pending.get(nonce, 0) <= time.monotonic():
            raise StaleNonce()
        generation = 0
        if der is None:
            row = self.lookup(kid)
            if not row:
                raise Rejected(403, "本浏览器未授权或已停用。")
            der, generation = row
        elif digest(der) != kid:
            raise Rejected()
        headers = Headers(scope=scope)
        fields = (
            ["", "", ""]
            if method == "WS"
            else [
                single(headers, x)
                for x in ("content-type", "x-page-version", "x-page-append")
            ]
        )
        data = [
            "AP1",
            self.origin,
            method,
            target(scope),
            *fields,
            checksum,
            kid,
            nonce,
        ]
        message = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode()
        raw = decode(sig)
        if len(raw) != 64:
            raise Rejected()
        signature = encode_dss_signature(
            int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big")
        )
        public_key(der).verify(signature, message, ec.ECDSA(hashes.SHA256()))
        # One event loop. No await between checking and consuming the server nonce.
        del self.pending[nonce]
        return (kid, generation), checksum

    async def enroll(self, r):
        self.rate(r, "enroll", 16)
        raw = await read_body(r, 2048)
        data = json.loads(raw)
        pin = data["code"]
        if not isinstance(pin, str) or not re.fullmatch("[0-9]{16}", pin):
            raise Rejected(403, "请填写 16 位绑定码。")
        der = decode(data["publicKey"])
        proof, checksum = self.verify(
            r.scope, single(r.headers, "x-ap-proof"), "POST", der
        )
        if not hmac.compare_digest(checksum, digest(raw)):
            raise Rejected()
        with self.db:
            if (
                self.db.execute(
                    "DELETE FROM invite WHERE hash=? AND expire>?",
                    (digest(pin.encode()), now()),
                ).rowcount
                != 1
            ):
                raise Rejected(403, "绑定码无效或已过期。")
            if self.db.execute(
                "SELECT 1 FROM devices WHERE id=?", (proof[0],)
            ).fetchone():
                raise Rejected(409, "已有此设备记录，请联系管理员恢复。")
            self.db.execute(
                "INSERT INTO devices(id,pub,created) VALUES(?,?,?)",
                (proof[0], der, now()),
            )
        return JSONResponse({"ok": True})

    async def http(self, scope, receive, send):
        r = Request(scope, receive)
        if scope["scheme"] != "https":
            raise Rejected(403)
        path = scope["path"]
        method = r.method
        if method not in ("GET", "POST") or not allowed(r.headers, method, self.origin):
            raise Rejected(403)
        if method == "GET":
            if path in self.static:
                mime = "text/css" if path.endswith(".css") else "application/javascript"
                return Response(self.static[path], media_type=mime)
            if path in ("/bind", "/account") or (
                path == "/" and "x-ap-proof" not in r.headers
            ):
                return HTMLResponse(self.page)
        elif path == "/_device/nonce":
            return self.nonce(r)
        elif path == "/_device/enroll":
            return await self.enroll(r)
        if not (
            path == "/"
            or path == "/icon-192.png"
            or path.startswith(("/api/", "/assets/"))
            or path == "/_device/status"
        ):
            raise Rejected(404)
        if "x-ap-proof" not in r.headers:
            raise Rejected()
        if r.headers.get("sec-fetch-site", "same-origin") != "same-origin":
            raise Rejected(403)
        auth, checksum = self.verify(scope, single(r.headers, "x-ap-proof"), method)
        big = path == "/api/uploads" and method == "POST"
        if big and self.uploads.locked():
            raise Rejected(429, "请稍后再上传。")
        if big:
            await self.uploads.acquire()
        try:
            body = await read_body(
                r,
                self.max_upload
                if big
                else (2 * 1024 * 1024 if method == "POST" else 0),
            )
            if not hmac.compare_digest(checksum, digest(body)):
                raise Rejected()
            scope["ap_verified"] = auth
            if not self.active(scope):
                raise Rejected(403)
            with self.db:
                self.db.execute(
                    "UPDATE devices SET seen=? WHERE id=? AND (seen IS NULL OR seen<?)",
                    (now(), auth[0], now() - 120),
                )
            if path == "/_device/status":
                return JSONResponse({"id": auth[0][:16]})
            if path == "/" and method == "GET":
                return HTMLResponse(self.index())
            # Feed the application exactly the bytes whose digest was verified.
            consumed = False

            async def replay():
                nonlocal consumed
                if consumed:
                    return await receive()
                consumed = True
                return {"type": "http.request", "body": body, "more_body": False}

            await self.app(scope, replay, send)
        finally:
            if big:
                self.uploads.release()

    async def socket(self, scope, receive, send):
        ws = WebSocket(scope, receive, send)
        if (
            scope["scheme"] != "wss"
            or not allowed(ws.headers, "WS", self.origin)
            or not scope["path"].startswith("/api/live/")
        ):
            return await ws.close(code=1008)
        # The browser's WebSocket constructor can't attach authentication headers.
        # Do not enter the app or emit any preview before verifying the first frame.
        await ws.accept()
        try:
            async with asyncio.timeout(10):
                first = await ws.receive_text()
            auth, checksum = self.verify(scope, first, "WS")
            if checksum != digest(b""):
                raise Rejected()
            scope["ap_verified"] = auth
            if not self.active(scope):
                raise Rejected()
        except WebSocketDisconnect:
            return
        except StaleNonce:
            return await ws.close(code=4001)
        except (
            Rejected,
            InvalidSignature,
            ValueError,
            KeyError,
            TypeError,
            TimeoutError,
            UnsupportedAlgorithm,
        ):
            return await ws.close(code=1008)
        connected = False

        async def listen():
            nonlocal connected
            if connected:
                return await receive()
            connected = True
            return {"type": "websocket.connect"}

        async def relay(event):
            if event["type"] != "websocket.accept":
                await send(event)

        task = asyncio.create_task(self.app(scope, listen, relay))
        try:
            while not task.done():
                await asyncio.wait([task], timeout=5)
                if not task.done() and not self.active(scope):
                    task.cancel()
                    await ws.close(code=1008)
                    return
            await task
        finally:
            if not task.done():
                task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    async def __call__(self, scope, receive, send):
        if scope["type"] == "lifespan":
            try:
                return await self.app(scope, receive, send)
            finally:
                self.db.close()
        if scope["type"] == "websocket":
            return await self.socket(scope, receive, send)

        async def safe_send(event):
            if event["type"] == "http.response.start":
                h = MutableHeaders(scope=event)
                h["Cross-Origin-Resource-Policy"] = "same-origin"
                h["X-Content-Type-Options"] = "nosniff"
                h["X-Frame-Options"] = "DENY"
                h["Referrer-Policy"] = "no-referrer"
                h["Cache-Control"] = "no-store"
                h["Content-Security-Policy"] = (
                    "default-src 'self'; script-src 'self'; connect-src 'self' wss://"
                    + urlsplit(self.origin).netloc
                    + "; worker-src 'self'; img-src 'self' blob: data:; style-src 'self' 'unsafe-inline'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
                )
                if "set-cookie" in h:
                    del h["set-cookie"]
            await send(event)

        try:
            response = await self.http(scope, receive, safe_send)
        except ClientDisconnect:
            return
        except StaleNonce:
            response = JSONResponse(
                {"detail": "随机数已失效。"}, 401, headers={"X-AP-Nonce": "stale"}
            )
        except Rejected as err:
            response = JSONResponse({"detail": err.message}, err.code)
        except (
            InvalidSignature,
            UnsupportedAlgorithm,
            ValueError,
            TypeError,
            KeyError,
            TimeoutError,
            RecursionError,
        ):
            if "ap_verified" in scope:
                raise
            response = JSONResponse({"detail": "签名验证失败，请刷新后重试。"}, 401)
        if response is not None:
            await response(scope, receive, safe_send)
