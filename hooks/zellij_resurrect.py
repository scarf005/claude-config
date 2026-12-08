#!/usr/bin/env python3
"""SessionStart hook for Claude Code and agy: make zellij resurrect the pane into the current session.

Usage: zellij_resurrect.py claude|agy, with the hook event JSON on stdin.
Zellij records only the agent's argv, so a pane started with a bare `claude` comes back empty.
Each session start sets the pane's resurrect command to resume that session, so /clear and /resume
move it to the new session. Print-mode runs and agy subagent conversations keep the pane's command.
"""
import json
import os
import subprocess
import sys

PRINT_FLAGS = {"-p", "--print", "--prompt"}
RESUME = {
    "claude": ("session_id", "--resume"),
    "agy": ("conversationId", "--conversation"),
}


def resurrect_command(agent, event, argv):
    key, flag = RESUME[agent]
    session_id = event.get(key)
    if not session_id or PRINT_FLAGS.intersection(argv):
        return None
    if agent == "agy" and event.get("rootConversationId", session_id) != session_id:
        return None
    return [agent, flag, session_id]


def agent_process(agent):
    """The pid and argv of the nearest ancestor process running the agent."""
    pid = os.getppid()
    while pid > 1:
        with open(f"/proc/{pid}/cmdline", "rb") as f:
            argv = [arg.decode(errors="replace") for arg in f.read().split(b"\0") if arg]
        if argv and os.path.basename(argv[0]) == agent:
            return pid, argv
        with open(f"/proc/{pid}/stat") as f:
            pid = int(f.read().rsplit(")", 1)[1].split()[1])
    return None, []


def main():
    agent = sys.argv[1]
    event = json.load(sys.stdin)
    if agent == "agy":
        print("{}")
    if not os.environ.get("ZELLIJ_PANE_ID"):
        return
    pid, argv = agent_process(agent)
    command = resurrect_command(agent, event, argv) if pid else None
    if command is None:
        return
    cwd = os.readlink(f"/proc/{pid}/cwd")
    subprocess.run(
        ["zellij", "action", "set-resurrect-command", "--cwd", cwd, "--", *command],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5,
    )


if __name__ == "__main__":
    main()
