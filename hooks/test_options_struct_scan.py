import unittest

from options_struct_scan import scan


def diff(*lines):
    return ["+++ b/a.cpp", f"@@ -1,0 +1,{len(lines)} @@", *("+" + line for line in lines)]


class OptionsStructScanTest(unittest.TestCase):
    def test_reports_signatures_with_three_or_more_parameters(self):
        hits = scan("d", diff("auto add_charges(item& it, int qty, const itype_id& fallback) -> int;",
                              "auto g(", "    int a, std::map<int, int> b, int c ) -> int;",
                              "auto h = [&](int a, int b, int c) { return a; };"))
        self.assertEqual(hits, ["d:a.cpp:1: add_charges(3 params)", "d:a.cpp:2: g(3 params)",
                                "d:a.cpp:4: lambda(3 params)"])

    def test_skips_calls_and_short_signatures(self):
        self.assertEqual(scan("d", diff("auto f(int a, std::pair<int, int> b) -> int;", "foo(a, b, c);",
                                        "    && std::ranges::equal(a, b, {}, x,", "return f(a, b, c);",
                                        "const auto x = f(a, b, c);")), [])

    def test_skips_changed_signatures_of_existing_functions(self):
        # reports paint() only: draw(a, b, c) is also on a removed line, so draw() already exists
        changed = ["+++ b/a.cpp", "@@ -1,2 +1,2 @@", "-auto draw(", "-    int a, int b, int c) -> void;",
                   "+auto draw(int a, int b, int c) -> void;", "+auto paint(int a, int b, int c) -> void;"]
        self.assertEqual(scan("d", changed), ["d:a.cpp:2: paint(3 params)"])


if __name__ == "__main__":
    unittest.main()
