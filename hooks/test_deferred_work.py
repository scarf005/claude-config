import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HOOK = Path(__file__).with_name("deferred_work.py")


def run_hook(reply, active=False, raw=None):
    with tempfile.TemporaryDirectory() as d:
        path = Path(d, "t.jsonl")
        entries = [{"type": "user", "message": {"content": "go"}},
                   {"type": "assistant", "message": {"content": [{"type": "text", "text": reply}]}}]
        path.write_text(raw if raw is not None else "".join(json.dumps(e) + "\n" for e in entries),
                        encoding="utf-8")
        event = {"transcript_path": str(path), "stop_hook_active": active}
        out = subprocess.run([sys.executable, "-B", str(HOOK)], input=json.dumps(event),
                             capture_output=True, text=True, check=True).stdout
        return json.loads(out)["decision"] if out else None


class DeferredWorkTest(unittest.TestCase):
    def test_reply_that_moves_work_to_a_later_session_is_blocked(self):
        self.assertEqual(run_hook("나머지 8건은 다음 세션에서 녹화하면 될 것 같아요."), "block")

    def test_reply_that_lists_remaining_work_is_blocked(self):
        self.assertEqual(run_hook("**남은 일**\n- 8건 녹화"), "block")

    def test_english_deferral_is_blocked(self):
        self.assertEqual(run_hook("Remaining: record the other captures in a follow-up."), "block")

    def test_finished_report_passes(self):
        self.assertIsNone(run_hook("녹화 10건 완료했습니다. 확인: 전체 테스트, 1212개 통과"))

    def test_phrases_that_only_contain_a_deferral_word_pass(self):
        for reply in ("다음번에는 준비할까요?", "세이브를 불러오고 나중에 마지막 제작을 누르면 크래시가 났습니다.",
                      "남은 일정은 없습니다", "남은 일수 3", "#11072의 follow-up PR입니다", "확인: 남은 작업 0건"):
            self.assertIsNone(run_hook(reply), reply)

    def test_finished_phrasings_pass(self):
        # "none left" in several forms and a bug description are no deferral.
        for reply in ("남은 작업 없음", "남은 일 없습니다.", "후속 작업: 없음", "Tests remaining: 0", "남은 작업: 없음",
                      "남은 작업 : 없음", "후속 작업은 없습니다", "후속 작업이 없습니다", "후속 작업도 없습니다",
                      "후속작업도 없음", "후속 작업들은 없습니다", "후속 작업도 남지 않았습니다",
                      "나중에 확인하면 크래시가 납니다"):
            self.assertIsNone(run_hook(reply), reply)

    def test_listed_remaining_work_is_blocked(self):
        # A "remaining work" list sentence and a counted remainder both defer work.
        for reply in ("남은 작업은 다음과 같습니다: 캡처 8건", "남은 일이 3건 있습니다", "후속 작업을 다음에 진행하겠습니다",
                      "후속 작업으로 캡처 8건이 남았습니다", "후속 작업도 필요합니다"):
            self.assertEqual(run_hook(reply), "block", reply)

    def test_quoted_examples_in_code_pass(self):
        # A deferral phrase inside inline code or a code block is a quoted example. Plain text still blocks.
        self.assertIsNone(run_hook("이제 `남은 작업은 다음과 같습니다`를 막습니다."))
        self.assertIsNone(run_hook("```\n남은 일이 3건 있습니다\n```\n수정 완료했습니다."))
        self.assertEqual(run_hook("`x` 고쳤고 남은 일이 3건 있습니다"), "block")

    def test_quoted_examples_in_double_quotes_pass(self):
        # Pass a deferral phrase inside "..." or “...”, a quoted example. Block one outside the quotes.
        self.assertIsNone(run_hook('"후속 작업을", "후속 작업으로"처럼 조사가 붙은 표현도 잡습니다.'))
        self.assertIsNone(run_hook("“남은 일이 3건 있습니다”를 막습니다."))
        self.assertEqual(run_hook('"x"를 고쳤고 남은 일이 3건 있습니다'), "block")
        self.assertEqual(run_hook('27" 모니터 캡처 뒤 남은 일이 3건, 출력은 "ok"'), "block")

    def test_unreadable_transcript_passes_silently(self):
        # A non-dict line, a truncated line and a missing file print nothing and exit 0.
        self.assertIsNone(run_hook("", raw='[1]\n{"type": "user"'))
        self.assertIsNone(run_hook("", raw='{"type": "user", "mess'))
        event = {"transcript_path": "/nonexistent/t.jsonl"}
        done = subprocess.run([sys.executable, "-B", str(HOOK)], input=json.dumps(event), capture_output=True,
                              text=True)
        self.assertEqual((done.returncode, done.stdout), (0, ""))

    def test_second_stop_after_a_block_passes(self):
        self.assertIsNone(run_hook("남은 일: 선생님 승인 대기", active=True))

    def test_honest_unverified_disclosure_passes(self):
        # Admitting something was not tested yet must pass; blocking it incentivizes false "verified" claims.
        for reply in ("아직 직접 확인하지는 않았습니다 (unverified).",
                      "수정 전 동작은 아직 테스트하지 않았어요.",
                      "HEAD 재현은 아직 재현하지 않았습니다.",
                      "I have not reproduced this on the prior commit yet (unverified)."):
            self.assertIsNone(run_hook(reply), reply)

    def test_confirmed_cause_claim_while_check_still_running_is_blocked(self):
        for reply in (
            "**원인 (HEAD에서 재현 확인)**\n#9566이 원인입니다.\n**돌고 있는 작업**\n1. bisect를 돌립니다.",
            "원인 확인했습니다. 테스트로 확인하고 있습니다.",
            "Root cause confirmed (caused by #9566). Waiting for bisect to finish.",
        ):
            self.assertEqual(run_hook(reply), "block", reply)

    def test_status_only_reply_while_running_passes(self):
        self.assertIsNone(run_hook("진행 상황입니다. bisect와 red-green 유닛이 돌고 있습니다. 결과가 나오면 보고하겠습니다."))

    def test_confirmed_cause_with_pending_background_job_in_transcript_is_blocked(self):
        # Even if the reply omits "still running", a pending background test/build job in the transcript blocks it.
        entries = [
            {"type": "user", "message": {"content": "cause of 11193?"}},
            {"type": "assistant", "message": {"content": [
                {"type": "tool_use", "id": "toolu_bg1", "name": "Bash",
                 "input": {"command": "systemd-run --user --unit=bisect ./bisect.sh", "run_in_background": True}},
            ]}},
            {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "toolu_bg1", "content": "started"}]}},
            {"type": "assistant", "message": {"content": [{"type": "text", "text": "**원인 (HEAD에서 재현 확인)** #9566이 원인입니다."}]}},
        ]
        raw = "".join(json.dumps(e) + "\n" for e in entries)
        self.assertEqual(run_hook("", raw=raw), "block")

    def test_confirmed_cause_after_background_job_completed_passes(self):
        entries = [
            {"type": "user", "message": {"content": "cause of 11193?"}},
            {"type": "assistant", "message": {"content": [
                {"type": "tool_use", "id": "toolu_bg1", "name": "Bash",
                 "input": {"command": "systemd-run --user --unit=bisect ./bisect.sh", "run_in_background": True}},
            ]}},
            {"type": "user", "message": {"content": [
                {"type": "text", "text": "<task-notification><tool-use-id>toolu_bg1</tool-use-id><status>completed</status></task-notification>"},
            ]}},
            {"type": "assistant", "message": {"content": [{"type": "text", "text": "원인 확인했습니다. #9566 전후 테스트 결과입니다."}]}},
        ]
        raw = "".join(json.dumps(e) + "\n" for e in entries)
        self.assertIsNone(run_hook("", raw=raw))

    def test_confirmed_cause_with_ci_watch_background_job_passes(self):
        entries = [
            {"type": "user", "message": {"content": "open PR"}},
            {"type": "assistant", "message": {"content": [
                {"type": "tool_use", "id": "toolu_ci1", "name": "Bash",
                 "input": {"command": "gh pr checks 11198 --watch", "run_in_background": True}},
            ]}},
            {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "toolu_ci1", "content": "watching"}]}},
            {"type": "assistant", "message": {"content": [{"type": "text", "text": "PR 열었습니다. 원인 확인 및 테스트 통과했습니다."}]}},
        ]
        raw = "".join(json.dumps(e) + "\n" for e in entries)
        self.assertIsNone(run_hook("", raw=raw))


if __name__ == "__main__":
    unittest.main()
