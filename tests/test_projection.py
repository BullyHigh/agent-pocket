import pytest

from projection import (
    MODEL_CONNECTION_ERROR,
    cli_detail,
    command_detail,
    error_hint,
    kimi_args,
    project_item,
    terminal_task,
)


@pytest.mark.parametrize(
    ("kind", "hint"),
    [
        ("unauthorized", "登录"),
        ({"httpConnectionFailed": {"httpStatusCode": 401}}, "登录"),
        ({"responseTooManyFailedAttempts": {"httpStatusCode": 429}}, "频繁"),
        ({"responseStreamDisconnected": {"httpStatusCode": None}}, "网络"),
        ("projectSpendLimitExceeded", "支出"),
    ],
)
def test_reply_error_classification(kind, hint):
    assert hint in error_hint({"codexErrorInfo": kind})


def test_generic_tool_timeout_is_not_a_model_connection_failure():
    assert error_hint({"message": "tool execution timed out"}) != MODEL_CONNECTION_ERROR
    assert error_hint({"message": "connection timed out"}) == MODEL_CONNECTION_ERROR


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
        {
            "id": "a1",
            "type": "agentMessage",
            "text": "好了",
            "phase": "final_answer",
            "completedAtMs": 1700000000123,
        }
    ) == {
        "id": "a1",
        "role": "assistant",
        "text": "好了",
        "phase": "final_answer",
        "completedAtMs": 1700000000123,
    }
    assert project_item({"id": "a2", "type": "agentMessage", "text": "稍等"}) == {
        "id": "a2",
        "role": "assistant",
        "text": "稍等",
    }


def test_async_questions_preserve_choices_without_guessing_from_markdown():
    text = "请选择\n- 甲\n- 乙"
    item = {"type": "agentMessage", "id": "q", "delivery": "async", "text": text}
    plain = {"id": "q", "role": "assistant", "text": text}
    assert project_item(item) == plain
    questions = [
        {"title": "请选择", "options": ["甲", "乙"], "private": "hidden"},
        {"title": "补充说明", "options": None},
    ]
    assert project_item(dict(item, questions=questions)) == {
        **plain,
        "questions": [
            {"title": "请选择", "options": ["甲", "乙"]},
            {"title": "补充说明", "options": []},
        ],
    }
    assert (
        project_item(dict(item, questions=[{"title": "问题", "options": [1]}])) == plain
    )
    assert (
        project_item(dict(item, questions=questions, moderation={"moderated": True}))
        == plain
    )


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
        "env -u FIRST -u SECOND codex exec -p deepseek -s read-only inspect",
        "/usr/bin/env --unset=FIRST --unset SECOND -- codex exec -p deepseek -s read-only inspect",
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
        "env -u codex exec -p deepseek private",
        "env -u FIRST echo codex exec -p deepseek private",
        "cat <<'EOF'\ncodex exec -p deepseek private\nEOF",
        "npm test -- --token private",
    ],
)
def test_bash_task_masks_secrets_and_does_not_count_examples(command):
    task = terminal_task({"itemId": "call", "command": command})
    assert not task["agent"]
    assert "private" not in str(task)


@pytest.mark.parametrize(
    "command",
    [
        "ls -a ~/.codex; codex exec --help | grep profile; find .",
        "tail -10 build.log; env -u FIRST codex exec --help | head; pwd",
        "codex exec -h; python3 - <<'PY'\nprint('other')\nPY",
        "codex exec -p deepseek resume --help",
        "codex exec --version",
        "codex exec help review",
    ],
)
def test_cli_help_is_a_command_everywhere(command):
    item = {"id": "c", "type": "commandExecution", "command": command}
    assert not terminal_task(item)["agent"]
    assert "agentId" not in project_item(dict(item, status="completed"))
    assert cli_detail(item) is None


def test_cli_skips_help_but_keeps_real_invocations_and_literal_prompts():
    cmd = "codex exec --help; codex exec -m sample -- --help"
    task = terminal_task({"id": "a", "command": cmd})
    assert task["agent"] and task["name"] == "sample"
    assert cli_detail({"command": cmd})["input"] == "--help"
    assert (
        cli_detail({"command": "codex exec 'explain --help'"})["input"]
        == "explain --help"
    )


def test_env_agent_with_redirected_output_and_short_log_tail():
    item = {
        "id": "review",
        "type": "commandExecution",
        "status": "completed",
        "command": (
            "env -u FIRST -u SECOND codex exec -p deepseek --ephemeral "
            "-c 'web_search=\"live\"' '检查进度' </dev/null >run.log 2>&1; "
            "status=$?; tail -10 run.log | cut -c1-300; exit $status"
        ),
        "aggregatedOutput": "tokens used\n12,345\n检查完成\n\n结果通过\n",
    }
    assert project_item(item)["agentId"] == "review"
    detail = cli_detail(item)
    assert detail["input"] == "检查进度"
    assert detail["output"] == "检查完成\n\n结果通过"
    item["aggregatedOutput"] = "诊断日志\ntokens used\n12,345"
    assert not cli_detail(item)["output"]


def test_python_subprocess_agent_in_history_terminal_and_detail(monkeypatch, tmp_path):
    monkeypatch.setenv("CODEX_HOME", str(tmp_path))
    (tmp_path / "deepseek.config.toml").write_text('model = "DeepSeek-Flash"')
    command = """python3 - <<'PY'
import tempfile, subprocess
with tempfile.TemporaryDirectory() as h:
    result = subprocess.run(['codex','exec','-p','deepseek','-s','read-only',
        '检查窗口 TOKEN=private'], cwd=h, capture_output=True)
    print(result.returncode)
PY"""
    item = {"id": "c", "type": "commandExecution", "command": command}
    task = terminal_task(item)
    assert task["agent"] and task["name"] == "DeepSeek-Flash"
    assert task["preview"] == "检查窗口 [敏感内容已隐藏]"
    assert project_item(dict(item, status="inProgress"))["task"] == task
    item.update(status="completed", aggregatedOutput="0\nunrelated diagnostics")
    row = project_item(item)
    assert row["agentId"] == "c" and "检查窗口" not in str(row)
    detail = cli_detail(item)
    assert detail["input"] == task["preview"] and not detail["output"]
    item["aggregatedOutput"] += (
        '\n{"type":"item.completed","item":{"type":"agent_message","text":"完成"}}'
    )
    assert cli_detail(item)["output"] == "完成"


def test_inline_python_literal_command():
    cmd = """python -c 'import subprocess; subprocess.run(("/bin/codex", "exec", "-m", "demo", "review files"))'"""
    detail = cli_detail({"command": cmd})
    assert detail["name"] == "demo" and detail["input"] == "review files"


@pytest.mark.parametrize(
    "body",
    [
        "print(['codex', 'exec', 'example'])",
        "subprocess.run(['codex', 'exec', '--help'])",
        "subprocess.run(['codex', 'exec', 'unused'], shell=True)",
        "subprocess.run(['codex', 'exec', *params, 'example'])",
        "if False:\n    subprocess.run(['codex', 'exec', 'unused'])",
        "subprocess.run(['codex', 'exec', 'bad syntax'",
        "subprocess.run(['codex', 'exec', 'first'])\nsubprocess.run(['codex','exec','second'])",
    ],
)
def test_python_examples_and_ambiguous_calls_remain_commands(body):
    item = {"id": "c", "command": f"python3 - <<'PY'\nimport subprocess\n{body}\nPY"}
    assert not terminal_task(item)["agent"]
    assert cli_detail(item) is None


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
    (tmp_path / "deepseek-flash.config.toml").write_text(
        'model = "DeepSeek-Flash"\nmodel_reasoning_effort = "low"'
    )
    flash = task("-p deepseek-flash --ephemeral -o result.js")
    assert flash["name"] == "DeepSeek-Flash" and flash["effort"] == "low"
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


def test_builtin_agent_event_opens_child_without_exposing_prompt():
    event = {
        "type": "subAgentActivity",
        "id": "call",
        "kind": "started",
        "agentThreadId": "child",
        "agentPath": "/root/astra",
        "model": "gpt-6.3-astra",
        "reasoningEffort": "medium",
        "prompt": "private",
    }
    row = project_item(event)
    assert row["agentId"] == "agent/child"
    assert "gpt-6.3-astra" in row["detail"] and "Medium" in row["detail"]
    assert "private" not in str(row)

    # Older and non-start records can have no model metadata.
    row = project_item(dict(event, kind="completed", model=None, reasoningEffort=None))
    assert row["agentId"] == "agent/child"
    assert "astra" in row["detail"] and "已完成" in row["detail"]
    assert "agentId" not in project_item(dict(event, agentThreadId=None))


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


def test_parallel_env_agents_expand_only_the_literal_loop_variable():
    command = """for job in '接口测试' '页面测试'; do
env -u FIRST -u SECOND codex exec -p deepseek "检查 $job 结果" </dev/null >"run-$$-${job:0:2}.log" 2>&1 &
done; echo $$; wait; tail -n 4 run-$$-*.log"""
    item = {
        "id": "pair",
        "command": command,
        "type": "commandExecution",
        "status": "inProgress",
    }
    assert [t["preview"] for t in project_item(item)["batch"]] == [
        "检查 接口测试 结果",
        "检查 页面测试 结果",
    ]
    item.update(status="completed", aggregatedOutput="混合日志")
    assert cli_detail(item, 1)["input"] == "检查 页面测试 结果"
    assert not cli_detail(item, 0)["output"]
    for extra in ("$OTHER", "$(date)", "`date`"):
        dynamic = command.replace("结果", extra)
        assert cli_detail({"command": dynamic}, 0) is None


def test_literal_parallel_prompts_are_separate_and_redacted():
    command = """for job in '审查接口
检查返回值' "检查样式 TOKEN=private"; do
codex exec -p deepseek --ephemeral "${job}" &
done; wait"""
    item = {
        "type": "commandExecution",
        "command": command,
        "id": "pair",
        "status": "inProgress",
    }
    batch = project_item(item)["batch"]
    assert [t["preview"] for t in batch] == ["审查接口…", "检查样式 [敏感内容已隐藏]"]
    assert cli_detail(item, 0)["input"] == "审查接口\n检查返回值"
    assert "private" not in cli_detail(item, 1)["input"]
    item.update(status="completed", aggregatedOutput="混合输出")
    assert not cli_detail(item, 0)["output"]
    assert "审查接口" not in str(project_item(item))
    assert cli_detail(item, 2) is None


@pytest.mark.parametrize(
    "values", ['"$(example)"', '"$list"', "*.md", "`echo example`"]
)
def test_dynamic_list_is_not_expanded(values):
    command = f'for job in {values}; do codex exec "$job" & done; wait'
    assert cli_detail({"command": command}, 0) is None
    assert not cli_detail({"command": command})["input"]
    assert not terminal_task({"command": command, "id": "job"})["preview"]


def test_batch_output_only_from_matching_private_result(monkeypatch, tmp_path):
    import cli_loop
    from file_access import open_owned

    command = """for task in '一' '二'; do
out=$(mktemp /tmp/pocket-review.XXXXXX); echo "$out"; codex exec -o "$out" "$task" > "$out.log" 2>&1 &
done; wait"""
    paths = [tmp_path / ("pocket-review." + suffix) for suffix in ("abc123", "ABC987")]
    for i, path in enumerate(paths):
        path.write_text(f"输出{i} TOKEN=private")
        path.chmod(0o600)
    monkeypatch.setattr(
        cli_loop,
        "open_owned",
        lambda root, path: open_owned(tmp_path, tmp_path / path.name),
    )
    stamp = paths[1].stat().st_ctime_ns // 1_000_000
    item = {
        "command": command,
        "status": "completed",
        "aggregatedOutput": "".join(f"/tmp/{p.name}\n" for p in paths),
        "startedAtMs": stamp - 10000,
        "completedAtMs": stamp + 10000,
    }
    assert cli_detail(item, 1)["output"] == "输出1 [敏感内容已隐藏]"
    assert not cli_detail(dict(item, completedAtMs=stamp - 100), 1)["output"]
    assert not cli_detail(dict(item, aggregatedOutput="/tmp/other\n/tmp/other\n"), 1)[
        "output"
    ]
    paths[1].unlink()
    paths[1].symlink_to(paths[0])
    assert not cli_detail(item, 1)["output"]


def test_kimi_args_direct_prompt_and_model():
    assert kimi_args(["-p", "检查任务"]) == (
        {"name": "Kimi Code", "info": "", "preview": "检查任务"},
        "检查任务",
    )
    assert kimi_args(["--prompt=检查", "-m", "kimi-k2"]) == (
        {"name": "Kimi Code", "info": "kimi-k2", "preview": "检查"},
        "检查",
    )
    assert kimi_args(["-m", "kimi-k2", "--prompt", "检查"], literal=True) == (
        {"name": "Kimi Code", "info": "kimi-k2", "preview": "检查"},
        "检查",
    )
    assert (
        kimi_args(["-m", "kimi-code/k3.2-flash", "-p", "--stdin"])[0]["info"]
        == "kimi-code/k3.2-flash"
    )
    assert kimi_args(["-p", "--stdin"]) == (
        {"name": "Kimi Code", "info": "", "preview": ""},
        "",
    )
    assert kimi_args(["-p", "--file", "/etc/hosts"]) == (
        {"name": "Kimi Code", "info": "", "preview": ""},
        "",
    )


@pytest.mark.parametrize(
    "args",
    [
        [],
        ["--help"],
        ["-h"],
        ["-V"],
        ["--version"],
        ["export"],
        ["-m", "kimi-k2"],
        ["--agent", "x"],
        ["-p", "--help"],
        ["--bogus", "-p", "x"],
    ],
)
def test_kimi_args_ignores_help_and_non_task_invocations(args):
    assert kimi_args(args) is None


@pytest.mark.parametrize(
    "command",
    [
        "kimi -p '检查任务'",
        "env -u FIRST kimi --prompt '检查任务'",
        "cd /project && exec /home/user/.kimi-code/bin/kimi -p '检查任务'",
        "/bin/bash -lc 'kimi -p \"检查任务\"'",
    ],
)
def test_running_kimi_agent_matches_terminal_and_history(command):
    item = {
        "id": "helper",
        "type": "commandExecution",
        "status": "inProgress",
        "startedAtMs": 12000,
        "command": command,
    }
    task = terminal_task({"itemId": "helper", "command": command})
    assert task["agent"] and task["id"] == "helper"
    assert task["name"] == "Kimi Code" and task["preview"] == "检查任务"
    assert project_item(item)["task"] == dict(task, startedAtMs=12000)
    completed = project_item(dict(item, status="completed"))
    assert completed["agentId"] == "helper" and "task" not in completed


@pytest.mark.parametrize(
    "command",
    [
        "echo 'kimi -p hello'",
        "kimi --help",
        "kimi",
        "kimi -m kimi-k2",
        "kimi export session",
        "cat <<'EOF'\nkimi -p hello\nEOF",
    ],
)
def test_kimi_non_tasks_stay_commands(command):
    task = terminal_task({"id": "c", "command": command})
    assert not task["agent"]
    assert cli_detail({"command": command}) is None


def test_kimi_stream_json_only_shows_assistant_text():
    command = "kimi -m kimi-k2 -p '做' --output-format stream-json"
    assert terminal_task({"id": "c", "command": command})["info"] == "kimi-k2"
    raw = (
        '{"role":"meta","type":"system.version","version":"1.0"}\n'
        '{"role":"assistant","content":"先看看","tool_calls":['
        '{"type":"function","id":"t","function":{"name":"bash",'
        '"arguments":"secret"}}]}\n'
        '{"role":"tool","tool_call_id":"t","content":"tool secret"}\n'
        '{"role":"meta","type":"turn.step.retrying","error_message":"secret"}\n'
        '{"role":"assistant","content":"完成"}\n'
        '{"type":"error","code":"x","message":"secret"}\n'
    )
    detail = cli_detail({"command": command, "aggregatedOutput": raw})
    assert detail["input"] == "做"
    assert detail["output"] == "先看看\n\n完成"
    assert "secret" not in str(detail) and "tool_calls" not in str(detail)


def test_kimi_text_output_keeps_assistant_block_only():
    item = {
        "command": "kimi -p '检查'",
        "aggregatedOutput": (
            "kimi version 0.4.2\n• 完成原因\n  第二行\n\n"
            "To resume this session: kimi -r s1\n"
        ),
    }
    assert cli_detail(item)["output"] == "完成原因\n第二行"


def test_kimi_stdin_heredoc_and_file_prompt_never_read(tmp_path):
    stdin = {"command": "kimi -p --stdin <<'TASK'\n审查代码\n保留原样\nTASK"}
    assert cli_detail(stdin)["input"] == "审查代码\n保留原样"

    secret = tmp_path / "task.txt"
    secret.write_text("来自文件的提示")
    detail = cli_detail({"command": f"kimi -p --file {secret}"})
    assert detail["input"] == ""
    assert "来自文件" not in str(detail)


def test_kimi_python_subprocess_and_redaction():
    command = (
        "python3 - <<'PY'\nimport subprocess\n"
        "subprocess.run(['kimi', '-p', '看看窗口 TOKEN=private', "
        "'-m', 'kimi-k2'], cwd='/')\nPY"
    )
    task = terminal_task({"id": "c", "command": command})
    assert task["name"] == "Kimi Code"
    assert "kimi-k2" in task["info"] and "Python" in task["info"]
    assert "看看窗口" in task["preview"] and "private" not in str(task)
    item = {
        "id": "c",
        "type": "commandExecution",
        "command": command,
        "status": "completed",
        "aggregatedOutput": "0\nunrelated diagnostics",
    }
    assert project_item(item)["agentId"] == "c"
    assert not cli_detail(item)["output"]
    item["aggregatedOutput"] += '\n{"role":"assistant","content":"完成"}'
    assert cli_detail(item)["output"] == "完成"
