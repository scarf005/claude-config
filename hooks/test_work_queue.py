import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import work_queue
from work_queue import running_test, violation

BUILD_UNIT = "flock $XDG_RUNTIME_DIR/bn-build.lock systemd-run --user --quiet --wait --collect --slice=bnwork-build.slice --unit=b"
SUITE_UNIT = "flock $XDG_RUNTIME_DIR/bn-suite.lock systemd-run --user --quiet --wait --collect --slice=bnwork.slice --unit=s"
TEST = "out/build/linux-full/tests/cata_test-tiles -w NoTests"


class BuildSliceTest(unittest.TestCase):
    def test_denies_build_outside_build_slice(self):
        self.assertIn("bnwork-build.slice", violation("cmake --build out/build/linux-full --target cata_test-tiles"))
        self.assertIn("bnwork-build.slice", violation("ninja -C out/build/linux-full"))
        self.assertIsNotNone(violation("systemd-run --user --wait --slice=bnwork.slice cmake --build out"))
        self.assertIsNotNone(violation("systemd-run --user --wait bash -c 'cd wt && cmake --build out'"))

    def test_allows_build_in_build_slice(self):
        self.assertIsNone(violation(f"{BUILD_UNIT} cmake --build out/build/linux-full"))
        self.assertIsNone(violation(f"{BUILD_UNIT} bash -c 'cd wt && cmake --build out && {TEST} \"[map]\"'"))
        self.assertIsNone(violation(f"{BUILD_UNIT.replace(' systemd-run', ' \\\n  systemd-run')} ninja"))

    def test_reads_unit_script(self):
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp, "build.sh")
            script.write_text("set -e\ncd wt\ncmake --build out/build/linux-full\n")
            self.assertIsNotNone(violation(f"systemd-run --user --wait --slice=bnwork.slice {script}"))
            self.assertIsNone(violation(f"{BUILD_UNIT} {script}"))
            self.assertIsNotNone(violation(f"bash -x {script} arg"))
            for reader in ("cat", "chmod +x", "shellcheck"):
                self.assertIsNone(violation(f"{reader} {script}"), reader)

    def test_allows_commands_that_build_nothing(self):
        for command in ("rg -n 'cmake --build' docs", "ninja -C out -t deps", "ninja -n all", "ninja --version",
                        "which ninja", "command -v ninja ninja-build", "just fmt",
                        "cmake --preset linux-full -DTILES=ON"):
            self.assertIsNone(violation(command), command)

    def test_reads_justfile_of_just_build(self):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "web").mkdir()
            Path(tmp, "web", "justfile").write_text("build:\n    vite build\n")
            Path(tmp, "bn", "out", "build", "linux-full").mkdir(parents=True)
            Path(tmp, "bn", "justfile").write_text("build *args:\n    cmake --build out/build/linux-full\n")
            self.assertIsNone(violation(f"cd {tmp}/web && just build"))
            self.assertIn("bnwork-build.slice", violation(f"cd {tmp}/bn/out && flock /run/l just build tiles"))
            self.assertIsNone(violation(f"cd {tmp}/bn && {BUILD_UNIT} just build tiles"))
            busy = f"{tmp}/bn/out/build/linux-full"
            with mock.patch.object(work_queue, "running_test", lambda d: 7 if d == busy else None):
                self.assertIn("PID 7", violation(f"cd {tmp}/bn && {BUILD_UNIT} just build tiles"))


class SuiteLockTest(unittest.TestCase):
    def test_denies_full_suite_outside_suite_unit(self):
        suite = f"./{TEST} --user-dir=/tmp/u/ --order rand --rng-seed 11 ~[data_reload]"
        self.assertIn("bn-suite.lock", violation(suite))
        self.assertIsNotNone(violation(f"env -u WAYLAND_DISPLAY -u DISPLAY ./{TEST} > log 2>&1"))
        self.assertIsNotNone(violation(f"{BUILD_UNIT} ./{TEST}"))
        self.assertIsNotNone(violation(f"flock $XDG_RUNTIME_DIR/bn-suite.lock ./{TEST}"))
        self.assertIsNotNone(violation(f"{SUITE_UNIT.replace('bnwork.slice', 'bnwork-build.slice')} ./{TEST}"))
        shards = f"deno run --allow-run build-scripts/run-linux-test-shards.ts ./{TEST} -- --rng-seed 1"
        self.assertIsNotNone(violation(f"systemd-run --user --wait --slice=bnwork.slice {shards}"))
        self.assertIsNone(violation(f"{SUITE_UNIT} {shards}"))
        self.assertIsNone(violation(shards.replace(".ts", ".ts --dry-run")))

    def test_allows_full_suite_in_suite_unit(self):
        self.assertIsNone(violation(f"{SUITE_UNIT} ./{TEST} ~[data_reload]"))
        self.assertIsNone(violation(f"{SUITE_UNIT} timeout 3600 env -u DISPLAY ./{TEST}"))

    def test_allows_filtered_run_without_unit(self):
        self.assertIsNone(violation(f'for i in 1 2; do env -u DISPLAY ./{TEST} --rng-seed $((1000+i*7919)) "x" 2>&1 | rg x; done'))
        for spec in ('"[map]"', '"$F"', "'~[slow] [vehicle]'", "string_formatter*", "--list-test-names-only"):
            self.assertIsNone(violation(f"./{TEST} --rng-seed 1 {spec}"), spec)
        for command in (f"cp {TEST} /tmp/x", f"strings {TEST}", f"./{TEST} --help", f"./{TEST} -t",
                        f'gdb -q -batch -ex "info functions x" ./{TEST}'):
            self.assertIsNone(violation(command), command)

    def test_reads_unit_script(self):
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp, "suite.sh")
            script.write_text(f"cd wt\n./{TEST} > suite.log 2>&1\n")
            self.assertIsNotNone(violation(f"systemd-run --user --wait --slice=bnwork.slice {script}"))
            self.assertIsNone(violation(f"{SUITE_UNIT} {script}"))


class CiRedirectTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        Path(self.tmp, ".github/workflows").mkdir(parents=True)
        Path(self.tmp, ".github/workflows/matrix.yml").write_text("on: workflow_dispatch\n")
        answers = {"rev-parse": self.tmp, "remote": "git@github.com:o/r.git", "branch": "fix/1/x"}
        for name, value in (("git", lambda cwd, *args: answers[args[0]]),
                            ("LABELS", Path(self.tmp, "labels")),
                            ("build_seconds", lambda labels: [300, 400, 500] if labels else [])):
            patcher = mock.patch.object(work_queue, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def jobs(self, held, queued):
        return mock.patch.object(work_queue, "lock_jobs", lambda: {"held": held, "labels": ["a-1"], "queued": queued})

    def test_redirects_to_ci_when_wait_reaches_limit(self):
        # Median 400 s: 300 s left for the holder and 400 s for the queued job.
        with self.jobs(100, 1):
            reason = violation(f"cd {self.tmp} && {BUILD_UNIT}x cmake --build out/build/linux-full")
        self.assertIn("gh workflow run matrix.yml -R o/r --ref fix/1/x", reason)
        self.assertEqual(Path(self.tmp, "labels").read_text(), "bx\na-1\n")

    def test_allows_build_when_wait_is_short(self):
        for held, queued in ((100, 0), (None, 1), (700, 1)):
            with self.jobs(held, queued):
                self.assertIsNone(work_queue.ci_redirect(self.tmp, []), (held, queued))

    def test_allows_local_build_on_request(self):
        with self.jobs(0, 3):
            self.assertIsNone(violation(f"cd {self.tmp} && BN_LOCAL_BUILD=1 {BUILD_UNIT} cmake --build out"))

    def test_needs_ci_workflow_and_past_builds(self):
        with self.jobs(0, 3):
            with mock.patch.object(work_queue, "build_seconds", lambda labels: []):
                self.assertIsNone(work_queue.ci_redirect(self.tmp, []))
            Path(self.tmp, ".github/workflows/matrix.yml").unlink()
            self.assertIsNone(work_queue.ci_redirect(self.tmp, []))

    def test_reads_systemd_time_span(self):
        self.assertAlmostEqual(work_queue.seconds("6min 13.911s"), 373.911)
        self.assertAlmostEqual(work_queue.seconds("1h 2min"), 3720)
        self.assertAlmostEqual(work_queue.seconds("500ms"), 0.5)

    def test_finds_holder_and_queued_flock(self):
        lock = Path(self.tmp, "bn-build.lock")
        # flock runs sh only after it takes the lock, so the first line means the lock is held.
        holder = subprocess.Popen(["flock", lock, "sh", "-c", "echo held; exec sleep 30"], stdout=subprocess.PIPE)
        holder.stdout.readline()
        waiter = subprocess.Popen(["flock", lock, "systemd-run", "--unit=q-1", "true"])
        try:
            jobs = work_queue.lock_jobs()
        finally:
            holder.stdout.close()
            for process in (waiter, holder):
                process.kill()
                process.wait()
        self.assertIsNotNone(jobs["held"])
        self.assertGreaterEqual(jobs["queued"], 1)
        self.assertIn("q-1", jobs["labels"])


class RunningTestTest(unittest.TestCase):
    def test_denies_build_while_test_binary_of_build_dir_runs(self):
        with mock.patch.object(work_queue, "running_test", lambda d: 4242 if d == "/w/out/build/linux-full" else None):
            self.assertIn("4242", violation(f"{BUILD_UNIT} cmake --build /w/out/build/linux-full"))
            self.assertIn("4242", violation(f"cd /w && {BUILD_UNIT} cmake --build out/build/linux-full"))
            self.assertIn("4242", violation(f"{BUILD_UNIT} ninja -C /w/out/build/linux-full"))
            self.assertIsNone(violation(f"{BUILD_UNIT} cmake --build /other/out/build/linux-full"))
            self.assertIsNone(violation(f'{BUILD_UNIT} cmake --build "$WT/out/build/linux-full"'))

    def test_finds_process_started_from_tests_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            tests = Path(tmp, "tests")
            tests.mkdir()
            binary = shutil.copy(shutil.which("sleep"), tests / "cata_test-tiles")
            self.assertIsNone(running_test(tmp))
            process = subprocess.Popen([binary, "30"])
            try:
                self.assertEqual(running_test(tmp), process.pid)
                # On a relink the linker renames the old binary and deletes it. The process still runs from it.
                Path(binary).rename(tests / ".cata_test-tiles.1")
                (tests / ".cata_test-tiles.1").unlink()
                self.assertEqual(running_test(tmp), process.pid)
            finally:
                process.kill()
                process.wait()
            self.assertIsNone(running_test(tmp))


if __name__ == "__main__":
    unittest.main()
