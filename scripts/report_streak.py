"""Audit and summarize saved single-puzzle streak replays against matching prefixes."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
from statistics import mean

from src.correction_v32 import first_fork


def summarize(baseline, folder):
    raw = baseline.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    eligible = {r["id"]: r for r in json.loads(raw)
                if r["valid"] and r["final_answer"] and first_fork(r) is not None}
    pairs = []
    config = None
    for key, base in eligible.items():
        path = folder / f"id_{key}.json"
        if not path.exists():
            continue
        row, = json.loads(path.read_bytes())
        n = first_fork(base)
        if config is None:
            config = row["config"]
        if (row["config"] != config or config["baseline_sha256"] != digest
                or config.get("memory_mode") != "on_streak" or row["offline"]
                or row["id"] != key or row["reused_turns"] != n
                or row["player_records"][:2*n+2] != base["player_records"][:2*n+2]
                or row["host_records"][:2*n+3] != base["host_records"][:2*n+3]):
            raise ValueError(f"Unexpected replay or changed prefix at id={key}")
        valid = bool(row["valid"] and row["final_answer"] and row["score"] is not None)
        pairs.append(dict(id=key, reused=n, valid=valid, baseline=base["score"],
                          score=row["score"], delta=row["score"]-base["score"] if valid else None,
                          baseline_turns=base["question_turns"], turns=row["question_turns"],
                          writers=len(row["memory_requests"]), writer_ok=row["memory_writer_valid"],
                          deliveries=len(row["memory_deliveries"]), **row["usage"]))
    if not pairs:
        raise ValueError("No completed replays")
    valid = [p for p in pairs if p["valid"]]
    report = dict(eligible=len(eligible), completed=len(pairs), valid=len(valid),
                  invalid_ids=[p["id"] for p in pairs if not p["valid"]],
                  writer_failures=[p["id"] for p in pairs if not p["writer_ok"]],
                  no_delivery=[p["id"] for p in pairs if not p["deliveries"]])
    for field in ("reused", "writers", "deliveries", "calls", "prompt_tokens", "completion_tokens"):
        report[field] = sum(p[field] for p in pairs)
    if valid:
        for field in ("baseline", "score", "baseline_turns", "turns", "delta"):
            report[field] = mean(p[field] for p in valid)
        for field in ("baseline", "score"):
            report[field + "_perfect"] = sum(p[field] == 5 for p in valid)
        report["wins"] = sum(p["delta"] > 0 for p in valid)
        report["losses"] = sum(p["delta"] < 0 for p in valid)
    with (folder / "comparison.csv").open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=list(pairs[0]))
        writer.writeheader()
        writer.writerows(pairs)
    (folder / "summary.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("folder", type=Path)
    args = parser.parse_args()
    print(summarize(args.baseline, args.folder))
