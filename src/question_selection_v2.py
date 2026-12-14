"""V2: one private decision, public facts only, deterministic local ranking."""
import json
import re

from src.question_selection import gain, normalize, similarity

VERSION = 2
# core, relevance, premise, gain
WEIGHTS = {
    "explore": [0.35, 0.25, 0.20, 0.20],
    "reset": [0.25, 0.20, 0.45, 0.10],
    "verify": [0.55, 0.30, 0.10, 0.05],
}
PROMPT = """你是海龟汤（横向思维谜题）玩家。目标是用尽量少的是否问题还原完整、具体的汤底。
仅使用汤面、许可线索和真实问答。先独立想最简单、巧妙、能同时解释所有反常细节的故事。
注意双关、视角、身份、误认和隐藏条件。不要给汤面添加无根据的设定。否只排除问到的命题，
无关不是否定；对含“或”的问题回答是不能确认每项。用指定语言写问题和答案，只返回一个紧凑 JSON。
能给出具体解释时先自检：反常现象均解释了？关键身份、动机、中间因果齐全？符合全部明确反馈？
{"action":"answer","answer":"具体完整的单一故事","core":true,"causal":true,"consistent":true,
"gap":"","verify":""}
若仍有足以改变解释的关键缺口，对应布尔值填 false，gap 填缺口，verify 填最能补足它的一个是否问句。
不要为无关细节拖延；若有矛盾先修正；核心已完整时可直接作答。
否则用如下格式（仅示范一项）：
{"action":"ask","hypotheses":["简短解释一","简短解释二"],"candidates":[
{"question":"某事是否发生？","type":"best","fact":["主体","关系","对象及必要条件"],"C":1,"R":0.7,"P":0,"pred":"YN"}]}
提取2到4个不同的合理解释，不要为每问硬凑一个假设。生成K个不同方向的候选，有效方向少时可减少。
依次是 best 最想直接问的问题、premise 检查共同假设中的隐含前提、cause 补全关键因果、alternative 换主体或解释。
确保有问题能直接测试最可能的解释。优先短问句，每问只验证一个事实，不带编号，以问号结束。
避免把多个猜测用“或”“且”合问，不要重复已知或把假设当事实。对同一事实使用稳定的主体、关系、对象三元组。
C 是解决核心矛盾的价值，R 是与汤面和反馈的相关性，P 是检验多个解释依赖的未经证实前提的价值。
分别取 1 直接、0.7 重要、0.3 辅助、0 无。pred 按假设顺序每项一字母 Y是 N否 I无关 U不确定。
遵守输入的 strategy，recent 是已收到的真实反馈。无需输出分析。"""
FINAL_CHECK = (
    "提交前核对每条明确的否定反馈，修正矛盾。给出最合理、具体、能解释反常现象的完整因果故事。"
    "仅按原格式作答。"
)
FEEDBACK = {"是": "Y", "不是": "N", "否": "N", "与此无关": "I", "无关": "I",
            "yes": "Y", "no": "N", "irrelevant": "I"}


def strategy(history, remaining):
    values = []
    for m in history:
        if m["role"] == "user":
            text = re.split("[:：]", m["content"])[-1].strip(" \r\n。.!！" + chr(96)).lower()
            values.append(FEEDBACK.get(text, "U"))
    recent = "".join(values)
    phase, hint = "explore", "优先测试能区分不同解释的关键条件。"
    if remaining <= 3:
        phase, hint = "verify", "接近上限，验证能改变最终故事的缺口，不再猜外围细节。"
    elif recent.endswith(("NNN", "II")):
        phase, hint = "reset", "连续否定或无关，换方向，检查之前一直默认的前提。"
    elif recent.endswith("Y"):
        phase, hint = "verify", "顺着已确认的关键事实检验因果，补足身份和动机。"
    if recent.endswith("NNNNN"):
        hint += "至少两个候选要跳出原先的共同设定。"
    return phase, hint, recent[-5:]


def clean(value):
    return value.strip() if isinstance(value, str) else ""


def question(value):
    q = re.sub(r"^(问题|question)\s*\d*\s*[:：]\s*", "", clean(value), flags=re.I)
    if not re.fullmatch(r"[^?？\r\n]+[?？]", q) or not normalize(q):
        return ""
    if re.search(r"(?:答案|answer)\s*[:：]|^(为什么|为何|怎样|如何|谁是|(?:why|how|where|when|who|what)\b)", q, re.I):
        return ""
    return q


def fact_key(value):
    if isinstance(value, list) and len(value) == 3:
        parts = tuple(normalize(clean(v)) for v in value)
        if all(parts):
            return parts
    return ()


def level(x):
    return x if type(x) in (float, int) and 0 <= x <= 1 else 0


def rank(candidates, hypotheses, previous, facts, phase):
    """facts contains only selected facts indexed by public question number."""
    rows = []
    for candidate in candidates:
        if not isinstance(candidate, dict):
            continue
        q = question(candidate.get("question"))
        key = fact_key(candidate.get("fact"))
        row = dict(question=q or clean(candidate.get("question")), type=clean(candidate.get("type")),
                   fact=list(key))
        rows.append(row)
        if not q:
            row["filtered"] = "format"
            continue
        if any(normalize(q) == normalize(old) for old in previous) or (key and key in facts):
            row["filtered"] = "history"
            continue
        overlap = max((similarity(key[2], old[2]) for old in facts
                       if key and old and old[:2] == key[:2]), default=0)
        # New subjects and refinements get no novelty reward or global text penalty.
        penalty = 0.12 if overlap >= 0.85 else 0
        pred = clean(candidate.get("pred")).upper()
        vector = [{"Y": "yes", "N": "no", "I": "irrelevant", "U": "unknown"}.get(x)
                  for x in pred]
        info = gain(vector, len(hypotheses))
        core, rel, premise = (level(candidate.get(k)) for k in ("C", "R", "P"))
        row.update(core=core, relevance=rel, premise=premise, pred=pred,
                   gain=info, penalty=penalty)
    valid = [row for row in rows if "filtered" not in row]
    wc, wr, wp, wg = WEIGHTS[phase]
    # Do not reward or penalise missing predictions or invariant splits.
    use_gain = all(r["gain"] is not None for r in valid) and len({r["gain"] for r in valid}) > 1
    for row in valid:
        score = wc * row["core"] + wr * row["relevance"] + wp * row["premise"]
        if use_gain:
            score += wg * row["gain"]
        else:
            score /= 1 - wg
        row.update(score=round(score - row["penalty"], 6), gain_used=use_gain)
    kept = []
    for row in sorted(valid, key=lambda x: -x["score"]):
        if any(normalize(row["question"]) == normalize(other["question"]) or
               (row["fact"] and row["fact"] == other["fact"]) for other in kept):
            row["filtered"] = "candidate"
        else:
            kept.append(row)
    if not kept:
        return rows, None
    close = [r for r in kept if kept[0]["score"] - r["score"] <= 0.0200001]
    best = max(close, key=lambda x: (x["core"], x["relevance"], x["score"]))
    best["selected"] = True
    return rows, best


class QuestionSelector:
    def __init__(self, story, clues, language, k, max_turns):
        self.context = dict(story=story, clues=clues, language=language, K=k)
        self.max_turns = max_turns
        self.trace = []

    def final_instruction(self):
        if self.context["language"] == "Chinese":
            return FINAL_CHECK
        return "Check all explicit negatives and give one complete causal explanation in the required format."

    def select(self, api, messages):
        history = messages[2:]
        previous = [m["content"] for m in history if m["role"] == "assistant"]
        turn = len(previous) + 1
        remaining = self.max_turns - len(previous)
        phase, hint, recent = strategy(history, remaining)
        context = dict(self.context, history=history, remaining=remaining, strategy=hint, recent=recent)
        raw = api([dict(role="system", content=PROMPT),
                   dict(role="user", content=json.dumps(context, ensure_ascii=False))])
        entry = dict(turn=turn, phase=phase, recent=recent, remaining=remaining, fallback=False)
        previous_checks = [e for e in self.trace if e.get("action") == "verify"]
        facts = [fact_key(e.get("selected_fact")) for e in self.trace]
        self.trace.append(entry)
        if raw in ("{INVALID}", "{REPEAT}"):
            entry["action"] = "invalid"
            return raw
        try:
            obj = json.loads(raw.strip().strip(chr(96)).removeprefix("json").strip())
        except ValueError:
            obj = None
        chinese = self.context["language"] == "Chinese"
        prefix = f"问题{turn}：" if chinese else f"Question {turn}: "
        if isinstance(obj, dict) and obj.get("action") == "answer":
            answer = re.sub(r"^(答案|answer)\s*[:：]\s*", "", clean(obj.get("answer")), flags=re.I)
            check = {k: obj.get(k) is True for k in ("core", "causal", "consistent")}
            gap, q = clean(obj.get("gap")), question(obj.get("verify"))
            entry.update(check=check, gap=gap)
            repeated = any(normalize(q) == normalize(old) for old in previous)
            known_gap = any(normalize(gap) == normalize(e["gap"]) for e in previous_checks)
            if q and (gap or not all(check.values())) and not repeated and not known_gap and remaining > 0:
                entry.update(action="verify", selected_question=q)
                return prefix + q
            if answer and all(check.values()) and (not gap or known_gap or repeated):
                entry.update(action="answer")
                return ("答案：" if chinese else "Answer: ") + answer
        if isinstance(obj, dict) and obj.get("action") == "ask":
            hs = obj.get("hypotheses")
            if not isinstance(hs, list) or not all(clean(h) for h in hs):
                hs = []
            candidates = obj.get("candidates")
            if isinstance(candidates, list):
                rows, best = rank(candidates[:self.context["K"]], hs, previous, facts, phase)
                entry.update(candidates=rows, hypotheses=hs)
                if best:
                    entry.update(action="ask", selected_question=best["question"], selected_fact=best["fact"])
                    return prefix + best["question"]
        entry.update(action="fallback", fallback=True,
                     reason="no_valid_question" if "candidates" in entry else "invalid_or_incomplete")
        return api(messages)
