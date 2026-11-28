"""Tests for agent.tools – Phase 1 acceptance checks."""

import os
import sys
import pytest

# Ensure the project root is on sys.path so `agent` is importable.
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from forge.tools import (
    read_file,
    write_file,
    edit_file,
    bash,
    truncate,
    execute_tool,
)


# ---- write_file then read_file round-trip -----------------------------------

def test_write_then_read(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    result = write_file("hello.txt", "line one\nline two\n")
    assert result.startswith("OK:")

    content = read_file("hello.txt")
    assert "1\tline one" in content
    assert "2\tline two" in content


# ---- edit_file: unique string succeeds --------------------------------------

def test_edit_file_unique(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    write_file("app.py", "def foo():\n    return 1\n")
    result = edit_file("app.py", "return 1", "return 42")
    assert result.startswith("OK:")

    content = read_file("app.py")
    assert "return 42" in content


# ---- edit_file: missing string returns ERROR --------------------------------

def test_edit_file_missing_string(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    write_file("app.py", "def foo():\n    return 1\n")
    result = edit_file("app.py", "not_in_file", "replacement")
    assert result.startswith("ERROR:")
    assert "not found" in result


# ---- edit_file: duplicated string returns ERROR -----------------------------

def test_edit_file_duplicate_string(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    write_file("dup.py", "x = 1\nx = 1\n")
    result = edit_file("dup.py", "x = 1", "x = 2")
    assert result.startswith("ERROR:")
    assert "2 times" in result


# ---- bash: simple command ---------------------------------------------------

def test_bash_echo():
    result = bash("echo hi")
    assert "exit_code: 0" in result
    assert "hi" in result


# ---- bash: timeout ----------------------------------------------------------

def test_bash_timeout():
    # Use a Python one-liner that sleeps, works cross-platform
    result = bash('python -c "import time; time.sleep(10)"', timeout=1)
    assert "ERROR:" in result
    assert "timed out" in result


# ---- truncate ---------------------------------------------------------------

def test_truncate_long_string():
    lines = [f"line {i}" for i in range(1000)]
    text = "\n".join(lines)
    result = truncate(text)

    # First and last lines should be preserved
    assert "line 0" in result
    assert "line 999" in result
    # Middle should be truncated
    assert "[truncated" in result
    # Result should be shorter than the original
    assert len(result) < len(text)


# ---- execute_tool: unknown tool ---------------------------------------------

def test_execute_tool_unknown():
    result = execute_tool("nope", {})
    assert result == "ERROR: unknown tool nope"


# ---- edit_file: identical strings -------------------------------------------

def test_edit_file_identical_strings(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    write_file("same.py", "x = 1\n")
    result = edit_file("same.py", "x = 1", "x = 1")
    assert result.startswith("ERROR:")
    assert "identical" in result


# ---- read_file: file not found ----------------------------------------------

def test_read_file_not_found(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    result = read_file("nonexistent.txt")
    assert result.startswith("ERROR:")
    assert "not found" in result
