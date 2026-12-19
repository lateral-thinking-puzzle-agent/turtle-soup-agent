import json
import unittest
from unittest.mock import Mock

from scripts.replay_correction import prefix
from src.game import ROOT, load_file, needs_review
from src.memory_working_mechanism import TriggeredMemory, WorkingMechanismMemory
from src.player import Player


class ReviewTests(unittest.TestCase):
    def test_requires_a_remaining_turn(self):
        history = [{}] * 3 + [{}, {'content': '不是'}] * 5
        self.assertFalse(needs_review(history))
        self.assertTrue(needs_review(history + [{}, {'content': '是'}]))

    def test_review_call_is_explicit(self):
        player = Player('gpt35')
        player.api_func = Mock(return_value='答案：测试')
        player.query_player('test', force_answer=True, review=True)
        self.assertEqual(player.api_func.call_args.kwargs,
                         dict(reasoning_effort='high', request_purpose='final_review'))

    def test_control_answer_and_grade_excluded(self):
        row = next(x for x in load_file(next((ROOT / 'data/baselines').glob('deepseek*.json')))
                   if x['question_turns'] == x['config']['max_turns'] and x['final_answer'])
        template = load_file(ROOT / 'data/prompt_template/Chinese.json')
        row['host_records'][-1]['content'] = 'private_grade'
        row['player_records'][-1]['content'] = 'private_draft'
        fork = prefix(row, row, template, row['question_turns'])
        self.assertNotIn('private_', json.dumps(fork))
        row['player_records'][-2]['content'] = 'tampered'
        with self.assertRaises(ValueError):
            prefix(row, row, template, row['question_turns'])

    def test_streak_bounds_still_reject_unseen_evidence(self):
        memory = TriggeredMemory(None, 'story')
        for i in range(4):
            memory.observe(str(i), '是')
        refs = ['story'] + [f'turn:{i}' for i in range(1, 5)]
        data = dict(contrast='x'*182, hypotheses=[dict(text='idea', evidence=refs)], open_questions=[])
        self.assertEqual(memory._validate(data), data)
        with self.assertRaises(ValueError):
            WorkingMechanismMemory(None, 'story')._validate(data)
        refs[-1] = 'turn:5'
        with self.assertRaises(ValueError):
            memory._validate(data)
