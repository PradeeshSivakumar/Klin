"""Tests for forge.session – Day 3 Phase 2 acceptance checks."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from forge.context import validate_history
from forge.session import save_session, load_session, list_sessions


def test_save_and_resume_session(tmp_path):
    msgs = [
        {"role": "user", "content": "create hello.py"},
        {"role": "assistant", "content": "Created hello.py."},
    ]
    save_session(msgs, "claude-sonnet-5-5", {"input": 10, "output": 5}, session_id="s1", cwd=str(tmp_path))

    sessions = list_sessions(cwd=str(tmp_path))
    assert len(sessions) == 1
    assert sessions[0]["id"] == "s1"

    loaded = load_session("s1", cwd=str(tmp_path))
    assert loaded is not None
    assert loaded["messages"] == msgs


def test_resume_repairs_dangling_tool_use(tmp_path):
    msgs = [
        {"role": "user", "content": "run tests"},
        {"role": "assistant", "content": [{"type": "tool_use", "id": "t1", "name": "bash", "input": {"command": "pytest"}}]},
    ]
    save_session(msgs, "claude-sonnet-5-5", {}, session_id="crashed", cwd=str(tmp_path))
    loaded = load_session(cwd=str(tmp_path))
    assert loaded is not None
    assert validate_history(loaded["messages"]) == []
    assert loaded["messages"][-1]["role"] == "user"
    assert "interrupted" in loaded["messages"][-1]["content"][0]["content"]
