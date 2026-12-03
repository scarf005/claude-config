#!/usr/bin/env python3
"""PreToolUse hook: deny a force-push to a default branch (main, master), or to a branch whose open PR is approved.

Default-branch force-push is allowed to a remote that the logged-in `gh` user owns. Other remotes need
`git config claude.forcePushDefaultBranch true`, or OWNER/REPO to add one remote repository. `false` denies all remotes.
A force-push that dismisses an approval needs the user's approval, then `CLAUDE_REVIEWED_PUSH_OK=1` in the command.
Change requests, comments and approvals on a conflicting PR do not block.
The repository is the `git -C` path, else a leading `cd PATH`, else the session's working directory.
"""
import json
import re
import subprocess
import sys

PUSH = re.compile(r"\bgit\s+(?:(?:-C\s+(\S+)|-c\s+\S+|--[\w-]+(?:=\S+)?)\s+)*push\b(.*)")
VALUE = re.compile(r"(?<!\S)(?:-o|--push-option|--repo|--receive-pack|--exec)\s+\S+")
SLUG = re.compile(r"(?:^|//|@)github\.com[:/]([^/\s]+/[^/\s]+?)(?:\.git)?$")
FORCE = re.compile(r"(?:^|\s)(?:-f|--force\S*|-\w*f\w*|\+\S+)(?=\s|$)")
DEFAULT = re.compile(r"(?<![\w/.-])(?:refs/heads/)?(?:main|master)(?![\w/.-])")
CD = re.compile(r"^\s*cd\s+(\S+)\s*$")


def allowed(repo, remote):
    """Return True when a force-push to the default branch of `remote` is allowed. See the module docstring."""
    out = subprocess.run(["git", "-C", repo, "config", "--get", "claude.forcePushDefaultBranch"],
                         capture_output=True, text=True).stdout.strip()
    if out.lower() in ("true", "yes", "on", "1"):
        return True
    if out.lower() in ("false", "no", "off", "0") or not remote:
        return False
    slug = remote_slug(repo, remote)
    return bool(slug) and (out == slug or slug.split("/")[0] == github_login())


def github_login():
    """Return the `gh` user on github.com, to find the user's own repositories. Return "" without a login.

    Reads the local `gh` config, so it works offline. Example: "octocat".
    """
    try:
        return subprocess.run(["gh", "config", "get", "-h", "github.com", "user"],
                              capture_output=True, text=True).stdout.strip()
    except OSError:  # `gh` is not installed.
        return ""


def remote_slug(repo, remote):
    urls = subprocess.run(["git", "-C", repo, "remote", "get-url", "--push", "--all", remote],
                          capture_output=True, text=True).stdout.split()
    slugs = {m.group(1) if (m := SLUG.search(url)) else None for url in urls}
    return slugs.pop() if len(slugs) == 1 else None


def approvers(prs):
    """Logins with an approval that a force-push dismisses.

    GitHub dismisses only approvals. Change requests and comments stay. A conflicting PR cannot merge, so its
    approval is void until the branch is rebased.
    """
    return [r["author"]["login"] for pr in prs if pr.get("mergeable") != "CONFLICTING"
            for r in pr["reviews"] if r["state"] == "APPROVED"]


def reviewers(repo, remote, branch):
    """`approvers` of the open PR with head `branch` in the remote's repository; None if unknown."""
    slug = remote_slug(repo, remote)
    if not slug:
        return []
    try:
        out = subprocess.run(["gh", "pr", "list", "-R", slug, "--head", branch, "--state", "open", "--json",
                              "reviews,mergeable"], capture_output=True, text=True, timeout=4)
    except subprocess.TimeoutExpired:
        return None
    return approvers(json.loads(out.stdout)) if out.returncode == 0 and out.stdout.strip() else None


def destinations(args):
    words = [w for w in VALUE.sub("", args).split() if not w.startswith("-")]
    return words[0] if words else None, [w.lstrip("+").split(":")[-1].removeprefix("refs/heads/") for w in words[1:]]


def reviewed(command, cwd, lookup=reviewers):
    """(branch, logins) of the first force-pushed branch with approvals, or (branch, None) when unknown."""
    if "CLAUDE_REVIEWED_PUSH_OK=1" in command:
        return None
    repo = cwd
    for part in re.split(r"&&|\|\||;|\|", command):
        if m := CD.match(part):
            repo = m.group(1)
            continue
        m = PUSH.search(part)
        if not (m and FORCE.search(m.group(2))):
            continue
        remote, branches = destinations(m.group(2))
        for branch in branches:
            logins = lookup(m.group(1) or repo, remote, branch)
            if logins is None or logins:
                return branch, logins
    return None


def violation(command, cwd, allow=allowed):
    repo = cwd
    for part in re.split(r"&&|\|\||;|\|", command):
        if m := CD.match(part):
            repo = m.group(1)
            continue
        m = PUSH.search(part)
        if m and FORCE.search(m.group(2)) and DEFAULT.search(m.group(2)) and \
                not allow(m.group(1) or repo, destinations(m.group(2))[0]):
            return part.strip()
    return None


def main():
    data = json.load(sys.stdin)
    if data.get("tool_name") != "Bash":
        return
    command, cwd = data.get("tool_input", {}).get("command", ""), data.get("cwd", ".")
    if hit := reviewed(command, cwd):
        branch, logins = hit
        who = ", ".join(sorted(set(logins))) if logins else "unknown (PR lookup failed)"
        print(json.dumps({"hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": f"Force-pushing {branch} dismisses approvals on its open PR by {who}. "
                                        "Ask the user first; after approval add CLAUDE_REVIEWED_PUSH_OK=1 to the command.",
        }}))
        return
    part = violation(command, cwd)
    if part is None:
        return
    print(json.dumps({"hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "permissionDecision": "deny",
        "permissionDecisionReason": f"Force-push to a default branch is denied here ({part[:200]}). "
                                    "It needs a remote the `gh` user owns, or `git config claude.forcePushDefaultBranch` "
                                    "`true` or OWNER/REPO, and the config must not be `false`.",
    }}))


if __name__ == "__main__":
    main()
