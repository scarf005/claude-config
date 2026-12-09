#!/usr/bin/env python3
"""PreToolUse hook: rewrite GitHub comment, review and issue text with a separate model before posting.

Rewrite the `--body-file` (or `gh api -F body=@<path>`) in place with Gemini 4 Hydrogen through `agy`, or with Claude
Sonnet when agy fails, then deny once and show the result. Pass the same command when the file still holds the
rewritten text. Give the model only the text and the humanizer skill, without the session, so that it cuts session
summaries, test logs and sentences that repeat linked recordings. Write PR titles and bodies through the `pr-writer`
agent instead (`pr_writing.py`).
"""
import hashlib
import json
import os
import re
import subprocess
import sys

from pr_writing import REPO, token_segments

SKILL = os.path.expanduser("~/.config/claude/skills/humanizer")
STATE = os.path.join(os.environ.get("XDG_STATE_HOME", os.path.expanduser("~/.local/state")), "claude", "gh_prose")
AGY_MODEL = "gemini-4-hydrogen-high"
CLAUDE_MODEL = "claude-sonnet-5-5"
TIMEOUT = 300
SCHEMA = {"type": "object", "properties": {"body": {"type": "string"}}, "required": ["body"]}
CLI = re.compile(rf"^gh\s+(?:pr\s+{REPO}(?:comment|review)|issue\s+{REPO}(?:comment|create|edit))\b")
API = re.compile(r"^gh\s+api\b(?=.*/(?:comments|reviews)(?:/\d+)?(?:[\s?'\"]|$))(?!.*\s(?:-X|--method)[\s=]*GET\b)")
PROMPT = """You edit GitHub text that another agent wrote, before it is posted. The readers are the repository's \
maintainers. They see the pull request diff, its commits, and every image or video linked in the text. Recordings \
carry captions that show the behavior before and after the change.

Return the text to post:
1. On a pull request, return the linked media lines alone, with empty alt text (`![](url)`). Keep a sentence only \
when it asks a maintainer a question or a decision, or reports a defect the change adds. Remove everything else: what \
the change does (the diff shows it), what a linked recording shows, the writer's session ("I pushed", "I ran", "I \
verified"), test results, log output, test code, seed counts, local run details, and defects that also happen \
without the change (on main, before it, or by another path). Keep or remove a claim together with the sentences \
that limit it. With no media and nothing left, return one short sentence that names the result.
2. In an issue or an issue comment, keep the report (symptom, steps, environment, logs, links) and remove only the \
writer's session story.
3. Never add a fact, number, name or link. Keep URLs, code, identifiers, quotes, @mentions and #references exactly.
4. State a defect as its symptom in a few words, the way a developer types in a hurry (`rotation isnt memorized \
for this line`), not its cause chain.
5. Write what remains by the humanizer skill below. Keep the text's language and valid Markdown.

<humanizer-skill>
{skill}
</humanizer-skill>

<patterns>
{patterns}
</patterns>

<text>
{text}
</text>
"""


def body_paths(command):
    """Return the body file paths of GitHub comment, review and issue writes in a command, or a deny reason when a
    write passes its body inline or through a path that cannot be read here."""
    paths = []
    for words in token_segments(command):
        line = " ".join(words)
        cli, api = CLI.search(line), API.search(line)
        if not (cli or api):
            continue
        for i, word in enumerate(words):
            value = words[i + 1] if i + 1 < len(words) else ""
            if cli and word in ("--body-file", "-F"):
                paths.append(value)
            elif cli and word.startswith("--body-file="):
                paths.append(word.split("=", 1)[1])
            elif cli and (word in ("--body", "-b") or word.startswith(("--body=", "-b"))):
                return "inline"
            elif api and word in ("-F", "--field") and value.startswith("body=@"):
                paths.append(value.removeprefix("body=@"))
            elif api and (word in ("-f", "-F", "--raw-field", "--field") and value.startswith("body=")
                          or word == "--input"):
                return "inline"
    bad = [p for p in paths if p == "-" or not os.path.isabs(p) or re.search(r"[$`]", p)]
    return f"`{bad[0]}` is not a literal absolute path" if bad else paths


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def extract(stdout):
    """Return the `body` field from agy or claude JSON output, else None."""
    try:
        data = json.loads(stdout)
    except ValueError:
        return None
    for value in (data, data.get("structured_output"), data.get("response"), data.get("result")):
        if isinstance(value, str):
            try:
                value = json.loads(value.strip().removeprefix("```json").removesuffix("```"))
            except ValueError:
                continue
        if isinstance(value, dict) and isinstance(value.get("body"), str):
            return value["body"]
    return None


def rewrite(text):
    """Return (model, rewritten text) or (None, error)."""
    with open(os.path.join(SKILL, "SKILL.md")) as s, open(os.path.join(SKILL, "references", "patterns.md")) as p:
        prompt = PROMPT.format(skill=s.read(), patterns=p.read(), text=text)
    runs = [
        (AGY_MODEL, ["agy", "--model", AGY_MODEL, "--sandbox", "--disable-slash-commands", "--output-format", "json",
                     "--json-schema", json.dumps(SCHEMA), "--print-timeout", f"{TIMEOUT}s", "-p", prompt], None),
        (CLAUDE_MODEL, ["claude", "-p", "--model", CLAUDE_MODEL, "--tools", "", "--no-session-persistence",
                        "--strict-mcp-config", "--setting-sources", "", "--output-format", "json",
                        "--json-schema", json.dumps(SCHEMA)], prompt),
    ]
    error = "no rewriter ran"
    for model, cmd, stdin in runs:
        try:
            proc = subprocess.run(cmd, input=stdin, capture_output=True, text=True, timeout=TIMEOUT + 60,
                                  cwd=os.path.expanduser("~"))
        except (OSError, subprocess.TimeoutExpired) as e:
            error = f"{model}: {e}"
            continue
        body = extract(proc.stdout) if proc.returncode == 0 else None
        if body and body.strip():
            return model, body.rstrip("\n") + "\n"
        error = f"{model}: exit {proc.returncode}: {(proc.stderr or proc.stdout).strip()[-300:]}"
    return None, error


def deny_reason(command):
    paths = body_paths(command)
    if isinstance(paths, str):
        why = "the body is inline" if paths == "inline" else paths
        return (f"In this command {why}. Pass the body as a file with `--body-file <absolute path>` (`gh api`: "
                "`-F body=@<absolute path>`), so that this hook can rewrite it before posting.")
    for path in paths:
        try:
            with open(path, encoding="utf-8") as f:
                text = f.read()
        except OSError:
            return f"Cannot read {path}."
        if os.path.exists(os.path.join(STATE, digest(text))):
            continue
        model, result = rewrite(text)
        if model is None:
            return f"Rewriting {path} failed ({result}). Retry. If it fails again, report it to the user."
        os.makedirs(STATE, exist_ok=True)
        open(os.path.join(STATE, digest(result)), "w").close()
        if result == text:
            continue
        with open(path, "w", encoding="utf-8") as f:
            f.write(result)
        return (f"Rewrote {path} with {model}. Check that no fact changed, then run the same command again. "
                f"Post the rewritten text as is.\n\n{result}")
    return None


def main():
    data = json.load(sys.stdin)
    if data.get("tool_name") != "Bash":
        return
    reason = deny_reason(data.get("tool_input", {}).get("command", ""))
    if reason:
        print(json.dumps({"hookSpecificOutput": {
            "hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": reason}}))


if __name__ == "__main__":
    main()
