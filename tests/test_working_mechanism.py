import copy
import json
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from src.memory_working_mechanism import WorkingMechanismMemory


def notes():
    return {'contrast': '独自和陪同条件下所需工具不同，具体中间作用未知。',
            'hypotheses': [{'text': '工具可能补足个人暂时欠缺的能力，但具体能力及代劳方式尚未确认。', 'evidence': ['story']}],
            'open_questions': [{'text': '陪同者具体替代什么动作，是否实际代劳尚未得到反馈。', 'evidence': ['story']}]}


class WorkingMemoryTests(unittest.TestCase):
    def test_semantic_updates_bounded_public_only_and_not_facts(self):
        calls = []
        def writer(history, **kwargs):
            payload = json.loads(history[-1]['content'])
            self.assertEqual(len(payload['public_sources']), payload['as_of_turn'])
            self.assertNotIn('answer', payload)
            self.assertEqual(kwargs['reasoning_effort'], 'high')
            self.assertEqual(kwargs['max_tokens'], 8192)
            calls.append(payload['as_of_turn'])
            return json.dumps(notes(), ensure_ascii=False)
        memory = WorkingMechanismMemory(writer, '一个人独自出门带工具。')
        memory.initialize()
        for turn in range(1, 21):
            if turn <= 6:
                self.assertIsNone(memory.render())
            memory.observe(f'问题{turn}：完整命题{turn}吗？', '回答：不是')
            if turn == 6:
                self.assertIsNotNone(memory.render())
        self.assertEqual(calls, [6, 11, 16])
        self.assertIsNone(memory.render())
        self.assertEqual(memory.ground_answer('答案：原文'), '答案：原文')
        state = memory.to_dict()
        self.assertEqual(len(state['excluded_hypotheses']), 20)
        self.assertEqual(len(state['confirmed_facts']), 1)
        self.assertTrue(all(h.get('status') == 'unverified_mechanism' for h in memory.hypotheses))

    def test_failed_refresh_quarantines_notes_without_false_exclusion(self):
        responses = iter([json.dumps(notes(), ensure_ascii=False), '{INVALID}'])
        memory = WorkingMechanismMemory(lambda *a, **k: next(responses), '公开题面')
        memory.initialize()
        for turn in range(1, 12):
            memory.observe(f'问题{turn}：是否为天气原因？', '回答：与此无关')
        self.assertFalse(memory.active_valid)
        self.assertIsNone(memory.render())
        self.assertEqual(memory.to_dict()['excluded_hypotheses'], [])
        self.assertEqual(memory.hypotheses[0]['status'], 'quarantined_after_writer_failure_not_false')

    def test_future_references_and_fact_writing_rejected(self):
        memory = WorkingMechanismMemory(None, '公开题面')
        bad = notes()
        bad['hypotheses'][0]['evidence'] = ['turn:99']
        with self.assertRaises(ValueError):
            memory._validate(bad)
        bad = notes()
        bad['confirmed_facts'] = []
        with self.assertRaises(ValueError):
            memory._validate(bad)

    def test_official_game_keeps_first_six_inputs_and_raw_output(self):
        import chat_api.gpt35_api as a
        import chat_api.gpt4_api as h
        from src.game import ROOT, load_file, play
        captured, results = {}, {}
        for mode in ('none', 'mechanism_working'):
            calls = []
            def actor(history, **kwargs):
                calls.append(copy.deepcopy(history))
                return f'问题{len(calls)}：这是完整命题吗？' if len(calls) <= 6 else '答案：原始答案'
            def host(history, **kwargs):
                if kwargs.get('request_purpose') == 'memory_working_update':
                    self.assertNotIn('PRIVATE_GOLD', json.dumps(history, ensure_ascii=False))
                    return json.dumps(notes(), ensure_ascii=False)
                self.assertEqual(kwargs['temperature'], .3)
                self.assertEqual(kwargs['top_p'], .7)
                return 'Ready' if len(history) == 2 else ('分数：3' if history[-1]['content'].startswith('答案') else '回答：是')
            args = SimpleNamespace(player='gpt35', host='gpt4', language='Chinese', offline=False,
                                   memory_mode=mode, max_turns=20, clues_mode='zero', skip_eval=True)
            with patch.object(a, 'gpt35_messages', actor), patch.object(h, 'gpt4_messages', host), patch.object(h, 'hangyan_gpt_messages', host):
                results[mode] = play({'id': 999, 'question': '公开题面。', 'answer': 'PRIVATE_GOLD', 'clue': 'PRIVATE_CLUE'},
                                     load_file(ROOT / 'data/prompt_template/Chinese.json'), args)
            captured[mode] = calls
        self.assertEqual(captured['none'][:6], captured['mechanism_working'][:6])
        self.assertEqual(captured['none'][6][:-1], captured['mechanism_working'][6][:-1])
        self.assertIn('<public_memory_note>', captured['mechanism_working'][6][-1]['content'])
        self.assertEqual(results['mechanism_working']['final_answer'], '答案：原始答案')
        self.assertNotIn('<public_memory_note>', str(results['mechanism_working']['player_records']))

    def test_main_host_uses_official_temperature(self):
        from src.host import Host
        host = Host('gpt4')
        captured = []
        def api(history, **kwargs):
            captured.append(kwargs)
            return '???2'
        host.host_api = api
        host.query_host('???????')
        self.assertEqual(captured[0]['temperature'], .3)
        self.assertEqual(captured[0]['top_p'], .7)
