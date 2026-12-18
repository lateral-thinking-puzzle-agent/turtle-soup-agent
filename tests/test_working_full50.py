import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from chat_api.budget_guard import BudgetStop, DeepSeekBudgetGuard
from scripts.run_working_full50 import make_pair, metrics, restore_guard
from scripts.working_checkpoint import ExactPublicCheckpoint


class Full50Tests(unittest.TestCase):
    def test_exact_checkpoint_reuses_paid_prefix_without_network_or_reroll(self):
        import urllib.request
        old = {'model': 'deepseek-v4-flash', 'messages': [{'role': 'user', 'content': 'old'}]}
        pending = {'model': 'deepseek-v4-flash', 'messages': [{'role': 'user', 'content': 'next'}]}
        row = {'technical_error': {'type': 'BudgetStop', 'message': 'Balance check failed; paid requests stopped'},
               'paid_returned_usage': {'calls': 1}}
        with tempfile.TemporaryDirectory() as folder:
            paths = [Path(folder) / '1.json', Path(folder) / '2.json']
            paths[0].write_text(json.dumps({'status': 'returned', 'request': old, 'response': {'choices': [{'message': {'content': 'original'}}]}}))
            paths[1].write_text(json.dumps({'status': 'before_transport', 'request': pending}))
            checkpoint = ExactPublicCheckpoint(row, paths)
            def request(value):
                return urllib.request.Request('https://api.deepseek.com/chat/completions', data=json.dumps(value).encode())
            with patch('urllib.request.urlopen', side_effect=AssertionError('No network in cached replay')):
                self.assertEqual(json.load(checkpoint.response(request(old)))['choices'][0]['message']['content'], 'original')
                self.assertIsNone(checkpoint.response(request(pending)))
            self.assertTrue(checkpoint.live_started)
            checkpoint = ExactPublicCheckpoint(row, paths)
            with self.assertRaises(BudgetStop):
                checkpoint.response(request(pending))

    def test_balance_read_retry_never_repeats_completion_post(self):
        attempts = []
        def transport(request, **kwargs):
            attempts.append(request.full_url)
            if len(attempts) <= 2:
                raise TimeoutError('read-only balance timeout')
            return io.BytesIO(json.dumps({'is_available': True, 'balance_infos': [{'currency': 'CNY', 'total_balance': '9.27'}]}).encode())
        with tempfile.TemporaryDirectory() as folder, patch('chat_api.budget_guard.time.sleep'):
            guard = DeepSeekBudgetGuard('LOCAL_SECRET', Path(folder) / 'budget.json', transport=transport)
        self.assertEqual(len(attempts), 3)
        self.assertTrue(all(url.endswith('/user/balance') for url in attempts))
        self.assertEqual(guard.spent_upper, 0)

    def test_missing_grade_cannot_be_an_identical_answer_gain(self):
        control = {'valid': True, 'score': 3, 'final_answer': '', 'question_turns': 12}
        memory = {'id': 20, 'valid': False, 'score': None, 'final_answer': '', 'question_turns': 0}
        pair = make_pair(control, memory)
        self.assertIsNone(pair['treatment_score'])
        self.assertFalse(pair['identical_answer_grade_shared'])
        result = metrics([pair])
        self.assertFalse(result['all_valid'])
        self.assertFalse(result['recorded_score_objective_met'])

    def test_resume_preserves_costs_and_refuses_uncertain_paid_request(self):
        def transport(request, **kwargs):
            return io.BytesIO(json.dumps({'is_available': True, 'balance_infos': [{'currency': 'CNY', 'total_balance': '9.27'}]}).encode())
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'budget.json'
            old = DeepSeekBudgetGuard('LOCAL_SECRET', path, limit_cny=9, transport=transport, max_output_tokens=8192)
            old.spent_upper = 1.23
            old.events.append({'status': 'returned', 'usage': {'prompt_tokens': 4, 'completion_tokens': 5}})
            old.save()
            with patch('urllib.request.urlopen', transport):
                restored = restore_guard('LOCAL_SECRET', path)
            self.assertEqual(restored.spent_upper, 1.23)
            self.assertEqual(restored.floor, old.floor)
            self.assertEqual(restored.limit, 9)
            self.assertNotIn('LOCAL_SECRET', path.read_text())
            restored.events.append({'status': 'reserved'})
            restored.save()
            with self.assertRaises(BudgetStop):
                restore_guard('LOCAL_SECRET', path)

    def test_score_drop_never_passes_from_shorter_games(self):
        pair = {'baseline_valid': True, 'treatment_valid': True, 'baseline_score': 4,
                'treatment_score': 3, 'baseline_questions': 20, 'treatment_questions': 8}
        result = metrics([pair] * 50)
        self.assertTrue(result['all_valid'])
        self.assertFalse(result['recorded_score_objective_met'])
        self.assertFalse(result['recorded_equal_or_higher_score_fewer_questions'])
