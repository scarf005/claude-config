#!/usr/bin/env python3
"""PostToolUse hook: block after `gh pr create|ready` leaves a ready BN PR of the user without auto-merge.

On 2026-12-03 PR #11137 asked "please rebase merge." in its body, and a maintainer squash-merged its 18 commits.
Set auto-merge as the author before approval, so GitHub merges with the method you chose. Use `--auto --rebase`
when the body asks for a rebase merge, and `--auto --squash` for any other PR. Skip draft PRs and set their
auto-merge at `gh pr ready`.
"""
import json
import re
import subprocess
import sys

from shell_words import gh_args

REPO = "cataclysmbn/Cataclysm-BN"
PR = re.compile(r"(?:github\.com/cataclysmbn/Cataclysm-BN/pull/|cataclysmbn/Cataclysm-BN#)(\d+)", re.I)
REBASE = re.compile(r"\brebase(?:[- ]and)?[- ]merg", re.I)


def gh_json(*args):
    try:
        out = subprocess.run(["gh", *args], capture_output=True, text=True, timeout=10).stdout
        return json.loads(out)
    except (subprocess.TimeoutExpired, OSError, ValueError):
        return None


def view(number):
    return gh_json("pr", "view", number, "-R", REPO, "--json", "author,state,isDraft,body,autoMergeRequest")


def numbers(command, output):
    """Return the BN PR numbers in the output of a `gh pr create|ready` command, or [] for any other command."""
    ran = any(argv[:2] in (["pr", "create"], ["pr", "ready"]) for argv in gh_args(command))
    return list(dict.fromkeys(PR.findall(output))) if ran else []


def fixes(prs, me):
    """Return one fix command per ready PR of `me` in `prs` ({number: `gh pr view` JSON or None}) that has no
    auto-merge or the wrong merge method."""
    out = []
    for number, pr in prs.items():
        if not pr or pr["state"] != "OPEN" or pr["isDraft"] or pr["author"]["login"] != me:
            continue
        method = "rebase" if REBASE.search(pr["body"] or "") else "squash"
        if (pr["autoMergeRequest"] or {}).get("mergeMethod", "").lower() != method:
            out.append(f"gh pr merge {number} -R {REPO} --auto --{method}")
    return out


def main():
    data = json.load(sys.stdin)
    response = data.get("tool_response")
    output = response if isinstance(response, str) else json.dumps(response)
    if not (found := numbers(str(data.get("tool_input", {}).get("command") or ""), output)):
        return
    if todo := fixes({n: view(n) for n in found}, (gh_json("api", "user") or {}).get("login")):
        print(json.dumps({"decision": "block", "reason":
            "Set auto-merge on this ready BN PR before a maintainer merges it with the wrong method. Run now: "
            + "; ".join(f"`{f}`" for f in todo)
            + ". Pick rebase only when the PR body asks for a rebase merge (a batch of independent commits)."}))


if __name__ == "__main__":
    main()
