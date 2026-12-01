#!/usr/bin/env python3
"""PreToolUse hook: deny `gh pr review N --approve` and `gh pr merge N` for another author's PR until this session
read the whole PR diff (`gh pr diff N`) or sent a subagent a review brief that names PR N.

Watching CI or reviewing only your own fix commits on the PR does not satisfy the hook.
"""
import json
import re
import subprocess
import sys

ACTION = re.compile(r"\bgh\s+pr\s+(?:review\b(?=.*\s(?:--approve|-a)\b)|merge\b)(.*)")
VALUED = re.compile(r"(?<!\S)(?:-R|--repo|--match-head-commit|-t|--subject|-b|--body|-F|--body-file|-A|--author-email)"
                    r"[\s=]\S+")
NUMBER = re.compile(r"(?:^|\s|/pull/)#?(\d+)(?=\s|$)")
REPO = re.compile(r"(?:-R|--repo)[\s=](\S+)")


def target(command):
    for part in re.split(r"&&|\|\||;|\|", command):
        if m := ACTION.search(part):
            pr = NUMBER.search(VALUED.sub(" ", m.group(1)))
            repo = REPO.search(m.group(1))
            if pr:
                return pr.group(1), repo and repo.group(1)
    return None


def reviewed(pr, lines):
    diff = re.compile(rf"\bgh\s+pr\s+diff\s+(?:\S+\s+)*?#?{pr}\b(?![^\n|;&]*--name-only)")
    brief = re.compile(rf"(?is)(?=.*\breview)(?=.*(?:#|/pull/|\bPR\s*){pr}\b)")
    for line in lines:
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        content = (entry.get("message") or {}).get("content")
        for block in content if isinstance(content, list) else []:
            if not isinstance(block, dict) or block.get("type") != "tool_use":
                continue
            args = block.get("input") or {}
            if diff.search(args.get("command") or "") or (
                    block.get("name") == "Agent" and brief.search(args.get("prompt") or "")):
                return True
    return False


def own(pr, repo):
    flag = ["-R", repo] if repo else []
    run = lambda *a: subprocess.run(["gh", *a], capture_output=True, text=True, timeout=10).stdout.strip()
    try:
        me = run("api", "user", "-q", ".login")
        return bool(me) and me == run("pr", "view", pr, *flag, "--json", "author", "-q", ".author.login")
    except (subprocess.TimeoutExpired, OSError):
        return False


def main():
    data = json.load(sys.stdin)
    if data.get("tool_name") != "Bash":
        return
    hit = target(data.get("tool_input", {}).get("command", ""))
    if hit is None:
        return
    pr, repo = hit
    try:
        with open(data.get("transcript_path") or "") as f:
            if reviewed(pr, f):
                return
    except OSError:
        pass
    if own(pr, repo):
        return
    print(json.dumps({"hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "permissionDecision": "deny",
        "permissionDecisionReason": f"Read the whole diff of PR #{pr} first (`gh pr diff {pr}`), or send an opus "
                                    "reviewer a brief that names the PR. Green CI or a review of only your own fix "
                                    "commits on the PR does not count.",
    }}))


if __name__ == "__main__":
    main()
