import argparse
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from chat_api import compatible
from src.evaluate import Eval
from src.game import ROOT, load_file, main, parse_score, play


class BaselineTests(unittest.TestCase):
    def args(self, language='Chinese', clues='zero', turns=2):
        return argparse.Namespace(host='gpt35', player='gpt35', language=language,
                                  clues_mode=clues, max_turns=turns, offline=True, skip_eval=False)

    def test_bilingual_modes_and_answer_isolation(self):
        for language in ('Chinese', 'English'):
            template = load_file(ROOT / 'data/prompt_template' / f'{language}.json')
            item = dict(load_file(ROOT / 'data' / f'{language.lower()}.json')[0])
            item['answer'] = 'SECRET_ANSWER_MUST_NOT_REACH_PLAYER'
            for clues in ('zero', 'half', 'all'):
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
                main(args + ['--clues_mode', 'all'])
            with self.assertRaises(ValueError):
                main(args + ['--memory-mode', 'mechanism_working'])

    def test_evaluation_api_and_formats(self):
        records = [{'role': 'user', 'content': '问题1：这是意外吗？'},
                   {'role': 'assistant', 'content': '回答1：是'},
                   {'role': 'user', 'content': '答案：意外'},
                   {'role': 'assistant', 'content': '分数：5'}]
        template = load_file(ROOT / 'data/prompt_template/Chinese.json')
        evaluator = Eval('gpt35', records, '1.意外', template, 'gpt35')
        evaluator.api_request = unittest.mock.Mock(side_effect=[
            '判断结果：\n问题1: yes', '线索1是否与问题直接相关：yes', '线索1是否与答案相关：yes'])
        result = {}
        evaluator.evaluate(result)
        self.assertEqual(result['answer_score'], 1)
        self.assertEqual(result['question_score'], 1)
        self.assertEqual(result['diversity'], 0)
        self.assertEqual(evaluator.is_yn_filter('问题1: yes\n问题2: no', ['one']), ([], False))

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
