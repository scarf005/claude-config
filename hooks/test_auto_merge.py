import unittest

from auto_merge import fixes, numbers

URL = "https://github.com/cataclysmbn/Cataclysm-BN/pull/11137\n"
READY = "✓ Pull request cataclysmbn/Cataclysm-BN#11137 is marked as \"ready for review\""


def pr(**fields):
    return {"id": "PR_1", "author": {"login": "me"}, "state": "OPEN", "isDraft": False, "body": "",
            "autoMergeRequest": None} | fields


class AutoMergeTest(unittest.TestCase):
    def test_numbers_reads_bn_prs_from_create_and_ready_output_only(self):
        self.assertEqual(numbers("gh pr create -R cataclysmbn/Cataclysm-BN --body-file b", URL + URL), ["11137"])
        self.assertEqual(numbers("gh pr ready 11137", READY), ["11137"])
        self.assertEqual(numbers("gh pr view 11137", URL), [])
        self.assertEqual(numbers('rg -n "gh pr create" notes.md', URL), [])
        self.assertEqual(numbers("gh pr create", "https://github.com/o/r/pull/5"), [])

    def test_fixes_sets_rebase_only_when_body_asks_for_it(self):
        """#11137 asked "please rebase merge." and was squash-merged. A body without that request gets nothing."""
        self.assertEqual(fixes({"11137": pr(body="please rebase merge.")}, "me"), [("11137", "PR_1")])
        self.assertEqual(fixes({"11137": pr(body="fixes #1")}, "me"), [])

    def test_fixes_lists_squash_on_rebase_pr_and_skips_matching_method(self):
        squash, rebase = {"mergeMethod": "SQUASH"}, {"mergeMethod": "REBASE"}
        self.assertEqual(len(fixes({"1": pr(body="Rebase-merge, please", autoMergeRequest=squash)}, "me")), 1)
        self.assertEqual(fixes({"1": pr(body="Use Rebase and merge", autoMergeRequest=rebase)}, "me"), [])

    def test_fixes_skips_drafts_other_authors_closed_and_unreadable_prs(self):
        body = "rebase merge"
        prs = {"1": pr(body=body, isDraft=True), "2": pr(body=body, author={"login": "other"}),
               "3": pr(body=body, state="MERGED"), "4": None}
        self.assertEqual(fixes(prs, "me"), [])


if __name__ == "__main__":
    unittest.main()
