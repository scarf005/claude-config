import json
import unittest

from review_before_approve import reviewed, target


def call(name, **args):
    return json.dumps({"message": {"content": [{"type": "tool_use", "name": name, "input": args}]}})


class ReviewBeforeApproveTest(unittest.TestCase):
    def test_approve_and_merge_name_the_pr(self):
        self.assertEqual(target('gh pr review 11062 -R o/r --approve -b ""'), ("11062", "o/r"))
        self.assertEqual(target("gh pr merge -R o/r --squash 11105"), ("11105", "o/r"))
        self.assertIsNone(target("gh pr review 11062 -R o/r --comment -b hi"))
        self.assertIsNone(target("gh pr view 11062 -R o/r"))

    def test_disabling_auto_merge_is_not_a_merge(self):
        # Checks that `--disable-auto` merges nothing, also in a loop over `$n`, and that a later merge still counts.
        self.assertIsNone(target("gh pr merge 11139 -R o/r --disable-auto"))
        self.assertIsNone(target('for n in 1 2; do gh pr merge "$n" --disable-auto; done'))
        self.assertEqual(target("gh pr merge 1 --disable-auto && gh pr merge 2 --squash"), ("2", None))
        # `--disable-auto` as the value of `-t` or `-b` is only text: the merge and the approval still count.
        self.assertEqual(target("gh pr merge 5 --squash -t --disable-auto"), ("5", None))
        self.assertEqual(target("gh pr review 5 --approve -b --disable-auto"), ("5", None))

    def test_quoted_and_heredoc_text_is_not_a_merge(self):
        # Checks a read-only script whose heredoc names a merge, and an echo of a merge: neither merges.
        self.assertIsNone(target("python3 - <<'EOF'\nx = 'gh pr merge https://github.com/o/r/pull/12'\nEOF"))
        self.assertIsNone(target('echo "gh pr merge 12"'))

    def test_url_gives_the_repo_and_no_target_gives_no_number(self):
        # Checks that a PR URL gives its repo, and that a merge without a PR leaves the number to the branch lookup.
        self.assertEqual(target("gh pr merge https://github.com/o/r/pull/12 --squash"), ("12", "o/r"))
        self.assertEqual(target("gh pr merge --squash --delete-branch"), (None, None))
        self.assertEqual(target("gh pr review --approve"), (None, None))

    def test_wrapped_merge_and_approve_with_value_name_the_pr(self):
        # Checks a merge behind sudo, a full gh path, and `--approve=true`.
        self.assertEqual(target("sudo gh pr merge 14"), ("14", None))
        self.assertEqual(target("/usr/bin/gh pr merge 57"), ("57", None))
        self.assertEqual(target("gh pr review --approve=true 28"), ("28", None))

    def test_ci_watch_and_own_fix_review_are_not_a_review(self):
        # The 11062 session watched checks and had only its own conflict fix reviewed, then approved.
        lines = [call("Bash", command="gh pr checks 11062 -R o/r --watch"),
                 call("Bash", command="gh pr diff 11062 -R o/r --name-only"),
                 call("Agent", prompt="Review my conflict fix in generate_types.lua")]
        self.assertFalse(reviewed("11062", lines))

    def test_full_diff_or_review_brief_counts(self):
        self.assertTrue(reviewed("11105", [call("Bash", command="gh pr diff 11105 -R o/r")]))
        self.assertTrue(reviewed("11105", [call("Agent", prompt="Read-only review of PR #11105 in o/r")]))
        self.assertFalse(reviewed("11105", [call("Bash", command="gh pr diff 111050 -R o/r")]))


if __name__ == "__main__":
    unittest.main()
