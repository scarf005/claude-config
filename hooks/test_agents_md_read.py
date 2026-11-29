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

    def test_read_through_a_symlink_counts(self):
        # CLAUDE.md in another directory is a symlink to repo/AGENTS.md. A Read of the link allows the edit.
        link = Path(self.temp.name, "cfg/CLAUDE.md")
        link.parent.mkdir()
        link.symlink_to(self.root / "AGENTS.md")
        self.assertEqual(self.run_hook(self.root / "a.cpp", [link]), "")

    def test_symlinked_agents_md_and_repository_count(self):
        # Allow an edit in repo after a Read of repo/AGENTS.md, a symlink to repo/.rules. Also allow it when the
        # Read and the edit both go through lane2, a symlink to repo.
        (self.root / "AGENTS.md").rename(self.root / ".rules")
        (self.root / "AGENTS.md").symlink_to(".rules")
        os.remove(self.root / "src/sub/AGENTS.md")
        self.assertEqual(self.run_hook(self.root / "src/a.cpp", [self.root / "AGENTS.md"]), "")
        via = Path(self.temp.name, "lane2")
        via.symlink_to(self.root)
        self.assertEqual(self.run_hook(via / "a.cpp", [via / "AGENTS.md"]), "")

    def test_agents_md_linked_outside_repositories_needs_its_own_read(self):
        # repo/AGENTS.md is a symlink to shared/RULES.md outside any repository. A Read of other/AGENTS.md, also
        # outside a repository, does not cover it: deny the edit. A Read of repo/AGENTS.md allows it.
        shared = Path(self.temp.name, "shared/RULES.md")
        shared.parent.mkdir()
        shared.write_text("rules\n")
        os.remove(self.root / "AGENTS.md")
        (self.root / "AGENTS.md").symlink_to(shared)
        other = Path(self.temp.name, "other/AGENTS.md")
        other.parent.mkdir()
        other.write_text("x\n")
        self.assertIn('"deny"', self.run_hook(self.root / "a.cpp", [other]))
        self.assertEqual(self.run_hook(self.root / "a.cpp", [self.root / "AGENTS.md"]), "")

    def test_subagent_edit_checks_the_subagent_transcript(self):
        # Claude Code gives a subagent's hook the parent transcript path plus agent_id. Allow the edit after a
        # Read of AGENTS.md in t/subagents/agent-a1.jsonl. Deny it when only the parent t.jsonl has the Read.
        self.assertEqual(self.run_hook(self.root / "a.cpp", [], [self.root / "AGENTS.md"]), "")
        self.assertIn('"deny"', self.run_hook(self.root / "a.cpp", [self.root / "AGENTS.md"], []))

    def test_fork_edit_counts_reads_the_fork_inherited(self):
        # A fork's file starts with a fork-context-ref line that points at the parent transcript t.jsonl and
        # the last parent entry the fork got (uuid u1). Count a parent Read of AGENTS.md at u1. Ignore one
        # the parent made after the fork point (u2).
        def read(uuid, path):
            return json.dumps({"type": "assistant", "uuid": uuid, "message": {"content": [
                {"type": "tool_use", "name": "Read", "input": {"file_path": str(path)}}]}}) + "\n"

        fork = Path(self.temp.name, "t/subagents/agent-f1.jsonl")
        fork.parent.mkdir(parents=True)
        fork.write_text(json.dumps({"type": "fork-context-ref", "parentSessionId": "t", "parentLastUuid": "u1"}))
        parent = Path(self.temp.name, "t.jsonl")
        data = {"tool_name": "Edit", "tool_input": {"file_path": str(self.root / "a.cpp")},
                "transcript_path": str(parent), "agent_id": "f1"}

        def run(text):
            parent.write_text(text)
            return subprocess.run([sys.executable, str(HOOK)], input=json.dumps(data), capture_output=True,
                                  text=True, check=True).stdout

        self.assertEqual(run(read("u1", self.root / "AGENTS.md")), "")
        self.assertIn('"deny"', run(read("u1", "x.txt") + read("u2", self.root / "AGENTS.md")))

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
