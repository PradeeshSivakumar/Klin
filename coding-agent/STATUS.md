# Forge — Audit Status

## Core (Day 1)
- [x] **DONE** `forge/loop.py`: streaming loop, max-turns cap, one user message containing all tool results, `stop_reason` handling (`max_tokens`), API error handling that leaves history valid.
- [x] **DONE** Tools: `read_file`, `write_file`, `edit_file`, `bash`, output truncation (`forge/tools.py`, 41 tests passing).
- [x] **DONE** `forge/prompts.py`: system prompt includes cwd, OS, date, and loads `AGENTS.md` or `CLAUDE.md`.
- [x] **DONE** REPL: `/clear`, `/cost`, `/exit`, `/help`, one-shot mode, Ctrl+C handling (`forge/main.py`).

## Safety and UX (Day 2)
- [x] **PARTIAL** `resolve_safe` path sandbox: works for `..`, absolute paths, symlinks; needs `os.path.normcase` for Windows case/slash normalization (`forge/permissions.py`).
- [x] **PARTIAL** Denylist (`is_dangerous`): Unix patterns present; missing Windows patterns (`rmdir /s`, `rd /s`, `del /f /s`, `format`, `Remove-Item -Recurse -Force`, `diskpart`, `reg delete`, `shutdown /`, `powershell -enc`, drive-root `rm`).
- [x] **DONE** Permission prompts: y / n / a / d, `--yes` flag (`forge/permissions.py`, `forge/main.py`).
- [x] **DONE** Tools `glob`, `grep` (`rg` + Python fallback), `ls`; all skip `IGNORED_DIRS` (`forge/tools.py`).
- [x] **DONE** Colored diffs (`forge/diff.py`); `/tools`, `/permissions`, `/diff`, `/undo`; status footer.

## Day 2 Hardening
- [x] **PARTIAL** Chained-command bypass: checks `;`, `&&`, `||`, `|`, `$(`, backticks, `>`, `<`; needs standalone `&` added (`forge/permissions.py`).
- [x] **DONE** No TTY and no `--yes` auto-denies (`ERROR: no terminal available for approval`).
- [x] **DONE** Mutating tools have `preview_tool()` and `execute_tool()` split (`forge/tools.py`).
- [x] **DONE** `/undo` restores only agent-edited files from `git stash create` snapshot (`forge/main.py`).
- [x] **PARTIAL** Bash path guard: rejects `..` and `/` outside root; needs Windows drive-letter (`C:\...`) and `..\` recognition (`forge/permissions.py`).
- [x] **PARTIAL** `read_file` refuses `.env*`, `*.pem`, `id_rsa*`; needs `*.key` added (`forge/tools.py`).

## Day 3
- [x] **DONE** Context management: `validate_history`, old tool-result clearing, compaction, `/compact`, prompt caching, cache stats in `/cost` (`forge/context.py`).
- [x] **DONE** Session persistence: `.forge/sessions/*.json`, `/sessions`, `/resume`, `/save`, dangling `tool_use` repair (`forge/session.py`).
- [x] **PARTIAL** Plan mode: `forge/plan.py` exists; needs Windows read-only bash commands (`dir`, `type`, `findstr`, `where`, `more`) in allow-list.
- [x] **DONE** Sub-agents: `forge/subagent.py`, read-only tools, no recursion, `max_turns=15`, token tracking.
- [x] **PARTIAL** Evals: `evals/run_evals.py` and 8 tasks exist (`--self-check` 8/8 PASS); missing `--stats-file` in `forge/main.py` and `--out <name>` in `evals/run_evals.py`.
- [x] **DONE** Repo hygiene: git repo, `.gitignore`, `README.md`, `LICENSE`, `pyproject.toml` with `forge` script.

## Ordered Work Plan
1. **Step 2 (Windows compatibility):**
   - Add Windows shell guidance to `forge/prompts.py` and "shell command" to `bash` description.
   - Add Windows denylist patterns, `os.path.normcase` in `resolve_safe`, `&` in `_CHAIN_OPERATORS`, drive-letter/backslash in `check_bash_paths`, `*.key` in `read_file`.
   - Add Windows read-only commands (`dir`, `type`, `findstr`, `where`, `more`) to `forge/plan.py`.
   - Reconfigure `sys.stdout`/`sys.stderr` to UTF-8 at startup in `forge/main.py`.
2. **Step 5 (Eval runner):**
   - Add `--stats-file` to `forge/main.py` and `--out <name>` to `evals/run_evals.py`.
3. **Step 6 (Final checks & tag):**
   - Run `python -m pytest -q`, `git grep` secret check, commit `day 3 final`, and update `v0.1.0`.
