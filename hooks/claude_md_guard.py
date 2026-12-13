#!/usr/bin/env python3
"""PreToolUse hook: deny every write to a CLAUDE.md-style file (CLAUDE.md, CLAUDE.local.md, ...).

The user keeps rules in AGENTS.md; CLAUDE*.md files are theirs alone. Covers Edit/Write/NotebookEdit by path and
Bash commands that name such a file and also edit, move or delete files.
"""
import json
import os
import re
import sys

from shell_words import HEREDOC

GIT = (r"^\s*(?:\(\s*|(?:env|command|exec)\s+|\w+=\S*\s+|(?:ba|z|fi)?sh\s+-c\s+['\"])*git\s+"
       r"(?:(?:-[Cc]\s+(?:'[^']*'|\"[^\"]*\"|[^\s'\"])+|--[\w-]+(?:=\S+)?)\s+)*")
SEPARATOR = re.compile(r"&&|\|\||;|\||\n")
QUOTED = re.compile(r"'[^']*'|\"(?:\\.|[^\"\\])*\"")

NAME = re.compile(r"(?i)\bCLAUDE[\w.-]*\.md\b")
SH_C = re.compile(r"\b(?:ba|z|fi)?sh\s+-c\s+(['\"])(.*?)\1", re.S)
REDIRECT_TARGET = re.compile(r"(?<![<>&\d-])\d*>>?\|?\s*([^\s;&|<>()`]+)")
EDITOR = re.compile(r"^\s*(?:(?:env|command|exec|sudo|nohup|then|do|timeout\s+\S+)\s+|[({!]\s*|\w+=\S*\s+)*"
                    r"(?:sed\s+(?:-\w+\s+)*-\w*i|perl\s+-\w*i|patch|tee|cp|mv|install|truncate|rm|unlink|ln|trash|"
                    r"tmp-rm|gio\s+trash)\b|"
                    + GIT + r"(?:checkout|restore|rm|mv|apply|am|merge|cherry-pick|rebase|revert|stash\s+(?:pop|apply))\b")


def edits_claude_md(command):
    """True when a simple command edits, moves or deletes a CLAUDE*.md file, or redirects output into one.

    Heredoc bodies and quoted text are data, so `wc -c CLAUDE.md; sed -E 's/a/<b>/'` passes. A quoted string that
    is itself such a path (`rm "CLAUDE.md"`) and the script of `bash -c '...'` still count.
    """
    command = SH_C.sub(lambda m: f"; {m[2]} ;", HEREDOC.sub(r"<<\2", command))
    command = QUOTED.sub(lambda m: m[0][1:-1] if NAME.fullmatch(os.path.basename(m[0][1:-1])) else "''", command)
    return any(any(NAME.fullmatch(os.path.basename(t)) for t in REDIRECT_TARGET.findall(part))
               or (EDITOR.search(part) and NAME.search(part)) for part in SEPARATOR.split(command))


def violation(tool, args):
    if tool in ("Edit", "MultiEdit", "Write", "NotebookEdit"):
        path = args.get("file_path") or args.get("notebook_path") or ""
        return bool(NAME.fullmatch(os.path.basename(path)))
    command = args.get("command") if tool == "Bash" else None
    return isinstance(command, str) and bool(NAME.search(command)) and edits_claude_md(command)


def main():
    data = json.load(sys.stdin)
    if violation(data.get("tool_name"), data.get("tool_input") or {}):
        print(json.dumps({"hookSpecificOutput": {
            "hookEventName": "PreToolUse", "permissionDecision": "deny",
            "permissionDecisionReason": "Never write, modify or delete CLAUDE*.md files. Put rules in AGENTS.md."}}))


if __name__ == "__main__":
    main()
