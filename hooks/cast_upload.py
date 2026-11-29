#!/usr/bin/env python3
"""PreToolUse hook: deny `asciinema upload` of a cast that holds local paths, or without a server URL.

A recording made with `-c <cmd>` stores <cmd> in the header, with the home directory, the user name and session dirs.
asciinema.org shows the header and the output to everyone. Without a server URL the CLI prompts and fails with EOF.
"""
import json
import re
import shlex
import sys
from pathlib import Path

from commit_gate import HEREDOC, SEPARATOR

UPLOAD = re.compile(
    r"^\s*(?:[({!]\s*|(?:do|then|else|if|elif|while|until|xargs|time)\s+"
    r"|(?:env|command|exec|sudo|nohup|nice|stdbuf)(?:\s+-\S+)*\s+|timeout(?:\s+-\S+(?:\s+\S+)?)*\s+\S+\s+"
    r"|\w+=(?:'[^']*'|\"[^\"]*\"|\S*)\s+|(?:ba|z|fi)?sh\s+-c\s+['\"])*(?:\S*/)?asciinema\s+upload(?=\s|$)([^&<>]*)")
# Command substitutions outside single quotes run too: `echo $(asciinema upload ...)`.
SUBSTITUTION = re.compile(r"\$\(([^()]*)\)|`([^`]*)`")
SINGLE_QUOTED = re.compile(r"'[^']*'")
HELP = re.compile(r"\s(?:-h|--help)(?=\s|$)")
LOCAL_PATH = re.compile(r"/home/|/tmp/claude")
SERVER = "--server-url https://asciinema.org </dev/null"


def cast_argument(args):
    try:
        words = iter(shlex.split(args))
    except ValueError:
        words = iter(shlex.split(args.rstrip("'\"")))
    for word in words:
        if word == "--server-url":
            next(words, None)
        elif not word.startswith("-"):
            return word
    return None


def violation(command, cwd):
    command = HEREDOC.sub(r"<<\2", command)
    inner = [a or b for a, b in SUBSTITUTION.findall(SINGLE_QUOTED.sub("", command))]
    for segment in [part for text in [command, *inner] for part in SEPARATOR.split(text)]:
        match = UPLOAD.match(segment)
        if not match or HELP.search(match.group(1)):
            continue
        if "--server-url" not in match.group(1) and "ASCIINEMA_SERVER_URL=" not in command:
            return f"`asciinema upload` needs `{SERVER}`; without a server URL it prompts and fails with EOF."
        try:
            name = cast_argument(match.group(1))
        except ValueError:
            return f"Cannot parse the cast name in `asciinema upload`; quote it plainly: {match.group(1).strip()}"
        if name is None or "$" in name:
            return f"Name the cast literally in `asciinema upload` so its contents can be checked: {name}"
        path = Path(cwd, Path(name).expanduser())
        try:
            text = path.read_text()
        except OSError:
            return f"Cannot read {path}. Pass an absolute cast path so its contents can be checked."
        except UnicodeDecodeError:
            continue
        if '"command"' in text.partition("\n")[0] or LOCAL_PATH.search(text):
            return (
                f"{path} holds local paths (recorded command or /home/, /tmp/claude in the output). Upload a "
                "cleaned copy: `term-capture.py clean <cast> <out.cast> --title T --start S --end E` (same window "
                "as `render`), then replace paths the game printed on screen with same-length text."
            )
    return None


def main():
    try:
        data = json.load(sys.stdin)
        if data.get("tool_name") != "Bash":
            return
        reason = violation((data.get("tool_input") or {}).get("command") or "", data.get("cwd", "."))
    except (ValueError, AttributeError, TypeError):
        return
    if reason is None:
        return
    print(json.dumps({
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": reason,
        }
    }))


if __name__ == "__main__":
    main()
