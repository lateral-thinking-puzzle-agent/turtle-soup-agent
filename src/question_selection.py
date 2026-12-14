"""One private proposal per turn. Only the chosen action enters the game."""
import json
import math
import re
import unicodedata

VERSION = 1
WEIGHTS = (0.50, 0.30, 0.20)
DUPLICATE = 0.85
PROMPT = """你是海龟汤玩家。输入是汤面、允许的线索和真实问答。仅根据这些信息推断，
不要将猜测当作事实。始终用指定语言写问题和答案。只输出一个 JSON 对象。
若已经能解释关键反常现象及其因果关系，输出 {"action":"answer","answer":"完整汤底"}。
否则在本轮临时提出3至5个不同且符合反馈的可能解释（允许更少），生成 K 个不同方向的候选。
优先区分可能解释，验证关键因果或补全缺失环节。每问只验证一个事实，可用是/否回答，以问号结尾。
不要重复、反向复述已知事实或只换说法。不要带问题编号。每个候选按假设顺序预测回答，
只能用 yes、no、unknown（无关或无法确定）。relevance 为0到1的数字，直接解释核心矛盾为1，
辅助信息为0.5，无关为0。格式示例（仅展示一个候选）：
{"action":"ask","hypotheses":["解释一","解释二"],"candidates":[
{"question":"某事是否发生？","predictions":["yes","no"],"relevance":0.75}]}"""


def normalize(question):
    text = unicodedata.normalize("NFKC", question).lower()
    text = re.sub(r"^\s*(问题|question)\s*\d*\s*:\s*", "", text)
    return re.sub(r"[\W_]", "", text.replace("是不是", "是否"))


def similarity(left, right):
    left, right = normalize(left), normalize(right)
    if left == right:
        return 1.0
    a = set(zip(left, left[1:]))
    b = set(zip(right, right[1:]))
    return len(a & b) / max(1, len(a | b))


def gain(predictions, count):
    if (count < 2 or not isinstance(predictions, list) or len(predictions) != count
            or any(v not in ("yes", "no", "unknown", "irrelevant") for v in predictions)):
        return None
    yes, no = predictions.count("yes"), predictions.count("no")
    if not yes or not no:
        return 0.0
    return -sum(n / count * math.log2(n / (yes + no)) for n in (yes, no))


def rank(candidates, hypotheses, history):
    rows = []
    for candidate in candidates:
        if not isinstance(candidate, dict):
            continue
        q = candidate.get("question")
        if not isinstance(q, str):
            continue
        q = re.sub(r"^(?:问题|question)\s*\d*\s*[:：]\s*", "", q.strip(), flags=re.I)
        row = {"question": q}
        rows.append(row)
        if (not re.fullmatch(r"[^?？\r\n]+[?？]", q) or not normalize(q)
                or re.search(r"(?:答案|answer)\s*[:：]|为什么|为何|怎样|如何|谁是|^(why|how|where|when|who|what)\b", q, re.I)):
            row["filtered"] = "format"
            continue
        overlap = max((similarity(q, old) for old in history), default=0.0)
        if overlap >= DUPLICATE:
            row["filtered"] = "history"
            continue
        relevance = candidate.get("relevance")
        if type(relevance) not in (int, float) or not 0 <= relevance <= 1:
            row["filtered"] = "relevance"
            continue
        predictions = candidate.get("predictions")
        info = gain(predictions, len(hypotheses))
        g, r, n = WEIGHTS
        # A broken prediction vector should not earn a perfect information score.
        score = r * relevance + n * (1 - overlap) + g * (info or 0)
        if len(hypotheses) < 2:
            score /= r + n
        row.update(predictions=predictions if info is not None else None, gain=info,
                   relevance=relevance, novelty=1 - overlap, score=round(score, 6))
    ranked = sorted((x for x in rows if "score" in x), key=lambda x: -x["score"])
    kept = []
    for row in ranked:
        if any(similarity(row["question"], other["question"]) >= DUPLICATE for other in kept):
            row["filtered"] = "candidate"
        else:
            kept.append(row)
    if kept:
        kept[0]["selected"] = True
    return rows, kept[0]["question"] if kept else None


class QuestionSelector:
    def __init__(self, story, clues, language, k):
        self.context = dict(story=story, clues=clues, language=language, K=k)
        self.trace = []

    def select(self, api, messages):
        # Skip system and the original single-action prompt. Remaining messages
        # are alternating public questions and replies including the latest reply.
        history = messages[2:]
        previous = [m["content"] for m in history if m["role"] == "assistant"]
        turn = len(previous) + 1
        entry = dict(turn=turn, fallback=False)
        self.trace.append(entry)
        raw = api([{"role": "system", "content": PROMPT},
                   {"role": "user", "content": json.dumps(
                       dict(self.context, history=history), ensure_ascii=False)}])
        if raw in ("{INVALID}", "{REPEAT}"):
            entry["action"] = "invalid"
            return raw
        try:
            obj = json.loads(re.sub(r"^\x60{3}(?:json)?\s*|\s*\x60{3}$", "", raw.strip(), flags=re.I))
        except ValueError:
            obj = None
        chinese = self.context["language"] == "Chinese"
        if isinstance(obj, dict):
            answer = obj.get("answer")
            if obj.get("action") == "answer" and isinstance(answer, str) and answer.strip():
                entry["action"] = "answer"
                return ("答案：" if chinese else "Answer: ") + re.sub(
                    r"^(?:答案|answer)\s*[:：]\s*", "", answer.strip(), flags=re.I)
            candidates = obj.get("candidates")
            if obj.get("action") == "ask" and isinstance(candidates, list):
                hs = obj.get("hypotheses")
                if not isinstance(hs, list) or not all(isinstance(h, str) and h.strip() for h in hs):
                    hs = []
                rows, question = rank(candidates[:self.context["K"]], hs, previous)
                entry.update(hypotheses=hs, candidates=rows)
                if question:
                    entry.update(action="ask", selected_question=question)
                    return (f"问题{turn}：" if chinese else f"Question {turn}: ") + question
        # Only malformed or exhausted proposals require a second, baseline call.
        entry.update(action="fallback", fallback=True,
                     reason="no_valid_question" if "candidates" in entry else "invalid_output")
        return api(messages)
