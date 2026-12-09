import tempfile
import unittest
from pathlib import Path

from local_bench import violation


class LocalBenchTest(unittest.TestCase):
    def test_profile_run_is_denied(self):
        self.assertIsNotNone(violation("PROFILE_WAIT_MINUTES=600 ./head-bin -w NoTests profile_wait"))

    def test_timed_or_cold_build_is_denied(self):
        self.assertIsNotNone(violation('ninja -C out -t clean && /usr/bin/time -o t -f "%U" ninja -C out cataclysm-bn'))
        self.assertIsNotNone(violation("time cmake --build out/build/ci-curses --clean-first"))
        self.assertIsNotNone(violation("cmake -B /nonexistent/fresh -S . && time cmake --build /nonexistent/fresh"))
        self.assertIsNotNone(violation("export CCACHE_DISABLE=1\nninja -C out"))
        self.assertIsNone(violation("cat >> notes.md <<'EOF'\n- hook denies CCACHE_DISABLE=1 runs\nEOF"))

    def test_timed_incremental_build_is_allowed(self):
        """Timing a build in a built tree measures the wait for an up-to-date build (1.4 s), not compile cost."""
        self.assertIsNone(violation("time (cmake --build out/build/linux-full --target cataclysm-bn cata_test)"))
        self.assertIsNone(violation("cd out && time ninja cataclysm-bn"))

    def test_hyperfine_and_perf_are_denied(self):
        self.assertIsNotNone(violation("hyperfine 'cmake --build build'"))
        self.assertIsNotNone(violation("perf record -g ./cata_test-tiles -w NoTests '[map]'"))

    def test_looking_up_or_installing_a_bench_tool_is_allowed(self):
        """`which hyperfine` was denied in the dprint-plugin-bn-json session although it runs no benchmark."""
        self.assertIsNone(violation("which hyperfine"))
        self.assertIsNone(violation("command -v hyperfine perf"))
        self.assertIsNone(violation("type hyperfine && man perf"))
        self.assertIsNone(violation("cargo install hyperfine"))
        self.assertIsNone(violation("sudo dnf install -y hyperfine perf"))
        self.assertIsNotNone(violation("which hyperfine && hyperfine 'sleep 1'"))
        self.assertIsNotNone(violation("command hyperfine 'sleep 1'"))

    def test_script_with_a_profile_run_is_denied(self):
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / "floor.sh"
            script.write_text("#!/bin/bash\n./head-bin -w NoTests profile_wait\n")
            self.assertIsNotNone(violation(f"systemd-run --user --wait {script}"))

    def test_gpu_path_run_is_allowed(self):
        self.assertIsNone(violation("CATA_TEST_COMPUTE_ACCELERATION=gpu ./cata_test-tiles -w NoTests profile_walk"))
        self.assertIsNone(violation("export CATA_TEST_COMPUTE_ACCELERATION=gpu\n./cata_test-tiles profile_walk"))
        self.assertIsNone(violation("perf record -g ./cataclysm-bn-tiles --userdir u/ --configdir u/config/"))

    def test_attaching_to_a_running_process_is_allowed(self):
        self.assertIsNone(violation("perf record -F 500 --call-graph dwarf,16384 -p $gp -o $u/perf.data > $u/perf.log"))
        self.assertIsNone(violation("perf stat --pid=4242 -e cycles -- sleep 5"))
        self.assertIsNotNone(violation("perf record -o p.data ./cata_test-tiles -w NoTests profile_walk"))

    def test_cpu_path_run_is_denied(self):
        self.assertIsNotNone(violation("CATA_TEST_COMPUTE_ACCELERATION=cpu ./cata_test-tiles profile_walk"))
        self.assertIsNotNone(violation("CATA_TEST_COMPUTE_ACCELERATION=$accel ./cata_test-tiles profile_walk"))
        self.assertIsNotNone(violation("LOCAL_BENCH_OK=1 ./head-bin -w NoTests profile_wait"))

    def test_reading_a_script_is_allowed(self):
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / "hook.py"
            script.write_text('"""Split commands, so `rg profile_walk` is one search."""\n')
            self.assertIsNone(violation(f"sed -n 1,40p {script}"))
            self.assertIsNotNone(violation(f"bash {script}"))

    def test_search_and_plain_tests_are_allowed(self):
        self.assertIsNone(violation("rg -n profile_wait tests/"))
        self.assertIsNone(violation("git commit -m 'test: add profile_wait harness'"))
        self.assertIsNone(violation("./cata_test-tiles -w NoTests '[map]'"))

    def test_allows_search_after_other_commands(self):
        self.assertIsNone(violation("cd repo && rg -l 'profile_walk' tests 2>/dev/null | head"))
        self.assertIsNone(violation("cd repo; git log --all --oneline -S profile_walk | head -5"))

    def test_denies_run_after_a_search(self):
        self.assertIsNotNone(violation("rg -l x tests && ./head-bin -w NoTests profile_walk"))
        self.assertIsNotNone(violation("bash -c './head-bin profile_walk'"))

    def test_allows_harness_names_in_heredoc_data(self):
        self.assertIsNone(violation("cat > wf.yml <<'EOF'\n  run: ./cata_test -w NoTests profile_walk\nEOF"))
        self.assertIsNotNone(violation("bash <<'EOF'\n./head-bin profile_walk\nEOF"))


if __name__ == "__main__":
    unittest.main()
