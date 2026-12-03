import os
import subprocess
import tempfile
import unittest
from unittest import mock

from force_push import approvers, github_login, reviewed, violation


def only(*repos):
    return lambda repo, remote: repo in repos


class ForcePushTest(unittest.TestCase):
    def test_force_push_to_main_is_denied_without_opt_in(self):
        for cmd in ["git push --force-with-lease=main:abc origin main", "git push -f origin main",
                    "git push origin +main", "git push origin --force master",
                    "git push -f origin refs/heads/main", "git push -f origin HEAD:refs/heads/main"]:
            self.assertIsNotNone(violation(cmd, "/r", only()), cmd)

    def test_opted_in_repo_may_force_push_main(self):
        self.assertIsNone(violation("git push --force origin main", "/r", only("/r")))
        self.assertIsNone(violation("cd /r && git push -f origin main", "/x", only("/r")))
        self.assertIsNone(violation("git -C /r push -f origin main", "/x", only("/r")))
        self.assertIsNotNone(violation("cd /x && git push -f origin main", "/r", only("/r")))

    def test_opt_in_for_one_remote_allows_only_that_remote(self):
        fork = lambda repo, remote: remote == "origin"
        self.assertIsNone(violation("git push -f origin main", "/r", fork))
        self.assertIsNotNone(violation("git push -f upstream main", "/r", fork))

    def test_one_remote_opt_in_denies_push_without_remote(self):
        """`claude.forcePushDefaultBranch o/r` with `git push --force-with-lease=main` (no remote): deny, not crash."""
        env = {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, env):
            subprocess.run(["git", "init", "-q", d], check=True)
            subprocess.run(["git", "-C", d, "config", "claude.forcePushDefaultBranch", "o/r"], check=True)
            self.assertIsNotNone(violation("git push --force-with-lease=main", d))

    def test_allows_force_push_to_own_remote_without_opt_in(self):
        """gh user `me`, no opt-in: allow `origin` (me/r), deny `upstream` (o/r). `config false` denies `origin`."""
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env |= {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, env, clear=True), \
                mock.patch("force_push.github_login", lambda: "me"):
            subprocess.run(["git", "init", "-q", d], check=True)
            for name, slug in [("origin", "me/r"), ("upstream", "o/r")]:
                url = f"https://github.com/{slug}.git"
                subprocess.run(["git", "-C", d, "remote", "add", name, url], check=True)
            self.assertIsNone(violation("git push -f origin main", d))
            self.assertIsNotNone(violation("git push -f upstream main", d))
            # `origin` that pushes to o/r: deny.
            subprocess.run(["git", "-C", d, "config", "remote.origin.pushurl", "https://github.com/o/r.git"], check=True)
            self.assertIsNotNone(violation("git push -f origin main", d))
            subprocess.run(["git", "-C", d, "config", "--unset", "remote.origin.pushurl"], check=True)
            # Each command pushes to o/r: an option value is not the remote, and git options may precede `push`.
            for cmd in ["git push -o origin -f upstream main", "git push --repo origin -f upstream main",
                        "git -c a.b=c push -f upstream main", "git --no-pager push -f upstream main"]:
                self.assertIsNotNone(violation(cmd, d), cmd)
            # A second push URL on o/r, then a look-alike host: deny.
            for url in ["https://github.com/me/r.git", "https://github.com/o/r.git"]:
                subprocess.run(["git", "-C", d, "config", "--add", "remote.origin.pushurl", url], check=True)
            self.assertIsNotNone(violation("git push -f origin main", d))
            subprocess.run(["git", "-C", d, "remote", "add", "fake", "https://notgithub.com/me/r.git"], check=True)
            self.assertIsNotNone(violation("git push -f fake main", d))
            subprocess.run(["git", "-C", d, "config", "--unset-all", "remote.origin.pushurl"], check=True)
            # A slug opt-in for another repository keeps the own remote allowed.
            subprocess.run(["git", "-C", d, "config", "claude.forcePushDefaultBranch", "o/r"], check=True)
            self.assertIsNone(violation("git push -f origin main", d))
            subprocess.run(["git", "-C", d, "config", "claude.forcePushDefaultBranch", "false"], check=True)
            self.assertIsNotNone(violation("git push -f origin main", d))

    def test_denies_own_remote_when_gh_is_missing(self):
        """`gh` not on PATH: `github_login` returns "" so the force-push stays denied instead of crashing the hook."""
        with mock.patch("force_push.subprocess.run", side_effect=FileNotFoundError):
            self.assertEqual("", github_login())

    def test_plain_push_and_feature_branch_force_are_allowed(self):
        self.assertIsNone(violation("git push origin main", "/r", only()))
        self.assertIsNone(violation("git push --force-with-lease origin feat/x", "/r", only()))
        self.assertIsNone(violation("git push -f origin feat/maintenance fix/main-menu", "/r", only()))


    def test_force_push_to_reviewed_pr_branch_is_denied(self):
        lookup = lambda repo, remote, branch: {"feat/x": ["rev"], "feat/down": None}.get(branch, [])
        self.assertEqual(reviewed("git push -f upstream feat/x", "/r", lookup), ("feat/x", ["rev"]))
        self.assertEqual(reviewed("git push --force-with-lease=feat/x:abc upstream tmp:feat/x", "/r", lookup),
                         ("feat/x", ["rev"]))
        self.assertEqual(reviewed("git push -f upstream +feat/down", "/r", lookup), ("feat/down", None))

    def test_unreviewed_plain_or_approved_force_push_is_allowed(self):
        lookup = lambda repo, remote, branch: ["rev"] if branch == "feat/x" else []
        self.assertIsNone(reviewed("git push -f upstream feat/y", "/r", lookup))
        self.assertIsNone(reviewed("git push upstream feat/x", "/r", lookup))
        self.assertIsNone(reviewed("CLAUDE_REVIEWED_PUSH_OK=1 git push -f upstream feat/x", "/r", lookup))

    def test_only_approvals_on_a_mergeable_pr_count(self):
        """GitHub dismisses only approvals on a push. A conflicting PR cannot merge, so its approval is void."""
        review = lambda login, state: {"author": {"login": login}, "state": state}
        self.assertEqual(approvers([{"mergeable": "MERGEABLE", "reviews": [review("a", "APPROVED")]}]), ["a"])
        self.assertEqual(approvers([{"mergeable": "MERGEABLE", "reviews": [
            review("a", "CHANGES_REQUESTED"), review("b", "COMMENTED"), review("c", "DISMISSED")]}]), [])
        self.assertEqual(approvers([{"mergeable": "CONFLICTING", "reviews": [review("a", "APPROVED")]}]), [])


if __name__ == "__main__":
    unittest.main()
