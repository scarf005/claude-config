#!/usr/bin/env python3
"""PreToolUse hook: deny GitHub CLI polling loops without a bound, and `gh run watch` without `--exit-status`.

On 2026-12-09 a background CI batch script hit the GitHub API rate limit. `gh run watch` failed at once,
the script read that as a finished run, the next `gh workflow run` failed, and a `while` loop then looked
for the never-dispatched run for 5 h without ending, so no notification woke the session.
Checks the Bash command and the text of every script file it names.
"""
import json
import re
import sys

from private_profile import script_texts

LOOP = re.compile(r"\b(?:while|until)\b")
DO = re.compile(r"\b(do|done)\b")
GH = re.compile(r"\bgh\s")
# A loop is bounded by an attempt counter, elapsed time, or a `timeout` command.
BOUND = re.compile(r"-(?:ge|gt|le|lt|eq)\b|\(\([^)]*[<>]|\bSECONDS\b|\bdate\s+\+%s|\btimeout\s")
WATCH = re.compile(r"\bgh\s[^|;&\n]*\brun\s+watch\b[^|;&\n]*")


def loops(text):
    """Yield the text of each `while`/`until` loop, from the start of its line, condition included."""
    for start in LOOP.finditer(text):
        depth = 0
        for m in DO.finditer(text, start.end()):
            depth += 1 if m.group(1) == "do" else -1
            if depth == 0:
                yield text[text.rfind("\n", 0, start.start()) + 1:m.end()]
                break


def violation(command):
    """Return a deny reason, or None."""
    for text in [command, *script_texts(command)]:
        if any(GH.search(loop) and not BOUND.search(loop) for loop in loops(text)):
            return (
                "Bound every loop that polls `gh`: count attempts or check elapsed time, and exit non-zero "
                "when the bound is hit. Check the exit status of `gh workflow run` before waiting for its run. "
                "An unbounded loop spun 5 h on API rate-limit errors and never woke the session."
            )
        if any("--exit-status" not in w.group(0) for w in WATCH.finditer(text)):
            return (
                "Pass `--exit-status` to `gh run watch` and handle a non-zero exit. Without it, a rate-limit "
                "error looks the same as a finished run."
            )
    return None


def main():
    data = json.load(sys.stdin)
    if data.get("tool_name") != "Bash":
        return
    reason = violation(data.get("tool_input", {}).get("command", ""))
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
