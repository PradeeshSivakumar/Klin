"""Tests for search tools (glob, grep, ls) – Phase 3 acceptance checks."""

import os
import shutil
import sys
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import forge.permissions as perms
from forge.tools import glob, grep, ls


@pytest.fixture(autouse=True)
def sandbox_root(tmp_path, monkeypatch):
    """Point PROJECT_ROOT and cwd to tmp_path for every test."""
    monkeypatch.setattr(perms, "PROJECT_ROOT", tmp_path.resolve())
    monkeypatch.chdir(tmp_path)

    # Create sample tree
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "app.py").write_text("def foo():\n    return 1\n")
    (tmp_path / "src" / "util.py").write_text("def helper():\n    return foo()\n")
    (tmp_path / "README.md").write_text("# Demo\n")
    (tmp_path / "venv" / "lib").mkdir(parents=True)
    (tmp_path / "venv" / "lib" / "ignored.py").write_text("def foo(): pass\n")
    return tmp_path


def test_glob_nested_and_ignores_venv():
    res = glob("**/*.py")
    assert "app.py" in res
    assert "util.py" in res
    assert "ignored.py" not in res


def test_grep_finds_matches():
    res = grep("def foo")
    assert "app.py:1:def foo():" in res


def test_grep_invalid_regex():
    res = grep("(")
    assert res.startswith("ERROR: invalid regex:")


def test_grep_python_fallback(monkeypatch):
    monkeypatch.setattr(shutil, "which", lambda _: None)
    res = grep("def foo")
    assert "app.py:1:def foo():" in res
    assert "ignored.py" not in res


def test_ls_depth_1():
    res = ls(depth=1)
    assert "src/" in res
    assert "README.md" in res
    assert "app.py" not in res
    assert "venv" not in res
