"""Exercise the optional config against an isolated, already running tmux."""

import os
import shutil
import subprocess
from pathlib import Path
from uuid import uuid4

import pytest


@pytest.mark.skipif(not shutil.which("tmux"), reason="optional tmux integration")
def test_new_session_uses_its_own_codex_ids(tmp_path):
    config = Path(__file__).resolve().parents[1] / "scripts/agent-pocket.tmux.conf"
    socket = f"pocket-test-{uuid4()}"
    ids = {
        "CODEX_THREAD_ID": "child",
        "CODEX_SESSION_ID": "root",
        "CODEX_TOOL_CALL_ID": "call",
    }

    def tmux(*args, **scope):
        return subprocess.check_output(
            ["tmux", "-L", socket, "-f", "/dev/null", *args],
            env={"PATH": os.environ["PATH"], "HOME": str(tmp_path), **scope},
            text=True,
        )

    tmux("new-session", "-d", "-s", "first", "sleep 30", **dict.fromkeys(ids, "old"))
    try:
        tmux("source-file", config)
        tmux("new-session", "-d", "-s", "next", "sleep 30", **ids)
        values = tmux("show-environment", "-t", "next").splitlines()
        for key, value in ids.items():
            assert f"{key}={value}" in values
        tmux("new-session", "-d", "-s", "plain", "sleep 30")
        values = tmux("show-environment", "-t", "plain").splitlines()
        for key in ids:
            assert f"-{key}" in values
    finally:
        tmux("kill-server")
