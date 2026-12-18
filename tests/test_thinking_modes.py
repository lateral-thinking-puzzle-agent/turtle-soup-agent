import io
import json
import unittest
from unittest.mock import patch

from chat_api import compatible


class ThinkingModesTests(unittest.TestCase):
    @patch.dict('os.environ', {'OPENAI_API_KEY': 'fake', 'OPENAI_MODEL': 'deepseek-v4-flash',
                               'OPENAI_BASE_URL': 'https://api.deepseek.com',
                               'LATEVAL_GPT35_REASONING_EFFORT': 'none',
                               'LATEVAL_GPT4_REASONING_EFFORT': 'high'}, clear=True)
    @patch.object(compatible, 'load_env')
    def test_roles_send_explicit_modes_and_metadata_never_contains_cot(self, _env):
        for alias, mode, effort in [('gpt35', 'disabled', 'none'), ('gpt4', 'enabled', 'high')]:
            message = {'content': 'public reply'}
            if mode == 'enabled':
                message['reasoning_content'] = 'PRIVATE INTERNAL REASONING'
            response = {'model': 'deepseek-flash', 'choices': [{'message': message}],
                        'usage': {'prompt_tokens': 10, 'completion_tokens': 20}}
            with patch.object(compatible.urllib.request, 'urlopen', return_value=io.BytesIO(json.dumps(response).encode())) as send:
                self.assertEqual(compatible.messages([], alias=alias), 'public reply')
            payload = json.loads(send.call_args.args[0].data)
            self.assertEqual(payload['thinking']['type'], mode)
            if effort == 'none':
                self.assertNotIn('reasoning_effort', payload)
            else:
                self.assertEqual(payload['reasoning_effort'], 'high')
            self.assertEqual(compatible.REQUESTS[-1]['reasoning_effort'], effort)
            self.assertEqual(compatible.REQUESTS[-1]['reasoning_content_present'], mode == 'enabled')
            self.assertNotIn('PRIVATE INTERNAL REASONING', json.dumps(compatible.REQUESTS[-1]))

    @patch.dict('os.environ', {}, clear=True)
    def test_legacy_server_default_and_invalid_modes(self):
        self.assertEqual(compatible.reasoning_options('gpt35'), {})
        with self.assertRaises(ValueError):
            compatible.reasoning_options('gpt35', 'typo')
        self.assertEqual(compatible.reasoning_options('gpt35', 'none'), {'thinking': {'type': 'disabled'}})


if __name__ == '__main__':
    unittest.main()
