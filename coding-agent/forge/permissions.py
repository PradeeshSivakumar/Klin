"""Path sandboxing, command denylist, and permission prompts for Forge."""

import os
import re
import sys
from pathlib import Path

from rich.console import Console
from rich.text import Text

from forge.diff import render_diff, render_new_file_preview

# Set once at startup; tests may monkeypatch this.
PROJECT_ROOT = Path(os.getcwd()).resolve()

# Session-level permission state
ALWAYS_ALLOWED: set[str] = set()
AUTO_APPROVE: bool = False

_console = Console()

# ---------------------------------------------------------------------------
# Phase 1: Path sandboxing
# ---------------------------------------------------------------------------


def resolve_safe(path: str) -> Path:
    """Resolve *path* inside PROJECT_ROOT, raising PermissionError if it escapes."""
    expanded = Path(os.path.expanduser(path))
    if expanded.is_absolute():
        resolved = expanded.resolve()
    else:
        resolved = (PROJECT_ROOT / expanded).resolve()

    if not os.path.normcase(str(resolved)).startswith(os.path.normcase(str(PROJECT_ROOT))):
        raise PermissionError(f"path is outside the project directory: {path}")
    if not resolved.is_relative_to(PROJECT_ROOT):
        raise PermissionError(f"path is outside the project directory: {path}")

    return resolved


def is_sensitive_write(resolved: Path) -> str | None:
    """Return an error reason if writing to *resolved* is blocked, else None."""
    if resolved.name == ".env":
        return "ERROR: writing to .env files is blocked"
    try:
        rel = resolved.relative_to(PROJECT_ROOT)
        if ".git" in rel.parts:
            return "ERROR: writing to .git/ internals is blocked"
    except ValueError:
        pass
    return None


# ---------------------------------------------------------------------------
# Phase 2: Command denylist
# ---------------------------------------------------------------------------

_DANGEROUS_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (
        re.compile(r"\brm\s+.*(-[a-z]*r[a-z]*f|-[a-z]*f[a-z]*r|--recursive\s+--force|--force\s+--recursive).*\s+(/|~|\$HOME|/\*)\b", re.I),
        "recursive force delete on root or home",
    ),
    (re.compile(r"\brm\s+-[a-z]*rf\s+(/|~|\$HOME|\*)\s*$", re.I), "recursive force delete on root or home"),
    (re.compile(r"\bsudo\b|\bsu\s+-", re.I), "privilege escalation (sudo/su)"),
    (re.compile(r"\b(curl|wget)\b.*\|\s*(sh|bash|python)\b", re.I), "piping remote script to shell"),
    (re.compile(r"\bmkfs\b", re.I), "filesystem format (mkfs)"),
    (re.compile(r"\bdd\s+if=.*\bof=/dev/", re.I), "raw disk write (dd)"),
    (re.compile(r">\s*/dev/sd[a-z]", re.I), "raw write to block device"),
    (re.compile(r":\(\)\s*\{\s*:\s*\|\s*:\s*&\s*\}\s*;\s*:"), "fork bomb"),
    (re.compile(r"\bchmod\s+-R\s+777\s+/", re.I), "recursive chmod 777 on /"),
    (re.compile(r"\bchown\s+-R\b.*\s+/", re.I), "recursive chown on /"),
    (re.compile(r"\bgit\s+push\b.*(--force|-f)\b", re.I), "force push to remote"),
    (re.compile(r"\b(shutdown|reboot)\b", re.I), "system shutdown/reboot"),
    # Windows-specific dangerous patterns
    (re.compile(r"\b(rmdir|rd)\s+.*(/s|/q)", re.I), "Windows recursive directory delete"),
    (re.compile(r"\bdel\s+.*(/f|/s)", re.I), "Windows force/recursive file delete"),
    (re.compile(r"\bformat\s+[a-z]:", re.I), "Windows disk format"),
    (re.compile(r"\bRemove-Item\b.*-Recurse.*-Force|\bRemove-Item\b.*-Force.*-Recurse", re.I), "PowerShell recursive force delete"),
    (re.compile(r"\bdiskpart\b", re.I), "Windows diskpart"),
    (re.compile(r"\breg\s+delete\b", re.I), "Windows registry delete"),
    (re.compile(r"\bshutdown\s+/", re.I), "Windows shutdown"),
    (re.compile(r"\bpowershell\b.*-enc\b", re.I), "encoded PowerShell command"),
]


def is_dangerous(command: str) -> str | None:
    """Return a reason string if *command* is hard-blocked, else None."""
    for pattern, reason in _DANGEROUS_PATTERNS:
        if pattern.search(command):
            return reason
    return None


# ---------------------------------------------------------------------------
# Phase 2 / Day 3 Phase 0: Permission prompts & guards
# ---------------------------------------------------------------------------

NEEDS_APPROVAL = {"write_file", "edit_file", "bash"}
_CHAIN_OPERATORS = re.compile(r"(;|&&|\|\||\||&|`|\$\(|>|<)")
_SAFE_ABS_PREFIXES = ("/usr/bin", "/bin", "/tmp", "/dev/null")
_DRIVE_ABS_RE = re.compile(r"^[a-zA-Z]:[/\\]")


def is_chained_command(command: str) -> bool:
    """Return True if *command* contains shell chaining, pipes, or redirection."""
    return bool(_CHAIN_OPERATORS.search(command))


def check_bash_paths(command: str) -> str | None:
    """Guard against '..' or absolute paths outside PROJECT_ROOT in bash commands."""
    for token in command.split():
        cleaned = token.strip("\"'")
        if ".." in cleaned.replace("\\", "/").split("/"):
            return f"ERROR: blocked: path traversal '..' in bash command: {cleaned}"
        is_abs = (cleaned.startswith("/") and not any(cleaned.startswith(p) for p in _SAFE_ABS_PREFIXES)) or bool(_DRIVE_ABS_RE.match(cleaned)) or cleaned.startswith("\\\\")
        if is_abs:
            try:
                resolved = Path(cleaned).resolve()
                if not resolved.is_relative_to(PROJECT_ROOT):
                    return f"ERROR: blocked: path outside project root in bash: {cleaned}"
            except OSError:
                return f"ERROR: blocked: invalid path in bash: {cleaned}"
    return None


def _permission_key(tool_name: str, args: dict) -> str:
    if tool_name == "bash":
        cmd = args.get("command", "").strip()
        first_word = cmd.split()[0] if cmd else ""
        return f"bash:{first_word}"
    return tool_name


def ask_permission(tool_name: str, summary: str, detail: str | Text | None = None) -> tuple[bool, str | None, bool]:
    """Prompt the user for permission.

    Returns (allowed, deny_reason, always_allow).
    """
    if not sys.stdin.isatty():
        return False, "no terminal available for approval", False

    _console.print(f"\n[bold yellow]Permission required:[/bold yellow] {tool_name} — {summary}")
    if detail:
        _console.print(detail)

    while True:
        choice = input("Allow? [y]es / [n]o / [a]lways / [d]eny with reason: ").strip().lower()
        if choice in ("y", "yes"):
            return True, None, False
        if choice in ("a", "always"):
            return True, None, True
        if choice in ("n", "no"):
            return False, None, False
        if choice in ("d", "deny"):
            reason = input("Reason: ").strip()
            return False, reason or None, False
        _console.print("[dim]Please enter y, n, a, or d.[/dim]")


def check_permission(tool_name: str, args: dict, preview_detail: str | Text | None = None) -> str | None:
    """Check denylist, bash path guard, and user approval. Returns ERROR string or None."""
    if tool_name == "bash":
        cmd = args.get("command", "")
        reason = is_dangerous(cmd)
        if reason:
            return f"ERROR: blocked: {reason}"
        path_err = check_bash_paths(cmd)
        if path_err:
            return path_err

    if tool_name not in NEEDS_APPROVAL:
        return None

    if AUTO_APPROVE:
        return None

    key = _permission_key(tool_name, args)
    chained = tool_name == "bash" and is_chained_command(args.get("command", ""))
    if not chained and key in ALWAYS_ALLOWED:
        return None

    summary = args.get("command", "") if tool_name == "bash" else args.get("path", "")
    allowed, deny_reason, always = ask_permission(tool_name, summary, preview_detail)
    if allowed:
        if always and not chained:
            ALWAYS_ALLOWED.add(key)
        return None

    if deny_reason == "no terminal available for approval":
        return "ERROR: no terminal available for approval"
    if deny_reason:
        return f"ERROR: user denied this action: {deny_reason}"
    return "ERROR: user denied this action"
