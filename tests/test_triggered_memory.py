import json
import unittest
from unittest.mock import Mock
from types import SimpleNamespace

from src.correction_v32 import Correction
from src.memory_working_mechanism import TriggeredMemory, streak_class
from src.player import Player


class TriggeredMemoryTests(unittest.TestCase):
    def test_pilot_limits_are_opt_in(self):
        data = dict(contrast='x'*181, hypotheses=[], open_questions=[])
        pilot = streak_class(SimpleNamespace(streak_v1=True))(None, 'story')
        current = streak_class(SimpleNamespace())(None, 'story')
        self.assertNotEqual(pilot.version, current.version)
        self.assertEqual(pilot.evidence_limit, 4)
        with self.assertRaises(ValueError):
            pilot._validate(data)
        self.assertEqual(current._validate(data), data)

    def test_schedule_and_budget(self):
        writer = Mock(return_value=json.dumps(dict(contrast="", hypotheses=[], open_questions=[])))
        memory = TriggeredMemory(writer, "story")
        memory.initialize()
        for i, reply in enumerate(["不是"] * 4 + ["是"] + ["不是"] * 15):
            memory.observe(f"问题{i+1}：test?", reply)
        self.assertEqual([r["turn"] for r in memory.requests], [10, 15])
        self.assertEqual(len(memory.requests[0]["input"]["public_sources"]), 10)
        self.assertEqual(writer.call_count, 2)

    def test_memo_does_not_mask_trigger_or_change_history(self):
        player = Player("gpt35")
        player.selector = Correction("story", 20)
        player.add_query("story")
        for i in range(5):
            player.add_output(f"问题{i+1}：test?")
            if i < 4:
                player.add_query("不是")
        player.api_func = Mock(return_value=json.dumps({"questions": ["下雨了吗？"]}))
        player.query_player("不是", "memo")
        context = json.loads(player.api_func.call_args.args[0][1]["content"])
        self.assertEqual(context["public_memory_note"], "memo")
        self.assertEqual(context["history"], player.mess_list[2:-1])
        self.assertTrue(player.selector.trace[0]["triggered"])
        self.assertNotIn("memo", str(player.mess_list))
