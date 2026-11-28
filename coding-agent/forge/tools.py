"""Tool schemas and implementations for the coding agent."""

import fnmatch
import os
import re
import shutil
import signal
import subprocess
import sys
from pathlib import Path

from rich.console import Console

from forge.diff import render_diff, render_new_file_preview
from forge.permissions import resolve_safe, is_sensitive_write, check_permission

_console = Console()
changed_files: set[str] = set()

IGNORED_DIRS = {".git", "node_modules", "venv", ".venv", "__pycache__", "dist", "build"}

# ---------------------------------------------------------------------------
# Truncation helper
# ---------------------------------------------------------------------------

def truncate(text: str, max_lines: int = 200, max_chars: int = 20_000) -> str:
    """Truncate tool output that exceeds line or character limits."""
    lines = text.splitlines(keepends=True)
    needs_truncation = len(lines) > max_lines or len(text) > max_chars

    if not needs_truncation:
        return text

    head = lines[:100]
    tail = lines[-100:]
    removed = len(lines) - 200
    return "".join(head) + f"\n... [truncated {removed} lines] ...\n" + "".join(tail)


# ---------------------------------------------------------------------------
# Tool implementations
# ---------------------------------------------------------------------------

def read_file(path: str, offset: int = 1, limit: int = 2000) -> str:
    """Read a text file and return lines with line numbers."""
    try:
        resolved = resolve_safe(path)
    except PermissionError:
        return f"ERROR: path is outside the project directory: {path}"
    name = resolved.name.lower()
    if name.startswith(".env") or name.endswith(".pem") or name.endswith(".key") or name.startswith("id_rsa"):
        return "ERROR: refusing to read a likely secrets file"
    if not resolved.is_file():
        return f"ERROR: file not found: {path}"
    try:
        with open(resolved, "r", encoding="utf-8") as f:
            all_lines = f.readlines()
    except (UnicodeDecodeError, ValueError):
        return "ERROR: cannot read file as text"

    start = max(offset - 1, 0)  # convert 1-based to 0-based
    end = start + limit
    selected = all_lines[start:end]

    numbered = []
    for i, line in enumerate(selected, start=start + 1):
        numbered.append(f"{i:>6}\t{line.rstrip()}")

    result = "\n".join(numbered)

    remaining = len(all_lines) - end
    if remaining > 0:
        result += f"\n... ({remaining} more lines, use offset to continue)"

    return truncate(result)


def write_file(path: str, content: str) -> str:
    """Create or overwrite a file with the given content."""
    try:
        resolved = resolve_safe(path)
    except PermissionError:
        return f"ERROR: path is outside the project directory: {path}"
    blocked = is_sensitive_write(resolved)
    if blocked:
        return blocked
    existed = resolved.is_file()
    old_content = resolved.read_text(encoding="utf-8") if existed else ""
    resolved.parent.mkdir(parents=True, exist_ok=True)
    with open(resolved, "w", encoding="utf-8") as f:
        f.write(content)
    changed_files.add(path)
    if existed:
        _console.print(render_diff(old_content, content, path))
    else:
        _console.print(render_new_file_preview(content, path))
    line_count = content.count("\n") + (1 if content and not content.endswith("\n") else 0)
    return f"OK: wrote {line_count} lines to {path}"


def edit_file(path: str, old_str: str, new_str: str) -> str:
    """Replace exactly one occurrence of old_str with new_str in a file."""
    try:
        resolved = resolve_safe(path)
    except PermissionError:
        return f"ERROR: path is outside the project directory: {path}"
    blocked = is_sensitive_write(resolved)
    if blocked:
        return blocked
    if not resolved.is_file():
        return "ERROR: file not found"
    if old_str == new_str:
        return "ERROR: old_str and new_str are identical"

    with open(resolved, "r", encoding="utf-8") as f:
        content = f.read()

    count = content.count(old_str)
    if count == 0:
        return f"ERROR: old_str not found in {path}. Re-read the file and copy the text exactly."
    if count > 1:
        return f"ERROR: old_str appears {count} times in {path}. Include more surrounding context so it is unique."

    new_content = content.replace(old_str, new_str, 1)
    with open(resolved, "w", encoding="utf-8") as f:
        f.write(new_content)
    changed_files.add(path)
    _console.print(render_diff(content, new_content, path))
    return f"OK: edited {path}"


def bash(command: str, timeout: int = 60) -> str:
    """Run a shell command and return stdout, stderr, and exit code."""
    timeout = min(timeout, 300)
    kwargs: dict = {
        "shell": True,
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
        "text": True,
        "cwd": os.getcwd(),
    }
    if sys.platform == "win32":
        kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        kwargs["start_new_session"] = True

    proc = subprocess.Popen(command, **kwargs)
    try:
        stdout, stderr = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        _kill_proc_tree(proc)
        return f"ERROR: command timed out after {timeout}s"
    except KeyboardInterrupt:
        _kill_proc_tree(proc)
        return "ERROR: interrupted by user"

    output = (
        f"exit_code: {proc.returncode}\n"
        f"--- stdout ---\n{stdout}\n"
        f"--- stderr ---\n{stderr}"
    )
    return truncate(output)


def _kill_proc_tree(proc: subprocess.Popen) -> None:
    """Terminate a subprocess and its process group."""
    try:
        if sys.platform == "win32":
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                capture_output=True,
            )
        else:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
    except Exception:
        proc.kill()
    finally:
        proc.wait()


def glob(pattern: str, path: str = ".") -> str:
    """Find files matching *pattern* under *path*, sorted by mtime (newest first)."""
    try:
        base = resolve_safe(path)
    except PermissionError:
        return f"ERROR: path is outside the project directory: {path}"
    if not base.is_dir():
        return f"ERROR: not a directory: {path}"

    matches: list[Path] = []
    for p in base.rglob(pattern) if "**" not in pattern else base.glob(pattern):
        if any(part in IGNORED_DIRS for part in p.parts):
            continue
        if p.is_file():
            matches.append(p)

    if not matches:
        return "No files found"

    matches.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    total = len(matches)
    capped = matches[:200]
    lines = [str(p.relative_to(base)) for p in capped]
    if total > 200:
        lines.append(f"... ({total - 200} more)")
    return truncate("\n".join(lines))


def grep(
    pattern: str,
    path: str = ".",
    glob: str | None = None,
    case_insensitive: bool = False,
) -> str:
    """Search file contents for regex *pattern*."""
    try:
        base = resolve_safe(path)
    except PermissionError:
        return f"ERROR: path is outside the project directory: {path}"

    flags = re.IGNORECASE if case_insensitive else 0
    try:
        regex = re.compile(pattern, flags)
    except re.error as e:
        return f"ERROR: invalid regex: {e}"

    if shutil.which("rg"):
        cmd = ["rg", "-n", "--no-heading", "--max-count", "100"]
        if case_insensitive:
            cmd.append("-i")
        if glob:
            cmd.extend(["-g", glob])
        for d in IGNORED_DIRS:
            cmd.extend(["-g", f"!{d}"])
        cmd.extend([pattern, str(base)])
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode == 0 and res.stdout.strip():
            lines = res.stdout.strip().splitlines()[:100]
            return truncate("\n".join(lines))
        if res.returncode == 1:
            return "No matches found"

    # Pure-Python fallback
    results: list[str] = []
    for root, dirs, files in os.walk(base):
        dirs[:] = [d for d in dirs if d not in IGNORED_DIRS]
        for fname in files:
            if glob and not fnmatch.fnmatch(fname, glob):
                continue
            fpath = Path(root) / fname
            try:
                text = fpath.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                continue
            rel = str(fpath.relative_to(base))
            for lineno, line in enumerate(text.splitlines(), start=1):
                if regex.search(line):
                    results.append(f"{rel}:{lineno}:{line}")
                    if len(results) >= 100:
                        return truncate("\n".join(results))

    return truncate("\n".join(results)) if results else "No matches found"


def ls(path: str = ".", depth: int = 2) -> str:
    """Return a tree view of *path* up to *depth* (max 4)."""
    try:
        base = resolve_safe(path)
    except PermissionError:
        return f"ERROR: path is outside the project directory: {path}"
    if not base.is_dir():
        return f"ERROR: not a directory: {path}"

    max_depth = min(max(depth, 1), 4)
    entries: list[str] = []

    def _walk(dir_path: Path, current_depth: int, prefix: str) -> None:
        if len(entries) >= 300:
            return
        try:
            items = sorted(dir_path.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
        except OSError:
            return
        for item in items:
            if item.name in IGNORED_DIRS:
                continue
            if len(entries) >= 300:
                return
            if item.is_dir():
                entries.append(f"{prefix}{item.name}/")
                if current_depth < max_depth:
                    _walk(item, current_depth + 1, prefix + "  ")
            else:
                entries.append(f"{prefix}{item.name}")

    _walk(base, 1, "")
    return truncate("\n".join(entries)) if entries else "(empty)"


# ---------------------------------------------------------------------------
# Tool schemas (Anthropic format)
# ---------------------------------------------------------------------------

TOOLS = [
    {
        "name": "read_file",
        "description": (
            "Read a text file and return its contents with line numbers. "
            "Use this before editing a file to see its current content. "
            "Supports optional offset (1-based start line) and limit (max lines) for large files."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Path to the file to read (relative or absolute).",
                },
                "offset": {
                    "type": "integer",
                    "description": "1-based line number to start reading from. Defaults to 1.",
                },
                "limit": {
                    "type": "integer",
                    "description": "Maximum number of lines to return. Defaults to 2000.",
                },
            },
            "required": ["path"],
        },
    },
    {
        "name": "write_file",
        "description": (
            "Create a new file or fully overwrite an existing one with the given content. "
            "Parent directories are created automatically. "
            "Prefer edit_file for small changes to existing files."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Path to the file to create or overwrite.",
                },
                "content": {
                    "type": "string",
                    "description": "The full content to write to the file.",
                },
            },
            "required": ["path", "content"],
        },
    },
    {
        "name": "edit_file",
        "description": (
            "Replace exactly one occurrence of old_str with new_str in a file. "
            "The old_str must match exactly (including whitespace and indentation). "
            "If old_str appears zero times or more than once, the edit fails with guidance."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Path to the file to edit.",
                },
                "old_str": {
                    "type": "string",
                    "description": "The exact string to find and replace. Must appear exactly once.",
                },
                "new_str": {
                    "type": "string",
                    "description": "The replacement string.",
                },
            },
            "required": ["path", "old_str", "new_str"],
        },
    },
    {
        "name": "bash",
        "description": (
            "Run a shell command in the current working directory and return stdout, stderr, "
            "and the exit code. Use for running tests, listing files, installing packages, etc. "
            "Timeout defaults to 60 seconds (max 300)."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "command": {
                    "type": "string",
                    "description": "The shell command to execute.",
                },
                "timeout": {
                    "type": "integer",
                    "description": "Max seconds to wait. Defaults to 60, capped at 300.",
                },
            },
            "required": ["command"],
        },
    },
    {
        "name": "glob",
        "description": "Find files matching a glob pattern (e.g. '**/*.py'). Sorted by modification time (newest first).",
        "input_schema": {
            "type": "object",
            "properties": {
                "pattern": {"type": "string", "description": "Glob pattern to match."},
                "path": {"type": "string", "description": "Directory to search in. Defaults to '.'."},
            },
            "required": ["pattern"],
        },
    },
    {
        "name": "grep",
        "description": "Search file contents for a regex pattern. Returns path:line:content matches.",
        "input_schema": {
            "type": "object",
            "properties": {
                "pattern": {"type": "string", "description": "Regular expression pattern to search for."},
                "path": {"type": "string", "description": "Directory or file to search in. Defaults to '.'."},
                "glob": {"type": "string", "description": "Optional filename filter (e.g. '*.py')."},
                "case_insensitive": {"type": "boolean", "description": "Case-insensitive search. Defaults to false."},
            },
            "required": ["pattern"],
        },
    },
    {
        "name": "ls",
        "description": "List directory contents as a tree view up to depth 4.",
        "input_schema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Directory to list. Defaults to '.'."},
                "depth": {"type": "integer", "description": "Tree depth (1-4). Defaults to 2."},
            },
        },
    },
]


# ---------------------------------------------------------------------------
# Dispatcher
# ---------------------------------------------------------------------------

_TOOL_FUNCTIONS = {
    "read_file": read_file,
    "write_file": write_file,
    "edit_file": edit_file,
    "bash": bash,
    "glob": glob,
    "grep": grep,
    "ls": ls,
}


def preview_tool(name: str, args: dict):
    """Compute a preview (diff or description) for mutating tools without writing."""
    try:
        if name == "edit_file":
            path = args.get("path", "")
            resolved = resolve_safe(path)
            if not resolved.is_file():
                return None
            old_content = resolved.read_text(encoding="utf-8")
            old_str = args.get("old_str", "")
            if old_content.count(old_str) != 1:
                return None
            return render_diff(old_content, old_content.replace(old_str, args.get("new_str", ""), 1), path)
        if name == "write_file":
            path = args.get("path", "")
            resolved = resolve_safe(path)
            content = args.get("content", "")
            if resolved.is_file():
                return render_diff(resolved.read_text(encoding="utf-8"), content, path)
            return render_new_file_preview(content, path)
    except Exception:
        return None
    return None


def execute_tool(name: str, args: dict) -> str:
    """Look up a tool by name, check permissions with preview, and execute it."""
    fn = _TOOL_FUNCTIONS.get(name)
    if fn is None:
        return f"ERROR: unknown tool {name}"

    detail = preview_tool(name, args)
    perm_err = check_permission(name, args, preview_detail=detail)
    if perm_err is not None:
        return perm_err

    try:
        return fn(**args)
    except Exception as e:
        return f"ERROR: {type(e).__name__}: {e}"
