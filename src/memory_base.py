"""Shared bookkeeping used only by the retained working-memory implementation."""
import copy
import json
from chat_api.compatible import REQUESTS, USAGE
from src.public_evidence import PublicEvidenceMemory
MEMORY_VERSION = "public-working-base-v1"

class MemoryBase:
    inline = False
    strict_json = False
    delivery = 'user_data'

    def __init__(self, audit_api, story, clues=(), language='Chinese', *, answer_api=None):
        if clues:
            raise ValueError('Experimental rebuilding supports zero clues only')
        self.ledger = PublicEvidenceMemory(story)
        self.audit_api, self.answer_api = (audit_api, answer_api or audit_api)
        self.trace, self.reads, self.answer_checks, self.requests = ([], [], [], [])
        self.usage = {'calls': 0, 'prompt_tokens': 0, 'completion_tokens': 0}
        self.checked = False
        self.hypotheses, self.gaps = ([], [])

    @property
    def sources(self):
        return self.ledger.sources

    @property
    def turn(self):
        return self.ledger.turn

    def to_dict(self):
        state = self.ledger.to_dict()
        state['pending_hypotheses'].extend(copy.deepcopy(self.hypotheses))
        state['open_questions'].extend(copy.deepcopy(self.gaps))
        return {**state, 'version': MEMORY_VERSION, 'automatic_model_calls': self.usage['calls'], 'model_call_attempts': len(self.requests), 'question_route_changed': False, 'max_alternative_hypotheses': 1, 'hypothesis_truth_warning': 'Model audits/selection are not Host confirmation of the whole answer'}

    def _snapshot(self):
        self.trace.append({'turn': self.turn, 'status': 'updated', 'error': None, 'state': self.to_dict()})

    def initialize(self):
        self._snapshot()

    def observe(self, question, response):
        self.ledger.observe(question, response)
        self._snapshot()

    def render(self):
        return None

    def _public(self):
        return {'public_story': self.ledger.story, 'as_of_turn': self.turn, 'public_sources': copy.deepcopy(self.sources[1:]), 'public_state': self.ledger.state()}

    def _call(self, prompt, payload, purpose, *, answer=False, max_tokens=None):
        before, offset = (dict(USAGE), len(REQUESTS))
        record = {'turn': self.turn, 'purpose': purpose, 'input': copy.deepcopy(payload), 'status': 'started'}
        self.requests.append(record)
        try:
            raw = (self.answer_api if answer else self.audit_api)([{'role': 'system', 'content': prompt}, {'role': 'user', 'content': json.dumps(payload, ensure_ascii=False, separators=(',', ':'))}], temperature=0.9 if answer else 0, top_p=0.95 if answer else 0.7, reasoning_effort='none' if answer else 'high', response_format='text' if answer else 'json_object', max_tokens=max_tokens if max_tokens is not None else 2048 if answer else 4096, request_purpose=purpose)
            record.update(status='returned', raw_output=raw)
            return raw if answer else json.loads(raw)
        except (ValueError, TypeError, RecursionError) as exc:
            record.update(status='invalid_output', error_type=type(exc).__name__)
            raise
        except Exception as exc:
            record.update(status='api_error', error_type=type(exc).__name__)
            raise
        finally:
            record['usage'] = {k: USAGE[k] - before[k] for k in USAGE}
            record['api_calls'] = copy.deepcopy(REQUESTS[offset:])
            for key, value in record['usage'].items():
                self.usage[key] += value
