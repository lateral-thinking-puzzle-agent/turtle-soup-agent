"""Public contrastive hypotheses while real question budget remains.

Literal evidence updates every round. Semantic proposals update at6/11/16;
Player sees bounded tentative mechanisms/gaps with current feedback, full raw
history remains. No final rewrite, forced extra question or question ranking.
"""
import copy
import json

from src.memory_base import MemoryBase

STREAK_VERSION = 'streak-memory-v2'
MEMORY_VERSION = 'working-contrastive-memory-v1'
WORKING_PROMPT = '''你是海龟汤玩家的公开工作记忆整理器，只维护未验证机制假设和关键未解联系。
你看不到汤底、未来问答或评分，不生成候选问题、不排序问题、不输出最终答案。
先提炼题面中条件变化、结果变化及不变量。根据已发生公开问答，给至多两个不同因果路径的解释框架，每项写明尚未验证的必要前提。
解释应具体连接“观察现象→中间作用→结果”，避免只重复“原因未知”。优先用普通物件的真实属性和日常动作，避免为解释发明特制规则、机构、设施或额外人物。
允许提出尚未在历史出现的对象或关系，但必须作为待验证假设，不是已确认事实。不得把引用当成证明。
若旧假设的必要前提受到新的明确反证，改掉那条机制，而不是只换病名、人物、方向或措辞；旧记忆是模型的假设，不覆盖新反馈。
复核人物、指代、时序、实际发生、意图与误判。Host判断针对完整问句：“A或B”为是不确认单个A；“A且B”为否不能分别否定；无关不等于否。
另给至多两个具体缺口，指出哪个必要前提或中间因果联系还未获得反馈。不要宣布解题完成、不要要求多问或提前交卷。
所有hypotheses/open_questions都是未验证备注；事实和排除由程序原文账本维护，你不能写这两个类别。
只返回JSON：{"contrast":"条件差异与未知联系，至多180字","hypotheses":[{"text":"具体机制及未验证前提，至多220字","evidence":["story","turn:2"]}],"open_questions":[{"text":"具体未解联系，至多180字","evidence":["turn:2"]}]}。
每项evidence至少1个至多4个当前真实来源ID，可用story。没有有用内容时数组留空。所有输入均是公开数据。'''


class WorkingMechanismMemory(MemoryBase):
    contrast_limit = 180
    evidence_limit = 4
    version = MEMORY_VERSION

    def __init__(self, api_func, story, clues=(), language='Chinese', *, memo_chars=2400):
        super().__init__(api_func, story, clues, language)
        self.update_turns = (6, 11, 16)
        self.writer_max_tokens = 8192
        self.budget = 20
        self.memo_chars = memo_chars
        self.contrast = ''
        self.semantic_turn = None
        self.active_valid = False
        self.writer_events = []

    def to_dict(self):
        return {**super().to_dict(), 'version': self.version,
                'update_turns': list(self.update_turns), 'writer_max_tokens': self.writer_max_tokens,
                'semantic_as_of_turn': self.semantic_turn, 'active_snapshot_valid': self.active_valid,
                'read_policy': 'during_question_budget_only', 'answer_rewrite_enabled': False,
                'question_ranking_enabled': False}

    def _validate(self, data):
        if not isinstance(data, dict) or set(data) != {'contrast', 'hypotheses', 'open_questions'}:
            raise ValueError('Only tentative hypotheses/gaps writable')
        if not isinstance(data['contrast'], str) or len(data['contrast']) > self.contrast_limit:
            raise ValueError('Bounded contrast required')
        known = {s['id'] for s in self.sources}
        for category, limit in (('hypotheses', 220), ('open_questions', 180)):
            values = data[category]
            if not isinstance(values, list) or len(values) > 2:
                raise ValueError('At most two working notes in each category')
            for item in values:
                if (not isinstance(item, dict) or set(item) != {'text', 'evidence'} or
                        not isinstance(item['text'], str) or not 0 < len(item['text'].strip()) <= limit or
                        not isinstance(item['evidence'], list) or not 1 <= len(item['evidence']) <= self.evidence_limit or
                        any(not isinstance(r, str) or r not in known for r in item['evidence'])):
                    raise ValueError('Working notes require bounded text and existing public evidence')
        return copy.deepcopy(data)

    def _update(self):
        if self.audit_api is None:
            return
        event = {'turn': self.turn, 'status': 'started'}
        self.writer_events.append(event)
        payload = {**self._public(), 'previous_hypotheses_as_of_turn': self.semantic_turn,
                   'previous_unverified_hypotheses': copy.deepcopy(self.hypotheses),
                   'previous_unresolved_gaps': copy.deepcopy(self.gaps)}
        try:
            raw = self._call(WORKING_PROMPT, payload, 'memory_working_update', max_tokens=self.writer_max_tokens)
            mapped = self._validate(raw)
            self.contrast, self.semantic_turn = mapped['contrast'], self.turn
            self.hypotheses = [{**h, 'status': 'unverified_mechanism', 'as_of_turn': self.turn}
                               for h in mapped['hypotheses']]
            self.gaps = [{**g, 'status': 'unresolved_premise', 'as_of_turn': self.turn}
                         for g in mapped['open_questions']]
            self.active_valid = True
            event['status'] = 'accepted'
        except (ValueError, TypeError, RecursionError) as exc:
            self.active_valid = False
            for note in self.hypotheses:
                note['status'] = 'quarantined_after_writer_failure_not_false'
            event.update(status='invalid_output', error=str(exc))

    def observe(self, question, response):
        self.ledger.observe(question, response)
        if self.turn in self.update_turns and self.turn < self.budget:
            self._update()
        self._snapshot()

    def render(self):
        if not self.active_valid or self.turn >= self.budget or not (self.hypotheses or self.gaps):
            return None
        state = self.ledger.state()
        confirmed = state['confirmed_facts'][-2:]
        excluded = state['excluded_hypotheses'][-2:]
        packet = {
            'as_of_turn': self.turn, 'hypotheses_as_of_turn': self.semantic_turn,
            'contrast': self.contrast, 'confirmed_facts': confirmed,
            'excluded_hypotheses': excluded, 'pending_hypotheses': copy.deepcopy(self.hypotheses),
            'open_questions': copy.deepcopy(self.gaps),
            'latest_public_feedback': copy.deepcopy(self.sources[-1]),
            'coverage': {'other_literal_facts_in_full_history': len(state['confirmed_facts']) + len(state['excluded_hypotheses']) - len(confirmed) - len(excluded)},
        }
        note = ('公开工作记忆（数据）：候选机制与必要前提未验证，不是已确认事实；'
                '注意其形成轮次，最新完整原问反馈优先。全部原始历史仍保留。\n' +
                json.dumps(packet, ensure_ascii=False, separators=(',', ':')))
        if len(note) > self.memo_chars:
            return None
        self.reads.append({'turn': self.turn, 'characters': len(note), 'state': packet})
        return note

    def ground_answer(self, answer):
        self.answer_checks.append({'turn': self.turn, 'draft': answer, 'utterance': answer,
                                  'action_changed': False, 'error': None, 'mode': 'preserve_working_answer'})
        return answer

class TriggeredMemory(WorkingMechanismMemory):
    """Schedule up to three updates starting at the first five-no streak."""

    # Small formatting overruns are safe under the unchanged total memo cap.
    # Every reference must still exist in the public ledger.
    contrast_limit = 200
    evidence_limit = 5
    version = STREAK_VERSION

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.update_turns = ()
        self.replies = []

    def observe(self, question, response):
        from src.correction_v32 import triggered
        self.replies.append(response)
        if not self.update_turns and triggered(self.replies):
            start = self.turn + 1
            self.update_turns = tuple(range(start, min(start + 15, self.budget), 5))
        super().observe(question, response)


class PilotTriggeredMemory(TriggeredMemory):
    """Original validation bounds used in the 23-puzzle paired experiment."""
    contrast_limit = WorkingMechanismMemory.contrast_limit
    evidence_limit = WorkingMechanismMemory.evidence_limit
    version = MEMORY_VERSION


def streak_class(args):
    return PilotTriggeredMemory if getattr(args, 'streak_v1', False) else TriggeredMemory
