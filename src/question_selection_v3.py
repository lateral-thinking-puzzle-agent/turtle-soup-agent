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
PROMPT = """你是海龟汤玩家。只用汤面、允许的线索和真实问答，尽早还原能解释全部反常现象的单一故事。
用指定语言输出一个 JSON，不输出推理过程。每轮独立考虑2到3个符合反馈、机制不同的简短解释。
{"hypotheses":["解释一","解释二"],"candidates":[
{"type":"premise","question":"检查默认但未验证的前提？","pred":"YN"},
{"type":"cause","question":"补足已知现象的原因或中间环节？","pred":"NY"},
{"type":"alternative","question":"检验另一种机制或视角？","pred":"YU"}],"answer":"","gap":""}
三个问题分别承担上述功能，每个只验证一个事实，简短、能用是或否回答，以问号结束。
三个方向要真正不同，避免同一猜想的不同细节。pred按假设顺序每项一字母，Y是、N否、I无关、U不确定。
否只排除问到的命题，无关不是否定。不要把举例当成已确认事实。不要重复已知内容。
任何轮次若已有合理完整的解释，在answer中给出单一具体的因果故事，核对每项明确否定和汤面中的反常细节。
若仍有足以改变故事的关键缺口，gap填一个可直接问主持人的简短是否问题，放入三个候选中。
若故事完整，gap留空即可交卷，可省略候选。不要为了外围细节拖延。若还没有完整解释，answer留空。"""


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
