#!/usr/bin/env python3
"""PreToolUse hook: deny `asciinema upload` of a cast that holds local paths, or without a server URL.

A recording made with `-c <cmd>` stores <cmd> in the header, with the home directory, the user name and session dirs.
asciinema.org shows the header and the output to everyone. Without a server URL the CLI prompts and fails with EOF.
"""
import json
import os
import re
import sys
from pathlib import Path

from shell_words import HEREDOC

OPERATORS = set(";&|()<>\n")
# Words before a command name at command position, and wrappers that run the words after their flags.
KEYWORDS = {"if", "then", "else", "elif", "do", "while", "until", "!", "{", "time", "xargs"}
WRAPPERS = {"env", "command", "exec", "sudo", "nohup", "nice", "stdbuf", "timeout"}
TIMEOUT_VALUE_FLAGS = {"-s", "--signal", "-k", "--kill-after"}
SHELLS = {"bash", "sh", "zsh", "fish"}
ASSIGNMENT = re.compile(r"^\w+=")
LOCAL_PATH = re.compile(r"/home/|/tmp/claude")
SERVER = "--server-url https://asciinema.org </dev/null"
# Personal data that may show in a recording, by kind. The values are never echoed back.
PERSONAL = {
    "an email address": r"[\w.%+-]+@[\w-]+(?:\.[\w-]+)*\.[A-Za-z]{2,}",
    "a user or runtime path": r"/run/user/|/var/home/|/Users/|[A-Za-z]:\\Users\\",
    "an access token": r"gh[pousr]_\w{30,}|github_pat_\w{20,}|AKIA[0-9A-Z]{16}|sk-[\w-]{20,}|xox[abprs]-[\w-]{10,}",
}


def identity_pattern():
    """Match this machine's `login@host` and `/login` paths. A bare login word passes: "scarf" is also an item."""
    import getpass
    import socket

    login, host = re.escape(getpass.getuser()), re.escape(socket.gethostname())
    return rf"\b{login}@|@{host}\b|/{login}\b"


def personal_data(text):
    """Name the kind of personal data in a cast, decoding its JSON lines first, or return None."""
    decoded = []
    for line in text.splitlines():
        try:
            entry = json.loads(line)
        except ValueError:
            decoded.append(line)
            continue
        if isinstance(entry, list) and len(entry) == 3 and entry[1] == "i":
            return "recorded keystrokes (input events)"
        decoded.append(json.dumps(entry, ensure_ascii=False) if isinstance(entry, dict) else str(entry[-1]))
    body = "\n".join(decoded)
    if LOCAL_PATH.search(body):
        return "a local path (/home/ or /tmp/claude)"
    kinds = {**PERSONAL, "this machine's login or host name": identity_pattern()}
    return next((kind for kind, pattern in kinds.items() if re.search(pattern, body)), None)


def closing(text, i, opener, closer):
    """Index just past the `closer` that balances the `opener` at text[i - 1].

    Inside $(...) and ${...}, skip quoted spans; inside $(...), also skip ${...} spans and # comments.
    """
    depth, prev = 1, "("
    while i < len(text) and depth:
        ch, nxt = text[i], text[i + 1:i + 2]
        if ch == "\\":
            prev, i = prev if nxt == "\n" else "x", i + 2
            continue
        if opener in "({" and (ch in "'\"" or ch == "$" and nxt == "'"):
            prev, i = "x", quote_end(text, i)
            continue
        if opener == "(" and ch == "$" and nxt in ("$", "{"):
            prev, i = "x", i + 2 if nxt == "$" else closing(text, i + 2, "{", "}")
            continue
        if opener == "(" and ch == "#" and prev in " \t\n;&|(":
            i = text.index("\n", i)
            continue
        depth += (ch == opener) - (ch == closer)
        prev, i = ch, i + 1
    if depth:
        raise ValueError("unbalanced " + opener)
    return i


def quote_end(text, i):
    """Index just past the quote that closes the one at text[i], or the $'...' that starts there.

    A backslash escapes inside double quotes and $'...'; a $(...) inside double quotes holds its own quotes.
    """
    if text[i] == "$":
        return closing(text, i + 2, "\0", "'")
    j = i + 1
    while text[j] != text[i]:
        if text[i] == '"' and text[j:j + 2] == "$(":
            j = closing(text, j + 2, "(", ")")
            continue
        j += 1 + (text[i] == '"' and text[j] == "\\")
    return j + 1


def words(command):
    """Split a command into (text, is_operator) words and the bodies of its command substitutions.

    shlex drops which words were quoted and does not see `$(...)` inside double quotes, so scan by hand.
    """
    text, out, subs, i = HEREDOC.sub(r"<<\2", command), [], [], 0
    word = None
    while i < len(text):
        ch, nxt = text[i], text[i + 1:i + 2]
        if ch in " \t\r" or ch in OPERATORS:
            if word is not None:
                out.append((word, False))
                word = None
            if ch in OPERATORS:
                j = i + 1
                while j < len(text) and text[j] in OPERATORS - {"(", ")", "\n"} and ch not in "()\n":
                    j += 1
                out.append((text[i:j], True))
                i = j
                continue
        elif ch == "#" and word is None:
            i = text.find("\n", i)
            i = len(text) if i < 0 else i
            continue
        elif ch == "\\":
            word = (word or "") + ("" if nxt == "\n" else nxt)
            if nxt == "\n" and word == "":
                word = None
            i += 1
        elif ch == "'" or (ch == "$" and nxt == "'"):
            i += ch == "$"
            j = text.index("'", i + 1) if ch == "'" else closing(text, i + 1, "\0", "'") - 1
            word = (word or "") + text[i + 1:j]
            i = j
        elif ch == '"':
            j = i + 1
            while text[j] != '"':
                if text[j] == "\\":
                    j += 1
                elif text[j] == "`" or text[j:j + 2] == "$(":
                    j = substitution(text, j, subs)
                    continue
                j += 1
            word = (word or "") + text[i + 1:j]
            i = j
        elif ch == "`" or (ch == "$" and nxt == "("):
            j = substitution(text, i, subs)
            word = (word or "") + "$sub"
            i = j
            continue
        else:
            word = (word or "") + ch
        i += 1
    if word is not None:
        out.append((word, False))
    return out, subs


def substitution(text, i, subs):
    """Record the body of the `...` or $(...) at text[i] in subs; return the index past it."""
    if text[i] == "`":
        j = text.index("`", i + 1)
        subs.append(text[i + 1:j])
        return j + 1
    if text[i + 2:i + 3] == "(":
        return closing(text, i + 3, "(", ")") + 1
    j = closing(text, i + 2, "(", ")")
    subs.append(text[i + 2:j - 1])
    return j


def uploads(command):
    """Yield the argument words of each `asciinema upload` at command position, also inside `sh -c '...'`."""
    ws, subs = words(command)
    for sub in subs:
        yield from uploads(sub)
    i, start = 0, True
    while i < len(ws):
        word, operator = ws[i]
        following = [w for w, _ in ws[i + 1:i + 3]]
        if operator:
            redirect = set(word) & set("<>") and set(word) <= set("<>&") and following and not ws[i + 1][1]
            start, i = start if redirect else True, i + 1 + bool(redirect)
        elif not start or word in KEYWORDS or word == "$sub" or ASSIGNMENT.match(word):
            i += 1
        elif word in WRAPPERS:
            i += 1
            while i < len(ws) and ws[i][0].startswith("-"):
                i += 2 if word == "timeout" and ws[i][0] in TIMEOUT_VALUE_FLAGS else 1
            i += word == "timeout"
        elif os.path.basename(word) in SHELLS and following[:1] == ["-c"] and len(following) == 2:
            yield from uploads(following[1])
            start, i = False, i + 3
        elif os.path.basename(word) == "asciinema" and following[:1] == ["upload"]:
            end = next((j for j in range(i + 2, len(ws)) if ws[j][1]), len(ws))
            yield [w for w, _ in ws[i + 2:end]]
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
    first = command.find("asciinema")
    if first < 0 or "upload" not in command[first:]:
        return None
    try:
        found = list(uploads(command))
    except (ValueError, IndexError, RecursionError):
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
        found = "a recorded command" if '"command"' in text.partition("\n")[0] else personal_data(text)
        if found:
            return (
                f"{path} holds {found}. Upload a cleaned copy: `term-capture.py clean <cast> <out.cast> --title T "
                "--start S --end E` (same window as `render`), then replace what the game printed on screen with "
                "same-length text."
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
