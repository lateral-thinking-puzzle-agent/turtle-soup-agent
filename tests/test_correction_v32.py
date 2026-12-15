import json
import unittest
from unittest.mock import Mock, patch
from types import SimpleNamespace
from src.game import play

from chat_api.gpt35_api import gpt35_messages
from src.correction_v32 import Correction, first_fork, triggered


class CorrectionTests(unittest.TestCase):
    def test_once_per_streak(self):
        no = ["```回答1：不是```"]
        self.assertFalse(triggered(no*4))
        self.assertTrue(triggered(no*5))
        self.assertFalse(triggered(no*6))
        self.assertFalse(triggered(no*10))
        for reset in ("是", "与此无关"):
            self.assertTrue(triggered(no*7 + [reset] + no*5))
            self.assertFalse(triggered(no*7 + [reset] + no*4))

    def test_budget(self):
        row = dict(question_turns=5, config=dict(max_turns=5),
                   host_records=[{}]*3 + [{}, {"content":"不是"}]*5)
        self.assertIsNone(first_fork(row))
        row["config"]["max_turns"] = 6
        self.assertEqual(first_fork(row), 5)

    def test_role_isolation(self):
        messages = [{"role":"system","content":"original"}, {"role":"user","content":"initial"}]
        for i in range(5):
            messages.extend([dict(role="assistant",content=f"问题{i+1}：下雨了吗？"),
                             dict(role="user",content="不是")])
        selector = Correction("汤面", 20)
        payload = json.dumps(dict(questions=["下雨了吗？","天黑了吗？","刮风了吗？"]))
        api = Mock(side_effect=[payload, "2", "问题7：后来呢？"])
        out = selector.select(api, messages)
        self.assertEqual(out, "问题6：" + selector.trace[0]["presented"][1])
        gen, vote = api.call_args_list
        self.assertEqual(gen.kwargs, {"reasoning_effort":"high"})
        self.assertEqual(vote.kwargs, {})
        self.assertEqual(json.loads(gen.args[0][1]["content"])["history"], messages[2:])
        self.assertEqual(len(selector.trace[0]["presented"]), 2)
        messages.extend([dict(role="assistant",content=out),dict(role="user",content="不是")])
        self.assertEqual(selector.select(api, messages), "问题7：后来呢？")
        api.assert_called_with(messages)

    @patch.dict("os.environ", LATEVAL_GPT35_API_KEY="test", LATEVAL_GPT35_MODEL="mock",
                LATEVAL_GPT35_REASONING_EFFORT="none")
    @patch("urllib.request.urlopen")
    def test_request_override(self, urlopen):
        urlopen.return_value.__enter__.return_value.read.return_value = b'{"choices":[{"message":{"content":"1"}}]}'
        gpt35_messages([], reasoning_effort="high")
        gpt35_messages([])
        self.assertEqual([json.loads(call.args[0].data)["reasoning_effort"]
                          for call in urlopen.call_args_list], ["high", "none"])

    @patch("src.game.offline_api")
    def test_premature_scores_stay_private(self, offline):
        host = Mock(side_effect=["分数：5 理由：秘密"] * 6 + ["回答6：是", "分数：3"])
        player = Mock(side_effect=[json.dumps({"questions":["下雨了吗？"]}), "答案：故事"])
        offline.side_effect = [host, player]
        args = SimpleNamespace(offline=True, skip_eval=False, language="Chinese", clues_mode="zero",
                               host="gpt4", player="gpt35", max_turns=6)
        pair = [dict(role="assistant",content="天黑了吗？"), dict(role="user",content="不是")]
        fork = dict(completed=5, host=[dict(role="assistant", content="不是")],
                    player=[{}, {}] + (pair*5)[:-1])
        result = play(dict(question="汤面", clue=""), dict(prompt_player="",prompt_tail_player="{Get}"),
                      args, fork=fork)
        self.assertEqual(result["score"], 3)
        self.assertTrue(result["selection_trace"][0]["host_format_reminder"])
        self.assertNotIn("秘密", str(result))
        self.assertNotIn("规则1", str(result["player_records"]))
