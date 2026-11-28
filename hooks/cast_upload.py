#!/usr/bin/env python3
"""PreToolUse hook: deny `asciinema upload` of a cast that holds local paths.

A recording made with `-c <cmd>` stores <cmd> in the header, with the home directory, the user name and session dirs.
asciinema.org shows the header and the output to everyone.
"""
import json
import re
import shlex
import sys
from pathlib import Path

UPLOAD = re.compile(r"\basciinema\s+upload\s+(\S+)")
LOCAL_PATH = re.compile(r"/home/|/tmp/claude")


def violation(command, cwd):
    for match in UPLOAD.finditer(command):
        path = Path(cwd, *shlex.split(match.group(1)))
        try:
            text = path.read_text()
        except (OSError, UnicodeDecodeError):
            continue
        if '"command"' in text.partition("\n")[0] or LOCAL_PATH.search(text):
            return path
    return None


def main():
    data = json.load(sys.stdin)
    if data.get("tool_name") != "Bash":
        return
    path = violation(data.get("tool_input", {}).get("command", ""), data.get("cwd", "."))
    if path is None:
        return
    reason = (
        f"{path} holds local paths (recorded command or /home/, /tmp/claude in the output). Upload a cleaned "
        "copy: `term-capture.py clean <cast> <out.cast> --title T --start S --end E` (same window as `render`)."
    )
    print(json.dumps({
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": reason,
        }
    }))


if __name__ == "__main__":
    main()
