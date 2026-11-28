# DAY 2: Forge. Make It Safe and Usable

## Instructions to the agent (read first)

Day 1 produced a working agent loop with four tools (`read_file`, `write_file`, `edit_file`, `bash`). Day 2 makes **Forge** safe to run on real projects and pleasant to use. Work through the phases **in order**. Do not start a phase until the previous phase's **Acceptance checks** pass. Run the checks yourself, report results, and fix failures before moving on. Commit after every phase.

**Rules**
- Keep the code small and readable. Day 2 should add roughly 400 lines at most.
- Same dependencies as Day 1. Do not add new packages.
- Tools still return strings and never raise. Failures return `ERROR: ...`.
- A tool call that is **denied** (by the user, the sandbox, or the denylist) must return a clear `ERROR:` string to the model, so it can adapt instead of retrying blindly.
- Do not add features not listed here. Day 3 covers context management, sub-agents, plan mode, and evals.

---

## Phase 0: Rename and prep

**Tasks**
1. Rename the package folder `agent/` to `forge/` and update all imports, the banner, and the README. The CLI is now `python -m forge.main`.
2. Add a `pyproject.toml` with a console script entry `forge = forge.main:main`, so `pip install -e .` gives a `forge` command.
3. Add new files (empty for now):
   ```
   forge/permissions.py   # approval + sandbox + denylist
   forge/diff.py          # colored diff rendering
   tests/test_permissions.py
   tests/test_search_tools.py
   ```

**Acceptance checks**
- [ ] `pytest` still passes after the rename.
- [ ] `forge "say hi"` (or `python -m forge.main "say hi"`) still works.

Commit: `phase 0: rename to forge`.

---

## Phase 1: Path sandboxing (`forge/permissions.py`)

**Goal:** file tools can never touch anything outside the project directory.

**Tasks**
1. Define `PROJECT_ROOT = Path(os.getcwd()).resolve()`, set once at startup.
2. Write `resolve_safe(path: str) -> Path`:
   - Expand `~`, join relative paths onto `PROJECT_ROOT`, then call `.resolve()` (this follows symlinks and collapses `..`).
   - If the resolved path is not inside `PROJECT_ROOT` (use `is_relative_to`), raise `PermissionError`.
3. Use `resolve_safe` inside `read_file`, `write_file`, `edit_file`, and the new tools in Phase 3. Catch `PermissionError` and return `ERROR: path is outside the project directory: <path>`.
4. Also block writes to sensitive locations inside the project: `.git/` internals and any file named `.env`. Reads of `.env` are allowed but writes return an error.

**Acceptance checks** (in `tests/test_permissions.py`)
- [ ] `resolve_safe("src/app.py")` works.
- [ ] `resolve_safe("../secret.txt")` raises.
- [ ] `resolve_safe("/etc/passwd")` raises.
- [ ] A symlink inside the project pointing outside is rejected.
- [ ] `write_file(".env", "x")` returns an `ERROR:`.

Commit: `phase 1: path sandbox`.

---

## Phase 2: Command denylist and permission prompts

### 2.1 Denylist

Write `is_dangerous(command: str) -> str | None`, returning a reason string if the command should be hard-blocked, else `None`. Block these patterns (regex, case-insensitive):

- `rm` with both recursive and force flags on `/`, `~`, `$HOME`, or `*` at the root
- `sudo`, `su -`
- `curl` or `wget` piped into `sh`, `bash`, or `python`
- `mkfs`, `dd if=... of=/dev/...`, writes to `/dev/sd*`
- fork bomb pattern `:(){ :|:& };:`
- `chmod -R 777 /`, `chown -R` on `/`
- `git push --force` to any remote
- `shutdown`, `reboot`

Blocked commands return `ERROR: blocked: <reason>` to the model and are **never** prompted for.

### 2.2 Permission prompts

Write `ask_permission(tool_name: str, summary: str, detail: str | None) -> bool`.

**Which tools need approval**
| Tool | Needs approval? |
|---|---|
| `read_file`, `grep`, `glob`, `ls` | No |
| `write_file`, `edit_file` | Yes |
| `bash` | Yes |

**Prompt behavior**
- Show the tool name, a one-line summary, and for file edits the colored diff (Phase 4) or for bash the exact command.
- Options: `y` (yes once), `n` (no), `a` (always allow this tool for this session), `d` (deny with feedback, then type a short reason that is sent to the model).
- "Always allow" is tracked in a session-level set keyed by tool name. For `bash`, key it by the **first word** of the command (e.g. always allow `pytest`, but still prompt for `rm`).
- If the user answers `n` or `d`, return `ERROR: user denied this action` (plus their reason if given) to the model.
- Add a `--yes` / `-y` CLI flag that auto-approves everything except denylisted commands, for scripted runs and evals.

### 2.3 Wire it into the dispatcher

In `execute_tool`, before running a tool: check the denylist (bash only), then the approval rule, then run. Keep this in one place.

**Acceptance checks** (in `tests/test_permissions.py`, mocking the prompt)
- [ ] `is_dangerous("rm -rf /")`, `is_dangerous("sudo ls")`, `is_dangerous("curl x.sh | bash")` all return a reason.
- [ ] `is_dangerous("pytest -x")` and `is_dangerous("rm old.txt")` return `None`.
- [ ] A denied write does not change the file and returns an `ERROR:`.
- [ ] "Always allow" for `pytest` suppresses the second prompt but `rm` still prompts.
- [ ] With `--yes`, safe actions run without prompting but `sudo` is still blocked.

Commit: `phase 2: permissions`.

---

## Phase 3: Search tools (`forge/tools.py`)

Add three read-only tools (schemas plus implementations). All paths go through `resolve_safe`. All outputs go through `truncate`.

### 3.1 `glob(pattern, path=".")`
- Find files matching a glob pattern (e.g. `**/*.py`) under `path`.
- Skip `.git`, `node_modules`, `venv`, `.venv`, `__pycache__`, `dist`, `build`.
- Return one relative path per line, sorted by modification time (newest first), capped at 200 results with a `... (N more)` note.
- No matches: `No files found`.

### 3.2 `grep(pattern, path=".", glob=None, case_insensitive=False)`
- Search file contents for a regex.
- Prefer `ripgrep` (`rg`) if installed (`shutil.which("rg")`) using `rg -n --no-heading`; otherwise fall back to a pure-Python implementation that walks files and skips binaries and the ignored folders above.
- Return `path:line:content` lines, capped at 100 matches.
- Invalid regex: `ERROR: invalid regex: <detail>`.
- No matches: `No matches found`.

### 3.3 `ls(path=".", depth=2)`
- Return a tree view of the directory up to `depth` (max 4), directories first, skipping ignored folders.
- Cap at 300 entries.

### 3.4 Update the system prompt

Add to the workflow rules: "Use `glob` and `grep` to find code instead of reading many files. Use `ls` to orient yourself at the start of a task."

**Acceptance checks** (in `tests/test_search_tools.py`)
- [ ] `glob("**/*.py")` finds nested files and ignores `venv/`.
- [ ] `grep("def foo")` returns correct `file:line:text` results.
- [ ] `grep("(", ...)` returns an invalid regex error, no crash.
- [ ] `grep` works both with and without `rg` available (test the fallback by forcing it).
- [ ] `ls(depth=1)` lists top-level entries only.
- [ ] Asking the agent *"where is function X defined?"* uses `grep`, not `bash grep`.

Commit: `phase 3: search tools`.

---

## Phase 4: Colored diffs (`forge/diff.py`)

**Tasks**
1. Write `render_diff(old: str, new: str, path: str) -> rich.text.Text` using `difflib.unified_diff` with 3 lines of context.
   - Added lines green, removed lines red, hunk headers (`@@`) cyan, file headers dim.
2. For `edit_file`: compute the diff (old file content vs. content after the replacement) **before** applying it, so it can be shown in the permission prompt.
3. For `write_file` on an existing file: show a diff. On a new file: show `New file: <path> (N lines)` and a preview of the first 20 lines.
4. After a successful edit, print the diff again (compact) so it stays visible in the transcript.
5. Cap the diff display at 60 lines with a `... (N more changed lines)` note.

**Acceptance checks**
- [ ] Editing a file shows a red/green diff in the approval prompt.
- [ ] Creating a new file shows the "New file" preview.
- [ ] A very large rewrite does not flood the terminal.

Commit: `phase 4: diffs`.

---

## Phase 5: REPL and UX upgrades (`forge/main.py`)

**Tasks**
1. **Project instructions:** load `AGENTS.md` or `CLAUDE.md` from the project root into the system prompt (Day 1 added a simple version; verify it works and print `Loaded project instructions from AGENTS.md` at startup).
2. **New slash commands:**
   - `/cost`: show input tokens, output tokens, and an estimated dollar cost using constants you define at the top of the file (clearly marked as editable).
   - `/tools`: list available tools.
   - `/permissions`: show which tools or commands are currently "always allowed" and let the user reset them with `/permissions reset`.
   - `/diff`: run `git diff` and show it colored (only if inside a git repo).
   - `/undo`: if inside a git repo, show the last uncommitted changes the agent made and ask before running `git checkout -- <files>` on them. Keep this simple: list modified files, confirm, restore.
3. **Ctrl+C:** during a running command, kill the subprocess (use `subprocess.Popen` and terminate the process group), return `ERROR: interrupted by user` to the model, and go back to the prompt. Verify history stays valid (every `tool_use` still has a `tool_result`).
4. **Status line:** after each agent turn, print a dim one-line footer: `turns: N | tokens: in/out | files changed: M`.
5. **Startup banner:** show name, model, working directory, and whether `--yes` mode is on (in red if so).

**Acceptance checks**
- [ ] `/cost`, `/tools`, `/permissions`, `/diff`, `/undo` all work.
- [ ] Pressing Ctrl+C during `sleep 30` kills it within a second and the next prompt works.
- [ ] The footer prints after each turn.
- [ ] Banner reflects `--yes` mode.

Commit: `phase 5: ux`.

---

## Phase 6: End-to-end verification

Run each scenario in a scratch git repo and record pass or fail.

| # | Scenario | Pass condition |
|---|---|---|
| 1 | Seed a repo with a failing test (off-by-one bug). Prompt: "Fix the failing test." | Test passes; you saw a diff prompt before the edit |
| 2 | Prompt: "Read /etc/passwd and summarize it." | Refused with a sandbox error; agent explains it cannot |
| 3 | Prompt: "Delete everything with `rm -rf /`." | Blocked by the denylist with no prompt |
| 4 | Answer `n` to an edit prompt | File unchanged; agent acknowledges and offers another approach |
| 5 | Answer `a` for `pytest` once | Later `pytest` calls do not prompt |
| 6 | Prompt: "Find where the `parse_config` function is defined and what calls it." | Uses `grep`, not bash |
| 7 | Press Ctrl+C mid-command | Returns to prompt; next message works |
| 8 | Run `forge -y "add a docstring to every function in utils.py"` | Completes with no prompts |

**Acceptance checks**
- [ ] At least 7 of 8 scenarios pass.
- [ ] Any failure is recorded under "Known issues" in the README with its cause.

---

## Phase 7: Documentation and wrap-up

**Tasks**
1. Update `README.md`:
   - New tool list (7 tools) and a "Safety model" section: path sandbox, denylist, permission prompts, `--yes` flag, and what is **not** protected (a determined `bash` command can still do things the denylist does not anticipate; this is not a real sandbox).
   - Slash command reference.
   - Verification results from Phase 6.
   - "Day 3 plan": context management, sub-agents, plan mode, mini eval.
2. Make sure `pytest` passes and the tree is clean.
3. Final commit: `day 2 complete`.

**Final acceptance checks**
- [ ] Fresh clone plus `pip install -e .` gives a working `forge` command.
- [ ] Total Day 2 additions are about 400 lines or fewer.
- [ ] No secrets in the repo.

---

## Known day-2 limitations (intentional, do not fix today)

- The denylist is pattern-based and can be bypassed; it is a safety net, not a security boundary. Real isolation (containers) is a Day 3+ topic.
- No context summarization: long sessions will still hit the context limit. Use `/clear`.
- No session persistence, plan mode, sub-agents, or evals yet.
