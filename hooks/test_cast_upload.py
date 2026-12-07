import getpass
import json
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

HOOK = Path(__file__).with_name("cast_upload.py")
HEADER = {"version": 3, "term": {"cols": 80, "rows": 24}, "timestamp": 1}
UPLOAD = "asciinema upload --server-url https://asciinema.org"


def run_hook(command, cwd):
    out = subprocess.run(
        [sys.executable, str(HOOK)],
        input=json.dumps({"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(cwd)}),
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return json.loads(out)["hookSpecificOutput"]["permissionDecision"] if out else None


def write_cast(path, header, output="hello"):
    path.write_text(json.dumps(header) + "\n" + json.dumps([0.1, "o", output]) + "\n")


class CastUploadTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_upload_of_cast_with_recorded_command_is_denied(self):
        write_cast(self.dir / "a.cast", {**HEADER, "command": "./game --userdir u/"})
        self.assertEqual(run_hook(f"{UPLOAD} a.cast", self.dir), "deny")

    def test_upload_of_cast_with_home_path_in_output_is_denied(self):
        write_cast(self.dir / "a.cast", HEADER, output="cwd /home/someone/repo")
        self.assertEqual(run_hook(f"ASCIINEMA_SERVER_URL=https://asciinema.org asciinema upload {self.dir}/a.cast",
                                  "/"), "deny")

    def test_upload_of_clean_cast_passes(self):
        write_cast(self.dir / "a.cast", {**HEADER, "title": "Cataclysm-BN fix: anthill ramp"})
        self.assertIsNone(run_hook(f"{UPLOAD} a.cast </dev/null", self.dir))

    def test_url_capture_after_clean_upload_passes(self):
        # The sed and jq quotes hold unbalanced parens. They stay inside the quotes, so the clean upload passes.
        write_cast(self.dir / "a.cast", HEADER)
        self.assertIsNone(run_hook(f"url=$({UPLOAD} a.cast </dev/null | sed -n 's/.*(\\(https[^)]*\\)).*/\\1/p')",
                                   self.dir))
        self.assertIsNone(run_hook(f"{UPLOAD} a.cast && echo \"$(jq -r '\"\\(.id)\"' f)\"", self.dir))
        # Read quotes, $'...', # comments, escapes and ${...} inside $(...) as bash does: braces in quotes, an
        # escaped # and ${v// #/_} start no span or comment, and `a\\ # it's` starts one. Each clean upload passes.
        for prefix in ('x=$(echo "$(echo "it\'s")")', "x=$(printf $'it\\'s')", "x=$(true # it's\n)",
                       "x=$(ls a\\ #b)", "x=$(echo a\\\n#b)", 'v="a b"; x=$(echo ${v// #/_})',
                       "x=$(jq '{a:1}' f)", "x=$(awk '{print $1}' f)", 'x=$(echo "{a}")',
                       "x=$(echo a\\\\ # it's\n)", "x=$(echo \\\n# it's\n)", "x=$(echo ${v:-'}'})",
                       "x=$(echo $${a)"):
            self.assertIsNone(run_hook(f"{prefix}; {UPLOAD} a.cast", self.dir), prefix)

    def test_upload_split_over_lines_reads_the_cast(self):
        # A backslash-newline inside the upload arguments joins the lines: a.cast is clean, so both forms pass.
        write_cast(self.dir / "a.cast", HEADER)
        self.assertIsNone(run_hook(f"{UPLOAD} \\\n  a.cast", self.dir))
        self.assertIsNone(run_hook("asciinema upload \\\n  --server-url https://asciinema.org a.cast", self.dir))

    def test_upload_of_cast_with_personal_data_is_denied(self):
        # Each cast holds one kind of personal data in its output, so each upload is denied.
        login, host = getpass.getuser(), socket.gethostname()
        for output in ("mail me at jane.doe@example.com", f"{login}@{host}:~$ ls", f"\x1b]0;{login}@{host}\x07",
                       "cache /run/user/1000/bus", "home /Users/jane/repo", "ghp_" + "a1" * 18,
                       "key AKIA" + "A1" * 8, "github_pat_" + "x" * 30):
            write_cast(self.dir / "a.cast", HEADER, output=output)
            self.assertEqual(run_hook(f"{UPLOAD} a.cast", self.dir), "deny", output)

    def test_upload_of_cast_with_json_escaped_home_path_is_denied(self):
        # JSON may write "/" as "\/"; the hook reads the decoded text, so /home/jane is still found.
        (self.dir / "a.cast").write_text(json.dumps(HEADER) + '\n[0.1, "o", "cwd \\/home\\/jane"]\n')
        self.assertEqual(run_hook(f"{UPLOAD} a.cast", self.dir), "deny")

    def test_upload_of_cast_with_recorded_keystrokes_is_denied(self):
        # An "i" event holds what was typed, such as a password, so the upload is denied.
        (self.dir / "a.cast").write_text(json.dumps(HEADER) + '\n[0.1, "i", "hunter2"]\n')
        self.assertEqual(run_hook(f"{UPLOAD} a.cast", self.dir), "deny")

    def test_upload_of_game_text_with_login_name_as_a_word_passes(self):
        # A login name such as "scarf" is also an item name; only user@host and paths count, so this passes.
        write_cast(self.dir / "a.cast", HEADER, output=f"You put on the {getpass.getuser()}. Turn 3 @ 12:00")
        self.assertIsNone(run_hook(f"{UPLOAD} a.cast", self.dir))

    def test_upload_with_server_option_first_still_reads_the_cast(self):
        write_cast(self.dir / "a.cast", HEADER, output="see /tmp/claude-1000/x/debug.log")
        self.assertEqual(run_hook(f"{UPLOAD} a.cast", self.dir), "deny")

    def test_upload_of_cast_named_by_variable_is_denied(self):
        self.assertEqual(run_hook(f"for f in a b; do {UPLOAD} $f.cast; done", self.dir), "deny")

    def test_upload_without_server_url_is_denied(self):
        write_cast(self.dir / "a.cast", HEADER)
        self.assertEqual(run_hook("asciinema upload a.cast", self.dir), "deny")

    def test_search_for_upload_text_passes(self):
        self.assertIsNone(run_hook("rg -n 'asciinema upload' notes.txt; echo '`asciinema upload <out.cast>`'", self.dir))

    def test_upload_behind_a_command_prefix_is_checked(self):
        write_cast(self.dir / "a.cast", {**HEADER, "command": "./game"})
        for command in ("timeout 60 {u} a.cast", "/usr/bin/{u} a.cast", "nohup {u} a.cast", "sudo {u} a.cast",
                        "time {u} a.cast", "bash -c '{u} a.cast'", "if {u} a.cast; then :; fi", "{{ {u} a.cast; }}",
                        "! {u} a.cast", "echo $({u} a.cast)", "echo `{u} a.cast`", "env -i {u} a.cast",
                        "nice {u} a.cast", "sudo -E {u} a.cast", "timeout -s KILL 60 {u} a.cast",
                        "command -p {u} a.cast", "stdbuf -oL {u} a.cast", "FOO='a b' {u} a.cast",
                        "echo a#b; {u} a.cast", "echo hi # note\n{u} a.cast", 'echo "$({u} a.cast)"',
                        'git commit -m "use `{u} a.cast`"', "echo x`{u} a.cast`", "true && {u} a.cast",
                        "$(echo) {u} a.cast", "cat <a 2>&1 | {u} a.cast"):
            self.assertEqual(run_hook(command.format(u=UPLOAD), self.dir), "deny", command)

    def test_upload_of_tilde_cast_is_read(self):
        with tempfile.TemporaryDirectory() as home:
            write_cast(Path(home, "a.cast"), {**HEADER, "command": "./game"})
            event = {"tool_name": "Bash", "cwd": "/", "tool_input": {"command": f"{UPLOAD} ~/a.cast"}}
            out = subprocess.run([sys.executable, str(HOOK)], env={"HOME": home}, input=json.dumps(event),
                                 capture_output=True, text=True, check=True).stdout
            self.assertIn('"deny"', out)

    def test_upload_of_unreadable_cast_is_denied(self):
        self.assertEqual(run_hook(f"{UPLOAD} missing.cast", self.dir), "deny")

    def test_upload_with_unparsable_quoting_is_denied(self):
        self.assertEqual(run_hook(f'{UPLOAD} "/abs/a;b.cast"', self.dir), "deny")

    def test_prose_that_mentions_the_command_passes(self):
        # `asciinema upload` inside a commit message, an echo string, a heredoc body, or with -h is no upload.
        for command in ('git commit -m "docs: explain asciinema upload of casts"', 'echo "asciinema upload a.cast"',
                        "cat > doc.md <<EOF\nRun asciinema upload x.cast\nEOF", "asciinema upload -h",
                        'git commit -m "docs: run \\`asciinema upload a.cast\\` with a server"',
                        'git commit -m "docs: mention \\$(asciinema upload a.cast)"',
                        "echo \"it's done\" ; git commit -m 'use `asciinema upload a.cast`'",
                        'git commit -m "fix: retry\n\nif asciinema upload fails, retry it"',
                        'git commit -m "x\n\n! asciinema upload is broken"', "echo '|' asciinema upload a.cast",
                        'echo ";" asciinema upload a.cast', "echo $((1<<2)) asciinema upload a.cast",
                        "cat <<<asciinema upload", "cat < asciinema upload",
                        "printf $'don\\'t\\n'; asciinema play a.cast",
                        "cat <<\\EOF\ndon't asciinema\nEOF"):
            self.assertIsNone(run_hook(command, self.dir), command)

    def test_long_commands_return_at_once(self):
        # `timeout` with 30 flags and no upload, and "upload" before 20000 mentions of asciinema, each return in
        # under 1 s.
        for command in ("timeout " + "-a " * 30 + "x", "echo upload; " + "asciinema " * 20000):
            started = time.monotonic()
            self.assertIsNone(run_hook(command, self.dir))
            self.assertLess(time.monotonic() - started, 1)

    def test_input_without_a_command_passes_silently(self):
        # `tool_input: null` and `"command": null` print nothing and exit 0.
        for tool_input in (None, {"command": None}, {}):
            event = {"tool_name": "Bash", "tool_input": tool_input, "cwd": "/"}
            done = subprocess.run([sys.executable, "-B", str(HOOK)], input=json.dumps(event), capture_output=True,
                                  text=True)
            self.assertEqual((done.returncode, done.stdout), (0, ""), tool_input)

    def test_other_asciinema_commands_pass(self):
        write_cast(self.dir / "a.cast", {**HEADER, "command": "./game"})
        self.assertIsNone(run_hook("asciinema play a.cast", self.dir))


if __name__ == "__main__":
    unittest.main()
