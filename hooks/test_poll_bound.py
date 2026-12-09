import unittest

from poll_bound import violation

# The dispatch loop of the 2026-12-09 batch script, which spun for 5 h.
UNBOUNDED = """
gh workflow run matrix.yml --repo a/b --ref x
id=""
while [ -z "$id" ]; do
  id=$(gh run list --repo a/b --branch x --json databaseId -q '.[0].databaseId')
  [ -z "$id" ] && read -t 10 < /dev/zero
done
"""

BOUNDED = """
for i in $(seq 30); do :; done
n=0
while [ -z "$id" ]; do
  id=$(gh run list --repo a/b --branch x --json databaseId -q '.[0].databaseId')
  n=$((n+1)); [ "$n" -ge 30 ] && exit 1
done
"""


class PollBoundTest(unittest.TestCase):
    def test_unbounded_gh_loop_denied(self):
        self.assertIsNotNone(violation(UNBOUNDED))
        self.assertIsNotNone(violation("until gh run view 1 --json status -q .status | rg -q completed; do :; done"))

    def test_bounded_gh_loop_allowed(self):
        self.assertIsNone(violation(BOUNDED))
        self.assertIsNone(violation("while (( SECONDS < 7200 )); do gh run view 1; done"))
        self.assertIsNone(violation("timeout 2h bash -c 'until gh run view 1; do :; done'"))

    def test_loops_without_gh_and_for_loops_allowed(self):
        self.assertIsNone(violation("while read -r l; do echo $l; done < f"))
        self.assertIsNone(violation("for r in 1 2; do gh run view $r; done"))

    def test_run_watch_needs_exit_status(self):
        """The 2026-12-09 script discarded the watch status, so a 403 looked like a finished run."""
        self.assertIsNotNone(violation("gh run watch 1 --repo a/b --interval 300 >/dev/null 2>&1"))
        self.assertIsNone(violation("gh run watch 1 --repo a/b --exit-status --interval 600"))


if __name__ == "__main__":
    unittest.main()
