"""Run with python -m scripts.summarize_selection <live results.json>."""
import argparse
import json
import re
from pathlib import Path
from statistics import mean

from scripts.summarize_baseline import summarize
from src.question_selection import DUPLICATE, normalize, similarity


def report(rows):
    if not rows or any(row.get("offline") for row in rows):
        raise ValueError("Expected non-empty live results")
    if len({row["id"] for row in rows}) != len(rows):
        raise ValueError("Duplicate puzzle IDs")
    if any(row["config"] != rows[0]["config"] for row in rows):
        raise ValueError("Mixed experiment configurations")
    stats = summarize(rows)
    total = exact = repeated = irrelevant = 0
    for row in rows:
        history = []
        records = row["host_records"][3:]
        for i in range(row["question_turns"]):
            q, reply = (m["content"] for m in records[2*i:2*i+2])
            exact += any(normalize(q) == normalize(old) for old in history)
            repeated += any(similarity(q, old) >= DUPLICATE for old in history)
            irrelevant += bool(re.search(r"无关|irrelevant", reply, re.I))
            history.append(q)
            total += 1
    successes = [r["question_turns"] for r in rows if r["success"]]
    decisions = [x for r in rows for x in r.get("selection_trace", [])]
    stats.update(questions=total, duplicate_threshold=DUPLICATE,
                 exact_rate=exact / total if total else None,
                 repeat_rate=repeated / total if total else None,
                 irrelevant_rate=irrelevant / total if total else None,
                 mean_success_turns=mean(successes) if successes else None,
                 decisions=len(decisions),
                 fallback_rate=mean(x["fallback"] for x in decisions) if decisions else None)
    return stats


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    text = json.dumps(report(json.loads(args.input.read_text(encoding="utf-8"))), indent=2)
    if args.output:
        args.output.write_text(text + "\n", encoding="utf-8")
    print(text)
