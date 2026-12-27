"""Local destinations of actual Markdown links in an assistant reply."""

import re
from functools import lru_cache
from types import SimpleNamespace
from urllib.parse import unquote, urlsplit

from markdown_it import MarkdownIt, helpers
from markdown_it.common.normalize_url import validateLink
from markdown_it.common.utils import unescapeAll


def _destination(text, start, end):
    result = helpers.parseLinkDestination(text, start, end)
    # Old replies sometimes omit the angle brackets around a filename with
    # spaces, e.g. /tmp/截图 (1).png. Only extend the destination itself.
    if (
        result.ok
        and result.pos < end
        and text[result.pos] == " "
        and text[start] != "<"
    ):
        match = re.compile(
            r"""[^()\n<>"']*(?:\([^()\n]*\)[^()\n<>"']*)*\.[\w-]+(?=\))"""
        ).match(text, start, end)
        if match and match.end() > result.pos:
            result.pos = match.end()
            result.str = unescapeAll(match[0])
    return result


md = MarkdownIt("js-default")
md.helpers = SimpleNamespace(
    parseLinkLabel=helpers.parseLinkLabel,
    parseLinkTitle=helpers.parseLinkTitle,
    parseLinkDestination=_destination,
)
# This parser never generates HTML. Only the local schemes below are collected.
md.validateLink = lambda href: validateLink(href) or href.lower().startswith("file:/")


def local_path(href):
    if not href or href.startswith(("//", "#", "?")):
        return None
    try:
        url = urlsplit(href)
    except ValueError:
        return None
    if url.scheme not in ("", "file", "sandbox"):
        return None
    if url.netloc and not (url.scheme == "file" and url.netloc == "localhost"):
        return None
    if url.scheme and not url.path.startswith("/"):
        return None
    # Decode after splitting, so %23 and %3F stay part of the filename.
    return unquote(url.path) or None


@lru_cache(maxsize=128)
def local_links(text):
    links = {}
    for block in md.parse(text):
        for token in block.children or ():
            if token.type in ("link_open", "image"):
                href = token.attrGet("href" if token.type == "link_open" else "src")
                if path := local_path(href):
                    links[href] = path
    return tuple(links.items())
