#!/usr/bin/env python3
"""Set rebase auto-merge on the user's ready BN PRs whose body asks for a rebase merge.

On 2026-12-03 PR #11137 asked "please rebase merge." in its body, and a maintainer squash-merged its 18 commits.
On 2026-12-06 #11179 was squash-merged the same way: another agent opened it, so the `gh pr create` hook never ran.
Set auto-merge as the author before approval, so GitHub merges with the author's method. Skip draft PRs. Call the
`enablePullRequestAutoMerge` mutation, because `gh pr merge --auto` merges an already mergeable PR at once.
Skip stacked PRs off main: GitHub refuses auto-merge into an unprotected stack base once the PR is mergeable.
Skip PRs in a GitHub stack (`gh stack link`): GitHub refuses auto-merge for them.

Modes:
1. PostToolUse hook: after `gh pr create|ready|edit` or `git push`, check every open BN PR of the user.
   Print nothing on success. Block with each error and a rerun command on failure.
2. `auto_merge.py --sweep`: the same check for other agents and git. Exit 1 with each error on stderr on failure.
   Callers: agy (~/.gemini/config/hooks/claude_hook_bridge.py post-tool), pi (~/.config/pi/agent/extensions/
   auto-merge.ts), and the BN repo pre-push hook (rebase-auto-merge in .git/prek-local.yaml).
"""
import json
import re
import subprocess
import sys

from shell_words import commands, gh_args

REPO = "cataclysmbn/Cataclysm-BN"
REBASE = re.compile(r"\brebase(?:[- ]and)?[- ]merg", re.I)
ENABLE = ("mutation($id: ID!) "
          "{ enablePullRequestAutoMerge(input: {pullRequestId: $id, mergeMethod: REBASE}) { clientMutationId } }")


def gh(*args):
    """Run `gh` and return (stdout, error text), with "" as the error on success."""
    try:
        run = subprocess.run(["gh", *args], capture_output=True, text=True, timeout=10)
    except (subprocess.TimeoutExpired, OSError) as e:
        return "", str(e)
    return run.stdout, run.returncode and (run.stderr.strip() or f"exit {run.returncode}") or ""


def gh_json(*args):
    out, error = gh(*args)
    try:
        return None if error else json.loads(out)
    except ValueError:
        return None


def triggered(command):
    """Return True when `command` runs `gh pr create|ready|edit` or `git push`."""
    if any(argv[:2] in (["pr", "create"], ["pr", "ready"], ["pr", "edit"]) for argv in gh_args(command)):
        return True
    for argv in commands(command):
        if not argv or argv[0].rsplit("/", 1)[-1] != "git":
            continue
        rest = argv[1:]
        while rest and rest[0].startswith("-"):
            rest = rest[2:] if rest[0] in ("-C", "-c") else rest[1:]
        if rest[:1] == ["push"]:
            return True
    return False


def in_stack(number):
    return bool(gh("api", f"repos/{REPO}/pulls/{number}", "--jq", ".stack.number // empty")[0].strip())


def fixes(prs, me, stacked=lambda number: False):
    """Return (number, node id) for each ready PR of `me` into main in `prs` ({number: `gh pr view` JSON or None})
    whose body asks for a rebase merge, that has no rebase auto-merge and is in no GitHub stack. Skip None entries."""
    out = []
    for number, pr in prs.items():
        if not pr or pr["state"] != "OPEN" or pr["isDraft"] or pr["author"]["login"] != me \
                or pr["baseRefName"] != "main":
            continue
        if REBASE.search(pr["body"] or "") and (pr["autoMergeRequest"] or {}).get("mergeMethod") != "REBASE" \
                and not stacked(number):
            out.append((number, pr["id"]))
    return out


def sweep():
    """Set rebase auto-merge on every open BN PR of the user that needs it. Return {number: error}."""
    if not (me := (gh_json("api", "user") or {}).get("login")):
        return {"all": "`gh api user` failed"}
    listed = gh_json("pr", "list", "-R", REPO, "--author", me, "--state", "open", "-L", "200",
                     "--json", "number,id,author,state,isDraft,body,baseRefName,autoMergeRequest")
    if listed is None:
        return {"all": "`gh pr list` failed"}
    failed = {}
    for number, node in fixes({str(pr["number"]): pr for pr in listed}, me, in_stack):
        if error := gh("api", "graphql", "-f", f"query={ENABLE}", "-f", f"id={node}")[1]:
            failed[number] = error
    return failed


def report(failed):
    return "; ".join(f"#{n} {e}" for n, e in failed.items())


def main():
    if sys.argv[1:] == ["--sweep"]:
        if failed := sweep():
            sys.exit(f"Setting auto-merge failed: {report(failed)}")
        return
    data = json.load(sys.stdin)
    if not triggered(str(data.get("tool_input", {}).get("command") or "")):
        return
    if failed := sweep():
        print(json.dumps({"decision": "block", "reason": f"Setting auto-merge failed: {report(failed)}. "
                          f"Fix the cause, then run `python3 {__file__} --sweep`."}))


if __name__ == "__main__":
    main()
