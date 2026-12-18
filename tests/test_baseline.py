import argparse
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from chat_api import compatible
from src.game import ROOT, load_file, main, parse_score, play


class BaselineTests(unittest.TestCase):
    def args(self, language='Chinese', clues='zero', turns=2):
        return argparse.Namespace(host='gpt35', player='gpt35', language=language,
                                  clues_mode=clues, max_turns=turns, offline=True, skip_eval=False)

    def test_public_answer_isolation(self):
        for language in ('Chinese',):
            template = load_file(ROOT / 'data/prompt_template' / f'{language}.json')
            item = dict(load_file(ROOT / 'data' / f'{language.lower()}.json')[0])
            item['answer'] = 'SECRET_ANSWER_MUST_NOT_REACH_PLAYER'
            for clues in ('zero',):
                for turns in (1, 2):
                    with self.subTest(language=language, clues=clues, turns=turns):
                        result = play(item, template, self.args(language, clues, turns))
                        self.assertTrue(result['valid'])
                        self.assertEqual(result['question_turns'], 1)
                        self.assertIsNone(result['success'])
                        self.assertNotIn(item['answer'], json.dumps(result['player_records']))
                        self.assertIn(item['answer'], json.dumps(result['host_records']))

    def test_score_validation(self):
        for text, expected in [('Score: 5', 5), ('分数：0 理由：x', 0),
                               ('Score: 50', None), ('Score: 5.5', None), ('yes', None)]:
            self.assertEqual(parse_score(text), expected)

    def test_resume_and_config_mismatch(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as directory:
            path = Path(directory) / 'results.json'
            args = ['--offline', '--number_control', '2', '--output', str(path)]
            main(args)
            original = path.read_bytes()
            main(args)
            self.assertEqual(path.read_bytes(), original)
            with self.assertRaises(ValueError):
                main(args + ['--memory-mode', 'mechanism_working'])

    @patch.dict('os.environ', {'OPENAI_API_KEY': 'test', 'OPENAI_MODEL': 'test-model'}, clear=True)
    @patch.object(compatible, 'load_env')
    def test_api_payload_and_usage(self, _load_env):
        response = {'choices': [{'message': {'content': 'hello'}}],
                    'usage': {'prompt_tokens': 3, 'completion_tokens': 2}}
        before = dict(compatible.USAGE)
        with patch.object(compatible.urllib.request, 'urlopen', return_value=io.BytesIO(json.dumps(response).encode())) as send:
            self.assertEqual(compatible.messages([{'role': 'user', 'content': 'test'}]), 'hello')
        payload = json.loads(send.call_args.args[0].data)
        self.assertEqual(payload['model'], 'test-model')
        self.assertEqual(compatible.USAGE['prompt_tokens'] - before['prompt_tokens'], 3)

    @patch.dict('os.environ', {'OPENAI_API_KEY': 'test', 'OPENAI_MODEL': 'test-model'}, clear=True)
    @patch.object(compatible, 'load_env')
    def test_api_auth_error_is_not_retried(self, _load_env):
        error = compatible.urllib.error.HTTPError('https://example.invalid', 401, 'unauthorized', {}, None)
        with patch.object(compatible.urllib.request, 'urlopen', side_effect=error) as send:
            with self.assertRaisesRegex(RuntimeError, '401'):
                compatible.messages([])
        self.assertEqual(send.call_count, 1)

    @patch.dict('os.environ', {
        'LATEVAL_GPT35_API_KEY': 'player-key', 'LATEVAL_GPT35_MODEL': 'player-model',
        'LATEVAL_GPT35_BASE_URL': 'https://player.invalid/v1',
        'LATEVAL_GPT4_API_KEY': 'host-key', 'LATEVAL_GPT4_MODEL': 'host-model',
        'LATEVAL_GPT4_BASE_URL': 'https://host.invalid/v1'}, clear=True)
    @patch.object(compatible, 'load_env')
    def test_independent_provider_routing(self, _load_env):
        for alias, role in [('gpt35', 'player'), ('gpt4', 'host')]:
            response = {'choices': [{'message': {'content': 'OK'}}]}
            with patch.object(compatible.urllib.request, 'urlopen', return_value=io.BytesIO(json.dumps(response).encode())) as send:
                compatible.messages([], alias=alias)
            request = send.call_args.args[0]
            self.assertEqual(request.full_url, f'https://{role}.invalid/v1/chat/completions')
            self.assertEqual(request.get_header('Authorization'), f'Bearer {role}-key')
            self.assertEqual(json.loads(request.data)['model'], f'{role}-model')

    @patch.dict('os.environ', {'OPENAI_API_KEY': 'test', 'OPENAI_MODEL': 'test-model'}, clear=True)
    @patch.object(compatible, 'load_env')
    def test_connection_reset_retries(self, _load_env):
        response = {'choices': [{'message': {'content': 'OK'}}]}
        with patch.object(compatible.urllib.request, 'urlopen', side_effect=[
            ConnectionResetError('reset'), io.BytesIO(json.dumps(response).encode())]) as send:
            with patch.object(compatible.time, 'sleep'):
                self.assertEqual(compatible.messages([]), 'OK')
        self.assertEqual(send.call_count, 2)


if __name__ == '__main__':
    unittest.main()
