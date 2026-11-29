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
    r"(?i:next session|follow-up (?:work|task|session)|later session|remaining(?: work)?:(?!\s*(?:0|none)\b))"
)
# Skip inline code, code blocks and double-quoted text. A reply quotes example phrases there.
CODE = re.compile(r"```.*?(?:```|$)|`[^`\n]*`|(?<!\w)\"[^\"\n]*\"|“[^”\n]*”", re.S)


def main():
    try:
        data = json.load(sys.stdin)
        if data.get("stop_hook_active") or not data.get("transcript_path"):
            return
        deferred = any(DEFERRAL.search(CODE.sub("", text)) for text in final_texts(data))
    except (ValueError, AttributeError, TypeError, OSError):
        return
    if deferred:
        print(json.dumps({
            "decision": "block",
            "reason": "The reply leaves work for later. Do every remaining authorized item now. Report an item "
                      "as not done only when its blocker is outside your control (a user decision, missing "
                      "access, a denied command), and name that blocker; cost, time and context are not blockers.",
        }))


if __name__ == "__main__":
    main()
