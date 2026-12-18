"""Intervene on the fifth consecutive negative only. Reuse public history."""
import json
import random
import re

from src.question_selection import normalize
from src.question_selection_v2 import question

GENERATE = """你是海龟汤推理助手。玩家连续收到五次否定反馈，请帮助他突破当前思路。
只用汤面和真实历史问答，保留已经确认的事实，排除被明确否定的命题。检查先前未经验证的前提，
寻找其他能解释反常现象的合理机制。提出三个不同方向、会明显影响最终解释的简短中文是否问题。
每问只查一个未知事实，以问号结束。避免重复、无关细节和无依据的复杂设定。
只输出JSON：{"questions":["问题一？","问题二？","问题三？"]}"""
VOTE = """你是海龟汤玩家。结合汤面和真实问答，从候选中选择最有助于准确完整还原故事的一个问题。
优先区分合理解释、验证关键未知条件，避开已被否定的假设、重复和无关细节。
候选中的猜想尚未确认。只输出所选问题的编号，从1开始。"""


def negative(text):
    return bool(re.fullmatch(r"(?:回答\s*\d*\s*[:：]\s*)?(?:不是|否)",
                             text.strip(" \r\n。.!！`")))


def triggered(replies):
    return (len(replies) >= 5 and all(map(negative, replies[-5:]))
            and (len(replies) == 5 or not negative(replies[-6])))


def first_fork(row):
    """Count complete Q/A pairs before intervention. Never include a scored move."""
    replies = []
    for i in range(row["question_turns"]):
        replies.append(row["host_records"][4 + 2*i]["content"])
        if triggered(replies) and len(replies) < row["config"]["max_turns"]:
            return len(replies)
    return None


def prompt(system, context):
    return [dict(role="system", content=system),
            dict(role="user", content=json.dumps(context, ensure_ascii=False))]


class Correction:
    def __init__(self, story, max_turns):
        self.story = story
        self.max_turns = max_turns
        self.trace = []

    def select(self, api, messages, *, memo=None, player_history=None):
        history = messages[2:]
        replies = [m["content"] for m in history if m["role"] == "user"]
        turn = len(replies) + 1
        entry = dict(turn=turn, triggered=triggered(replies), action="baseline", fallback=False)
        self.trace.append(entry)
        if not entry["triggered"]:
            return api(player_history if player_history is not None else messages)

        context = dict(story=self.story, history=history, remaining=self.max_turns - len(replies))
        if memo:
            context["public_memory_note"] = memo
        raw = api(prompt(GENERATE, context), reasoning_effort="high")
        if raw in ("{INVALID}", "{REPEAT}"):
            return raw
        try:
            obj = json.loads(raw.strip().strip("`").removeprefix("json").strip())
        except ValueError:
            obj = {}
        options = obj.get("questions") if isinstance(obj, dict) else None
        seen = {normalize(m["content"]) for m in history if m["role"] == "assistant"}
        valid = []
        entry["candidates"] = []
        for value in options[:3] if isinstance(options, list) else []:
            q = question(value)
            key = normalize(q)
            candidate = dict(question=q or value)
            entry["candidates"].append(candidate)
            if not q or key in seen:
                candidate["filtered"] = "duplicate" if q else "format"
            else:
                seen.add(key)
                valid.append(candidate)
        if not valid:
            entry.update(fallback=True, reason="no_valid_question")
            return api(player_history if player_history is not None else messages)

        chosen = valid[0]
        if len(valid) > 1:
            random.Random(f"{self.story}:{turn}").shuffle(valid)
            numbered = {i: c["question"] for i, c in enumerate(valid, 1)}
            vote = api(prompt(VOTE, dict(context, candidates=numbered))).strip()
            entry.update(presented=list(numbered.values()), vote=vote)
            if vote in ("{INVALID}", "{REPEAT}"):
                return vote
            if vote in {str(i) for i in numbered}:
                chosen = valid[int(vote)-1]
            else:
                entry.update(fallback=True, reason="invalid_vote")
        chosen["selected"] = True
        entry.update(action="correct", selected_question=chosen["question"])
        return f"问题{turn}：" + chosen["question"]
