"""Resume a Chinese zero-clue baseline from the first eligible five-no streak."""
import argparse
import hashlib
import json
import os
from pathlib import Path

from chat_api.compatible import load_env
from src.correction_v32 import first_fork
from src.game import ROOT, fill, load_file, play


def prefix(row, item, template, n):
    # query_player will append the last reply, so stop just before it.
    host = row["host_records"][:3+2*n]
    player = row["player_records"][:1+2*n]
    if (row["question"] != item["question"] or row["answer"] != item["answer"]
            or host[1]["content"] != fill(template["prompt_host"], question=item["question"],
                                          answer=item["answer"])
            or player[1]["content"] != fill(template["prompt_player"], question=item["question"])):
        raise ValueError("Puzzle or prompt mismatch")
    for i in range(2*n):
        expected = host[i+3]["content"]
        if i == 2 * row["config"]["max_turns"] - 1:
            expected = fill(template["prompt_tail_player"], Get=expected)
        if expected != row["player_records"][i+2]["content"]:
            raise ValueError("Host and Player prefixes disagree")
    return dict(host=host, player=player, completed=n)


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--baseline", type=Path, required=True)
    cli.add_argument("--output", type=Path, required=True)
    cli.add_argument("--exclude-id", type=int, action="append", default=[])
    cli.add_argument("--only-id", type=int)
    cli.add_argument("--offline", action="store_true")
    modes = cli.add_mutually_exclusive_group()
    modes.add_argument("--control", action="store_true", help="Resume with unmodified player")
    modes.add_argument("--memory-only", action="store_true",
                     help="Resume with streak-triggered memory instead of candidate voting")
    cli.add_argument("--streak-v1", action="store_true", help="Use original memory limits with --memory-only")
    cli.add_argument("--allow-provider-change", action="store_true",
                     help="Allow different API endpoints and record both providers")
    args = cli.parse_args(argv)
    if args.streak_v1 and not args.memory_only:
        cli.error("--streak-v1 requires --memory-only")
    args.memory_mode = "on_streak" if args.memory_only else "none"
    load_env()
    args.player, args.host, args.language = "gpt35", "gpt4", "Chinese"
    args.clues_mode, args.skip_eval = "zero", False
    rows = load_file(args.baseline)
    config = rows[0]["config"]
    for field in ("player", "host", "language", "clues_mode", "skip_eval"):
        if config[field] != getattr(args, field):
            cli.error(f"Incompatible baseline {field}")
    if config["offline"] or "selection_version" in config:
        cli.error("Expected a live baseline")
    overrides = {}
    if not args.offline:
        for role, alias in [("player", "GPT35"), ("host", "GPT4")]:
            for key in ("model", "base_url", "reasoning_effort"):
                if config[f"{role}_{key}"] != os.getenv(f"LATEVAL_{alias}_{key.upper()}"):
                    if key == "base_url" and args.allow_provider_change:
                        url = os.getenv(f"LATEVAL_{alias}_BASE_URL", "")
                        if url.startswith("https://"):
                            overrides[f"{role}_base_url"] = url
                            overrides[f"baseline_{role}_base_url"] = config[f"{role}_base_url"]
                            continue
                    cli.error(f"Baseline mismatch: {role} {key}")
        if config["player_reasoning_effort"] != "none":
            cli.error("Normal Player must run with reasoning disabled")
    args.max_turns = config["max_turns"]
    run_config = dict(config, offline=args.offline, selection_version="3.2", trigger_negatives=5,
                      correction_effort="high", num_candidates=3,
                      baseline_sha256=hashlib.sha256(args.baseline.read_bytes()).hexdigest())
    if args.memory_only:
        from src.memory_working_mechanism import streak_class
        run_config = dict(config, offline=args.offline, memory_mode=args.memory_mode,
                          memory_version=streak_class(args).version, baseline_sha256=run_config["baseline_sha256"])
    if args.control:
        run_config = dict(config, offline=args.offline, memory_mode="none", replay_control=True,
                          baseline_sha256=run_config["baseline_sha256"])
    run_config.update(overrides)
    template = load_file(ROOT / "data/prompt_template/Chinese.json")
    puzzles = {p["id"]: p for p in load_file(ROOT / "data/chinese.json")}
    forks = {}
    for row in rows:
        key = row["id"]
        if key in args.exclude_id or (args.only_id is not None and key != args.only_id):
            continue
        if row["config"] != config or not row["valid"] or not row["final_answer"]:
            cli.error(f"Invalid baseline at id={key}")
        n = first_fork(row)
        if n is not None:
            forks[key] = prefix(row, puzzles[key], template, n)
    if not forks:
        cli.error("No eligible puzzles")
    results = load_file(args.output) if args.output.exists() else []
    if any(r["config"] != run_config or r["id"] not in forks for r in results):
        cli.error("Output belongs to a different experiment")
    done = {r["id"] for r in results}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    for key, fork in forks.items():
        if key in done:
            continue
        result = play(puzzles[key], template, args, fork=fork)
        result["config"] = run_config
        results.append(result)
        tmp = args.output.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(args.output)
        print(f"id={key} reused={fork['completed']} valid={result['valid']} score={result['score']}")


if __name__ == "__main__":
    main()
