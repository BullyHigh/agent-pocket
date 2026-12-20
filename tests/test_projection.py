import pytest

from projection import cli_detail, command_detail, project_item, terminal_task


def test_user_message_extracts_text_only():
    item = {
        "id": "u1",
        "type": "userMessage",
        "content": [
            {"type": "text", "text": "第一段"},
            {"type": "text", "text": "第二段"},
            {"type": "image", "url": "https://example.com/a.png"},
        ],
    }
    assert project_item(item) == {
        "id": "u1",
        "role": "user",
        "text": "第一段\n第二段",
    }


def test_agent_message_phase_is_optional():
    assert project_item(
        {"id": "a1", "type": "agentMessage", "text": "好了", "phase": "final_answer"}
    ) == {
        "id": "a1",
        "role": "assistant",
        "text": "好了",
        "phase": "final_answer",
    }
    assert project_item({"id": "a2", "type": "agentMessage", "text": "稍等"}) == {
        "id": "a2",
        "role": "assistant",
        "text": "稍等",
    }


def test_command_execution_is_short_activity_without_output():
    item = {
        "id": "c1",
        "type": "commandExecution",
        "command": "pytest -q",
        "cwd": "/repo",
        "aggregatedOutput": "top secret output",
        "exitCode": 0,
    }
    out = project_item(item)
    assert out == {
        "id": "c1",
        "role": "activity",
        "text": "执行命令",
        "detail": "pytest",
        "hasCommand": True,
    }
    assert "top secret output" not in str(out)


def test_file_change_lists_file_names_not_diffs():
    item = {
        "id": "f1",
        "type": "fileChange",
        "changes": [
            {"path": "src/app.py", "kind": {"type": "update"}, "diff": "-old\n+new"},
            {"path": "tests/test_app.py", "kind": {"type": "add"}, "diff": "+pass"},
        ],
    }
    out = project_item(item)
    assert out["role"] == "activity"
    assert out["text"] == "修改文件"
    assert out["detail"] == "app.py, test_app.py"
    assert "-old" not in str(out)


def test_search_and_tool_calls_become_activity():
    assert project_item(
        {"id": "s1", "type": "webSearch", "query": "codex app server"}
    ) == {
        "id": "s1",
        "role": "activity",
        "text": "网页搜索",
    }
    assert project_item(
        {
            "id": "t1",
            "type": "mcpToolCall",
            "server": "github",
            "tool": "search_issues",
            "arguments": {"token": "hidden"},
        }
    ) == {
        "id": "t1",
        "role": "activity",
        "text": "调用工具",
        "detail": "github.search_issues",
    }


@pytest.mark.parametrize(
    "item",
    [
        {"id": "r1", "type": "reasoning", "summary": ["thinking"]},
        {"id": "y1", "type": "systemMessage", "text": "system"},
        {"id": "o1", "type": "functionCallOutput", "name": "ls", "output": "raw"},
        {"id": "x1", "type": "mystery", "text": "?"},
        {"type": "userMessage", "content": []},
        {"id": "", "type": "agentMessage", "text": "hi"},
        {"id": None, "type": "agentMessage", "text": "hi"},
    ],
)
def test_hidden_or_invalid_items_are_skipped(item):
    assert project_item(item) is None


def test_detail_redacts_credentials():
    out = project_item(
        {
            "id": "c2",
            "type": "commandExecution",
            "command": "curl -H 'Authorization: Bearer sk-abcdef1234567890' https://x",
        }
    )
    assert "sk-abcdef1234567890" not in out["detail"]
    assert out["detail"] == "curl"


def test_only_expected_keys_are_returned():
    allowed = {"id", "role", "text", "detail", "phase", "hasCommand"}
    out = project_item({"id": "c3", "type": "commandExecution", "command": "ls"})
    assert set(out) <= allowed


def test_command_details_keep_lines_and_mask_secrets():
    script = "pytest " + "long_name_" * 20 + "\necho done"
    item = {
        "type": "commandExecution",
        "id": "c",
        "command": "/bin/bash -lc '" + script + "'",
        "aggregatedOutput": "\x1b[31mfailed\x1b[0m\nTOKEN=abc123\nAuthorization: Basic aGVsbG8=\n"
        '  {"password": "danger here"}\nlast line\n',
        "exitCode": 1,
        "durationMs": 0,
        "cwd": "/private",
    }
    assert project_item(item)["detail"] == "pytest"
    detail = command_detail(item)
    assert detail["command"] == script and detail["output"].startswith("failed\n")
    assert detail["exitCode"] == 1 and detail["durationMs"] == 0
    assert detail["output"].endswith("\nlast line\n")
    for secret in ["abc123", "aGVsbG8=", "danger", "/private"]:
        assert secret not in str(detail)
    item.update(command="curl --token very-private", aggregatedOutput=None)
    assert "very-private" not in command_detail(item)["command"]
    assert command_detail(item)["output"] == ""


@pytest.mark.parametrize(
    "cmd",
    [
        "printenv EXAMPLE",
        "/bin/bash -lc 'printenv EXAMPLE'",
        "/usr/bin/printenv EXAMPLE | head",
        "env -0",
    ],
)
def test_environment_dumps_hide_unstructured_values(cmd):
    record = {"command": cmd, "aggregatedOutput": "opaque-test-value"}
    assert "opaque-test-value" not in command_detail(record)["output"]


@pytest.mark.parametrize(
    "command",
    [
        "echo ok # setup\nenv -i X=1 codex exec -p deepseek -s read-only inspect",
        "grep '#todo' file && codex exec -p deepseek -s read-only inspect",
        "d=/tmp/log; codex exec --ephemeral -p deepseek --sandbox read-only 'inspect'",
        "cd /project && exec /bin/codex exec --profile=deepseek -s read-only 'inspect'",
        "/bin/bash -lc 'set -e\ncodex exec --profile deepseek -s read-only inspect'",
    ],
)
def test_running_cli_agent_matches_background_terminal(command, monkeypatch, tmp_path):
    monkeypatch.setenv("CODEX_HOME", str(tmp_path))
    item = {
        "id": "helper",
        "type": "commandExecution",
        "status": "inProgress",
        "startedAtMs": 12000,
        "command": command,
    }
    task = terminal_task({"itemId": "helper", "command": command})
    assert task == {
        "id": "helper",
        "name": "DeepSeek",
        "agent": True,
        "info": "Codex CLI · 只读",
        "preview": "inspect",
    }
    assert project_item(item)["task"] == dict(task, startedAtMs=12000)
    assert "task" not in project_item(dict(item, status="completed"))


@pytest.mark.parametrize(
    "command",
    [
        'echo "codex exec -p deepseek private"',
        "cat <<'EOF'\ncodex exec -p deepseek private\nEOF",
        "npm test -- --token private",
    ],
)
def test_bash_task_masks_secrets_and_does_not_count_examples(command):
    task = terminal_task({"itemId": "call", "command": command})
    assert not task["agent"]
    assert "private" not in str(task)


def test_cli_preview_uses_profile_and_skips_options_and_redirects(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("CODEX_HOME", str(tmp_path))
    (tmp_path / "deepseek.config.toml").write_text('model = "example-flash"')
    cmd = "codex exec -p deepseek --ephemeral -o /tmp/result -c 'web_search=\"live\"' "
    row = {"id": "a", "command": cmd + "'核对任务列表\n详细步骤' > /tmp/log 2>&1"}
    task = terminal_task(row)
    assert task["name"] == "example-flash"
    assert task["preview"] == "核对任务列表…"
    override = terminal_task(
        dict(row, command=cmd + "--model another '任务 TOKEN=sensitive'")
    )
    assert override["name"] == "another"
    assert "sensitive" not in str(override)
    assert not terminal_task(dict(row, command=cmd + "< /tmp/input"))["preview"]


def test_cli_effort_precedence_and_recorded_header(tmp_path, monkeypatch):
    monkeypatch.setenv("CODEX_HOME", str(tmp_path))
    (tmp_path / "config.toml").write_text('model_reasoning_effort = "high"')
    (tmp_path / "deepseek.config.toml").write_text('model_reasoning_effort = "low"')

    def task(flags):
        return terminal_task({"id": "job", "command": f"codex exec {flags} '检查'"})

    assert task("")["effort"] == "high"
    assert task("-p deepseek -m another")["effort"] == "low"
    assert task("-p deepseek")["effortFromConfig"]
    override = task("--profile=deepseek -c 'model_reasoning_effort=\"xhigh\"'")
    assert override["effort"] == "xhigh" and not override.get("effortFromConfig")
    assert not task("--ignore-user-config").get("effort")
    assert not task("-c model_reasoning_effort=private").get("effort")
    assert not task("-p unknown").get("effort")
    detail = cli_detail(
        {
            "command": "codex exec -p deepseek '检查'",
            "aggregatedOutput": "OpenAI Codex v1\n--------\nreasoning effort: medium\n--------\nuser\n检查\ncodex\n完成",
        }
    )
    assert detail["effort"] == "medium" and not detail.get("effortFromConfig")
    assert detail["output"] == "完成"


def test_task_previews_are_short_and_prefer_titles():
    row = {"id": "b", "command": "python3 -m pytest tests/test_web.py -q > /tmp/log"}
    task = terminal_task(row)
    assert task["preview"].startswith("python3 -m pytest tests/test_web.py -q")
    assert "/tmp/log" not in str(task)
    assert terminal_task(dict(row, summary="运行网页测试"))["preview"] == "运行网页测试"
    long = terminal_task(dict(row, command="codex exec '检查" + "任务" * 200 + "'"))
    assert len(long["preview"]) <= 120 and long["preview"].endswith("…")


def test_cli_jsonl_only_displays_messages():
    item = {
        "id": "call",
        "command": "codex exec --json '测试 TOKEN=private'",
        "aggregatedOutput": (
            '{"type":"item.completed","item":{"type":"command_execution","aggregated_output":"private"}}\n'
            '{"type":"item.completed","item":{"type":"agent_message","text":"完成\\n\\u001b[0m测试"}}\n'
            '{"type":"turn.completed","usage":{"other":4}}'
        ),
    }
    result = cli_detail(item)
    assert result["output"] == "完成\n测试"
    assert "private" not in str(result)


def test_collab_history_does_not_include_raw_prompt():
    row = project_item(
        {
            "id": "id",
            "type": "collabAgentToolCall",
            "tool": "spawnAgent",
            "receiverThreadIds": ["child"],
            "prompt": "private",
        }
    )
    assert row["agentId"] == "agent/child"
    assert "private" not in str(row)


def test_cli_stdin_literal_omits_shell_wrapper():
    item = {
        "command": "codex exec -p deepseek - <<'TASK'\n审查代码\n保留原样\nTASK\necho done"
    }
    assert cli_detail(item)["input"] == "审查代码\n保留原样"
