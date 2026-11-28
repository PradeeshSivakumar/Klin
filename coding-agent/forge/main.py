"""CLI entry point and REPL for Forge."""

import os
import subprocess
import sys

import anthropic
from rich.console import Console
from rich.text import Text

import forge.permissions as perms
from forge.context import compact_messages
from forge.loop import run_agent, _remove_dangling_tool_use, MODEL
from forge.prompts import build_system_prompt
from forge.session import list_sessions, load_session, save_session
from forge.tools import TOOLS, changed_files

# Editable pricing constants (USD per 1M tokens)
INPUT_COST_PER_M = 3.00
OUTPUT_COST_PER_M = 15.00
_SESSION_SNAPSHOT: str | None = None


def _print_help(console: Console) -> None:
    console.print("[bold]Commands:[/bold]")
    console.print("  /help         – show this message")
    console.print("  /clear        – reset conversation history")
    console.print("  /cost         – show token usage and estimated cost")
    console.print("  /tools        – list available tools")
    console.print("  /permissions  – show/reset always-allowed tools & commands")
    console.print("  /diff         – show uncommitted git diff")
    console.print("  /undo         – revert uncommitted git changes")
    console.print("  /compact      – summarize older conversation turns")
    console.print("  /sessions     – list saved sessions")
    console.print("  /resume <id>  – resume a saved session")
    console.print("  /save         – save current session")
    console.print("  /plan         – toggle read-only plan mode")
    console.print("  /exit         – quit (also /quit)")


def _in_git_repo() -> bool:
    res = subprocess.run(["git", "rev-parse", "--is-inside-work-tree"], capture_output=True, text=True)
    return res.returncode == 0


def _handle_slash(cmd: str, messages: list, console: Console) -> bool:
    """Handle a slash command. Returns True if the REPL should exit."""
    if cmd in ("/exit", "/quit"):
        console.print("[dim]Goodbye.[/dim]")
        return True
    if cmd == "/clear":
        messages.clear()
        console.print("[dim]Conversation cleared.[/dim]")
    elif cmd == "/cost":
        import forge.loop as _loop
        in_tok = _loop.total_input_tokens
        out_tok = _loop.total_output_tokens
        cr = _loop.total_cache_read_tokens
        cw = _loop.total_cache_write_tokens
        hit_rate = (cr / (cr + in_tok) * 100) if (cr + in_tok) > 0 else 0.0
        cost = (in_tok / 1_000_000) * INPUT_COST_PER_M + (out_tok / 1_000_000) * OUTPUT_COST_PER_M
        console.print(
            f"[dim]Tokens — input: {in_tok:,}  output: {out_tok:,}  "
            f"cache read: {cr:,}  cache write: {cw:,}  hit rate: {hit_rate:.1f}%  "
            f"est. cost: ${cost:.4f}[/dim]"
        )
    elif cmd == "/tools":
        for t in TOOLS:
            console.print(f"  [bold]{t['name']}[/bold]: {t['description'].splitlines()[0]}")
    elif cmd == "/permissions":
        if not perms.ALWAYS_ALLOWED:
            console.print("[dim]No always-allowed tools or commands.[/dim]")
        else:
            console.print("[bold]Always allowed:[/bold] " + ", ".join(sorted(perms.ALWAYS_ALLOWED)))
    elif cmd == "/permissions reset":
        perms.ALWAYS_ALLOWED.clear()
        console.print("[dim]Cleared all always-allowed permissions.[/dim]")
    elif cmd == "/diff":
        if not _in_git_repo():
            console.print("[yellow]Not inside a git repository.[/yellow]")
        else:
            res = subprocess.run(["git", "diff"], capture_output=True, text=True)
            if not res.stdout.strip():
                console.print("[dim]No uncommitted changes.[/dim]")
            else:
                for line in res.stdout.splitlines():
                    if line.startswith("+") and not line.startswith("+++"):
                        console.print(Text(line, style="green"))
                    elif line.startswith("-") and not line.startswith("---"):
                        console.print(Text(line, style="red"))
                    elif line.startswith("@@"):
                        console.print(Text(line, style="cyan"))
                    else:
                        console.print(Text(line, style="dim"))
    elif cmd == "/undo":
        if not _in_git_repo():
            console.print("[yellow]Not inside a git repository.[/yellow]")
        elif not changed_files:
            console.print("[dim]No files edited by the agent this session.[/dim]")
        else:
            files = sorted(changed_files)
            console.print("[bold]Agent-edited files:[/bold] " + ", ".join(files))
            ans = input("Restore these files to session start? [y/N]: ").strip().lower()
            if ans in ("y", "yes"):
                ref = _SESSION_SNAPSHOT or "HEAD"
                subprocess.run(["git", "checkout", ref, "--", *files], check=False)
                changed_files.clear()
                console.print("[dim]Restored.[/dim]")
            else:
                console.print("[dim]Cancelled.[/dim]")
    elif cmd == "/sessions":
        items = list_sessions()
        if not items:
            console.print("[dim]No saved sessions.[/dim]")
        else:
            for s in items[:10]:
                console.print(f"  [bold]{s['id']}[/bold]  {s['created_at'][:19]}  {s['first_prompt']}")
    elif cmd.startswith("/resume"):
        parts = cmd.split(maxsplit=1)
        sid = parts[1].strip() if len(parts) > 1 else None
        data = load_session(sid)
        if not data:
            console.print("[yellow]Session not found.[/yellow]")
        else:
            messages.clear()
            messages.extend(data["messages"])
            console.print(f"[dim]Resumed session {data['id']} ({len(messages)} messages)[/dim]")
    elif cmd == "/save":
        import forge.loop as _loop
        p = save_session(messages, MODEL, {"input": _loop.total_input_tokens, "output": _loop.total_output_tokens})
        console.print(f"[dim]Saved session to {p}[/dim]")
    elif cmd == "/help":
        _print_help(console)
    else:
        console.print(f"[yellow]Unknown command: {cmd}. Type /help for commands.[/yellow]")
    return False


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    console = Console()

    args = sys.argv[1:]
    if "--yes" in args or "-y" in args:
        perms.AUTO_APPROVE = True
        args = [a for a in args if a not in ("--yes", "-y")]
    plan_mode = False
    if "--plan" in args:
        plan_mode = True
        args = [a for a in args if a != "--plan"]
    stats_file = None
    if "--stats-file" in args:
        idx = args.index("--stats-file")
        if idx + 1 < len(args):
            stats_file = args[idx + 1]
            del args[idx : idx + 2]

    # --- API key check ------------------------------------------------------
    if not os.environ.get("ANTHROPIC_API_KEY"):
        console.print(
            "[red]Error: ANTHROPIC_API_KEY environment variable is not set.[/red]\n"
            "Set it with:  export ANTHROPIC_API_KEY=<your-key>"
        )
        sys.exit(1)

    client = anthropic.Anthropic()
    system = build_system_prompt()
    messages: list = []

    global _SESSION_SNAPSHOT
    if _in_git_repo():
        snap = subprocess.run(["git", "stash", "create"], capture_output=True, text=True)
        _SESSION_SNAPSHOT = snap.stdout.strip() or None

    # --- Banner -------------------------------------------------------------
    mode_tag = "  [bold red][--yes AUTO-APPROVE][/bold red]" if perms.AUTO_APPROVE else ""
    console.print(f"[bold]Forge[/bold]  model={MODEL}  cwd={os.getcwd()}{mode_tag}")
    for fname in ("AGENTS.md", "CLAUDE.md"):
        if os.path.isfile(os.path.join(os.getcwd(), fname)):
            console.print(f"[dim]Loaded project instructions from {fname}[/dim]")
    console.print("Type [bold]/help[/bold] for commands, [bold]/exit[/bold] to quit.\n")

    # --- One-shot mode ------------------------------------------------------
    if args:
        task = " ".join(args)
        console.print(f"[dim]> {task}[/dim]")
        messages.append({"role": "user", "content": task})
        try:
            run_agent(client, messages, system, console=console)
        except KeyboardInterrupt:
            console.print("\n[yellow]Interrupted.[/yellow]")
            _remove_dangling_tool_use(messages)
        if stats_file:
            import json
            import forge.loop as _loop
            with open(stats_file, "w", encoding="utf-8") as f:
                json.dump({
                    "input_tokens": _loop.total_input_tokens,
                    "output_tokens": _loop.total_output_tokens,
                }, f)
        return

    # --- Interactive REPL ---------------------------------------------------
    while True:
        try:
            text = input("> ").strip()
        except KeyboardInterrupt:
            console.print("\n[dim]Use /exit to quit.[/dim]")
            continue
        except EOFError:
            console.print("\n[dim]Goodbye.[/dim]")
            break

        if not text:
            continue

        if text.startswith("/"):
            if _handle_slash(text.lower(), messages, console):
                break
            continue

        messages.append({"role": "user", "content": text})
        try:
            run_agent(client, messages, system, console=console)
        except KeyboardInterrupt:
            console.print("\n[yellow]Interrupted.[/yellow]")
            _remove_dangling_tool_use(messages)


if __name__ == "__main__":
    main()
