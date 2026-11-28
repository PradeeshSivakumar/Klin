"""Session persistence: save, list, and resume conversations."""

import json
import os
from datetime import datetime, timezone
from pathlib import Path

from forge.context import validate_history


def _sessions_dir(cwd: str | None = None) -> Path:
    root = Path(cwd or os.getcwd())
    return root / ".forge" / "sessions"


def _ensure_gitignore(cwd: str | None = None) -> None:
    root = Path(cwd or os.getcwd())
    gi = root / ".gitignore"
    if gi.is_file():
        text = gi.read_text(encoding="utf-8")
        if ".forge/" not in text.splitlines():
            with open(gi, "a", encoding="utf-8") as f:
                if text and not text.endswith("\n"):
                    f.write("\n")
                f.write(".forge/\n")


def serialize_messages(messages: list) -> list[dict]:
    """Convert SDK content blocks to JSON-serializable dicts."""
    out: list[dict] = []
    for msg in messages:
        content = msg.get("content")
        if isinstance(content, list):
            new_content = [
                b.model_dump() if hasattr(b, "model_dump") else b
                for b in content
            ]
            out.append({"role": msg["role"], "content": new_content})
        else:
            out.append({"role": msg["role"], "content": content})
    return out


def save_session(
    messages: list,
    model: str,
    tokens: dict,
    session_id: str | None = None,
    cwd: str | None = None,
) -> Path:
    """Save session state to `.forge/sessions/<session_id>.json`."""
    _ensure_gitignore(cwd)
    sdir = _sessions_dir(cwd)
    sdir.mkdir(parents=True, exist_ok=True)
    if not session_id:
        session_id = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f")
    data = {
        "id": session_id,
        "model": model,
        "cwd": str(Path(cwd or os.getcwd()).resolve()),
        "created_at": datetime.now(timezone.utc).isoformat(),
        "tokens": tokens,
        "messages": serialize_messages(messages),
    }
    path = sdir / f"{session_id}.json"
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return path


def list_sessions(cwd: str | None = None) -> list[dict]:
    """Return metadata for saved sessions, newest first."""
    sdir = _sessions_dir(cwd)
    if not sdir.is_dir():
        return []
    files = sorted(sdir.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    items: list[dict] = []
    for f in files:
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
            first_prompt = ""
            for m in data.get("messages", []):
                if m.get("role") == "user" and isinstance(m.get("content"), str):
                    first_prompt = m["content"][:60]
                    break
            items.append({
                "id": data.get("id", f.stem),
                "created_at": data.get("created_at", ""),
                "first_prompt": first_prompt,
                "path": f,
            })
        except Exception:
            continue
    return items


def repair_history(messages: list) -> list:
    """If last message is assistant with dangling tool_use, append synthetic tool_results."""
    if not messages:
        return messages
    last = messages[-1]
    if last.get("role") == "assistant" and isinstance(last.get("content"), list):
        tool_ids = [
            b.get("id")
            for b in last["content"]
            if isinstance(b, dict) and b.get("type") == "tool_use"
        ]
        if tool_ids:
            messages.append({
                "role": "user",
                "content": [
                    {
                        "type": "tool_result",
                        "tool_use_id": tid,
                        "content": "ERROR: session was interrupted before this tool ran",
                    }
                    for tid in tool_ids
                ],
            })
    return messages


def load_session(session_id: str | None = None, cwd: str | None = None) -> dict | None:
    """Load a session by ID, or the most recent session if *session_id* is None."""
    sessions = list_sessions(cwd)
    if not sessions:
        return None
    target = None
    if session_id is None:
        target = sessions[0]["path"]
    else:
        for s in sessions:
            if s["id"] == session_id:
                target = s["path"]
                break
    if target is None:
        return None
    data = json.loads(target.read_text(encoding="utf-8"))
    msgs = repair_history(data.get("messages", []))
    validate_history(msgs)
    data["messages"] = msgs
    return data
