import os
import tempfile
import unittest
from unittest import mock

import gh_prose_rewrite as g

SLOP = "I pushed 4fc45072da.\n\n![x](https://x/a.webp)\n\nChanges:\n1. `place_monster`: skip the prompt.\n"
CLEAN = "![](https://x/a.webp)\n"


class GhProseRewriteTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.body = os.path.join(self.dir.name, "comment.md")
        state = mock.patch.object(g, "STATE", os.path.join(self.dir.name, "state"))
        state.start()
        self.addCleanup(state.stop)
        self.addCleanup(self.dir.cleanup)

    def write(self, text):
        with open(self.body, "w") as f:
            f.write(text)

    def test_finds_body_files_of_comment_review_and_issue_writes(self):
        """PR #7829 got a 108-line comment through `gh pr comment --body-file`, and its fix through `gh api -X PATCH
        .../issues/comments/N`; PR titles and bodies stay with pr_writing.py."""
        for command in (f"gh pr comment 7829 -R o/r --body-file {self.body}",
                        f"gh issue comment 5 -F {self.body}",
                        f"gh pr review 7 --request-changes --body-file={self.body}",
                        f"gh issue create -t T --body-file {self.body}",
                        f"gh api -X PATCH repos/o/r/issues/comments/75 -F body=@{self.body}",
                        f"gh api repos/o/r/pulls/7/comments -F body=@{self.body} -f path=a.cpp"):
            self.assertEqual(g.body_paths(command), [self.body], command)
        for command in ("gh pr review 7 --approve", "gh issue edit 5 --add-label bug",
                        "gh api repos/o/r/issues/7/comments", f"gh pr create --body-file {self.body}",
                        f"cat <<'EOF'\ngh pr comment 1 -b x\nEOF"):
            self.assertEqual(g.body_paths(command), [], command)

    def test_denies_inline_bodies_and_relative_paths(self):
        """The image-only fix of PR #7829 went out as `gh api -f body=...`, which the rewriter cannot edit."""
        for command in ("gh pr comment 1 -b hi", "gh pr comment 1 --body=hi",
                        "gh api -X PATCH repos/o/r/issues/comments/1 -f body=hi", "gh pr comment 1 -F c.md"):
            self.assertIn("--body-file", g.deny_reason(command), command)

    def test_rewrites_once_then_passes_the_same_command(self):
        """Write the rewrite into the body file and deny. Pass the rerun without a second model call."""
        self.write(SLOP)
        command = f"gh pr comment 1 --body-file {self.body}"
        with mock.patch.object(g, "rewrite", return_value=("m", CLEAN)) as rewrite:
            self.assertIn(CLEAN, g.deny_reason(command))
            self.assertIsNone(g.deny_reason(command))
        self.assertEqual(rewrite.call_count, 1)
        with open(self.body) as f:
            self.assertEqual(f.read(), CLEAN)

    def test_rewrites_again_after_the_agent_adds_text_back(self):
        """Rewrite again after the removed lines come back, because the hash no longer matches."""
        self.write(SLOP)
        command = f"gh pr comment 1 --body-file {self.body}"
        with mock.patch.object(g, "rewrite", return_value=("m", CLEAN)) as rewrite:
            g.deny_reason(command)
            self.write(CLEAN + "\nI verified it with 10 seeds.\n")
            self.assertIsNotNone(g.deny_reason(command))
        self.assertEqual(rewrite.call_count, 2)

    def test_passes_unchanged_text_and_denies_when_every_rewriter_fails(self):
        """Pass text that the model returns unchanged. Deny when agy and claude both fail."""
        self.write(CLEAN)
        command = f"gh pr comment 1 --body-file {self.body}"
        with mock.patch.object(g, "rewrite", return_value=("m", CLEAN)):
            self.assertIsNone(g.deny_reason(command))
        self.write(SLOP)
        with mock.patch.object(g, "rewrite", return_value=(None, "agy: quota")):
            self.assertIn("failed (agy: quota)", g.deny_reason(command))

    def test_reads_body_from_agy_and_claude_json(self):
        """Read the schema result from the `response` string of agy and from `structured_output` of `claude -p`."""
        self.assertEqual(g.extract('{"response": "{\\"body\\": \\"a\\"}"}'), "a")
        self.assertEqual(g.extract('{"structured_output": {"body": "b"}}'), "b")
        self.assertIsNone(g.extract('{"status": "ERROR", "response": ""}'))


if __name__ == "__main__":
    unittest.main()
