#!/usr/bin/env python3
"""PreToolUse hook: ask before `gh stack link|init` with more than 3 PRs or branches.

A PR holds what a reviewer judges on its own. Work steps, lanes, issues and commits are not PR borders.
For a larger stack, ask the user to approve the split in the permission prompt.
"""
import json
import re
import shlex
import sys

STACK = re.compile(r"\bgh\s+stack\s+(?:link|init)\b(.*)")
VALUED = {"--base", "-b", "--remote", "--repo", "-R"}
REDIRECT = re.compile(r"\d*[<>]+(&?\S*)$")
LIMIT = 3


def members(args):
    try:
        tokens = shlex.split(args)
    except ValueError:
        tokens = args.split()
    found, skip = [], False
    for token in tokens:
        if skip:
            skip = False
        elif token in VALUED:
            skip = True
        elif m := REDIRECT.match(token):
            skip = not m.group(1)
        elif not token.startswith("-"):
            found.append(token)
    return found


def violation(command):
    for part in re.split(r"&&|\|\||;|\||\n", command):
        m = STACK.search(part)
        if m and len(found := members(m.group(1))) > LIMIT:
            return found
    return None


def decision(command):
    found = violation(command)
    if found is None:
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
    if out := decision(data.get("tool_input", {}).get("command", "")):
        print(json.dumps({"hookSpecificOutput": out}))


if __name__ == "__main__":
    main()
