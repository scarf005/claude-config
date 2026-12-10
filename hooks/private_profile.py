#!/usr/bin/env python3
"""PreToolUse hook: deny app launches that would read and write the user's real profile.

An automated launch under gamescope or xvfb-run, or any Cataclysm game binary run by path,
must isolate its config: `--configdir`, `XDG_CONFIG_HOME=` or `HOME=`. `--userdir` alone still
writes `~/.config/cataclysm-bn/options.json`. Checks every command of the Bash line except searches
and process listings (`pgrep gamescope`), with the text of every script that command names, since
launches often live in a script (`cargo -Zscript live.rs`).
"""
import json
import re
import shlex
import sys
from pathlib import Path

LAUNCH = re.compile(r"\bgamescope\b(?!ctl)|\bxvfb-run\b|--userdir\b|--world\b")
# A game binary run by path (`./out/build/linux-full/src/cataclysm-bn-tiles --check-mods`) also writes
# `~/.config/cataclysm-bn/debug.log`. Only the program at command position counts, past launchers and their
# flags (`env -u X timeout 60`); `ldd`, `cp` or `cmake --target` with the path run no game.
GAME = re.compile(r"^cataclysm(?:-bn)?(?:-tiles)?$")
LAUNCHERS = {"timeout", "strace", "nohup", "stdbuf", "gdb", "valgrind", "flock", "systemd-run", "setsid", "taskset",
             "perf", "record", "heaptrack", "xargs"}
# Launchers that take one positional word before the command: `timeout 60`, `flock FILE`.
VALUE_LAUNCHERS = {"timeout", "flock"}
DURATION = re.compile(r"\d+(?:\.\d+)?[smhd]?")
PATH_WORD = re.compile(r"(?:\$\([^()]*\)|`[^`]*`|[^\s'\"()=])+")
INFO_FLAGS = {"--help", "--version", "--paths"}
FIXED_SOCKET = re.compile(r"\bGAMESCOPE_WAYLAND_DISPLAY=['\"]?gamescope-\d")
ISOLATED = re.compile(r"--configdir\b|\bXDG_CONFIG_HOME=|(?<![\w$])HOME=")
# Java reads its home from passwd and ignores HOME and XDG_CONFIG_HOME: a Slay the Spire run with only `HOME=X`
# overwrote ~/.config/ModTheSpire/mod_lists.json. Only `-Duser.home=` isolates it.
JAVA_GAME = re.compile(r"\bjava\b['\"]?\s.*?(ModTheSpire|desktop-1\.0)\.jar")
JAVA_ISOLATED = re.compile(r"-Duser\.home=")
SCRIPT_SUFFIXES = {".rs", ".sh", ".py", ".fish", ".ts", ".js"}
READERS = {"rg", "cat", "sed", "git", "gh", "ls", "fd", "head", "tail", "wc", "echo", "printf", "cut", "ps", "pgrep", "pidof"}
WRAPPERS = {"env", "exec", "time", "nice", "command", "sudo", "then", "do", "else", "{", "(", "!"}
# Shell keywords that start a command only as its first word; inside python text `if` is no shell keyword.
KEYWORDS = {"if", "elif", "while", "until"}
ASSIGNMENT = re.compile(r"^[A-Za-z_]\w*=")
HEREDOC = re.compile(r"(?<!<)<<(?!<)-?\s*(['\"]?)([A-Za-z_]\w*)\1")


def split_commands(line):
    """Split a shell line at ; && || | into commands, so `rg profile_walk` is checked as one search."""
    lexer = shlex.shlex(line, posix=True, punctuation_chars=";&|")
    lexer.whitespace_split = True
    try:
        tokens = list(lexer)
    except ValueError:
        return [line]
    parts = [[]]
    for token in tokens:
        if token and set(token) <= set(";&|"):
            parts.append([])
        else:
            parts[-1].append(token)
    return [" ".join(part) for part in parts if part]


def program(command):
    """Name of the program a command runs, past `VAR=value` and wrapper words: `PATH=x cmake ..` gives cmake."""
    for word in command.split():
        if not (ASSIGNMENT.match(word) or word in WRAPPERS):
            return Path(word).name
    return ""


def game_launch(command):
    """True when the command runs a Cataclysm binary by path, except for --help, --version or --paths."""
    words, value = command.split(), False
    for i, word in enumerate(words):
        name = Path(word).name
        if "/" in word and GAME.match(name) and PATH_WORD.fullmatch(word):
            return not INFO_FLAGS & set(words[i + 1:])
        if not (ASSIGNMENT.match(word) or name in WRAPPERS | LAUNCHERS or word.startswith("-") or value
                or DURATION.fullmatch(word) or i == 0 and word in KEYWORDS):
            return False
        value = word.startswith("-") and "=" not in word or name in VALUE_LAUNCHERS
    return False


def shell_commands(text):
    """Yield every command of a shell text. A heredoc body counts unless a reader such as cat takes it."""
    lines = text.replace("\\\n", " ").splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        parts = split_commands(line)
        yield from parts
        i += 1
        heredoc = HEREDOC.search(line)
        if not heredoc:
            continue
        run_input = any("<<" in part and program(part) not in READERS for part in parts)
        while i < len(lines) and lines[i].strip() != heredoc.group(2):
            if run_input:
                yield from split_commands(lines[i])
            i += 1
        i += 1


def script_texts(command):
    try:
        tokens = shlex.split(command, comments=True)
    except ValueError:
        tokens = command.split()
    for token in tokens:
        try:
            path = Path(token).expanduser()
        except RuntimeError:
            path = Path(token)
        if path.suffix in SCRIPT_SUFFIXES and path.is_file() and path.stat().st_size < 1_000_000:
            yield path.read_text(errors="replace")


def run_texts(command):
    """Each command the line runs, and the text of each script it names."""
    for part in shell_commands(command):
        if program(part) not in READERS:
            yield from [part, *script_texts(part)]


def fixed_socket(command):
    """Text that points a compositor tool at a numbered socket. The user's own game can hold the first one."""
    return next((text for text in run_texts(command) if FIXED_SOCKET.search(text)), None)


def java_violation(text):
    return any(JAVA_GAME.search(part) and not JAVA_ISOLATED.search(part) for part in shell_commands(text))


def violation(command):
    texts = list(run_texts(command))
    java = next((text for text in texts if java_violation(text)), None)
    if java is not None or ISOLATED.search(command):
        return java
    return next((text for text in texts if not ISOLATED.search(text) and (
        LAUNCH.search(text) or any(map(game_launch, shell_commands(text))))), None)


def main():
    data = json.load(sys.stdin)
    if data.get("tool_name") != "Bash":
        return
    command = data.get("tool_input", {}).get("command", "")
    if fixed_socket(command) is not None:
        reason = (
            "A numbered compositor socket can be the user's own game. Read the socket of your run from its log "
            "(\"Running compositor on wayland display '<name>'\") and pass that name."
        )
    elif violation(command) is not None:
        reason = (
            "This launch uses the user's real profile. Give the app a private config: "
            "Cataclysm `--userdir X/ --configdir X/config/`, Java games `-Duser.home=X` (Java ignores HOME), other apps `XDG_CONFIG_HOME=X/config` "
            "(or `HOME=X`), in the command and in any script it runs."
        )
    else:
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
