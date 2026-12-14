import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from src.game import ROOT, main
from src.question_selection_v2 import QuestionSelector, rank, strategy


class V2Tests(unittest.TestCase):
    def test_strategy(self):
        def phase(replies, remaining=10):
            return strategy([dict(role='user', content=f'回答1：{r}') for r in replies], remaining)
        self.assertEqual(phase([])[0], 'explore')
        self.assertEqual(phase(['不是'] * 3)[0], 'reset')
        self.assertEqual(phase(['与此无关'] * 2)[0], 'reset')
        self.assertIn('至少两个', phase(['不是'] * 5)[1])
        self.assertEqual(phase(['是'])[0], 'verify')
        self.assertEqual(phase(['不是'] * 3, 3)[0], 'verify')

    def test_subject_and_fact(self):
        def candidate(subject, target):
            return dict(question=f'{subject}是否排错了{target}？', fact=[subject, '排错', target],
                        pred='YN', C=1, R=1, P=0)
        rows, best = rank([candidate('小明', '取药队伍'), candidate('小李', '取药队伍'),
                           candidate('小明', '中药窗口')], ['a', 'b'], ['小明排错取药队伍了吗？'],
                          [('小明', '排错', '取药队伍')], 'explore')
        self.assertEqual(rows[0]['filtered'], 'history')
        self.assertEqual(best['fact'][0], '小李')
        self.assertEqual(rows[2]['penalty'], 0)
        self.assertFalse(best['gain_used'])

    def test_phase_ranking(self):
        options = [dict(question='原因成立吗？', C=1, R=1, P=0, pred='YU'),
                   dict(question='前提成立吗？', C=.3, R=.7, P=1, pred='YN')]
        for phase, index in [('reset', 1), ('verify', 0)]:
            _, best = rank(options, ['a', 'b'], [], [], phase)
            self.assertEqual(best['question'], options[index]['question'])

    def test_check_and_isolation(self):
        selector = QuestionSelector('汤面', [], 'Chinese', 4, 20)
        draft = dict(action='answer', answer='未验证的解释', gap='人物身份',
                     verify='他是学生吗？', core=True, causal=False, consistent=True)
        api = Mock(side_effect=[json.dumps(draft), json.dumps(dict(
            action='answer', answer='学生', core=True, causal=True, consistent=True))])
        history = [dict(role='system', content='system'), dict(role='user', content='original')]
        out = selector.select(api, history)
        self.assertEqual(out, '问题1：他是学生吗？')
        history.extend([dict(role='assistant', content=out), dict(role='user', content='回答1：是')])
        self.assertEqual(selector.select(api, history), '答案：学生')
        self.assertEqual(api.call_count, 2)
        self.assertNotIn('未验证的解释', api.call_args.args[0][1]['content'])

    def test_invalid_fallback(self):
        selector = QuestionSelector('story', [], 'English', 4, 20)
        api = Mock(side_effect=['not json', 'Question 1: Was it dark?'])
        self.assertTrue(selector.select(api, []).startswith('Question'))
        self.assertTrue(selector.trace[0]['fallback'])

    @patch('urllib.request.urlopen', side_effect=AssertionError('unexpected network'))
    def test_modes_resume_and_forced_answer(self, _):
        for language in ['Chinese', 'English']:
            for turns in [1, 2]:
                with tempfile.TemporaryDirectory(dir=ROOT) as folder:
                    path = Path(folder) / 'record.json'
                    args = ['--offline', '--enable-selection', '--language', language,
                            '--number_control', '1', '--max_turns', str(turns), '--output', str(path)]
                    main(args + ['--selection-version', '2'])
                    before = path.read_bytes()
                    main(args + ['--selection-version', '2'])
                    self.assertEqual(before, path.read_bytes())
                    row, = json.loads(before)
                    self.assertEqual(row['config']['selection_version'], 2)
                    self.assertEqual(row['question_turns'], 1)
                    self.assertEqual(len(row['selection_trace']), turns)
                    self.assertTrue(row['valid'])
                    self.assertNotIn(row['answer'], str(row['player_records']))
                    self.assertIn(row['selection_trace'][0]['host_response'], row['player_records'][-2]['content'])
                    with self.assertRaises(ValueError):
                        main(args)
