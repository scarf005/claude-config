import unittest

from auto_merge import fixes, numbers

URL = "https://github.com/cataclysmbn/Cataclysm-BN/pull/11137\n"
READY = "✓ Pull request cataclysmbn/Cataclysm-BN#11137 is marked as \"ready for review\""


def pr(**fields):
    return {"author": {"login": "me"}, "state": "OPEN", "isDraft": False, "body": "", "autoMergeRequest": None} | fields


class AutoMergeTest(unittest.TestCase):
    def test_numbers_reads_bn_prs_from_create_and_ready_output_only(self):
        self.assertEqual(numbers("gh pr create -R cataclysmbn/Cataclysm-BN --body-file b", URL + URL), ["11137"])
        self.assertEqual(numbers("gh pr ready 11137", READY), ["11137"])
        self.assertEqual(numbers("gh pr view 11137", URL), [])
        self.assertEqual(numbers('rg -n "gh pr create" notes.md', URL), [])
        self.assertEqual(numbers("gh pr create", "https://github.com/o/r/pull/5"), [])

    def test_fixes_picks_rebase_when_body_asks_for_it_else_squash(self):
        """#11137 asked "please rebase merge." and was squash-merged. A body without that request gets squash."""
        self.assertEqual(fixes({"11137": pr(body="please rebase merge.")}, "me"),
                         ["gh pr merge 11137 -R cataclysmbn/Cataclysm-BN --auto --rebase"])
        self.assertEqual(fixes({"11137": pr(body="fixes #1")}, "me"),
                         ["gh pr merge 11137 -R cataclysmbn/Cataclysm-BN --auto --squash"])

    def test_fixes_lists_wrong_method_and_skips_matching_method(self):
        self.assertEqual(len(fixes({"1": pr(body="Rebase-merge, please", autoMergeRequest={"mergeMethod": "SQUASH"})},
                                   "me")), 1)
        self.assertEqual(fixes({"1": pr(body="rebase merge", autoMergeRequest={"mergeMethod": "REBASE"})}, "me"), [])
        self.assertEqual(fixes({"1": pr(body="Use Rebase and merge", autoMergeRequest={"mergeMethod": "REBASE"})},
                               "me"), [])

    def test_fixes_skips_drafts_other_authors_closed_and_unreadable_prs(self):
        prs = {"1": pr(isDraft=True), "2": pr(author={"login": "other"}), "3": pr(state="MERGED"), "4": None}
        self.assertEqual(fixes(prs, "me"), [])


if __name__ == "__main__":
    unittest.main()
