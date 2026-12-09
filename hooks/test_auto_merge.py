import unittest

from auto_merge import fixes, triggered


def pr(**fields):
    return {"id": "PR_1", "author": {"login": "me"}, "state": "OPEN", "isDraft": False, "body": "",
            "baseRefName": "main", "autoMergeRequest": None} | fields


class AutoMergeTest(unittest.TestCase):
    def test_triggered_by_pr_create_ready_edit_and_git_push(self):
        """#11179 was opened by another agent, then force-pushed: the push must also run the check."""
        for command in ("gh pr create -R cataclysmbn/Cataclysm-BN --body-file b", "gh pr ready 11137",
                        "gh pr edit 11179 --body-file b", "git push origin fix/x",
                        "git -C /w/batch-4 push --force-with-lease=a:b origin a", "cd /w && git push"):
            self.assertTrue(triggered(command), command)
        for command in ("gh pr view 11137", 'rg -n "git push" notes.md', "git log push", "git status"):
            self.assertFalse(triggered(command), command)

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

    def test_fixes_skips_stacked_prs_off_main(self):
        """#11238 asked for a rebase merge into stack base fix/b9-items, an unprotected branch: GitHub refused
        auto-merge with "Pull request is in clean status" and the hook blocked every push."""
        self.assertEqual(fixes({"11238": pr(body="please rebase merge.", baseRefName="fix/b9-items")}, "me"), [])

    def test_fixes_skips_prs_in_a_github_stack(self):
        """After #11235 merged, #11238 had base main and stayed in GitHub stack #11253. GitHub refused auto-merge
        with "Auto-merge is not supported for stacked pull requests" and the pre-push hook blocked the rebase push."""
        prs = {"11238": pr(body="please rebase merge."), "11240": pr(body="please rebase merge.")}
        self.assertEqual(fixes(prs, "me", stacked=lambda n: n == "11238"), [("11240", "PR_1")])


if __name__ == "__main__":
    unittest.main()
