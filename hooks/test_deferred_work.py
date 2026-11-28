import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HOOK = Path(__file__).with_name("deferred_work.py")


def run_hook(reply, active=False):
    with tempfile.TemporaryDirectory() as d:
        path = Path(d, "t.jsonl")
        entries = [{"type": "user", "message": {"content": "go"}},
                   {"type": "assistant", "message": {"content": [{"type": "text", "text": reply}]}}]
        path.write_text("".join(json.dumps(e) + "\n" for e in entries), encoding="utf-8")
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

    def test_second_stop_after_a_block_passes(self):
        self.assertIsNone(run_hook("남은 일: 선생님 승인 대기", active=True))


if __name__ == "__main__":
    unittest.main()
