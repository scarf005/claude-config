import os
import tempfile
import unittest

from pr_writing import body_files, brief_problem, brief_warning, ticked_issue_box_without_issue, deny_reason, prose_words, skill_loaded, titles, writes_body, writes_pr


class PrWritingTest(unittest.TestCase):
    def test_brief_pointing_to_notes_file_is_denied(self):
        """A 300-character brief naming /tmp/s/facts.md passed the cap and the writer copied every fact (PR 11034)."""
        brief = lambda text: brief_problem({"subagent_type": "pr-writer", "prompt": text + " no player-visible change"})
        self.assertIn("notes file", brief("Repo o/r, branch b, base main. Facts: /tmp/s/facts.md"))
        self.assertIsNone(brief("Repo o/r, branch b, base main. Diff: git -C /w/b diff upstream/main..."))

    def test_body_over_120_prose_words_is_denied(self):
        """The user's own PR bodies have 42 words of prose at the median; the AI draft of PR 11034 had 199."""
        user = (
            "## Purpose of change (The Why)\n\n1. make loading screen submission easier\n"
            "2. prevent repo size bloat due to more graphic assets\n\n## Describe the solution (The How)\n\n"
            "1. moved all loading images (and submission) to https://github.com/cataclysmbn/loading-screen\n"
            "2. bundle it on release\n\n| a | b |\n| --- | --- |\n| ![](https://x/a.webp) | c |\n\n"
            "<!-- template prompt " + "word " * 200 + "-->\n## Checklist\n\n- [x] " + "word " * 200
        )
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "tmp.Ab3dE5gH7j")
            data = {"tool_name": "Bash", "agent_type": "pr-writer",
                    "tool_input": {"command": "gh pr create -R o/r --body-file " + path}}
            for body, expected in ((user, None), (user.replace("## Checklist", "word " * 100), "120 words")):
                with open(path, "w") as f:
                    f.write(body)
                reason = deny_reason(data)
                self.assertIsNone(reason) if expected is None else self.assertIn(expected, reason)
            # PR 11243: cutting two How items to 120 words made them unclear, so `# prose-limit-exceeded` allows it.
            data["tool_input"]["command"] += " # prose-limit-exceeded"
            self.assertIsNone(deny_reason(data))

    def test_prose_words_skips_markdown_links(self):
        """Count no words in `[first](url)` or `[json_info.md](url)`. PR 11220 had 120 words with link text counted."""
        self.assertEqual(prose_words("CI passes ([first](https://x/1), [last](https://x/2)) see [json_info.md](https://x/3)"), 3)

    def test_stack_commands_that_open_prs_are_denied(self):
        """`gh stack link` with branch names opened PRs 11125-11127 titled `refactor/units speed` with the bare
        template body, and the Semantic PR check failed; linking existing PR numbers opens nothing."""
        data = lambda command: {"tool_name": "Bash", "tool_input": {"command": command}}
        for command in ("gh stack link --base main --remote upstream refactor/a refactor/b",
                        "gh stack submit --auto", "cd /w && gh stack link 11125 refactor/b"):
            self.assertIn("pr-writer", deny_reason(data(command)))
        for command in ("gh stack link --base main --remote upstream 11125 11126",
                        "gh stack link https://github.com/o/r/pull/5 6", "gh stack view",
                        "gh stack link 11125 11126 2>&1", "gh stack link 1 2 > /tmp/x", "gh stack link 1 2 # note",
                        "python3 - <<'EOF'\nnote = 'hook denies gh stack link <branch>'\nEOF"):
            self.assertIsNone(deny_reason(data(command)))

    def test_perf_title_without_speedup_is_denied(self):
        """PR 11049 got `perf: skip time while a fire burns`; the user wanted the player action and the speedup."""
        data = lambda title: {"tool_name": "Bash", "agent_type": "pr-writer",
                              "tool_input": {"command": f"gh pr edit 5 -R o/r --title '{title}'"}}
        self.assertIn("measured speedup", deny_reason(data("perf: skip time while a fire burns")))
        self.assertIsNone(deny_reason(data("perf: make waiting faster with fire nearby (up to 10x faster)")))
        self.assertIsNone(deny_reason(data("fix: stop fire from spreading")))

    def test_title_with_speedup_needs_perf_type(self):
        """PR 11089 went out as `fix: skip time again during activities with NPC helpers (34x faster)`, and the
        maintainer retitled PR 11085 from fix to perf; a title that claims a speedup is a perf PR."""
        data = lambda title: {"tool_name": "Bash", "agent_type": "pr-writer",
                              "tool_input": {"command": f"gh pr edit 5 -R o/r --title '{title}'"}}
        self.assertIn("perf:", deny_reason(data("fix: skip time again with NPC helpers (34x faster)")))
        self.assertIn("perf:", deny_reason(data("fix(npc): make helpers faster")))
        self.assertIsNone(deny_reason(data("perf: skip time again with NPC helpers (34x faster)")))
        self.assertIsNone(deny_reason(data("fix: stop pets waiting 8100 turns")))

    def test_ci_speedup_title_needs_ci_or_build_type(self):
        """PR 11129 merged as `perf: speed up macOS PR builds (up to 82x faster)`. The user wants `perf` only for
        game speed. Denies that title, allows it with `ci:`, and allows a perf title that uses "build" as a verb."""
        data = lambda title: {"tool_name": "Bash", "agent_type": "pr-writer",
                              "tool_input": {"command": f"gh pr edit 5 -R o/r --title '{title}'"}}
        self.assertIn("ci:", deny_reason(data("perf: speed up macOS PR builds (up to 82x faster)")))
        self.assertIsNone(deny_reason(data("ci: speed up macOS PR builds (up to 82x faster)")))
        self.assertIsNone(deny_reason(data("perf: build tinted sprites faster from the atlas (3x faster)")))
        for title in ("perf: speed up the macOS build (82x faster)", "perf: cut link time (3x faster)",
                      "perf: speed up GitHub Actions test runs (3x faster)"):
            self.assertIn("ci:", deny_reason(data(title)), title)
        for title in ("perf: compile Lua scripts once per save (3x faster)",
                      "perf: skip shader compilation each frame (5x faster)"):
            self.assertIsNone(deny_reason(data(title)), title)

    def test_perf_body_without_provenance_label_bars_webp_and_with_median_of_5_or_more(self):
        """PR 11049 captioned its bars `(fork CI)` and used a bars-only animation (pr11046-bars.webp); the user
        asked for no label and only game recordings with bars. A median of 5 or more rounds passes, 3 is denied."""
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "tmp.Ab3dE5gH7j")
            data = {"tool_name": "Bash", "agent_type": "pr-writer",
                    "tool_input": {"command": "gh pr edit 5 -R o/r --body-file " + path}}
            for body, expected in (("ms/turn (fork CI)", "fork CI"), ("ms/turn, median of 3", "median of 3"),
                                   ("![](https://x/pr11046-bars.webp)", "bars-only"),
                                   ("![](https://x/pr11046-fire.webp) ms/turn, median of 5", None),
                                   ("ms/turn, median of 7", None)):
                with open(path, "w") as f:
                    f.write("fixes #1\n" + body)
                reason = deny_reason(data)
                self.assertIsNone(reason) if expected is None else self.assertIn(expected, reason)

    def test_perf_body_needs_before_and_after_in_one_webp(self):
        """PRs 11086 and 11089 showed each perf scene as a pair of files, x-before.webp and x-after.webp, so the
        reader cannot compare the two sides. A pair is denied with a perf title or a gain like 10.27x (-90%). A fix
        PR like 11093 keeps the pair: its timing table tops out at 1.04x (-3%)."""
        pair = "![](https://x/safe-before.webp)\n![](https://x/safe-after.webp)\n"
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "tmp.Ab3dE5gH7j")
            for title, body, denied in (("perf: make safes faster (10x faster)", pair, True),
                                        (None, pair + "| cracking | 0.4414 | 0.0430 | 10.27x (-90%) |", True),
                                        ("fix: let dusk change the light", pair + "| 1.04x (-3%) |", False),
                                        ("perf: make safes faster (10x faster)", "![](https://x/safe.webp)", False)):
                with open(path, "w") as f:
                    f.write("fixes #1\n" + body)
                command = "gh pr edit 5 -R o/r --body-file " + path + (f" --title '{title}'" if title else "")
                reason = deny_reason({"tool_name": "Bash", "agent_type": "pr-writer",
                                      "tool_input": {"command": command}})
                self.assertIn("side by side", reason) if denied else self.assertIsNone(reason)

    def test_ticked_issue_box_needs_an_issue_link(self):
        """A ticked "I linked any relevant issues" box is wrong without `#N` or an issue URL in the body."""
        box = "- [x] I linked any relevant issues using [syntax](https://x/#notes) like `closes #1234` in Summary.\n"
        self.assertTrue(ticked_issue_box_without_issue("Why: tests fail.\n" + box))
        self.assertFalse(ticked_issue_box_without_issue("fixes #10\n" + box))
        self.assertFalse(ticked_issue_box_without_issue("see https://github.com/o/r/issues/7\n" + box))
        self.assertFalse(ticked_issue_box_without_issue("Why: tests fail.\n" + box.replace("[x]", "[ ]")))

    def test_pr_writer_body_file_with_ticked_box_is_denied(self):
        """`pr-writer` running `gh pr edit 5 --body-file b.md` is denied when b.md ticks the box without an issue."""
        with tempfile.NamedTemporaryFile("w", suffix=".md", delete=False) as f:
            f.write("Why: tests fail.\n- [x] I linked any relevant issues like `closes #1234`.\n")
        self.addCleanup(os.unlink, f.name)
        command = "gh pr edit 5 --body-file " + f.name
        data = {"tool_name": "Bash", "agent_type": "pr-writer", "tool_input": {"command": command}}
        self.assertIn("linked-issue checkbox", deny_reason(data))

    def test_pr_writer_body_file_needs_a_temp_name(self):
        """Parallel `pr-writer`s share the scratchpad: `--body-file pr-body.md` is denied, a `mktemp` name is not."""
        with tempfile.TemporaryDirectory() as d:
            fixed, temp = os.path.join(d, "pr-body.md"), os.path.join(d, "tmp.Ab3dE5gH7j")
            for path in (fixed, temp):
                with open(path, "w") as f:
                    f.write("Why: tests fail.\n")
            data = lambda path: {"tool_name": "Bash", "agent_type": "pr-writer",
                                 "tool_input": {"command": "gh pr edit 5 -R o/r --body-file " + path}}
            self.assertIn("mktemp", deny_reason(data(fixed)))
            self.assertIsNone(deny_reason(data(temp)))

    def test_pr_writer_body_comes_only_from_a_checked_file(self):
        """`pr-writer` cannot pass a body the hook cannot read: stdin, a shell variable, `--body`, `gh api`, or an
        empty file. `cat empty | gh pr create --body-file -` opened a PR with an empty body."""
        with tempfile.TemporaryDirectory() as d:
            empty, custom = os.path.join(d, "tmp.Ab3dE5gH7j"), os.path.join(d, "pr-body.jHuSUk")
            open(empty, "w").close()
            with open(custom, "w") as f:
                f.write("Why: tests fail.\n")
            reason = lambda command: deny_reason(
                {"tool_name": "Bash", "agent_type": "pr-writer", "tool_input": {"command": command}})
            self.assertIn("stdin", reason("cat b | gh pr create -R o/r --title x --body-file -"))
            self.assertIn("literal", reason("f=$(mktemp); gh pr create --title x --body-file $f"))
            self.assertIn("--body-file", reason("gh pr edit 5 --body 'Why: x'"))
            self.assertIn("--body-file", reason("gh api -X PATCH repos/o/r/pulls/5 -F body=@" + custom))
            self.assertIn("empty", reason("gh pr edit 5 --body-file " + empty))
            self.assertIn("read", reason("gh pr edit 5 --body-file " + os.path.join(d, "tmp.Zz9yX8wV7u")))
            self.assertIsNone(reason("gh pr edit 5 --body-file " + custom))
            self.assertIsNone(reason("gh pr edit 5 --body-file=" + custom))
            self.assertIsNone(reason("gh pr edit 5 --title 'fix: x'"))
            for attached in ("-F=-", "-F-", "-F=/tmp/fixed.md", "-F/tmp/fixed.md", "-bx", "--body=x"):
                self.assertIsNotNone(reason("gh pr edit 5 " + attached), attached)
            for title in ("'fix -bar thing'", "-b", '"don\'t"'):
                self.assertIsNone(reason(f"gh pr edit 5 --title {title} --body-file {custom}"), title)

    def test_pr_create_and_edit_are_writes(self):
        self.assertTrue(writes_body("gh pr create --fill"))
        self.assertTrue(writes_body("gh pr edit 12 --body-file b.md"))
        self.assertTrue(writes_body("gh issue create -t x"))

    def test_api_pulls_is_a_write(self):
        self.assertTrue(writes_body("gh api repos/o/r/pulls -f title=x"))
        self.assertTrue(writes_body("gh api repos/o/r/issues/5 -X PATCH -F body=@b.md"))

    def test_reads_are_allowed(self):
        self.assertFalse(writes_body("gh pr list -L 1"))
        self.assertFalse(writes_body("gh pr checks --watch"))
        self.assertFalse(writes_body("gh api user -q .login"))
        self.assertFalse(writes_body("gh api repos/o/r/pulls/5/files"))

    def test_pr_text_writes_need_pr_writer(self):
        """PR title or body writes go through `pr-writer`; issue writes and label edits do not."""
        self.assertTrue(writes_pr("gh pr create --fill"))
        self.assertTrue(writes_pr("gh pr edit 12 --body-file b.md"))
        self.assertTrue(writes_pr("gh pr edit 12 -t 'fix: x'"))
        self.assertTrue(writes_pr("gh api repos/o/r/pulls/5 -X PATCH -f body=x"))
        self.assertFalse(writes_pr("gh pr edit 12 --add-label bug"))
        self.assertFalse(writes_pr("gh issue edit 5 --body-file b.md"))
        self.assertFalse(writes_pr("gh api repos/o/r/pulls/5/files"))

    def test_gh_text_inside_another_command_is_not_a_write(self):
        """Allows a jq filter that adds `Bash(gh pr create:*)` to a deny list. Still finds `gh` as the command after
        an assignment, `env`, an absolute path, `cd x &&`, or inside `bash -c`."""
        jq = "jq '.permissions.deny += [\"Bash(gh pr create:*)\", \"Bash(gh pr edit:*)\"]' s.json > o.json"
        self.assertFalse(writes_pr(jq))
        self.assertFalse(writes_body(jq))
        self.assertTrue(writes_pr("GH_TOKEN=x /usr/bin/gh pr create --fill"))
        self.assertTrue(writes_pr("bash -c 'gh pr create --fill'"))
        self.assertTrue(writes_body("cd /w && env gh issue create -t x"))
        for command in ("url=$(gh pr create --fill)", "if true; then gh pr create --fill; fi",
                        "timeout 60 gh pr create --fill", "bash -lc 'gh pr create --fill'",
                        "cd /w && gh pr create --title x # don't", "eval 'gh pr create --fill'",
                        "(gh pr create --fill)", 't="$(git log -1 --format=%s)" gh pr create --title "$t"'):
            self.assertTrue(writes_pr(command), command)
        for command in ("url=$(gh pr create --title x --body-file /s/tmp.AbC123xy)",
                        "x=$(timeout 60 gh pr create --title 'fix: foo (bar)' --body-file /s/tmp.AbC123xy)"):
            self.assertEqual(body_files(command), ["/s/tmp.AbC123xy"], command)
        self.assertEqual(titles("url=$(gh pr create --body-file /s/b --title 'fix: foo (bar)')"), ["fix: foo (bar)"])
        for command in ("python3 - <<'EOF'\ns = 'url=$(gh pr create --fill)'\nEOF", 'echo "$() b"',
                        "git commit -m 'docs: `gh pr create` needs a title'"):
            self.assertFalse(writes_pr(command), command)

    def test_pr_write_forms_that_reach_github(self):
        """Repo flag before the subcommand, continued lines, attached short values and GraphQL still count as writes."""
        self.assertTrue(writes_pr("gh pr -R o/r edit 5 --body x"))
        self.assertTrue(writes_pr("gh pr --repo o/r create --fill"))
        self.assertTrue(writes_pr("gh pr edit 5 \\\n  --body-file b.md"))
        self.assertTrue(writes_pr("gh api repos/o/r/pulls/5 \\\n  -X PATCH -f body=x"))
        self.assertTrue(writes_pr("gh api repos/o/r/pulls/5 -fbody=x"))
        self.assertTrue(writes_pr("gh pr edit 5 -bx"))
        self.assertTrue(writes_pr("gh api graphql -f query='mutation{updatePullRequest(input:{})}'"))
        self.assertTrue(writes_pr("gh pr -Ro/r edit 5 --body x"))
        self.assertTrue(writes_pr('gh api "repos/o/r/pulls/$PR" -X PATCH -f body=x'))
        self.assertTrue(writes_body("gh api repos/o/r/issues/${N} -F body=@b.md"))

    def test_chained_commands_are_checked_one_by_one(self):
        """`-X GET` or `-F` in a later command does not change the result for an earlier `gh` command."""
        self.assertTrue(writes_pr("gh api repos/o/r/pulls/5 -X PATCH -f body=x && gh api -X GET user"))
        self.assertFalse(writes_pr("gh pr edit 5 --add-label bug && tail -F log"))
        self.assertFalse(writes_pr("gh pr edit 5 --add-label bug\ntail -F log"))

    def test_quoted_separators_do_not_split(self):
        """`|`, `;` and newlines inside quotes stay in one command, so the path or mutation after them still matches."""
        self.assertTrue(writes_pr("gh api -X PATCH -f body='a | b' repos/o/r/pulls/5"))
        self.assertTrue(writes_pr("gh api -X PATCH -f body='a; b' repos/o/r/pulls/5"))
        self.assertTrue(writes_pr("gh pr edit 5 --add-label a#b --body x"))
        self.assertTrue(writes_pr("gh api -X PATCH -f body='line1\nline2' repos/o/r/pulls/5"))
        self.assertTrue(writes_pr("gh api graphql -f query='\n  mutation {\n    updatePullRequest(input: {}) { x }\n  }'"))

    def test_pr_reads_and_other_pull_writes_are_allowed(self):
        """An explicit GET, reviewer requests and merges do not change PR text."""
        self.assertFalse(writes_pr("gh api -X GET repos/o/r/pulls -F per_page=100"))
        self.assertFalse(writes_pr("gh api repos/o/r/pulls/5/requested_reviewers -f reviewers[]=a"))
        self.assertFalse(writes_pr("gh api repos/o/r/pulls/5/merge -X PUT"))

    def test_agent_brief_goes_through_deny_reason(self):
        """An Agent call with a long `pr-writer` brief is denied by the hook entry point."""
        call = {"tool_name": "Agent", "tool_input": {"subagent_type": "pr-writer", "prompt": "x" * 601}}
        self.assertIsNotNone(deny_reason(call))

    def test_only_pr_writer_may_write_pr_text(self):
        """`gh pr create` is denied in the main session and allowed when `agent_type` is `pr-writer`."""
        call = {"tool_name": "Bash", "tool_input": {"command": "gh pr create --fill"}}
        self.assertIsNotNone(deny_reason(call))
        self.assertIsNotNone(deny_reason(call | {"agent_type": "implementer"}))
        self.assertIsNone(deny_reason(call | {"agent_type": "pr-writer"}))

    def test_pr_writer_runs_on_opus(self):
        """A `pr-writer` call with `model: sonnet` is denied; no `model` or `model: opus` passes."""
        brief = {"subagent_type": "pr-writer", "prompt": "Edit PR #5. fixes #4."}
        self.assertIsNotNone(brief_problem(brief | {"model": "sonnet"}))
        self.assertIsNone(brief_problem(brief | {"model": "opus"}))
        self.assertIsNone(brief_problem(brief))

    def test_brief_length_is_capped(self):
        """A `pr-writer` brief over 600 characters is denied, so the parent cannot pass its session story."""
        self.assertIsNone(brief_problem({"subagent_type": "pr-writer", "prompt": "Edit PR #5. fixes #4."}))
        self.assertIsNotNone(brief_problem({"subagent_type": "pr-writer", "prompt": "x" * 601}))
        self.assertIsNone(brief_problem({"subagent_type": "implementer", "prompt": "x" * 601}))

    def test_capture_lines_do_not_count_toward_brief_cap(self):
        """A batch brief of 40 capture lines (about 4400 characters) passes the 600-character cap."""
        line = "- #1240 before: https://raw.githubusercontent.com/o/r/assets/a/1240-before.webp https://asciinema.org/a/x (gas)\n"
        self.assertIsNone(brief_problem({"subagent_type": "pr-writer", "prompt": "Repo a/b, base main.\n" + line * 40}))

    def test_brief_cannot_dictate_added_prose(self):
        """A brief like "Under the table add one line: measured with X" is denied; briefs give facts, not sentences."""
        for prompt in ["PR #5. Under the table add one line: measured with x.", "PR #5. Add a sentence saying y.",
                       "PR #5. add a note that z"]:
            self.assertIsNotNone(brief_problem({"subagent_type": "pr-writer", "prompt": prompt}), prompt)
        self.assertIsNone(brief_problem({"subagent_type": "pr-writer", "prompt": "PR #5. Delete the line x."}))

    def test_new_pr_brief_needs_captures(self):
        """A new-PR brief needs capture URLs, "no player-visible change", or "captures unavailable: <reason>"."""
        brief = {"subagent_type": "pr-writer", "prompt": "Repo a/b, base main, head x. No captures."}
        self.assertIsNotNone(brief_problem(brief))
        self.assertIsNone(brief_problem(brief | {"prompt": "base main. Before https://x/y/before.webp, https://asciinema.org/a/1"}))
        self.assertIsNone(brief_problem(brief | {"prompt": "base main. No player-visible change."}))
        self.assertIsNone(brief_problem(brief | {"prompt": "base main. Captures unavailable: the issue has no save."}))
        self.assertIsNotNone(brief_problem(brief | {"prompt": "base main. Captures unavailable."}))

    def test_new_pr_brief_without_the_word_base_needs_captures(self):
        """Denies a brief that says "Open PR from x to main" with no "base". PRs 11147 and 11149 opened without
        captures from briefs like this."""
        brief = {"subagent_type": "pr-writer",
                 "prompt": "Repo o/r. Open PR from scarf005:fix/x (1 commit abc) to main. Symptom: dark room."}
        self.assertIsNotNone(brief_problem(brief))

    def test_new_pr_brief_naming_another_pr_needs_captures(self):
        """Denies a brief that opens a PR and names another PR. The brief for PR 11164 named the cause, PR #8205,
        and PR 11164 opened without captures."""
        brief = {"subagent_type": "pr-writer",
                 "prompt": "Open a pull request. Repo o/r, base main. Cause: PR #8205 changed hear_sound."}
        self.assertIsNotNone(brief_problem(brief))

    def test_captures_unavailable_needs_a_reason_outside_the_machine(self):
        """Denies "captures unavailable" with a GPU, sandbox or systemd reason. PR 11201 opened with "captures
        unavailable: no GPU for headless gamescope". Only the sandbox had no /dev/dri, and a later run outside the
        sandbox captured the same scene. Allows "the issue has no save" and "test and refactor only"."""
        base = "Repo o/r, base main, head x. "
        for reason in ("no GPU for headless gamescope", "sandbox has no /dev/dri", "systemd-run cannot reach the bus"):
            self.assertIn("outside the sandbox", brief_problem({"subagent_type": "pr-writer",
                                                                "prompt": base + "captures unavailable: " + reason}))
        for reason in ("the issue has no save.", "test and refactor only. Tests pass on CPU and GPU."):
            self.assertIsNone(brief_problem({"subagent_type": "pr-writer",
                                             "prompt": base + "captures unavailable: " + reason}), reason)

    def test_perf_brief_cannot_claim_no_visible_change(self):
        """PR 11057 "perf: make waiting faster" went out with "no player-visible change"; a faster wait is visible."""
        for prompt in ["PR #11057, base main, perf: make waiting faster. No player-visible change.",
                       "Repo a/b, base main, 1.2x speedup. no player-visible change"]:
            brief = {"subagent_type": "pr-writer", "prompt": prompt}
            self.assertIsNotNone(brief_problem(brief), prompt)
        self.assertIsNone(brief_problem({"subagent_type": "pr-writer",
                                         "prompt": "PR #5, base main, perf. Before https://x/b.webp tiles."}))

    def test_webp_without_asciinema_needs_tiles(self):
        """A brief with only .webp URLs is denied unless it names a tiles capture, which has no terminal recording."""
        brief = {"subagent_type": "pr-writer", "prompt": "base main. Before https://x/before.webp popup."}
        self.assertIsNotNone(brief_problem(brief))
        self.assertIsNone(brief_problem(brief | {"prompt": brief["prompt"] + " Tiles build."}))

    def test_webp_before_after_pair_counts_as_captures(self):
        """The user opened the batch 9 PR with curses captures as -before.webp and -after.webp pairs only."""
        brief = {"subagent_type": "pr-writer",
                 "prompt": "base main. before/after table: #1 https://x/a-before.webp https://x/a-after.webp"}
        self.assertIsNone(brief_problem(brief))
        self.assertIsNotNone(brief_problem(brief | {"prompt": "base main. table: #1 https://x/a-after.webp"}))

    def test_webp_pair_outside_table_is_denied(self):
        """The user (2026-12-11): use a -before/-after pair only in a before/after table. PRs 285 and 286 showed the
        pair as 2 standalone images; one side-by-side .webp shows that better."""
        brief = {"subagent_type": "pr-writer", "prompt": "base main. #1 https://x/a-before.webp https://x/a-after.webp"}
        self.assertIsNotNone(brief_problem(brief))

    def test_side_by_side_webp_counts_as_captures(self):
        """A GUI fix PR shows before and after side by side in one animated .webp, with no terminal recording."""
        brief = {"subagent_type": "pr-writer", "prompt": "base main. https://x/a.webp before and after side by side"}
        self.assertIsNone(brief_problem(brief))

    def test_new_pr_brief_with_slowdown_report_needs_measured_speedup(self):
        """PR 11085 went out as a fix for a reported slowdown with a 0.92x bench in the brief; it made skip
        windows 0.68x as fast. A brief that names a slowdown or speed needs a measured gain like 1.20x (-17%)."""
        base = "Repo o/r, branch b, base main. captures unavailable: no save. "
        for prompt in [base + "Player report: performance dips while hauling. Bench 0.92x, within noise.",
                       base + "Discord report: safecracking is slow. Timing table in commit abc."]:
            self.assertIn("measured speedup", brief_problem({"subagent_type": "pr-writer", "prompt": prompt}))
        for prompt in [base + "Cracking 60 min: 59.36x (-98%).", base + "Fixes a crash on load."]:
            self.assertIsNone(brief_problem({"subagent_type": "pr-writer", "prompt": prompt}), prompt)

    def test_brief_with_raw_before_timing_needs_measured_speedup(self):
        """PR 11129 brief gave "Before: ... 3885 s" and "warm 47 s" without a ratio; its title showed raw seconds.
        A CI-only speedup brief with a ratio and `no player-visible change` is allowed."""
        base = "Repo o/r, branch b, base main. no player-visible change, CI only. "
        self.assertIn("measured speedup", brief_problem({"subagent_type": "pr-writer",
                                                         "prompt": base + "Before: mac build 3885 s. After: 47 s."}))
        self.assertIsNone(brief_problem({"subagent_type": "pr-writer",
                                         "prompt": base + "Before: 3885 s, after 47 s, 82.66x (-99%)."}))

    def test_existing_pr_brief_without_captures_only_warns(self):
        """Editing PR #5 (base main) without captures is allowed with a warning; a new PR is still denied."""
        edit = {"subagent_type": "pr-writer", "prompt": "Repo a/b, PR #5 (base main). Drop one word."}
        self.assertIsNone(brief_problem(edit))
        self.assertIsNotNone(brief_warning(edit))
        self.assertIsNone(brief_warning(edit | {"prompt": "PR #5, base main. No player-visible change."}))
        self.assertIsNone(brief_warning({"subagent_type": "pr-writer", "prompt": "Repo a/b, base main, head x."}))

    def test_skill_load_is_read_from_transcript(self):
        # A Skill call and a skill preloaded by agent frontmatter (<command-name> line) both count.
        for line, loaded in [('{"name":"Skill","input":{"skill":"pr-writing"}}', True),
                             ('{"type":"user","message":{"content":"<command-name>pr-writing</command-name>"}}', True),
                             ('{"name":"Skill","input":{"skill":"humanizer"}}', False)]:
            with tempfile.NamedTemporaryFile("w", suffix=".jsonl") as f:
                f.write(line + "\n")
                f.flush()
                self.assertEqual(skill_loaded({"transcript_path": f.name}), loaded, line)
        self.assertFalse(skill_loaded({"transcript_path": "/nonexistent"}))


if __name__ == "__main__":
    unittest.main()
