"""Mini eval harness for Forge (Day 3 Phase 5)."""

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

TASKS_DIR = Path(__file__).parent / "tasks"
RESULTS_JSON = Path(__file__).parent / "results.json"
RESULTS_MD = Path(__file__).parent / "RESULTS.md"


def run_task(task_dir: Path, self_check: bool = False, extra_flags: list[str] | None = None) -> dict:
    meta = json.loads((task_dir / "task.json").read_text(encoding="utf-8"))
    name = task_dir.name
    test_cmd = meta["test_cmd"]
    prompt = meta["prompt"]

    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp) / "repo"
        shutil.copytree(task_dir / "repo", work)
        subprocess.run(["git", "init", "-q"], cwd=work, check=True)

        # Verify repo fails before
        pre = subprocess.run(test_cmd, shell=True, cwd=work, capture_output=True, text=True)
        if pre.returncode == 0:
            return {"name": name, "passed": False, "error": "repo already passes before fix", "seconds": 0.0}

        t0 = time.time()
        if self_check:
            sol_dir = task_dir / "solution"
            for f in sol_dir.rglob("*"):
                if f.is_file():
                    rel = f.relative_to(sol_dir)
                    dest = work / rel
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(f, dest)
        else:
            cmd = [sys.executable, "-m", "forge.main", "-y", *(extra_flags or []), prompt]
            subprocess.run(cmd, cwd=work, timeout=300, capture_output=True, text=True)

        elapsed = round(time.time() - t0, 2)
        post = subprocess.run(test_cmd, shell=True, cwd=work, capture_output=True, text=True)
        return {
            "name": name,
            "passed": post.returncode == 0,
            "seconds": elapsed,
            "error": "" if post.returncode == 0 else post.stdout[-300:],
        }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--only", help="Run a single task by name")
    parser.add_argument("--self-check", action="store_true", help="Validate tasks against solution/")
    parser.add_argument("--no-subagents", action="store_true")
    parser.add_argument("--no-compact", action="store_true")
    parser.add_argument("--out", help="Write results_<name>.json")
    args = parser.parse_args()

    extra = []
    if args.no_subagents:
        extra.append("--no-subagents")
    if args.no_compact:
        extra.append("--no-compact")

    task_dirs = sorted(d for d in TASKS_DIR.iterdir() if d.is_dir())
    if args.only:
        task_dirs = [d for d in task_dirs if d.name == args.only]

    results = [run_task(d, self_check=args.self_check, extra_flags=extra) for d in task_dirs]
    passed = sum(1 for r in results if r["passed"])
    total = len(results)

    out_json = Path(__file__).parent / f"results_{args.out}.json" if args.out else RESULTS_JSON
    out_json.write_text(json.dumps(results, indent=2), encoding="utf-8")
    lines = [
        "# Forge Eval Results\n",
        f"Pass rate: **{passed}/{total}**\n",
        "| Task | Result | Time (s) |",
        "|---|---|---|",
    ]
    for r in results:
        status = "PASS" if r["passed"] else "FAIL"
        lines.append(f"| {r['name']} | {status} | {r['seconds']} |")
    RESULTS_MD.write_text("\n".join(lines) + "\n", encoding="utf-8")

    print(f"Pass rate: {passed}/{total}")
    for r in results:
        print(f"  {r['name']}: {'PASS' if r['passed'] else 'FAIL'} ({r['seconds']}s)")

    if passed < total and args.self_check:
        sys.exit(1)


if __name__ == "__main__":
    main()
