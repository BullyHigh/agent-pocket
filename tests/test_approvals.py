import asyncio
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException

from approvals import COMMAND, MCP, PATCH, PERMISSIONS, QUESTION, Inbox


def request(method, **params):
    return {
        "method": method,
        "id": 0,
        "params": {"turnId": "t", "itemId": "i", **params},
    }


def test_permission_approval_only_returns_requested_profile():
    inbox = Inbox("t")
    rpc = AsyncMock()
    profile = {
        "network": {"enabled": True},
        "fileSystem": {"read": ["/data"], "write": None},
    }
    inbox.observe(rpc, request(PERMISSIONS, permissions=profile))
    (info,) = inbox.summaries()
    assert "/data" in info["permissions"] and "网络" in info["permissions"]
    asyncio.run(inbox.respond(info["id"], "turn", {"write": "/"}))
    rpc.send.assert_awaited_once_with(
        id=0, result={"permissions": profile, "scope": "turn"}
    )


def test_patch_details_and_external_resolution():
    inbox = Inbox("t")
    rpc = AsyncMock()
    inbox.observe(rpc, request(PATCH))
    assert "accept" not in inbox.summaries()[0]["decisions"]
    inbox.observe(rpc, {"method": "serverRequest/resolved", "params": {"requestId": 0}})
    assert not inbox.summaries()
    change = {
        "path": "old",
        "diff": "+example",
        "kind": {"type": "update", "move_path": "new"},
    }
    inbox.observe(
        rpc,
        {
            "method": "item/started",
            "params": {
                "turnId": "t",
                "item": {"type": "fileChange", "id": "i", "changes": [change]},
            },
        },
    )
    inbox.observe(rpc, request(PATCH))
    (info,) = inbox.summaries()
    assert "old → new" in info["patch"] and "+example" in info["patch"]
    assert "accept" in info["decisions"]
    inbox.observe(
        rpc,
        {"method": "item/completed", "params": {"turnId": "t", "item": {"id": "i"}}},
    )
    with pytest.raises(HTTPException):
        asyncio.run(inbox.respond(info["id"], "accept", {}))
    rpc.send.assert_not_awaited()


def test_question_answer_validation_and_routing():
    inbox = Inbox("t")
    rpc = AsyncMock()
    inbox.observe(
        rpc, request(QUESTION, questions=[{"id": "which", "question": "目标目录"}])
    )
    (info,) = inbox.summaries()
    with pytest.raises(HTTPException):
        asyncio.run(inbox.respond(info["id"], "answer", {"different": "value"}))
    asyncio.run(inbox.respond(info["id"], "answer", {"which": "example"}))
    rpc.send.assert_awaited_once_with(
        id=0, result={"answers": {"which": {"answers": ["example"]}}}
    )


def test_network_approval_and_unknown_mcp_challenge():
    inbox = Inbox("t")
    rpc = AsyncMock()
    inbox.observe(rpc, request(COMMAND, turnId="old", command="test"))
    assert not inbox.pending
    inbox.observe(
        rpc,
        request(
            COMMAND,
            networkApprovalContext={"host": "example.org", "protocol": "https"},
            availableDecisions=["acceptForSession", "decline"],
        ),
    )
    (info,) = inbox.summaries()
    assert "example.org" in info["network"]
    asyncio.run(inbox.respond(info["id"], "acceptForSession", {}))
    rpc.send.assert_awaited_once_with(id=0, result={"decision": "acceptForSession"})
    inbox.observe(
        rpc, request(MCP, mode="openai/userVerification", challenge="private")
    )
    (info,) = inbox.summaries()
    assert info["decisions"] == ["decline"] and "private" not in str(info)
