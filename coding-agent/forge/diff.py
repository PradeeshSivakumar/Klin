"""Colored unified diff rendering for Forge."""

import difflib
from rich.text import Text

MAX_DIFF_LINES = 60


def render_diff(old: str, new: str, path: str) -> Text:
    """Render a colored unified diff between *old* and *new* for *path*."""
    diff_lines = list(
        difflib.unified_diff(
            old.splitlines(keepends=True),
            new.splitlines(keepends=True),
            fromfile=f"a/{path}",
            tofile=f"b/{path}",
            n=3,
        )
    )

    text = Text()
    if not diff_lines:
        text.append("(no changes)", style="dim")
        return text

    total = len(diff_lines)
    shown = diff_lines[:MAX_DIFF_LINES]

    for line in shown:
        line_str = line.rstrip("\r\n")
        if line_str.startswith("+++") or line_str.startswith("---"):
            text.append(line_str + "\n", style="dim")
        elif line_str.startswith("@@"):
            text.append(line_str + "\n", style="cyan")
        elif line_str.startswith("+"):
            text.append(line_str + "\n", style="green")
        elif line_str.startswith("-"):
            text.append(line_str + "\n", style="red")
        else:
            text.append(line_str + "\n")

    if total > MAX_DIFF_LINES:
        text.append(f"... ({total - MAX_DIFF_LINES} more changed lines)\n", style="dim")

    return text


def render_new_file_preview(content: str, path: str) -> Text:
    """Render a preview for a newly created file (first 20 lines)."""
    lines = content.splitlines()
    text = Text()
    text.append(f"New file: {path} ({len(lines)} lines)\n", style="bold green")
    for line in lines[:20]:
        text.append(f"+ {line}\n", style="green")
    if len(lines) > 20:
        text.append(f"... ({len(lines) - 20} more lines)\n", style="dim")
    return text
