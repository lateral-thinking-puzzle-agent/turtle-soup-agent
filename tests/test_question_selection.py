import io
import json

from scripts.summarize_selection import report
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from src.game import ROOT, main
from src.question_selection import QuestionSelector, gain, rank, similarity


class SelectionTests(unittest.TestCase):
    def test_entropy(self):
        self.assertEqual(gain(['yes', 'no'], 2), 1)
        self.assertEqual(gain(['yes', 'no', 'unknown', 'unknown'], 4), .5)
        self.assertEqual(gain(['no', 'no'], 2), 0)
        self.assertIsNone(gain(['yes'], 3))

    def test_ranking(self):
        self.assertEqual(similarity('问题2：是否生病？', '是不是生病?'), 1)
        candidates = [dict(question=q, predictions=['yes', 'no'], relevance=r)
                      for q, r in [('是否生病？', 1), ('为什么？', 1), ('A？B？', 1),
                                   ('是否放假？', .5), ('是否放假？', .9)]]
        rows, best = rank(candidates, ['a', 'b'], ['是不是生病？'])
        self.assertEqual(best, '是否放假？')
        self.assertEqual([x.get('filtered') for x in rows],
                         ['history', 'format', 'format', 'candidate', None])
        self.assertTrue(rows[-1]['selected'])
        self.assertAlmostEqual(rank(candidates[-1:], [], [])[0][0]['score'], .94)

    def test_fallback(self):
        for raw in ['bad json', 'null', '{"action":"ask","candidates":[{}]}']:
            api = Mock(side_effect=[raw, '问题1：这是意外吗？'])
            selector = QuestionSelector('story', [], 'Chinese', 4)
            self.assertEqual(selector.select(api, []), '问题1：这是意外吗？')
            self.assertTrue(selector.trace[0]['fallback'])
            self.assertEqual(api.call_count, 2)

    def test_private_context(self):
        selector = QuestionSelector('story', [], 'Chinese', 4)
        api = Mock(return_value='```json\n{"action":"answer","answer":"猜测"}\n```')
        messages = [dict(role='system', content='system'), dict(role='user', content='original'),
                    dict(role='assistant', content='问题1：是意外吗？'), dict(role='user', content='回答1：是')]
        self.assertEqual(selector.select(api, messages), '答案：猜测')
        api.assert_called_once()
        context = json.loads(api.call_args.args[0][-1]['content'])
        self.assertEqual(context['history'], messages[2:])
        self.assertFalse(context['clues'])

    @patch('urllib.request.urlopen', side_effect=AssertionError('unexpected network'))
    def test_offline(self, _):
        for language in ['Chinese', 'English']:
            for turns in [1, 2]:
                with tempfile.TemporaryDirectory(dir=ROOT) as folder:
                    path = Path(folder) / 'record.json'
                    args = ['--offline', '--enable-selection', '--language', language,
                            '--number_control', '1', '--max_turns', str(turns), '--output', str(path)]
                    main(args)
                    row, = json.loads(path.read_text(encoding='utf8'))
                    self.assertTrue(row['valid'])
                    self.assertEqual(row['question_turns'], 1)
                    self.assertEqual(len(row['selection_trace']), turns)
                    entry = row['selection_trace'][0]
                    self.assertTrue(entry['candidates'][1]['selected'])
                    for key in ['player_records', 'host_records']:
                        self.assertNotIn(entry['candidates'][0]['question'], str(row[key]))
                    self.assertEqual(row['usage']['calls'], 0)
                    self.assertIn(entry['host_response'], row['player_records'][-2]['content'])
                    with self.assertRaises(ValueError):
                        main(args + ['--num-candidates', '2'])

    @patch.dict('os.environ', {
        'LATEVAL_GPT35_API_KEY': 'mock', 'LATEVAL_GPT4_API_KEY': 'mock',
        'LATEVAL_GPT35_MODEL': 'player', 'LATEVAL_GPT4_MODEL': 'host'}, clear=True)
    @patch('urllib.request.urlopen')
    def test_mock_transport(self, send):
        def proposal(question):
            return json.dumps(dict(action='ask', hypotheses=['private-A', 'private-B'],
                                   candidates=[dict(question=question, relevance=1,
                                                    predictions=['yes', 'no'])]))
        replies = ['好的', proposal('今天放假吗？'), '回答1：是', proposal('他是学生吗？'),
                   '回答2：与此无关', '{"action":"answer","answer":"猜测"}', '分数：5',
                   '判断结果：问题1: yes', '线索1是否与问题直接相关：yes' * 3,
                   '线索1是否与答案相关：yes' * 3]
        send.side_effect = [io.BytesIO(json.dumps(dict(choices=[dict(message=dict(content=r))]))
                                       .encode()) for r in replies]
        with tempfile.TemporaryDirectory(dir=ROOT) as folder:
            path = Path(folder) / 'mock.json'
            main(['--enable-selection', '--host', 'gpt4', '--number_control', '1',
                  '--output', str(path)])
            rows = json.loads(path.read_text(encoding='utf8'))
        requests = [json.loads(c.args[0].data) for c in send.call_args_list]
        self.assertEqual(len(requests), 10)
        self.assertEqual(rows[0]['usage']['calls'], 10)
        self.assertEqual([i for i, req in enumerate(requests) if req['model'] == 'player'], [1, 3, 5])
        for i in [1, 3, 5]:
            content = requests[i]['messages'][-1]['content']
            self.assertNotIn(rows[0]['answer'], content)
            self.assertNotIn(rows[0]['clue'], content)
            self.assertNotIn('private-A', content)
            self.assertEqual(len(json.loads(content)['history']), i - 1)
        stats = report(rows)
        self.assertEqual(stats['fallback_rate'], 0)
        self.assertEqual(stats['irrelevant_rate'], .5)
        self.assertEqual(stats['repeat_rate'], 0)
        self.assertEqual(stats['question_score_mean'], 1)
        self.assertEqual(stats['answer_score_mean'], 1)
