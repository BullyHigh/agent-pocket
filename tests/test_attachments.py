"""Local policy and parsing, without a running Codex server."""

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


def test_registration_does_not_grant_general_file_access(tmp_path):
    configured = tmp_path / "configured"
    opened = tmp_path / "projects" / "existing"
    created = tmp_path / "projects" / "created"
    different = tmp_path / "projects" / "renamed"

    def entry(path, origin, name=None):
        return path, {
            "name": name or path.name,
            "roots": [{"path": str(path)}],
            "metadata": {"agentPocket": origin},
        }

    policy = file_access.FilePolicy.from_projects(
        [configured],
        [entry(opened, "opened"), entry(created, "1"), entry(different, "1", "old")],
        tmp_path,
    )
    for project in (configured, opened, created, different):
        scope = policy.scope(project, "thread")
        assert scope.resolve(project / "photo.jpg", "imageView", True)
        doc = scope.resolve(project / "report.md", "agentMessage", False)
        assert bool(doc) == (project in (configured, created))
    assert not policy.scope(opened, "thread").resolve(
        created / "one.png", "imageView", True
    )


def test_worktree_links_require_current_project_file_access(tmp_path):
    project = tmp_path / "project"
    other = tmp_path / "other"
    policy = file_access.FilePolicy(full=frozenset([project, other]))
    scope = policy.scope(project, "thread")
    tree = ".tmp/worktrees/feature"
    image = f"{tree}/plot.png"
    assert scope.resolve(project / image, "agentMessage", True)
    assert not scope.resolve(project / image, "imageView", True)
    assert not scope.resolve(other / image, "agentMessage", True)
    opened = file_access.FilePolicy(opened=frozenset([project]), home=tmp_path)
    assert not opened.scope(project, "thread").resolve(
        project / tree / "doc.md", "agentMessage", False
    )
    for path in (
        ".tmp/notes.md",
        ".tmp/worktrees/notes.md",
        ".tmp/worktrees/.hidden/doc.md",
        f"{tree}/.git/config",
        f"{tree}/secret.txt",
        f"{tree}/../notes.md",
    ):
        assert not scope.resolve(project / path, "agentMessage", False)


def test_tool_snapshot_does_not_grant_access_to_sensitive_files(tmp_path):
    scope = file_access.Scope(tmp_path, "thread")
    item = {"type": "imageView", "path": str(tmp_path / "secret.png")}
    assert not attachments.collect(item, scope, lambda _: "private").files
