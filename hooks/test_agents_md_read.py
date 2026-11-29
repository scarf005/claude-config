import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HOOK = Path(__file__).with_name("agents_md_read.py")


class AgentsMdReadTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name, "repo")
        (self.root / ".git/worktrees/lane").mkdir(parents=True)
        (self.root / "src/sub").mkdir(parents=True)
        (self.root / "AGENTS.md").write_text("rules\n")
        (self.root / "src/sub/AGENTS.md").write_text("sub rules\n")
        self.lane = Path(self.temp.name, "lane")
        self.lane.mkdir()
        (self.lane / ".git").write_text(f"gitdir: {self.root}/.git/worktrees/lane\n")
        (self.lane / "AGENTS.md").write_text("rules\n")

    def tearDown(self):
        self.temp.cleanup()

    def run_hook(self, path, reads, agent_reads=None):
        def write(transcript, paths):
            transcript.parent.mkdir(parents=True, exist_ok=True)
            transcript.write_text("".join(json.dumps({"type": "assistant", "message": {"content": [
                {"type": "tool_use", "name": "Read", "input": {"file_path": str(p)}}]}}) + "\n" for p in paths))

        transcript = Path(self.temp.name, "t.jsonl")
        write(transcript, reads)
        data = {"tool_name": "Edit", "tool_input": {"file_path": str(path)}, "transcript_path": str(transcript)}
        if agent_reads is not None:
            write(Path(self.temp.name, "t/subagents/agent-a1.jsonl"), agent_reads)
            data["agent_id"] = "a1"
        return subprocess.run([sys.executable, str(HOOK)], input=json.dumps(data), capture_output=True,
                              text=True, check=True).stdout

    def test_subagent_edit_checks_the_subagent_transcript(self):
        # Claude Code gives a subagent's hook the parent transcript path plus agent_id. Allow the edit after a
        # Read of AGENTS.md in t/subagents/agent-a1.jsonl. Deny it when only the parent t.jsonl has the Read.
        self.assertEqual(self.run_hook(self.root / "a.cpp", [], [self.root / "AGENTS.md"]), "")
        self.assertIn('"deny"', self.run_hook(self.root / "a.cpp", [self.root / "AGENTS.md"], []))

    def test_denies_edit_until_root_agents_md_is_read(self):
        # Editing repo/src/a.cpp with no Read is denied and names repo/AGENTS.md; after the Read it passes.
        output = self.run_hook(self.root / "src/a.cpp", [])
        self.assertIn('"deny"', output)
        self.assertIn(str(self.root / "AGENTS.md"), output)
        self.assertEqual(self.run_hook(self.root / "src/a.cpp", [self.root / "AGENTS.md"]), "")

    def test_requires_nested_agents_md(self):
        # repo/src/sub/b.cpp also needs repo/src/sub/AGENTS.md.
        output = self.run_hook(self.root / "src/sub/b.cpp", [self.root / "AGENTS.md"])
        self.assertIn(str(self.root / "src/sub/AGENTS.md"), output)

    def test_accepts_read_in_another_worktree_of_the_same_repository(self):
        # A Read of lane/AGENTS.md covers an edit in the main checkout, and the reverse.
        self.assertEqual(self.run_hook(self.root / "x.cpp", [self.lane / "AGENTS.md"]), "")
        self.assertEqual(self.run_hook(self.lane / "x.cpp", [self.root / "AGENTS.md"]), "")

    def test_ignores_files_outside_repositories_and_repositories_without_agents_md(self):
        # A scratch file outside any repository and a repository without AGENTS.md pass with no Read.
        self.assertEqual(self.run_hook(Path(self.temp.name, "scratch.txt"), []), "")
        os.remove(self.root / "AGENTS.md")
        self.assertEqual(self.run_hook(self.root / "x.cpp", []), "")


if __name__ == "__main__":
    unittest.main()
