"""Plan mode: read-only research and user-approved execution."""

from rich.console import Console
from rich.panel import Panel

from forge.tools import TOOLS

PLAN_MODE_PROMPT = (
    "\n# Plan Mode\n"
    "You are in plan mode. Investigate the codebase, then produce a step-by-step plan "
    "listing the files you will change and why. Do not attempt to modify anything.\n"
    "When your plan is ready, call `exit_plan(plan=...)`."
)

READ_ONLY_NAMES = {"read_file", "glob", "grep", "ls", "bash"}

EXIT_PLAN_SCHEMA = {
    "name": "exit_plan",
    "description": "Present your completed plan to the user for approval before making any edits.",
    "input_schema": {
        "type": "object",
        "properties": {
            "plan": {"type": "string", "description": "Step-by-step plan of files to change and why."},
        },
        "required": ["plan"],
    },
}

_ALLOWED_PLAN_BASH_PREFIXES = (
    "git status",
    "git diff",
    "git log",
    "cat ",
    "head ",
    "tail ",
    "wc ",
    "ls",
    "find ",
    "dir",
    "type ",
    "findstr ",
    "where ",
    "more ",
)


def is_plan_bash_allowed(command: str) -> bool:
    """Return True if *command* is in the read-only plan-mode allow-list."""
    cmd = command.strip()
    if "-delete" in cmd or "-exec" in cmd:
        return False
    return any(cmd == p.strip() or cmd.startswith(p) for p in _ALLOWED_PLAN_BASH_PREFIXES)


def get_plan_tools() -> list[dict]:
    """Return the read-only toolset plus exit_plan."""
    ro = [t for t in TOOLS if t["name"] in READ_ONLY_NAMES]
    return [*ro, EXIT_PLAN_SCHEMA]


def handle_exit_plan(plan: str, console: Console | None = None) -> tuple[str, bool]:
    """Display *plan* and ask user to approve, edit, or cancel.

    Returns (tool_result_str, approved).
    """
    c = console or Console()
    c.print(Panel(plan, title="Proposed Plan", border_style="cyan"))
    choice = input("(a)pprove and execute / (e)dit feedback / (c)ancel: ").strip().lower()
    if choice in ("a", "approve"):
        return "Plan approved. Execute it.", True
    if choice in ("e", "edit"):
        fb = input("Feedback: ").strip()
        return f"User requested changes to the plan: {fb}", False
    return "ERROR: user cancelled the plan", False
