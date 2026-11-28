"""Tests for forge.context – Day 3 Phase 1 acceptance checks."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from forge.context import (
    validate_history,
    clear_old_tool_outputs,
    find_safe_cut_point,
    compact_messages,
)


def _make_tool_turn(tid: str, text: str = "out"):
    return [
        {"role": "assistant", "content": [{"type": "tool_use", "id": tid, "name": "read_file", "input": {"path": "a.py"}}]},
        {"role": "user", "content": [{"type": "tool_result", "tool_use_id": tid, "content": text}]},
    ]


def test_validate_history_valid_and_invalid():
    msgs = [
        {"role": "user", "content": "hi"},
        *_make_tool_turn("t1"),
        {"role": "assistant", "content": "done"},
    ]
    assert validate_history(msgs) == []

    broken = [
        {"role": "user", "content": "hi"},
        {"role": "assistant", "content": [{"type": "tool_use", "id": "t1", "name": "bash", "input": {}}]},
        {"role": "user", "content": "next"},
    ]
    assert len(validate_history(broken)) > 0


def test_clear_old_tool_outputs_preserves_recent_and_pairing():
    msgs = [{"role": "user", "content": "start"}]
    for i in range(10):
        msgs.extend(_make_tool_turn(f"t{i}", text=f"result {i}"))

    cleared = clear_old_tool_outputs(msgs, keep_recent=6)
    assert cleared == 4
    assert validate_history(msgs) == []


def test_compaction_on_60_message_history():
    msgs = []
    for i in range(15):
        msgs.append({"role": "user", "content": f"task {i}"})
        msgs.extend(_make_tool_turn(f"t{i}", text=f"output {i}"))
        msgs.append({"role": "assistant", "content": f"finished {i}"})

    assert len(msgs) == 60
    cut = find_safe_cut_point(msgs, keep_user_turns=4)
    assert cut is not None

    class FakeResp:
        content = [type("B", (), {"type": "text", "text": "Summary of work."})()]

    class FakeClient:
        class messages:
            @staticmethod
            def create(**kwargs):
                return FakeResp()

    compacted, _, _ = compact_messages(FakeClient(), msgs, "claude-sonnet-5-5", keep_user_turns=4)
    assert len(compacted) < len(msgs)
    assert validate_history(compacted) == []
