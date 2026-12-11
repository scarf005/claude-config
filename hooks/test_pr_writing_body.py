import json
import os
import tempfile
import unittest

from pr_writing import deny_reason, row_without_ratio


def transcript(*commands):
    """Write a transcript with one Bash tool call per command and return its path."""
    f = tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False)
    for command in commands:
        f.write(json.dumps({"message": {"content": [
            {"type": "tool_use", "name": "Bash", "input": {"command": command}}]}}) + "\n")
    f.close()
    return f.name


class PrBodyTest(unittest.TestCase):
    def test_row_without_ratio(self):
        """PR 11261 showed map.sqlite3 at 1712128 B before and 679936 B after with no ratio column."""
        table = "| map.sqlite3 | before | after |\n| --- | --- | --- |\n| after quit | 1712128 B | 679936 B |\n"
        self.assertEqual(row_without_ratio(table), "| after quit | 1712128 B | 679936 B |")
        ratio = table.replace("after |\n| --- | --- | --- |", "after | change |\n| --- | --- | --- | --- |")
        self.assertIsNone(row_without_ratio(ratio.replace("679936 B |", "679936 B | 2.52x (-60%) |")))
        # Rows that are not single quantities, and the capture table of images, need no ratio.
        self.assertIsNone(row_without_ratio(table.replace("1712128 B | 679936 B", "254 of 418 | 0 of 166")))
        self.assertIsNone(row_without_ratio("| before | after |\n| --- | --- |\n| ![a](https://x/a-before.webp) "
                                            "| ![b](https://x/a-after.webp) |\n"))

    def test_size_table_with_ratio_keeps_the_webp_pair(self):
        """A fix PR shows a size gain of 2.52x (-60%) next to a -before/-after pair; that is not a perf scene. A
        timing gain of 10.27x (-90%) is, and needs one side-by-side .webp."""
        pair = "fixes #1\n![](https://x/a-before.webp)\n![](https://x/a-after.webp)\n\n| | before | after | change |\n"
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "tmp.Ab3dE5gH7j")
            for row, denied in (("| quit | 1712128 B | 679936 B | 2.52x (-60%) |", False),
                                ("| crack | 0.4414 s | 0.0430 s | 10.27x (-90%) |", True)):
                with open(path, "w") as f:
                    f.write(pair + "| --- | --- | --- | --- |\n" + row + "\n")
                reason = deny_reason({"tool_name": "Bash", "agent_type": "pr-writer",
                                      "tool_input": {"command": f"gh pr edit 5 -R o/r --body-file {path}"}})
                self.assertIn("side by side", reason) if denied else self.assertIsNone(reason)

    def test_body_edit_needs_the_current_body_read_first(self):
        """In PR 11261 the writer replaced the author's How and Testing lines with its own words."""
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "tmp.Ab3dE5gH7j")
            with open(path, "w") as f:
                f.write("fixes #1\n")
            edit = f"gh pr edit 11261 -R o/r --body-file {path}"
            for commands, denied in (((), True), (("gh pr view 11261 -R o/r --json title",), True),
                                     (("gh pr view 5 -R o/r --json body",), True),
                                     (("gh pr view 11261 -R o/r --json body -q .body > /tmp/b.md",), False),
                                     (("gh api repos/o/r/pulls/11261",), False)):
                data = {"tool_name": "Bash", "agent_type": "pr-writer", "transcript_path": transcript(*commands),
                        "tool_input": {"command": edit}}
                reason = deny_reason(data)
                self.assertIn("Fetch the current body", reason) if denied else self.assertIsNone(reason, commands)

    def test_edit_brief_needs_the_current_body_read_first(self):
        """The parent wrote "patch stale parts" for PR 11261 without reading the body it had changed since."""
        brief = {"subagent_type": "pr-writer", "prompt": "o/r#11261: drop the periods in Why."}
        for commands, denied in (((), True), (("gh pr view 11261 --repo o/r --json body -q .body",), False)):
            data = {"tool_name": "Agent", "transcript_path": transcript(*commands), "tool_input": brief}
            reason = deny_reason(data)
            self.assertIn("Fetch the current body", reason) if denied else self.assertIsNone(reason)
        new_pr = {"subagent_type": "pr-writer", "prompt": "Open a PR from o/r branch b to main. no player-visible change"}
        self.assertIsNone(deny_reason({"tool_name": "Agent", "transcript_path": transcript(), "tool_input": new_pr}))


if __name__ == "__main__":
    unittest.main()
