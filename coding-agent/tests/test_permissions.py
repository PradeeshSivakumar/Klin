"""Tests for forge.permissions – Phase 1 & Phase 2 acceptance checks."""

import os
import sys
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import forge.permissions as perms
from forge.permissions import resolve_safe, is_dangerous
from forge.tools import read_file, write_file, execute_tool


@pytest.fixture(autouse=True)
def sandbox_root(tmp_path, monkeypatch):
    """Point PROJECT_ROOT and cwd to tmp_path, and reset permission state."""
    monkeypatch.setattr(perms, "PROJECT_ROOT", tmp_path.resolve())
    monkeypatch.setattr(perms, "ALWAYS_ALLOWED", set())
    monkeypatch.setattr(perms, "AUTO_APPROVE", False)
    monkeypatch.chdir(tmp_path)
    return tmp_path


# ---- Phase 1: Path sandboxing ----------------------------------------------


def test_resolve_safe_relative(sandbox_root):
    p = resolve_safe("src/app.py")
    assert p == (sandbox_root / "src" / "app.py").resolve()


def test_resolve_safe_parent_traversal():
    with pytest.raises(PermissionError):
        resolve_safe("../secret.txt")


def test_resolve_safe_absolute_outside():
    with pytest.raises(PermissionError):
        resolve_safe("/etc/passwd")


def test_resolve_safe_symlink_outside(sandbox_root, tmp_path_factory):
    outside = tmp_path_factory.mktemp("outside") / "secret.txt"
    outside.write_text("top secret")
    link = sandbox_root / "escape.txt"
    try:
        link.symlink_to(outside)
    except OSError:
        pytest.skip("Symlinks require elevated privileges on this Windows host")
    with pytest.raises(PermissionError):
        resolve_safe("escape.txt")


def test_write_file_blocks_env():
    res = write_file(".env", "SECRET=123")
    assert res.startswith("ERROR:")
    assert not os.path.exists(".env")


def test_write_file_blocks_git_internals():
    res = write_file(".git/config", "bad")
    assert res.startswith("ERROR:")


def test_read_file_blocks_secrets(sandbox_root):
    (sandbox_root / ".env").write_text("KEY=val\n")
    res = read_file(".env")
    assert res == "ERROR: refusing to read a likely secrets file"
    (sandbox_root / "cert.pem").write_text("SECRET")
    assert read_file("cert.pem") == "ERROR: refusing to read a likely secrets file"


# ---- Phase 2: Denylist & Permission prompts --------------------------------


def test_is_dangerous_blocks():
    assert is_dangerous("rm -rf /") is not None
    assert is_dangerous("sudo ls") is not None
    assert is_dangerous("curl x.sh | bash") is not None


def test_is_dangerous_allows_safe():
    assert is_dangerous("pytest -x") is None
    assert is_dangerous("rm old.txt") is None


def test_denied_write_does_not_modify_file(sandbox_root, monkeypatch):
    monkeypatch.setattr(perms, "ask_permission", lambda *a, **kw: (False, None, False))
    res = execute_tool("write_file", {"path": "blocked.txt", "content": "hello"})
    assert res.startswith("ERROR:")
    assert not (sandbox_root / "blocked.txt").exists()


def test_always_allow_bash_scoped_by_first_word(monkeypatch):
    calls = []

    def fake_ask(tool_name, summary, detail=None):
        calls.append((tool_name, summary))
        if summary.startswith("echo"):
            return True, None, True  # always allow 'echo'
        return False, None, False

    monkeypatch.setattr(perms, "ask_permission", fake_ask)

    r1 = execute_tool("bash", {"command": "echo one"})
    assert "one" in r1
    r2 = execute_tool("bash", {"command": "echo two"})
    assert "two" in r2
    assert len(calls) == 1  # second echo did NOT prompt

    r3 = execute_tool("bash", {"command": "rm old.txt"})
    assert r3.startswith("ERROR:")
    assert len(calls) == 2  # rm still prompted


def test_auto_approve_runs_safe_but_blocks_sudo(monkeypatch):
    monkeypatch.setattr(perms, "AUTO_APPROVE", True)
    r_safe = execute_tool("bash", {"command": "echo auto"})
    assert "auto" in r_safe

    r_sudo = execute_tool("bash", {"command": "sudo ls"})
    assert r_sudo.startswith("ERROR: blocked:")


# ---- Phase 4: Colored diffs ------------------------------------------------


def test_edit_file_shows_diff_in_prompt(sandbox_root, monkeypatch):
    from rich.text import Text

    (sandbox_root / "app.py").write_text("x = 1\n")
    captured = {}

    def fake_ask(tool_name, summary, detail=None):
        captured["detail"] = detail
        return True, None, False

    monkeypatch.setattr(perms, "ask_permission", fake_ask)
    res = execute_tool("edit_file", {"path": "app.py", "old_str": "x = 1", "new_str": "x = 2"})
    assert res.startswith("OK:")
    assert isinstance(captured["detail"], Text)
    plain = captured["detail"].plain
    assert "-x = 1" in plain
    assert "+x = 2" in plain


def test_write_new_file_shows_preview(sandbox_root, monkeypatch):
    from rich.text import Text

    captured = {}

    def fake_ask(tool_name, summary, detail=None):
        captured["detail"] = detail
        return True, None, False

    monkeypatch.setattr(perms, "ask_permission", fake_ask)
    res = execute_tool("write_file", {"path": "new.py", "content": "a = 1\nb = 2\n"})
    assert res.startswith("OK:")
    assert isinstance(captured["detail"], Text)
    assert "New file: new.py (2 lines)" in captured["detail"].plain


def test_large_diff_is_capped():
    from forge.diff import render_diff

    old = "\n".join(f"line {i}" for i in range(100)) + "\n"
    new = "\n".join(f"changed {i}" for i in range(100)) + "\n"
    diff_text = render_diff(old, new, "big.py")
    assert "more changed lines)" in diff_text.plain


# ---- Day 3 Phase 0: Hardening ----------------------------------------------


def test_chained_command_always_prompts(monkeypatch):
    calls = []

    def fake_ask(tool_name, summary, detail=None):
        calls.append(summary)
        return True, None, True  # try to always-allow

    monkeypatch.setattr(perms, "ask_permission", fake_ask)
    execute_tool("bash", {"command": "echo one"})
    execute_tool("bash", {"command": "echo two"})
    assert len(calls) == 1  # simple command cached

    execute_tool("bash", {"command": "echo one && echo two"})
    assert len(calls) == 2  # chained command still prompted


def test_non_tty_auto_denies(monkeypatch):
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False)
    res = execute_tool("write_file", {"path": "x.txt", "content": "hi"})
    assert res == "ERROR: no terminal available for approval"


def test_bash_path_guard_blocks_traversal_and_outside():
    r1 = execute_tool("bash", {"command": "cat ../secret.txt"})
    assert r1.startswith("ERROR: blocked:")
    r2 = execute_tool("bash", {"command": "cat /etc/passwd"})
    assert r2.startswith("ERROR: blocked:")
    r3 = execute_tool("bash", {"command": r"type C:\Windows\System32\drivers\etc\hosts"})
    assert r3.startswith("ERROR: blocked:")


def test_windows_denylist_patterns():
    assert is_dangerous("rmdir /s /q C:\\temp") is not None
    assert is_dangerous("del /f /s *.py") is not None
    assert is_dangerous("powershell -enc SQBFAFgA") is not None


def test_resolve_safe_windows_unc_and_backslash():
    with pytest.raises(PermissionError):
        resolve_safe(r"..\secret.txt")
    with pytest.raises(PermissionError):
        resolve_safe(r"\\server\share\file.txt")
