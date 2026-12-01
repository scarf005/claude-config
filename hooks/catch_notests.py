#!/usr/bin/env python3
"""PreToolUse hook: deny Catch2 test runs (cata_test) that would exit 0 when the filter matches nothing.

A malformed test spec (e.g. a name wildcard followed by a tag exclusion) selects no tests, and Catch2
then exits 0, which reads as a pass. `-w NoTests` makes such a run fail. Checks the command and any
script file it names.
"""
import json
import re
import sys

from private_profile import READERS, program, script_texts, shell_commands

RUN = re.compile(r"\S*/cata_test[-\w]*(?=\s|$)")
SKIP = re.compile(r"--target|--list|\b(?:cp|ls|mv|stat|file|du|install|objdump|nm|readelf|ldd)\s|systemctl|gio trash|tmp-rm")
NOTESTS = re.compile(r"(?:-w|--warn)\s+NoTests")
FOR = re.compile(r"^\s*for\s+(\w+)\s+in\s")


def violation(command):
    runs = [part for part in shell_commands(command) if program(part) not in READERS]
    for text in [command, *(script for part in runs for script in script_texts(part))]:
        parts = [part for part in shell_commands(text) if program(part) not in READERS]
        for part in parts:
            if not RUN.search(part) or SKIP.search(part):
                continue
            # `for t in a/cata_test b/cata_test-tiles; do $t ...` runs each listed binary as `$t`.
            loop = FOR.match(part)
            checked = [p for p in parts if program(p) in {f"${loop[1]}", f"${{{loop[1]}}}"}] if loop else [part]
            if bad := next((p for p in checked if not NOTESTS.search(p)), None):
                return bad
    return None


def main():
    data = json.load(sys.stdin)
    if data.get("tool_name") != "Bash":
        return
    line = violation(data.get("tool_input", {}).get("command", ""))
    if line is None:
        return
    reason = (
        "Catch2 exits 0 when a test filter matches nothing. Add `-w NoTests` to every cata_test run "
        f"(offending line: {line.strip()[:200]})."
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
