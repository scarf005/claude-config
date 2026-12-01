#!/usr/bin/env python3
"""PreToolUse hook: deny pushes of CI benchmark branches that break the bench rules.

Reads the workflows of the commit a `git push ... <src>:[refs/heads/]bench/...` sends and denies:
- more than 5 rounds (the user asked for 5): `for r in 1 2 ...`, `seq 1 N`, `{1..N}` or `ROUNDS: N`;
- a bench that runs cata_test without CATA_TEST_COMPUTE_ACCELERATION (the test binary aborts without a GPU);
- a bench whose container is not the CI image that the repository's other workflows use;
- bash syntax (`[[`, `${v//a/b}`) in a container job without `shell: bash`: steps run in dash there, so `[[`
  checks fail quietly and substitutions abort the step.
"""
import json
import re
import shlex
import subprocess
import sys

from private_profile import program, shell_commands

MAX_ROUNDS = 5
LOOP = re.compile(r"\bfor\s+\w+\s+in\s+((?:\d+\s+)+\d+)\s*;")
COUNTS = re.compile(r"\bseq\s+(?:1\s+)?[\"']?(\d+)|\{1\.\.(\d+)\}|\bROUNDS[\"']?\s*[:=]\s*[\"']?(\d+)")
BASHISM = re.compile(r"\[\[|\$\{\w+//")
BASH = re.compile(r"\bshell:\s*bash\b")
IMAGE = re.compile(r"\bcontainer:\s*(?:\{\s*image:\s*)?[\"']?([\w./-]+:[\w.-]+)")


def workflows(src, cwd):
    """{path: text} of the workflows in `src`, or None when `src` does not resolve."""
    tree = subprocess.run(["git", "ls-tree", "-r", "--name-only", src, ".github/workflows"], cwd=cwd,
                          capture_output=True, text=True)
    if tree.returncode != 0:
        return None
    show = lambda path: subprocess.run(["git", "show", f"{src}:{path}"], cwd=cwd, capture_output=True, text=True)
    return {path: show(path).stdout for path in tree.stdout.split()}


def bench_problem(files):
    """Why the bench workflows in `files` break a rule, or None."""
    rounds = max([0, *(len(m[1].split()) for text in files.values() for m in LOOP.finditer(text)),
                  *(int(n) for text in files.values() for m in COUNTS.finditer(text) for n in m.groups() if n)])
    if rounds > MAX_ROUNDS:
        return f"a benchmark with {rounds} rounds. The user asked for {MAX_ROUNDS}; use `for r in 1 2 3 4 5`."
    images = {m[1] for path, text in files.items() if "bench" not in path for m in IMAGE.finditer(text)}
    for path, text in files.items():
        if "bench" not in path or "cata_test" not in text:
            continue
        if "CATA_TEST_COMPUTE_ACCELERATION" not in text:
            return f"{path} runs cata_test without CATA_TEST_COMPUTE_ACCELERATION (set it to cpu on runners)."
        if IMAGE.search(text) and BASHISM.search(text) and not BASH.search(text):
            return (f"{path} uses bash syntax in a container job, where steps run in sh (dash). "
                    "Add `defaults: { run: { shell: bash } }` to the job.")
        if images and not {m[1] for m in IMAGE.finditer(text)} & images:
            return (f"{path} does not run in the repository CI image ({', '.join(sorted(images))}). Build the "
                    "binaries in that image (podman) and run the bench in it, after one local round in it.")
    return None


def violation(command, cwd):
    for part in shell_commands(command):
        try:
            words = shlex.split(part)
        except ValueError:
            continue
        if program(part) == "cd" and len(words) > 1:
            cwd = words[1]
            continue
        if program(part) != "git" or "push" not in words or {"-d", "--delete"} & set(words):
            continue
        for word in words[words.index("push") + 1:]:
            src, colon, dst = word.lstrip("+").partition(":")
            dst = dst if colon else src
            if not src or not re.match(r"(refs/heads/)?bench/", dst):
                continue
            if "$" in src or "`" in src:
                return f"`{word}` hides the pushed commit. Push a bench branch from a literal SHA or ref."
            files = workflows(src, cwd)
            if files is None:
                return f"`{src}` does not resolve in {cwd}. Push a bench branch from a literal SHA or ref."
            problem = bench_problem(files)
            if problem:
                return f"`{word}` pushes {problem}"
    return None


def main():
    data = json.load(sys.stdin)
    if data.get("tool_name") != "Bash":
        return
    reason = violation(data.get("tool_input", {}).get("command", ""), data.get("cwd", "."))
    if reason:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                                 "permissionDecisionReason": reason}}))


if __name__ == "__main__":
    main()
