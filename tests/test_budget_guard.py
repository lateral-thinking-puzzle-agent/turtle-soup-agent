import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import urllib.request

from chat_api.budget_guard import DeepSeekBudgetGuard, BudgetStop


class BudgetGuardTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / 'budget.json'
        self.paid = 0

    def transport(self, req, **kwargs):
        if req.full_url.endswith('/user/balance'):
            value = {'is_available': True, 'balance_infos': [{'currency': 'CNY', 'total_balance': '13.49'}]}
        else:
            self.paid += 1
            value = {'usage': {'prompt_tokens': 10, 'completion_tokens': 5}, 'choices': []}
        return io.BytesIO(json.dumps(value).encode())

    def request(self, cap=1024):
        body = {'model': 'deepseek-v4-flash', 'max_tokens': cap, 'messages': [{'role': 'user', 'content': 'PUBLIC'}]}
        return urllib.request.Request('https://api.deepseek.com/chat/completions', data=json.dumps(body).encode())

    def test_reserves_and_logs_without_credentials(self):
        guard = DeepSeekBudgetGuard('SECRET', self.path, transport=self.transport)
        with guard(self.request()) as response:
            json.load(response)
        self.assertEqual(self.paid, 1)
        self.assertGreater(guard.spent_upper, 0)
        self.assertNotIn('SECRET', self.path.read_text())
        self.assertEqual(guard.finish(), 13.49)

    def test_budget_never_exceeds_verified_prepaid_balance(self):
        guard = DeepSeekBudgetGuard('SECRET', self.path, limit_cny=100, transport=self.transport)
        self.assertAlmostEqual(guard.limit, 13.44)
        self.assertLessEqual(guard.limit, guard.start_balance - guard.reserve)

    def test_budget_stops_before_charging_and_stays_stopped(self):
        guard = DeepSeekBudgetGuard('SECRET', self.path, limit_cny=0.001, transport=self.transport)
        with self.assertRaises(BudgetStop):
            guard(self.request())
        with self.assertRaises(BudgetStop):
            guard(self.request())
        self.assertEqual(self.paid, 0)

    def test_missing_cap_or_wrong_model_never_charged(self):
        guard = DeepSeekBudgetGuard('SECRET', self.path, transport=self.transport)
        with self.assertRaises(BudgetStop):
            guard(self.request(None))
        request = self.request()
        value = json.loads(request.data)
        value['model'] = 'deepseek-v4-pro'
        request.data = json.dumps(value).encode()
        with self.assertRaises(BudgetStop):
            guard(request)
        self.assertEqual(self.paid, 0)

    def test_transport_failure_retains_reservation_and_forbids_retry(self):
        def transport(req, **kwargs):
            if req.full_url.endswith('/user/balance'):
                return self.transport(req, **kwargs)
            self.paid += 1
            raise TimeoutError('uncertain completion')
        guard = DeepSeekBudgetGuard('SECRET', self.path, transport=transport)
        with self.assertRaises(TimeoutError):
            guard(self.request())
        with self.assertRaises(BudgetStop):
            guard(self.request())
        self.assertGreater(guard.spent_upper, 0)
        self.assertEqual(self.paid, 1)

    def test_transient_post_response_file_lock_never_repeats_paid_request(self):
        guard = DeepSeekBudgetGuard('SECRET', self.path, transport=self.transport)
        original = Path.replace
        attempts = []

        def busy(path, target):
            attempts.append(1)
            # Reservation save succeeds; the response save is briefly locked.
            if len(attempts) in (2, 3):
                raise PermissionError('Simulated Windows file lock')
            return original(path, target)

        with patch.object(Path, 'replace', new=busy), patch('chat_api.budget_guard.time.sleep'):
            with guard(self.request()) as response:
                json.load(response)
        self.assertEqual(self.paid, 1)
        self.assertEqual(len(attempts), 4)
        self.assertFalse(guard.blocked)
        self.assertEqual(guard.events[-1]['status'], 'returned')
        self.assertAlmostEqual(guard.spent_upper, (10 * 2 + 5 * 8) / 1e6 * 1.1)

    def test_persistent_file_lock_is_bounded_and_prevents_paid_request(self):
        guard = DeepSeekBudgetGuard('SECRET', self.path, transport=self.transport)
        with patch.object(Path, 'replace', side_effect=PermissionError('locked')) as rename, patch('chat_api.budget_guard.time.sleep'):
            with self.assertRaises(PermissionError):
                guard(self.request())
        self.assertEqual(rename.call_count, 6)
        self.assertEqual(self.paid, 0)

    def test_larger_output_requires_explicit_guard_limit(self):
        guard = DeepSeekBudgetGuard('SECRET', self.path, transport=self.transport)
        with self.assertRaises(BudgetStop):
            guard(self.request(8192))
        self.assertEqual(self.paid, 0)
        guard = DeepSeekBudgetGuard('SECRET', self.path, transport=self.transport, max_output_tokens=8192)
        with guard(self.request(8192)) as response:
            json.load(response)
        self.assertEqual(self.paid, 1)
        with self.assertRaises(BudgetStop):
            guard(self.request(8193))
