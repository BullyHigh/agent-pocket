"""Browser proof checks use temporary state and in-memory signing keys."""

import base64
import json
from contextlib import asynccontextmanager, closing
from uuid import uuid4

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

import bridge
from browser_auth.store import connect, digest, invite, manage
from server import ROOT, Settings, create_app

ORIGIN = "https://pocket.test"
HEADERS = {"Origin": ORIGIN}


def nonces(client):
    response = client.post(
        "/_device/nonce", headers={**HEADERS, "X-Agent-Pocket": "batch"}
    )
    assert response.status_code == 200
    return response.json()["nonces"]


class Browser:
    def __init__(self, client):
        self.client = client
        self.key = ec.generate_private_key(ec.SECP256R1())
        self.public = self.key.public_key().public_bytes(
            serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
        )
        self.kid = digest(self.public)
        self.pool = []

    def proof(self, method, path, body=b""):
        if not self.pool:
            self.pool = nonces(self.client)
        nonce = self.pool.pop()
        checksum = digest(body)
        fields = ["AP1", ORIGIN, method, path, "", "", "", checksum, self.kid, nonce]
        data = json.dumps(fields, separators=(",", ":")).encode()
        signature = self.key.sign(data, ec.ECDSA(hashes.SHA256()))
        r, s = decode_dss_signature(signature)
        raw = r.to_bytes(32, "big") + s.to_bytes(32, "big")
        return ".".join((self.kid, nonce, checksum, base64.b64encode(raw).decode()))

    def enroll(self, code):
        body = json.dumps(
            {"code": code, "publicKey": base64.b64encode(self.public).decode()}
        ).encode()
        path = "/_device/enroll"
        return self.client.post(
            path,
            content=body,
            headers={**HEADERS, "X-AP-Proof": self.proof("POST", path, body)},
        )

    def config(self):
        path = "/api/config"
        return self.client.get(path, headers={"X-AP-Proof": self.proof("GET", path)})


@pytest.fixture
def site(tmp_path):
    directory = tmp_path / "auth"
    cfg = Settings(ORIGIN, {"web": ROOT}, browser_auth=directory)
    with (
        closing(connect(directory)) as admin,
        TestClient(create_app(cfg), base_url=ORIGIN) as client,
    ):
        yield client, admin


def test_browser_separate_origin_and_state(tmp_path):
    for settings in ({"team": "example"}, {"serve_login": "tester"}):
        with pytest.raises(ValueError):
            Settings(ORIGIN, {"web": ROOT}, browser_auth=tmp_path, **settings)
    with pytest.raises(ValueError):
        Settings("http://pocket.test", {"web": ROOT}, browser_auth=tmp_path)
    with pytest.raises(ValueError):
        Settings(ORIGIN, {"web": ROOT}, browser_auth=ROOT / "dist")
    tmp_path.chmod(0o755)
    with pytest.raises(PermissionError):
        connect(tmp_path)


def test_enrollment_access_and_recovery(site):
    client, admin = site
    browser = Browser(client)
    assert client.get("/api/config").status_code == 401
    assert client.post("/api/send", headers=HEADERS).status_code == 401
    assert (
        client.post(
            "/_device/nonce",
            headers={"Origin": "https://other.test", "X-Agent-Pocket": "batch"},
        ).status_code
        == 403
    )
    assert client.get("/bind").status_code == 200
    assert browser.config().status_code == 403
    old = invite(admin)
    manage(admin, "cancel")
    assert browser.enroll(old).status_code == 403
    code = invite(admin)
    assert browser.enroll(code).status_code == 200
    assert Browser(client).enroll(code).status_code == 403
    result = browser.config()
    assert result.json()["writable"] is False
    assert "set-cookie" not in result.headers
    reference = browser.kid[:16]
    manage(admin, "disable", reference)
    assert browser.config().status_code == 403
    manage(admin, "enable", reference)
    assert browser.config().status_code == 200
    manage(admin, "revoke", reference)
    assert browser.config().status_code == 403


def test_proof_covers_target_headers_body_and_uses_nonce_once(site):
    client, admin = site
    b = Browser(client)
    assert b.enroll(invite(admin)).status_code == 200
    tokens = nonces(client)
    assert len(set(tokens)) == len(tokens) > 1
    path = "/api/config"
    headers = {"X-AP-Proof": b.proof("GET", path)}
    assert client.get(path + "?changed", headers=headers).status_code == 401
    assert (
        client.get(path, headers={**headers, "X-Page-Append": "1"}).status_code == 401
    )
    assert client.get(path, headers=headers).status_code == 200
    replay = client.get(path, headers=headers)
    assert replay.status_code == 401
    assert replay.headers["X-AP-Nonce"] == "stale"
    path = "/_device/status"
    signed = {**HEADERS, "X-AP-Proof": b.proof("POST", path, b"first")}
    assert client.post(path, content=b"changed", headers=signed).status_code == 401
    assert client.post(path, content=b"first", headers=signed).status_code == 401


def test_socket_proof_before_thread_lookup(site, monkeypatch):
    client, admin = site
    b = Browser(client)
    assert b.enroll(invite(admin)).status_code == 200
    calls = []

    @asynccontextmanager
    async def fake_connect():
        calls.append("opened")
        yield None

    async def inspect(*args, **kwargs):
        return {}

    monkeypatch.setattr(bridge, "connect", fake_connect)
    monkeypatch.setattr(bridge, "inspect_thread", inspect)
    path = f"/api/live/{uuid4()}?delta=1&since=initial"
    url = "wss://pocket.test" + path
    with client.websocket_connect(url, headers=HEADERS) as ws:
        ws.send_text(b.proof("WS", path + "-different"))
        with pytest.raises(WebSocketDisconnect):
            ws.receive_json()
    assert not calls
    with client.websocket_connect(url, headers=HEADERS) as ws:
        ws.send_text(b.proof("WS", path))
        assert ws.receive_json() is None
    assert calls == ["opened"]
