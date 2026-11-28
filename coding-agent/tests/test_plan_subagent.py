"""Tests for forge.plan & forge.subagent – Day 3 Phases 3 & 4."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from forge.plan import get_plan_tools, is_plan_bash_allowed


def test_plan_tools_exclude_mutating():
    names = {t["name"] for t in get_plan_tools()}
    assert "write_file" not in names
    assert "edit_file" not in names
    assert "exit_plan" in names
    assert {"read_file", "glob", "grep", "ls"}.issubset(names)


def test_plan_bash_allowlist():
    assert is_plan_bash_allowed("git status")
    assert is_plan_bash_allowed("git diff")
    assert not is_plan_bash_allowed("rm -rf foo")
    assert not is_plan_bash_allowed("find . -delete")


def test_subagent_tools_are_read_only():
    from forge.subagent import READ_ONLY_TOOLS, TASK_TOOL_SCHEMA

    names = {t["name"] for t in READ_ONLY_TOOLS}
    assert "write_file" not in names
    assert "edit_file" not in names
    assert "task" not in names
    assert TASK_TOOL_SCHEMA["name"] == "task"
