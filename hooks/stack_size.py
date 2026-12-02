#!/usr/bin/env python3
"""PreToolUse hook: ask before `gh stack link|init` with more than 3 PRs or branches.

A PR holds what a reviewer judges on its own. Work steps, lanes, issues and commits are not PR borders.
For a larger stack, ask the user to approve the split in the permission prompt.
Before `gh stack unstack N`, save the PR numbers of stack N. Do not ask when a later link names only PRs of one saved stack.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

from shell_words import gh_args

VALUED = {"--base", "-b", "--remote", "--repo", "-R"}
LIMIT = 3
KNOWN = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local/state")) / "claude/unstacked_prs.json"


def stack_args(command, subcommands):
    for argv in gh_args(command):
        if argv[:1] == ["stack"] and len(argv) > 1 and argv[1] in subcommands:
            yield argv[2:]


def members(args):
    found, skip = [], False
    for token in args:
        if skip:
            skip = False
        elif token in VALUED:
            skip = True
        elif not token.startswith("-"):
            found.append(token)
    return found


def violation(command):
    for args in stack_args(command, {"link", "init"}):
        if len(found := members(args)) > LIMIT:
            return found
    return None


def load_known():
    try:
        return [set(prs) for prs in json.loads(KNOWN.read_text())]
    except (OSError, ValueError):
        return []


def save_unstacked(command, cwd):
    for args in stack_args(command, {"unstack", "delete"}):
        if not args or not args[0].isdigit():
            continue
        try:
            out = subprocess.run(["gh", "api", f"repos/{{owner}}/{{repo}}/stacks/{args[0]}", "-q",
                                  ".pull_requests[].number"], cwd=cwd, capture_output=True, text=True, timeout=4)
        except (subprocess.TimeoutExpired, OSError):
            continue
        if prs := out.stdout.split():
            KNOWN.parent.mkdir(parents=True, exist_ok=True)
            KNOWN.write_text(json.dumps([sorted(known) for known in load_known()] + [prs]))


def decision(command, known=()):
    found = violation(command)
    if found is None or any(set(found) <= prs for prs in known):
        return None
    return {
        "hookEventName": "PreToolUse",
        "permissionDecision": "ask",
        "permissionDecisionReason": f"This stack has {len(found)} PRs, more than {LIMIT}. Approve only if you agreed "
                                    "to this split. Put changes that a reviewer judges together in one PR.",
    }


def main():
    data = json.load(sys.stdin)
    if data.get("tool_name") != "Bash":
        return
    command = data.get("tool_input", {}).get("command", "")
    save_unstacked(command, data.get("cwd"))
    if out := decision(command, load_known()):
        print(json.dumps({"hookSpecificOutput": out}))


if __name__ == "__main__":
    main()
