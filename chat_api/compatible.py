"""Dependency-free OpenAI-compatible Chat Completions adapter."""
import json
import http.client
import os
import time
import urllib.error
import urllib.request
from pathlib import Path


USAGE = {"calls": 0, "prompt_tokens": 0, "completion_tokens": 0}
# Request metadata only; never store credentials or private reasoning text.
REQUESTS = []


def load_env():
    path = Path(__file__).resolve().parents[1] / ".env"
    if path.exists():
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                os.environ.setdefault(key.strip(), value.strip().strip("\"'"))


def reasoning_options(alias, effort=None):
    effort = effort or os.environ.get(f'LATEVAL_{alias.upper()}_REASONING_EFFORT')
    if not effort:
        return {}
    if effort not in ('none', 'low', 'high', 'max'):
        raise ValueError('reasoning_effort must be none, low, high or max.')
    options = {'thinking': {'type': 'disabled' if effort == 'none' else 'enabled'}}
    if effort != 'none':
        options['reasoning_effort'] = effort
    return options


def messages(history, temperature=0.9, top_p=0.95, alias="gpt35", *, reasoning_effort=None,
             response_format=None, max_tokens=None, request_purpose='dialogue'):
    load_env()
    prefix = f"LATEVAL_{alias.upper()}_"
    key = os.environ.get(prefix + "API_KEY") or os.environ.get("OPENAI_API_KEY")
    model = os.environ.get(f"LATEVAL_{alias.upper()}_MODEL") or os.environ.get("OPENAI_MODEL")
    if not key or not model:
        raise ValueError("请在 .env 中设置 OPENAI_API_KEY 和 OPENAI_MODEL，或用 --offline 验证流程。")
    base = (os.environ.get(prefix + "BASE_URL") or os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1")).rstrip("/")
    options = reasoning_options(alias, reasoning_effort)
    if 'deepseek' not in (model + base).lower() and 'thinking' in options:
        if options.pop('thinking')['type'] == 'disabled':
            options['reasoning_effort'] = 'none'
    response_format = response_format if response_format is not None else os.environ.get(prefix + 'RESPONSE_FORMAT')
    if response_format:
        if response_format not in ('json_object', 'text'):
            raise ValueError('RESPONSE_FORMAT must be json_object or text.')
        options['response_format'] = {'type': response_format}
    max_tokens = max_tokens if max_tokens is not None else os.environ.get(prefix + 'MAX_TOKENS')
    if max_tokens is not None and max_tokens != '':
        if not str(max_tokens).isdigit() or int(max_tokens) < 1:
            raise ValueError('MAX_TOKENS must be a positive integer.')
        options['max_tokens'] = int(max_tokens)
    body = json.dumps({"model": model, "messages": history,
                       "temperature": temperature, "top_p": top_p,
                       **options}, ensure_ascii=False).encode("utf-8")
    retries = int(os.environ.get("LATEVAL_MAX_RETRIES", "2"))
    for attempt in range(retries + 1):
        request = urllib.request.Request(base + "/chat/completions", data=body,
            headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=float(os.environ.get("LATEVAL_TIMEOUT", "90"))) as response:
                result = json.load(response)
            choice = result["choices"][0]
            resolved_effort = options.get('reasoning_effort', 'none' if options.get('thinking', {}).get('type') == 'disabled' else 'server_default')
            if os.environ.get("LATEVAL_TRACE") == "1":
                print(f"API alias={alias} purpose={request_purpose} requested={model} returned={result.get('model', 'unknown')} thinking={options.get('thinking', {}).get('type', 'server_default')} effort={resolved_effort} format={response_format or 'text'} finish={choice.get('finish_reason', 'unknown')}", flush=True)
            content = '{INVALID}' if choice.get('finish_reason') == 'content_filter' else choice['message']['content']
            if not isinstance(content, str) or not content.strip():
                if response_format == 'json_object':
                    # Count the billed response, record the failure, and stop the
                    # puzzle instead of starting an unbounded paid format repair.
                    content = '{INVALID}'
                else:
                    raise ValueError("模型返回空内容或非文本内容")
            USAGE["calls"] += 1
            usage = result.get("usage") or {}
            for name in ("prompt_tokens", "completion_tokens"):
                USAGE[name] += usage.get(name, 0) or 0
            REQUESTS.append({'alias': alias, 'purpose': request_purpose,
                             'temperature': temperature, 'top_p': top_p,
                             'requested_model': model, 'returned_model': result.get('model'),
                             'base_url': base, 'thinking': options.get('thinking', {}).get('type', 'server_default'),
                             'reasoning_effort': resolved_effort,
                             'reasoning_content_present': bool(choice['message'].get('reasoning_content')),
                             'reasoning_tokens': (usage.get('completion_tokens_details') or {}).get('reasoning_tokens'),
                             'response_format': response_format or 'text', 'max_tokens': options.get('max_tokens'),
                             'finish_reason': choice.get('finish_reason'),
                             'prompt_tokens': usage.get('prompt_tokens', 0),
                             'completion_tokens': usage.get('completion_tokens', 0)})
            return content
        except urllib.error.HTTPError as exc:
            if exc.code not in (429, 500, 502, 503, 504) or attempt == retries:
                raise RuntimeError(f"模型 API HTTP {exc.code}；请检查地址、模型、配额和授权。") from None
        except (urllib.error.URLError, TimeoutError, ConnectionError, http.client.IncompleteRead):
            if attempt == retries:
                raise RuntimeError("模型 API 连接失败或超时；请检查网络和代理。") from None
        time.sleep(2 ** attempt)


def request(query, temperature=0.3, topP=0.7, top_p=None, alias="gpt35"):
    return messages([{"role": "system", "content": "You are a helpful assistant."},
                     {"role": "user", "content": query}], temperature,
                    topP if top_p is None else top_p, alias)
