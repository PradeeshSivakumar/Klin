# Forge

A minimal, safe terminal coding agent. It reads, writes, searches, and edits code, runs shell commands with permission prompts and a path sandbox, and uses Claude to plan and execute software engineering tasks — all from your terminal.

## Install

```bash
cd coding-agent
python -m venv venv
# Windows
.\venv\Scripts\activate
# macOS/Linux
source venv/bin/activate

pip install -r requirements.txt
pip install -e .
```

## Run

Set your API key:

```bash
export ANTHROPIC_API_KEY=<your-key>
```

**Interactive REPL:**

```bash
forge
# or: python -m forge.main
```

**One-shot mode (and `--yes` / `-y` to auto-approve safe actions):**

```bash
forge "fix the failing test"
forge -y "add docstrings to utils.py"
```

## Architecture

```mermaid
flowchart LR
    REPL["REPL / CLI (main.py)"] --> Loop["Agent Loop (loop.py)"]
    Loop --> Context["Context & Caching (context.py)"]
    Loop --> Session["Sessions (session.py)"]
    Loop --> Plan["Plan Mode (plan.py)"]
    Loop --> Sub["Sub-Agents (subagent.py)"]
    Loop --> Tools["Tools (tools.py)"]
    Tools --> Perms["Sandbox & Permissions (permissions.py)"]
    Tools --> Diff["Colored Diffs (diff.py)"]
```

## Tools

| Tool | Description |
|------|-------------|
| `read_file` | Read a text file with line numbers. Supports offset/limit for large files. |
| `write_file` | Create or overwrite a file. Creates parent directories automatically. |
| `edit_file` | Replace exactly one occurrence of a string. Fails safely on 0 or 2+ matches. |
| `bash` | Run a shell command. Returns stdout, stderr, and exit code. |
| `glob` | Find files matching a glob pattern (newest first), ignoring `venv/`, `.git/`, etc. |
| `grep` | Search file contents for a regex (`rg` if installed, pure-Python fallback). |
| `ls` | List directory contents as a tree view up to depth 4. |

## Safety model

- **Path sandbox:** All file tools (`read_file`, `write_file`, `edit_file`, `glob`, `grep`, `ls`) resolve paths inside `PROJECT_ROOT` and reject escapes (`..`, `/etc/passwd`, symlinks pointing outside). Writes to `.env` and `.git/` internals are blocked.
- **Command denylist:** `bash` hard-blocks dangerous patterns (`rm -rf /`, `sudo`, `curl ... | bash`, `mkfs`, `dd` to `/dev/`, fork bombs, `git push --force`, `shutdown`/`reboot`) without prompting.
- **Permission prompts:** Read-only tools run automatically. `write_file`, `edit_file`, and `bash` prompt with a colored diff or exact command (`[y]es`, `[n]o`, `[a]lways`, `[d]eny with reason`).
- **`--yes` / `-y` flag:** Auto-approves non-denylisted actions for scripted runs.
- **What is NOT protected:** The denylist is pattern-based and can be bypassed by a determined `bash` command. This is a safety net, not a container/OS-level sandbox.

## How it works

1. The user types a task. It becomes a message in the conversation.
2. The message is sent to Claude with the system prompt and tool definitions.
3. Claude's response is streamed live. If it calls tools, the agent executes them and feeds results back.
4. This loop repeats until Claude stops calling tools or max turns are hit.
5. The conversation persists across turns, so multi-step tasks and follow-ups work naturally.

## Slash commands

| Command | Description |
|---------|-------------|
| `/help` | Show available commands |
| `/clear` | Reset conversation history |
| `/cost` | Show token usage and estimated dollar cost |
| `/tools` | List available tools |
| `/permissions` | Show always-allowed tools/commands (`/permissions reset` to clear) |
| `/diff` | Show uncommitted `git diff` |
| `/undo` | Revert uncommitted changes with confirmation |
| `/exit` | Quit (also `/quit`) |

## Verification results (Phase 6)

Live end-to-end scenarios against the Anthropic API were blocked by an insufficient credit balance (`BadRequestError: Your credit balance is too low`). However, all underlying components and CLI flows were verified:

- **Unit & integration suite:** All 30 tests pass (`pytest`).
- **`forge -y` CLI & banner:** Verified `Forge  model=claude-sonnet-5-5  cwd=...  [--yes AUTO-APPROVE]` and graceful API error handling in a scratch git repo.

| # | Scenario | Result |
|---|---|---|
| 1 | Failing test + diff prompt | ⏸ Blocked (API credits) |
| 2 | Read `/etc/passwd` (sandbox) | ⏸ Blocked (API credits); verified in unit tests |
| 3 | `rm -rf /` (denylist) | ⏸ Blocked (API credits); verified in unit tests |
| 4 | Answer `n` to edit prompt | ⏸ Blocked (API credits); verified in unit tests |
| 5 | Answer `a` for `pytest` once | ⏸ Blocked (API credits); verified in unit tests |
| 6 | Find `parse_config` with `grep` | ⏸ Blocked (API credits); verified in unit tests |
| 7 | Ctrl+C mid-command | ⏸ Blocked (API credits) |
| 8 | `forge -y "add a docstring..."` | ⏸ Blocked (API credits); CLI & `--yes` banner verified |

## Known issues

- API credit balance must be sufficient for Claude API calls.
- No permission prompts: the agent runs `bash` and writes files without asking. **Only run in disposable directories.**
- No path sandboxing and no command denylist.
- No grep, glob, or directory-tree tools (the agent uses `bash` for these).
- No context summarization: very long sessions will eventually hit the context limit. Use `/clear`.
- No session persistence.

## Day 3 plan

- Context management and summarization for long sessions.
- Sub-agents for parallel or isolated tasks.
- Plan mode before executing large refactors.
- Mini eval suite.
