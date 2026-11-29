#!/usr/bin/env python3
"""PreToolUse hook: deny Edit/Write/NotebookEdit in a git repository until the session has read its AGENTS.md files.

Covers every AGENTS.md from the repository root down to the edited file's directory. A Read of the same AGENTS.md in
another worktree of the same repository counts.
"""
import json
import os
import sys

from commit_gate import tool_uses, transcript_lines

EDITS = ("Edit", "MultiEdit", "Write", "NotebookEdit")


def repo_root(path):
    """Nearest directory at or above path's directory that holds `.git`, or None."""
    current = os.path.dirname(os.path.abspath(path))
    while current != os.path.dirname(current):
        if os.path.exists(os.path.join(current, ".git")):
            return current
        current = os.path.dirname(current)
    return None


def common_dir(root):
    """Git common directory of a checkout, so all worktrees of one repository share a key."""
    dot_git = os.path.join(root, ".git")
    if os.path.isfile(dot_git):
        with open(dot_git) as f:
            gitdir = f.read().split("gitdir:", 1)[-1].strip()
        gitdir = os.path.normpath(os.path.join(root, gitdir))
        return os.path.dirname(os.path.dirname(gitdir)) if os.sep + "worktrees" + os.sep in gitdir else gitdir
    return dot_git


def key(path):
    """(common dir, path relative to the checkout root) for an AGENTS.md path, or None outside a repository."""
    root = repo_root(path)
    return (common_dir(root), os.path.relpath(os.path.abspath(path), root)) if root else None


def required(path):
    """Every AGENTS.md from the repository root down to the edited file's directory."""
    root = repo_root(path)
    if not root:
        return []
    found, current = [], os.path.dirname(os.path.abspath(path))
    while True:
        candidate = os.path.join(current, "AGENTS.md")
        if os.path.isfile(candidate):
            found.append(candidate)
        if current == root:
            return found[::-1]
        current = os.path.dirname(current)


def unread(path, read_paths):
    """AGENTS.md files that apply to path and that no Read in read_paths covers."""
    def identity(p):
        return key(os.path.realpath(p)) or os.path.realpath(p)

    base = os.path.basename
    done = {identity(p) for p in read_paths if "AGENTS.md" in (base(p), base(os.path.realpath(p)))}
    return [p for p in required(path) if identity(p) not in done]


def main():
    try:
        data = json.load(sys.stdin)
        if data.get("tool_name") not in EDITS:
            return
        args = data.get("tool_input") or {}
        path = args.get("file_path") or args.get("notebook_path") or ""
        reads = [a.get("file_path", "") for name, a in tool_uses(transcript_lines(data)) if name == "Read"]
        missing = unread(path, reads)
    except (ValueError, KeyError, TypeError, OSError):
        return
    if missing:
        print(json.dumps({"hookSpecificOutput": {
            "hookEventName": "PreToolUse", "permissionDecision": "deny",
            "permissionDecisionReason": "Read the repository rules with the Read tool before editing: "
                                        + ", ".join(missing)}}))


if __name__ == "__main__":
    main()
