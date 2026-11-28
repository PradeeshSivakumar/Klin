# DAY 3: Forge. Depth, Evals, and Polish

## Instructions to the agent (read first)

Days 1 and 2 produced **Forge**: an agent loop with seven tools (`read_file`, `write_file`, `edit_file`, `bash`, `glob`, `grep`, `ls`), path sandboxing, a command denylist, permission prompts, colored diffs, and a REPL. Day 3 adds the features that make Forge stand out and the evidence that it works. Work through the phases **in order**. Do not start a phase until the previous phase's **Acceptance checks** pass. Run the checks yourself, report results, and fix failures before moving on. Commit after every phase.

**Rules**
- Same dependencies as before. Do not add packages (the standard library is enough for everything here).
- Tools return strings and never raise. Failures return `ERROR: ...`.
- Keep each new feature in its own module so it can be removed without breaking the rest.
- The message history must stay **valid at all times**: every `tool_use` block has a matching `tool_result` in the very next user message. Every feature below can break this, so test it.
- Do not add features not listed here.

**Prerequisite fixes from the Day 2 review (do these first, in Phase 0)**

---

## Phase 0: Day 2 hardening

These are known gaps in the Day 2 build. Fix them before adding anything new.

**Tasks**
1. **Chained-command bypass:** "always allow" for `bash` must only apply to *simple* commands. If a command contains `;`, `&&`, `||`, `|`, `$(`, backticks, `>`, or `<`, always prompt, regardless of the allow-list.
2. **Non-interactive mode:** if stdin is not a TTY and `--yes` is not set, `ask_permission` must auto-deny with `ERROR: no terminal available for approval` instead of hanging.
3. **Preview/apply split:** each mutating tool exposes `preview(args) -> str | None` (computes the diff or description without writing) and `apply(args) -> str`. The dispatcher calls `preview`, asks permission with the preview, then calls `apply`. Remove any duplicated diff logic.
4. **Safer `/undo`:** at session start, if in a git repo, record `git stash create` output (a snapshot commit hash, which does not change the working tree) or copy modified files to a temp folder. `/undo` restores only files **the agent edited this session** to that snapshot, never to `HEAD`.
5. **Bash path guard:** reject bash commands containing `..` path segments or absolute paths outside the project root (except for a small allow-list such as `/usr/bin`, `/tmp`, `/dev/null`). Document that this is a guard, not a sandbox.
6. **Sensitive reads:** `read_file` on `.env*`, `*.pem`, `id_rsa*` returns `ERROR: refusing to read a likely secrets file`.

**Acceptance checks**
- [ ] `pytest && echo hi` prompts even after "always allow pytest".
- [ ] `echo "n" | forge "edit a.py"` (no TTY, no `-y`) exits without hanging.
- [ ] Editing a file shows a diff in the prompt and the file is unchanged until approval.
- [ ] `/undo` restores a file the agent changed but leaves a separate manual edit in another file untouched.
- [ ] All existing tests still pass.

Commit: `phase 0: day 2 hardening`.

---

## Phase 1: Context management (`forge/context.py`)

**Goal:** long sessions never crash on the context limit, and cost drops.

### 1.1 Token tracking
- After each API response, store `usage.input_tokens` as `last_input_tokens`. This is the best measure of current context size.
- Define constants: `CONTEXT_LIMIT = 200_000` and `COMPACT_THRESHOLD = 0.7` (editable).

### 1.2 Cheap first step: old tool output clearing
When `last_input_tokens` exceeds 50% of the limit, replace the `content` of **old** `tool_result` blocks (everything except the most recent 6 tool results) with `[output cleared to save context]`. The `tool_use_id` stays so pairing is preserved.

### 1.3 Summarization (compaction)
When `last_input_tokens` exceeds `COMPACT_THRESHOLD * CONTEXT_LIMIT` (and also on a manual `/compact` command):
1. Choose a **safe cut point**: the index of a user message that contains plain text (not tool results), such that at least the last 4 user text turns stay verbatim. Never cut between a `tool_use` and its `tool_result`.
2. Take all messages before the cut and send them to the model in a separate call with this instruction:
   > "Summarize this coding session so work can continue without the original messages. Include: the user's goal, files read/created/modified (with paths), decisions made, commands run and their key results, current state, and any unresolved errors or next steps. Be specific and concise."
   Serialize the old messages to plain text for this call (tool calls as `[tool: name(args)]`, results truncated to 500 chars each).
3. Replace the old messages with a single user message: `"Summary of earlier conversation:\n<summary>"` followed by a short assistant acknowledgment (`"Understood. Continuing."`), so roles keep alternating correctly. Keep the recent messages verbatim after it.
4. Print a dim notice: `Context compacted: ~X tokens -> ~Y tokens`.

### 1.4 Prompt caching
- Convert the system prompt to a list of content blocks and add `cache_control: {"type": "ephemeral"}` to the last block.
- Add `cache_control` to the **last tool definition** so the tool list is cached too.
- Add `cache_control` to the last block of the last message before each call, so earlier turns are cached on the next call. (Move the marker forward each turn; keep at most 4 markers total.)
- Track `cache_read_input_tokens` and `cache_creation_input_tokens` from `usage`, and include them in `/cost` output with a "cache hit rate" line.

**Acceptance checks**
- [ ] Unit test: the cut-point function never splits a tool pair, and the compacted history passes a validator (`validate_history(messages)` that checks pairing and role alternation; write this validator now and reuse it in later phases).
- [ ] Unit test with a fake 60-message history: compaction reduces its length and the validator still passes.
- [ ] Manual: set `CONTEXT_LIMIT` to a tiny value (e.g. 8000), run a multi-step task, and confirm compaction triggers and the agent continues correctly.
- [ ] `/cost` shows cache read and write tokens, and a second similar turn shows cache reads greater than zero.

Commit: `phase 1: context management`.

---

## Phase 2: Session persistence (`forge/session.py`)

**Tasks**
1. Save the session after every completed turn to `.forge/sessions/<timestamp>.json`, containing: model, messages, token totals, working directory, and creation time. Add `.forge/` to `.gitignore` automatically if a `.gitignore` exists.
2. Serialize message content blocks with `block.model_dump()` (SDK objects are not JSON-serializable directly). On load, plain dicts are acceptable for the API.
3. CLI flags: `forge --resume` (load the most recent session for this directory) and `forge --resume <id>`.
4. Slash commands: `/sessions` (list recent sessions with date and first prompt), `/resume <id>`, `/save`.
5. On resume, run `validate_history`. If the last message is an assistant message with dangling `tool_use` blocks, append synthetic `tool_result` blocks saying `ERROR: session was interrupted before this tool ran`.

**Acceptance checks**
- [ ] Start a session, create a file, exit, run `forge --resume`, ask "what file did you create?", and get the right answer.
- [ ] Killing the process mid-turn (`kill -9`) and resuming works without an API error.
- [ ] `/sessions` lists sessions correctly.

Commit: `phase 2: sessions`.

---

## Phase 3: Plan mode (`forge/plan.py`)

**Goal:** a read-only mode where the agent researches and proposes a plan, and nothing changes until the user approves.

**Tasks**
1. Add the `/plan` command (toggle) and a `--plan` flag. In plan mode:
   - Only read-only tools are exposed to the model: `read_file`, `glob`, `grep`, `ls`, and a **restricted bash** that allows only a small allow-list of read-only commands (`git status`, `git diff`, `git log`, `cat`, `head`, `tail`, `wc`, `ls`, `find` without `-delete` or `-exec`). Anything else returns `ERROR: not allowed in plan mode`.
   - A `PLAN_MODE_PROMPT` is appended to the system prompt: "You are in plan mode. Investigate the codebase, then produce a step-by-step plan listing the files you will change and why. Do not attempt to modify anything."
2. Add an `exit_plan(plan: str)` tool, available only in plan mode. When the model calls it:
   - Print the plan in a panel.
   - Ask the user: `(a)pprove and execute / (e)dit feedback / (c)ancel`.
   - Approve: leave plan mode, restore the full toolset, and append a user message `"Plan approved. Execute it."`.
   - Edit: ask for feedback text, return it to the model as the tool result, and stay in plan mode.
   - Cancel: return `ERROR: user cancelled the plan` and stay in plan mode.
3. Show a visible indicator (`[PLAN MODE]`) in the prompt while active.
4. Because the tool list changes between turns, rebuild `tools` per call. Prompt caching will re-create the cache on the switch; that is fine.

**Acceptance checks**
- [ ] In plan mode, asking "add a --verbose flag" produces a plan and **zero file changes** (verify with `git status`).
- [ ] `write_file` and `edit_file` are not in the tool list during plan mode (log the names sent to the API).
- [ ] Approving the plan switches modes and the agent then makes the edits.
- [ ] Giving feedback keeps plan mode active and the revised plan reflects the feedback.

Commit: `phase 3: plan mode`.

---

## Phase 4: Sub-agents (`forge/subagent.py`)

**Goal:** the main agent can delegate focused research to a fresh agent with its own context, and only the short summary comes back.

**Tasks**
1. Add a `task` tool: `task(description: str, prompt: str)`. Description guidance: "Delegate a self-contained investigation or search to a sub-agent with its own context. Use for questions like 'find where authentication is handled' that would otherwise fill your context with file reads. The sub-agent returns only a summary."
2. Implementation:
   - Create a **new** `messages` list containing only `prompt`.
   - Use a sub-agent system prompt: focused researcher, read-only, "finish with a concise report of at most 300 words: what you found, with file paths and line numbers."
   - Give it the **read-only toolset only** (`read_file`, `glob`, `grep`, `ls`, restricted bash). No `write_file`, `edit_file`, or `task` (no recursion).
   - Run it through the same `run_agent` loop with `max_turns=15`.
   - Return the final assistant text as the tool result (truncated to 4000 chars).
3. Display: indent the sub-agent's tool calls under a `⏺ task(<description>)` header, in dim style, so the user can see what it is doing.
4. Sub-agent token usage counts toward `/cost`. Track it separately and show `sub-agent tokens` as its own line.
5. Add to the main system prompt: "Use `task` for broad exploration. Do your edits yourself."
6. **Optional stretch:** if the model returns multiple `task` calls in one turn, run them in parallel with `concurrent.futures.ThreadPoolExecutor` (read-only tools make this safe). Keep output readable by buffering each sub-agent's display and printing it when it finishes.

**Acceptance checks**
- [ ] Prompt: "Use a sub-agent to find where config is loaded in this repo, then tell me the file." The main history contains only the `task` call and its short result, **not** the sub-agent's many file reads (verify by printing message count).
- [ ] The sub-agent cannot write files (try prompting it to; it should have no such tool).
- [ ] The main-agent history passes `validate_history`.
- [ ] `/cost` reports sub-agent tokens.

Commit: `phase 4: sub-agents`.

---

## Phase 5: Mini eval harness (`evals/`)

**Goal:** produce a real number: "Forge solves X of N tasks." This is the most credible thing in your README.

### 5.1 Task format

Each task is a folder under `evals/tasks/<name>/`:
```
repo/          # starting files (buggy code, tests, etc.)
task.json      # {"prompt": "...", "test_cmd": "pytest -q", "max_turns": 25}
```

### 5.2 Build 8 tasks

Small Python repos, each with a hidden or visible pytest suite that **fails at the start** and passes only if the task is done correctly:

| # | Task type | Example |
|---|---|---|
| 1 | Fix off-by-one bug | `paginate()` drops the last item |
| 2 | Fix wrong operator / logic | discount calculation uses `+` instead of `-` |
| 3 | Implement function from docstring | `slugify(text)` with tests |
| 4 | Add feature to existing code | add a `--verbose` flag to a small CLI |
| 5 | Fix failing import / missing dependency usage | module renamed, update call sites in 3 files |
| 6 | Multi-file refactor | rename a function used in 4 files; tests check new name |
| 7 | Fix bug found only via error trace | stack trace in prompt, root cause in a different file |
| 8 | Write tests for untested code | tests must reach a coverage condition checked by a script |

Verify each task **fails before** the agent runs (run `test_cmd` on the untouched repo and assert a nonzero exit code) and **passes with a known-good solution** (keep a `solution/` folder that you apply in a self-check mode). A task that cannot be solved or that already passes is invalid.

### 5.3 Runner (`evals/run_evals.py`)

For each task:
1. Copy `repo/` to a fresh temp directory and `git init` it.
2. Run Forge one-shot: `forge -y "<prompt>"` with `cwd` set to the temp directory, a wall-clock timeout of 300 seconds, and output captured to a log file.
3. Run `test_cmd` in that directory. Pass if exit code is 0.
4. Record: pass or fail, turns used, input/output tokens, wall-clock seconds, and any error. (Have one-shot mode write a small JSON summary to a path given by `--stats-file`.)
5. Print a table and write `evals/results.json` and `evals/RESULTS.md` (task, result, turns, tokens, time, plus totals and pass rate).

Add `--only <name>` to run a single task and `--self-check` to validate tasks against their solutions.

### 5.4 Ablation (the interesting part)
Run the full set twice and compare pass rate and cost:
- Forge with all features.
- Forge with **plan mode off, sub-agents off, and compaction off** (add flags such as `--no-subagents`, `--no-compact`).

Even if the difference is small, report it honestly.

**Acceptance checks**
- [ ] `python evals/run_evals.py --self-check` confirms all 8 tasks fail before and pass with solutions.
- [ ] A full run completes and writes `RESULTS.md`.
- [ ] Results are reproducible enough: run twice and note any task that flips (record this as flaky).
- [ ] No eval run modifies the real project directory.

Commit: `phase 5: evals`.

---

## Phase 6: Final polish and release

**Tasks**
1. **README** rewrite:
   - One-sentence pitch and a 60 to 90 second demo GIF (record with `asciinema` plus `agg`, or a screen recorder): fix a failing test with a diff approval.
   - Install and quick start.
   - **Architecture diagram** (a simple Mermaid or ASCII diagram: REPL → agent loop → tools, with permissions, context manager, sessions, and sub-agents attached).
   - Feature list: tools, safety model, plan mode, sub-agents, compaction, caching, sessions.
   - **Eval results table** from `evals/RESULTS.md`, with the ablation.
   - **Honest limitations**: the denylist and bash guard are not a sandbox (real isolation needs containers); eval set is small; model behavior varies run to run.
   - "What I'd build next": container sandboxing, MCP support, parallel sub-agents, a larger eval set.
2. **Cleanup:** remove dead code, run `ruff` or `python -m pyflakes` if available, make sure `pytest` passes.
3. **Packaging:** `pip install -e .` works from a clean virtual environment; add a `LICENSE` (MIT).
4. **Release:** tag `v0.1.0`, and push to GitHub.
5. Optional: write a short post explaining one interesting finding from the evals or from building the compaction logic.

**Final acceptance checks**
- [ ] A new user can clone, install, and complete the README quick start.
- [ ] The README contains the demo GIF, architecture diagram, and real eval numbers.
- [ ] `pytest` passes and `git status` is clean.
- [ ] `git grep -iE "sk-ant|api[_-]key\s*="` returns no secrets.

---

## Time budget (guide for the agent and for you)

| Phase | Estimated time |
|---|---|
| 0. Hardening | 1 to 1.5 h |
| 1. Context management | 1.5 to 2 h |
| 2. Sessions | 45 min |
| 3. Plan mode | 1 h |
| 4. Sub-agents | 1 to 1.5 h |
| 5. Evals | 2 to 3 h |
| 6. Polish and release | 1 to 1.5 h |

**If you run short on time, cut in this order:** parallel sub-agents (stretch) → ablation → sessions UI commands → plan-mode edit-feedback option. **Never cut the evals.**

---

## Known limitations (intentional)

- No container or VM isolation; `bash` can still do things the guards do not anticipate.
- No MCP, no web tools, no image input.
- Eval set is 8 tasks, so pass rates are indicative, not statistically strong.
