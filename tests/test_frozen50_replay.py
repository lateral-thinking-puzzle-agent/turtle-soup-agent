"""Replay saved50 inputs/outputs locally; never calls a model or regrades."""
import json
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from src.game import ROOT, load_file, play


class Frozen50ReplayTests(unittest.TestCase):
    def test_all_saved_player_and_writer_inputs_are_unchanged(self):
        import chat_api.gpt35_api as actor_api
        import chat_api.gpt4_api as host_api
        paths = sorted((ROOT / 'data/results/live/working_mechanism_full50_r1/working').glob('id_*.json'))
        self.assertEqual(len(paths), 50)
        template = load_file(ROOT / 'data/prompt_template/Chinese.json')
        for path in paths:
            saved = load_file(path)[0]
            with self.subTest(id=saved['id']):
                counters = {'player': 0, 'writer': 0}
                def actor(history, **kwargs):
                    receipt = saved['actual_player_transports'][counters['player']]
                    self.assertEqual(history, receipt['messages'])
                    counters['player'] += 1
                    return receipt['raw_output']
                def host(history, **kwargs):
                    if kwargs.get('request_purpose') == 'memory_working_update':
                        request = saved['memory_requests'][counters['writer']]
                        self.assertEqual(json.loads(history[-1]['content']), request['input'])
                        self.assertEqual(kwargs['reasoning_effort'], 'high')
                        self.assertEqual(kwargs['max_tokens'], 8192)
                        counters['writer'] += 1
                        return request['raw_output']
                    self.assertEqual(kwargs['temperature'], .3)
                    self.assertEqual(kwargs['top_p'], .7)
                    if len(history) == 2:
                        return template['host_replace']
                    self.assertEqual(history, saved['host_records'][:len(history)])
                    return saved['host_records'][len(history)]['content']
                args = SimpleNamespace(player='gpt35', host='gpt4', language='Chinese', offline=False,
                                       memory_mode='mechanism_working', max_turns=20, clues_mode='zero', skip_eval=True)
                item = {key: saved[key] for key in ('id', 'question', 'answer', 'clue')}
                with patch.object(actor_api, 'gpt35_messages', actor), patch.object(host_api, 'gpt4_messages', host), \
                        patch.object(host_api, 'hangyan_gpt_messages', host):
                    result = play(item, template, args)
                self.assertEqual(result['score'], saved['score'])
                self.assertEqual(result['question_turns'], saved['question_turns'])
                self.assertEqual(result['final_answer'], saved['final_answer'])
                self.assertEqual(result['player_records'], saved['player_records'])
                self.assertEqual(result['host_records'], saved['host_records'])
                self.assertEqual(counters['player'], len(saved['actual_player_transports']))
                self.assertEqual(counters['writer'], len(saved['memory_requests']))
