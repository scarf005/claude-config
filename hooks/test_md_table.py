import unittest

from md_table import violation

UNALIGNED = "| Renderer | Before | After |\n|---|---|---|\n| software | 0.797 s | 0.657 s |\n"
ALIGNED = (
    "| Renderer | Before  | After   | Speedup      |\n"
    "| -------- | ------- | ------- | ------------ |\n"
    "| software | 0.797 s | 0.657 s | 1.21x (-18%) |\n"
)
NO_SPEEDUP = (
    "| Renderer | Before  | After   |\n"
    "| -------- | ------- | ------- |\n"
    "| software | 0.797 s | 0.657 s |\n"
)


class MdTableTest(unittest.TestCase):
    def test_unaligned_table_in_heredoc_commit_is_denied(self):
        self.assertIsNotNone(violation(f"git commit -F - <<'EOF'\nperf: x\n\n{UNALIGNED}EOF"))

    def test_unaligned_table_in_message_file_is_denied(self):
        self.assertIsNotNone(violation("git commit --amend -F /tmp/m.txt", read=lambda _: UNALIGNED))
        self.assertIsNotNone(violation("gh pr edit 1 --body-file=b.md", read=lambda _: UNALIGNED))

    def test_unreadable_body_file_is_denied(self):
        """`--body-file $S/b.md` names a path the hook cannot open, so its tables would go unchecked."""
        def missing(_):
            raise FileNotFoundError
        self.assertIn("literal", violation("gh pr edit 1 -R o/r --body-file $S/b.md", read=missing))

    def test_aligned_table_is_allowed(self):
        self.assertIsNone(violation(f"git commit -F - <<'EOF'\nperf: x\n\n{ALIGNED}EOF"))
        self.assertIsNone(violation("git commit -F m.txt", read=lambda _: ALIGNED))

    def test_before_after_table_without_speedup_is_denied(self):
        self.assertIn("speedup", violation("git commit -F m.txt", read=lambda _: NO_SPEEDUP))

    def test_table_with_before_row_without_speedup_is_denied(self):
        """PR 11129 listed `[before](run)` 3885 s and `[warm](run)` 47 s as rows with no speedup column."""
        rows = "| run    | mac build |\n| ------ | --------- |\n| before | 3885 s    |\n| warm   | 47 s      |\n"
        self.assertIn("speedup", violation("git commit -F m.txt", read=lambda _: rows))

    def test_no_speedup_prefix_allows_capture_table_but_not_misaligned_one(self):
        """`MD_TABLE_NO_SPEEDUP=1` lets a before/after table without speedup through; padding is still checked."""
        command = "MD_TABLE_NO_SPEEDUP=1 gh pr create --body-file b.md"
        self.assertIsNone(violation(command, read=lambda _: NO_SPEEDUP))
        self.assertIn("line up", violation(command, read=lambda _: UNALIGNED))
        later = "git commit -F perf.txt && MD_TABLE_NO_SPEEDUP=1 gh pr create --body-file b.md"
        self.assertIn("speedup", violation(later, read=lambda _: NO_SPEEDUP))

    def test_wide_characters_count_as_two_columns(self):
        table = "| 렌더러 | 값 |\n| ------ | -- |\n| sw     | 1  |\n"
        self.assertIsNone(violation("git commit -F m.txt", read=lambda _: table))

    def test_shell_pipes_and_other_commands_are_allowed(self):
        self.assertIsNone(violation('git commit -m "ci: x" | tail -1'))
        self.assertIsNone(violation(f"cat <<'EOF' > notes.md\n{UNALIGNED}EOF"))


if __name__ == "__main__":
    unittest.main()
