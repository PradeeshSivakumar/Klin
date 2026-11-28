"""The agent loop – heart of the coding agent."""

from rich.console import Console
from rich.text import Text

from forge.context import (
    CONTEXT_LIMIT,
    COMPACT_THRESHOLD,
    apply_message_cache_marker,
    build_cached_system,
    build_cached_tools,
    clear_old_tool_outputs,
    compact_messages,
)
from forge.tools import TOOLS, execute_tool, changed_files

# Model constant – easy to change in one place.
MODEL = "claude-sonnet-5-5"

# Session-level token counters.
total_input_tokens = 0
total_output_tokens = 0
total_cache_read_tokens = 0
total_cache_write_tokens = 0
last_input_tokens = 0


def run_agent(
    client,
    messages: list,
    system: str,
    max_turns: int = 30,
    console: Console | None = None,
    tools: list | None = None,
    enable_compact: bool = True,
) -> list:
    """Run the loop until the model stops calling tools or *max_turns* is hit.

    Mutates and returns *messages*.
    """
    global total_input_tokens, total_output_tokens, total_cache_read_tokens, total_cache_write_tokens, last_input_tokens

    if console is None:
        console = Console()

    active_tools = build_cached_tools(tools if tools is not None else TOOLS)
    cached_system = build_cached_system(system)

    turns_used = 0
    for turn in range(max_turns):
        turns_used = turn + 1

        if enable_compact and last_input_tokens > 0.5 * CONTEXT_LIMIT:
            clear_old_tool_outputs(messages, keep_recent=6)
        if enable_compact and last_input_tokens > COMPACT_THRESHOLD * CONTEXT_LIMIT:
            res = compact_messages(client, messages, MODEL)
            if res is not None:
                new_msgs, old_c, new_c = res
                messages[:] = new_msgs
                console.print(f"[dim]Context compacted: ~{old_c // 4:,} tokens -> ~{new_c // 4:,} tokens[/dim]")

        apply_message_cache_marker(messages)

        # ---- 1. Call the API with streaming --------------------------------
        try:
            with client.messages.stream(
                model=MODEL,
                max_tokens=8192,
                system=cached_system,
                tools=active_tools,
                messages=messages,
            ) as stream:
                for text in stream.text_stream:
                    console.print(text, end="", highlight=False)

                final_message = stream.get_final_message()
        except KeyboardInterrupt:
            console.print("\n[yellow]Interrupted.[/yellow]")
            # Remove a dangling assistant turn that has unanswered tool_use
            _remove_dangling_tool_use(messages)
            return messages
        except Exception as e:
            console.print(f"\n[red]API error: {type(e).__name__}: {e}[/red]")
            _remove_dangling_tool_use(messages)
            return messages

        # ---- Token tracking ------------------------------------------------
        last_input_tokens = final_message.usage.input_tokens
        total_input_tokens += final_message.usage.input_tokens
        total_output_tokens += final_message.usage.output_tokens
        total_cache_read_tokens += getattr(final_message.usage, "cache_read_input_tokens", 0) or 0
        total_cache_write_tokens += getattr(final_message.usage, "cache_creation_input_tokens", 0) or 0

        # Print a newline after streamed text (if any text was printed)
        if any(
            block.type == "text" and block.text
            for block in final_message.content
        ):
            console.print()

        # ---- 2. Append the assistant turn ----------------------------------
        messages.append({"role": "assistant", "content": final_message.content})

        # ---- max_tokens guard ----------------------------------------------
        if final_message.stop_reason == "max_tokens":
            console.print(
                "\n[yellow]⚠ Response hit max_tokens limit.[/yellow]"
            )
            break

        # ---- 3. Done? ------------------------------------------------------
        if final_message.stop_reason != "tool_use":
            break

        # ---- 4. Process every tool_use block -------------------------------
        tool_results = []
        for block in final_message.content:
            if block.type != "tool_use":
                continue

            # One-line summary
            summary_arg = ""
            if block.name == "bash" and "command" in block.input:
                summary_arg = block.input["command"]
            elif "path" in block.input:
                summary_arg = block.input["path"]
            console.print(
                Text(f"  ⏺ {block.name}({summary_arg})", style="dim")
            )

            # Execute
            result = execute_tool(block.name, block.input)

            # Display result preview
            _print_tool_result(console, result)

            tool_results.append(
                {
                    "type": "tool_result",
                    "tool_use_id": block.id,
                    "content": result,
                }
            )

        # ---- 5. Append ONE user message with ALL tool results --------------
        messages.append({"role": "user", "content": tool_results})

    else:
        # for/else: max_turns exhausted
        console.print(
            f"\n[yellow]⚠ Reached max turns ({max_turns}).[/yellow]"
        )

    console.print(
        f"[dim]turns: {turns_used} | tokens: {total_input_tokens:,}/{total_output_tokens:,} | files changed: {len(changed_files)}[/dim]"
    )
    return messages


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _print_tool_result(console: Console, result: str) -> None:
    """Print a short preview of a tool result."""
    lines = result.splitlines()
    preview = "\n".join(lines[:5])
    if result.startswith("ERROR:"):
        console.print(Text(f"    {preview}", style="red"))
    else:
        if len(lines) > 5:
            preview += f"\n    ... ({len(lines) - 5} more lines)"
        console.print(Text(f"    {preview}", style="dim"))


def _remove_dangling_tool_use(messages: list) -> None:
    """Remove the last assistant message if it contains unanswered tool_use blocks."""
    if not messages or messages[-1].get("role") != "assistant":
        return
    content = messages[-1].get("content", [])
    if not isinstance(content, list):
        return
    has_tool_use = any(
        (isinstance(b, dict) and b.get("type") == "tool_use")
        or (hasattr(b, "type") and getattr(b, "type") == "tool_use")
        for b in content
    )
    if has_tool_use:
        messages.pop()
