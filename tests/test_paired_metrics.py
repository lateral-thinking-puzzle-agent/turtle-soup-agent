import unittest
from unittest.mock import patch

from scripts.score_dimensions import calibrate
from scripts.score_paired import measure


class PairedMetricsTests(unittest.TestCase):
    def test_thresholds(self):
        self.assertEqual([calibrate(x) for x in (0, .49, .5, .79, .8, 1)],
                         [0, 0, .5, .79, 1, 1])
        for x in (-.1, 2, '0.9', True, float('nan')):
            with self.assertRaises(ValueError):
                calibrate(x)

    def test_reuse_when_not_reviewed(self):
        row = dict(id=0, yn_valid=True, question_score_is_valid=True, final_answer='text',
                   host_records=[{'content': 'text'}, {}], clue='a\nb',
                   eval_answer='是否与答案相关：yes\n是否与答案相关：no',
                   question_score=1, diversity=.6, question_turns=3, score=2)
        with patch('chat_api.gpt4_api.gpt4_request') as judge:
            self.assertEqual(measure(row, row, False)['ac'], .5)
            judge.assert_not_called()
        row['eval_answer'] = 'invalid'
        with self.assertRaises(ValueError):
            measure(row, row, False)
