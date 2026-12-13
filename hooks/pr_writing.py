#!/usr/bin/env python3
"""PreToolUse hook for PR and issue text.

- Bash: a PR title or body write (`gh pr create`, `gh pr edit` with a title or body flag, `gh api` writes to
  pulls) runs only inside the `pr-writer` subagent, which starts without the session's context. Other PR or issue
  title/body writes need the `pr-writing` skill loaded (read from the session transcript).
- Agent: a `pr-writer` brief is capped at 600 characters, not counting capture URL lines, so the parent passes
  facts, not its session story.
"""
import json
import os
import re
import shlex
import sys

from commit_gate import HEREDOC, transcript_lines

REPO = r"(?:(?:-R|--repo)(?:\s+|=)?\S+\s+)?"
API_WRITE = (
    r"\bgh\s+api\b(?=[^\n]*/{kind}(?:/[^/\s'\"?]+)?(?=[\s?'\"]|$))(?![^\n]*\s(?:-X|--method)[\s=]*GET\b)"
    r"(?=[^\n]*(?:\s-[fF]|\s--(?:raw-)?field\b|\s--input\b|\s(?:-X|--method)[\s=]*(?:POST|PATCH|PUT)\b))"
    r"|\bgh\s+api\s+graphql\b[^\n]*\b(?:create|update){mutation}\b"
)
WRITE = re.compile(
    rf"\bgh\s+(?:pr|issue)\s+{REPO}(?:create|edit)\b|"
    + API_WRITE.format(kind="(?:pulls|issues)", mutation="(?:PullRequest|Issue)")
)
PR_WRITE = re.compile(
    rf"\bgh\s+pr\s+{REPO}create\b|\bgh\s+pr\s+{REPO}edit\b[^\n]*\s(?:--title\b|--body\b|--body-file\b|-[tbF])|"
    + API_WRITE.format(kind="pulls", mutation="PullRequest")
)
LOADED = re.compile(r'"skill"\s*:\s*"pr-writing"|<command-name>pr-writing</command-name>')
WRITER = "pr-writer"
BRIEF_LIMIT = 600
TICKED_ISSUE_BOX = re.compile(r"^\s*- \[[xX]\] I linked any relevant issues.*$", re.M)
ISSUE_REF = re.compile(r"(?:^|[\s(])#\d+\b|/(?:issues|pull)/\d+")
# `mktemp` names: the default `tmp.XXXXXXXXXX`, or a template such as `pr-body.XXXXXX` (random suffix).
TEMP_NAME = re.compile(r"^tmp\.?[A-Za-z0-9_]{6,}(?:\.\w+)?$|\.(?=[a-z]*[A-Z0-9])[A-Za-z0-9]{6,}$")
GH_API = re.compile(r"\bgh\s+api\b")
PROSE_LIMIT = 120
# Not prose: HTML comments, the checklist and everything after it, code blocks, headings, table rows, links, URLs.
NOT_PROSE = re.compile(
    r"(?s:<!--.*?-->|^#+\s*Checklist\b.*|```.*?```)|^#.*$|^\s*\|.*$|!?\[[^\]]*\]\([^)]*\)|https?://\S+", re.M | re.I
)
BODY_HOW = (
    "Run `mktemp` alone, write the body to the path it prints with the Write tool, then pass that literal path "
    "to `--body-file` in a command of its own. If that is blocked too, report the blocker and stop."
)


def token_segments(command):
    """Split a command into its simple commands at unquoted `;`, `&`, `|`, `(`, `)`, backticks and newlines; each
    is a list of words. `url=$(gh pr create --fill)` gives `["url=$"]` and `["gh", "pr", "create", "--fill"]`.
    Skip heredoc bodies, so a python heredoc that quotes a `gh` command returns no `gh` words."""
    command = HEREDOC.sub(lambda m: f"<<{m[1]}{m[2]}", command)
    lexer = shlex.shlex(command.replace("\\\n", " "), posix=True, punctuation_chars=";&|\n()`")
    lexer.whitespace = " \t\r"
    lexer.whitespace_split = True
    lexer.commenters = ""
    try:
        tokens = list(lexer)
    except ValueError:
        return gh_commands(command.replace("\n", " ").split())
    parts = [[]]
    for token in tokens:
        if set(token) <= set(";&|\n()`"):
            parts.append([])
        else:
            parts[-1].append(token.replace("\n", " "))
    return [gh for part in parts for gh in gh_commands(part)]


def gh_commands(words):
    """Find the first word that names `gh`, also after a path, `then` or `timeout 60`, and return `["gh", ...]`
    from that word. Split the script of `bash -c '...'` and `eval '...'` again. Return `[[]]` when no word names
    `gh`. Keep a quoted string as one word, so `jq '["Bash(gh pr create:*)"]'` returns `[[]]`."""
    for i, word in enumerate(words):
        name = os.path.basename(re.sub(r"^(?:\w+=)?[($!{`]*", "", word))
        if name == "eval":
            return token_segments(" ".join(words[i + 1:]))
        if name in ("sh", "bash", "zsh", "fish") and i + 2 < len(words) and re.fullmatch(r"-\w*c\w*", words[i + 1]):
            return token_segments(words[i + 2])
        if name == "gh":
            return [["gh", *words[i + 1:]]]
    return [[]]


def segments(command):
    """`token_segments`, each simple command joined into one line."""
    return [" ".join(part) for part in token_segments(command)]


def writes_body(command):
    return any(WRITE.search(s) for s in segments(command))


def writes_pr(command):
    return any(PR_WRITE.search(s) for s in segments(command))


STACK = re.compile(r"^\s*gh\s+stack\s+(submit|link)\b(.*)")
PR_ARG = re.compile(r"^(?:\d+|https://github\.com/[^/]+/[^/]+/pull/\d+)$")
REDIRECT = re.compile(r"\d*[<>]+&?")


def opens_stack_prs(command):
    """True for `gh stack submit`, or `gh stack link` with a branch argument (each opens a PR with an auto title)."""
    for segment in segments(command):
        match = STACK.search(segment)
        if not match:
            continue
        if match[1] == "submit":
            return True
        try:
            tokens = shlex.split(match[2], comments=True)
        except ValueError:
            return True
        # Skip redirections such as `2>&1` and `> log`.
        args = [t for i, t in enumerate(tokens) if not t.startswith("-") and not REDIRECT.match(t)
                and not (i and (tokens[i - 1] in ("--base", "--remote") or REDIRECT.fullmatch(tokens[i - 1])))]
        if any(not PR_ARG.match(arg) for arg in args):
            return True
    return False


def skill_loaded(data):
    try:
        return LOADED.search("".join(transcript_lines(data))) is not None
    except (OSError, ValueError):
        return False


def body_files(command):
    """Return the `--body-file`/`-F` paths of `gh pr` writes in a command; None for a body that is not in a file."""
    paths = []
    for tokens in token_segments(command):
        if not PR_WRITE.search(" ".join(tokens)):
            continue
        if GH_API.search(" ".join(tokens)):
            return None
        values = iter(tokens)
        for flag in values:
            if flag in ("--title", "-t"):
                next(values, None)
            elif flag in ("--body-file", "-F"):
                paths.append(next(values, ""))
            elif flag.startswith("--body-file="):
                paths.append(flag.split("=", 1)[1])
            elif flag.startswith("-F"):
                paths.append(flag[2:].removeprefix("="))
            elif flag == "--body" or flag.startswith(("--body=", "-b")):
                return None
    return paths


PERF_SPEEDUP = re.compile(r"\b\d+(?:\.\d+)?x\b")
BUILD_SPEED = re.compile(r"(?i)\b(?:ci|ccache|workflows?|github actions|builds|(?:the|a)\s+(?:\w+\s+)?build|"
                         r"(?:build|compile|link) times?)\b")


def titles(command):
    """Return the `--title`/`-t` values of `gh pr` writes in a command."""
    found = []
    for tokens in token_segments(command):
        if PR_WRITE.search(" ".join(tokens)):
            values = iter(tokens)
            found += [next(values, "") for flag in values if flag in ("--title", "-t")]
            found += [t.split("=", 1)[1] for t in tokens if t.startswith("--title=")]
    return found


def title_problem(command):
    """Return a deny reason for a speedup title without the perf, ci or build type, a `perf` title about CI or
    build speed, or a `perf` title without a measured speedup such as `10x`, else None."""
    for title in titles(command):
        if re.match(r"perf\b", title) and BUILD_SPEED.search(title):
            return (f"`{title}` has a CI or build speedup. Start it with `ci:` or `build:`. Use `perf:` only for "
                    "game speed.")
        speedup = PERF_SPEEDUP.search(title) or re.search(r"\bfaster\b", title)
        if speedup and not re.match(r"(?:perf|ci|build)\b", title):
            return (f"`{title}` has a speedup. Start it with `perf:` for game speed, or with `ci:` or `build:` "
                    "for CI or build speed.")
        if re.match(r"perf\b", title) and not PERF_SPEEDUP.search(title):
            return (
                f"`{title}` names the code change. A perf title names what the player does and the measured "
                "speedup, like `perf: make waiting faster with fire nearby (up to 10x faster)`."
            )
    return None


def prose_words(body):
    return len(re.findall(r"[A-Za-z][A-Za-z'-]*", NOT_PROSE.sub("", body)))


def ticked_issue_box_without_issue(body):
    """True when the body ticks the linked-issue checkbox but links no issue or PR."""
    without_box = TICKED_ISSUE_BOX.sub("", body)
    return TICKED_ISSUE_BOX.search(body) is not None and ISSUE_REF.search(without_box) is None


def body_problem(command):
    paths = body_files(command)
    if paths is None:
        return f"Write the PR body only with `gh pr create` or `gh pr edit` and `--body-file <path>`. {BODY_HOW}"
    for path in paths:
        if path == "-":
            return f"`--body-file -` reads the body from stdin, where it cannot be checked. {BODY_HOW}"
        if re.search(r"[$`]", path) or not os.path.isabs(path):
            return f"`--body-file {path}` is not a literal absolute path. {BODY_HOW}"
        if not TEMP_NAME.search(os.path.basename(path)):
            return f"{path} is a fixed name, and parallel agents share the scratchpad. {BODY_HOW}"
        try:
            with open(path, encoding="utf-8") as f:
                body = f.read()
        except OSError:
            return f"Cannot read {path}. {BODY_HOW}"
        if not body.strip():
            return f"{path} is empty. Write the body into it first, in its own command."
        if ticked_issue_box_without_issue(body):
            return (
                f"{path} ticks the linked-issue checkbox, but the body links no issue. Untick it or link the issue."
            )
        if "fork CI" in body:
            return f"{path} labels a result `fork CI`. Name what it shows, not where it ran."
        if re.search(r"(?i)https?://\S*/[^\s/]*bars[^\s/]*\.webp\b", body):
            return (
                f"{path} links a bars-only animation. Show each scene as a game recording with a bar under each "
                "side, and put the numbers in the table."
            )
        # A size table (`2.52x (-60%)` on a line in bytes) is not a perf result; fix PRs keep the pair.
        perf = (any(re.match(r"perf\b", t) for t in titles(command))
                or any(float(m[1]) >= 1.5 for line in body.splitlines() if not BYTES.search(line)
                       for m in MEASURED_GAIN.finditer(line)))
        if perf and re.search(r"(?i)-before\.webp\b", body) and re.search(r"(?i)-after\.webp\b", body):
            return (
                f"{path} shows a perf scene as separate before and after files. Make one .webp per scene with "
                "before and after side by side and a bar under each side (`gui-capture`)."
            )
        if row := row_without_ratio(body):
            return (f"{path} compares before and after without saying how much changed: `{row}`. Add a column "
                    "with the ratio and percentage, like `2.52x (-60%)`.")
        if (rounds := re.search(r"(?i)\bmedian of (\d+)", body)) and int(rounds[1]) < 5:
            return f"{path} reports a median of {rounds[1]}. Benchmark at least 5 rounds; rerun with 5."
        if (words := prose_words(body)) > PROSE_LIMIT and "# prose-limit-exceeded" not in command:
            return (
                f"{path} has {words} words of prose; 90% of the user's own PRs stay within {PROSE_LIMIT} words. "
                "Cut it to the length of the bodies in the `pr-writing` skill's references/samples.md. If cutting "
                "would make the body unclear, append `# prose-limit-exceeded` to the command."
            )
    return None


BYTES = re.compile(r"\d\s?(?:[KMGT]i?)?B\b")
QUANTITY = re.compile(r"^`?[\d.,]+\s*[A-Za-z/%]*`?$")
RATIO = re.compile(r"\b\d+(?:\.\d+)?x \([+-]?\d+(?:\.\d+)?%\)")
SEPARATOR = re.compile(r"^:?-+:?$")


def row_without_ratio(body):
    """Return the first row of a table with `before` and `after` columns whose two cells are single quantities
    (`1712128 B`, `0.44 s`) but whose row has no ratio like `2.52x (-60%)`, else None. PR 11261 showed
    1712128 B against 679936 B and left the reader to work out the gain."""
    header = None
    for line in body.splitlines():
        if not line.strip().startswith("|"):
            header = None
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if header is None:
            header = [c.lower() for c in cells]
        elif {"before", "after"} <= set(header) and not all(SEPARATOR.match(c) for c in cells):
            before, after = header.index("before"), header.index("after")
            if (len(cells) > max(before, after) and QUANTITY.match(cells[before]) and QUANTITY.match(cells[after])
                    and not RATIO.search(line)):
                return line.strip()
    return None


PR_NUMBER = re.compile(r"(?:\bPR\s*#?|/pull/|\b[\w.-]+/[\w.-]+#)(\d+)\b")
EDIT_NUMBER = re.compile(r"\bgh\s+pr\s+edit\s+(?:\S+\s+)*?#?(\d+)\b")


def read_pr_body(data, number):
    """True when the calling agent's transcript has a Bash call that fetched the body of PR `number`: `gh pr view
    <number>` without `--json` or with `body` in it, or `gh api .../pulls/<number>`."""
    view = re.compile(rf"\bgh\s+pr\s+view\b[^|;&\n]*?(?:\s|/pull/)#?{number}\b|\bgh\s+api\s+\S*/pulls/{number}\b")
    try:
        lines = transcript_lines(data)
    except (OSError, ValueError, KeyError):
        return False
    for line in lines:
        if '"tool_use"' not in line:
            continue
        content = json.loads(line).get("message", {}).get("content", [])
        for item in content if isinstance(content, list) else []:
            command = item.get("input", {}).get("command", "") if item.get("type") == "tool_use" else ""
            if view.search(command) and ("--json" not in command or "body" in command or "gh api" in command):
                return True
    return False


def unread_body_problem(data, number):
    """Deny a body edit of PR `number` by a caller who has not fetched its current body. A brief that only said
    "patch stale parts" made the writer reword the author's own lines in PR 11261."""
    if number is None or not data.get("transcript_path") or read_pr_body(data, number):
        return None
    return (f"Fetch the current body of PR {number} first (`gh pr view {number} --json body -q .body`) and read it. "
            "Keep the author's lines; change only what the edit needs.")


ASCIINEMA = re.compile(r"https?://\S*asciinema\.org/a/")
WEBP = re.compile(r"https?://\S*\.webp\b")
# The user accepted the batch 9 PR (2026-12-08) with before/after .webp pairs of curses captures and no asciinema links.
# The user (2026-12-11): a pair only in a before/after table; 2 standalone images are one side-by-side .webp.
WEBP_PAIR = (re.compile(r"https?://\S*-before\.webp\b"), re.compile(r"https?://\S*-after\.webp\b"))
NO_VISIBLE_CHANGE = "no player-visible change"
PERF = re.compile(r"(?i)\bperf\b|\bfaster\b|\bspeedup\b|\d(?:\.\d+)?x\b")
# A batch PR carries one capture line per fixed issue; those lines do not count toward the cap.
CAPTURE_LINE = re.compile(r"(?m)^.*(?:https?://\S*asciinema\.org/a/|https?://\S*\.webp\b).*$")
CAPTURES_UNAVAILABLE = re.compile(r"(?i)\bcaptures unavailable:\s*\w")
SPEED_CLAIM = re.compile(r"(?i)\bperf\b|\bfaster\b|\bspeedup\b|\bslow|\bdips?\b|\bperformance\b"
                         r"|\bbefore\b[^\n]*?\b\d+(?:\.\d+)?\s?(?:ms|s|min)\b")
CI_ONLY = re.compile(r"(?i)\b(?:ci|build)[- ]only\b")
MEASURED_GAIN = re.compile(r"\b(\d+(?:\.\d+)?)x \(-\d+%\)")
EXISTING_PR = re.compile(r"(?i)\bPR\s*#?\d+")
# The briefs for PRs 11147 and 11149 said "Open PR from x to main" with no "base".
# The brief for PR 11164 said "Open a pull request" and named PR #8205.
# Treat both forms as a new PR.
OPENS_PR = re.compile(r"(?i)\b(?:open|create)\b[^.\n]{0,20}?\b(?:pull request|PR)\b(?!\s*#?\d)")
# PR 11201 gave "no GPU" as the reason. Run the capture outside the sandbox or ask the user instead.
MACHINE_REASON = re.compile(r"(?i)\bcaptures unavailable:[^\n.;]*?(?:\bgpu\b|sandbox|/dev/dri|systemd|gamescope|vulkan)")
MACHINE_CAPTURES = (
    "Use `captures unavailable` only when you cannot set up the scene (no save, no reliable repro). For a GPU, "
    "sandbox or systemd problem, run the capture outside the sandbox (`gui-capture`) or ask the user."
)
NOTES_FILE = re.compile(r"(?:^|\s)/\S+\.(?:md|txt)\b")
DICTATED = re.compile(r"(?i)\badd\s+(?:one\s+|a\s+|an\s+)?(?:short\s+)?(?:line|sentence|note|paragraph)\b")
NO_CAPTURES = (
    "A `pr-writer` brief needs before/after capture URLs (asciinema.org link and animated .webp; .webp alone only "
    f"for a tiles capture, a side-by-side capture, or a -before.webp/-after.webp pair in a before/after table) with what each shows, the words `{NO_VISIBLE_CHANGE}` when the player sees nothing new, "
    "or `captures unavailable: <reason>` when no capture can be made (no save, no reliable repro)."
)


def lacks_captures(tool_input):
    prompt = tool_input.get("prompt", "")
    return (tool_input.get("subagent_type") == WRITER
            and not ASCIINEMA.search(prompt) and not (WEBP.search(prompt) and re.search(r"(?i)\btiles\b", prompt))
            and not (WEBP.search(prompt) and re.search(r"(?i)\bside by side\b", prompt))
            and not (all(pattern.search(prompt) for pattern in WEBP_PAIR) and re.search(r"(?i)\btable\b", prompt))
            and NO_VISIBLE_CHANGE not in prompt.lower() and not CAPTURES_UNAVAILABLE.search(prompt))


def opens_pr(prompt):
    return bool(OPENS_PR.search(prompt) or (re.search(r"\bbase\b", prompt) and not EXISTING_PR.search(prompt)))


def brief_warning(tool_input):
    """Return a warning for a brief that edits an existing PR without captures, else None."""
    return NO_CAPTURES if lacks_captures(tool_input) and EXISTING_PR.search(tool_input["prompt"]) else None


def brief_problem(tool_input):
    """Return a deny reason for an over-long `pr-writer` brief or a new-PR brief without captures, else None."""
    prompt = tool_input.get("prompt", "")
    if tool_input.get("subagent_type") != WRITER:
        return None
    if tool_input.get("model", "opus") != "opus":
        return f"Run `{WRITER}` on its own model: leave out `model` (or pass `opus`)."
    if lacks_captures(tool_input) and opens_pr(prompt):
        return NO_CAPTURES
    if MACHINE_REASON.search(prompt):
        return MACHINE_CAPTURES
    if (not EXISTING_PR.search(prompt) and SPEED_CLAIM.search(prompt)
            and not any(float(m.group(1)) > 1 for m in MEASURED_GAIN.finditer(prompt))):
        return ("A brief that names a slowdown or a speed gain needs the measured speedup in the brief, like "
                "`1.20x (-17%)`. Without a measured gain, leave the speed out and give only the behavior the change "
                "fixes.")
    if NO_VISIBLE_CHANGE in prompt.lower() and PERF.search(prompt) and not CI_ONLY.search(prompt):
        return (f"A faster game is a player-visible change: replace `{NO_VISIBLE_CHANGE}` with before/after "
                "captures of each benchmarked scene (gui-capture: one animated .webp per scene, wait bars).")
    if NOTES_FILE.search(prompt):
        return (
            f"A `{WRITER}` brief cannot point to a notes file: it carries the session story past the "
            f"{BRIEF_LIMIT}-character cap. Put the few facts a reviewer needs in the brief itself."
        )
    if DICTATED.search(prompt):
        return (
            "A `pr-writer` brief gives facts, never sentences to add. Name the fact; the writer decides whether a "
            "reviewer with minutes to spare needs it."
        )
    if len(CAPTURE_LINE.sub("", prompt)) <= BRIEF_LIMIT:
        return None
    return (
        f"A `{WRITER}` brief must stay within {BRIEF_LIMIT} characters, not counting lines with capture URLs: repo, "
        "PR number or branch and base, linked issues, capture URLs with what each shows, and the local test result. "
        "Leave out the session story."
    )


def deny_reason(data):
    tool_input = data.get("tool_input", {})
    if data.get("tool_name") == "Agent":
        prompt = tool_input.get("prompt", "")
        number = PR_NUMBER.search(prompt)
        return brief_problem(tool_input) or (
            unread_body_problem(data, number[1]) if tool_input.get("subagent_type") == WRITER and number
            and not opens_pr(prompt) else None)
    if data.get("tool_name") != "Bash":
        return None
    command = tool_input.get("command", "")
    if opens_stack_prs(command):
        return (
            "`gh stack submit` and `gh stack link <branch>` open PRs titled with the branch name and the bare "
            f"template body. Open each PR through the `{WRITER}` agent first, then run "
            "`gh stack link --base <base> <PR numbers>`."
        )
    if writes_pr(command):
        if data.get("agent_type") == WRITER:
            edit = EDIT_NUMBER.search(command)
            return (title_problem(command) or body_problem(command)
                    or (unread_body_problem(data, edit[1]) if edit and body_files(command) else None))
        return (
            f"Write PR titles and bodies only through the `{WRITER}` agent: Agent with subagent_type `{WRITER}` and a "
            f"brief within {BRIEF_LIMIT} characters. Do not reach the same effect through another command."
        )
    if writes_body(command) and not skill_loaded(data):
        return (
            "Load the `pr-writing` skill before writing an issue title or body, then retry. "
            "If a command is blocked, report the blocker; do not reach the same effect through another command."
        )
    return None


def main():
    data = json.load(sys.stdin)
    reason = deny_reason(data)
    warning = brief_warning(data.get("tool_input", {})) if data.get("tool_name") == "Agent" else None
    if warning and not reason:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "additionalContext": warning}}))
    if reason:
        print(json.dumps({
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "deny",
                "permissionDecisionReason": reason,
            }
        }))


if __name__ == "__main__":
    main()
