"""Dependency-free OpenAI-compatible Chat Completions adapter."""
import json
import http.client
import os
import time
import urllib.error
import urllib.request
from pathlib import Path


USAGE = {"calls": 0, "prompt_tokens": 0, "completion_tokens": 0}


def load_env():
    path = Path(__file__).resolve().parents[1] / ".env"
    if path.exists():
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                os.environ.setdefault(key.strip(), value.strip().strip("\"'"))


def messages(history, temperature=0.9, top_p=0.95, alias="gpt35", *, reasoning_effort=None):
    load_env()
    prefix = f"LATEVAL_{alias.upper()}_"
    key = os.environ.get(prefix + "API_KEY") or os.environ.get("OPENAI_API_KEY")
    model = os.environ.get(f"LATEVAL_{alias.upper()}_MODEL") or os.environ.get("OPENAI_MODEL")
    if not key or not model:
        raise ValueError("请在 .env 中设置 OPENAI_API_KEY 和 OPENAI_MODEL，或用 --offline 验证流程。")
    base = (os.environ.get(prefix + "BASE_URL") or os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1")).rstrip("/")
    payload = {"model": model, "messages": history,
               "temperature": temperature, "top_p": top_p}
    reasoning_effort = reasoning_effort or os.environ.get(prefix + "REASONING_EFFORT")
    if reasoning_effort:
        payload["reasoning_effort"] = reasoning_effort
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    retries = int(os.environ.get("LATEVAL_MAX_RETRIES", "2"))
    for attempt in range(retries + 1):
        request = urllib.request.Request(base + "/chat/completions", data=body,
            headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=float(os.environ.get("LATEVAL_TIMEOUT", "90"))) as response:
                result = json.load(response)
            choice = result["choices"][0]
            if os.environ.get("LATEVAL_TRACE") == "1":
                print(f"API alias={alias} requested={model} returned={result.get('model', 'unknown')} finish={choice.get('finish_reason', 'unknown')}", flush=True)
            if choice.get("finish_reason") == "content_filter":
                return "{INVALID}"
            content = choice["message"]["content"]
            if not isinstance(content, str) or not content.strip():
                raise ValueError("模型返回空内容或非文本内容")
            USAGE["calls"] += 1
            usage = result.get("usage") or {}
            for name in ("prompt_tokens", "completion_tokens"):
                USAGE[name] += usage.get(name, 0) or 0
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
