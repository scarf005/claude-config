import unittest

from stack_size import decision, violation


class StackSizeTest(unittest.TestCase):
    def test_four_prs_are_denied(self):
        self.assertEqual(violation("gh stack link 10961 10959 10957 10958"), ["10961", "10959", "10957", "10958"])
        self.assertIsNotNone(violation("gh stack init a b c d"))

    def test_three_prs_are_allowed(self):
        self.assertIsNone(violation("gh stack link 10961 10959 10957"))

    def test_flag_values_are_not_members(self):
        self.assertIsNone(violation("gh stack link --base main --remote upstream a b c --open"))

    def test_repo_flag_and_redirections_are_not_members(self):
        self.assertIsNone(violation("gh stack link -R o/r --base main 1 2 3 2>&1 | tail"))
        self.assertIsNone(violation("gh stack init -b main a b c > /tmp/out.log 2> err.log"))
        self.assertIsNotNone(violation("gh stack link --repo o/r 1 2 3 4 2>&1"))
        self.assertIsNotNone(violation("gh stack link 1 2 3 4 > out.log"))

    def test_four_prs_ask_the_user(self):
        # Checks that 4 PRs return "ask", also with STACK_SPLIT_OK=1, and 3 PRs return nothing.
        # Why: after a deny, the agent added STACK_SPLIT_OK=1 and the auto mode classifier blocked the command.
        self.assertEqual(decision("gh stack link 1 2 3 4")["permissionDecision"], "ask")
        self.assertEqual(decision("STACK_SPLIT_OK=1 gh stack link 1 2 3 4")["permissionDecision"], "ask")
        self.assertIsNone(decision("gh stack link 1 2 3"))

    def test_shrinking_an_unstacked_stack_is_allowed(self):
        # Checks a relink after `gh stack unstack`: 5 PRs were stacked, 11070 was closed, 4 PRs get relinked.
        # Expects no prompt for the 4 PRs, and a prompt when a PR outside the old stack is added.
        known = [{"11069", "11070", "11071", "11073", "11074"}]
        self.assertIsNone(decision("gh stack link 11069 11071 11073 11074", known))
        self.assertEqual(decision("gh stack link 11069 11071 11073 99999", known)["permissionDecision"], "ask")

    def test_quoted_text_is_not_a_command(self):
        # Checks a notes edit whose quoted text names `gh stack link` with 4 numbers: it runs no stack command.
        # Expects no prompt for the quoted text, and a prompt for the same link outside quotes.
        self.assertIsNone(violation("sed -i '1i next: gh stack link 1 2 3 4, review' notes.md"))
        self.assertIsNone(violation('echo "a\ngh stack link 1 2 3 4"'))
        self.assertIsNotNone(violation("cd x && gh stack link 1 2 3 4"))

    def test_links_after_newlines_comments_and_wrappers_are_counted(self):
        # Checks links that follow `&&` plus a newline, a `#` inside a word, or a shell keyword or wrapper.
        for command in ["cd x &&\ngh stack link 1 2 3 4", "echo x;\ngh stack link 1 2 3 4",
                        "echo a#b; gh stack link 1 2 3 4", "(gh stack link 1 2 3 4)",
                        "if true; then gh stack link 1 2 3 4; fi", "for x in a; do gh stack link 1 2 3 4; done",
                        "time gh stack link 1 2 3 4", "env A=1 gh stack link 1 2 3 4"]:
            self.assertEqual(violation(command), ["1", "2", "3", "4"], command)

    def test_empty_argument_and_bash_redirections(self):
        # Checks that an empty argument does not crash the hook, and that `&>` and `|&` are not members.
        self.assertIsNone(violation("gh stack link '' 1"))
        self.assertIsNone(violation("gh stack link 1 2 &>log"))
        self.assertIsNone(violation("gh stack link 1 2 |& tee log"))

    def test_wrapped_links_and_shell_heredocs_are_counted(self):
        # Checks links behind wrappers with options, a full gh path, heredocs that bash, /bin/sh or ssh run,
        # and a link on the line after a comment with an apostrophe.
        for command in ["sudo gh stack link 1 2 3 4", "timeout 60 gh stack link 1 2 3 4",
                        "env -u GH_TOKEN gh stack link 1 2 3 4", "/usr/bin/gh stack link 1 2 3 4",
                        "bash <<EOF\ngh stack link 1 2 3 4\nEOF", "/bin/sh <<EOF\ngh stack link 1 2 3 4\nEOF",
                        "ssh h <<EOF\ngh stack link 1 2 3 4\nEOF", "echo # a'b\ngh stack link 1 2 3 4"]:
            self.assertEqual(violation(command), ["1", "2", "3", "4"], command)

    def test_comment_and_notes_heredoc_are_not_members(self):
        # Checks that `# x` after 3 PRs adds no member, and that a heredoc written to a notes file runs nothing.
        self.assertIsNone(violation("gh stack link 1 2 3 # x"))
        self.assertIsNone(violation("cat > notes.md <<'EOF'\nnext: gh stack link 1 2 3 4\nEOF"))

    def test_other_commands_are_allowed(self):
        self.assertIsNone(violation("gh stack view && gh pr list --json number a b c d"))


if __name__ == "__main__":
    unittest.main()
