"""Sub-agent delegation: focused read-only research in an isolated context."""

from io import StringIO
from rich.console import Console

from forge.tools import TOOLS

SUBAGENT_SYSTEM_PROMPT = (
    "You are a focused read-only research sub-agent. Investigate the codebase using "
    "read_file, glob, grep, ls, and read-only bash commands. "
    "Finish with a concise report of at most 300 words: what you found, with file paths and line numbers."
)

READ_ONLY_TOOLS = [t for t in TOOLS if t["name"] in {"read_file", "glob", "grep", "ls"}]

TASK_TOOL_SCHEMA = {
    "name": "task",
    "description": (
        "Delegate a self-contained investigation or search to a sub-agent with its own context. "
        "Use for questions like 'find where authentication is handled' that would otherwise fill "
        "your context with file reads. The sub-agent returns only a summary."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "description": {"type": "string", "description": "Short 3-5 word summary of the task."},
            "prompt": {"type": "string", "description": "Detailed research instructions for the sub-agent."},
        },
        "required": ["description", "prompt"],
    },
}

subagent_input_tokens = 0
subagent_output_tokens = 0


def run_subagent(client, description: str, prompt: str, console: Console | None = None) -> str:
    """Run a read-only sub-agent in a fresh message list and return its final summary."""
    global subagent_input_tokens, subagent_output_tokens
    from forge.loop import run_agent
    import forge.loop as _loop

    c = console or Console()
    c.print(f"  [dim]⏺ task({description})[/dim]")

    before_in = _loop.total_input_tokens
    before_out = _loop.total_output_tokens

    sub_msgs = [{"role": "user", "content": prompt}]
    quiet_console = Console(file=StringIO())
    run_agent(
        client,
        sub_msgs,
        SUBAGENT_SYSTEM_PROMPT,
        max_turns=15,
        console=quiet_console,
        tools=READ_ONLY_TOOLS,
        enable_compact=False,
    )

    subagent_input_tokens += _loop.total_input_tokens - before_in
    subagent_output_tokens += _loop.total_output_tokens - before_out

    # Extract final assistant text
    for msg in reversed(sub_msgs):
        if msg.get("role") == "assistant":
            content = msg.get("content", "")
            if isinstance(content, str):
                return content[:4000]
            if isinstance(content, list):
                text = "".join(
                    getattr(b, "text", "") if not isinstance(b, dict) else b.get("text", "")
                    for b in content
                    if (getattr(b, "type", None) if not isinstance(b, dict) else b.get("type")) == "text"
                )
                return text[:4000]
    return "(sub-agent returned no text)"
