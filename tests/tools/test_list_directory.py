"""Tests for the read-only list_directory tool."""

from __future__ import annotations

from openjarvis.tools.list_directory import ListDirectoryTool


def _make(tmp_path):
    (tmp_path / "b.txt").write_text("hello", encoding="utf-8")
    (tmp_path / "a_folder").mkdir()
    (tmp_path / ".hidden").write_text("x", encoding="utf-8")
    return tmp_path


def test_read_only_spec():
    spec = ListDirectoryTool([]).spec
    assert spec.name == "list_directory"
    assert spec.requires_confirmation is False


def test_lists_folders_first_and_hides_dotfiles(tmp_path):
    d = _make(tmp_path)
    result = ListDirectoryTool([]).execute(path=str(d))
    assert result.success
    body = result.content.splitlines()[1:]
    assert body[0].startswith("[folder] a_folder/")
    assert body[1].startswith("[file]   b.txt")
    assert ".hidden" not in result.content


def test_show_hidden_and_limit(tmp_path):
    d = _make(tmp_path)
    result = ListDirectoryTool([]).execute(path=str(d), show_hidden=True, max_entries=1)
    assert "3 item(s), showing the first 1" in result.content


def test_tilde_expands(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    _make(tmp_path)
    assert ListDirectoryTool([]).execute(path="~").success


def test_missing_and_not_a_folder(tmp_path):
    d = _make(tmp_path)
    tool = ListDirectoryTool([])
    assert "not found" in tool.execute(path=str(d / "nope")).content
    assert "Not a folder" in tool.execute(path=str(d / "b.txt")).content


def test_respects_allowed_dirs(tmp_path):
    inside = tmp_path / "inside"
    inside.mkdir()
    tool = ListDirectoryTool([str(inside)])
    assert tool.execute(path=str(inside)).success
    assert "Access denied" in tool.execute(path=str(tmp_path)).content
