"""Project Codex app-server v2 thread items into compact display records.

History and live events only carry summaries. A separate, explicit request
can retrieve selected fields from one command, with best-effort redaction.
"""

from __future__ import annotations

import ast
import json
import re
import shlex
import tomllib
from functools import lru_cache
from typing import Any

from cli_loop import parse_loop, review_result
from file_access import codex_home

__all__ = [
    "MODEL_CONNECTION_ERROR",
    "agent_text",
    "child_task",
    "cli_args",
    "cli_detail",
    "command_detail",
    "error_hint",
    "kimi_args",
    "kimi_card",
    "project_item",
    "terminal_task",
    "terminal_tasks",
]

_MAX_DETAIL = 120
MODEL_CONNECTION_ERROR = "agentbox 连接模型服务失败，请检查主机网络和 VPN。"

_ACTIVITY_LABELS = {
    "contextCompaction": "压缩上下文",
    "commandExecution": "执行命令",
    "fileChange": "修改文件",
    "webSearch": "网页搜索",
    "mcpToolCall": "调用工具",
    "dynamicToolCall": "调用工具",
    "collabAgentToolCall": "调用工具",
    "imageView": "查看图片",
    "imageGeneration": "生成图片",
    "subAgentActivity": "子Agent",
    "sleep": "等待",
}

_BEARER = re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._~+/=-]+")
_KEY_ASSIGNMENT = re.compile(
    r"(?i)\b([A-Z0-9_]*(?:TOKEN|SECRET|PASSWORD|PASSWD|API_KEY|APIKEY|ACCESS_KEY|PRIVATE_KEY)[A-Z0-9_]*)=(\S+)"
)
_TOKEN_PREFIX = re.compile(
    r"\b(?:sk|rk|pk)-[A-Za-z0-9_-]{8,}"
    r"|\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{8,}"
    r"|\bgithub_pat_[A-Za-z0-9_]{8,}"
    r"|\bxox[baprs]-[A-Za-z0-9-]{8,}"
    r"|\bAKIA[0-9A-Z]{16}\b"
)

_ANSI = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\))")
_PRIVATE_KEY = re.compile(
    r"(?s)-----BEGIN [^-\n]*PRIVATE KEY-----.*?(?:-----END [^-\n]*PRIVATE KEY-----|\Z)"
)
_SECRET_LINE = re.compile(
    r"(?im)(?:\b(?:authorization|cookie|set-cookie|x-api-key)\s*:"
    r"|(?:密码|密钥)\s*[：:=]|(?:^|[ \t\"'?&-])[\w-]{0,80}(?:token|secret|passw(?:or)?d|api[_-]?key|private[_-]?key|access[_-]?key)[\w-]{0,40}[\"']?\s*[:=]"
    r"|--(?:password|token|secret|api-key|access-token)\s+)[^\r\n]*"
)


def _command_text(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    text = _ANSI.sub("", value)
    text = _PRIVATE_KEY.sub("***", text)
    text = _SECRET_LINE.sub(" [敏感内容已隐藏]", text)
    text = re.sub(r"(://[^\s/:@]+:)[^\s/@]+@", r"\1***@", text)
    return _redact(text)


def _script(command: str) -> str:
    # Unwrap only simple shell invocations, without evaluating shell syntax.
    if re.match(r"^(?:\S*/)?(?:ba|z|da)?sh\s+-l?c\s+", command):
        try:
            parts = shlex.split(command)
            if len(parts) == 3:
                return parts[2]
        except ValueError:
            pass
    return command


def _invocations(script: str):
    for words in _shell_commands(script):
        if words[0] in {"env", "/usr/bin/env", "/bin/env"}:
            # env -u consumes the following name, even when it looks like a program.
            i = 1
            while i < len(words):
                option = words[i]
                if option in {"-u", "--unset"}:
                    i += 2
                elif option in {"-i", "--ignore-environment"} or re.fullmatch(
                    r"(?:--unset=|-u)[A-Za-z_]\w*", option
                ):
                    i += 1
                else:
                    if option == "--":
                        i += 1
                    break
            while i < len(words) and re.match(r"^[A-Za-z_]\w*=", words[i]):
                i += 1
            words = words[i:]
        if words:
            yield words


def _shell_commands(script: str):
    """Recognize simple commands without running the shell or parsing stdin."""
    # Keep a separator after each line even when shlex consumes a comment
    # and its newline. Inside a quoted argument the separator stays literal.
    script = script[:16384].replace("\\\n", "").replace("\n", "\n;")
    lexer = shlex.shlex(script, posix=True, punctuation_chars=";&|()<>")
    lexer.whitespace_split = True
    words = []
    try:
        for word in lexer:
            if word.startswith("<<"):
                break  # A here-document can contain arbitrary examples or code.
            if re.fullmatch(r"[;&|()]+", word):
                if words:
                    yield words
                words = []
            elif not words and (
                word in {"exec", "time", "nohup", "then", "do"}
                or re.match(r"^[A-Za-z_]\w*=", word)
            ):
                continue
            else:
                words.append(word)
    except ValueError:
        pass  # An unfinished quote may occur at the preview limit.
    if words:
        yield words


@lru_cache(maxsize=4)
def _read_defaults(path, mtime_ns):
    # Only cache display fields, never the provider credentials.
    with path.open("rb") as stream:
        config = tomllib.load(stream)
    return {
        key: config[key]
        for key in ("model", "model_reasoning_effort")
        if isinstance(config.get(key), str)
    }


def _configured_defaults(path):
    try:
        return _read_defaults(path, path.stat().st_mtime_ns)
    except (OSError, ValueError):
        return {}


def _effort(value):
    # A CLI argument can contain arbitrary text. Only expose known levels.
    if isinstance(value, str) and value.lower() in {
        "none",
        "minimal",
        "low",
        "medium",
        "high",
        "xhigh",
        "max",
    }:
        return value.lower()
    return None


# Don't let command text select a file on the host.
_PROFILE_FILES = {
    "": "config.toml",
    "deepseek": "deepseek.config.toml",
    "deepseek-flash": "deepseek-flash.config.toml",
}
_CLI_FLAGS = frozenset(
    [
        "--ephemeral",
        "--json",
        "--skip-git-repo-check",
        "--trust",
        "--ignore-rules",
        "--strict-config",
        "--ignore-user-config",
        "--worktree",
    ]
)
_CLI_OPTIONS = frozenset(
    [
        "-p",
        "--profile",
        "-m",
        "--model",
        "-s",
        "--sandbox",
        "-c",
        "--config",
        "-o",
        "--output-last-message",
        "-C",
        "--cd",
        "-i",
        "--image",
        "--add-dir",
        "--color",
        "--output-schema",
        "--enable",
        "--disable",
    ]
)


def _preview(text):
    # Redact before clipping. Keep only the first line, never an attached script.
    lines = _command_text(text).strip().splitlines()
    if not lines:
        return ""
    line = re.sub(r"(?<![\w.])(?:~?/[^/\s]+)+/([^/\s]+)", r"…/\1", lines[0])
    return _clean_detail(line + ("…" if len(lines) > 1 else "")) or ""


def cli_args(args, *, loop_variable=None, python=False, literal=False):
    # Only accept a positional prompt after options we can parse unambiguously.
    for arg in args:
        if arg == "--":
            break
        if arg in {"-h", "--help", "-V", "--version"}:
            return None
    values = {}
    ignore_config = False
    prompt = ""
    words = iter(args)
    for word in words:
        if word == "--":
            prompt = next(words, "")
            break
        if word.startswith(("<", ">")) or word in {"-", "resume", "fork", "review"}:
            break
        if word == "help":
            return None
        if not word.startswith("-"):
            prompt = word
            break
        flag, sep, value = word.partition("=")
        if flag in _CLI_FLAGS:
            if flag == "--ignore-user-config":
                ignore_config = True
            continue
        if flag not in _CLI_OPTIONS:
            # Remaining arguments may include model overrides or option values.
            return {"name": "Codex CLI", "info": "", "preview": ""}, ""
        value = value if sep else next(words, "")
        if flag in ("-c", "--config"):
            key, eq, setting = value.partition("=")
            if eq and key.strip() in ("model", "model_reasoning_effort"):
                values[key.strip()] = setting.strip().strip("\"'")
        elif flag in ("-p", "--profile", "-m", "--model", "-s", "--sandbox"):
            values[flag] = value
    profile = values.get("-p") or values.get("--profile", "")
    defaults = {}
    if profile in _PROFILE_FILES and not ignore_config:
        home = codex_home()
        defaults.update(_configured_defaults(home / _PROFILE_FILES[""]))
        if profile:
            defaults.update(_configured_defaults(home / _PROFILE_FILES[profile]))
    model = (
        values.get("-m")
        or values.get("--model")
        or values.get("model")
        or defaults.get("model", "")
    )
    if not re.fullmatch(r"[\w.-]{1,60}", model):
        model = ""
    mode = {
        "read-only": "只读",
        "workspace-write": "工作区写入",
        "danger-full-access": "全机访问",
    }.get(values.get("-s") or values.get("--sandbox"))
    name = _command_text(model) or (
        "DeepSeek" if profile.startswith("deepseek") else "Codex CLI"
    )
    info = [] if name == "Codex CLI" else ["Codex CLI"]
    if python:
        info.append("经 Python 调用")
    if mode:
        info.append(mode)
    # _invocations inserts a separator after each newline, including quoted ones.
    if not python and not literal:
        prompt = prompt.replace("\n;", "\n")
        if prompt != loop_variable and re.fullmatch(r"\$(?:\w+|\{\w+\})", prompt):
            # There is no shell environment in a saved command.
            prompt = ""
    agent = {"name": name, "info": " · ".join(info), "preview": _preview(prompt)}
    key = "model_reasoning_effort"
    if effort := _effort(values.get(key, defaults.get(key))):
        agent["effort"] = effort
        if key not in values:
            agent["effortFromConfig"] = True
    return agent, prompt


# Only prompt mode is a task. Exclude interactive sessions and management commands.
_KIMI_FLAGS = frozenset(
    [
        "-c",
        "--continue",
        "-y",
        "--yolo",
        "--auto",
        "--stdin",
        "--plan",
        "-C",
        "--yes",
        "--auto-approve",
    ]
)
_KIMI_OPTIONS = frozenset(
    [
        "-m",
        "--model",
        "--file",
        "--output-format",
        "--skills-dir",
        "--agent",
        "--agent-file",
        "--add-dir",
        "--environment",
        "--environment-cwd",
        "--worktree-base",
    ]
)
_KIMI_OPTIONAL = frozenset(["-S", "--session", "-r", "--resume", "-w", "--worktree"])


def _kimi_args(args, *, literal=False, python=False):
    """Parse a direct ``kimi -p`` call; return (agent, prompt, stream_json)."""
    for arg in args:
        if arg == "--":
            break
        if arg in {"-h", "--help", "-V", "--version"}:
            return None
    prompt = None
    model = ""
    stream_json = False
    index = 0
    while index < len(args):
        word = args[index]
        index += 1
        if word == "--" or (not literal and not python and word.startswith((">", "<"))):
            break
        if not word.startswith("-") or word == "-":
            return None
        flag, sep, value = word.partition("=")
        if flag in ("-p", "--prompt"):
            if sep:
                prompt = value
            elif index < len(args) and not args[index].startswith(("-", "<", ">")):
                prompt = args[index]
                index += 1
            elif prompt is None:
                prompt = ""
        elif flag in _KIMI_FLAGS:
            if sep:
                return None
        elif flag in _KIMI_OPTIONAL:
            if not sep and index < len(args) and not args[index].startswith("-"):
                index += 1
        elif flag in _KIMI_OPTIONS:
            if sep:
                setting = value
            elif index < len(args):
                setting = args[index]
                index += 1
            else:
                return None
            if flag in ("-m", "--model"):
                model = setting
            elif flag == "--output-format":
                stream_json = setting == "stream-json"
        else:
            return None
    if prompt is None:
        return None
    if not python and not literal:
        prompt = prompt.replace("\n;", "\n")
        if re.fullmatch(r"\$(?:\w+|\{\w+\})", prompt):
            prompt = ""
    if not re.fullmatch(r"(?:kimi-code/)?[\w.-]{1,60}", model):
        model = ""
    info = [_command_text(model)] if model else []
    if python:
        info.append("经 Python 调用")
    agent = {"name": "Kimi Code", "info": " · ".join(info), "preview": _preview(prompt)}
    return agent, prompt, stream_json


def kimi_card(agent, session):
    if session.get("model"):
        agent["name"] = session["model"]
        agent["info"] = "Kimi Code"
    if effort := _effort(session.get("effort")):
        agent["effort"] = effort
    if session["input"]:
        agent["preview"] = _preview(session["input"])


def kimi_args(args, *, literal=False, python=False):
    parsed = _kimi_args(args, literal=literal, python=python)
    if parsed is None:
        return None
    return parsed[0], parsed[1]


_PYTHON = re.compile(r"^\s*(?:[\w./-]+/)?python(?:3(?:\.\d+)?)?[ \t]+")


def _python_argv(script):
    """Read a single literal subprocess call. Never run or import the script."""
    if len(script) > 16384 or "subprocess" not in script:
        return
    start = _PYTHON.match(script)
    if not start:
        return
    args = script[start.end() :].strip()
    header, _, body = args.partition("\n")
    doc = re.fullmatch(r"""(?:-[ \t]+)?<<\s*(['"])(\w+)\1[ \t]*""", header)
    if doc:
        source, _, end = body.rpartition("\n")
        if end != doc[2] or end in source.splitlines():
            return
    elif re.fullmatch(r"""-c[ \t]+(?:'[^']*'|"[^"$`\\]*")""", args):
        source = shlex.split(args)[1]
    else:
        return
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError, RecursionError):
        return

    def statements(block):
        for node in block:
            if isinstance(node, ast.With):
                yield from statements(node.body)
            elif isinstance(node, (ast.Expr, ast.Assign, ast.AnnAssign)):
                yield node.value

    # Avoid examples in strings, function definitions, branches and loops.
    found = None
    for call in statements(tree.body):
        match call:
            case ast.Call(
                func=ast.Attribute(value=ast.Name(id="subprocess"), attr=method),
                args=[ast.List(elts=argv) | ast.Tuple(elts=argv), *_],
            ) if method in {"run", "Popen", "check_output", "check_call", "call"}:
                pass
            case _:
                continue
        if any(
            kw.arg == "shell"
            and not (isinstance(kw.value, ast.Constant) and kw.value.value is False)
            for kw in call.keywords
        ):
            continue
        if not all(
            isinstance(a, ast.Constant) and isinstance(a.value, str) for a in argv
        ):
            continue
        words = [a.value for a in argv]
        if not words or words[0].rsplit("/", 1)[-1] not in {"codex", "kimi"}:
            continue
        if words[0].rsplit("/", 1)[-1] == "codex" and words[1:2] != ["exec"]:
            continue
        if found is not None:
            return
        found = words
    return found


def _cli_call(script):
    """Use the same recognition for the task list, history and detail view."""
    if "codex" not in script:
        return
    words = _python_argv(script)
    if words is not None:
        if (
            words[0].rsplit("/", 1)[-1] == "codex"
            and words[1:2] == ["exec"]
            and (details := cli_args(words[2:], python=True))
        ):
            return *details, True
        return
    for words in _invocations(script):
        if (
            words[0].rsplit("/", 1)[-1] == "codex"
            and words[1:2] == ["exec"]
            and (details := cli_args(words[2:]))
        ):
            return *details, False


def _kimi_call(script):
    if "kimi" not in script:
        return
    words = _python_argv(script)
    if words is not None:
        if words[0].rsplit("/", 1)[-1] == "kimi" and (
            details := _kimi_args(words[1:], python=True)
        ):
            agent, prompt, stream_json = details
            return agent, prompt, True, stream_json
        return
    for words in _invocations(script):
        if words[0].rsplit("/", 1)[-1] == "kimi" and (details := _kimi_args(words[1:])):
            agent, prompt, stream_json = details
            return agent, prompt, False, stream_json


_PREVIEW_PROGRAMS = frozenset(
    [
        "git",
        "npm",
        "pnpm",
        "yarn",
        "uv",
        "cargo",
        "pytest",
        "ruff",
        "vitest",
        "node",
        "npx",
        "tsc",
        "go",
        "make",
        "cat",
        "head",
        "tail",
        "ls",
        "find",
        "grep",
        "rg",
        "wc",
        "sed",
        "diff",
        "sort",
        "cut",
        "stat",
        "file",
        "sleep",
    ]
)


def _bash_preview(binary, args):
    # Avoid dumping arbitrary payloads, network requests and inline programs.
    if binary not in _PREVIEW_PROGRAMS and not binary.startswith("python"):
        return binary + (" …" if args else "")
    parts = [binary]
    for word in args:
        if word in {
            "-c",
            "-e",
            "-lc",
            "--eval",
            "--exec",
            "-p",
            "-H",
            "--header",
        } or word.startswith(("<", ">")):
            parts.append("…")
            break
        if (
            word in _OPERATIONS
            or re.fullmatch(r"--?[\w-]+|\d{1,5}", word)
            or re.fullmatch(r"[\w./-]+(?:/[\w.-]+|\.\w{1,8})(?:::[\w:]+)?", word)
        ):
            parts.append(word)
        elif parts[-1] != "…":
            # An opaque search term can still be followed by a useful filename.
            parts.append("…")
    return _preview(" ".join(parts))


_OPERATIONS = frozenset(
    [
        "run",
        "build",
        "test",
        "check",
        "install",
        "lint",
        "dev",
        "status",
        "diff",
        "log",
        "fetch",
        "pull",
        "push",
        "commit",
        "pytest",
        "unittest",
        "ruff",
        "format",
    ]
)


def _operation(binary, args):
    if binary in {"git", "npm", "pnpm", "yarn", "uv", "cargo"}:
        for word in args[:2]:
            if word not in _OPERATIONS:
                break
            binary += " " + word
    elif binary.startswith("python") and args[:2] in (
        ["-m", "pytest"],
        ["-m", "unittest"],
    ):
        binary += " -m " + args[1]
    return _command_text(binary)


def _batch(script):
    loop = parse_loop(script)
    if loop:
        details = cli_args([*loop.args, loop.variable], loop_variable=loop.variable)
        if details and details[1] == loop.variable:
            return loop, details[0]
    return None


def terminal_tasks(row: dict) -> list[dict]:
    if batch := _batch(_script(row.get("command") or "")):
        loop, agent = batch
        key = row.get("itemId") or row["id"]
        if type(row.get("startedAtMs")) is int:
            agent["startedAtMs"] = row["startedAtMs"]
        return [
            {
                **agent,
                "id": f"batch/{i}/{key}",
                "agent": True,
                "preview": _preview(prompt),
            }
            for i, prompt in enumerate(loop.prompts)
        ]
    return [_single_task(row)]


def terminal_task(row: dict) -> dict:
    return terminal_tasks(row)[0]


def _single_task(row: dict) -> dict:
    # Both live items and the background terminal list use the same item ID.
    task = {"id": row.get("itemId") or row["id"], "agent": False}
    if type(row.get("startedAtMs")) is int:
        task["startedAtMs"] = row["startedAtMs"]
    summary = _preview(row.get("summary"))
    script = _script(row.get("command") or "")
    if call := _cli_call(script) or _kimi_call(script):
        agent = call[0]
        if summary:
            agent["preview"] = summary
        return dict(task, agent=True, **agent)
    commands = []
    previews = []
    for words in _invocations(script):
        binary = words[0].rsplit("/", 1)[-1]
        if len(commands) >= 4 or binary in {"set", "cd", "export"}:
            continue
        if re.fullmatch(r"[A-Za-z0-9_.+][A-Za-z0-9_.+-]{0,39}", binary):
            commands.append(_operation(binary, words[1:3]))
            previews.append(_bash_preview(binary, words[1:]))
    task["name"] = " → ".join(commands) or "Shell 脚本"
    task["preview"] = summary or _preview(" → ".join(previews))
    return task


def child_task(child: dict) -> dict:
    name = (
        child.get("model")
        or child.get("agentNickname")
        or child.get("agentRole")
        or "Codex"
    )
    info = ["Codex 内置"]
    for field in ("agentNickname", "agentRole"):
        value = child.get(field)
        if value and value != name:
            info.append(_command_text(value))
    preview = child.get("name") or child.get("preview")
    if not preview:
        # Show the same task name as the chat when only a nickname was provided.
        path = child.get("agentPath")
        match child.get("source"):
            case {"subAgent": {"thread_spawn": {"agent_path": agent_path}}}:
                path = path or agent_path
        preview = _file_name(path)
    task = {
        "id": "agent/" + child["id"],
        "agent": True,
        "name": _command_text(name)[:80],
        "info": " · ".join(info)[:120],
        "preview": _preview(preview),
    }
    if effort := _effort(child.get("reasoningEffort")):
        task["effort"] = effort
    return task


def _command_output(item, command):
    output = item.get("aggregatedOutput")
    if re.search(
        r"\.codex/(auth\.json|secrets/)|\.sudo-pass|(?:^|[\s;|&(])(?:/[^\s]*/)?"
        r"(?:printenv\b|env\b(?:[ \t]+(?:-0|--null|--))*[ \t]*(?:$|[\n;|&)]))",
        command,
    ):
        output = "可能包含敏感信息，已隐藏输出"
    return output if isinstance(output, str) else ""


def command_detail(item: dict) -> dict:
    command = item.get("command")
    command = _script(command) if isinstance(command, str) else ""
    output = _command_output(item, command)
    result = {"command": _command_text(command), "output": _command_text(output)}
    for key in ("exitCode", "durationMs"):
        if type(item.get(key)) is int:
            result[key] = item[key]
    return result


def agent_text(text):
    text = _command_text(text).replace("\r\n", "\n")
    if "\r" in text:
        text = "\n".join(line.rsplit("\r", 1)[-1] for line in text.split("\n"))
    text = re.sub(r"[\x00-\x08\x0b-\x1f\x7f-\x9f\u200b\ufeff]", "", text)
    return re.sub(r"\n{4,}", "\n\n\n", text).strip()


def _cli_output(raw, *, structured_only=False):
    """Pick the assistant response, not the tool transcript or usage footer."""
    text = _ANSI.sub("", raw or "").strip()
    messages = []
    events = False
    for line in text.splitlines():
        if not line.startswith("{"):
            continue
        try:
            event = json.loads(line)
        except (ValueError, RecursionError):
            continue
        if not isinstance(event, dict):
            continue
        kind = event.get("type")
        if kind in (
            "item.completed",
            "item.started",
            "turn.started",
            "turn.completed",
            "thread.started",
        ):
            events = True
        if kind == "item.completed":
            item = event.get("item")
            if isinstance(item, dict) and item.get("type") == "agent_message":
                messages.append(agent_text(item.get("text")))
    if events or structured_only:
        return "\n\n".join(dict.fromkeys(messages))
    text = agent_text(text)
    # A short tail of merged stderr/stdout may start at the usage footer
    # immediately before the final answer. Still reject mixed diagnostics.
    text = re.sub(r"^tokens used\n\d[\d,]*\n", "", text)
    if re.search(r"(?m)^codex *$", text):
        text = re.split(r"(?m)^codex *$", text)[-1]
        text = re.split(r"(?m)^(?:tokens used|exec|thinking) *$", text)[0]
    elif re.search(r"(?m)^(?:OpenAI Codex v|session id: |tokens used$)", text):
        # A truncated diagnostic log can lack the assistant marker.
        return ""
    return re.sub(
        r"(?m)^(?:warning: |WARNING: |\d{4}-\d\d-\d\dT\S+\s+(?:WARN|INFO|ERROR) ).*\n?",
        "",
        text,
    ).strip()


def _kimi_output(raw, stream_json=False, structured_only=False):
    """Return only Kimi's assistant text, not stream-json events or tools."""
    text = _ANSI.sub("", raw or "")
    if stream_json or structured_only:
        messages = []
        for line in text.splitlines():
            try:
                event = json.loads(line)
            except (ValueError, RecursionError):
                continue
            if isinstance(event, dict) and event.get("role") == "assistant":
                content = event.get("content")
                if isinstance(content, str) and content:
                    messages.append(agent_text(content))
        return "\n\n".join(dict.fromkeys(messages))
    lines = []
    for line in text.splitlines():
        if re.match(
            r"^(?:kimi version |To resume this session: |Warning: |"
            r"\d{4}-\d\d-\d\dT\S+\s+(?:WARN|INFO|ERROR) )",
            line,
        ):
            continue
        if line.startswith(("• ", "  ")):
            line = line[2:]
        lines.append(line)
    return agent_text("\n".join(lines))


def cli_detail(item, index=None):
    command = _script(item.get("command") or "")
    if batch := _batch(command):
        loop, agent = batch
        index = 0 if index is None else index
        if not 0 <= index < len(loop.prompts):
            return None
        status = item.get("status", "inProgress")
        output = ""
        if status != "inProgress" and loop.review_files:
            output = review_result(
                item, _command_output(item, command), len(loop.prompts), index
            )
        elif len(loop.prompts) == 1 and not loop.review_files:
            output = _cli_output(_command_output(item, command))
        agent.pop("preview", None)
        return {
            **agent,
            "input": agent_text(loop.prompts[index]),
            "output": agent_text(output),
            "status": status,
            "batch": True,
        }
    if index is not None:
        return None
    if call := _cli_call(command):
        agent, prompt, python = call
        if not python and (not prompt or prompt == "-"):
            # Only literal here-documents are recoverable without evaluating a shell.
            literal = re.search(
                r"""(?m)\bcodex\s+exec\b[^\n;|&<>]*?<<\s*(['"])(\w+)\1[ \t]*\n([\s\S]*?)^\2[ \t]*$""",
                command,
            )
            prompt = literal[3] if literal else ""
        status = item.get("status", "inProgress")
        output = _command_output(item, command)
        # A recorded CLI header takes precedence over today's profile defaults.
        header = _ANSI.sub("", output[:4096]).split("\n--------\n", 2)
        if len(header) >= 2 and "OpenAI Codex v" in header[0]:
            match = re.search(r"(?m)^reasoning effort: (\w+)$", header[1])
            if match and (effort := _effort(match[1])):
                agent["effort"] = effort
                agent.pop("effortFromConfig", None)
        agent.pop("preview", None)
        return {
            **agent,
            "input": agent_text(prompt),
            # Python can capture stdout and print unrelated diagnostics.
            "output": _cli_output(output, structured_only=python),
            "status": status,
        }
    if call := _kimi_call(command):
        agent, prompt, python, stream_json = call
        if not python and (not prompt or prompt == "-"):
            # Only literal here-documents are recoverable without evaluating a shell.
            literal = re.search(
                r"""(?m)\bkimi\b[^\n;|&<>]*?<<\s*(['"])(\w+)\1[ \t]*\n([\s\S]*?)^\2[ \t]*$""",
                command,
            )
            prompt = literal[3] if literal else ""
        agent.pop("preview", None)
        return {
            **agent,
            "input": agent_text(prompt),
            "output": _kimi_output(
                _command_output(item, command),
                stream_json=stream_json,
                structured_only=python,
            ),
            "status": item.get("status", "inProgress"),
        }
    return None


def error_hint(error) -> str | None:
    """Classify turn and RPC errors without exposing provider URLs or credentials."""
    if not isinstance(error, dict):
        return None
    data = error.get("data")
    if not isinstance(data, dict):
        data = {}
    kind = error.get("codexErrorInfo") or data.get("codexErrorInfo")
    status = data.get("httpStatusCode", error.get("code"))
    if isinstance(kind, dict):
        name = next(iter(kind), "")
        details = kind.get(name)
        if isinstance(details, dict):
            status = details.get("httpStatusCode", status)
        kind = name
    # Fall back to text only when the provider omitted a specific error kind.
    message = ""
    if kind in (None, "other", "httpConnectionFailed", "responseTooManyFailedAttempts"):
        message = str(error.get("message", "")).lower()
    if (
        kind == "unauthorized"
        or status == 401
        or re.search(
            r"unauthorized|not (?:logged|signed) in|(?:log|sign) ?in (?:to|required|again)|"
            r"authentication required|refresh token|token (?:has )?expired|codex login|"
            r"(?:missing|invalid) api key|未登录|登录已过期",
            message,
        )
    ):
        return "Codex 未登录或登录已失效，请在 agentbox 上重新登录 Codex。"
    if kind == "usageLimitExceeded" or re.search(
        r"usage[ _]limit|insufficient[ _](?:quota|credits)|out of credits|额度已用完",
        message,
    ):
        return "Codex 额度已用完，请在「配置」查看重置时间。"
    if kind == "sessionBudgetExceeded" or (
        isinstance(kind, str) and kind.endswith("SpendLimitExceeded")
    ):
        return "已达到用量或支出上限，请检查会话或账号预算。"
    if kind == "rateLimitExceeded" or status == 429 or "rate limit" in message:
        return "模型请求过于频繁，请稍后重试。"
    if status == 403:
        return "模型服务拒绝访问，请检查 Codex 账号和模型权限。"
    if kind == "contextWindowExceeded":
        return "上下文已满，请压缩上下文或新建会话。"
    if kind == "modelNotFound":
        return "当前模型不可用，请切换模型后重试。"
    if kind in ("serverOverloaded", "internalServerError") or (
        isinstance(status, int) and 500 <= status < 600
    ):
        return "模型服务暂时不可用，请稍后重试。"
    if isinstance(status, int) and 400 <= status < 500:
        return "模型服务未接受请求，请检查账号和模型配置。"
    if kind in (
        "httpConnectionFailed",
        "responseStreamConnectionFailed",
        "responseStreamDisconnected",
        "responseTooManyFailedAttempts",
    ) or re.search(
        r"error sending request|connection (?:refused|reset)|"
        r"(?:connection|request|network|socket) timed out",
        message,
    ):
        return MODEL_CONNECTION_ERROR
    return None


def project_item(item: dict) -> dict | None:
    """Project one Codex app-server v2 thread item, or return ``None``."""
    if not isinstance(item, dict):
        return None

    item_id = item.get("id")
    if not isinstance(item_id, str) or not item_id:
        return None

    kind = item.get("type")
    if not isinstance(kind, str):
        return None
    if kind == "userMessage":
        message = {"id": item_id, "role": "user", "text": _user_text(item)}
        if isinstance(item.get("clientId"), str) and item["clientId"]:
            message["clientId"] = item["clientId"]
        return message
    if kind == "agentMessage":
        return _agent_message(item_id, item)
    if kind in _ACTIVITY_LABELS:
        return _activity(item_id, kind, item)
    return None


def _user_text(item: dict) -> str:
    content = item.get("content")
    if not isinstance(content, list):
        return ""
    parts: list[str] = []
    for part in content:
        if isinstance(part, dict) and part.get("type") == "text":
            text = part.get("text")
            if isinstance(text, str) and text:
                parts.append(text)
    return "\n".join(parts)


def _agent_message(item_id: str, item: dict) -> dict:
    text = item.get("text")
    result: dict[str, Any] = {
        "id": item_id,
        "role": "assistant",
        "text": text if isinstance(text, str) else "",
    }
    phase = item.get("phase")
    if isinstance(phase, str) and phase:
        result["phase"] = phase
    completed = item.get("completedAtMs")
    if type(completed) is int and 0 < completed <= 8_640_000_000_000_000:
        result["completedAtMs"] = completed
    # Async questions also carry a plain-text transcript for search and older
    # clients. They are messages, not pending requestUserInput RPCs.
    questions = item.get("questions")
    if not isinstance(questions, list) or not questions:
        return result
    moderation = item.get("moderation")
    if isinstance(moderation, dict) and moderation.get("moderated"):
        return result
    form = []
    for q in questions:
        title = q.get("title") if isinstance(q, dict) else None
        if not isinstance(title, str) or not title.strip():
            return result
        options = q.get("options")
        if options is not None and (
            not isinstance(options, list)
            or not all(isinstance(o, str) and o.strip() for o in options)
        ):
            return result
        form.append({"title": title, "options": options or []})
    result["questions"] = form
    return result


def _activity(item_id: str, kind: str, item: dict) -> dict:
    result: dict[str, Any] = {
        "id": item_id,
        "role": "activity",
        "text": _ACTIVITY_LABELS[kind],
    }
    detail = _activity_detail(kind, item)
    if detail:
        result["detail"] = detail
    if kind == "commandExecution":
        result["hasCommand"] = True
        running = item.get("status") == "inProgress"
        command = item.get("command") or ""
        if running or "codex" in command or "kimi" in command:
            tasks = terminal_tasks(item)
            task = tasks[0]
            if task["id"].startswith("batch/"):
                result["batch"] = (
                    tasks
                    if running
                    else [
                        {"id": t["id"], "name": t["name"], "agent": True} for t in tasks
                    ]
                )
            elif running:
                result["task"] = task
            if task["agent"]:
                result.update(agentId=item_id, text="子Agent", detail=task["name"])
    if kind == "collabAgentToolCall" and item.get("tool") == "spawnAgent":
        targets = item.get("receiverThreadIds") or []
        if len(targets) == 1 and isinstance(targets[0], str):
            result.update(
                agentId="agent/" + targets[0],
                text="子Agent",
                detail=_agent_summary(item),
            )
    if kind == "subAgentActivity":
        child = item.get("agentThreadId")
        if isinstance(child, str) and child.strip():
            result["agentId"] = "agent/" + child
    status = item.get("status")
    if status in ("inProgress", "completed", "failed", "declined"):
        result["status"] = status
    return result


def _agent_summary(item: dict) -> str:
    model = _clean_detail(item.get("model"))
    name = model or _file_name(item.get("agentPath")) or "Codex 内置"
    effort = _effort(item.get("reasoningEffort"))
    event = {
        "started": "已启动",
        "interacted": "已交互",
        "interrupted": "已中断",
        "completed": "已完成",
    }.get(str(item.get("kind")))
    return " · ".join(filter(None, (name, effort and effort.capitalize(), event)))


def _activity_detail(kind: str, item: dict) -> str | None:
    if kind == "commandExecution":
        # Omit arguments entirely. They may contain credentials, scripts or prompts.
        command = item.get("command")
        if isinstance(command, str) and (parts := _script(command).split(maxsplit=1)):
            binary = parts[0].rsplit("/", 1)[-1]
            if re.fullmatch(r"[A-Za-z0-9_.+-]{1,40}", binary):
                return _clean_detail(binary)
        return None
    if kind == "fileChange":
        return _file_names(item)
    if kind == "webSearch":
        return None
    if kind in ("mcpToolCall", "dynamicToolCall"):
        return _tool_name(item)
    if kind == "collabAgentToolCall":
        return _clean_detail(item.get("tool"))
    if kind == "imageView":
        return _file_name(item.get("path"))
    if kind == "imageGeneration":
        return _file_name(item.get("savedPath"))
    if kind == "subAgentActivity":
        return _agent_summary(item)
    return None


def _tool_name(item: dict) -> str | None:
    parts = [
        value
        for value in (item.get("server"), item.get("namespace"), item.get("tool"))
        if isinstance(value, str) and value
    ]
    return _clean_detail(".".join(parts))


def _file_names(item: dict) -> str | None:
    changes = item.get("changes")
    if not isinstance(changes, list):
        return None
    names = []
    for change in changes:
        if isinstance(change, dict):
            name = _file_name(change.get("path"))
            if name:
                names.append(name)
    return _clean_detail(", ".join(names))


def _file_name(value: Any) -> str | None:
    if not isinstance(value, str) or not value:
        return None
    return _clean_detail(value.replace("\\", "/").rstrip("/").rsplit("/", 1)[-1])


def _clean_detail(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    text = " ".join(value.split())
    if not text:
        return None
    text = _redact(text)
    if len(text) > _MAX_DETAIL:
        text = text[: _MAX_DETAIL - 1].rstrip() + "…"
    return text


def _redact(text: str) -> str:
    text = _BEARER.sub(r"\1***", text)
    text = _KEY_ASSIGNMENT.sub(r"\1=***", text)
    text = _TOKEN_PREFIX.sub("***", text)
    return text
