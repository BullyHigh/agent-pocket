"""Recognize a literal Bash task list without executing shell expressions."""

import os
import re
import shlex
from dataclasses import dataclass
from pathlib import Path

from attachments import open_owned


@dataclass
class Loop:
    prompts: list[str]
    args: list[str]
    variable: str
    review_files: bool


# Read one token at a time. Quoting matters here: shlex.split alone would
# treat an expandable expression and a literal string as the same thing.
_LITERAL = re.compile(r"""'[^']*'|"[^"$`\\]*"|[\w./:+-]+""")
_START = re.compile(r"\s*for[ \t]+([A-Za-z_]\w*)[ \t]+in[ \t]+")
_DO = re.compile(r"[ \t]*(?:;|\n)\s*do\s+")
_SETUP = re.compile(
    r"(?P<out>\w+)=\$\(mktemp (?P<template>[/\w.-]+)\)[ \t]*[;\n]\s*"
    r'echo "\$(?P=out)"[ \t]*[;\n]\s*'
)
_BODY = re.compile(
    r"(?:(?:/usr/bin/|/bin/)?env[ \t]+(?:(?:-u[ \t]+|--unset[= \t]+)[A-Za-z_]\w*[ \t]+)*)?"
    r"(?:[\w./-]+/)?codex[ \t]+exec[ \t]++(?P<args>[^;&|<>`\n]*?)"
    r'(?P<var>"[^"$`\\]*\$(?:[A-Za-z_]\w*|\{\w+\})[^"$`\\]*"|\$\w+|\$\{\w+\})'
    r"[ \t]*(?:<[ \t]*/dev/null[ \t]*)?"
    r'(?:>\s*(?P<log>["$\w./{}:-]+)(?:[ \t]+2>&1)?)?'
    r"\s*&\s*done(?:[ \t]*[;\n]\s*(?:echo \$\$[;\n]\s*)?wait"
    r"(?:[;\n]\s*tail -n \d+ [\w./$*-]+)?)?[;\s]*"
)


def parse_loop(script: str) -> Loop | None:
    if len(script) > 16384:
        return None
    start = _START.match(script)
    if not start:
        return None
    name = start[1]
    prompts = []
    pos = start.end()
    while not (body := _DO.match(script, pos)):
        word = _LITERAL.match(script, pos)
        if not word or len(prompts) >= 32:
            return None
        value = word[0]
        prompts.append(value[1:-1] if value[0] in "'\"" else value)
        pos = word.end()
        if pos < len(script) and script[pos] not in " \t;\n":
            return None
        while pos < len(script) and script[pos] in " \t":
            pos += 1
    pos = body.end()
    setup = _SETUP.match(script, pos)
    if setup:
        if setup["out"] == name:
            return None
        pos = setup.end()
    call = _BODY.fullmatch(script, pos)
    if not prompts or not call or (call["args"] and not call["args"][-1].isspace()):
        return None
    template = call["var"].strip('"')
    match = re.search(r"\$(\w+|\{\w+\})", template, re.ASCII)
    if not match or match[1].strip("{}") != name:
        return None
    variable = match[0]
    if not call["var"].startswith('"') and any(
        not re.fullmatch(r"[\w./:+-]+", p) for p in prompts
    ):
        return None
    try:
        args = shlex.split(call["args"])
    except ValueError:
        return None
    prompts = [template.replace(variable, prompt) for prompt in prompts]
    if any("$" in arg and (not setup or arg != "$" + setup["out"]) for arg in args):
        return None
    # Only the application's private mktemp result convention can be matched
    # to printed filenames. Never use a redirect or a user-supplied -o path.
    review_files = bool(
        setup
        and setup["template"] == "/tmp/pocket-review.XXXXXX"
        and args[-2:]
        in (["-o", "$" + setup["out"]], ["--output-last-message", "$" + setup["out"]])
        and call["log"] == '"$' + setup["out"] + '.log"'
    )
    return Loop(prompts, args, variable, review_files)


def review_result(item, recorded, count, index):
    """Read just the final answer, never the agent's adjacent diagnostic log."""
    start, end = item.get("startedAtMs"), item.get("completedAtMs")
    if type(start) is not int or type(end) is not int:
        return ""
    paths = recorded.splitlines()
    if (
        len(paths) != count
        or len(set(paths)) != count
        or not all(
            re.fullmatch(r"/tmp/pocket-review\.[A-Za-z0-9]{6}", p) for p in paths
        )
    ):
        return ""
    limit = 256 * 1024
    try:
        with open_owned(Path("/tmp"), Path(paths[index])) as stream:
            before = os.fstat(stream.fileno())
            if (
                before.st_mode & 0o077
                or not 0 < before.st_size <= limit
                or not start <= before.st_mtime_ns // 1_000_000 <= end
                or not start <= before.st_ctime_ns // 1_000_000 <= end
            ):
                return ""
            data = stream.read(limit + 1)
            if (
                len(data) != before.st_size
                or b"\0" in data
                or os.fstat(stream.fileno()).st_ctime_ns != before.st_ctime_ns
            ):
                return ""
            return data.decode()
    except (OSError, UnicodeError):
        return ""
