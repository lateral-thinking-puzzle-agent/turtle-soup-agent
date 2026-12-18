"""Public-only deterministic evidence memory; no API, action or answer editing.

The four categories separate Host judgments from unverified annotations. Exact
question grouping preserves polarity, modality and compound scope. Unchanged
high-level notes retain their original timestamp, never silently become facts.
"""
import copy
import json
import re

from src.feedback import feedback_kind

VERSION = 'public-evidence-v1'
CATEGORIES = ('confirmed_facts', 'excluded_hypotheses', 'pending_hypotheses', 'open_questions')
HEADER = ('公开证据备忘：事实和排除项是主持人对完整原问的判断，不是无条件世界真理；'
          '否定不拆分到子句，现实结果、他人意图和推测不混同；无关不等于否。'
          '未验证备注保留形成轮次，不能覆盖之后的新反馈。未显示的记录仍在完整对话中。\n')


def exact_question_key(text):
    # Strip display wrappers only. No semantic or fuzzy equivalence is asserted.
    raw = text.strip()
    match = re.search(r'(?m)^(?:```)?(?:问题|Question)\s*\d*\s*[:：]\s*', raw, re.I)
    if match:
        raw = raw[match.end():]
    if raw.endswith('```'):
        raw = raw[:-3].strip()
    return ' '.join(raw.split()).rstrip('。.!！?？')


class PublicEvidenceMemory:
    delivery = 'user_data'
    strict_json = False

    def __init__(self, story, *, memo_chars=2400, anchor_turn=4):
        if not isinstance(story, str) or not story.strip():
            raise ValueError('Public story required')
        if type(memo_chars) is not int or memo_chars < 500:
            raise ValueError('Memo budget must be at least 500 characters')
        self.story, self.memo_chars, self.anchor_turn = story, memo_chars, anchor_turn
        self.sources = [{'id': 'story', 'kind': 'story', 'text': story}]
        self.turn = 0
        self.annotations = []
        self.trace, self.reads = [], []
        self.usage = {'calls': 0, 'prompt_tokens': 0, 'completion_tokens': 0}
        self._snapshot('initialize')

    def _snapshot(self, event):
        self.trace.append({'event': event, 'turn': self.turn, 'state': self.state()})

    def observe(self, question, response):
        if not isinstance(question, str) or not question.strip() or not isinstance(response, str):
            raise ValueError('Public question and response required')
        verdict = feedback_kind(response)
        if verdict not in ('yes', 'no', 'irrelevant'):
            raise ValueError('Only public binary feedback enters memory; no grades or reasons')
        self.turn += 1
        self.sources.append({'id': f'turn:{self.turn}', 'kind': 'turn', 'turn': self.turn,
                             'question': question, 'response': response, 'feedback': verdict})
        self._snapshot('public_feedback')

    def seed_annotations(self, notes):
        """Optional externally supplied public notes; no semantic promotion."""
        known = {s['id'] for s in self.sources}
        staged = []
        for category in ('pending_hypotheses', 'open_questions'):
            values = notes.get(category, [])
            if not isinstance(values, list) or len(values) > 4:
                raise ValueError('Invalid annotation list')
            for n, note in enumerate(values, 1):
                if (set(note) != {'text', 'evidence'} or not isinstance(note['text'], str) or
                        not 0 < len(note['text']) <= 240 or not isinstance(note['evidence'], list) or
                        not note['evidence'] or not set(note['evidence']) <= known):
                    raise ValueError('Annotations must cite current public evidence only')
                staged.append({'category': category, 'text': note['text'], 'evidence': list(note['evidence']),
                               'status': 'unverified', 'as_of_turn': self.turn})
        if self.annotations:
            raise ValueError('Annotations already seeded; do not silently replace evidence')
        self.annotations = staged
        self._snapshot('seed_unverified_annotations')

    def state(self, as_of_turn=None):
        limit = self.turn if as_of_turn is None else as_of_turn
        if type(limit) is not int or not 0 <= limit <= self.turn:
            raise ValueError('Future/invalid memory view')
        state = {k: [] for k in CATEGORIES}
        state['confirmed_facts'].append({'text': self.story, 'evidence': ['story'], 'kind': 'public_story'})
        groups = {}
        for s in self.sources[1:]:
            if s['turn'] <= limit:
                groups.setdefault(exact_question_key(s['question']), []).append(s)
        for observations in groups.values():
            decisive = [s for s in observations if s['feedback'] in ('yes', 'no')]
            verdicts = {s['feedback'] for s in decisive}
            item = {'text': observations[-1]['question'], 'evidence': [s['id'] for s in observations],
                    'scope': 'whole_original_question'}
            if len(observations) > 1:
                item['observations'] = [{'source': s['id'], 'feedback': s['feedback']} for s in observations]
            if len(verdicts) == 2:
                item.update(feedback='conflicting', status='unresolved')
                state['pending_hypotheses'].append(item)
                state['open_questions'].append({'text': item['text'], 'evidence': item['evidence'],
                                                 'kind': 'conflicting_host_judgments', 'status': 'unresolved'})
            elif verdicts:
                verdict = next(iter(verdicts))
                item['feedback'] = verdict
                # Irrelevant does not revoke a prior decisive judgment. Keep the
                # separate response trace so contextual changes remain inspectable.
                item['evidence'] = [s['id'] for s in decisive]
                state['confirmed_facts' if verdict == 'yes' else 'excluded_hypotheses'].append(item)
            else:
                item.update(feedback='irrelevant', status='unresolved_not_false')
                state['pending_hypotheses'].append(item)
        for note in self.annotations:
            if note['as_of_turn'] <= limit:
                state[note['category']].append({k: copy.deepcopy(v) for k, v in note.items() if k != 'category'})
        return {'as_of_turn': limit, **state}

    def render(self, as_of_turn=None):
        state = self.state(as_of_turn)
        packed = {k: [] for k in CATEGORIES}
        total = sum(len(state[k]) for k in CATEGORIES)
        limit = state['as_of_turn']

        def encode():
            shown = sum(len(packed[k]) for k in CATEGORIES)
            return HEADER + json.dumps({'as_of_turn': limit, **packed,
                         'coverage': {'shown': shown, 'omitted': total - shown}}, ensure_ascii=False, separators=(',', ':'))

        anchors, notes, updates = [], [], []
        for category in CATEGORIES:
            for item in state[category]:
                refs = item['evidence']
                turns = [int(r.split(':')[1]) for r in refs if r.startswith('turn:')]
                target = (notes if item.get('status') == 'unverified' else
                          anchors if 'story' in refs or any(t <= self.anchor_turn for t in turns) else updates)
                target.append((category, item))
        # Keep original evidence anchors; notes are timestamped; new decisive and
        # non-decisive judgments are interleaved by recency, never rewritten.
        updates.sort(key=lambda p: max(int(r.split(':')[1]) for r in p[1]['evidence'] if r.startswith('turn:')), reverse=True)
        buckets = {k: [p for p in updates if p[0] == k] for k in CATEGORIES}
        interleaved = [buckets[k][n] for n in range(max((len(b) for b in buckets.values()), default=0))
                       for k in CATEGORIES if n < len(buckets[k])]
        for category, item in anchors + notes + interleaved:
            packed[category].append(copy.deepcopy(item))
            if len(encode()) > self.memo_chars:
                packed[category].pop()  # Omit whole item; never shorten scope.
        result = encode()
        assert len(result) <= self.memo_chars
        self.reads.append({'observed_through': self.turn, 'view_through': limit,
                           'characters': len(result), 'state': copy.deepcopy(packed),
                           'omitted': total - sum(len(packed[k]) for k in CATEGORIES)})
        return result

    def to_dict(self):
        return {'version': VERSION, **self.state(), 'automatic_model_calls': 0,
                'high_level_notes_updated_automatically': False}
