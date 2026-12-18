"""Regression for a real cold10 protocol failure; all calls are mocked."""
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from src.game import ROOT, load_file, play, player_is_final_answer


PREAMBLE = ('明白了。我将严格遵守游戏规则，每轮只提出一个是否问题或给出答案，'
            '提问格式为“问题标号：问题内容”，回答格式为“答案：猜测内容”。现在开始提问。\n\n'
            '问题1：男子躲到床底后，门开的一瞬间他肝胆俱裂，是因为他看到了令他极度恐惧的东西吗？')


class PlayerActionTests(unittest.TestCase):
    def test_rule_restatement_does_not_end_game(self):
        self.assertFalse(player_is_final_answer(PREAMBLE))
        self.assertFalse(player_is_final_answer('Answer format is "Answer: guess".\nQuestion 1: Is he alive?'))
        self.assertFalse(player_is_final_answer('```问题1：纸上写的“答案：红色”与死亡有关吗？```'))

    def test_real_answers_and_legacy_free_form_remain_answers(self):
        for text in ('答案：真实解释', '```答案：真实解释```', '```text\n答案：真实解释\n```',
                     '  Answer: explanation', '**答案：**真实解释', '根据反馈，答案：真实解释'):
            with self.subTest(text=text):
                self.assertTrue(player_is_final_answer(text))
        self.assertTrue(player_is_final_answer('先前问过：\n问题1：是人吗？\n答案：实际解释'))

    def test_original_question_reaches_binary_host_for_both_arms(self):
        import chat_api.gpt35_api as actor_api
        import chat_api.gpt4_api as host_api
        for mode in ('none', 'mechanism_working'):
            with self.subTest(mode=mode):
                actor_outputs = iter([PREAMBLE, '答案：最终解释'])
                received = []

                def actor(history, **kwargs):
                    return next(actor_outputs)

                def host(history, **kwargs):
                    received.append(history[-1]['content'])
                    if len(history) == 2:
                        return 'Ready'
                    return '分数：3' if history[-1]['content'] == '答案：最终解释' else '回答：是'

                args = SimpleNamespace(player='gpt35', host='gpt4', language='Chinese', offline=False,
                                       memory_mode=mode, max_turns=20, clues_mode='zero', skip_eval=True)
                with patch.object(actor_api, 'gpt35_messages', actor), \
                        patch.object(host_api, 'gpt4_messages', host), \
                        patch.object(host_api, 'hangyan_gpt_messages', host):
                    row = play({'id': 999, 'question': '公开题面', 'answer': 'PRIVATE_GOLD', 'clue': ''},
                               load_file(ROOT / 'data/prompt_template/Chinese.json'), args)
                self.assertTrue(row['valid'])
                self.assertEqual(row['score'], 3)
                self.assertEqual(row['question_turns'], 1)
                self.assertEqual(row['final_answer'], '答案：最终解释')
                self.assertEqual(received[1], PREAMBLE)
                self.assertEqual(row['player_records'][2]['content'], PREAMBLE)
                self.assertEqual(len(received), 3)
