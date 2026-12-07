#!/usr/bin/env python3
"""Stop hook: block a final reply that leaves authorized work for later.

The model kept ending long tasks with "remaining work" lists and "next session" plans for work nothing blocked
(2026-11-29: 8 of 10 requested captures skipped and reported as blocked by a hook). The first stop with such a
phrase is blocked; the second passes, so a real blocker (a user decision, missing access) can still be reported.
"""
import json
import re
import sys

from korean_reply import final_texts

DEFERRAL = re.compile(
    r"다음\s*세션|(?:다음\s*번에|나중에)\s*(?:하(?!면)|(?:진행|처리|확인)(?!하?면))|후속\s*작업(?!\s*:?\s*(?:(?:[은는이가도]|들[은이]?)\s*)?(?:없|남지\s*않))|"
    r"남은\s*(?:일|작업)(?:[은는이가](?=\s))?(?![가-힣])(?!\s*:?\s*(?:0\s*건|없))|"
    r"지시를?\s*주시면|말씀해\s*주시면\s*(?:그에\s*따라|진행|이어)|"
    r"(?:이어갈지|재현할지|계속할지)[^\n]{0,40}(?:말씀|정해\s*주시면|알려\s*주시면)|"
    r"(?:재현을?|작업을?)\s*이어갈게요|"
    r"(?i:next session|follow-up (?:work|task|session)|later session|remaining(?: work)?:(?!\s*(?:0|none)\b))"
)
CONFIRMED_CLAIM = re.compile(
    r"원인\s*\([^)]*확인|원인\s*확인|재현\s*확인|원인\s*커밋|원인으로\s*확정|"
    r"(?i:root\s+cause\s+confirmed|repro\s+confirmed|caused\s+by\s+#)"
)
STILL_RUNNING = re.compile(
    r"돌고\s*있는\s*작업|테스트로\s*확인하고\s*있|기다리는\s*중|결과가\s*나오면|빌드하고\s*있|"
    r"bisect[^\n]{0,30}돌립|red-green[^\n]{0,30}확인|"
    r"(?i:still\s+running|waiting\s+for[^\n]{0,30}(?:test|build|bisect|ci))"
)
# Skip inline code, code blocks and double-quoted text. A reply quotes example phrases there.
CODE = re.compile(r"```.*?(?:```|$)|`[^`\n]*`|(?<!\w)\"[^\"\n]*\"|“[^”\n]*”", re.S)
CI_WATCH_CMD = re.compile(r"\bgh\s+(?:pr\s+checks|run\s+watch)\b")
TASK_NOTIF_ID = re.compile(r"<tool-use-id>([^<]+)</tool-use-id>")


def has_pending_background_job(data):
    """True when a non-CI-watch background Bash job in the transcript has no task-notification yet."""
    pending = set()
    with open(data["transcript_path"], encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            obj = json.loads(line)
            if not isinstance(obj, dict):
                continue
            msg = obj.get("message")
            if not isinstance(msg, dict):
                continue
            content = msg.get("content")
            if not isinstance(content, list):
                continue
            if obj.get("type") == "assistant":
                for c in content:
                    if not isinstance(c, dict) or c.get("type") != "tool_use" or c.get("name") != "Bash":
                        continue
                    inp = c.get("input") or {}
                    cmd = inp.get("command", "")
                    if inp.get("run_in_background") and not CI_WATCH_CMD.search(cmd) and c.get("id"):
                        pending.add(c["id"])
            elif obj.get("type") == "user":
                for c in content:
                    if isinstance(c, dict) and c.get("type") == "text":
                        for tid in TASK_NOTIF_ID.findall(c.get("text", "")):
                            pending.discard(tid)
    return bool(pending)


def main():
    try:
        data = json.load(sys.stdin)
        if data.get("stop_hook_active") or not data.get("transcript_path"):
            return
        cleaned = [CODE.sub("", text) for text in final_texts(data)]
        deferred = any(DEFERRAL.search(text) for text in cleaned)
        has_claim = any(CONFIRMED_CLAIM.search(text) for text in cleaned)
        premature = has_claim and (any(STILL_RUNNING.search(text) for text in cleaned) or has_pending_background_job(data))
    except (ValueError, AttributeError, TypeError, OSError):
        return
    if premature:
        print(json.dumps({
            "decision": "block",
            "reason": "Do not claim a confirmed root cause, repro, or fix while its build/test/bisect/CI check is still running. "
                      "Wait for the check to finish, or report ONLY unit status and label any unrun hypothesis as unverified.",
        }))
        return
    if deferred:
        print(json.dumps({
            "decision": "block",
            "reason": "The reply leaves work unfinished or stops to ask for re-confirmation. "
                      "Finish every authorized item now. Stop without finishing only when an external blocker "
                      "outside your control prevents it (cost, time, effort, or context are not blockers).",
        }))


if __name__ == "__main__":
    main()
