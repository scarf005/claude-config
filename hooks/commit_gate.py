#!/usr/bin/env python3
"""PreToolUse hook: deny `git commit` until the diff is measured and read after the last edit in this session.

The rule asks for a self-review and one LoC shrink pass over the whole diff before every commit.
A `git diff --shortstat` and a patch-showing `git diff`/`git show`, both after the last edit, start that pass.
Deny it also when this session edited files and never loaded the humanizer skill: every commit message is prose,
and a commit in another repository (`cd x && git commit`) shows no diff in the session cwd.
Only shell segments that start with the command count, so quoted prose never matches.
Deny a commit whose Markdown tables re-pad 3 or more rows: a longer new cell made the whole table churn.
"""
import json
import os
import re
import subprocess
import sys

from shell_words import commands

GIT = (r"^\s*(?:\(\s*|(?:env|command|exec)\s+|\w+=\S*\s+|(?:ba|z|fi)?sh\s+-c\s+['\"])*git\s+"
       r"(?:(?:-[Cc]\s+(?:'[^']*'|\"[^\"]*\"|[^\s'\"])+|--[\w-]+(?:=\S+)?)\s+)*")
COMMIT = re.compile(GIT + r"commit(?![-\w])")
# The whole branch against its base (`main...`); HEAD-relative and staged-only diffs hide the earlier commits.
# A root commit has no base, so the empty tree stands in for it.
SHORTSTAT = re.compile(GIT + r"diff\b(?=.*--shortstat\b)"
                       r"(?=.*\s(?:(?!HEAD\b|@)[^\s-]\S*\.\.\.|4b825dc642cb6eb9a060e54bf8d69288fbee4904\b))")
SUMMARY_ONLY = r"--(?:shortstat|stat|numstat|name-only|name-status|quiet|exit-code|check|no-patch|summary|raw|compact-summary)\b|\s-s\b|\S:\S"
PATCH = re.compile(GIT + r"(?:(?:diff|show)\b(?!.*(?:" + SUMMARY_ONLY + r"))|log\b.*\s(?:-p|--patch)\b)")
# A commit segment is never an edit: its message may hold `<a> b` or `x > y`.
SHELL_EDIT = re.compile(r"^(?!" + COMMIT.pattern[1:] + r").*?(?:"
                        r"^\s*(?:sed\s+-i|perl\s+-\w*i|patch|tee|cp|mv)\b|(?<![-=>&])>>?\s*(?!/dev/|/tmp/|&)\S|" + GIT
                        + r"(?:apply|am|checkout|restore|merge|cherry-pick|rebase|revert|stash\s+(?:pop|apply)|mv|rm)\b)")
SEPARATOR = re.compile(r"&&|\|\||;|\||\n")
EDITS = ("Edit", "MultiEdit", "Write", "NotebookEdit")
# Quoted text is an argument (`awk 'n > 1'`, `rg "a > b"`), never a redirect.
QUOTED = re.compile(r"'[^']*'|\"(?:\\.|[^\"\\])*\"")
HEREDOC = re.compile(r"<<-?\s*\\?['\"]?(\w+)['\"]?(.*?\n).*?^\s*\1\s*$", re.S | re.M)


def transcript_lines(data):
    """Return the transcript lines of the agent that makes the tool call.

    A subagent's hook input carries the parent's transcript_path plus agent_id. The subagent's own transcript is
    <parent path without .jsonl>/subagents/agent-<agent_id>.jsonl; read the parent path when that file is missing.
    A fork's file starts with a fork-context-ref line. Put the parent transcript up to its parentLastUuid entry,
    the history the fork inherited, before the fork's own lines. Raise OSError when no transcript is readable.
    """
    path = data.get("transcript_path", "")
    own = os.path.join(os.path.splitext(path)[0], "subagents", f"agent-{data['agent_id']}.jsonl") \
        if data.get("agent_id") else path
    with open(own if os.path.isfile(own) else path) as f:
        lines = f.readlines()
    ref = json.loads(lines[0]) if lines and '"fork-context-ref"' in lines[0] else {}
    if not ref.get("parentLastUuid"):
        return lines
    inherited = []
    with open(os.path.join(os.path.dirname(path), f"{ref.get('parentSessionId')}.jsonl")) as f:
        for line in f:
            inherited.append(line)
            if ref["parentLastUuid"] in line and json.loads(line).get("uuid") == ref["parentLastUuid"]:
                break
    return inherited + lines[1:]


def has(pattern, command):
    return isinstance(command, str) and any(
        pattern.search(part) for part in SEPARATOR.split(HEREDOC.sub(r"<<\2", command)))


def is_shell_edit(command):
    return isinstance(command, str) and has(SHELL_EDIT, QUOTED.sub("''", command))


def tool_uses(lines):
    for line in lines:
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        message = entry.get("message") if isinstance(entry, dict) and entry.get("type") == "assistant" else None
        content = message.get("content") if isinstance(message, dict) else None
        for block in content if isinstance(content, list) else []:
            if isinstance(block, dict) and block.get("type") == "tool_use" and isinstance(block.get("input"), dict):
                yield block.get("name"), block["input"]


def needs_review(lines):
    """True when the last edit is not followed by both a shortstat and a patch, outside commit commands."""
    measured = read = True
    for name, args in tool_uses(lines):
        command = args.get("command") if name == "Bash" else None
        # A commit message may span lines, and a line such as `- a > b` then looks like a redirect.
        if has(COMMIT, command):
            continue
        if name in EDITS or is_shell_edit(command):
            measured = read = False
        else:
            measured = measured or has(SHORTSTAT, command)
            read = read or has(PATCH, command)
    return not (measured and read)


def needs_humanizer(lines):
    """True when the session edited files and never loaded the humanizer skill.

    A compaction keeps loaded skills in context, so one load covers the whole session.
    """
    uses = list(tool_uses(lines))
    loaded = any(name == "Skill" and args.get("skill") == "humanizer" for name, args in uses)
    return not loaded and any(
        name in EDITS or is_shell_edit(args.get("command") if name == "Bash" else None) for name, args in uses)


def repadded_rows(diff):
    """Count removed Markdown table rows that come back with only their padding changed."""
    rows = {"-": set(), "+": set()}
    for line in diff.splitlines():
        if line[:1] in rows and line[1:].lstrip().startswith("|"):
            rows[line[0]].add(line[1:])
    squash = lambda row: re.sub(r"\s+|-{3,}", "", row)
    added = {squash(row) for row in rows["+"]}
    return sum(squash(row) in added for row in rows["-"] - rows["+"])


def commit_diff(command, cwd):
    """Return the patch that `command` commits in `cwd`, to check it before the commit runs.

    With `git commit -- a.md`, return the working copy changes of a.md. Without paths, return the staged changes, or
    all tracked changes with -a. With --amend, compare to HEAD~1. Return "" when git cannot run in `cwd`.
    """
    base = "HEAD~1" if re.search(r"--amend\b", command) else "HEAD"
    paths = next((argv[argv.index("--"):] for argv in commands(command)
                  if argv[0] == "git" and "commit" in argv and "--" in argv), [])
    staged = [] if paths or re.search(r"\s(?:-[a-zA-Z]*a[a-zA-Z]*|--all)\b", command) else ["--cached"]
    try:
        return subprocess.run(["git", "diff", *staged, base, *paths], cwd=cwd, capture_output=True, text=True).stdout
    except OSError:  # The session cwd is gone, or the commit runs in another repository.
        return ""


def deny(reason):
    print(json.dumps({"hookSpecificOutput": {
        "hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": reason}}))


def main():
    try:
        data = json.load(sys.stdin)
        if not has(COMMIT, data["tool_input"]["command"]):
            return
        lines = transcript_lines(data)
        dirty = needs_review(lines)
        unhumanized = needs_humanizer(lines)
        command = data["tool_input"]["command"]
        repadded = 0 if "# md-table-widened" in command else repadded_rows(commit_diff(command, data.get("cwd")))
    except (ValueError, KeyError, TypeError, OSError):
        return
    if repadded >= 3:
        deny(f"{repadded} Markdown table rows change only in padding because a new cell widened a column. Shorten "
             "the new cell (name, description) so the table keeps its width. If the wider cell is needed, append "
             "`# md-table-widened` to the commit command.")
    elif dirty:
        deny("Files changed after the last diff review. Run `git diff --shortstat <base>...` (<base> is a branch "
             "or commit, never HEAD or @, e.g. `origin/main...`) and read the "
             "whole patch (`git diff <base>...`) in calls before the commit call, review it for correctness, "
             "make one LoC shrink pass, then commit.")
    elif unhumanized:
        deny("This session edited files without the humanizer skill. Load the `humanizer` skill, rewrite every "
             "added comment, doc, user-facing string and the commit message by its rules, then commit.")


if __name__ == "__main__":
    main()
