#!/usr/bin/env python3
"""PreToolUse hook: deny `gh pr review N --approve` and `gh pr merge N` for another author's PR until this session
read the whole PR diff (`gh pr diff N`) or sent a subagent a review brief that names PR N.

Watching CI or reviewing only your own fix commits on the PR does not satisfy the hook.
"""
import json
import re
import subprocess
import sys

from shell_words import gh_args

VALUED = {"-R", "--repo", "--match-head-commit", "-t", "--subject", "-b", "--body", "-F", "--body-file", "-A",
          "--author-email"}
URL = re.compile(r"github\.com/([^/\s]+/[^/\s]+)/pull/(\d+)")


def target(command):
    """Return (PR, repo) of the first approve or merge, with None for parts the command does not name."""
    for argv in gh_args(command):
        if argv[:2] not in (["pr", "merge"], ["pr", "review"]):
            continue
        if argv[1] == "review" and not any(t == "-a" or t.startswith("--approve") for t in argv):
            continue
        pr = repo = None
        args = iter(argv[2:])
        for token in args:
            if token in ("-R", "--repo"):
                repo = next(args, None)
            elif token.startswith("--repo="):
                repo = token.removeprefix("--repo=")
            elif token in VALUED:
                next(args, None)
            elif token == "--disable-auto" and argv[1] == "merge":
                break  # merges nothing
            elif not token.startswith("-") and pr is None:
                m = URL.search(token)
                pr, repo = (m.group(2), m.group(1)) if m else (token.lstrip("#"), repo)
        else:
            return pr, repo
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


def gh(cwd, *args):
    """Return the last stdout line: `gh pr view` without a PR prints branch-match debug lines first."""
    try:
        out = subprocess.run(["gh", *args], cwd=cwd, capture_output=True, text=True, timeout=10).stdout
        return (out.strip().splitlines() or [""])[-1]
    except (subprocess.TimeoutExpired, OSError):
        return ""


def pr_field(pr, repo, cwd, query):
    """Read a field of PR `pr` (a number or branch; None means the PR of the checked-out branch)."""
    return gh(cwd, "pr", "view", *([pr] if pr else []), *(["-R", repo] if repo else []), "--json", "number,author",
              "-q", query)


def main():
    data = json.load(sys.stdin)
    if data.get("tool_name") != "Bash":
        return
    hit = target(data.get("tool_input", {}).get("command", ""))
    if hit is None:
        return
    pr, repo = hit
    cwd = data.get("cwd")
    if not (pr and pr.isdigit()):
        pr = number if (number := pr_field(pr, repo, cwd, ".number")).isdigit() else ""
    try:
        with open(data.get("transcript_path") or "") as f:
            if pr and reviewed(pr, f):
                return
    except OSError:
        pass
    me = gh(cwd, "api", "user", "-q", ".login")
    if me and pr.isdigit() and me == pr_field(pr, repo, cwd, ".author.login"):
        return
    pr = pr or "N"
    print(json.dumps({"hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "permissionDecision": "deny",
        "permissionDecisionReason": f"Read the whole diff of PR #{pr} first (`gh pr diff {pr}`), or send an opus "
                                    "reviewer a brief that names the PR. Green CI or a review of only your own fix "
                                    "commits on the PR does not count.",
    }}))


if __name__ == "__main__":
    main()
