"""Context management: history validation, tool output clearing, compaction, and prompt caching."""

import copy

CONTEXT_LIMIT = 200_000
COMPACT_THRESHOLD = 0.7

# ---------------------------------------------------------------------------
# History validator
# ---------------------------------------------------------------------------


def _get_block_type(block) -> str | None:
    if isinstance(block, dict):
        return block.get("type")
    return getattr(block, "type", None)


def _get_block_attr(block, attr: str):
    if isinstance(block, dict):
        return block.get(attr)
    return getattr(block, attr, None)


def validate_history(messages: list) -> list[str]:
    """Return a list of validation errors (empty list means valid)."""
    errors: list[str] = []
    if not messages:
        return errors

    for i, msg in enumerate(messages):
        role = msg.get("role")
        if role not in ("user", "assistant"):
            errors.append(f"msg {i}: invalid role {role!r}")
            continue
        if i > 0 and role == messages[i - 1].get("role"):
            errors.append(f"msg {i}: consecutive {role} messages")

        if role == "assistant":
            content = msg.get("content", [])
            if isinstance(content, list):
                tool_ids = [
                    _get_block_attr(b, "id")
                    for b in content
                    if _get_block_type(b) == "tool_use"
                ]
                if tool_ids:
                    if i + 1 >= len(messages) or messages[i + 1].get("role") != "user":
                        errors.append(f"msg {i}: assistant tool_use has no following user message")
                        continue
                    next_content = messages[i + 1].get("content", [])
                    result_ids = {
                        _get_block_attr(b, "tool_use_id")
                        for b in (next_content if isinstance(next_content, list) else [])
                        if _get_block_type(b) == "tool_result"
                    }
                    for tid in tool_ids:
                        if tid not in result_ids:
                            errors.append(f"msg {i}: missing tool_result for {tid}")
    return errors


# ---------------------------------------------------------------------------
# Cheap first step: clear old tool outputs
# ---------------------------------------------------------------------------


def clear_old_tool_outputs(messages: list, keep_recent: int = 6) -> int:
    """Replace content of old tool_result blocks, keeping *keep_recent*. Returns count cleared."""
    locations: list[tuple[int, int]] = []
    for mi, msg in enumerate(messages):
        if msg.get("role") != "user":
            continue
        content = msg.get("content")
        if not isinstance(content, list):
            continue
        for bi, block in enumerate(content):
            if _get_block_type(block) == "tool_result":
                locations.append((mi, bi))

    if len(locations) <= keep_recent:
        return 0

    to_clear = locations[:-keep_recent] if keep_recent > 0 else locations
    cleared = 0
    for mi, bi in to_clear:
        block = messages[mi]["content"][bi]
        if isinstance(block, dict) and block.get("content") != "[output cleared to save context]":
            block["content"] = "[output cleared to save context]"
            cleared += 1
    return cleared


# ---------------------------------------------------------------------------
# Summarization (compaction)
# ---------------------------------------------------------------------------


def _is_plain_user_text(msg: dict) -> bool:
    if msg.get("role") != "user":
        return False
    content = msg.get("content")
    if isinstance(content, str):
        return True
    if isinstance(content, list):
        return not any(_get_block_type(b) == "tool_result" for b in content)
    return False


def find_safe_cut_point(messages: list, keep_user_turns: int = 4) -> int | None:
    """Find index of a plain user text message keeping >= *keep_user_turns* user turns."""
    plain_indices = [i for i, m in enumerate(messages) if _is_plain_user_text(m)]
    if len(plain_indices) <= keep_user_turns:
        return None
    cut = plain_indices[-keep_user_turns]
    return cut if cut > 0 else None


def _serialize_for_summary(messages: list) -> str:
    lines: list[str] = []
    for msg in messages:
        role = msg.get("role", "unknown").upper()
        content = msg.get("content", "")
        if isinstance(content, str):
            lines.append(f"{role}: {content}")
        elif isinstance(content, list):
            parts: list[str] = []
            for b in content:
                btype = _get_block_type(b)
                if btype == "text":
                    parts.append(str(_get_block_attr(b, "text") or ""))
                elif btype == "tool_use":
                    name = _get_block_attr(b, "name")
                    inp = _get_block_attr(b, "input")
                    parts.append(f"[tool: {name}({inp})]")
                elif btype == "tool_result":
                    res = str(_get_block_attr(b, "content") or "")[:500]
                    parts.append(f"[result: {res}]")
            lines.append(f"{role}: " + " ".join(parts))
    return "\n".join(lines)


def compact_messages(client, messages: list, model: str, keep_user_turns: int = 4) -> tuple[list, int, int] | None:
    """Summarize older messages. Returns (new_messages, old_chars, new_chars) or None."""
    cut = find_safe_cut_point(messages, keep_user_turns=keep_user_turns)
    if cut is None:
        return None

    old_msgs = messages[:cut]
    recent_msgs = messages[cut:]
    serialized = _serialize_for_summary(old_msgs)

    prompt = (
        "Summarize this coding session so work can continue without the original messages. "
        "Include: the user's goal, files read/created/modified (with paths), decisions made, "
        "commands run and their key results, current state, and any unresolved errors or next steps. "
        "Be specific and concise.\n\n"
        f"{serialized}"
    )

    resp = client.messages.create(
        model=model,
        max_tokens=1500,
        messages=[{"role": "user", "content": prompt}],
    )
    summary_text = "".join(
        getattr(b, "text", "") for b in resp.content if getattr(b, "type", None) == "text"
    ).strip()

    new_messages = [
        {"role": "user", "content": f"Summary of earlier conversation:\n{summary_text}"},
        {"role": "assistant", "content": "Understood. Continuing."},
        *recent_msgs,
    ]
    return new_messages, len(serialized), len(summary_text)


# ---------------------------------------------------------------------------
# Prompt caching helpers
# ---------------------------------------------------------------------------


def build_cached_system(system: str) -> list[dict]:
    """Return system prompt as a content block list with ephemeral cache_control."""
    return [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}]


def build_cached_tools(tools: list[dict]) -> list[dict]:
    """Return a copy of *tools* with cache_control on the last tool definition."""
    if not tools:
        return []
    copied = copy.deepcopy(tools)
    copied[-1]["cache_control"] = {"type": "ephemeral"}
    return copied


def apply_message_cache_marker(messages: list) -> list:
    """Return a shallow-copied message list with cache_control on the last block only."""
    if not messages:
        return messages
    # Strip any prior cache_control from dict blocks
    for msg in messages:
        content = msg.get("content")
        if isinstance(content, list):
            for b in content:
                if isinstance(b, dict) and "cache_control" in b:
                    del b["cache_control"]

    last = messages[-1]
    content = last.get("content")
    if isinstance(content, str):
        last["content"] = [{"type": "text", "text": content, "cache_control": {"type": "ephemeral"}}]
    elif isinstance(content, list) and content:
        last_block = content[-1]
        if isinstance(last_block, dict):
            last_block["cache_control"] = {"type": "ephemeral"}
    return messages
