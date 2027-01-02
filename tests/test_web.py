"""Isolated local socket for the write path. Never starts a real Codex turn."""

import json
import os
import threading
import time
from urllib.parse import quote, unquote
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from websockets.sync.server import unix_serve

import attachments
import bridge
import file_access
import kimi_session
import live_cli
import permissions
import projects
import rollout
import server
import side_chat
from server import ROOT, Settings, create_app

ORIGIN = "http://127.0.0.1:8787"
ID = str(uuid4())
HEADERS = {"origin": ORIGIN}


def client(write=True, *, project_root=ROOT, **kwargs):
    cfg = Settings(ORIGIN, {"web": project_root}, write=write, **kwargs)
    return TestClient(create_app(cfg), base_url=cfg.origin, client=("127.0.0.1", 11211))


@pytest.fixture
def fake(tmp_path, monkeypatch):
    monkeypatch.delenv("AGENT_POCKET_NETWORK_SOCKET", raising=False)
    monkeypatch.delenv("AGENT_POCKET_ALL_FILES", raising=False)
    monkeypatch.setattr(file_access, "STORE", tmp_path / "store")
    monkeypatch.setattr(permissions, "STORE", tmp_path / "permissions")
    monkeypatch.setattr(server, "STREAMS", tmp_path / "streams")
    monkeypatch.setattr(rollout, "SESSIONS", tmp_path / "sessions")
    socket = tmp_path / "test.sock"
    monkeypatch.setattr(bridge, "SOCKET", socket)
    state = {
        "calls": [],
        "busy": False,
        "approval": "never",
        "cwd": str(ROOT),
        "sandbox": "workspaceWrite",
    }
    finish = threading.Event()

    def handle(ws):
        experimental = False
        for raw in ws:
            req = json.loads(raw)
            if "method" not in req:
                state["responses"].append((req["id"], req["result"]))
                if len(state["responses"]) == len(state["prompts"]):
                    state["busy"] = False
                    ws.send(
                        json.dumps(
                            {
                                "method": "turn/completed",
                                "params": {
                                    "threadId": ID,
                                    "turn": {"id": "turn"},
                                },
                            }
                        )
                    )
                continue
            method = req["method"]
            params = req.get("params", {})
            state["calls"].append(method)
            thread = {
                "id": ID,
                "name": "测试会话",
                "path": state.get("path"),
                "projectId": params.get("projectId"),
                "modelProvider": state.get("provider", "openai"),
                "cwd": state["cwd"],
                "createdAt": 100,
                "recencyAt": state.get("recency", 120),
                "updatedAt": state.get("updated", 123),
                "status": {"type": "active" if state["busy"] else "idle"},
            }
            if state.get("unloaded"):
                thread["status"] = {"type": "notLoaded"}
            if state.get("failure") and not state["busy"]:
                thread.update(status={"type": "systemError"}, canAcceptDirectInput=True)
            if state.get("prompts") and state["busy"]:
                thread["status"]["activeFlags"] = ["waitingOnApproval"]
            result = {}
            if method == "initialize":
                experimental = params["capabilities"]["experimentalApi"]
            if method in ("project/create", "project/list") or (
                method == "thread/start" and "projectId" in params
            ):
                assert experimental
            if method == "initialized":
                continue
            if method == "model/list":
                result = {
                    "data": [
                        {
                            "model": "test-model",
                            "displayName": "Test model",
                            "defaultReasoningEffort": "low",
                            "supportedReasoningEfforts": [{"reasoningEffort": "low"}],
                        }
                    ]
                }
            if method == "project/list":
                result = {"data": state.get("projects", [])}
            if method == "project/delete":
                assert experimental
                if state.get("reject_delete"):
                    ws.send(json.dumps({"id": req["id"], "error": {"code": -32600}}))
                    continue
                state["projects"] = [
                    p for p in state["projects"] if p["id"] != params["projectId"]
                ]
            if method == "project/create":
                project = dict(params, id=str(uuid4()))
                state.setdefault("projects", []).append(project)
                result = {"project": project}
            if method == "thread/start":
                state["start_params"] = params
            if method == "thread/fork":
                state["fork"] = params
                result = {
                    "thread": dict(thread, id="side", forkedFromId=ID, ephemeral=True),
                    "model": "side-model",
                    "reasoningEffort": "high",
                    "cwd": state["cwd"],
                    "modelProvider": thread["modelProvider"],
                    "approvalPolicy": params["approvalPolicy"],
                    "sandbox": {"type": "readOnly"},
                }
            if method == "thread/inject_items":
                state["boundary"] = params
            if method == "turn/start" and params["threadId"] == "side":
                state.setdefault("side_inputs", []).append(params["input"])
                state.setdefault("side_turns", []).append(params)
                for source in (ID, "side"):
                    ws.send(
                        json.dumps(
                            {
                                "method": "item/agentMessage/delta",
                                "params": {
                                    "threadId": source,
                                    "turnId": "answer",
                                    "itemId": "a",
                                    "delta": source,
                                },
                            }
                        )
                    )
                ws.send(
                    json.dumps({"id": req["id"], "result": {"turn": {"id": "answer"}}})
                )
                if not state.get("hold_side"):
                    ws.send(
                        json.dumps(
                            {
                                "method": "turn/completed",
                                "params": {
                                    "threadId": "side",
                                    "turn": {"id": "answer", "status": "completed"},
                                },
                            }
                        )
                    )
                continue
            if method == "turn/interrupt" and params["threadId"] == "side":
                state["side_stop"] = params
                if "interrupted" in state:
                    state["interrupted"].set()
                ws.send(json.dumps({"id": req["id"], "result": {}}))
                continue
            if method in ("thread/resume", "thread/start"):
                result = {
                    "thread": thread,
                    "approvalPolicy": params.get("approvalPolicy", state["approval"]),
                    "approvalsReviewer": state.get(
                        "reviewer", params.get("approvalsReviewer")
                    ),
                    "cwd": params.get("cwd", state.get("resume_cwd", state["cwd"])),
                    "model": params.get("model", bridge.MODEL),
                    "sandbox": {"type": state["sandbox"]},
                }
            if method == "thread/backgroundTerminals/list":
                tid = params["threadId"]
                result = {
                    "data": state.get("terminals", [])
                    if tid == ID
                    else state.get("child_terminals", {}).get(tid, [])
                }
            if method == "thread/list" and "parentThreadId" in params:
                parent = params["parentThreadId"]
                result = {
                    "data": state.get("children", [])
                    if parent == ID
                    else state.get("descendants", {}).get(parent, [])
                }
            elif method == "thread/list":
                state["listing"] = params
                if "includedThreadIds" in params:
                    result = {"data": [thread] if state.get("listed", True) else []}
                else:
                    result = {"data": [thread, dict(thread, id="other", cwd="/other")]}
                if state.get("receipt"):
                    result["readStates"] = {ID: state["receipt"]}
            if method == "thread/search":
                state["search"] = params
                result = {
                    "data": [
                        {
                            "thread": dict(thread, cwd="/other", id="other"),
                            "snippet": "不能显示",
                        },
                        {"thread": thread, "snippet": "命中正文"},
                    ],
                    "nextCursor": "following",
                }
            if method == "thread/readState/update":
                state["mark"] = params
                state["receipt"] = {"revision": "read", "firstUnread": None}
                result = {"readState": state["receipt"]}
            if method == "thread/read":
                result = {
                    "readState": state.get("receipt"),
                    "thread": state["child"]
                    if params["threadId"] == "child"
                    else state.get("by_id", {}).get(params["threadId"], thread),
                }
            if method in ("thread/items/list", "thread/items/read"):
                result = {
                    "data": state.get(
                        "items",
                        [
                            {
                                "turnId": "turn",
                                "item": {
                                    "type": "agentMessage",
                                    "id": "m",
                                    "text": "hello",
                                },
                            },
                            {
                                "turnId": "turn",
                                "item": {
                                    "type": "reasoning",
                                    "id": "x",
                                    "text": "private",
                                },
                            },
                        ],
                    )
                }
            if method == "account/rateLimitResetCredit/consume":
                state["reset_params"] = params
                result = {"outcome": state["reset_outcome"], "accountId": "private"}
            if method == "account/rateLimits/read":
                state["usage_params"] = params
                result = {
                    "accountId": "private",
                    "rateLimits": {
                        "primary": {
                            "usedPercent": 24,
                            "windowDurationMins": 300,
                            "resetsAt": 123,
                        }
                    },
                    "rateLimitsByLimitId": None,
                    "rateLimitResetCredits": state.get("credits"),
                }
            if method == "thread/queue/list":
                if state.get("queue_unavailable"):
                    ws.send(json.dumps({"id": req["id"], "error": {"code": -32602}}))
                    continue
                queue = state.get("queue", [])
                start = int(params.get("cursor") or 0)
                end = start + 2
                result = {
                    "data": queue[start:end],
                    "nextCursor": str(end) if end < len(queue) else None,
                }
            if method == "thread/queue/reorder":
                assert params["threadId"] == ID
                if state.get("reject"):
                    ws.send(json.dumps({"id": req["id"], "error": {"code": -32600}}))
                    continue
                by_id = {q["id"]: q for q in state["queue"]}
                order = params["queuedSubmissionIds"]
                assert sorted(order) == sorted(by_id)
                state["queue"] = [by_id[k] for k in order]
            if method == "thread/queue/add":
                params["id"] = str(uuid4())
                state.setdefault("queue", []).append(params)
                result = {"queuedSubmission": params}
            if method in ("thread/queue/update", "thread/queue/delete"):
                entry = next(
                    q for q in state["queue"] if q["id"] == params["queuedSubmissionId"]
                )
                if method == "thread/queue/update":
                    entry["input"] = params["input"]
                    result = {"queuedSubmission": entry}
                else:
                    state["queue"].remove(entry)
                    result = {"deleted": not state.get("consumed")}
            if method == "turn/steer":
                state["steer"] = params
                if state.get("reject"):
                    ws.send(json.dumps({"id": req["id"], "error": {"code": -32602}}))
                    continue
                result = {"turnId": params["expectedTurnId"]}
            if method == "thread/turns/list":
                failure = state.get("failure") if not state["busy"] else None
                result = {
                    "data": [
                        {
                            "id": state.get("turn", "turn"),
                            "status": "inProgress"
                            if state["busy"]
                            else "failed"
                            if failure
                            else "completed",
                            "error": failure,
                            "startedAt": 1700000000,
                        }
                    ]
                }
            if method == "thread/compact/start":
                state["compact_params"] = params
                # Early and unrelated notifications must not complete the request.
                for name, data in [
                    ("turn/completed", {"turn": {"id": "turn", "status": "failed"}}),
                    ("thread/compacted", {"threadId": "other", "turnId": "other"}),
                    (
                        "item/started",
                        {"turnId": "compact", "item": {"type": "contextCompaction"}},
                    ),
                    (
                        "turn/completed",
                        {
                            "turn": {
                                "id": "compact",
                                "status": state.get("compact_status", "completed"),
                            }
                        },
                    ),
                ]:
                    ws.send(
                        json.dumps({"method": name, "params": {"threadId": ID, **data}})
                    )
            if method == "turn/start":
                state["turn_params"] = params
                if state.get("start_error"):
                    ws.send(
                        json.dumps({"id": req["id"], "error": state["start_error"]})
                    )
                    continue
                state["busy"] = True
                result = {"turn": {"id": "turn"}}
                # Events may arrive even before the reply to turn/start.
                for turn, text in [
                    ("other", "ignored"),
                    ("turn", "he"),
                    ("turn", "llo"),
                ]:
                    ws.send(
                        json.dumps(
                            {
                                "method": "item/agentMessage/delta",
                                "params": {
                                    "threadId": ID,
                                    "turnId": turn,
                                    "itemId": "m",
                                    "delta": text,
                                },
                            }
                        )
                    )
            if method == "turn/interrupt":
                assert params == {"threadId": ID, "turnId": "turn"}
                state["busy"] = False
                finish.set()
            if (
                method in ("turn/start", "thread/resume")
                and state["busy"]
                and state.get("prompts")
            ):
                # Replays and early requests arrive before the original call returns.
                for prompt in state["prompts"]:
                    ws.send(json.dumps(prompt))
                ws.send(json.dumps({"id": req["id"], "result": result}))
                continue
            ws.send(json.dumps({"id": req["id"], "result": result}))
            if method == "turn/start":
                finish.wait(5)
                ws.send(
                    json.dumps(
                        {
                            "method": "turn/completed",
                            "params": {"threadId": ID, "turn": {"id": "turn"}},
                        }
                    )
                )

    with unix_serve(handle, str(socket)) as sock:
        thread = threading.Thread(target=sock.serve_forever, daemon=True)
        thread.start()
        yield state
        finish.set()
        sock.shutdown()
        thread.join(2)


def payload(**kw):
    return dict(project="web", text="第一行\n第二行", request=str(uuid4()), **kw)


def test_scope_and_history(fake):
    with client() as c:
        assert len(c.get("/api/threads").json()["threads"]) == 1
        r = c.get("/api/threads/" + ID)
        assert r.json()["items"] == [
            {"id": "turn/m", "role": "assistant", "text": "hello"}
        ]
        assert r.headers["cache-control"] == "no-store"
        fake["cwd"] = "/other"
        assert c.get("/api/threads/" + ID).status_code == 404
        assert "thread/resume" not in fake["calls"]


def test_all_chats_uses_current_account_for_lists_and_direct_access(fake, tmp_path):
    url = "/api/threads/" + ID
    fake["projects"] = [{"id": "p", "name": "web", "roots": [{"path": str(ROOT)}]}]
    with client(all_chats=True) as c:
        assert c.get("/api/config").json()["projects"] == ["web"]
        rows = c.get(
            "/api/threads", params={"search": "测试", "cursor": "next"}
        ).json()["threads"]
        assert "cwd" not in fake["listing"]
        assert fake["listing"]["searchTerm"] == "测试"
        assert fake["listing"]["cursor"] == "next"
        assert [t["project"] for t in rows] == ["web", "other"]
        assert fake["listing"]["currentAccountOnly"]
        filtered = c.get("/api/threads", params={"project": "web"}).json()
        assert filtered["threads"] == rows[:1]

        # A matching basename does not grant the configured project's rights.
        fake["cwd"] = str(tmp_path / "web")
        page = c.get(url).json()
        assert not page["thread"]["configuredProject"]
        assert page["thread"]["queue"]["count"] == 0
        assert page["items"][0]["text"] == "hello"
        assert fake["listing"]["includedThreadIds"] == [ID]
        assert fake["listing"]["currentAccountOnly"]
        fake["listed"] = False
        assert c.get(url).status_code == 404
        fake["cwd"] = str(ROOT)
        assert c.get(url).status_code == 404
        for route, data in [
            ("send", payload(id=ID)),
            ("send", payload(id=ID, mode="steer", turn="turn")),
            ("stop", {"id": ID, "turn": "turn"}),
            ("queue", {"id": ID, "action": "cancel", "item": "q", "version": "v"}),
        ]:
            assert (
                c.post("/api/" + route, json=data, headers=HEADERS).status_code == 404
            )
        assert "thread/resume" not in fake["calls"]
        assert (
            c.post(
                f"/api/uploads?thread={ID}&project=web&name=x",
                headers=HEADERS,
                content=b"x",
            ).status_code
            == 404
        )


def test_all_chats_continue_in_original_directory(fake, tmp_path):
    fake.update(cwd=str(tmp_path), sandbox="readOnly")
    url = "/api/threads/" + ID
    with client(all_chats=True) as c:

        def send(**kw):
            data = dict(payload(id=ID, **kw), project=tmp_path.name)
            return c.post("/api/send", headers=HEADERS, json=data)

        assert send().json()["sandbox"] == "readOnly"
        with c.websocket_connect(
            "ws://127.0.0.1:8787/api/live/" + ID, headers=HEADERS
        ) as ws:
            assert ws.receive_json()["text"] in ("he", "hello")
        assert send(mode="steer", turn="turn").status_code == 200
        uploaded = c.post(
            "/api/uploads",
            params={"thread": ID, "project": "web", "name": "test.txt"},
            headers=HEADERS,
            content=b"test",
        ).json()
        assert (
            send(mode="queue", turn="turn", attachments=[uploaded["id"]]).status_code
            == 200
        )
        content = fake["queue"][0]["input"]
        assert str(file_access.upload_dir(tmp_path)) in content[0]["text"]
        (entry,) = c.get(url).json()["thread"]["queue"]["items"]
        assert entry["files"] == ["test.txt"]
        cancel = {
            "id": ID,
            "action": "cancel",
            "item": entry["id"],
            "version": entry["version"],
        }
        assert c.post("/api/queue", json=cancel, headers=HEADERS).status_code == 200
        assert (
            c.post(
                "/api/stop", json={"id": ID, "turn": "turn"}, headers=HEADERS
            ).status_code
            == 200
        )
        fake["items"] = [
            {
                "turnId": "turn",
                "item": {"id": "u", "type": "userMessage", "content": content},
            }
        ]
        assert c.get(url + "/media?item=turn/u&index=0").content == b"test"
        assert (
            c.post(
                "/api/send",
                json=dict(payload(), project=tmp_path.name),
                headers=HEADERS,
            ).status_code
            == 403
        )


def test_renamed_thread_reconciles_only_the_same_directory(fake, tmp_path):
    current = tmp_path / "current"
    current.mkdir()
    old = tmp_path / "old"
    old.symlink_to(current, target_is_directory=True)
    fake.update(cwd=str(current), resume_cwd=str(tmp_path))
    with client(all_chats=True) as c:

        def send():
            return c.post("/api/send", headers=HEADERS, json=payload(id=ID))

        assert send().status_code == 409
        assert "turn/start" not in fake["calls"]
        fake["resume_cwd"] = str(old)
        assert send().is_success
        assert fake["calls"].count("turn/start") == 1
        c.post("/api/stop", json={"id": ID, "turn": "turn"}, headers=HEADERS)


def test_all_chats_alone_does_not_grant_unregistered_file_access(fake, tmp_path):
    fake["cwd"] = str(tmp_path)
    (tmp_path / "report.txt").write_text("local file")
    fake["items"] = [
        {
            "turnId": "t",
            "item": {"type": "agentMessage", "id": "a", "text": "[报告](report.txt)"},
        },
        {
            "turnId": "t",
            "item": {
                "type": "userMessage",
                "id": "u",
                "content": [
                    {"type": "image", "url": "data:image/png;base64,iVBORw0KGgo="},
                ],
            },
        },
    ]
    url = "/api/threads/" + ID
    with client(all_chats=True) as c:
        user, answer = c.get(url).json()["items"]
        assert user["attachments"][0]["image"]
        assert "attachments" not in answer
        assert answer["attachmentLinks"] == {"report.txt": None}
        assert c.get(url + "/media?item=t/u&index=0").content == b"\x89PNG\r\n\x1a\n"
        assert c.get(url + "/media?item=t/a&index=0").status_code == 404


def test_native_search_and_receipts(fake):
    fake["receipt"] = {"revision": "new", "firstUnread": {"type": "threadStart"}}
    with client(all_chats=True) as c:
        query = {"search": "正文", "fullText": "true", "project": "web", "cursor": "p"}
        page = c.get("/api/threads", params=query).json()
        assert [t["snippet"] for t in page["threads"]] == ["命中正文"]
        assert page["next"] == "following"
        assert fake["search"]["currentAccountOnly"] and fake["search"]["cursor"] == "p"
        assert fake["search"]["searchTerm"] == "正文"
        assert page["threads"][0]["unreadRevision"] == "new"
        assert c.get("/api/threads/" + ID).json()["thread"]["unreadRevision"] == "new"

        def mark(revision):
            return c.post(
                "/api/read-state",
                headers=HEADERS,
                json={"id": ID, "revision": revision},
            )

        assert not mark("stale").json()["marked"]
        assert "thread/readState/update" not in fake["calls"]
        assert mark("new").json()["marked"]
        assert fake["mark"] == {
            "threadId": ID,
            "operation": {"type": "read"},
            "expectedRevision": "new",
        }
        assert "unreadRevision" not in c.get("/api/threads/" + ID).json()["thread"]
        fake["listed"] = False
        assert c.get("/api/threads", params=query).json()["threads"] == []
        assert mark("new").status_code == 404
    with client(write=False) as c:
        assert mark("new").status_code == 403


def test_list_uses_conversation_time(fake):
    with client() as c:

        def listed_time():
            page = c.get("/api/threads").json()
            assert fake["listing"]["sortKey"] == "recency_at"
            return page["threads"][0]["updated"]

        assert listed_time() == 120
        fake["updated"] = 180
        assert c.get("/api/threads/" + ID).json()["thread"]["updated"] == 120
        assert listed_time() == 120
        fake["recency"] = 200
        assert listed_time() == 200
        fake["recency"] = None
        assert listed_time() == 100


def test_page_delta_and_revalidation(fake):
    def message(key, text):
        return {
            "turnId": "turn",
            "item": {"id": key, "type": "agentMessage", "text": text},
        }

    url = "/api/threads/" + ID
    with client() as c:
        fake["items"] = [message("b", "partial"), message("a", "unchanged")]
        initial = c.get(url).json()
        assert initial["thread"]["turnStartedAt"] is None
        version = initial["version"]
        headers = {"x-page-version": version}
        same = c.get(url, headers=headers)
        assert same.status_code == 204 and same.content == b""
        assert same.headers["cache-control"] == "no-store"
        fake["busy"] = True
        status = c.get(url, headers=headers).json()
        assert status["thread"]["state"] == "active" and status["patch"] == [0, 1]
        assert status["thread"]["turnStartedAt"] == 1700000000
        fake["items"][0]["item"]["text"] += "😀新内容"
        assert (
            c.get(url, headers=headers).json()["patch"][1]["text"] == "partial😀新内容"
        )
        headers["x-page-append"] = "1"
        assert c.get(url, headers=headers).json()["patch"] == [
            0,
            {"index": 1, "append": "😀新内容"},
        ]
        fake["items"] = [
            message("c", "new"),
            message("b", "final"),
            message("a", "unchanged"),
        ]
        delta = c.get(url, headers=headers).json()
        assert delta["base"] == version and "items" not in delta
        assert delta["patch"][0] == 0
        assert [x["text"] for x in delta["patch"][1:]] == ["final", "new"]
        fake["items"].pop()
        shifted = c.get(url, headers={"x-page-version": delta["version"]}).json()
        assert shifted["patch"] == [1, 2]
        assert "items" in c.get(url, headers={"x-page-version": "expired"}).json()
        assert "items" in c.get(url + "?cursor=i:old", headers=headers).json()
        fake["cwd"] = "/other"
        assert c.get(url, headers=headers).status_code == 404


def test_side_chat_while_parent_running(fake):
    fake["busy"] = True
    with (
        client() as c,
        c.websocket_connect(
            "ws://127.0.0.1:8787/api/live/side/" + ID, headers=HEADERS
        ) as ws,
    ):
        assert ws.receive_json()["ready"]
        for question in ("第一问", "追问"):
            ws.send_text("+" + question[:1])
            ws.send_text("=" + question[1:])
            if question == "第一问":
                assert ws.receive_json()["settings"] == {
                    "model": "side-model",
                    "effort": "medium",
                }
            assert ws.receive_json() == {"id": "a", "delta": "side"}
            assert ws.receive_json()["done"]
        assert fake["calls"].count("thread/fork") == 1
        assert fake["fork"]["threadId"] == ID and fake["fork"]["ephemeral"]
        assert fake["fork"]["sandbox"] == "read-only"
        assert fake["boundary"]["threadId"] == "side"
        assert fake["side_turns"][0]["effort"] == "medium"
        assert fake["side_inputs"] == [
            [{"type": "text", "text": "第一问"}],
            [{"type": "text", "text": "追问"}],
        ]
        fake["hold_side"] = True
        ws.send_text("=停止测试")
        assert ws.receive_json()["delta"] == "side"
        ws.send_text("")
        assert ws.receive_json()["done"]
        assert fake["side_stop"] == {"threadId": "side", "turnId": "answer"}
        assert fake["busy"]


def test_side_chat_choice_applies_to_first_turn_and_survives_reconnect(fake):
    fake["busy"] = True
    url = "ws://127.0.0.1:8787/api/live/side/" + ID
    choice = {"model": "test-model", "effort": "low"}
    with client() as c:
        with c.websocket_connect(url, headers=HEADERS) as ws:
            resume = url + "?session=" + ws.receive_json()["session"]
            ws.send_text("@" + json.dumps(choice))
            ws.send_text("+第一")
            ws.send_text("=问")
            assert ws.receive_json()["settings"] == choice
            assert ws.receive_json()["delta"] == "side"
            assert ws.receive_json()["done"]
            assert fake["fork"]["model"] == choice["model"]
            assert fake["side_turns"] == [
                dict(
                    threadId="side",
                    input=[{"type": "text", "text": "第一问"}],
                    **choice,
                )
            ]
            ws.close(code=1006)
        with c.websocket_connect(resume, headers=HEADERS) as ws:
            assert ws.receive_json()["settings"] == choice
            assert fake["busy"]


def test_side_chat_can_correct_unavailable_choice_without_losing_context(fake):
    url = "ws://127.0.0.1:8787/api/live/side/" + ID
    with client() as c, c.websocket_connect(url, headers=HEADERS) as ws:
        assert ws.receive_json()["ready"]
        ws.send_text("=先用默认设置")
        assert ws.receive_json()["settings"]["model"] == "side-model"
        assert ws.receive_json()["delta"] == "side"
        assert ws.receive_json()["done"]
        ws.send_text('@{"model":"test-model","effort":"invalid"}')
        ws.send_text("=无效选项")
        rejected = ws.receive_json()
        assert rejected["done"] and "不可用" in rejected["error"]
        assert len(fake["side_turns"]) == 1
        ws.send_text('@{"model":"test-model","effort":"low"}')
        ws.send_text("=换个模型继续")
        assert ws.receive_json()["settings"] == {"model": "test-model", "effort": "low"}
        assert ws.receive_json()["delta"] == "side"
        assert ws.receive_json()["done"]
        assert fake["calls"].count("thread/fork") == 1
        assert fake["side_turns"][-1]["effort"] == "low"
        assert fake["side_turns"][-1]["model"] == "test-model"


def test_side_chat_recovers_active_and_finished_replies(fake):
    fake["hold_side"] = True
    url = "ws://127.0.0.1:8787/api/live/side/" + ID
    with client() as c:
        with c.websocket_connect(url, headers=HEADERS) as ws:
            resume = url + "?session=" + ws.receive_json()["session"]
            ws.send_text("=第一问")
            settings = ws.receive_json()["settings"]
            assert ws.receive_json()["delta"] == "side"
            ws.close(code=1006)
        with c.websocket_connect(resume, headers=HEADERS) as ws:
            state = ws.receive_json()
            assert state["running"] and state["sequence"] == 1
            assert state["settings"] == settings
            assert state["replies"] == [{"id": "a", "text": "side"}]
            assert "side_stop" not in fake
            ws.send_text("")
            assert ws.receive_json()["done"]
            fake["hold_side"] = False
            ws.send_text("=追问")
            assert ws.receive_json()["delta"] == "side"
            assert ws.receive_json()["done"]
            ws.send_text('@{"model":"test-model","effort":"low"}')
            ws.send_text("+半条")
            ws.close(code=1006)
        with c.websocket_connect(resume, headers=HEADERS) as ws:
            state = ws.receive_json()
            assert not state["running"] and state["sequence"] == 2
            assert state["replies"] == [{"id": "a", "text": "side"}]
            ws.send_text("=最后")
            assert ws.receive_json()["delta"] == "side"
            assert ws.receive_json()["done"]
        assert fake["calls"].count("thread/fork") == 1
        assert [m[0]["text"] for m in fake["side_inputs"]] == ["第一问", "追问", "最后"]
        assert "model" not in fake["side_turns"][-1]


def test_side_chat_rechecks_parent_before_replay(fake):
    url = "ws://127.0.0.1:8787/api/live/side/" + ID
    with client() as c:
        with c.websocket_connect(url, headers=HEADERS) as ws:
            key = ws.receive_json()["session"]
            ws.send_text("=问题")
            while not ws.receive_json().get("done"):
                pass
            ws.close(code=1006)
        wrong = url.replace(ID, str(uuid4()))
        with c.websocket_connect(wrong + "?session=" + key, headers=HEADERS) as ws:
            assert ws.receive_json().get("error")
        fake["cwd"] = "/other"
        with c.websocket_connect(url + "?session=" + key, headers=HEADERS) as ws:
            frame = ws.receive_json()
            assert frame.get("error") and "replies" not in frame


@pytest.mark.parametrize("code", [1000, 1006])
def test_side_chat_close_or_expiry_stops_only_the_fork(fake, monkeypatch, code):
    if code == 1006:
        monkeypatch.setattr(side_chat, "RECONNECT_SECONDS", 0.01)
    stopped = threading.Event()
    fake.update(hold_side=True, busy=True, interrupted=stopped)
    url = "ws://127.0.0.1:8787/api/live/side/" + ID
    with client() as c:
        with c.websocket_connect(url, headers=HEADERS) as ws:
            key = ws.receive_json()["session"]
            ws.send_text("=问题")
            assert ws.receive_json()["settings"]
            assert ws.receive_json()["delta"]
            ws.close(code=code)
            assert stopped.wait(2)
        assert fake["side_stop"] == {"threadId": "side", "turnId": "answer"}
        assert fake["busy"]
        with c.websocket_connect(url + "?session=" + key, headers=HEADERS) as ws:
            assert ws.receive_json().get("error")


def test_side_chat_requires_write_and_parent_access(fake):
    from starlette.websockets import WebSocketDisconnect

    url = "ws://127.0.0.1:8787/api/live/side/" + ID
    with (
        client(write=False) as c,
        pytest.raises(WebSocketDisconnect),
        c.websocket_connect(url, headers=HEADERS),
    ):
        pass
    fake["cwd"] = "/other"
    # The server may reject the parent during the handshake or on first use.
    try:
        with client() as c, c.websocket_connect(url, headers=HEADERS) as ws:
            response = ws.receive_json()
            if response.get("ready"):
                ws.send_text("=问题")
                response = ws.receive_json()
            assert response.get("error")
    except WebSocketDisconnect as exc:
        assert exc.code == 1008
    assert "thread/fork" not in fake["calls"]


@pytest.mark.parametrize(
    "write, display, headers",
    [
        (False, ":99", HEADERS),
        (True, "", HEADERS),
        (True, ":99", {"origin": "https://other.example"}),
    ],
)
def test_desktop_requires_opt_in_write_and_origin(monkeypatch, write, display, headers):
    from starlette.websockets import WebSocketDisconnect

    monkeypatch.setenv("AGENT_POCKET_DESKTOP", display)
    monkeypatch.setattr(
        server.desktop, "viewer", lambda _: pytest.fail("opened desktop")
    )
    with client(write=write) as c:
        assert c.get("/api/config").json()["canDesktop"] is bool(write and display)
        with (
            pytest.raises(WebSocketDisconnect) as denied,
            c.websocket_connect(
                "ws://127.0.0.1:8787/api/live/desktop", headers=headers
            ),
        ):
            pytest.fail("accepted untrusted connection")
        assert denied.value.code == 1008


def test_desktop_relay_and_paste(monkeypatch):
    import socket
    from contextlib import asynccontextmanager

    from starlette.websockets import WebSocketDisconnect

    local, remote = socket.socketpair()
    remote.settimeout(2)
    pasted = []

    @asynccontextmanager
    async def viewer(display):
        assert display == ":42"
        with local:
            local.setblocking(False)
            yield local

    async def paste(display, text):
        pasted.append((display, text))

    monkeypatch.setenv("AGENT_POCKET_DESKTOP", ":42")
    monkeypatch.setattr(server.desktop, "viewer", viewer)
    monkeypatch.setattr(server.desktop, "paste", paste)
    with (
        remote,
        client() as c,
        c.websocket_connect(
            "ws://127.0.0.1:8787/api/live/desktop", headers=HEADERS
        ) as ws,
    ):
        remote.sendall(b"RFB 003.008\n")
        assert ws.receive_bytes() == b"RFB 003.008\n"
        ws.send_bytes(b"\x01")
        assert remote.recv(1) == b"\x01"
        ws.send_text("中文输入")
        assert ws.receive_text() == "typed"
        assert pasted == [(":42", "中文输入")]
        ws.send_text("文" * 501)
        with pytest.raises(WebSocketDisconnect) as denied:
            ws.receive_text()
        assert denied.value.code == 1008
        assert remote.recv(1) == b""


def test_web_stream_rejoins_after_lost_connection(fake, monkeypatch):
    import asyncio

    started = threading.Event()
    finish = threading.Event()

    async def stream(rpc, tid, turn, publish, inbox, **kwargs):
        if not started.is_set():
            started.set()
            raise ConnectionResetError()
        publish({"id": turn + "/reply", "role": "assistant", "text": "正在"})
        await asyncio.to_thread(finish.wait, 4)
        fake["busy"] = False

    monkeypatch.setattr(bridge, "stream", stream)
    with client() as c:
        assert c.post("/api/send", json=payload(), headers=HEADERS).is_success
        assert started.wait(2)
    url = "/api/threads/" + ID
    with client(write=False) as c:
        assert c.get(url).is_success
    with client() as c:
        fake["turn"] = "different"
        assert c.get(url).is_success
        assert "thread/resume" not in fake["calls"]
        fake["turn"] = "turn"
        with c.websocket_connect(
            "ws://127.0.0.1:8787/api/live/" + ID, headers=HEADERS
        ) as ws:
            assert c.get(url).is_success
            assert ws.receive_json()["text"] == "正在"
            finish.set()
            assert ws.receive_json() is None
        assert fake["calls"].count("thread/resume") == 1
        assert fake["calls"].count("turn/start") == 1
        assert not list(server.STREAMS.iterdir())


def test_incremental_preview_reconnect(fake, monkeypatch):
    import asyncio

    done = threading.Event()
    step = threading.Event()
    published = threading.Event()
    initial = {"id": "turn/m", "role": "assistant", "text": "😀你好"}

    async def stream(rpc, tid, turn, publish, inbox, **kwargs):
        publish(initial)
        await asyncio.to_thread(step.wait, 5)
        publish(dict(initial, text="😀你好，世界"))
        published.set()
        await asyncio.to_thread(done.wait, 5)

    monkeypatch.setattr(bridge, "stream", stream)
    url = f"ws://127.0.0.1:8787/api/live/{ID}?delta=1"
    with client() as c:
        assert c.post("/api/send", json=payload(id=ID), headers=HEADERS).is_success
        with c.websocket_connect(url, headers=HEADERS) as ws:
            first = ws.receive_json()
            assert first["item"] == initial
        step.set()
        assert published.wait(3)
        with c.websocket_connect(
            url + "&since=" + first["cursor"], headers=HEADERS
        ) as ws:
            resumed = ws.receive_json()
            assert resumed["base"] == first["cursor"]
            assert resumed["append"] == "，世界" and "item" not in resumed
        with c.websocket_connect(url + "&since=expired", headers=HEADERS) as ws:
            assert ws.receive_json()["item"]["text"] == "😀你好，世界"
            done.set()
            assert ws.receive_json() is None
        with c.websocket_connect(
            url + "&since=" + resumed["cursor"], headers=HEADERS
        ) as ws:
            assert ws.receive_json() is None


def test_private_cli_icon(tmp_path, monkeypatch):
    import server

    path = tmp_path / "codex.png"
    monkeypatch.setattr(server, "CLI_ICON", path)
    with client() as c:
        assert not c.get("/api/config").json()["hasCliIcon"]
        assert c.get("/api/cli-icon").status_code == 404
        path.write_bytes((ROOT / "public/icon-192.png").read_bytes())
        assert c.get("/api/config").json()["hasCliIcon"]
        icon = c.get("/api/cli-icon")
        assert icon.content == path.read_bytes()
        assert icon.headers["content-type"] == "image/png"
        assert icon.headers["cache-control"] == "no-store"
        assert c.get("/api/cli-icon", headers={"host": "other"}).status_code == 403


def test_static_cache_policy(tmp_path, monkeypatch):
    import server

    monkeypatch.setattr(server, "ROOT", tmp_path)
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<html></html>")
    (dist / "assets/index-12345678.js").write_text("var a = 123;" * 1000)
    with client() as c:
        path = "/assets/index-12345678.js"
        r = c.get(path, headers={"accept-encoding": "gzip"})
        assert "immutable" in r.headers["cache-control"]
        assert r.headers["content-encoding"] == "gzip"
        assert c.get(path, headers={"host": "other"}).status_code == 403
        for url in ["/", "/api/config", "/assets/missing-12345678.js"]:
            assert c.get(url).headers["cache-control"] == "no-store"


def test_reply_failure_is_local_to_the_failed_turn(fake):
    fake["failure"] = {
        "codexErrorInfo": "usageLimitExceeded",
        "message": "private provider URL",
        "additionalDetails": "private credentials",
    }
    with client() as c:
        url = "/api/threads/" + ID
        page = c.get(url).json()
        assert page["thread"]["state"] == "failed"
        assert "额度" in page["thread"]["replyError"]
        assert "private" not in str(page)
        # systemError after a failed turn can still accept another user input.
        assert (
            c.post("/api/send", json=payload(id=ID), headers=HEADERS).status_code == 200
        )
        current = c.get(url, headers={"x-page-version": page["version"]}).json()
        assert "replyError" not in current["thread"]
        c.post("/api/stop", json={"id": ID, "turn": "turn"}, headers=HEADERS)


def test_start_rejected_before_first_reply(fake):
    fake["start_error"] = {"code": -32600, "message": "Not logged in: private"}
    with client() as c:
        response = c.post("/api/send", json=payload(), headers=HEADERS)
        assert response.status_code == 502
        assert response.json()["thread"] == ID
        assert "登录" in response.json()["detail"]
        assert "private" not in response.text


def test_connection_failure_checks_once_without_resending(fake, monkeypatch, tmp_path):
    import socket

    path = str(tmp_path / "recovery.sock")
    monkeypatch.setenv("AGENT_POCKET_NETWORK_SOCKET", path)
    fake["start_error"] = {
        "code": -32600,
        "data": {"codexErrorInfo": {"httpConnectionFailed": {"httpStatusCode": None}}},
    }
    with socket.socket(socket.AF_UNIX) as listener, client() as c:
        listener.bind(path)
        listener.listen()
        listener.settimeout(2)
        response = c.post("/api/send", json=payload(id=ID), headers=HEADERS)
        assert response.status_code == 502
        assert "未自动重发" in response.json()["detail"]
        with listener.accept()[0] as helper:
            helper.sendall(b"connecting\n")
            url = "/api/threads/" + ID
            assert c.get(url).json()["thread"]["networkChecking"]
            helper.sendall(b"restored\n")
            # Wait for the async reader to finish. It must send no chat data.
            helper.settimeout(2)
            assert helper.recv(1) == b""
        page = c.get(url).json()["thread"]
        assert "已连接" in page["networkHint"]
        assert not page.get("networkChecking")
        assert fake["calls"].count("turn/start") == 1


@pytest.mark.parametrize(
    "provider,kind",
    [
        ("openai", "usageLimitExceeded"),
        ("openai", {"httpConnectionFailed": {"httpStatusCode": 429}}),
        ("other", "responseStreamConnectionFailed"),
    ],
)
def test_only_live_openai_connection_failures_trigger_checks(
    fake, monkeypatch, provider, kind
):
    from unittest.mock import Mock

    check = Mock()
    monkeypatch.setattr(server.NetworkChecks, "start", check)
    monkeypatch.setenv("AGENT_POCKET_NETWORK_SOCKET", "/unused")
    fake["failure"] = {"codexErrorInfo": "httpConnectionFailed"}
    fake["provider"] = provider
    fake["start_error"] = {"code": -32600, "data": {"codexErrorInfo": kind}}
    with client() as c:
        assert c.get("/api/threads/" + ID).json()["thread"]["state"] == "failed"
        assert (
            c.post("/api/send", json=payload(id=ID), headers=HEADERS).status_code == 502
        )
        check.assert_not_called()


@pytest.mark.parametrize("new", [True, False])
def test_stream_then_interrupt_only_the_original_turn(fake, new):
    with client() as c:
        if not new:
            fake["sandbox"] = "readOnly"
        data = payload() if new else payload(id=ID)

        def send():
            return c.post("/api/send", json=data, headers=HEADERS)

        assert send().json() == {"id": ID, "turn": "turn", "sandbox": fake["sandbox"]}
        assert not {
            "approvalPolicy",
            "approvalsReviewer",
            "sandboxPolicy",
        }.intersection(fake["turn_params"])
        assert fake["turn_params"]["input"][0]["text"] == data["text"]
        assert fake["turn_params"]["clientUserMessageId"] == data["request"]
        if new:
            assert fake["turn_params"]["effort"] == "high"
        else:
            assert (
                "effort" not in fake["turn_params"]
                and "model" not in fake["turn_params"]
            )
        assert send().status_code == 200
        data["text"] = "changed"
        assert send().status_code == 409
        assert fake["calls"].count("turn/start") == 1
        with c.websocket_connect(
            "ws://127.0.0.1:8787/api/live/" + ID, headers=HEADERS
        ) as ws:
            msg = ws.receive_json()
            if msg["text"] == "he":
                msg = ws.receive_json()
            assert msg["text"] == "hello"
        assert fake["busy"]
        for turn, status in (("old", 409), ("turn", 200)):
            assert (
                c.post(
                    "/api/stop", json={"id": ID, "turn": turn}, headers=HEADERS
                ).status_code
                == status
            )
        assert fake["calls"].count("turn/interrupt") == 1


@pytest.mark.parametrize("new", [True, False])
def test_model_selection(fake, new):
    with client() as c:
        assert c.get("/api/models").json()[0]["efforts"] == ["low"]
        data = payload(choice={"model": "test-model", "effort": "high"})
        if not new:
            data["id"] = ID
        assert c.post("/api/send", json=data, headers=HEADERS).status_code == 409
        assert "thread/start" not in fake["calls"] and "turn/start" not in fake["calls"]
        data["request"] = str(uuid4())
        data["choice"]["effort"] = "low"
        assert c.post("/api/send", json=data, headers=HEADERS).status_code == 200
        assert fake["turn_params"]["model"] == "test-model"
        assert fake["turn_params"]["effort"] == "low"
        c.post("/api/stop", json={"id": ID, "turn": "turn"}, headers=HEADERS)


@pytest.mark.parametrize("new", [True, False])
def test_select_permissions(fake, new):
    fake["sandbox"] = "readOnly" if new else "dangerFullAccess"
    data = payload(sandbox="readOnly", approval="manual")
    if not new:
        data["id"] = ID
    with client() as c:
        response = c.post("/api/send", json=data, headers=HEADERS)
        assert response.json()["sandbox"] == "readOnly"
        params = fake["start_params" if new else "turn_params"]
        if new:
            assert params["sandbox"] == "read-only"
        else:
            assert params["sandboxPolicy"] == {"type": "readOnly"}
        assert params["approvalPolicy"] == "on-request"
        assert params["approvalsReviewer"] == "user"
        # Stop first so a busy thread cannot mask a request ID conflict.
        # A retry with a changed reviewer must not reuse the prior result.
        c.post("/api/stop", json={"id": ID, "turn": "turn"}, headers=HEADERS)
        assert (
            c.post(
                "/api/send", json=dict(data, approval="auto"), headers=HEADERS
            ).status_code
            == 409
        )
        assert fake["calls"].count("turn/start") == 1
    with client() as c:
        thread = c.get("/api/threads/" + ID).json()["thread"]
        assert thread["approval"] == "manual"
        assert thread["sandbox"] == "readOnly"


@pytest.mark.parametrize("approval", ["never", "auto"])
def test_change_reviewer_without_changing_sandbox(fake, approval):
    with client() as c:
        data = payload(id=ID, approval=approval)
        assert c.post("/api/send", json=data, headers=HEADERS).status_code == 200
        params = fake["turn_params"]
        assert "sandboxPolicy" not in params
        if approval == "auto":
            assert params["approvalPolicy"] == "on-request"
            assert params["approvalsReviewer"] == "auto_review"
        else:
            assert params["approvalPolicy"] == "never"
            assert "approvalsReviewer" not in params
        c.post("/api/stop", json={"id": ID, "turn": "turn"}, headers=HEADERS)


def test_reject_permission_mismatch_and_followup_changes(fake):
    with client() as c:
        fake["reviewer"] = "auto_review"
        assert (
            c.post(
                "/api/send", json=payload(approval="manual"), headers=HEADERS
            ).status_code
            == 409
        )
        for mode in ("queue", "steer"):
            data = payload(id=ID, turn="turn", mode=mode, sandbox="dangerFullAccess")
            assert c.post("/api/send", json=data, headers=HEADERS).status_code == 400
        assert "turn/start" not in fake["calls"]


def test_approval_and_sandbox(fake):
    with client() as c:
        fake["approval"] = "unknown"
        assert (
            c.post("/api/send", json=payload(id=ID), headers=HEADERS).status_code == 409
        )
        fake.update(approval="never", sandbox="dangerFullAccess")
        assert c.post("/api/send", json=payload(), headers=HEADERS).status_code == 409
        assert "turn/start" not in fake["calls"]
        result = c.post("/api/send", json=payload(id=ID), headers=HEADERS)
        assert result.status_code == 200
        assert result.json()["sandbox"] == "dangerFullAccess"
        assert fake["calls"].count("turn/start") == 1
        c.post("/api/stop", json={"id": ID, "turn": "turn"}, headers=HEADERS)


@pytest.mark.parametrize("desktop", [False, True])
def test_interactive_approvals(fake, desktop):
    import time

    params = {
        "threadId": ID,
        "turnId": "turn",
        "itemId": "one",
        "command": "printf test",
        "availableDecisions": ["accept", "cancel"],
    }
    fake.update(
        approval="on-request",
        busy=desktop,
        responses=[],
        prompts=[
            {
                "id": k,
                "method": "item/commandExecution/requestApproval",
                "params": params,
            }
            for k in (0, "second")
        ],
    )
    url = "/api/approvals/respond"
    target = {"id": ID, "turn": "turn"}
    with client() as c:
        if desktop:
            assert c.get("/api/threads/" + ID).json()["thread"]["state"] == "attention"
            assert "thread/resume" not in fake["calls"]
            assert (
                c.post(
                    "/api/approvals/connect", json=target, headers=HEADERS
                ).status_code
                == 200
            )
        else:
            assert (
                c.post("/api/send", json=payload(id=ID), headers=HEADERS).status_code
                == 200
            )

        def pending():
            return c.get("/api/threads/" + ID).json()["thread"].get("approvals", [])

        for _ in range(50):
            if len(pending()) == 2:
                break
            time.sleep(0.01)
        first, second = pending()
        assert first["command"] == "printf test"
        data = dict(target, token=first["id"], decision="accept")
        assert c.post(url, json=data).status_code == 403
        assert (
            c.post(url, json=dict(data, turn="old"), headers=HEADERS).status_code == 409
        )
        assert (
            c.post(
                url, json=dict(data, decision="acceptForSession"), headers=HEADERS
            ).status_code
            == 400
        )
        assert c.post(url, json=data, headers=HEADERS).status_code == 200
        assert c.post(url, json=data, headers=HEADERS).status_code == 409
        assert pending() == [second]
        data.update(token=second["id"], decision="cancel")
        assert c.post(url, json=data, headers=HEADERS).status_code == 200
        for _ in range(50):
            if not fake["busy"]:
                break
            time.sleep(0.01)
        assert fake["responses"] == [
            (0, {"decision": "accept"}),
            ("second", {"decision": "cancel"}),
        ]
        assert not pending()
    with client(False) as c:
        assert c.post(url, json=data, headers=HEADERS).status_code == 403


def test_access_scope():
    with client(False) as c:
        assert c.post("/api/send", json=payload(), headers=HEADERS).status_code == 403
        for h in (
            {"host": "other"},
            {"x-forwarded-for": "127.0.0.1"},
            {"origin": "https://other.invalid"},
        ):
            assert c.get("/api/config", headers=h).status_code == 403
    with client() as c:
        assert c.post("/api/send", json=payload()).status_code == 403
    cfg = Settings(
        "https://test.example",
        {"web": ROOT},
        team="test",
        email="me@example.org",
        audience="example",
    )
    with TestClient(create_app(cfg), base_url=cfg.origin) as c:
        assert (
            c.get(
                "/api/config", headers={"cf-access-authenticated-user-email": cfg.email}
            ).status_code
            == 403
        )


def test_access_checks_signed_identity(monkeypatch):
    import time
    from types import SimpleNamespace

    import jwt
    from cryptography.hazmat.primitives.asymmetric import rsa

    cfg = Settings(
        "https://test.example",
        {"web": ROOT},
        team="test",
        email="me@example.org",
        audience="demo",
    )
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    monkeypatch.setattr(
        cfg.keys,
        "get_signing_key_from_jwt",
        lambda _: SimpleNamespace(key=key.public_key()),
    )
    with TestClient(create_app(cfg), base_url=cfg.origin) as c:
        for changes, expected in (
            ({}, 200),
            ({"email": "other@example.org"}, 403),
            ({"exp": 1}, 403),
            ({"aud": "another"}, 403),
            ({"iss": "not-our-team"}, 403),
        ):
            claims = {
                "aud": cfg.audience,
                "iss": cfg.issuer,
                "exp": int(time.time()) + 60,
                "email": cfg.email,
                "sub": "example",
                **changes,
            }
            token = jwt.encode(claims, key, algorithm="RS256")
            r = c.get("/api/config", headers={"cf-access-jwt-assertion": token})
            assert r.status_code == expected


def test_quiet_stream_keeps_running_until_status_changes(monkeypatch):
    import asyncio
    from unittest.mock import AsyncMock

    monkeypatch.setattr(bridge, "STATUS_CHECK_SECONDS", 0.01)
    for end in (
        {"id": "turn", "status": "completed"},
        {"id": "next", "status": "inProgress"},
    ):

        async def check(end):
            rpc = AsyncMock()
            rpc.event.side_effect = asyncio.Event().wait
            rpc.call.side_effect = [
                {"data": [{"id": "turn", "status": "inProgress"}]},
                {"data": [end]},
            ]
            await asyncio.wait_for(bridge.stream(rpc, ID, "turn", lambda _: None), 1)
            assert [c.args[0] for c in rpc.call.await_args_list] == [
                "thread/turns/list"
            ] * 2

        asyncio.run(check(end))


def test_auto_compaction_visible_before_it_reaches_history(fake, monkeypatch):
    import asyncio
    from unittest.mock import AsyncMock

    release = threading.Event()
    original = bridge.stream
    item = {"type": "contextCompaction", "id": "compact"}

    async def stream(rpc, tid, turn, publish, inbox, **kwargs):
        async def events():
            params = {"threadId": tid, "turnId": turn, "item": item}
            yield {"method": "item/started", "params": params}
            await asyncio.to_thread(release.wait, 5)
            yield {"method": "item/completed", "params": params}
            await asyncio.to_thread(done.wait, 5)
            yield {
                "method": "turn/completed",
                "params": {"threadId": tid, "turn": {"id": turn}},
            }

        source = events()
        await original(AsyncMock(event=source.__anext__), tid, turn, publish)

    done = threading.Event()
    monkeypatch.setattr(bridge, "stream", stream)
    with client() as c:
        c.post("/api/send", json=payload(id=ID), headers=HEADERS)
        with c.websocket_connect(
            "ws://127.0.0.1:8787/api/live/" + ID, headers=HEADERS
        ) as ws:
            assert ws.receive_json()["compacting"] is True
            assert c.get("/api/threads/" + ID).json()["thread"]["autoCompacting"]
            release.set()
            assert ws.receive_json()["compacting"] is False
            assert (
                not c.get("/api/threads/" + ID).json()["thread"].get("autoCompacting")
            )
            done.set()


def test_activity_and_progress_stream_only_display_fields():
    import asyncio
    from unittest.mock import AsyncMock

    rpc = AsyncMock()
    command = {
        "type": "commandExecution",
        "id": "cmd",
        "command": "pytest secret",
        "aggregatedOutput": "private",
        "status": "inProgress",
    }

    def event(method, **data):
        return {"method": method, "params": {"threadId": ID, "turnId": "t", **data}}

    rpc.event.side_effect = [
        event("item/started", item=command),
        event("item/completed", item=dict(command, status="failed")),
        event(
            "item/started",
            item={"type": "agentMessage", "id": "a", "phase": "commentary"},
        ),
        event("item/agentMessage/delta", itemId="a", delta="正在复查"),
        event(
            "item/completed",
            item={
                "type": "agentMessage",
                "id": "q",
                "text": "是否继续？",
                "questions": [{"title": "是否继续？", "options": ["继续", "暂停"]}],
            },
        ),
        event("turn/completed", turn={"id": "t"}),
    ]
    seen = []
    asyncio.run(bridge.stream(rpc, ID, "t", seen.append))
    assert [item.get("status") for item in seen[:2]] == ["inProgress", "failed"]
    assert seen[0]["detail"] == "pytest"
    assert "secret" not in str(seen) and "private" not in str(seen)
    assert seen[-1]["questions"] == [
        {"title": "是否继续？", "options": ["继续", "暂停"]}
    ]
    assert seen[-2] == {
        "id": "t/a",
        "role": "assistant",
        "phase": "commentary",
        "text": "正在复查",
    }


def test_progress_uses_item_time_in_history_and_live_streams():
    import asyncio
    from unittest.mock import AsyncMock

    item = {"id": "a", "type": "agentMessage", "text": "检查中", "phase": "commentary"}
    entry = {
        "threadId": ID,
        "turnId": "t",
        "item": item,
        "completedAtMs": 1700000000123,
    }
    events = [
        {"method": "item/completed", "params": entry},
        {
            "method": "turn/completed",
            "params": {"threadId": ID, "turn": {"id": "t", "status": "completed"}},
        },
    ]
    rpc = AsyncMock()
    rpc.call.return_value = {"data": [entry]}
    history = asyncio.run(bridge.history(rpc, ID, ""))
    assert history["items"][0]["completedAtMs"] == entry["completedAtMs"]
    rpc.event.side_effect = events
    live = []
    asyncio.run(bridge.stream(rpc, ID, "t", live.append))
    assert live == history["items"]
    rpc.event.side_effect = events
    send = AsyncMock()
    asyncio.run(bridge.side_reply(rpc, ID, "t", send))
    assert send.await_args.args[0]["phase"] == "commentary"
    assert send.await_args.args[0]["completedAtMs"] == entry["completedAtMs"]


def test_history_pagination_and_legacy_fallback():
    import asyncio
    from unittest.mock import AsyncMock

    first = {
        "id": "a",
        "type": "userMessage",
        "content": [{"type": "text", "text": "代发原文"}],
    }
    last = {"id": "b", "type": "agentMessage", "text": "已收到"}
    rpc = AsyncMock()
    rpc.call.side_effect = [
        {
            "data": [
                {"turnId": "t", "item": last, "completedAtMs": 1700000000000},
                {"turnId": "t", "item": first},
            ],
            "nextCursor": "older",
        },
        {"data": []},
        bridge.RpcError("thread/items/list", -32601),
        {
            "data": [{"id": "t", "items": [first, last], "completedAt": 1700000000}],
            "nextCursor": "past",
        },
        {"data": []},
    ]
    page = asyncio.run(bridge.history(rpc, ID, ""))
    assert [m["text"] for m in page["items"]] == ["代发原文", "已收到"]
    assert page["items"][1]["completedAtMs"] == 1700000000000
    asyncio.run(bridge.history(rpc, ID, page["next"]))
    assert rpc.call.call_args.kwargs["cursor"] == "older"
    legacy = asyncio.run(bridge.history(rpc, ID, ""))
    assert legacy["items"] == page["items"]
    asyncio.run(bridge.history(rpc, ID, legacy["next"]))
    assert rpc.call.call_args.args == ("thread/turns/list",)
    assert rpc.call.call_args.kwargs["cursor"] == "past"


def test_private_serve_proxy(fake, tmp_path):
    from starlette.websockets import WebSocketDisconnect

    host = "agent.test.ts.net"
    origin = "https://" + host
    headers = {
        "host": "localhost",
        "x-forwarded-host": host,
        "x-forwarded-proto": "https",
        "x-forwarded-for": "100.64.0.7",
        "tailscale-user-login": "tester@github",
    }
    cfg = Settings(
        origin,
        {"web": ROOT},
        serve_socket=tmp_path / "web.sock",
        serve_login="tester@github",
        serve_ips=("100.64.0.7", "fd7a:115c:a1e0::7"),
    )
    app = create_app(cfg)
    with TestClient(app, base_url=origin, client=None) as c:
        assert c.get("/api/config", headers=headers).status_code == 200
        assert (
            c.get(
                "/api/threads",
                headers={**headers, "x-forwarded-for": "fd7a:115c:a1e0::7"},
            ).status_code
            == 200
        )
        assert c.get("/api/config").status_code == 403
        for name, value in (
            ("tailscale-user-login", "other@github"),
            ("x-forwarded-host", "other.test.ts.net"),
            ("x-forwarded-proto", "http"),
            ("x-forwarded-for", "100.64.0.8"),
            ("x-forwarded-for", "100.64.0.7, 100.64.0.8"),
            ("tailscale-funnel-request", "?1"),
            ("origin", "https://other.test.ts.net"),
        ):
            denied = {**headers, "origin": origin, name: value}
            assert c.get("/api/threads", headers=denied).status_code == 403
            with (
                pytest.raises(WebSocketDisconnect),
                c.websocket_connect("/api/live/" + ID, headers=denied),
            ):
                pass
        with c.websocket_connect(
            "/api/live/" + ID, headers={**headers, "origin": origin}
        ):
            pass
        assert c.post("/api/send", json=payload(), headers=headers).status_code == 403
    with TestClient(app, base_url=origin, client=("127.0.0.1", 1234)) as c:
        assert c.get("/api/config", headers=headers).status_code == 403
    with pytest.raises(ValueError):
        Settings(origin, {"web": ROOT}, serve_login="tester@github")
    tmp_path.chmod(0o755)
    with pytest.raises(ValueError):
        Settings(
            origin,
            {"web": ROOT},
            serve_socket=tmp_path / "web.sock",
            serve_login="tester@github",
            serve_ips=("100.64.0.7",),
        )


def test_command_only_on_demand_and_scoped(fake):
    fake["items"] = [
        {
            "turnId": "t",
            "item": {
                "type": "commandExecution",
                "id": "c",
                "command": "pytest -q",
                "aggregatedOutput": "passed",
                "exitCode": 0,
                "durationMs": 7,
            },
        },
        {"turnId": "t", "item": {"type": "reasoning", "id": "r", "text": "private"}},
    ]
    url = "/api/threads/" + ID
    with client() as c:
        page = c.get(url)
        assert "passed" not in page.text and "-q" not in page.text
        assert page.json()["items"][0]["hasCommand"]
        url += "/command"
        response = c.get(url, params={"item": "t/c"})
        assert response.json() == {
            "command": "pytest -q",
            "output": "passed",
            "exitCode": 0,
            "durationMs": 7,
        }
        assert response.headers["cache-control"] == "no-store"
        for key in ("other/c", "t/r", "t/unknown"):
            assert c.get(url, params={"item": key}).status_code == 404
        fake["cwd"] = "/not-allowed"
        assert c.get(url, params={"item": "t/c"}).status_code == 404
        assert fake["calls"][-1] == "thread/read"


def test_command_lookup_paginates_in_requested_turn():
    import asyncio
    from unittest.mock import AsyncMock

    rpc = AsyncMock()
    command = {"type": "commandExecution", "id": "c", "command": "sleep 2"}
    rpc.call.side_effect = [
        bridge.RpcError("thread/items/read", -32601),
        {"data": [], "nextCursor": "older"},
        {"data": [{"turnId": "t", "item": command}]},
    ]
    assert asyncio.run(bridge.command(rpc, ID, "t/c"))["command"] == "sleep 2"
    assert rpc.call.call_args.kwargs["cursor"] == "older"
    assert rpc.call.call_args.kwargs["turnId"] == "t"
    rpc.call.side_effect = [
        bridge.RpcError("thread/items/read", -32601),
        bridge.RpcError("thread/items/list", -32601),
        {"data": [{"id": "new"}], "nextCursor": "older"},
        {"data": [{"id": "middle"}, {"id": "t"}]},
        {"data": [{"id": "middle"}], "nextCursor": "target"},
        {"data": [{"id": "t", "items": [command]}]},
    ]
    assert asyncio.run(bridge.command(rpc, ID, "t/c"))["command"] == "sleep 2"
    calls = [
        c.kwargs for c in rpc.call.call_args_list if c.args[0] == "thread/turns/list"
    ]
    assert [c.get("cursor") for c in calls] == [None, "older", "older", "target"]
    assert [c["itemsView"] for c in calls] == ["notLoaded"] * 3 + ["full"]
    assert calls[-1]["limit"] == 1


@pytest.mark.parametrize("mode", ["queue", "steer"])
def test_followup_uses_active_turn_and_preserves_worker(fake, mode):
    with client() as c:

        def send(data):
            return c.post("/api/send", json=data, headers=HEADERS)

        assert send(payload()).status_code == 200
        thread_url = "/api/threads/" + ID
        assert c.get(thread_url).json()["thread"]["sandbox"] == "workspaceWrite"
        more = payload(id=ID, turn="turn", mode=mode)
        assert send(more).status_code == 200
        assert send(more).status_code == 200
        assert fake["calls"].count("turn/start") == 1
        if mode == "queue":
            assert len(fake["queue"]) == 1
            assert c.get(thread_url).json()["thread"]["queue"]["count"] == 1
        else:
            assert fake["steer"]["expectedTurnId"] == "turn"
            assert fake["calls"].count("turn/steer") == 1
        assert send(payload(id=ID, turn="old", mode=mode)).status_code == 409
        assert (
            c.post(
                "/api/stop", json={"id": ID, "turn": "turn"}, headers=HEADERS
            ).status_code
            == 200
        )
        assert send(payload(id=ID, turn="turn", mode=mode)).status_code == 409


def test_followup_unknown_permissions_and_scope(fake):
    fake["busy"] = True
    with client() as c:

        def send():
            return c.post(
                "/api/send",
                json=payload(id=ID, turn="turn", mode="steer"),
                headers=HEADERS,
            )

        assert send().status_code == 200
        fake["cwd"] = "/elsewhere"
        assert send().status_code == 404
        assert fake["calls"].count("turn/steer") == 1


def test_usage_omits_account_identifiers(fake):
    with client(False) as c:
        r = c.get("/api/usage")
        assert r.json() == [
            {"name": "Codex", "used": 24, "minutes": 300, "resets": 123}
        ]
        assert r.headers["cache-control"] == "no-store"
        assert c.get("/api/usage", headers={"host": "other"}).status_code == 403


def test_usage_reset_card_count_survives_partial_details_and_hides_ids(fake):
    url = "/api/usage?credits=true"
    with client(write=False) as c:
        assert "resetCredits" not in c.get(url).json()
        fake["credits"] = {"availableCount": 0, "credits": []}
        assert "resetCredits" not in c.get(url).json()
        fake["credits"] = {"availableCount": 3, "credits": None}
        report = c.get(url).json()
        assert report["resetCredits"] == {"count": 3, "expirations": []}
        fake["credits"]["credits"] = [
            {"id": "sensitive", "status": "available", "expiresAt": 345},
            {"id": "unused", "status": "available", "expiresAt": None},
            {"id": "used", "status": "redeemed", "expiresAt": 123},
        ]
        result = c.get(url)
        assert fake["usage_params"]["excludeResetCreditDetails"] is False
        assert result.json() == {
            "windows": [{"name": "Codex", "used": 24, "minutes": 300, "resets": 123}],
            "resetCredits": {"count": 3, "expirations": [345, None]},
        }
        assert result.headers["cache-control"] == "no-store"
        assert "account/rateLimitResetCredit/consume" not in fake["calls"]


def test_usage_reset_requires_write_origin_and_explicit_confirmation(fake):
    url = "/api/usage/reset"
    data = {"request": str(uuid4()), "confirmed": True}
    with client(False) as c:
        assert c.post(url, json=data, headers=HEADERS).status_code == 403
    with client() as c:
        assert c.post(url, json=data).status_code == 403
        for invalid in (
            {"request": data["request"]},
            dict(data, confirmed=False),
            dict(data, confirmed="true"),
            dict(data, request=""),
        ):
            assert c.post(url, json=invalid, headers=HEADERS).status_code in (400, 422)
        assert "account/rateLimitResetCredit/consume" not in fake["calls"]


def test_usage_reset_forwards_request_key_and_only_known_outcomes(fake):
    url = "/api/usage/reset"
    with client() as c:
        for outcome in ("reset", "nothingToReset", "noCredit", "alreadyRedeemed"):
            fake["reset_outcome"] = outcome
            data = {"request": str(uuid4()), "confirmed": True}
            r = c.post(url, json=data, headers=HEADERS)
            assert r.json() == {"outcome": outcome}
            assert fake["reset_params"] == {"idempotencyKey": data["request"]}
        fake["reset_outcome"] = "unknown"
        data = {"request": str(uuid4()), "confirmed": True}
        assert c.post(url, json=data, headers=HEADERS).status_code == 502
        assert fake["calls"].count("account/rateLimitResetCredit/consume") == 5


def test_upload_and_retrieve(fake, tmp_path):
    icon = (ROOT / "public/icon-192.png").read_bytes()
    fake["busy"] = True
    url = "/api/threads/" + ID
    with client() as c:

        def upload(name, data):
            r = c.post(
                "/api/uploads",
                params={"project": "web", "name": name},
                headers=HEADERS,
                content=data,
            )
            assert r.status_code == 200
            return r.json()["id"]

        ids = [upload("清单.txt", b"hello"), upload("截图 (1).png", icon)]
        p = payload(id=ID, mode="steer", turn="turn", attachments=ids)
        p["text"] = ""
        assert c.post("/api/send", json=p, headers=HEADERS).status_code == 200
        content = fake["steer"]["input"]
        assert content[1]["type"] == "localImage"
        path = content[1]["path"]
        fake["items"] = [
            {
                "turnId": "turn",
                "item": {"type": "agentMessage", "id": "a", "text": f"![收到]({path})"},
            },
            {
                "turnId": "turn",
                "item": {"type": "userMessage", "id": "u", "content": content},
            },
        ]
        r = c.get(url)
        user, assistant = r.json()["items"]
        assert user["text"] == "" and assistant["text"] == f"![收到]({path})"
        assert str(tmp_path) not in json.dumps(user)
        assert user["attachments"] == [
            {"name": "清单.txt", "image": False},
            {"name": "截图 (1).png", "image": True},
        ]
        assert assistant["attachments"] == user["attachments"][1:]

        def read(key, i, download=False):
            return c.get(
                url + "/media", params={"item": key, "index": i, "download": download}
            )

        file = read("turn/u", 0)
        assert file.content == b"hello" and file.headers[
            "content-disposition"
        ].startswith("attachment;")
        assert file.headers["cache-control"] == "no-store"
        assert read("turn/u", 1).content == icon
        assert read("turn/a", 0).headers["content-type"] == "image/png"
        assert (
            read("turn/a", 0, True)
            .headers["content-disposition"]
            .startswith("attachment;")
        )
        assert read("turn/u", -1).status_code == read("other/u", 0).status_code == 404
        fake["cwd"] = "/other"
        assert read("turn/u", 1).status_code == 404


def test_replayed_upload_images(fake, tmp_path, monkeypatch):
    import base64

    monkeypatch.setattr(file_access, "STORE", tmp_path)
    png = (ROOT / "public/icon-192.png").read_bytes()
    first = attachments.save(ROOT, "shot.png", png)
    note = attachments.save(ROOT, "note.txt", b"text")
    second = attachments.save(ROOT, "shot.png", png + b"second")
    paths = [
        file_access.upload_dir(ROOT) / f["id"] / f["name"]
        for f in (first, note, second)
    ]
    text = "查看" + attachments.MARKER + "\n".join(map(str, paths))
    content = [
        {"type": "text", "text": text},
        {"type": "image", "imageRef": {"index": 1}},
        {"type": "image", "imageRef": {"index": 2}},
    ]
    item = {"type": "userMessage", "id": "u", "content": content}
    fake["items"] = [{"turnId": "turn", "item": item}]
    url = "/api/threads/" + ID
    with client() as c:

        def fetch(i):
            return c.get(url + "/media", params={"item": "turn/u", "index": i})

        def names():
            (msg,) = c.get(url).json()["items"]
            return [a["name"] for a in msg["attachments"]]

        expected = ["shot.png", "note.txt", "shot.png"]
        assert names() == expected
        # A direct read can return re-encoded pixels instead of deferred references.
        preview = png + b"preview"
        inline = "data:image/png;base64," + base64.b64encode(preview).decode()
        content[1:] = [{"type": "image", "url": inline}] * 2
        assert names() == expected
        assert fetch(0).content == png
        assert fetch(1).content == b"text"
        assert fetch(2).content == png + b"second"
        paths[0].unlink()
        assert names() == expected
        assert fetch(0).content == preview
        assert fetch(2).content == png + b"second"

        # Ordinary CLI images without an upload list are independent.
        content[0]["text"] = "查看"
        assert len(names()) == 2
        assert fetch(0).content == fetch(1).content == preview


def test_upload_limits(fake, tmp_path, monkeypatch):
    monkeypatch.setattr(attachments, "MAX_FILE", 4)
    url = "/api/uploads?project=web&name=test"
    with client(write=False) as c:
        assert c.post(url, headers=HEADERS, content=b"x").status_code == 403
    with client() as c:
        assert c.post(url, content=b"x").status_code == 403
        assert c.post(url, headers=HEADERS, content=b"12345").status_code == 413
        other = attachments.save(tmp_path, "../../foreign.txt", b"123")
        assert "/" not in other["name"]
        p = payload(attachments=[other["id"]])
        assert c.post("/api/send", headers=HEADERS, json=p).status_code == 400
        assert "thread/start" not in fake["calls"]


def test_reply_links_inside_project_worktree(fake, tmp_path):
    project = tmp_path / "project"
    tree = ".tmp/worktrees/feature"
    record = f"{tree}/docs/records/report.md"
    guide = f"{tree}/docs/guides/guide.md"
    for path in (record, guide):
        (project / path).parent.mkdir(parents=True)
        (project / path).write_text(path)
    fake["cwd"] = str(project)
    text = f"[报告]({record}) · [指南]({guide})"
    fake["items"] = [
        {"turnId": "t", "item": {"type": "agentMessage", "id": "m", "text": text}}
    ]
    url = f"/api/threads/{ID}"
    with client(project_root=project) as c:
        (item,) = c.get(url).json()["items"]
        assert item["text"] == text
        assert item["attachmentLinks"] == {record: 0, guide: 1}
        params = {"item": "t/m", "version": item["attachmentVersion"]}
        for index, path in enumerate((record, guide)):
            for download in (False, True):
                response = c.get(
                    url + "/media", params=dict(params, index=index, download=download)
                )
                assert response.content == path.encode()

        # Even the hidden container must be opened relative to the project.
        moved = (project / ".tmp").rename(tmp_path / "moved")
        (project / ".tmp").symlink_to(moved, target_is_directory=True)
        assert c.get(url + "/media", params=dict(params, index=0)).status_code == 404


def test_tool_images_and_file_scope(fake, tmp_path):
    import base64

    from fastapi import HTTPException

    icon = (ROOT / "public/icon-192.png").read_bytes()
    data = base64.b64encode(icon).decode()
    inline = "data:image/png;base64," + data
    tools = [
        {"type": "imageView", "path": str(ROOT / "public/icon-192.png")},
        {"type": "imageGeneration", "result": data},
        {
            "type": "dynamicToolCall",
            "contentItems": [{"type": "inputImage", "imageUrl": inline}],
        },
        {
            "type": "functionCallOutput",
            "output": [{"type": "input_image", "image_url": inline}],
        },
        {
            "type": "mcpToolCall",
            "result": {"content": [{"type": "image", "data": data}]},
        },
    ]
    fake["items"] = [
        {"turnId": "turn", "item": dict(m, id=str(i))} for i, m in enumerate(tools)
    ]
    url = "/api/threads/" + ID
    with client() as c:
        history = c.get(url)
        assert data not in history.text
        items = history.json()["items"]
        assert len(items) == len(tools)
        for item in items:
            assert item["role"] == "activity" and item["attachments"][0]["image"]
            assert (
                c.get(url + "/media", params={"item": item["id"], "index": 0}).content
                == icon
            )

    def links(path):
        return attachments.collect(
            {"type": "agentMessage", "text": f"[下载]({path})"},
            file_access.Scope(tmp_path, ID, project_files=True),
        ).files

    for path in (
        "../file.txt",
        "/etc/passwd",
        ".hidden.txt",
        "secret.txt",
        "https://example.org/a.jpg",
    ):
        assert not links(path)
    (tmp_path / "link").symlink_to(ROOT / "public", target_is_directory=True)
    with pytest.raises(HTTPException):
        links("link/icon-192.png")[0].read()
    (tmp_path / "fake.jpg").write_bytes(b"<script>unsafe</script>")
    with pytest.raises(HTTPException):
        links("fake.jpg")[0].read()


def test_manage_queue_keeps_attachments_order_and_checks_version(fake, tmp_path):
    image = attachments.save(
        ROOT, "示例.png", (ROOT / "public/icon-192.png").read_bytes()
    )
    url = "/api/threads/" + ID
    with client() as c:
        assert c.post("/api/send", json=payload(), headers=HEADERS).status_code == 200
        for ids in ([image["id"]], []):
            data = payload(id=ID, mode="queue", turn="turn", attachments=ids)
            assert c.post("/api/send", json=data, headers=HEADERS).status_code == 200
        page = c.get(url).json()
        first, second = page["thread"]["queue"]["items"]
        assert first["text"] == "第一行\n第二行" and first["files"] == ["示例.png"]
        assert str(tmp_path) not in json.dumps(page)
        original = fake["queue"][0]["input"]

        def change(m, action, text=""):
            return c.post(
                "/api/queue",
                headers=HEADERS,
                json={
                    "action": action,
                    "turn": "turn",
                    "id": ID,
                    "item": m["id"],
                    "version": m["version"],
                    "text": text,
                },
            )

        assert change(second, "edit", "   ").status_code == 400
        assert change(first, "edit", "修改后").status_code == 200
        patch = c.get(url, headers={"x-page-version": page["version"]}).json()
        changed, unchanged = patch["thread"]["queue"]["items"]
        assert changed["id"] == first["id"] and unchanged == second
        assert changed["text"] == "修改后" and changed["files"] == first["files"]
        assert change(first, "cancel").status_code == 409
        assert change(second, "cancel").status_code == 200
        assert change(changed, "steer").status_code == 200
        pending = c.get(url).json()["thread"]["inserts"]
        assert pending == [
            {
                "clientId": fake["steer"]["clientUserMessageId"],
                "text": "修改后",
                "files": ["示例.png"],
            }
        ]
        assert fake["steer"]["input"][1] == original[1]
        assert (
            fake["steer"]["input"][0]["text"]
            == "修改后" + attachments.MARKER + original[1]["path"]
        )
        assert fake["queue"] == []
        assert change(changed, "steer").status_code == 409
        assert fake["calls"].count("turn/steer") == 1
        assert (
            c.post(
                "/api/stop", json={"id": ID, "turn": "turn"}, headers=HEADERS
            ).status_code
            == 200
        )


def test_move_queue_across_pages_checks_neighbor_and_preserves_input(fake):
    fake["busy"] = True
    fake["queue"] = [
        {
            "id": key,
            "clientUserMessageId": str(uuid4()),
            "input": [{"type": "text", "text": key}],
        }
        for key in ("a", "b", "c")
    ]
    first, second, third = fake["queue"]
    url = "/api/threads/" + ID
    with client() as c:
        page = c.get(url).json()
        a, b, last = page["thread"]["queue"]["items"]

        def move(item, action, neighbor, turn="turn"):
            return c.post(
                "/api/queue",
                headers=HEADERS,
                json={
                    "id": ID,
                    "turn": turn,
                    "item": item["id"],
                    "version": item["version"],
                    "action": action,
                    "neighbor": neighbor,
                },
            ).status_code

        assert move(a, "up", "c") == 409
        assert move(last, "down", "a") == 409
        assert move(b, "down", "c", turn="old") == 409
        assert move(dict(b, version="old"), "down", "c") == 409
        assert move(b, "down", "c") == 200
        assert fake["queue"] == [first, third, second]
        patch = c.get(url, headers={"x-page-version": page["version"]}).json()
        assert patch["thread"]["queue"]["items"] == [a, last, b]
        assert move(a, "down", "b") == 409  # Stale neighbor from the first page.
        assert move(b, "up", "c") == 200
        assert fake["queue"] == [first, second, third]
        assert fake["calls"].count("thread/queue/reorder") == 2
        fake["reject"] = True
        assert move(b, "up", "a") == 409
        assert fake["queue"] == [first, second, third]
        assert "thread/queue/delete" not in fake["calls"]
        assert "turn/steer" not in fake["calls"]


@pytest.mark.parametrize("race", ["consumed", "reject"])
def test_queue_guards_and_transfer_races(fake, race):
    fake["busy"] = True
    fake["queue"] = [
        {
            "id": "q",
            "clientUserMessageId": "c",
            "input": [{"type": "text", "text": "待发"}],
        }
    ]
    with client() as c:
        item = c.get("/api/threads/" + ID).json()["thread"]["queue"]["items"][0]
        p = {
            "id": ID,
            "item": "q",
            "version": item["version"],
            "turn": "turn",
            "action": "steer",
        }
        assert c.post("/api/queue", json=p).status_code == 403
        assert (
            c.post("/api/queue", json=dict(p, turn="old"), headers=HEADERS).status_code
            == 409
        )
        fake["cwd"] = "/other"
        assert c.post("/api/queue", json=p, headers=HEADERS).status_code == 404
        fake["cwd"] = str(ROOT)
        assert "thread/queue/delete" not in fake["calls"]
        fake[race] = True
        r = c.post("/api/queue", json=p, headers=HEADERS)
        assert r.status_code == 409
        assert fake["calls"].count("turn/steer") == int(race == "reject")
        assert "thread/queue/add" not in fake["calls"]
    with client(write=False) as c:
        assert c.post("/api/queue", json=p, headers=HEADERS).status_code == 403


def test_rpc_notifications_do_not_extend_response_deadline(monkeypatch):
    import asyncio
    from unittest.mock import AsyncMock

    async def exercise():
        ws = AsyncMock()
        events = iter([{"method": "progress"}] * 10 + [{"id": 1, "result": {}}])

        async def recv():
            await asyncio.sleep(0.005)
            return json.dumps(next(events))

        ws.recv.side_effect = recv
        with pytest.raises(TimeoutError):
            await bridge.Rpc(ws).call("thread/read")

    monkeypatch.setattr(bridge, "RPC_TIMEOUT_SECONDS", 0.025)
    asyncio.run(exercise())


def test_edit_queue_does_not_append_tail_from_empty_text_parts():
    parts = [{"type": "text", "text": s} for s in ("", "旧内容", "", "第二段")]
    message = bridge.queue_message({"id": "q", "input": parts}, ROOT)
    assert bridge.edited_input(parts, message, "新内容") == [
        {"type": "text", "text": "新内容"}
    ]


def test_queue_survives_client_restart_and_temporary_list_failure(fake):
    fake["busy"] = True
    url = "/api/threads/" + ID
    with client() as first:
        data = payload(id=ID, turn="turn", mode="queue")
        assert first.post("/api/send", json=data, headers=HEADERS).status_code == 200
    with client() as reopened:
        fake["queue_unavailable"] = True
        missing = reopened.get(url).json()
        assert missing["thread"]["queue"] is None
        fake["queue_unavailable"] = False
        headers = {"x-page-version": missing["version"]}
        current = reopened.get(url, headers=headers).json()
        assert current["thread"]["queue"]["items"][0]["text"] == data["text"]
        assert fake["calls"].count("thread/queue/add") == 1
        fake["queue"].clear()
        headers = {"x-page-version": current["version"]}
        assert (
            reopened.get(url, headers=headers).json()["thread"]["queue"]["count"] == 0
        )


@pytest.fixture
def cli_worker(monkeypatch, tmp_path):
    proc = tmp_path / "proc"
    proc.mkdir()
    monkeypatch.setattr(live_cli, "PROC", proc)
    (proc / "stat").write_text("btime 100\n")

    def worker(pid, call, tid=ID):
        folder = proc / str(pid)
        folder.mkdir()
        (folder / "stat").write_text(f"{pid} (codex) " + "0 " * 19 + "10")
        (folder / "comm").write_text("codex\n")
        (folder / "environ").write_bytes(
            f"CODEX_THREAD_ID={tid}\0CODEX_TOOL_CALL_ID={call}\0OTHER=hidden-value\0".encode()
        )
        (folder / "cmdline").write_bytes(
            f"/bin/codex\0exec\0-m\0example\0任务 {pid}\npassword=hidden-value\0".encode()
        )
        return folder

    return worker


def test_nested_cli_prefers_live_terminal_and_rechecks_pid(
    fake, monkeypatch, tmp_path, cli_worker
):
    first = cli_worker(11, "wrap")
    cli_worker(12, "old\0CODEX_TOOL_CALL_ID=wrap")
    cli_worker(13, "wrap", "other")
    cli_worker(14, "finished")
    cli_worker(15, "direct")
    fake["terminals"] = [
        {"itemId": "wrap", "command": "python3 research.py"},
        {"itemId": "direct", "command": "codex exec '直接调用'"},
    ]
    with client(write=False) as c:
        url = f"/api/threads/{ID}"
        tasks = c.get(url).json()["thread"]["tasks"]
        assert len(tasks) == 3 and all(t["agent"] for t in tasks)
        assert any(t["id"] == "direct" for t in tasks)
        assert "hidden-value" not in str(tasks)
        task = next(t for t in tasks if t["preview"].startswith("任务 11"))
        assert task["terminalId"] == "wrap"
        detail = c.get(url + "/agent", params={"task": task["id"]}).json()
        assert "任务 11" in detail["input"] and "hidden-value" not in str(detail)
        (first / "stat").write_text("11 (codex) " + "0 " * 19 + "20")
        assert c.get(url + "/agent", params={"task": task["id"]}).status_code == 404
        monkeypatch.setattr(live_cli, "PROC", tmp_path / "missing")
        fake["terminals"] = [{"itemId": "shell", "command": "python3 task.py"}]
        assert not c.get(url).json()["thread"]["tasks"][0]["agent"]


def test_tmux_server_is_not_a_task_launcher(fake, cli_worker):
    # The shared server still has the IDs of the client that started it.
    server = cli_worker(30, "old")
    (server / "comm").write_text("tmux: server\n")
    (server / "cwd").symlink_to(ROOT)
    for pid in (31, 32):
        worker = cli_worker(pid, "new")
        (worker / "stat").write_text(f"{pid} (codex) S 30 " + "0 " * 17 + "20")
        (worker / "cwd").symlink_to(ROOT)
        if pid == 32:
            (worker / "environ").write_bytes(b"")

    with client(write=False) as c:
        url = f"/api/threads/{ID}"
        tasks = c.get(url).json()["thread"]["tasks"]
        assert [t["id"] for t in tasks] == ["proc/31-20/new"]
        detail = c.get(url + "/agent", params={"task": "proc/32-20/old"})
        assert detail.status_code == 404


def test_isolated_cli_matches_only_its_live_launcher(fake, cli_worker):
    launcher = cli_worker(30, "old\0CODEX_TOOL_CALL_ID=pool")
    (launcher / "comm").write_text("python3\n")
    for pid, parent in [(31, 30), (32, 31), (33, 31), (34, 31)]:
        p = cli_worker(pid, "pool", "other")
        (p / "stat").write_text(f"{pid} (worker) S {parent} " + "0 " * 17 + "20")
        (p / "cwd").symlink_to("/data")
        if pid != 34:
            (p / "environ").write_bytes(b"HOME=/data\0")
        if pid == 31:
            (p / "comm").write_text("bwrap\n")
        if pid == 33:
            (p / "cmdline").write_bytes(b"codex\0exec\0-\0")

    terminals = [{"itemId": "pool", "command": "python3 pool.py"}]
    fake["terminals"] = terminals
    url = f"/api/threads/{ID}"
    with client(write=False) as c:
        tasks = {t["id"]: t for t in c.get(url).json()["thread"]["tasks"]}
        assert set(tasks) == {"proc/32-20/pool", "proc/33-20/pool"}
        assert "#33" in tasks["proc/33-20/pool"]["info"]
        params = {"task": "proc/32-20/pool"}
        assert "任务 32" in c.get(url + "/agent", params=params).json()["input"]
        fake["terminals"] = terminals + [{"itemId": "old", "command": "other.py"}]
        assert c.get(url + "/agent", params=params).status_code == 404
        fake["terminals"] = []
        assert not c.get(url).json()["thread"]["tasks"]
        assert c.get(url + "/agent", params=params).status_code == 404
        fake["terminals"] = terminals
        wrapper = live_cli.PROC / "31" / "environ"
        wrapper.write_bytes(b"CODEX_THREAD_ID=other\0CODEX_TOOL_CALL_ID=pool\0")
        assert c.get(url + "/agent", params=params).status_code == 404
        wrapper.write_bytes(b"")
        (launcher / "stat").write_text("30 (python3) " + "0 " * 19 + "50")
        assert c.get(url + "/agent", params=params).status_code == 404


def test_isolated_cli_outlives_terminal_with_scoped_host_launcher(fake, cli_worker):
    # Only the outer launcher still sees the project directory. The inner
    # wrapper has the same IDs but runs inside the sandbox alongside the CLI.
    outer = cli_worker(50, "pool")
    inner = cli_worker(51, "pool")
    worker = cli_worker(52, "pool")
    for p, parent, name in [
        (outer, 1, "python3"),
        (inner, 50, "bwrap"),
        (worker, 51, "codex"),
    ]:
        (p / "comm").write_text(name)
        (p / "stat").write_text(f"{p.name} ({name}) S {parent} " + "0 " * 17 + "10")
        (p / "cwd").symlink_to(ROOT / "work" if p == outer else "/data")
    (worker / "environ").write_bytes(b"")
    url = f"/api/threads/{ID}"
    params = {"task": "proc/52-10/pool"}
    with client(write=False) as c:
        fake["terminals"] = [{"itemId": "pool", "command": "python3 pool.py"}]
        active = c.get(url).json()["thread"]["tasks"]
        fake["terminals"].clear()
        detached = c.get(url).json()["thread"]["tasks"]
        fake["unloaded"] = True
        unloaded = c.get(url).json()["thread"]["tasks"]
        for tasks in (active, detached, unloaded):
            assert [t["id"] for t in tasks] == [params["task"]]
        assert "后台进程" in detached[0]["info"]
        assert "任务 52" in c.get(url + "/agent", params=params).json()["input"]

        # Do not skip a closer, conflicting scope to reach a matching cwd.
        scope = (inner / "environ").read_bytes()
        for changed in (
            scope.replace(ID.encode(), b"other"),
            scope.replace(b"pool", b"another"),
            scope + b"CODEX_TOOL_CALL_ID=another\0",
        ):
            (inner / "environ").write_bytes(changed)
            assert not c.get(url).json()["thread"]["tasks"]
        (inner / "environ").write_bytes(scope)
        (outer / "cwd").unlink()
        (outer / "cwd").symlink_to(ROOT.parent)
        assert c.get(url + "/agent", params=params).status_code == 404


def test_detached_isolated_cli_keeps_visible_parent(fake, cli_worker):
    parent = cli_worker(60, "pool")
    wrapper = cli_worker(61, "pool")
    worker = cli_worker(62, "pool")
    (wrapper / "comm").write_text("bwrap")
    (worker / "environ").write_bytes(b"")
    for p, pid in [(parent, 1), (wrapper, 60), (worker, 61)]:
        (p / "stat").write_text(f"{p.name} (worker) S {pid} " + "0 " * 17 + "10")
        (p / "cwd").symlink_to(ROOT)
    with client(write=False) as c:
        tasks = c.get(f"/api/threads/{ID}").json()["thread"]["tasks"]
        child = next(t for t in tasks if t["id"] == "proc/62-10/pool")
        assert child["parentId"] == "proc/60-10/pool"


def test_isolated_workers_use_their_own_child_terminal(fake, cli_worker):
    fake["children"] = [
        {
            "id": cid,
            "cwd": str(ROOT),
            "parentThreadId": ID,
            "status": {"type": "active"},
            "agentNickname": cid,
        }
        for cid in ("builder", "reviewer")
    ]
    fake["children"][0]["source"] = {
        "subAgent": {"thread_spawn": {"agent_path": "/root/craftmaster"}}
    }
    pool = [{"itemId": "pool", "command": "python3 send.py"}]
    fake["child_terminals"] = {"builder": pool}
    for pid, owner in [(41, "builder"), (42, "builder"), (43, "reviewer")]:
        launcher = cli_worker(pid + 10, "pool", owner)
        (launcher / "comm").write_text("bwrap\n")
        p = cli_worker(pid, "pool")
        (p / "environ").write_bytes(b"")
        (p / "stat").write_text(f"{pid} (codex) S {pid + 10} " + "0 " * 17 + "20")
        (p / "cwd").symlink_to("/data")

    url = f"/api/threads/{ID}"
    with client(write=False) as c:
        tasks = {t["id"]: t for t in c.get(url).json()["thread"]["tasks"]}
        assert set(tasks) == {
            "agent/builder",
            "agent/reviewer",
            "proc/41-20/pool",
            "proc/42-20/pool",
        }
        assert tasks["agent/builder"]["preview"] == "craftmaster"
        for key in ("proc/41-20/pool", "proc/42-20/pool"):
            assert tasks[key]["parentId"] == "agent/builder"
        params = {"task": "proc/41-20/pool"}
        assert "任务 41" in c.get(url + "/agent", params=params).json()["input"]
        fake["child_terminals"] = {"reviewer": pool}
        fake["terminals"] = pool
        assert c.get(url + "/agent", params=params).status_code == 404

        # A detached launcher can point to an unloaded child. Its session
        # ID selects which children to check, never authorizes one by itself.
        fake["unloaded"] = True
        fake["children"][0]["status"] = {"type": "notLoaded"}
        launcher = live_cli.PROC / "51"
        (launcher / "cwd").symlink_to(ROOT)
        with (launcher / "environ").open("ab") as f:
            f.write(f"CODEX_SESSION_ID={ID}\0".encode())
        tasks = {t["id"]: t for t in c.get(url).json()["thread"]["tasks"]}
        assert tasks[params["task"]]["parentId"] == "agent/builder"
        fake["children"][0]["parentThreadId"] = "other"
        assert c.get(url + "/agent", params=params).status_code == 404


def test_detached_cli_survives_terminal_and_thread_unload(fake, cli_worker):
    for pid, call, tid, cwd in (
        (21, "pool", ID, ROOT / "work"),
        (22, "pool", ID, ROOT),
        (23, "pool", "other", ROOT),
        (24, "", ID, ROOT),
        (25, "outside", ID, ROOT.parent),
        (26, "invalid/id", ID, ROOT),
    ):
        folder = cli_worker(pid, call, tid)
        (folder / "cwd").symlink_to(cwd)
    fake["terminals"] = [{"itemId": "pool", "command": "python3 pool.py"}]
    url = f"/api/threads/{ID}"
    with client(write=False) as c:
        active = c.get(url).json()["thread"]["tasks"]
        fake["terminals"].clear()
        detached = c.get(url).json()["thread"]["tasks"]
        fake["unloaded"] = True
        page = c.get(url).json()
        tasks = page["thread"]["tasks"]
        for rows in (active, detached, tasks):
            assert sorted(t["id"] for t in rows) == [
                "proc/21-10/pool",
                "proc/22-10/pool",
            ]
        params = {"task": tasks[0]["id"]}
        detail = c.get(url + "/agent", params=params).json()
        assert detail["status"] == "inProgress" and "任务" in detail["input"]
        assert "hidden-value" not in str(detail)
        for pid in (21, 22):
            (live_cli.PROC / str(pid) / "cmdline").unlink()
        assert c.get(url + "/agent", params=params).status_code == 404
        changed = c.get(url, headers={"x-page-version": page["version"]}).json()
        assert changed["thread"]["tasks"] == []


def test_kimi_processes_under_nested_agents(fake, cli_worker):
    def child(cid, parent, cwd=ROOT):
        return {
            "id": cid,
            "cwd": str(cwd),
            "parentThreadId": parent,
            "status": {"type": "active"},
            "agentNickname": cid,
        }

    fake["children"] = [child("child", ID), child("outside", ID, ROOT.parent)]
    grandchild = child("grand", "child")
    fake["descendants"] = {"child": [grandchild, child(ID, "child")]}
    fake["by_id"] = {"grand": grandchild}
    for pid, tid in [(24, "grand"), (25, "grand"), (26, "outside"), (27, "sibling")]:
        p = cli_worker(pid, "pool", tid)
        (p / "comm").write_text("kimi-code\n")
        (p / "cmdline").write_bytes(b"kimi-code\0" + b"\0" * 60)
        (p / "exe").symlink_to("/bin/kimi")
        (p / "cwd").symlink_to(ROOT / "work")
    url = f"/api/threads/{ID}"
    with client(write=False) as c:
        tasks = {t["id"]: t for t in c.get(url).json()["thread"]["tasks"]}
        assert set(tasks) == {
            "agent/child",
            "agent/grand",
            "proc/24-10/pool",
            "proc/25-10/pool",
        }
        assert tasks["agent/grand"]["parentId"] == "agent/child"
        assert c.get(url + "/agent", params={"task": "agent/grand"}).status_code == 200
        task = tasks["proc/24-10/pool"]
        assert task["name"] == "Kimi Code" and task["parentId"] == "agent/grand"
        params = {"task": task["id"]}
        detail = c.get(url + "/agent", params=params).json()
        assert detail["name"] == "Kimi Code" and not detail["input"]
        grandchild["parentThreadId"] = "sibling"
        for task_id in ("agent/grand", task["id"]):
            assert c.get(url + "/agent", params={"task": task_id}).status_code == 404


def test_kimi_session_matches_live_worker_and_current_turn(
    fake, cli_worker, tmp_path, monkeypatch
):
    home = tmp_path / "kimi"
    monkeypatch.setattr(kimi_session, "HOME", home)
    fake["terminals"] = [{"itemId": "pool", "command": "python3 run.py"}]
    for pid in (41, 42):
        proc = cli_worker(pid, "pool")
        (proc / "comm").write_text("kimi-code\n")
        (proc / "cmdline").write_bytes(b"kimi-code\0\0")
        (proc / "exe").symlink_to("/bin/kimi")
        (proc / "cwd").symlink_to(ROOT)
    sid = "session_" + str(uuid4())
    lock = home / "locks/sessions" / (sid + ".lock")
    lock.parent.mkdir(parents=True)
    identity = {
        "pid": 41,
        "hostname": os.uname().nodename,
        "startedAt": 101000,
        "clientIdentity": "kimi_code_cli",
    }
    lock.write_text(json.dumps(identity))
    folder = home / "sessions/wd_example" / sid
    wire = folder / "agents/main/wire.jsonl"
    wire.parent.mkdir(parents=True)
    state = folder / "state.json"
    state.write_text(json.dumps({"id": sid, "cwd": str(ROOT)}))

    def record(kind, **fields):
        with wire.open("a") as f:
            print(
                json.dumps({"agentId": "main", "time": 101100, "type": kind, **fields}),
                file=f,
            )

    def prompt(turn, text, time=101100):
        record(
            "turn.prompt",
            turnId=turn,
            time=time,
            origin={"kind": "user"},
            input=[{"type": "text", "text": text}],
        )

    def output(turn, text, kind="text"):
        record(
            "context.append_loop_event",
            event={
                "type": "content.part",
                "turnId": str(turn),
                "part": {"type": kind, "text": text},
            },
        )

    record(
        "profile.bind",
        time=90000,
        modelAlias="kimi-code/k3.2-flash",
        thinkingEffort="high",
    )
    prompt(1, "旧会话", time=99000)
    url = f"/api/threads/{ID}"
    with client(write=False) as c:

        def detail(task="proc/41-10/pool"):
            return c.get(url + "/agent", params={"task": task}).json()

        assert not detail()["input"]
        prompt(2, "本轮任务\npassword=hidden-value")
        output(1, "上一轮内容")
        output(2, "私有推理", "think")
        output(2, "当前回复")
        record(
            "usage.record",
            usageScope="turn",
            usage={
                "inputOther": 12,
                "inputCacheRead": 20,
                "inputCacheCreation": 2,
                "output": 7,
            },
        )
        record(
            "usage.record",
            usageScope="session",
            usage={"inputOther": 999, "output": 888},
        )
        tasks = {t["id"]: t for t in c.get(url).json()["thread"]["tasks"]}
        card = tasks["proc/41-10/pool"]
        assert card["name"] == "k3.2-flash" and card["effort"] == "high"
        assert "Kimi Code" in card["info"] and "本轮任务" in card["preview"]
        assert "当前回复" not in str(card) and "hidden-value" not in str(card)
        assert not detail("proc/42-10/pool")["input"]
        data = detail()
        assert data["kimiSession"] and data["output"] == "当前回复"
        assert "本轮任务" in data["input"] and "hidden-value" not in str(data)
        assert data["lastUsage"] == {"input": 34, "output": 7}
        prompt(3, "新任务")
        data = detail()
        assert (
            data["input"] == "新任务" and not data["output"] and "lastUsage" not in data
        )
        # After the other worker exits, the remaining CLI uses the terminal ID.
        (live_cli.PROC / "42" / "comm").write_text("finished")
        fake["terminals"][0]["command"] = "kimi -p --stdin"
        cards = {t["id"]: t for t in c.get(url).json()["thread"]["tasks"]}
        assert cards["pool"]["name"] == "k3.2-flash"
        assert detail("pool")["input"] == "新任务"
        lock.write_text(json.dumps({**identity, "startedAt": 90000}))
        assert not detail("pool").get("kimiSession")
        lock.write_text(json.dumps(identity))
        state.write_text(json.dumps({"id": sid, "cwd": str(ROOT.parent)}))
        assert not detail("pool").get("kimiSession")


def test_nested_kimi_through_shell_uses_visible_parent(fake, cli_worker):
    cli_worker(30, "direct")
    fake["terminals"] = [{"itemId": "direct", "command": "codex exec 'parent'"}]
    for pid, parent in [(31, 30), (32, 31), (33, 32)]:
        p = cli_worker(pid, "sub", "inner")
        (p / "stat").write_text(f"{pid} (worker) S {parent} " + "0 " * 17 + "20")
        (p / "cwd").symlink_to(ROOT)
        (p / "comm").write_text("bash\n" if pid == 31 else "kimi\n")
        (p / "cmdline").write_bytes(b"kimi\0-p\0task password=hidden-value\0")
    url = f"/api/threads/{ID}"
    with client(write=False) as c:
        tasks = {t["id"]: t for t in c.get(url).json()["thread"]["tasks"]}
        assert set(tasks) == {"direct", "proc/32-20/sub", "proc/33-20/sub"}
        assert tasks["proc/32-20/sub"]["parentId"] == "direct"
        assert tasks["proc/33-20/sub"]["parentId"] == "proc/32-20/sub"
        assert "hidden-value" not in str(tasks)
        params = {"task": "proc/33-20/sub"}
        detail = c.get(url + "/agent", params=params).json()
        assert "task" in detail["input"] and "hidden-value" not in str(detail)
        # An unreadable launcher must not break an existing CLI parent link.
        (live_cli.PROC / "31" / "environ").unlink()
        (live_cli.PROC / "32" / "environ").write_bytes(b"")
        tasks = {t["id"]: t for t in c.get(url).json()["thread"]["tasks"]}
        assert tasks["proc/32-20/direct"]["parentId"] == "direct"
        (live_cli.PROC / "30" / "stat").write_text("30 (codex) " + "0 " * 19 + "50")
        assert c.get(url + "/agent", params=params).status_code == 404


def test_running_tasks_scoped_and_independent_of_chat_history(fake):
    child = {
        "id": "child",
        "cwd": str(ROOT),
        "parentThreadId": ID,
        "status": {"type": "active"},
        "agentNickname": "Atlas",
        "agentRole": "reviewer",
        "model": "example-model",
        "reasoningEffort": "high",
        "preview": "核对变更和测试覆盖",
    }
    fake["children"] = [
        child,
        dict(child, id="done", status={"type": "idle"}),
        dict(child, id="elsewhere", cwd="/other"),
        dict(child, id="sibling", parentThreadId="other"),
    ]
    fake["terminals"] = [
        {"itemId": "run", "command": "pytest -q"},
        {
            "itemId": "agent",
            "command": "set -e\ncodex exec -p deepseek --ephemeral -m test-model -c model_reasoning_effort=low '检查布局'",
        },
    ]
    with client(write=False) as c:
        url = "/api/threads/" + ID
        page = c.get(url).json()
        assert page["thread"]["tasks"] == [
            {"id": "run", "agent": False, "name": "pytest", "preview": "pytest -q"},
            {
                "id": "agent",
                "agent": True,
                "name": "test-model",
                "effort": "low",
                "info": "Codex CLI",
                "preview": "检查布局",
            },
            {
                "id": "agent/child",
                "agent": True,
                "name": "example-model",
                "effort": "high",
                "info": "Codex 内置 · Atlas · reviewer",
                "preview": "核对变更和测试覆盖",
            },
        ]
        assert "tasks" not in c.get(url + "?cursor=i:old").json()["thread"]
        fake["children"].clear()
        fake["terminals"].clear()
        result = c.get(url, headers={"x-page-version": page["version"]}).json()
        assert result["thread"]["tasks"] == []


def test_registered_project_and_permission_across_restart(fake):
    url = "/api/threads/" + ID
    with client(project_ids={"web": "registered"}) as c:
        assert c.post("/api/send", json=payload(), headers=HEADERS).status_code == 200
        assert fake["start_params"]["projectId"] == "registered"
        assert (
            c.post(
                "/api/stop", json={"id": ID, "turn": "turn"}, headers=HEADERS
            ).status_code
            == 200
        )
    with client() as c:
        assert c.get(url).json()["thread"]["sandbox"] == "workspaceWrite"
        fake["turn"] = "new"
    with client() as reopened:
        thread = reopened.get(url).json()["thread"]
        assert "sandbox" not in thread
        assert thread["lastSandbox"] == "workspaceWrite"


def test_context_window_is_scoped_and_uses_last_inference(fake, tmp_path):
    url = "/api/threads/" + ID + "/context"
    rollout.SESSIONS.mkdir()
    path = rollout.SESSIONS / f"rollout-date-{ID}.jsonl"
    fake["path"] = str(path)
    info = {
        "model_context_window": 258400,
        "last_token_usage": {"total_tokens": 12345},
        "total_token_usage": {"total_tokens": 990000},
    }
    row = {"type": "event_msg", "payload": {"type": "token_count", "info": info}}
    with client(write=False) as c:
        assert c.get(url).json() is None
        path.write_text(json.dumps(row) + '\n{"type":"event_msg",')
        assert c.get(url).json() == {"used": 12345, "limit": 258400}
        path.write_text(json.dumps(row) + '\n{"type":"compacted"}\n')
        assert c.get(url).json() is None
        path.unlink()
        outside = tmp_path / path.name
        outside.write_text(json.dumps(row))
        path.symlink_to(outside)
        assert c.get(url).json() is None
        fake["cwd"] = "/other"
        assert c.get(url).status_code == 404
        assert "thread/resume" not in fake["calls"]


@pytest.mark.parametrize("outcome", ["completed", "failed"])
def test_compact_uses_native_request(fake, outcome):
    fake["compact_status"] = outcome
    with client() as c:
        result = c.post(
            "/api/compact", json={"id": ID, "turn": "turn"}, headers=HEADERS
        )
        assert result.json() == {"status": outcome}
        assert c.get(f"/api/threads/{ID}").json()["thread"]["compact"] == outcome
        assert fake["compact_params"] == {"threadId": ID}
        assert fake["calls"].count("thread/compact/start") == 1
        assert "turn/start" not in fake["calls"]


@pytest.mark.parametrize("lost_scope", [False, True])
def test_compact_queued_once_until_thread_idle(fake, monkeypatch, lost_scope):
    monkeypatch.setattr(server, "COMPACT_POLL_SECONDS", 0.02)
    fake["busy"] = True
    url = f"/api/threads/{ID}"
    with client(all_chats=True) as c:
        for _ in range(2):
            result = c.post(
                "/api/compact", json={"id": ID, "turn": "turn"}, headers=HEADERS
            )
            assert result.json() == {"status": "queued"}
        assert c.get(url).json()["thread"]["compact"] == "queued"
        assert "thread/resume" not in fake["calls"]
        assert "thread/compact/start" not in fake["calls"]
        if lost_scope:
            fake["cwd"] = "/elsewhere"
        fake.update(busy=False, turn="next")
        for _ in range(100):
            time.sleep(0.02)
            if c.get(url).json()["thread"]["compact"] == (
                "failed" if lost_scope else "completed"
            ):
                break
        else:
            pytest.fail("queued compaction did not settle")
        assert fake["calls"].count("thread/compact/start") == (0 if lost_scope else 1)
        assert "turn/start" not in fake["calls"]


def test_compact_rejects_readonly_stale_and_unlisted(fake):
    def post():
        return c.post("/api/compact", json={"id": ID, "turn": "turn"}, headers=HEADERS)

    with client(write=False) as c:
        assert post().status_code == 403
    with client(all_chats=True) as c:
        fake.update(busy=True, turn="different")
        assert post().status_code == 409
        fake.update(turn="turn", listed=False)
        assert post().status_code == 404
    assert "thread/compact/start" not in fake["calls"]


def cancel_compact(c, request):
    return c.post(
        "/api/compact/cancel", json={"id": ID, "request": request}, headers=HEADERS
    )


def test_compact_cancel_does_not_run_or_interrupt(fake, monkeypatch):
    monkeypatch.setattr(server, "COMPACT_POLL_SECONDS", 0.02)
    fake["busy"] = True
    url = f"/api/threads/{ID}"
    with client(all_chats=True) as c:
        c.post("/api/compact", json={"id": ID, "turn": "turn"}, headers=HEADERS)
        request = c.get(url).json()["thread"]["compactRequest"]
        assert cancel_compact(c, request).json() == {"ok": True}
        assert cancel_compact(c, request).status_code == 409
        thread = c.get(url).json()["thread"]
        assert "compact" not in thread and "compactRequest" not in thread
        assert thread["state"] == "active"
        fake.update(busy=False, turn="next")
        time.sleep(0.08)
        assert "thread/compact/start" not in fake["calls"]
        assert "turn/interrupt" not in fake["calls"]


def test_compact_cancel_only_matches_current_queued_request(fake, monkeypatch):
    import asyncio

    started, release = threading.Event(), threading.Event()

    async def held_result(rpc, tid, previous):
        started.set()
        await asyncio.to_thread(release.wait, 5)
        return "completed"

    monkeypatch.setattr(server, "COMPACT_POLL_SECONDS", 0.02)
    monkeypatch.setattr(bridge, "compact_result", held_result)
    fake["busy"] = True
    url = f"/api/threads/{ID}"
    with client(all_chats=True) as c:

        def queue():
            c.post("/api/compact", json={"id": ID, "turn": "turn"}, headers=HEADERS)
            return c.get(url).json()["thread"]["compactRequest"]

        first = queue()
        assert cancel_compact(c, first).status_code == 200
        second = queue()
        assert cancel_compact(c, first).status_code == 409
        assert c.get(url).json()["thread"]["compactRequest"] == second
        fake.update(busy=False, turn="next")
        try:
            assert started.wait(3)
            assert cancel_compact(c, second).status_code == 409
            thread = c.get(url).json()["thread"]
            assert thread["compact"] == "running" and "compactRequest" not in thread
            assert fake["calls"].count("thread/compact/start") == 1
            assert "turn/interrupt" not in fake["calls"]
        finally:
            release.set()


def test_compact_cancel_checks_write_and_scope(fake):
    with client(write=False) as c:
        assert cancel_compact(c, str(uuid4())).status_code == 403
    fake["listed"] = False
    with client(all_chats=True) as c:
        assert cancel_compact(c, str(uuid4())).status_code == 404


def test_external_permission_uses_scoped_context(fake, tmp_path):
    url = "/api/threads/" + ID
    rollout.SESSIONS.mkdir()
    path = rollout.SESSIONS / f"rollout-date-{ID}.jsonl"
    fake["path"] = str(path)

    def row(turn, cwd=ROOT):
        return (
            json.dumps(
                {
                    "type": "turn_context",
                    "payload": {
                        "turn_id": turn,
                        "cwd": str(cwd),
                        "sandbox_policy": {"type": "read-only"},
                        "approval_policy": "on-request",
                        "approvals_reviewer": "auto_review",
                    },
                }
            )
            + "\n"
        )

    path.write_text(row("turn") + row("other") + "x" * 800000 + "\n{")
    with client() as c:
        thread = c.get(url).json()["thread"]
        assert thread["sandbox"] == "readOnly"
        assert thread["approval"] == "auto"
    path.unlink()
    with client() as c:
        assert c.get(url).json()["thread"]["sandbox"] == "readOnly"
        fake["turn"] = "second"
        path.write_text(row("second", tmp_path))
        moved = c.get(url).json()
        assert "sandbox" not in moved["thread"]
        assert moved["thread"]["lastSandbox"] == "readOnly"
        path.write_text(row("second").replace("read-only", "danger-full-access"))
        headers = {"x-page-version": moved["version"]}
        assert c.get(url, headers=headers).status_code == 204
        refreshed = c.get(url + "?checkPermission=true", headers=headers).json()
        assert refreshed["thread"]["sandbox"] == "dangerFullAccess"
        assert "lastSandbox" not in refreshed["thread"]
        fake["turn"] = "third"
        path.unlink()
        outside = tmp_path / path.name
        outside.write_text(row("third"))
        path.symlink_to(outside)
        assert "sandbox" not in c.get(url).json()["thread"]
    assert "thread/resume" not in fake["calls"]


def test_moved_upload_requires_project_local_copy(tmp_path, monkeypatch):
    monkeypatch.setattr(file_access, "STORE", tmp_path)
    old = file_access.upload_dir(tmp_path / "old") / str(uuid4()) / "file.txt"
    old.parent.mkdir(parents=True)
    old.write_bytes(b"old")
    new = tmp_path / "new"
    item = {
        "type": "userMessage",
        "content": [
            {"type": "text", "text": "message" + attachments.MARKER + str(old)}
        ],
    }
    scope = file_access.Scope(new, ID)
    assert not attachments.collect(item, scope).files
    copy = file_access.upload_dir(new) / old.parent.name / old.name
    copy.parent.mkdir(parents=True)
    copy.write_bytes(b"imported")
    result = attachments.collect(item, scope)
    (asset,) = result.files
    assert asset.read()[0] == b"imported"
    assert result.text == "message"


def test_pending_inserts_match_by_client_id_until_recorded(fake):
    fake["busy"] = True
    url = "/api/threads/" + ID
    with client() as c:
        first, second = (payload(id=ID, turn="turn", mode="steer") for _ in range(2))
        for data in (first, second):
            assert c.post("/api/send", json=data, headers=HEADERS).status_code == 200
        assert fake["steer"]["clientUserMessageId"] == second["request"]
        page = c.get(url).json()
        assert [m["clientId"] for m in page["thread"]["inserts"]] == [
            first["request"],
            second["request"],
        ]
        fake["items"] = [
            {
                "turnId": "turn",
                "item": {
                    "id": "m",
                    "type": "userMessage",
                    "clientId": second["request"],
                    "content": fake["steer"]["input"],
                },
            }
        ]
        patch = c.get(url, headers={"x-page-version": page["version"]}).json()
        assert patch["patch"][0]["clientId"] == second["request"]
        assert patch["thread"]["inserts"] == [
            {"text": first["text"], "files": [], "clientId": first["request"]}
        ]
        fake["turn"] = "next"
        assert "inserts" not in c.get(url).json()["thread"]


def test_moved_permission_is_only_a_hint_on_first_open(fake, tmp_path):
    rollout.SESSIONS.mkdir()
    path = rollout.SESSIONS / f"rollout-date-{ID}.jsonl"
    fake["path"] = str(path)
    context = {
        "turn_id": "turn",
        "cwd": str(tmp_path),
        "sandbox_policy": {"type": "danger-full-access"},
    }
    path.write_text(json.dumps({"type": "turn_context", "payload": context}))
    with client() as c:
        thread = c.get("/api/threads/" + ID).json()["thread"]
        assert thread["lastSandbox"] == "dangerFullAccess"
        assert "sandbox" not in thread
    assert "thread/resume" not in fake["calls"]


def test_agent_detail_follows_terminal_into_history(fake):
    task = {
        "itemId": "helper",
        "command": "codex exec -m sample '检查布局\n保留字号' 2> /tmp/log",
    }
    fake["terminals"] = [task]
    url = f"/api/threads/{ID}/agent?task=helper&turn=turn"
    with client(write=False) as c:
        first = c.get(url).json()
        assert first["input"] == "检查布局\n保留字号"
        assert first["status"] == "inProgress" and not first["output"]
        fake["terminals"] = []
        item = {
            "id": "helper",
            "type": "commandExecution",
            "command": task["command"],
            "status": "completed",
            "aggregatedOutput": "OpenAI Codex v1\nuser\n检查布局\nexec\n工具日志\ncodex\n\x1b[34m检查通过\x1b[0m\ntokens used\n40\n检查通过",
        }
        fake["items"] = [{"turnId": "turn", "item": item}]
        assert c.get(url).json()["output"] == "检查通过"
        summary = c.get(f"/api/threads/{ID}").json()["items"][0]
        assert summary["agentId"] == "helper" and "检查通过" not in str(summary)
        item["command"] = "pytest"
        assert c.get(url).status_code == 404


def test_builtin_agent_history_matches_completion_to_its_own_model(fake):
    def activity(child, kind, model=None):
        return {
            "turnId": "turn",
            "item": {
                "type": "subAgentActivity",
                "id": child + "-" + kind,
                "kind": kind,
                "agentThreadId": child,
                "model": model,
            },
        }

    fake["items"] = [
        activity("first", "completed"),
        activity("second", "started", "second-model"),
        activity("first", "started", "first-model"),
    ]
    with client(write=False) as c:
        rows = c.get("/api/threads/" + ID).json()["items"]
        assert rows[0]["agentId"] == rows[-1]["agentId"] == "agent/first"
        assert "first-model" in rows[-1]["detail"]


def test_builtin_agent_scopes_and_filters_messages(fake):
    child = {
        "id": "child",
        "parentThreadId": ID,
        "cwd": str(ROOT),
        "model": "test",
        "reasoningEffort": "high",
        "status": {"type": "idle"},
    }
    fake["child"] = child
    fake["items"] = [
        {"turnId": "turn", "item": {"type": "agentMessage", "id": "a", "text": "完成"}},
        {"turnId": "turn", "item": {"type": "reasoning", "id": "r", "text": "private"}},
        {
            "turnId": "turn",
            "item": {
                "type": "userMessage",
                "id": "u",
                "content": [{"type": "text", "text": "请检查"}],
            },
        },
        {
            "turnId": "old",
            "item": {"type": "agentMessage", "id": "old", "text": "其他轮次"},
        },
    ]
    url = f"/api/threads/{ID}/agent?task=agent/child"
    with client(write=False) as c:
        detail = c.get(url).json()
        assert detail["effort"] == "high" and "high" not in detail["info"]
        assert detail["input"] == "请检查" and detail["output"] == "完成"
        child["parentThreadId"] = "other"
        assert c.get(url).status_code == 404
        child.update(parentThreadId=ID, cwd="/other")
        assert c.get(url).status_code == 404


def test_create_native_project_and_reopen(fake, tmp_path, monkeypatch):
    parent = tmp_path / "projects"
    monkeypatch.setattr(projects, "HOME", tmp_path)
    parent.mkdir()
    name = "口袋 App"
    path = parent / name
    with client(all_chats=True) as c:
        assert c.get("/api/config").json()["canCreateProject"]
        response = c.post("/api/projects", headers=HEADERS, json={"name": name})
        assert response.json() == {"name": name}
        assert path.is_dir()
        project = fake["projects"][0]
        assert project["roots"] == [{"path": str(path)}]
        assert (
            c.post("/api/projects", headers=HEADERS, json={"name": name}).status_code
            == 409
        )
    fake["cwd"] = str(path)
    with client(all_chats=True) as c:
        assert name in c.get("/api/config").json()["projects"]
        data = dict(payload(), project=name)
        assert c.post("/api/send", json=data, headers=HEADERS).status_code == 200
        assert fake["start_params"]["projectId"] == project["id"]
        c.post("/api/stop", json={"id": ID, "turn": "turn"}, headers=HEADERS)


def test_create_project_boundaries(fake, tmp_path, monkeypatch):
    monkeypatch.setattr(projects, "HOME", tmp_path)
    with client(all_chats=True) as c:
        (tmp_path / "exists").mkdir()
        (tmp_path / "link").symlink_to(tmp_path / "exists")
        for name in [
            "../other",
            "/tmp",
            ".git",
            "nested/subdir",
            " ",
            "exists",
            "link",
        ]:
            r = c.post(
                "/api/projects", headers=HEADERS, json={"path": "~", "name": name}
            )
            assert r.status_code in (400, 409)
    for options in [{"write": False, "all_chats": True}, {"all_chats": False}]:
        with client(**options) as c:
            assert not c.get("/api/config").json()["canCreateProject"]
            assert (
                c.post(
                    "/api/projects", headers=HEADERS, json={"path": "~", "name": "new"}
                ).status_code
                == 403
            )
    assert "project/create" not in fake["calls"]
    assert not (tmp_path / "new").exists()


@pytest.mark.parametrize("registered", [True, False])
def test_open_existing_folder(fake, tmp_path, monkeypatch, registered):
    parent = tmp_path / "projects"
    path = parent / "已有 项目" / "src"
    path.mkdir(parents=True)
    (parent / ".hidden").mkdir()
    (parent / "link").symlink_to(tmp_path)
    (parent / "file").touch()
    monkeypatch.setattr(projects, "HOME", tmp_path)
    fake["cwd"] = str(path)
    fake["projects"] = [
        {"id": "unrelated", "name": "other", "roots": [{"path": str(parent)}]}
    ]
    if registered:
        fake["projects"].append(
            {"id": "original", "name": "app", "roots": [{"path": str(path)}]}
        )
    with client(all_chats=True) as c:
        root = c.post("/api/directories", json={}, headers=HEADERS).json()
        assert root["directories"] == ["已有 项目"]
        label = root["path"] + "/已有 项目/src"
        data = c.post("/api/directories", json={"path": label}, headers=HEADERS).json()
        assert data["directories"] == []
        assert "project/create" not in fake["calls"]
        for _ in range(2):
            response = c.post("/api/projects", json={"path": label}, headers=HEADERS)
            assert response.status_code == 200
            assert response.json()["name"] == ("app" if registered else "src")
        name = response.json()["name"]
        assert fake["calls"].count("project/create") == (0 if registered else 1)
        assert list(path.iterdir()) == []
    with client(all_chats=True) as c:
        assert name in c.get("/api/config").json()["projects"]
        upload = c.post(
            "/api/uploads",
            params={"project": name, "name": "x.txt"},
            content=b"hello",
            headers=HEADERS,
        )
        message = dict(payload(attachments=[upload.json()["id"]]), project=name)
        assert c.post("/api/send", json=message, headers=HEADERS).status_code == 200
        assert fake["start_params"]["cwd"] == str(path)
        assert (
            str(file_access.upload_dir(path)) in fake["turn_params"]["input"][0]["text"]
        )
        expected = next(
            p for p in fake["projects"] if p["roots"] == [{"path": str(path)}]
        )
        assert fake["start_params"]["projectId"] == expected["id"]
        c.post("/api/stop", json={"id": ID, "turn": "turn"}, headers=HEADERS)


def test_open_configured_folder_reuses_alias_after_restart(fake, tmp_path, monkeypatch):
    folder = tmp_path / "code"
    folder.mkdir()
    monkeypatch.setattr(projects, "HOME", tmp_path)
    fake["cwd"] = str(folder)
    with client(all_chats=True, project_root=folder) as c:
        assert c.get("/api/config").json()["unregistered"] == {"web": "~/code"}
        result = c.post("/api/projects", json={"path": "~/code"}, headers=HEADERS)
        assert result.json() == {"name": "web"}
    with client(all_chats=True, project_root=folder) as c:
        config = c.get("/api/config").json()
        assert config["projects"] == ["web"]
        assert not config["unregistered"]
        assert c.post("/api/send", json=payload(), headers=HEADERS).is_success
        assert fake["start_params"]["projectId"] == fake["projects"][0]["id"]
        c.post("/api/stop", json={"id": ID, "turn": "turn"}, headers=HEADERS)


def test_opened_directory_serves_documents_and_audio(fake, tmp_path, monkeypatch):
    monkeypatch.setattr(projects, "HOME", tmp_path)
    path = tmp_path / "projects" / "sample"
    docs = path / "docs"
    docs.mkdir(parents=True)
    report = docs / "交接报告.md"
    report.write_text("# 交接报告")
    params = docs / "录音参数.json"
    params.write_text("{}")
    sample = path / "样本.wav"
    sample.write_bytes(b"RIFF")
    text = (
        f"- [项目交接]({report})\n- [参数 JSON](docs/{params.name})\n- [试听]({sample})"
    )
    fake.update(
        cwd=str(path),
        items=[
            {"turnId": "t", "item": {"type": "agentMessage", "id": "m", "text": text}}
        ],
    )
    with client(all_chats=True) as c:
        c.post(
            "/api/projects", json={"path": "~/projects/sample"}, headers=HEADERS
        ).raise_for_status()
        url = f"/api/threads/{ID}"
        (item,) = c.get(url).json()["items"]
        assert item["text"] == text
        assert item["attachmentLinks"] == {
            quote(str(report)): 0,
            quote(f"docs/{params.name}"): 1,
            quote(str(sample)): 2,
        }
        for index, file in enumerate((report, params, sample)):
            assert item["attachments"][index]["name"] == file.name
            for download in (False, True):
                assert (
                    c.get(
                        url + "/media",
                        params={
                            "item": "t/m",
                            "index": index,
                            "version": item["attachmentVersion"],
                            "download": download,
                        },
                    ).content
                    == file.read_bytes()
                )


def test_personal_files_in_read_only_unregistered_chat(fake, tmp_path, monkeypatch):
    import os

    monkeypatch.setenv("AGENT_POCKET_ALL_FILES", "1")
    cwd = tmp_path / "unregistered"
    cwd.mkdir()
    report = tmp_path / "readme.md"
    report.write_bytes(b"report")
    os.mkfifo(cwd / "pipe")
    text = "[报告](../readme.md) [移除](gone.txt) [非文件](pipe)"
    fake.update(
        cwd=str(cwd),
        items=[
            {"turnId": "t", "item": {"type": "agentMessage", "id": "m", "text": text}}
        ],
    )
    url = f"/api/threads/{ID}"
    with client(all_chats=True, write=False) as c:
        item = c.get(url).json()["items"][0]
        media = url + "/media?item=t/m&version=" + item["attachmentVersion"] + "&index="
        assert c.get(media + "0").content == report.read_bytes()
        assert c.get(media + "1").status_code == 404
        assert c.get(media + "2").status_code == 422
        assert c.get(media + f"1&path={quote(str(report))}").status_code == 404
        monkeypatch.setattr(attachments, "MAX_FILE", 3)
        assert c.get(media + "0").status_code == 413
        assert c.get(media + "0&download=true").content == report.read_bytes()
        fake["items"][0]["item"]["text"] = "[变更](gone.txt)"
        assert c.get(media + "0").status_code == 409


@pytest.mark.parametrize("renamed", [False, True])
def test_explicit_outbox_documents_survive_project_rename(
    fake, tmp_path, monkeypatch, renamed
):
    monkeypatch.setattr(file_access, "STORE", tmp_path / ".store")
    monkeypatch.setattr(projects, "HOME", tmp_path)
    project = tmp_path / "game"
    project.mkdir()
    fake["cwd"] = str(project)
    folder = file_access.STORE / "outbox"
    folder.mkdir(parents=True)
    script = folder / "剧本.md"
    script.write_text("# 报捷")
    pdf = folder / "剧本.pdf"
    pdf.write_bytes(b"%PDF-")
    message = f"[原稿]( {script} ) · [排版]({pdf}) · [再读]({script})"
    fake["items"] = [
        {"turnId": "t", "item": {"type": "agentMessage", "id": "m", "text": message}}
    ]
    url = f"/api/threads/{ID}"
    with client(all_chats=True) as c:
        assert c.post(
            "/api/projects", json={"path": "~/game"}, headers=HEADERS
        ).is_success
        if renamed:
            fake["cwd"] = str(project.rename(tmp_path / "renamed"))
        (item,) = c.get(url).json()["items"]
        assert [a["name"] for a in item["attachments"]] == [script.name, pdf.name]
        assert item["text"] == message
        assert c.get(url + "/media?item=t/m&index=0").content == script.read_bytes()
        assert c.get(url + "/media?item=t/m&index=1").content == pdf.read_bytes()
        script.unlink()
        script.symlink_to(pdf)
        assert c.get(url + "/media?item=t/m&index=0").status_code == 404


def test_visualization_images_follow_thread_not_project(fake, tmp_path, monkeypatch):
    root = tmp_path / ".codex/visualizations"
    monkeypatch.setattr(file_access, "VISUALIZATIONS", root)
    day = root / "2026/12/23"
    folder = day / ID
    folder.mkdir(parents=True)
    png = (ROOT / "public/icon-192.png").read_bytes()
    paths = [folder / "phone-a.png", folder / "phone-b.png"]
    for path in paths:
        path.write_bytes(png)
    other = day / str(uuid4()) / paths[0].name
    other.parent.mkdir()
    other.write_bytes(png)
    doc = folder / "notes.md"
    doc.write_text("not an image")
    fake["cwd"] = str(tmp_path / "unregistered")
    fake["items"] = [
        {
            "turnId": "t",
            "item": {
                "type": "agentMessage",
                "id": "answer",
                "text": f"![王庭]({paths[0]})\n![钟楼]({paths[1]})\n![其他]({other})\n[文档]({doc})",
            },
        }
    ]
    url = f"/api/threads/{ID}"
    with client(all_chats=True) as c:
        (item,) = c.get(url).json()["items"]
        assert [a["name"] for a in item["attachments"]] == [p.name for p in paths]
        assert item["attachmentLinks"] == {
            str(paths[0]): 0,
            str(paths[1]): 1,
            str(other): None,
            str(doc): None,
        }
        media = url + "/media?item=t/answer&index="
        for i in (0, 1):
            assert c.get(media + str(i)).content == png
        assert c.get(media + "2").status_code == 404
        folder.rename(day / "moved")
        folder.symlink_to(other.parent, target_is_directory=True)
        assert c.get(media + "0").status_code == 404


def test_opened_project_previews_its_tool_and_reply_images(fake, tmp_path, monkeypatch):
    monkeypatch.setattr(projects, "HOME", tmp_path)
    project = tmp_path / "projects" / "game"
    project.mkdir(parents=True)
    fake["cwd"] = str(project)
    image = project / "study.png"
    png = (ROOT / "public/icon-192.png").read_bytes()
    image.write_bytes(png)
    outside = tmp_path / "other.png"
    outside.write_bytes(png)
    fake["items"] = [
        {"turnId": "t", "item": item}
        for item in [
            {"type": "imageView", "id": "seen", "path": str(image)},
            {"type": "imageView", "id": "other", "path": str(outside)},
            {"type": "agentMessage", "id": "link", "text": f"![图]({image})"},
            {"type": "agentMessage", "id": "outside", "text": f"![图]({outside})"},
        ]
    ]
    url = f"/api/threads/{ID}"
    media = url + "/media?item=t/seen&index=0"
    with client(all_chats=True) as c:
        assert c.get(media).status_code == 404
        assert c.post(
            "/api/projects", json={"path": "~/projects/game"}, headers=HEADERS
        ).is_success
        fake["busy"] = True
        items = {m["id"]: m for m in c.get(url).json()["items"]}
        assert items["t/link"]["text"] == f"![图]({image})"
        for key in ("seen", "link"):
            assert items["t/" + key]["attachments"] == [
                {"name": "study.png", "image": True}
            ]
            assert c.get(f"{url}/media?item=t/{key}&index=0").content == png
        for key in ("other", "outside"):
            assert not items["t/" + key].get("attachments")
            assert c.get(f"{url}/media?item=t/{key}&index=0").status_code == 404

    fake["busy"] = False
    with client(all_chats=True) as c:
        assert c.get(media).content == png
        project.parent.rename(tmp_path / "moved")
        project.parent.symlink_to(tmp_path / "moved", target_is_directory=True)
        assert c.get(media).status_code == 404


def test_browser_scope_and_replaced_directory(fake, tmp_path, monkeypatch):
    monkeypatch.setattr(projects, "HOME", tmp_path)
    folder = tmp_path / "folder"
    folder.mkdir()
    label = "~/folder"
    for options in [{"write": False, "all_chats": True}, {"all_chats": False}]:
        with client(**options) as c:
            assert (
                c.post("/api/directories", json={}, headers=HEADERS).status_code == 403
            )
            assert (
                c.post(
                    "/api/projects", json={"path": label}, headers=HEADERS
                ).status_code
                == 403
            )
    with client(all_chats=True) as c:
        assert c.post(
            "/api/directories", json={"path": label}, headers=HEADERS
        ).is_success
        opened = c.post("/api/projects", json={"path": label}, headers=HEADERS).json()
        folder.rename(tmp_path / ".hidden")
        folder.symlink_to(tmp_path / ".hidden")
        for name in [label, "~/.hidden", "~/../", "/tmp"]:
            r = c.post("/api/directories", json={"path": name}, headers=HEADERS)
            assert r.status_code in (400, 409)
            r = c.post("/api/projects", json={"path": name}, headers=HEADERS)
            assert r.status_code in (400, 409)
        msg = dict(payload(), project=opened["name"])
        assert c.post("/api/send", json=msg, headers=HEADERS).status_code == 409
        assert "thread/start" not in fake["calls"]


def test_project_refresh_and_existing_folders(fake, tmp_path, monkeypatch):
    monkeypatch.setattr(projects, "HOME", tmp_path)
    root = tmp_path / "projects"
    path = root / "World of Numbers"
    path.mkdir(parents=True)
    (root / "other").mkdir()
    (root / ".private").mkdir()
    (root / "link").symlink_to(path)
    with client(all_chats=True) as c:
        config = c.get("/api/config").json()
        label = "~/projects/World of Numbers"
        assert set(config["availableDirectories"]) == {label, "~/projects/other"}
        fake["projects"] = [
            {"id": "desktop", "name": "Numbers", "roots": [{"path": str(path)}]}
        ]
        fresh = c.get("/api/config?refreshProjects=true").json()
        assert fresh["projectPaths"]["Numbers"] == label
        assert fresh["availableDirectories"] == ["~/projects/other"]
        result = c.post("/api/projects", json={"path": label}, headers=HEADERS)
        assert result.json()["name"] == "Numbers"
        assert "project/create" not in fake["calls"]


def test_remove_project_keeps_folder_and_can_reopen(fake, tmp_path, monkeypatch):
    monkeypatch.setattr(projects, "HOME", tmp_path)
    folder = tmp_path / "code"
    folder.mkdir()
    file = folder / "notes.txt"
    file.write_text("keep")
    fake["projects"] = [{"id": "old", "name": "code", "roots": [{"path": str(folder)}]}]
    fake["cwd"] = str(folder)
    options = {"all_chats": True, "project_root": folder, "project_ids": {"web": "old"}}
    url = "/api/projects/remove"
    with client(**options) as c:
        config = c.get("/api/config").json()
        target = {
            "path": "~/code",
            "projectId": config["projectIds"]["web"],
            "confirmed": True,
        }
        result = c.post(url, json=target, headers=HEADERS)
        assert result.is_success and not result.json()["projects"]
        assert not fake["projects"] and file.read_text() == "keep"
        assert c.get("/api/threads/" + ID).is_success
    with client(**options) as c:
        config = c.get("/api/config").json()
        assert not config["projects"] and "~/code" in config["availableDirectories"]
        assert c.post(
            "/api/projects", json={"path": "~/code"}, headers=HEADERS
        ).is_success
        assert c.post(url, json=target, headers=HEADERS).status_code == 409
        assert fake["projects"]
        assert file.read_text() == "keep"


def test_remove_requires_confirmed_single_project(fake, tmp_path, monkeypatch):
    monkeypatch.setattr(projects, "HOME", tmp_path)
    folder = tmp_path / "code"
    folder.mkdir()
    root = {"path": str(folder)}
    entry = {"id": "id", "name": "code", "roots": [root]}
    fake["projects"] = [entry]
    url = "/api/projects/remove"
    target = {"path": "~/code", "projectId": "id", "confirmed": True}
    for options in ({"write": False, "all_chats": True}, {"all_chats": False}):
        with client(**options) as c:
            assert c.post(url, json=target, headers=HEADERS).status_code == 403
    with client(all_chats=True) as c:
        assert (
            c.post(url, json=dict(target, confirmed=False), headers=HEADERS).status_code
            == 400
        )
        for entries in [
            [dict(entry, roots=[root, {"path": str(tmp_path / "elsewhere")}])],
            [entry, dict(entry, id="another")],
            [dict(entry, roots=[{"path": str(tmp_path / "moved")}])],
        ]:
            fake["projects"] = entries
            assert c.post(url, json=target, headers=HEADERS).status_code == 409
        assert "project/delete" not in fake["calls"]
        fake.update(projects=[entry], reject_delete=True)
        assert c.post(url, json=target, headers=HEADERS).status_code == 502
        assert (
            c.get("/api/config?refreshProjects=true").json()["projectIds"]["code"]
            == "id"
        )


def test_trash_confirmed_project_and_restore_files(fake, tmp_path, monkeypatch):
    monkeypatch.setattr(projects, "HOME", tmp_path)
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / ".local/share"))
    path = tmp_path / "projects" / "测试 目录"
    path.mkdir(parents=True)
    (path / ".hidden").write_text("保留内容")
    trash = tmp_path / ".local/share/Trash"
    label = "~/projects/测试 目录"
    url = "/api/directories/trash"
    with client(all_chats=True) as c:
        c.post(
            "/api/projects", json={"path": label}, headers=HEADERS
        ).raise_for_status()
        assert c.get("/api/config").json()["projectPaths"] == {path.name: label}
        target = c.post(
            "/api/directories", json={"path": label}, headers=HEADERS
        ).json()["trash"]
        assert (
            c.post(url, json=dict(target, confirmed=False), headers=HEADERS).status_code
            == 400
        )
        assert path.is_dir()
        data = dict(target, confirmed=True)
        result = c.post(url, json=data, headers=HEADERS)
        assert result.json()["projects"] == ["web"]
        assert not fake["projects"] and not path.exists()
        assert "thread/archive" not in fake["calls"]
        (info,) = (trash / "info").iterdir()
        lines = info.read_text().splitlines()
        original = unquote(next(line[5:] for line in lines if line.startswith("Path=")))
        assert original == str(path)
        (trash / "files" / info.stem).rename(original)
        assert (path / ".hidden").read_text() == "保留内容"
        # A stale confirmation must not move a restored directory a second time.
        assert c.post(url, json=data, headers=HEADERS).status_code == 409
        assert path.is_dir()


def test_trash_startup_project_and_restart(fake, tmp_path, monkeypatch):
    monkeypatch.setattr(projects, "HOME", tmp_path)
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / ".local/share"))
    folder = tmp_path / "projects" / "agent-pocket"
    folder.mkdir(parents=True)
    monkeypatch.setattr(projects, "__file__", str(folder / "projects.py"))
    label = "~/projects/agent-pocket"
    fake["projects"] = [
        {"name": "web", "id": "original", "roots": [{"path": str(folder)}]}
    ]
    options = {
        "all_chats": True,
        "project_root": folder,
        "project_ids": {"web": "original"},
    }
    with client(**options) as c:
        assert c.get("/api/config").json()["projectPaths"] == {"web": label}
        target = c.post(
            "/api/directories", json={"path": label}, headers=HEADERS
        ).json()["trash"]
        assert target["projectId"] == "original"
        result = c.post(
            "/api/directories/trash",
            json=dict(target, confirmed=True),
            headers=HEADERS,
        ).json()
        assert not result["projects"] and not result["projectPaths"]
        assert not fake["projects"] and not folder.exists()
    with client(**options) as c:
        assert not c.get("/api/config").json()["projects"]
        (trashed,) = (tmp_path / ".local/share/Trash/files").iterdir()
        trashed.rename(folder)
        c.post(
            "/api/projects", json={"path": label}, headers=HEADERS
        ).raise_for_status()
    with client(**options) as c:
        target = c.post(
            "/api/directories", json={"path": label}, headers=HEADERS
        ).json()["trash"]
        assert target["projectId"] == fake["projects"][0]["id"] != "original"


def test_trash_boundaries_and_active_descendant(fake, tmp_path, monkeypatch):
    monkeypatch.setattr(projects, "HOME", tmp_path)
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / ".local/share"))
    path = tmp_path / "work"
    path.mkdir()
    fixed = tmp_path / "service" / "app"
    fixed.mkdir(parents=True)
    url = "/api/directories/trash"
    with client(all_chats=True, project_root=fixed) as c:

        def browse(label):
            return c.post(
                "/api/directories", headers=HEADERS, json={"path": label}
            ).json()

        target = dict(browse("~/work")["trash"], confirmed=True)
        assert "trash" not in browse("~")
        assert (
            c.post(url, json=dict(target, path="~"), headers=HEADERS).status_code == 409
        )
        assert "trash" in browse("~/service/app")
        fake.update(busy=True, cwd=str(path / "sub"))
        assert c.post(url, json=target, headers=HEADERS).status_code == 409
        fake["busy"] = False
        path.rename(tmp_path / "old")
        path.mkdir()
        assert c.post(url, json=target, headers=HEADERS).status_code == 409
        path.rmdir()
        path.symlink_to(tmp_path / "old")
        assert c.post(url, json=target, headers=HEADERS).status_code == 409
        assert (tmp_path / "old").is_dir()
    for options in [{"write": False, "all_chats": True}, {"all_chats": False}]:
        with client(**options) as c:
            assert c.post(url, json=target, headers=HEADERS).status_code == 403
    assert "project/delete" not in fake["calls"]


def test_trash_rechecks_project_ownership_after_confirmation(
    fake, tmp_path, monkeypatch
):
    monkeypatch.setattr(projects, "HOME", tmp_path)
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / ".local/share"))
    path = tmp_path / "work"
    (path / "nested").mkdir(parents=True)
    root = {"path": str(path)}
    project = {"id": "original", "name": "work", "roots": [root]}
    fake["projects"] = [project]
    with client(all_chats=True) as c:
        target = c.post(
            "/api/directories", headers=HEADERS, json={"path": "~/work"}
        ).json()["trash"]
        other = dict(project, id="other")
        nested = {"path": str(path / "nested")}
        for entries in (
            [project, dict(other, roots=[nested])],
            [project, other],
            [dict(project, roots=[root, {"path": str(tmp_path / "elsewhere")}])],
            [other],
        ):
            fake["projects"] = entries
            response = c.post(
                "/api/directories/trash",
                headers=HEADERS,
                json=dict(target, confirmed=True),
            )
            assert response.status_code == 409
            assert path.is_dir()
    assert "project/delete" not in fake["calls"]


def test_trash_unregistered_and_partial_delete(fake, tmp_path, monkeypatch):
    monkeypatch.setattr(projects, "HOME", tmp_path)
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / ".local/share"))
    fake["reject_delete"] = True
    with client(all_chats=True) as c:
        for parent in ("one", "two"):
            folder = tmp_path / parent / "empty"
            folder.mkdir(parents=True)
            data = {"path": f"~/{parent}/empty"}
            if parent == "two":
                c.post("/api/projects", json=data, headers=HEADERS).raise_for_status()
            target = c.post("/api/directories", json=data, headers=HEADERS).json()[
                "trash"
            ]
            result = c.post(
                "/api/directories/trash",
                headers=HEADERS,
                json=dict(target, confirmed=True),
            )
            assert result.json()["projects"] == ["web"]
            assert ("warning" in result.json()) == (parent == "two")
        assert len(list((tmp_path / ".local/share/Trash/files").iterdir())) == 2
        assert fake["calls"].count("project/delete") == 1


def test_folder_creation_in_place_and_same_basename(fake, tmp_path, monkeypatch):
    monkeypatch.setattr(projects, "HOME", tmp_path)
    first = tmp_path / "a" / "src"
    first.mkdir(parents=True)
    (tmp_path / "b").mkdir()
    with client(all_chats=True) as c:

        def select(**args):
            return c.post("/api/projects", json=args, headers=HEADERS)

        assert select(path="~/a/src").json()["name"] == "src"
        other = select(path="~/b", name="src").json()["name"]
        assert other != "src"
        assert (tmp_path / "b/src").is_dir()
        assert select(path="~/b", name="src").status_code == 409
        assert select(path="~/b/src").json()["name"] == other
        assert fake["calls"].count("project/create") == 2
    with client(all_chats=True) as c:
        for path, name in [("~/a/src", "src"), ("~/b/src", other)]:
            r = c.post("/api/directories", json={"path": path}, headers=HEADERS)
            assert r.json()["project"] == name


def test_parallel_cli_terminal_and_history_use_same_ids(fake):
    command = 'for job in "检查接口" "检查样式"; do codex exec "$job" & done; wait'
    fake["terminals"] = [{"itemId": "helper", "command": command}]
    url = f"/api/threads/{ID}"
    with client(write=False) as c:
        tasks = c.get(url).json()["thread"]["tasks"]
        assert [t["preview"] for t in tasks] == ["检查接口", "检查样式"]
        second = url + "/agent?task=" + tasks[1]["id"] + "&turn=turn"
        assert c.get(second).json()["input"] == "检查样式"
        fake["terminals"] = []
        item = {
            "id": "helper",
            "command": command,
            "type": "commandExecution",
            "status": "completed",
        }
        fake["items"] = [{"turnId": "turn", "item": item}]
        group = c.get(url).json()["items"][0]["batch"]
        assert [t["id"] for t in group] == [t["id"] for t in tasks]
        assert c.get(second).json()["input"] == "检查样式"
        assert c.get(second.replace("batch/1/", "batch/2/")).status_code == 404
        assert c.get(second.replace("turn=turn", "turn=other")).status_code == 404


def test_recorded_pictures_follow_tool_and_reply_without_access_to_disk(fake, tmp_path):
    import base64

    fake["cwd"] = str(tmp_path / "unregistered")
    rollout.SESSIONS.mkdir()
    log = rollout.SESSIONS / f"rollout-2026-12-24-{ID}.jsonl"
    fake["path"] = str(log)
    outside = tmp_path / "other project.png"
    outside.write_bytes(b"changed on disk")
    original = [b"\x89PNG\r\n\x1a\n" + bytes([i]) for i in (1, 2)]
    paths = [outside, tmp_path / "gone.png"]
    items = [
        {"id": "one", "type": "imageView", "path": str(paths[0])},
        {"id": "two", "type": "imageView", "path": str(paths[1])},
        {"id": "reply", "type": "agentMessage", "text": f"![旧图]({outside})"},
    ]
    fake["items"] = [{"turnId": "t", "item": i} for i in items]
    fake["items"].append({"turnId": "another", "item": items[-1]})

    def event(item):
        return {
            "type": "event_msg",
            "payload": {
                "type": "item_completed",
                "thread_id": ID,
                "turn_id": "t",
                "item": item,
            },
        }

    def response(**p):
        return {"type": "response_item", "payload": p}

    rows = [
        response(type="custom_tool_call", name="exec", call_id="call"),
        *[
            event(dict(item, type="ImageView", path=path.as_uri()))
            for item, path in zip(items[:2], paths)
        ],
    ]
    output = response(
        type="custom_tool_call_output",
        call_id="call",
        output=[
            {
                "type": "input_image",
                "image_url": "data:image/png;base64," + base64.b64encode(b).decode(),
            }
            for b in original
        ],
    )
    log.write_text(
        "".join(json.dumps(row) + "\n" for row in rows) + json.dumps(output)[:-1]
    )
    url = f"/api/threads/{ID}"
    with client(all_chats=True) as c:

        def media(key):
            return c.get(url + "/media", params={"item": key, "index": 0})

        assert media("t/one").status_code == 404
        with log.open("a") as f:
            f.write(
                "}\n" + json.dumps(event(dict(items[-1], type="AgentMessage"))) + "\n"
            )
        page = {m["id"]: m for m in c.get(url).json()["items"]}
        assert page["t/one"]["attachments"] == [{"image": True, "name": outside.name}]
        assert page["t/reply"]["text"] == items[-1]["text"]
        assert media("t/one").content == media("t/reply").content == original[0]
        assert media("t/two").content == original[1]
        assert media("another/reply").status_code == 404

        import asyncio
        from unittest.mock import AsyncMock

        rpc = AsyncMock()
        rpc.event.side_effect = [
            *[
                {
                    "method": "item/completed",
                    "params": {"threadId": ID, "turnId": "t", "item": i},
                }
                for i in items
            ],
            {
                "method": "turn/completed",
                "params": {"threadId": ID, "turn": {"id": "t"}},
            },
        ]
        seen = []
        asyncio.run(
            bridge.stream(
                rpc,
                ID,
                "t",
                seen.append,
                scope=file_access.Scope(tmp_path / "unregistered", ID),
                path=log,
            )
        )
        assert seen == [page["t/" + i["id"]] for i in items]
        log.unlink()
        assert media("t/one").status_code == 404


def test_unmatched_tool_outputs_are_not_previewed(fake, tmp_path):
    fake["cwd"] = str(tmp_path / "unregistered")
    rollout.SESSIONS.mkdir()
    log = rollout.SESSIONS / f"rollout-test-{ID}.jsonl"
    fake["path"] = str(log)
    path = str(tmp_path / "not-published.png")
    fake["items"] = [
        {"turnId": "t", "item": {"id": "seen", "type": "imageView", "path": path}}
    ]
    url = f"/api/threads/{ID}"
    image = {"type": "input_image", "image_url": "data:image/png;base64,iVBORw0KGgo="}
    with client(all_chats=True) as c:
        for tid, call, count in [
            (ID, "wrong", 1),
            (ID, "same", 2),
            (str(uuid4()), "same", 1),
        ]:
            rows = [
                {
                    "type": "response_item",
                    "payload": {
                        "type": "custom_tool_call",
                        "name": "exec",
                        "call_id": "same",
                    },
                },
                {
                    "type": "event_msg",
                    "payload": {
                        "type": "item_completed",
                        "thread_id": tid,
                        "turn_id": "t",
                        "item": {"type": "ImageView", "id": "seen", "path": path},
                    },
                },
                {
                    "type": "response_item",
                    "payload": {
                        "type": "custom_tool_call_output",
                        "call_id": call,
                        "output": [image] * count,
                    },
                },
            ]
            with log.open("a") as f:
                for row in rows:
                    f.write(json.dumps(row) + "\n")
            assert c.get(url).json()["items"][0]["imageUnavailable"]
            assert c.get(url + "/media?item=t/seen&index=0").status_code == 404


def test_process_report_replaces_only_the_matching_worker(fake, cli_worker):
    proc = cli_worker(51, "pool")
    (proc / "cwd").symlink_to(ROOT)
    folder = file_access.STORE / "agent-reports"
    folder.mkdir(parents=True)
    report = {
        "id": "lane1",
        "parent": "t/answer",
        "title": "第 1 路",
        "name": "Flash",
        "status": "inProgress",
        "process": "proc/51-10/pool",
    }
    (folder / f"{ID}.json").write_text(json.dumps([report]))
    with client() as c:
        url = f"/api/threads/{ID}"
        (task,) = c.get(url).json()["thread"]["tasks"]
        assert task["id"] == "report/lane1" and task["reportTurn"] == "t"
        assert task["preview"] == "第 1 路" and task["startedAtMs"]
        (proc / "stat").write_text("51 (codex) " + "0 " * 19 + "20")
        (other,) = c.get(url).json()["thread"]["tasks"]
        assert other["id"] == "proc/51-20/pool"


def test_detached_reports_survive_parent_completion(fake, tmp_path, monkeypatch):
    monkeypatch.setattr(file_access, "STORE", tmp_path)
    folder = tmp_path / "agent-reports"
    folder.mkdir()
    path = folder / f"{ID}.json"
    task = {
        "id": "job",
        "parent": "t/answer",
        "title": "溪石路面",
        "name": "Flash",
        "status": "inProgress",
        "input": "模型任务",
        "output": "",
    }
    fake["items"] = [
        {
            "turnId": "t",
            "item": {"type": "agentMessage", "id": "answer", "text": "交件记录"},
        }
    ]
    path.write_text(json.dumps([task]))
    url = f"/api/threads/{ID}"
    with client() as c:
        assert c.get(url).json()["thread"]["tasks"][0]["id"] == "report/job"
        task.update(status="completed", output="交件完成")
        path.write_text(json.dumps([task]))
        page = c.get(url).json()
        assert not page["thread"].get("tasks")
        assert "交件完成" not in str(page)
        entry = page["items"][0]["agentReports"][0]
        detail = url + "/agent?task=" + entry["agentId"]
        assert c.get(detail + "&turn=t").json()["output"] == "交件完成"
        assert c.get(detail + "&turn=wrong").status_code == 404
        fake["items"] = []
        assert c.get(detail + "&turn=t").status_code == 404


def test_explicit_delivery_is_scoped_and_keeps_original_download(
    fake, tmp_path, monkeypatch
):
    monkeypatch.setattr(file_access, "STORE", tmp_path / ".store")
    fake["cwd"] = str(tmp_path / "another")
    path = tmp_path / "outside" / "画册.html"
    path.parent.mkdir()
    path.write_bytes(b"current file is not authorized")
    fake["items"] = [
        {
            "turnId": "t",
            "item": {
                "type": "agentMessage",
                "id": "m",
                "text": f"[画册]({path}) [再读]({path})",
            },
        }
    ]
    other = file_access.delivery_path(str(uuid4()), path)
    other.parent.mkdir(parents=True)
    other.write_bytes(b"other thread")
    url = f"/api/threads/{ID}"
    media = url + "/media?item=t/m&index=0"
    with client(all_chats=True) as c:
        assert c.get(media).status_code == 404
        copy = file_access.delivery_path(ID, path)
        copy.parent.mkdir()
        copy.write_bytes(b"delivered original")
        preview = copy.with_suffix(".preview")
        preview.write_bytes(b"static preview")
        item = c.get(url).json()["items"][0]
        assert item["attachmentLinks"] == {quote(str(path)): 0}
        assert len(item["attachments"]) == 1
        assert c.get(media).content == b"static preview"
        assert c.get(media + "&download=true").content == b"delivered original"
        preview.unlink()
        assert c.get(media).content == b"delivered original"
        copy.unlink()
        copy.symlink_to(path)
        assert c.get(media).status_code == 404


def test_removed_delivery_cannot_shift_link_to_a_different_file(fake, tmp_path):
    fake["cwd"] = str(tmp_path / "project")
    original = tmp_path / "elsewhere"
    paths = [original / subdir / "report.md" for subdir in ("first", "second")]
    copies = [file_access.delivery_path(ID, path) for path in paths]
    copies[0].parent.mkdir(parents=True)
    for i, path in enumerate(copies):
        path.write_text(str(i))
    text = f"[甲]({paths[0]}) 和 [乙]({paths[1]})"
    fake["items"] = [
        {"turnId": "t", "item": {"type": "agentMessage", "id": "reply", "text": text}}
    ]
    url = f"/api/threads/{ID}"
    with client(all_chats=True) as c:

        def version():
            return c.get(url).json()["items"][0]["attachmentVersion"]

        query = {"item": "t/reply", "index": 0, "version": version()}
        assert c.get(url + "/media", params=query).text == "0"
        copies[0].unlink()
        for download in (True, False):
            stale = c.get(url + "/media", params=dict(query, download=download))
            assert stale.status_code == 409
            assert "content-disposition" not in stale.headers
        assert c.get(url + "/media", params=dict(query, version=version())).text == "1"
