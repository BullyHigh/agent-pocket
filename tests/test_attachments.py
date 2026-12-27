"""Local policy and parsing, without a running Codex server."""

from urllib.parse import quote
from uuid import uuid4

import attachments
import file_access


def test_upload_list_must_be_valid_as_a_whole(tmp_path, monkeypatch):
    monkeypatch.setattr(file_access, "STORE", tmp_path / ".pocket")
    project = tmp_path / "project"
    scope = file_access.Scope(project, "thread")
    first = file_access.upload_dir(project) / str(uuid4()) / "one.txt"
    text = "保留正文" + attachments.MARKER + f"{first}\n{project}/other.txt"
    item = {"type": "userMessage", "content": [{"type": "text", "text": text}]}
    result = attachments.collect(item, scope)
    assert result.text is None
    assert not result.files


def test_reply_links_follow_markdown_and_keep_code_examples_literal(tmp_path):
    scope = file_access.Scope(tmp_path, "t", all_files=True)
    text = """
- [`交接.md`](docs/中文.md#L3)
- [复查][ref]
- [例子](<docs/语音 参数.json>)
- [试听](docs/样本 (1).wav)
- [附件](sandbox:/mnt/data/a%23b.pdf)
- [外部](https://example.com/a.pdf) [远程](file://other/path)
- [网页](//example.com/doc) [锚点](#table)
- `[代码](inline.md)`

~~~md
[围栏](fenced.md)
~~~

    [缩进](indent.md)

[ref]: docs/%E4%B8%AD%E6%96%87.md "同一文件"
"""
    parsed = attachments.collect({"type": "agentMessage", "text": text}, scope)
    assert [asset.name for asset in parsed.files] == [
        "中文.md",
        "语音 参数.json",
        "样本 (1).wav",
        "a#b.pdf",
    ]
    assert parsed.links == {
        quote("docs/中文.md") + "#L3": 0,
        quote("docs/中文.md"): 0,
        quote("docs/语音 参数.json"): 1,
        quote("docs/样本 (1).wav", safe="/()"): 2,
        "sandbox:/mnt/data/a%23b.pdf": 3,
    }


def test_personal_files_follow_the_service_user(tmp_path):
    scope = file_access.Scope(tmp_path, "t", all_files=True)
    root = tmp_path / ".hidden"
    root.mkdir()
    target = root / "secret.txt"
    target.write_text("content")
    link = tmp_path / "link"
    link.symlink_to(root)
    for path in (target, link / target.name):
        item = {"type": "agentMessage", "text": f"[读]({path.as_uri()})"}
        assert attachments.collect(item, scope).files[0].read()[0] == b"content"


def test_scoped_projects_keep_worktree_and_path_boundaries(tmp_path):
    scope = file_access.Scope(tmp_path, "t", project_files=True)
    tree = ".tmp/worktrees/feature"
    assert scope.resolve(tmp_path / tree / "doc.md", "agentMessage", False)
    for path in (
        ".tmp/notes.md",
        ".tmp/worktrees/notes.md",
        ".tmp/worktrees/.hidden/doc.md",
        f"{tree}/.git/config",
        f"{tree}/secret.txt",
        f"{tree}/../notes.md",
    ):
        assert not scope.resolve(tmp_path / path, "agentMessage", False)


def test_archived_replies_respect_the_file_scope(tmp_path, monkeypatch):
    monkeypatch.setattr(file_access, "STORE", tmp_path / ".store")
    restricted = file_access.Scope(tmp_path, "thread")
    personal = file_access.Scope(tmp_path, "thread", all_files=True)
    for path in (tmp_path / "secret.txt", tmp_path / ".hidden" / "report.md"):
        copy = file_access.delivery_path("thread", path)
        copy.parent.mkdir(parents=True, exist_ok=True)
        copy.write_bytes(b"archive")
        item = {"type": "agentMessage", "text": f"[旧文档]({path})"}
        assert not attachments.collect(item, restricted).files
        assert attachments.collect(item, personal).files[0].read()[0] == b"archive"


def test_tool_snapshot_does_not_grant_access_to_sensitive_files(tmp_path):
    scope = file_access.Scope(tmp_path, "thread")
    item = {"type": "imageView", "path": str(tmp_path / "secret.png")}
    assert not attachments.collect(item, scope, lambda _: "private").files
