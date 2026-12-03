import unittest

from claude_md_guard import violation


class ClaudeMdGuardTest(unittest.TestCase):
    def test_denies_writes_to_claude_md_files(self):
        for path in ["/r/CLAUDE.md", "/r/CLAUDE.local.md", "/h/.config/claude/CLAUDE.md", "/r/claude.md"]:
            self.assertTrue(violation("Edit", {"file_path": path}), path)
            self.assertTrue(violation("Write", {"file_path": path}), path)
        for cmd in ["echo x >> CLAUDE.md", "sed -i s/a/b/ /r/CLAUDE.local.md", "gio trash /r/CLAUDE.local.md",
                    "mv CLAUDE.md x.md"]:
            self.assertTrue(violation("Bash", {"command": cmd}), cmd)

    def test_allows_reads_and_other_files(self):
        self.assertFalse(violation("Edit", {"file_path": "/h/.config/AGENTS.md"}))
        self.assertFalse(violation("Read", {"file_path": "/r/CLAUDE.md"}))
        for cmd in ["cat CLAUDE.md", "rg force CLAUDE.local.md", "echo x > notes.md"]:
            self.assertFalse(violation("Bash", {"command": cmd}), cmd)

    def test_allows_name_outside_the_edited_target(self):
        """Allows `wc -c CLAUDE.md` beside a `>` in a quoted sed expression, a heredoc body that names CLAUDE.md,
        and a quoted python string. Denies `rm`, `tee` and a redirect that target CLAUDE.md, also inside `bash -c`."""
        for cmd in ["wc -c CLAUDE.md; env | sed -E 's/(KEY)=.*/\\1=<redacted>/'",
                    "cat > /tmp/p.prompt <<'EOF'\nsay if rules came from a CLAUDE.md block\nEOF",
                    "python3 -c \"print('wc -c CLAUDE.md; a > b')\"",
                    "cat CLAUDE.md > /tmp/copy.md"]:
            self.assertFalse(violation("Bash", {"command": cmd}), cmd)
        for cmd in ["rm \"CLAUDE.md\"", "cat x > ./CLAUDE.md", "bash -c 'rm /r/CLAUDE.local.md'",
                    "ls; tee -a CLAUDE.md < x", "true && (echo x > CLAUDE.md)", "true && (rm CLAUDE.md)",
                    "if true; then rm CLAUDE.md; fi", "timeout 5 rm CLAUDE.md"]:
            self.assertTrue(violation("Bash", {"command": cmd}), cmd)


if __name__ == "__main__":
    unittest.main()
