#!/usr/bin/env python3
"""PostToolUse hook: set auto-merge on each ready BN PR of the user after `gh pr create|ready`.

On 2026-12-03 PR #11137 asked "please rebase merge." in its body, and a maintainer squash-merged its 18 commits.
Set auto-merge as the author before approval, so GitHub merges with the author's method: rebase when the body
asks for a rebase merge, squash for any other PR. Skip draft PRs and set their auto-merge at `gh pr ready`. Call
the `enablePullRequestAutoMerge` mutation, because `gh pr merge --auto` merges an already mergeable PR at once.
Print nothing on success. Block with each error and a rerun command on failure.
"""
import json
import re
import subprocess
import sys

from shell_words import gh_args

REPO = "cataclysmbn/Cataclysm-BN"
PR = re.compile(r"(?:github\.com/cataclysmbn/Cataclysm-BN/pull/|cataclysmbn/Cataclysm-BN#)(\d+)", re.I)
REBASE = re.compile(r"\brebase(?:[- ]and)?[- ]merg", re.I)
ENABLE = ("mutation($id: ID!, $m: PullRequestMergeMethod!) "
          "{ enablePullRequestAutoMerge(input: {pullRequestId: $id, mergeMethod: $m}) { clientMutationId } }")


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


def numbers(command, output):
    """Return the BN PR numbers in the output of a `gh pr create|ready` command, or [] for any other command."""
    ran = any(argv[:2] in (["pr", "create"], ["pr", "ready"]) for argv in gh_args(command))
    return list(dict.fromkeys(PR.findall(output))) if ran else []


def fixes(prs, me):
    """Return (number, node id, merge method) for each ready PR of `me` in `prs` ({number: `gh pr view` JSON or
    None}) that has no auto-merge or the wrong merge method. Skip None entries."""
    out = []
    for number, pr in prs.items():
        if not pr or pr["state"] != "OPEN" or pr["isDraft"] or pr["author"]["login"] != me:
            continue
        method = "REBASE" if REBASE.search(pr["body"] or "") else "SQUASH"
        if (pr["autoMergeRequest"] or {}).get("mergeMethod") != method:
            out.append((number, pr["id"], method))
    return out


def main():
    data = json.load(sys.stdin)
    response = data.get("tool_response")
    output = response if isinstance(response, str) else json.dumps(response)
    if not (found := numbers(str(data.get("tool_input", {}).get("command") or ""), output)):
        return
    me = (gh_json("api", "user") or {}).get("login")
    prs = {n: gh_json("pr", "view", n, "-R", REPO, "--json", "id,author,state,isDraft,body,autoMergeRequest")
           for n in found}
    failed = {n: "`gh pr view` failed" for n, pr in prs.items() if pr is None}
    failed |= {} if me else {n: "`gh api user` failed" for n in found}
    for number, node, method in fixes(prs, me):
        if error := gh("api", "graphql", "-f", f"query={ENABLE}", "-f", f"id={node}", "-f", f"m={method}")[1]:
            failed[number] = f"{method}: {error}"
    if failed:
        rerun = json.dumps({"tool_input": {"command": "gh pr ready"}, "tool_response": " ".join(
            f"{REPO}#{n}" for n in failed)})
        print(json.dumps({"decision": "block", "reason": "Setting auto-merge failed: "
                          + "; ".join(f"#{n} {e}" for n, e in failed.items())
                          + f". Fix the cause, then run `echo '{rerun}' | python3 {__file__}`."}))


if __name__ == "__main__":
    main()
