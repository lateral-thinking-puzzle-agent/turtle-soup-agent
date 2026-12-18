"""Serial transport-level spending guard for small official DeepSeek trials.

Checks actual prepaid CNY balance before every completion, reserves an upper
bound using input UTF-8 bytes + message overhead and explicit output cap. Peak
noncached rates intentionally overestimate current observed usage. No retries,
credit/top-up actions, or credentials in logs.
"""
import io
import json
from pathlib import Path
import time
import urllib.request


class BudgetStop(RuntimeError):
    pass


class DeepSeekBudgetGuard:
    INPUT_CNY_PER_M = 2.0
    OUTPUT_CNY_PER_M = 8.0
    PRICE_SOURCE = 'https://api-docs.deepseek.com/zh-cn/quick_start/pricing/'

    def __init__(self, key, path, *, limit_cny=1.0, reserve_cny=0.05, transport=None, max_output_tokens=4096):
        if type(max_output_tokens) is not int or not 1 <= max_output_tokens <= 8192:
            raise ValueError('Explicit guard output limit must be between1 and8192')
        self.max_output_tokens = max_output_tokens
        self.key, self.path = key, Path(path)
        self.transport = transport or urllib.request.urlopen
        self.limit, self.reserve = limit_cny, reserve_cny
        self.spent_upper, self.events, self.blocked = 0.0, [], False
        first = self.balance()
        if first <= reserve_cny:
            raise BudgetStop('Insufficient prepaid balance; no completion started')
        self.limit = min(self.limit, first - reserve_cny)
        self.start_balance = first
        self.floor = max(reserve_cny, first - limit_cny)
        self.save()

    def balance(self):
        request = urllib.request.Request('https://api.deepseek.com/user/balance',
                                         headers={'Authorization': 'Bearer ' + self.key})
        for attempt in range(3):
            try:
                with self.transport(request, timeout=30) as response:
                    data = json.load(response)
                values = [float(b['total_balance']) for b in data.get('balance_infos', []) if b['currency'] == 'CNY']
                if not data.get('is_available') or len(values) != 1:
                    raise BudgetStop('Available CNY balance cannot be verified')
                return values[0]
            except BudgetStop:
                raise
            except Exception:
                if attempt == 2:
                    raise BudgetStop('Balance check failed; paid requests stopped') from None
                # Retry only this read-only GET, never a completion POST.
                time.sleep(.25 * 2 ** attempt)

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        record = {'limit_cny': self.limit, 'starting_balance_cny': self.start_balance,
                  'max_output_tokens': self.max_output_tokens,
                  'balance_floor_cny': self.floor, 'peak_estimated_upper_spent_cny': self.spent_upper,
                  'price_source': self.PRICE_SOURCE, 'peak_input_per_m': self.INPUT_CNY_PER_M,
                  'peak_output_per_m': self.OUTPUT_CNY_PER_M, 'blocked': self.blocked, 'events': self.events}
        temporary = self.path.with_suffix('.tmp')
        payload = json.dumps(record, ensure_ascii=False, indent=2)
        # Windows scanners/readers can briefly hold the destination open.
        # Retry only the local write/rename, never the paid HTTP request.
        for attempt in range(6):
            try:
                temporary.write_text(payload, encoding='utf-8')
                temporary.replace(self.path)
                return
            except PermissionError:
                if attempt == 5:
                    raise
                time.sleep(.05 * 2 ** attempt)

    def __call__(self, request, *args, **kwargs):
        if self.blocked:
            raise BudgetStop('Budget guard previously stopped; no automatic retry')
        if not isinstance(request, urllib.request.Request) or request.full_url != 'https://api.deepseek.com/chat/completions':
            raise BudgetStop('Unexpected paid transport endpoint')
        body = json.loads(request.data)
        cap = body.get('max_tokens')
        if (body.get('model') not in ('deepseek-v4-flash', 'deepseek-flash') or
                type(cap) is not int or not 1 <= cap <= self.max_output_tokens):
            raise BudgetStop(f'Flash model and explicit output cap <={self.max_output_tokens} required')
        prompt_upper = len(request.data) + 512 * len(body['messages']) + 4096
        upper = (prompt_upper * self.INPUT_CNY_PER_M + cap * self.OUTPUT_CNY_PER_M) / 1e6 * 1.1
        balance = self.balance()
        if self.spent_upper + upper > self.limit or balance - upper < self.floor + self.reserve:
            self.blocked = True
            self.events.append({'status': 'stopped_before_request', 'balance_cny': balance, 'reserved_upper_cny': upper})
            self.save()
            raise BudgetStop('Spending limit/reserve reached; no completion started')
        event = {'status': 'reserved', 'balance_before_cny': balance, 'reserved_upper_cny': upper,
                 'max_tokens': cap, 'model': body['model']}
        self.events.append(event)
        self.save()
        try:
            with self.transport(request, *args, **kwargs) as response:
                raw = response.read()
            data = json.loads(raw)
            usage = data.get('usage') or {}
            if not all(type(usage.get(k)) is int and usage[k] >= 0 for k in ('prompt_tokens', 'completion_tokens')):
                raise BudgetStop('Missing usage; reserve retained and further calls stopped')
            estimated = (usage['prompt_tokens'] * self.INPUT_CNY_PER_M + usage['completion_tokens'] * self.OUTPUT_CNY_PER_M) / 1e6 * 1.1
            self.spent_upper += max(estimated, 0.0)
            event.update(status='returned', usage=usage, peak_estimated_cny=estimated)
            if estimated > upper:
                self.blocked = True
                event['upper_bound_exceeded'] = True
            self.save()
            return io.BytesIO(raw)
        except Exception:
            self.spent_upper += upper
            self.blocked = True
            event.update(status='uncertain_failure_reserved_and_stopped')
            self.save()
            raise

    def finish(self):
        end = self.balance()
        self.events.append({'status': 'final_balance', 'balance_cny': end,
                            'observed_debit_cny': round(self.start_balance - end, 6)})
        self.save()
        return end
