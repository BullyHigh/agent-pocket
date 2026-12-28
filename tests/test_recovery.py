import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

import bridge
from projection import MODEL_CONNECTION_ERROR
from recovery import Check, NetworkChecks


def event(method, **params):
    return {"method": method, "params": {"threadId": "chat", "turnId": "t", **params}}


@pytest.mark.parametrize("waiting", ["quiet", "approval", "tool", "lost_failure"])
def test_quiet_turn_checks_the_same_turn_only(monkeypatch, waiting):
    monkeypatch.setattr(bridge, "STATUS_CHECK_SECONDS", 0.01)

    async def run():
        rpc = AsyncMock()
        inbox = SimpleNamespace(pending=waiting == "approval", observe=Mock())
        if waiting == "tool":
            command = {"id": "a", "type": "commandExecution", "command": "pytest"}
            rpc.events = [event("item/started", item=command)]
        else:
            rpc.events = []

        async def next_event():
            if rpc.events:
                return rpc.events.pop()
            await asyncio.Event().wait()

        rpc.event.side_effect = next_event
        old = {"id": "t", "status": "inProgress"}
        failed = {
            "status": "failed",
            "error": {"codexErrorInfo": "httpConnectionFailed"},
        }
        if waiting == "lost_failure":
            old.update(failed)
        rpc.call.side_effect = [
            {"data": [old]},
            {"data": [dict(failed, id="other")]},
        ]
        check = Mock()
        await asyncio.wait_for(
            bridge.stream(rpc, "chat", "t", lambda _: None, inbox, diagnose=check), 1
        )
        assert check.call_count == int(waiting in ("quiet", "lost_failure"))

    asyncio.run(run())


def test_unrelated_errors_do_not_trigger_recovery():
    rpc = AsyncMock()
    rpc.event.side_effect = [
        event(
            "error", turnId="another", error={"codexErrorInfo": "httpConnectionFailed"}
        ),
        event("error", error={"codexErrorInfo": "rateLimitExceeded"}),
        event("turn/completed", turn={"id": "t", "status": "completed"}),
    ]
    check = Mock()
    asyncio.run(bridge.stream(rpc, "chat", "t", lambda _: None, diagnose=check))
    check.assert_not_called()


def test_retry_and_final_failure_share_host_check(tmp_path):
    async def run():
        calls = []
        path = str(tmp_path / "host.sock")

        async def helper(reader, writer):
            calls.append(True)
            writer.write(b"connecting\nrestored\n")
            writer.close()

        checks = NetworkChecks(path)
        async with await asyncio.start_unix_server(helper, path):
            rpc = AsyncMock()
            failure = {"codexErrorInfo": "responseStreamDisconnected"}
            rpc.event.side_effect = [
                event("error", error=failure, willRetry=True),
                event(
                    "turn/completed",
                    turn={"id": "t", "status": "failed", "error": failure},
                ),
            ]
            await bridge.stream(
                rpc,
                "chat",
                "t",
                lambda _: None,
                diagnose=lambda: checks.start("chat", "t"),
            )
            await asyncio.wait_for(checks.task, 1)
            assert len(calls) == 1
            page = {
                "id": "chat",
                "latest": "t",
                "state": "failed",
                "replyError": MODEL_CONNECTION_ERROR,
            }
            other = dict(page, latest="different")
            checks.annotate(page)
            assert "已连接" in page["replyError"] and "未自动重发" in page["replyError"]
            checks.annotate(other)
            assert other["replyError"] == MODEL_CONNECTION_ERROR

    asyncio.run(run())


def test_new_failure_after_a_completed_check_gets_a_fresh_result(monkeypatch):
    results = iter(["restored", "offline", "vpn-present"])

    async def probe(self, path):
        self.status = next(results)

    monkeypatch.setattr(Check, "run", probe)

    async def run():
        checks = NetworkChecks("/unused")
        for tid, turn, hint in [
            ("one", "t1", "已连接"),
            ("two", "t2", "网络异常"),
            ("two", "t3", "仍无法访问"),
        ]:
            checks.start(tid, turn)
            await checks.task
            page = {"id": tid, "latest": turn, "state": "active"}
            checks.annotate(page)
            assert hint in page["networkHint"]

    asyncio.run(run())
