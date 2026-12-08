import unittest

from zellij_resurrect import resurrect_command


class ResurrectCommandTest(unittest.TestCase):
    def test_claude_resumes_the_started_session(self):
        self.assertEqual(
            resurrect_command("claude", {"session_id": "abc"}, ["claude"]),
            ["claude", "--resume", "abc"],
        )

    def test_agy_resumes_the_root_conversation(self):
        event = {"conversationId": "c1", "rootConversationId": "c1"}
        self.assertEqual(resurrect_command("agy", event, ["agy"]), ["agy", "--conversation", "c1"])

    def test_agy_skips_a_subagent_conversation(self):
        event = {"conversationId": "c2", "rootConversationId": "c1"}
        self.assertIsNone(resurrect_command("agy", event, ["agy"]))

    def test_print_mode_runs_are_skipped(self):
        for argv in (["claude", "-p", "hi"], ["claude", "--print"], ["agy", "--prompt", "hi"]):
            self.assertIsNone(resurrect_command(argv[0], {"session_id": "abc", "conversationId": "c1"}, argv))

    def test_missing_id_is_skipped(self):
        self.assertIsNone(resurrect_command("claude", {}, ["claude"]))


if __name__ == "__main__":
    unittest.main()
