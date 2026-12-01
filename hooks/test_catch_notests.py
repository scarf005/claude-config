import unittest

from catch_notests import violation


class CatchNoTestsTest(unittest.TestCase):
    def test_filtered_run_without_notests_is_denied(self):
        self.assertIsNotNone(violation('out/build/linux-full/tests/cata_test-tiles --rng-seed 1 "$F"'))

    def test_run_with_notests_is_allowed(self):
        self.assertIsNone(violation('out/build/linux-full/tests/cata_test-tiles -w NoTests "[map]"'))

    def test_build_target_and_copy_are_allowed(self):
        self.assertIsNone(violation("cmake --build out/build/linux-full --target cata_test-tiles -j8"))
        self.assertIsNone(violation("cp out/build/linux-full/tests/cata_test-tiles /tmp/x"))
        self.assertIsNone(violation("S=bins; objdump -d --start-address=0x10 $S/base/cata_test | sed -n 1,9p"))
        self.assertIsNone(violation("nm -C -S bins/pr/cata_test"))

    def test_reading_or_printing_a_test_path_is_allowed(self):
        """`sed -n 1,70p test_local_bench.py` printed a file that names cata_test-tiles; nothing ran."""
        self.assertIsNone(violation("sed -n 1,70p hooks/test_local_bench.py"))
        self.assertIsNone(violation("echo build/tests/cata_test-tiles >> test-files"))
        self.assertIsNone(violation('for t in b/tests/cata_test b/tests/cata_test-tiles; do $t -w NoTests "[x]"; done'))
        self.assertIsNotNone(violation('for t in b/tests/cata_test; do $t "[x]"; done'))
        self.assertIsNotNone(violation("cd out && ./tests/cata_test-tiles '[map]'"))

    def test_listing_is_allowed(self):
        self.assertIsNone(violation('out/build/linux-full/tests/cata_test-tiles --list-test-names-only "[map]"'))


if __name__ == "__main__":
    unittest.main()
