"""Replay already paid exact request/response bytes after a pre-POST balance stop.

No generation is repeated: cached prefixes are local, the first new request is
required to equal the previously unsubmitted request. Ambiguous sends refuse.
"""
import io
import json

from chat_api.budget_guard import BudgetStop
from scripts.common import read


class ExactPublicCheckpoint:
    def __init__(self, row, paths):
        error = row.get('technical_error') or {}
        if error != {'type': 'BudgetStop', 'message': 'Balance check failed; paid requests stopped'}:
            raise ValueError('Only an explicit pre-completion balance-query stop is resumable')
        entries = [read(path) for path in sorted(paths, key=lambda p: int(p.stem))]
        if not entries or entries[-1]['status'] != 'before_transport' or any(e['status'] != 'returned' for e in entries[:-1]):
            raise ValueError('Ambiguous or incomplete paid journal; no automatic replay')
        self.cached, self.pending = entries[:-1], entries[-1]['request']
        if len(self.cached) != row['paid_returned_usage']['calls']:
            raise ValueError('Cached responses must match all paid returns in this game')
        self.position = 0
        self.live_started = False

    def response(self, request):
        body = json.loads(request.data)
        if self.position < len(self.cached):
            entry = self.cached[self.position]
            if body != entry['request']:
                raise BudgetStop('Exact checkpoint request differs; no paid continuation allowed')
            self.position += 1
            return io.BytesIO(json.dumps(entry['response'], ensure_ascii=False).encode('utf-8'))
        if not self.live_started:
            if body != self.pending:
                raise BudgetStop('Unsubmitted checkpoint request differs; no new completion allowed')
            self.live_started = True
        return None
