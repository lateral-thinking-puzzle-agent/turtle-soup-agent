import copy
import json
import unittest

from src.public_evidence import PublicEvidenceMemory, exact_question_key, HEADER


class PublicEvidenceTests(unittest.TestCase):
    def test_scope_modality_and_negative_polarity_are_not_merged(self):
        m = PublicEvidenceMemory('公开故事')
        questions = ['问题1：他是否因此避免了危险？', '问题2：对方是否以为他有危险？',
                     '问题3：他是否不是医生？', '问题4：他是否是医生？']
        for q in questions:
            m.observe(q, '回答：不是')
        self.assertEqual([n['text'] for n in m.state()['excluded_hypotheses']], questions)
        self.assertEqual(len({exact_question_key(q) for q in questions}), 4)

    def test_exact_repetition_aggregates_sources_and_conflict_reopens(self):
        m = PublicEvidenceMemory('公开故事')
        m.observe('问题1：甲和乙一起离开吗？', '回答：是')
        m.observe('```问题2：甲和乙一起离开吗？```', '回答：不是')
        s = m.state()
        self.assertEqual(len(s['confirmed_facts']), 1)
        self.assertEqual(s['excluded_hypotheses'], [])
        self.assertEqual(s['pending_hypotheses'][0]['feedback'], 'conflicting')
        self.assertEqual(s['pending_hypotheses'][0]['evidence'], ['turn:1', 'turn:2'])

    def test_irrelevant_is_not_false_and_cannot_revoke_a_decisive_reply(self):
        m = PublicEvidenceMemory('公开故事')
        m.observe('问题1：他知道吗？', '回答：与此无关')
        self.assertFalse(m.state()['excluded_hypotheses'])
        m.observe('问题2：他知道吗？', '回答：是')
        m.observe('问题3：他知道吗？', '回答：与此无关')
        fact = m.state()['confirmed_facts'][1]
        self.assertEqual(fact['feedback'], 'yes')
        self.assertEqual(fact['evidence'], ['turn:2'])
        self.assertEqual(fact['observations'][-1]['feedback'], 'irrelevant')

    def test_views_have_no_future_evidence_and_immutable_annotations(self):
        m = PublicEvidenceMemory('公开故事')
        for n in range(1, 5):
            m.observe(f'问题{n}：条件{n}吗？', '回答：不是')
        notes = {'pending_hypotheses': [{'text': '尚未验证的解释', 'evidence': ['turn:1']}],
                 'open_questions': [{'text': '尚未解释的联系', 'evidence': ['story', 'turn:4']}]}
        m.seed_annotations(notes)
        frozen = m.render(4)
        initial_trace = copy.deepcopy(m.trace)
        m.observe('问题5：新条件成立吗？', '回答：是')
        self.assertEqual(m.render(4), frozen)
        self.assertIn('新条件成立', m.render())
        self.assertEqual(m.state()['pending_hypotheses'][0]['status'], 'unverified')
        self.assertEqual(m.state()['pending_hypotheses'][0]['as_of_turn'], 4)
        self.assertEqual(m.trace[:len(initial_trace)], initial_trace)

    def test_no_grade_or_future_annotation_is_accepted(self):
        m = PublicEvidenceMemory('公开故事')
        with self.assertRaises(ValueError):
            m.observe('答案：猜测。', '分数：5 理由：PRIVATE_SOLUTION')
        with self.assertRaises(ValueError):
            m.seed_annotations({'open_questions': [{'text': '伪造', 'evidence': ['turn:1']}]})
        self.assertEqual(m.turn, 0)

    def test_budget_omits_whole_items_and_full_sources_remain(self):
        m = PublicEvidenceMemory('公开故事', memo_chars=650)
        for n in range(1, 21):
            m.observe(f'问题{n}：' + '完整复合命题甲和乙' * 20 + '吗？', '回答：不是')
        text = m.render()
        self.assertLessEqual(len(text), 650)
        data = json.loads(text[len(HEADER):])
        self.assertGreater(data['coverage']['omitted'], 0)
        self.assertEqual(len(m.sources), 21)
        for item in data['excluded_hypotheses']:
            self.assertIn(item['text'], [s.get('question') for s in m.sources])
