# DAY 1: CLI Coding Agent. Build Plan for the Antigravity Agent

## Instructions to the agent (read first)

You are building a minimal terminal coding agent in Python, similar in spirit to Claude Code. Work through the phases **in order**. Do not start a phase until the previous phase's **Acceptance checks** pass. After each phase, run the checks yourself, report the results, and fix failures before moving on.

**Rules**
- Keep the whole codebase small and readable (target: under 600 lines total on day 1).
- No frameworks (no LangChain, no agent libraries). Only the dependencies listed below.
- Every tool returns a **string**. On failure, return a string starting with `ERROR:` instead of raising, so the model can read the error and recover.
- Do not add features not listed here. Day 2 covers permissions, grep/glob, and diffs.
- Never hardcode the API key. Read `ANTHROPIC_API_KEY` from the environment.

**Stack**
- Python 3.11+
- `anthropic` (official SDK)
- `rich` (terminal output)
- Model: `claude-sonnet-5-5` (keep it in one constant so it is easy to change)

---

## Target file structure

```
coding-agent/
  agent/
    __init__.py
    main.py        # CLI entry + REPL
    loop.py        # the agent loop
    tools.py       # tool schemas + implementations
    prompts.py     # system prompt builder
  tests/
    test_tools.py
  requirements.txt
  README.md
  .gitignore
```

---

## Phase 0: Project setup

**Tasks**
1. Create the folder structure above with empty files.
2. `requirements.txt`:
   ```
   anthropic
   rich
   pytest
   ```
3. Create a virtual environment and install dependencies.
4. `.gitignore`: `venv/`, `__pycache__/`, `.env`, `*.pyc`, `.pytest_cache/`.
5. `git init` and make the first commit.

**Acceptance checks**
- [ ] `python -c "import anthropic, rich; print('ok')"` prints `ok`.
- [ ] `pytest` runs (0 tests is fine).

---

## Phase 1: Tools (`agent/tools.py`)

Implement four tools. Each has (a) a JSON schema in the Anthropic tool format and (b) a Python function.

### 1.1 Tool schemas

Define a `TOOLS` list. Each entry has `name`, `description`, and `input_schema`. Write descriptions that tell the model **when** to use the tool.

| Tool | Parameters | Description guidance |
|---|---|---|
| `read_file` | `path` (str, required), `offset` (int, optional, 1-based start line), `limit` (int, optional, max lines) | Read a text file. Returns lines with line numbers. Use before editing. |
| `write_file` | `path` (str), `content` (str) | Create a new file or fully overwrite one. Prefer `edit_file` for small changes to existing files. |
| `edit_file` | `path` (str), `old_str` (str), `new_str` (str) | Replace exactly one occurrence of `old_str` with `new_str`. |
| `bash` | `command` (str), `timeout` (int, optional, default 60) | Run a shell command in the working directory. Returns stdout, stderr, and exit code. |

### 1.2 Implementations

**`read_file(path, offset=1, limit=2000)`**
- Resolve `path` relative to the current working directory.
- If the file does not exist: `ERROR: file not found: <path>`.
- Return lines formatted as `{line_number:>6}\t{line}` (line numbers start at `offset`).
- If the file is longer than the returned window, append a line: `... (N more lines, use offset to continue)`.
- Handle binary or non-UTF-8 files: `ERROR: cannot read file as text`.

**`write_file(path, content)`**
- Create parent directories if needed.
- Write the content as UTF-8.
- Return `OK: wrote <N> lines to <path>`.

**`edit_file(path, old_str, new_str)`**
- Read the file. If missing: `ERROR: file not found`.
- Count occurrences of `old_str`:
  - 0 → `ERROR: old_str not found in <path>. Re-read the file and copy the text exactly.`
  - more than 1 → `ERROR: old_str appears N times in <path>. Include more surrounding context so it is unique.`
  - exactly 1 → replace, write, return `OK: edited <path>`.
- If `old_str == new_str`, return `ERROR: old_str and new_str are identical`.

**`bash(command, timeout=60)`**
- Use `subprocess.run(command, shell=True, capture_output=True, text=True, timeout=timeout, cwd=os.getcwd())`.
- On `TimeoutExpired`: `ERROR: command timed out after <timeout>s`.
- Return format:
  ```
  exit_code: <code>
  --- stdout ---
  <stdout>
  --- stderr ---
  <stderr>
  ```
- Cap the timeout at 300 seconds.

### 1.3 Output truncation helper

Write `truncate(text, max_lines=200, max_chars=20000)`:
- If the text exceeds either limit, keep the first 100 and last 100 lines, with a marker between: `... [truncated N lines] ...`.
- Apply it to **every** tool result before it is returned.

### 1.4 Dispatcher

```python
def execute_tool(name: str, args: dict) -> str:
    # Look up the function by name, call it with **args,
    # catch every exception and return f"ERROR: {type(e).__name__}: {e}".
    # Unknown tool name -> "ERROR: unknown tool <name>".
```

**Acceptance checks** (write these as `tests/test_tools.py` using `tmp_path` and `monkeypatch.chdir`)
- [ ] `write_file` then `read_file` returns the content with line numbers.
- [ ] `edit_file` succeeds on a unique string.
- [ ] `edit_file` returns an `ERROR:` for a missing string and for a duplicated string.
- [ ] `bash("echo hi")` includes `exit_code: 0` and `hi`.
- [ ] `bash("sleep 5", timeout=1)` returns a timeout error.
- [ ] `truncate` shortens a 1000-line string and keeps the first and last lines.
- [ ] `execute_tool("nope", {})` returns `ERROR: unknown tool nope`.
- [ ] `pytest` passes.

Commit: `phase 1: tools`.

---

## Phase 2: System prompt (`agent/prompts.py`)

Write `build_system_prompt() -> str`. It must include:

1. **Role:** "You are a coding agent running in the user's terminal. You help with software engineering tasks by reading, editing, and running code."
2. **Environment:** the current working directory, the OS, and today's date (inject dynamically).
3. **Workflow rules:**
   - Explore before editing: look at the directory and read relevant files first.
   - Prefer `edit_file` over `write_file` for existing files.
   - After making code changes, run the relevant tests or the script to verify.
   - If a tool returns an error, read it, adjust, and retry. Do not repeat the same failing call.
   - Keep going until the task is complete, then give a short summary of what changed.
4. **Style rules:** be concise, do not paste whole files into the reply, do not ask for permission to use tools.
5. **Project instructions (optional, simple):** if `AGENTS.md` or `CLAUDE.md` exists in the working directory, read it and append its content under a `# Project instructions` heading.

**Acceptance checks**
- [ ] `build_system_prompt()` returns a string containing the current directory.
- [ ] With an `AGENTS.md` present, its content appears in the output.

Commit: `phase 2: prompts`.

---

## Phase 3: The agent loop (`agent/loop.py`)

This is the heart of the project. Implement it exactly as described.

### 3.1 Function signature

```python
def run_agent(client, messages: list, system: str, max_turns: int = 30, console=None) -> list:
    """Runs the loop until the model stops calling tools or max_turns is hit.
    Mutates and returns `messages`."""
```

### 3.2 Loop logic

```
for turn in range(max_turns):
    1. Call client.messages.stream(model=MODEL, max_tokens=8192, system=system,
                                   tools=TOOLS, messages=messages)
       - Print text deltas live as they arrive (stream.text_stream).
       - After the stream ends, get the full message with stream.get_final_message().
    2. Append the assistant turn to messages:
          {"role": "assistant", "content": final_message.content}
    3. If final_message.stop_reason != "tool_use": break  (the task is done)
    4. For every block in final_message.content with block.type == "tool_use":
          - Print a one-line summary of the call (tool name + key args).
          - result = execute_tool(block.name, block.input)
          - Collect {"type": "tool_result", "tool_use_id": block.id, "content": result}
    5. Append ONE user message containing ALL the tool results:
          {"role": "user", "content": [tool_result_1, tool_result_2, ...]}
else:
    print a warning that max_turns was reached.
```

### 3.3 Critical correctness rules

- Every `tool_use` block **must** get a matching `tool_result` with the same `tool_use_id` in the very next user message. Missing one causes an API error.
- All tool results from one assistant turn go in a **single** user message.
- If `stop_reason == "max_tokens"`, print a warning and stop the loop.
- If the API call raises an exception, print the error and return without crashing the REPL. Remove any dangling assistant message with unanswered `tool_use` blocks so the history stays valid.
- Track token usage: add `final_message.usage.input_tokens` and `output_tokens` to a running total (simple module-level or returned counter).

### 3.4 Display with `rich`

- Assistant text: print normally as it streams.
- Tool calls: dim, one line, e.g. `⏺ bash(pytest -x)` or `⏺ edit_file(app.py)`.
- Tool results: print a truncated preview (first 5 lines) in dim style.
- Errors (`ERROR:` results): print in red.

**Acceptance checks**
- [ ] Without the REPL, a quick script calling `run_agent` with the prompt *"Create hello.py that prints hello world, then run it"* ends with the file created and executed.
- [ ] The messages list alternates correctly (assistant, user with tool results, ...) and has no unmatched `tool_use`.
- [ ] A prompt that causes an error (e.g. *"read the file nonexistent.txt"*) results in the model reporting the missing file, not a crash.
- [ ] Setting `max_turns=2` on a multi-step task stops gracefully with a warning.

Commit: `phase 3: agent loop`.

---

## Phase 4: REPL and CLI (`agent/main.py`)

**Tasks**
1. Create the `anthropic.Anthropic()` client. If `ANTHROPIC_API_KEY` is missing, print a clear message and exit with code 1.
2. Maintain a single `messages` list for the session.
3. Start a prompt loop:
   - Prompt: `> ` (use `rich.prompt.Prompt` or plain `input`).
   - Empty input: ignore.
   - Slash commands:
     - `/exit` or `/quit` → exit.
     - `/clear` → reset `messages = []`.
     - `/cost` → print total input and output tokens used this session.
     - `/help` → list commands.
   - Anything else: append `{"role": "user", "content": text}` and call `run_agent`.
4. Handle `Ctrl+C`:
   - During a turn: cancel the current turn, print `Interrupted.`, and return to the prompt. If the history now ends in an assistant `tool_use` with no result, repair it (remove that last message).
   - At the empty prompt: print a hint to use `/exit`.
   - `Ctrl+D` exits cleanly.
5. Support a one-shot mode: `python -m agent.main "fix the failing test"` runs a single task, then exits.
6. Print a short banner on startup: model name and working directory.

**Acceptance checks**
- [ ] `python -m agent.main` starts a REPL.
- [ ] A two-turn conversation works and the second turn remembers the first (e.g. "create a.py" then "now add a function to it").
- [ ] `/clear`, `/cost`, `/exit` all work.
- [ ] `Ctrl+C` mid-turn returns to the prompt, and the next message works without an API error.
- [ ] One-shot mode works.

Commit: `phase 4: repl`.

---

## Phase 5: End-to-end verification

Run each scenario in a scratch directory (not inside the project) and record pass or fail.

| # | Task given to the agent | Pass condition |
|---|---|---|
| 1 | "Create a Python script that prints the first 20 Fibonacci numbers, then run it." | File exists, output is correct |
| 2 | "Create `calc.py` with add/sub/mul/div functions and a `test_calc.py` with pytest tests, then run the tests." | Tests exist and pass |
| 3 | (Pre-seed a repo with a function containing an off-by-one bug and a failing test.) "Fix the failing test." | Test passes after the agent's change |
| 4 | "List all Python files in this project and tell me which one is the largest." | Correct answer using `bash` |
| 5 | "Rename the function `foo` to `bar` everywhere in this project." | No remaining references to `foo` |

**Acceptance checks**
- [ ] At least 4 of 5 scenarios pass.
- [ ] For any failure, note the cause (tool bug, prompt gap, or model behavior) in the README under "Known issues".

---

## Phase 6: Documentation and wrap-up

**Tasks**
1. `README.md` with:
   - One-paragraph description.
   - Install and run instructions.
   - The list of tools and what each does.
   - A short "How it works" section explaining the loop in 5 lines.
   - Verification results from Phase 5.
   - "Known issues" and "Day 2 plan" (permissions, grep/glob, diffs, sandboxing).
2. Make sure `pytest` passes and the tree is clean.
3. Final commit: `day 1 complete`.

**Final acceptance checks**
- [ ] A new user can follow the README from scratch and run the agent.
- [ ] Total code under about 600 lines (`wc -l agent/*.py`).
- [ ] No API keys or secrets in the repo (`git grep -i "sk-"` returns nothing).

---

## Known day-1 limitations (intentional, do not fix today)

- No permission prompts: the agent runs `bash` and writes files without asking. **Only run it in disposable directories today.**
- No path sandboxing and no command denylist.
- No grep, glob, or directory-tree tools (the agent uses `bash` for these).
- No context summarization: very long sessions will eventually hit the context limit. Use `/clear`.
- No session persistence.
