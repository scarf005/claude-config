#!/usr/bin/env python3
"""PreToolUse hook: deny `asciinema upload` of a cast that holds local paths, or without a server URL.

A recording made with `-c <cmd>` stores <cmd> in the header, with the home directory, the user name and session dirs.
asciinema.org shows the header and the output to everyone. Without a server URL the CLI prompts and fails with EOF.
"""
import json
import os
import re
import shlex
import sys
from pathlib import Path

from commit_gate import HEREDOC

OPERATOR_CHARS = set(";&|()<>\n")
# Words before a command name at command position, and wrappers that run the words after their flags.
KEYWORDS = {"if", "then", "else", "elif", "do", "while", "until", "!", "{", "time", "xargs"}
WRAPPERS = {"env", "command", "exec", "sudo", "nohup", "nice", "stdbuf", "timeout"}
TIMEOUT_VALUE_FLAGS = {"-s", "--signal", "-k", "--kill-after"}
SHELLS = {"bash", "sh", "zsh", "fish"}
ASSIGNMENT = re.compile(r"^\w+=")
LOCAL_PATH = re.compile(r"/home/|/tmp/claude")
SERVER = "--server-url https://asciinema.org </dev/null"


def words(command):
    """Shell words of a command with quotes removed; operators and unquoted newlines are words of their own."""
    lex = shlex.shlex(HEREDOC.sub(r"<<\2", command), posix=True, punctuation_chars="".join(OPERATOR_CHARS))
    lex.whitespace, lex.whitespace_split = " \t\r", True
    return list(lex)


def uploads(command):
    """Yield the argument words of each `asciinema upload` at command position, also inside `sh -c '...'`."""
    ws, i, start = words(command), 0, True
    while i < len(ws):
        word = ws[i].lstrip("`")
        start = start or ws[i].startswith("`")
        if ws[i] and set(ws[i]) <= OPERATOR_CHARS:
            start, i = True, i + 1
        elif not start or word in KEYWORDS or ASSIGNMENT.match(word):
            i += 1
        elif word in WRAPPERS:
            i += 1
            while i < len(ws) and ws[i].startswith("-"):
                i += 2 if word == "timeout" and ws[i] in TIMEOUT_VALUE_FLAGS else 1
            i += word == "timeout"
        elif os.path.basename(word) in SHELLS and ws[i + 1:i + 2] == ["-c"] and i + 2 < len(ws):
            yield from uploads(ws[i + 2])
            start, i = False, i + 3
        elif os.path.basename(word) == "asciinema" and ws[i + 1:i + 2] == ["upload"]:
            end = next((j for j in range(i + 2, len(ws)) if ws[j] and set(ws[j]) <= OPERATOR_CHARS), len(ws))
            yield [w.rstrip("`") for w in ws[i + 2:end]]
            start, i = False, end
        else:
            start, i = False, i + 1


def cast_argument(args):
    args = iter(args)
    for word in args:
        if word == "--server-url":
            next(args, None)
        elif not word.startswith("-"):
            return word
    return None


def violation(command, cwd):
    if "asciinema" not in command:
        return None
    try:
        found = list(uploads(command))
    except ValueError:
        return "Cannot split this command into shell words to check its `asciinema upload`; fix its quoting."
    for args in found:
        if {"-h", "--help"} & set(args):
            continue
        if not any(a.startswith("--server-url") for a in args) and "ASCIINEMA_SERVER_URL=" not in command:
            return f"`asciinema upload` needs `{SERVER}`; without a server URL it prompts and fails with EOF."
        name = cast_argument(args)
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
