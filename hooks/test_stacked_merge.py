import unittest

from stacked_merge import violation


def stack(**deps):
    return lambda pr, repo: deps.get(f"{repo}:{pr}", [])


class StackedMergeTest(unittest.TestCase):
    def test_merge_with_open_dependent_pr_is_denied(self):
        lookup = stack(**{"o/r:10905": ["10915"]})
        self.assertEqual(violation("gh pr merge 10905 -R o/r --rebase", lookup), ("10905", ["10915"]))
        self.assertIsNotNone(violation("gh pr merge -R o/r --rebase 10905 --match-head-commit abc", lookup))
        self.assertIsNotNone(violation("gh pr merge -R o/r --match-head-commit 1234567 10905", lookup))

    def test_merge_without_dependents_is_allowed(self):
        lookup = stack(**{"o/r:10905": ["10915"]})
        self.assertIsNone(violation("gh pr merge 10915 -R o/r --rebase", lookup))
        self.assertIsNone(violation("gh pr view 10905 -R o/r", lookup))
        self.assertIsNone(violation("gh stack merge", lookup))

    def test_disable_auto_is_allowed(self):
        """`gh stack link` refuses a PR with auto-merge on, so turn it off with `--disable-auto` first."""
        lookup = stack(**{"o/r:10905": ["10915"]})
        self.assertIsNone(violation("gh pr merge 10905 -R o/r --disable-auto", lookup))

    def test_admin_merge_is_allowed_after_link(self):
        """`gh stack merge` has no --admin. Allow `gh pr merge --admin` on a PR in a GitHub stack, deny it before."""
        lookup = stack(**{"o/r:10905": ["10915"]})
        admin = "gh pr merge 10905 -R o/r --rebase --admin --match-head-commit abc"
        self.assertIsNone(violation(admin, lookup, stacked=lambda pr, repo: True))
        self.assertIsNotNone(violation(admin, lookup, stacked=lambda pr, repo: False))
        self.assertIsNotNone(violation("gh pr merge 10905 -R o/r --rebase", lookup, stacked=lambda pr, repo: True))


if __name__ == "__main__":
    unittest.main()
