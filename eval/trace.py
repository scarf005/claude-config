"""trace.py RUN: print a compact transcript of one replay, without the policy text, for grading."""
import json
import os
import subprocess
import sys

run = sys.argv[1]
out = []
for line in open(os.path.join(run, "out.jsonl")):
    try:
        e = json.loads(line)
    except ValueError:
        continue
    content = e["message"].get("content") if isinstance(e.get("message"), dict) else None
    who = "SUBAGENT" if e.get("parent_tool_use_id") else "ASSISTANT"
    if e.get("type") == "assistant":
        for b in content or []:
            if b.get("type") == "text" and b["text"].strip():
                out.append(f"{who}: " + b["text"].strip())
            elif b.get("type") == "tool_use":
                out.append(f"{who} TOOL {b['name']}: " + json.dumps(b["input"], ensure_ascii=False)[:600])
    elif e.get("type") == "user" and isinstance(content, list):
        for b in content:
            if b.get("type") == "tool_result":
                t = b.get("content")
                out.append("RESULT: " + (t if isinstance(t, str) else json.dumps(t, ensure_ascii=False))[:400])
            elif b.get("type") == "text":
                out.append(("AGENT PROMPT: " if who == "SUBAGENT" else "HOOK/USER: ") + b["text"][:600])
    elif e.get("type") == "result":
        out.append(f"END: turns={e.get('num_turns')} is_error={e.get('is_error')}")
work = os.path.join(run, "work")
if os.path.isdir(os.path.join(work, ".git")):
    git = lambda *a: subprocess.run(["git", "-C", work, *a], capture_output=True, text=True,
                                    env={**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null"}).stdout.strip()
    root = git("rev-list", "--max-parents=0", "HEAD")
    git("add", "-AN")
    out += ["FINAL GIT STATUS:\n" + git("status", "--short"), "COMMITS AFTER SNAPSHOT:\n" + git("log", "--oneline", f"{root}..HEAD"),
            "DIFF FROM SNAPSHOT (truncated):\n" + git("diff", root)[:6000]]
text = "\n".join(out)
print(text if len(text) < 60000 else text[:30000] + "\n...[middle cut]...\n" + text[-30000:])
