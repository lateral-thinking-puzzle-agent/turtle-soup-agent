"""V3: one proposal per turn, public history and local phase preferences."""
import json
import re

from src import question_selection_v2 as v2
from src.question_selection import gain, normalize

VERSION = 3
# Reuse the V2 gain weight. Phase bonuses only bias the choice between roles.
PREFERENCES = {
    "explore": {"premise": 0, "cause": 0, "alternative": 0},
    "deepen": {"premise": 0, "cause": .12, "alternative": 0},
    "reset": {"premise": .08, "cause": 0, "alternative": .08},
    "verify": {"premise": .02, "cause": .04, "alternative": 0},
}
PROMPT_VERSION = "3.1"
PROMPT = """你是海龟汤玩家。只用汤面、允许的线索和真实问答，尽早还原能解释全部反常现象的单一故事。

先核对反馈。是：确认所问命题，可追查因果。否：只排除所问命题，勿换说法重新引入。无关：停止追查该细节，回到核心现象。猜想与举例均未得到确认。

若已有符合反馈、解释全部反常之处的故事，立即用answer交卷，写清具体因果，gap留空，可省略假设和候选。
否则按本轮策略提出3个与反馈相容、核心机制不同的简短解释。优先简单解释，避免凭空增加人物和事件。
围绕未解现象各提一个问题：
premise：检查默认的身份、对象、时空条件或词义。
cause：验证已知事实与反常结果间缺失的因果环节。
alternative：改变关键前提，换主体、动机或因果方向，勿只换细节。
先验证猜想本身，再问细节。每问只查一个未知事实，能用是或否回答，以问号结束。若不能区分解释或补全因果，换一个问题。
pred按3个解释的顺序，分别假定解释成立，预测主持人回答。恰好3个连续字母，Y是、N否、I无关、U无法判断，据实填写。
若已能写出故事但还有足以改变结论的关键缺口，answer填完整暂定故事，gap逐字复制对应候选的question。仍在探索时两者均留空。

用指定语言只输出一个JSON：
{"hypotheses":["解释一","解释二","解释三"],"candidates":[
{"type":"premise","question":"问题一？","pred":"YNN"},
{"type":"cause","question":"问题二？","pred":"NYU"},
{"type":"alternative","question":"问题三？","pred":"NNY"}],"answer":"","gap":""}"""


def strategy(history, remaining):
    values = [re.split("[:：]", m["content"])[-1].strip(" \r\n。.!！" + chr(96)).lower()
              for m in history if m["role"] == "user"]
    recent = "".join(v2.FEEDBACK.get(x, "U") for x in values[-5:])
    if remaining <= 3:
        return "verify", "验证最能改变最终解释的缺口，尤其是仍未解释的条件。", recent
    if recent.endswith(("NNN", "II")):
        hint = "检查一直默认的前提，尝试不同的解释。"
        if recent.endswith(("NNNNN", "II")):
            hint += "至少两个候选要跳出原先的共同设定。"
        return "reset", hint, recent
    if recent.endswith("Y"):
        return "deepen", "沿刚确认的事实追查缺失的因果环节。", recent
    return "explore", "优先区分可能解释，检查反常之处。", recent


def rank(options, hypotheses, previous, phase, recent):
    seen = {normalize(q) for q in previous}
    rows = []
    preferences = PREFERENCES[phase]
    for item in options:
        if not isinstance(item, dict):
            continue
        q = v2.question(item.get("question"))
        kind = v2.clean(item.get("type"))
        pred = v2.clean(item.get("pred")).upper()
        row = dict(type=kind, question=q, pred=pred)
        rows.append(row)
        if not q or kind not in preferences:
            row["filtered"] = "format"
            continue
        if normalize(q) in seen:
            row["filtered"] = "duplicate"
            continue
        seen.add(normalize(q))
        labels = {"Y": "yes", "N": "no", "I": "irrelevant", "U": "unknown"}
        row["gain"] = gain([labels.get(c) for c in pred], len(hypotheses))
        row["bonus"] = preferences[kind]
        if phase == "reset" and recent.endswith(("NNNNN", "II")):
            row["bonus"] *= 2

    valid = [r for r in rows if "filtered" not in r]
    gains = {r["gain"] for r in valid}
    use_gain = None not in gains and len(gains) > 1
    weight = v2.WEIGHTS["verify" if phase == "deepen" else phase][-1]
    for row in valid:
        row["gain_used"] = use_gain
        row["score"] = round(row["bonus"] + (weight * row["gain"] if use_gain else 0), 6)
    # Resolve exact ties independently of the order in the model's JSON.
    best = max(valid, key=lambda r: (r["score"], -len(r["question"]), r["question"]), default=None)
    return rows, best


class QuestionSelector(v2.QuestionSelector):
    def select(self, api, messages):
        history = messages[2:]
        previous = [m["content"] for m in history if m["role"] == "assistant"]
        remaining = self.max_turns - len(previous)
        phase, hint, recent = strategy(history, remaining)
        context = dict(self.context, history=history, remaining=remaining, strategy=hint)
        raw = api([dict(role="system", content=PROMPT),
                   dict(role="user", content=json.dumps(context, ensure_ascii=False))])
        turn = len(previous) + 1
        entry = dict(turn=turn, remaining=remaining, recent=recent, phase=phase, fallback=False)
        self.trace.append(entry)
        if raw in ("{INVALID}", "{REPEAT}"):
            entry["action"] = "invalid"
            return raw
        try:
            obj = json.loads(raw.strip().strip(chr(96)).removeprefix("json").strip())
        except ValueError:
            obj = {}
        if not isinstance(obj, dict):
            obj = {}
        hypotheses = obj.get("hypotheses", [])
        if not isinstance(hypotheses, list) or not all(v2.clean(h) for h in hypotheses):
            hypotheses = []
        options = obj.get("candidates", [])
        options = options[:self.context["K"]] if isinstance(options, list) else []
        answer = re.sub(r"^(答案|answer)\s*[:：]\s*", "", v2.clean(obj.get("answer")), flags=re.I)
        gap = v2.clean(obj.get("gap"))
        if gap.lower() in {"无", "none", "null"}:
            gap = ""
        if answer:
            entry["phase"] = "verify"
        rows, best = rank(options, hypotheses, previous, entry["phase"], recent)
        entry.update(hypotheses=hypotheses, candidates=rows, gap=gap)
        chinese = self.context["language"] == "Chinese"
        prefix = f"问题{turn}：" if chinese else f"Question {turn}: "
        if answer and not re.search(r"[?？]|(?:问题|question)\s*\d*\s*[:：]", answer, re.I):
            verify = v2.question(gap)
            if verify and normalize(verify) not in {normalize(q) for q in previous}:
                for row in rows:
                    if "score" in row and normalize(row["question"]) == normalize(verify):
                        row["selected"] = True
                        break
                entry.update(action="verify", selected_question=verify)
                return prefix + verify
            if not gap or verify or not best:
                entry["action"] = "answer"
                return ("答案：" if chinese else "Answer: ") + answer
        if best:
            best["selected"] = True
            entry.update(action="ask", selected_question=best["question"])
            return prefix + best["question"]
        # Reuse a plain question if JSON formatting failed. No second proposal call.
        plain = v2.question(raw.strip().strip(chr(96)))
        if plain and normalize(plain) not in {normalize(q) for q in previous}:
            entry.update(action="fallback", fallback=True, selected_question=plain)
            return prefix + plain
        entry.update(action="fallback", fallback=True, reason="no_valid_candidate")
        return "{REPEAT}"
