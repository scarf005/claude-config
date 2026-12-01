import os
import subprocess
import tempfile
import unittest

from bench_rounds import bench_problem, violation

CI = "jobs:\n  t:\n    container: ghcr.io/org/ci:ubuntu-24.04\n"
BENCH = ("env: { CATA_TEST_COMPUTE_ACCELERATION: cpu }\njobs:\n  b:\n    container: ghcr.io/org/ci:ubuntu-24.04\n"
         "    steps:\n      - run: for r in 1 2 3 4 5; do bins/pr/cata_test x; done\n")


class BenchProblemTest(unittest.TestCase):
    def test_rounds_from_seq_and_env_count(self):
        """The 9430 bench set `ROUNDS: "15"` and looped over `seq 1 "$ROUNDS"`."""
        loop = BENCH.replace("for r in 1 2 3 4 5", 'for r in $(seq 1 "$ROUNDS")')
        self.assertIn("15 rounds", bench_problem({"m.yml": CI, "bench.yml": 'env: { ROUNDS: "15" }\n' + loop}))
        self.assertIn("9 rounds", bench_problem({"bench.yml": BENCH.replace("1 2 3 4 5", "{1..9}")}))

    def test_cata_test_without_compute_acceleration_is_denied(self):
        """The 9430 bench aborted on the runner: SDL_GPU test initialization failed."""
        bench = BENCH.replace("env: { CATA_TEST_COMPUTE_ACCELERATION: cpu }\n", "")
        self.assertIn("CATA_TEST_COMPUTE_ACCELERATION", bench_problem({"m.yml": CI, "bench.yml": bench}))

    def test_bench_outside_the_repo_ci_image_is_denied(self):
        """The 9430 bench ran in fedora:44 and missed libSDL3; the repo CI image has it."""
        bench = BENCH.replace("container: ghcr.io/org/ci:ubuntu-24.04", 'container: { image: "fedora:44" }')
        self.assertIn("ghcr.io/org/ci:ubuntu-24.04", bench_problem({"m.yml": CI, "bench.yml": bench}))

    def test_bash_syntax_in_a_container_job_needs_bash_shell(self):
        """The 9430 bench step failed with "Bad substitution" on `${sets//,/ }` in dash."""
        bench = BENCH.replace("x; done", 'x; [[ -s a ]]; done')
        self.assertIn("shell: bash", bench_problem({"m.yml": CI, "bench.yml": bench}))
        self.assertIsNone(bench_problem({"m.yml": CI, "bench.yml": bench + "    defaults: { run: { shell: bash } }\n"}))

    def test_bench_in_the_ci_image_with_cpu_compute_and_5_rounds_is_allowed(self):
        self.assertIsNone(bench_problem({"m.yml": CI, "bench.yml": BENCH}))
        self.assertIsNone(bench_problem({"bench.yml": BENCH.replace("ghcr.io/org/ci", "fedora")}))


def repo_with_workflow(tmp, loop):
    """Creates a repo whose HEAD holds a bench workflow with the given round loop."""
    run = lambda *a: subprocess.run(["git", *a], cwd=tmp, check=True, capture_output=True, env=ENV)
    run("init", "-q")
    os.makedirs(f"{tmp}/.github/workflows")
    with open(f"{tmp}/.github/workflows/bench-walk.yml", "w") as f:
        f.write(f"on:\n  push:\n    branches: ['bench/walk-ab-*']\njobs:\n  run: |\n    {loop}\n")
    run("add", ".")
    run("commit", "-qm", "bench")


ENV = {"PATH": os.environ["PATH"], "HOME": "/nonexistent", "GIT_CONFIG_NOSYSTEM": "1",
       "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}


class BenchRoundsTest(unittest.TestCase):
    def test_push_of_a_bench_with_7_rounds_is_denied(self):
        """The 10958 bench ran `for r in 1 2 3 4 5 6 7`; the user asked for 5 rounds."""
        with tempfile.TemporaryDirectory() as tmp:
            repo_with_workflow(tmp, "for r in 1 2 3 4 5 6 7; do run; done")
            self.assertIn("7 rounds", violation("git push origin HEAD:refs/heads/bench/walk-ab-x", tmp))
            self.assertIn("7 rounds", violation(f"cd {tmp} && git push -q origin HEAD:bench/walk-ab-x", "/"))
            subprocess.run(["git", "branch", "bench/walk-ab-x"], cwd=tmp, check=True, env=ENV)
            self.assertIn("7 rounds", violation("git push origin bench/walk-ab-x", tmp))

    def test_push_of_a_bench_with_5_rounds_is_allowed(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo_with_workflow(tmp, "for r in 1 2 3 4 5; do run; done")
            self.assertIsNone(violation("git push origin HEAD:refs/heads/bench/walk-ab-x", tmp))

    def test_bench_push_from_an_unresolvable_source_is_denied(self):
        """A `$h:bench/...` refspec hides the pushed commit from the check."""
        with tempfile.TemporaryDirectory() as tmp:
            repo_with_workflow(tmp, "for r in 1 2 3 4 5; do run; done")
            self.assertIn("literal", violation("git push origin $h:refs/heads/bench/walk-ab-x", tmp))

    def test_other_pushes_are_ignored(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo_with_workflow(tmp, "for r in 1 2 3 4 5 6 7; do run; done")
            self.assertIsNone(violation("git push origin HEAD:refs/heads/perf/x", tmp))
            self.assertIsNone(violation("git log --format=%h bench/walk-ab-x", tmp))
            self.assertIsNone(violation("git push origin :refs/heads/bench/walk-ab-x", tmp))
            self.assertIsNone(violation("git push origin --delete bench/walk-ab-gone", tmp))


if __name__ == "__main__":
    unittest.main()
