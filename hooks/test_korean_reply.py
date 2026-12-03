import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from korean_reply import has_contrast, is_english

HOOK = Path(__file__).with_name("korean_reply.py")
STICKER = "/home/scarf/사진/corn/에리콘 DX/025.png"
ENGLISH = f"""Partly. The tests cover appended payloads and unrelated bytes. They don't test a real foreign file renamed to `.mo`, such as an ELF, a shell script or a ZIP.

**Covered**
- **Appended payload:** `MZ payload` after a valid catalog fails (`test_trailing_bytes_fail`).

**Not covered**
- **Foreign file types:** the code rejects them through the magic-number check, but no test feeds one.
- **Polyglot files:** a `.mo` that is also valid as another format.

I can add tests for the foreign-header, hostile-offset and polyglot cases.

{STICKER}"""
KOREAN = f"""찾아봤는데 `parse_mo`는 `test_trailing_bytes_fail`에서 MZ payload 뒤 바이트를 거부한다요.
`validate_mo.py`의 `validate` 함수가 magic number와 offset table을 검사한다요.

{STICKER}"""


def run_hook(transcript, last=None):
    with tempfile.TemporaryDirectory() as d:
        path = Path(d, "t.jsonl")
        path.write_text("".join(json.dumps(e) + "\n" for e in transcript), encoding="utf-8")
        event = {"transcript_path": str(path), "stop_hook_active": False}
        if last is not None:
            event["last_assistant_message"] = last
        return subprocess.run([sys.executable, "-B", str(HOOK)], input=json.dumps(event),
                              capture_output=True, text=True, check=True).stdout


def user(text):
    return {"type": "user", "message": {"content": text}}


def assistant(text):
    return {"type": "assistant", "message": {"content": [{"type": "text", "text": text}]}}


class IsEnglish(unittest.TestCase):
    def test_english_reply_with_hangul_sticker_path_is_english(self):
        self.assertTrue(is_english(ENGLISH))

    def test_korean_reply_with_sticker_path_is_korean(self):
        self.assertFalse(is_english(KOREAN))

    def test_korean_reply_with_many_identifiers_is_korean(self):
        self.assertFalse(is_english("`foo_bar`, `baz_qux`, `parse_mo`, `validate` 함수를 고쳤다요."))

    def test_korean_line_with_config_values_is_korean(self):
        self.assertFalse(is_english("3. 학습: dim 64 / alpha 32, lr 1e-4, batch 4, 12 epoch, 3 epoch마다 저장해요."))

    def test_korean_line_quoting_english_ui_label_is_korean(self):
        self.assertFalse(is_english('  - fork PR에서 "Allow edits by maintainers"가 꺼져 있으면 경고해요.'))

    def test_text_with_four_hangul_words_is_korean_despite_english_quote(self):
        self.assertFalse(is_english("세션 답변에 이 문장이 있어요. Let me look at the previews side by side."))

    def test_english_text_with_three_hangul_words_is_english(self):
        self.assertTrue(is_english("Let me look at the previews side by side. 확인 해요 네"))


class Main(unittest.TestCase):
    def test_blocks_last_assistant_message_missing_from_transcript(self):
        self.assertIn('"block"', run_hook([user("q")], last=ENGLISH))

    def test_blocks_english_reply_in_transcript(self):
        self.assertIn('"block"', run_hook([user("q"), assistant(ENGLISH)]))

    def test_passes_korean_last_assistant_message(self):
        self.assertEqual(run_hook([user("q"), assistant(KOREAN)], last=KOREAN), "")


class ContrastTest(unittest.TestCase):
    def test_flags_corrective_contrasts(self):
        self.assertTrue(has_contrast("WishDuck이 남긴 건 리뷰가 아니라 댓글 하나예요."))
        self.assertTrue(has_contrast("단순 오류가 아닌 설계 문제예요."))

    def test_passes_plain_statements_and_code(self):
        self.assertFalse(has_contrast("WishDuck의 리뷰 의견은 반영되지 않았어요."))
        self.assertFalse(has_contrast("`A가 아니라 B` 형태는 쓰지 않아요."))
        self.assertFalse(has_contrast("속도뿐만 아니라 메모리도 줄었어요."))


if __name__ == "__main__":
    unittest.main()
