import json
import unittest
from unittest.mock import Mock

from src.question_selection_v3 import PROMPT, QuestionSelector, rank, strategy


class V3Tests(unittest.TestCase):
    def test_feedback_and_budget(self):
        for replies, remaining, expected in [
            ([], 20, "explore"), (["是"], 8, "deepen"), (["不是"] * 3, 10, "reset"),
            (["与此无关"] * 2, 9, "reset"), (["是"], 3, "verify")
        ]:
            history = [dict(role="user", content="回答1：" + x) for x in replies]
            self.assertEqual(strategy(history, remaining)[0], expected)

    def test_preference_and_position(self):
        candidates = [dict(type=kind, question=kind + "?", pred="YN")
                      for kind in ("cause", "alternative", "premise")]
        for phase, recent, expected in [("deepen", "Y", "cause"), ("reset", "NNN", "premise")]:
            for options in [candidates, candidates[::-1]]:
                rows, pick = rank(options, ["A", "B"], [], phase, recent)
                self.assertEqual(pick["type"], expected)
                self.assertFalse(pick["gain_used"])
        self.assertGreater(rank(candidates, [], [], "reset", "NNNNN")[1]["bonus"], pick["bonus"])

    def test_gap_and_public_history(self):
        player = QuestionSelector("汤面", [], "Chinese", 3, 20)
        api = Mock(return_value=json.dumps(dict(answer="他按错按钮了。", gap="他看错了吗？")))
        messages = [dict(role="system", content=""), dict(role="user", content="汤面")]
        q = player.select(api, messages)
        self.assertEqual(q, "问题1：他看错了吗？")
        messages.extend([dict(role="assistant", content=q), dict(role="user", content="回答1：是")])
        self.assertEqual(player.select(api, messages), "答案：他按错按钮了。")
        self.assertEqual(api.call_count, 2)
        self.assertNotIn("按错按钮", api.call_args.args[0][1]["content"])
        api.return_value = json.dumps(dict(answer="完整解释", gap=""))
        self.assertEqual(QuestionSelector("汤面", [], "Chinese", 3, 20).select(api, messages[:2]),
                         "答案：完整解释")

    def test_prompt_example_and_verification(self):
        proposal = json.loads(PROMPT[PROMPT.index("{"):])
        self.assertEqual(len(proposal["hypotheses"]), 3)
        questions = proposal["candidates"]
        self.assertEqual([q["type"] for q in questions], ["premise", "cause", "alternative"])
        for q in questions:
            self.assertRegex(q["pred"], r"^[YNIU]{3}$")
        self.assertEqual((proposal["answer"], proposal["gap"]), ("", ""))
        proposal.update(answer="暂定故事", gap=questions[2]["question"])
        player = QuestionSelector("汤面", [], "Chinese", 3, 20)
        api = Mock(return_value=json.dumps(proposal))
        self.assertEqual(player.select(api, [{}, {}]), "问题1：" + proposal["gap"])
        self.assertEqual(player.trace[-1]["action"], "verify")
        self.assertTrue(player.trace[-1]["candidates"][2]["selected"])
