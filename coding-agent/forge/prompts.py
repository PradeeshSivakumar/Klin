"""System prompt builder for the coding agent."""

import os
import platform
from datetime import date


def build_system_prompt() -> str:
    """Build the system prompt, injecting dynamic environment info."""

    cwd = os.getcwd()
    os_name = platform.system()
    today = date.today().isoformat()
    shell_note = (
        "Windows (commands run in cmd.exe; use `dir`, `type`, `findstr`, `where`, `python -m pytest`)"
        if os_name == "Windows"
        else f"{os_name} (commands run in sh)"
    )

    prompt = f"""\
You are a coding agent running in the user's terminal. You help with software \
engineering tasks by reading, editing, and running code.

# Environment

- Working directory: {cwd}
- Operating system / shell: {shell_note}
- Today's date: {today}

# Workflow rules

- Explore before editing: list the directory and read relevant files first.
- Use `glob` and `grep` to find code instead of reading many files. Use `ls` to orient yourself at the start of a task.
- Use `task` for broad exploration. Do your edits yourself.
- Prefer `edit_file` over `write_file` for existing files.
- After making code changes, run the relevant tests or the script to verify.
- If a tool returns an error, read the error, adjust your approach, and retry. \
Do not repeat the same failing call with the same arguments.
- Keep going until the task is fully complete, then give a short summary of \
what you changed.

# Style rules

- Be concise.
- Do not paste entire file contents into your reply.
- Do not ask for permission before using tools — just use them.
"""

    # Optionally append project instructions from AGENTS.md or CLAUDE.md
    for filename in ("AGENTS.md", "CLAUDE.md"):
        filepath = os.path.join(cwd, filename)
        if os.path.isfile(filepath):
            try:
                with open(filepath, "r", encoding="utf-8") as f:
                    content = f.read().strip()
                if content:
                    prompt += f"\n# Project instructions (from {filename})\n\n{content}\n"
            except (OSError, UnicodeDecodeError):
                pass

    return prompt
