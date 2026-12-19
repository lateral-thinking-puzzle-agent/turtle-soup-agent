"""Supplement forced-answer AC and reuse verified question-side measurements."""
import argparse
import csv
import hashlib
import json
import os
from pathlib import Path
from statistics import mean

from chat_api.compatible import REQUESTS, load_env
from scripts.compare_replays import compare, reviewed
from src.evaluate import Eval
from src.game import ROOT, load_file

LIVE = ROOT / 'data/results/live'
FOLDERS = [LIVE / (s + '_autodl_r1') for s in ('control', 'streak', 'review', 'combined')]
CACHE = LIVE / 'paired_metrics_r1'
TEMPLATE = load_file(ROOT / 'data/prompt_template/Chinese.json')


def measure(row, source, live):
    ev = Eval('gpt35', [], row['clue'], TEMPLATE, 'gpt4')
    if (not source['yn_valid'] or not source['question_score_is_valid']
            or row['final_answer'] != row['host_records'][-2]['content']
            or row['clue'] != source['clue']):
        raise ValueError(row['id'])
    if row is source:
        raw = row['eval_answer']
    else:
        prompt = TEMPLATE['prompt_ans_eval'].replace('{proposed_ans}', row['final_answer']).replace('{clue}', row['clue'])
        path = CACHE / (hashlib.sha256(prompt.encode()).hexdigest() + '.json')
        if not path.exists():
            if not live:
                raise FileNotFoundError(path)
            for key in ('model', 'base_url', 'reasoning_effort'):
                if os.getenv('LATEVAL_GPT4_' + key.upper()) != row['config']['host_' + key]:
                    raise ValueError('Judge mismatch: ' + key)
            raw = ev.api_request(prompt, temperature=0.3, topP=0.7)
            meta = REQUESTS[-1]
            tmp = path.with_suffix('.tmp')
            tmp.write_text(json.dumps(dict(raw=raw, meta=meta), ensure_ascii=False), encoding='utf8')
            tmp.replace(path)
        saved = load_file(path)
        if saved['meta']['returned_model'] != source['api_calls'][-1]['returned_model']:
            raise ValueError('Judge model changed')
        raw = saved['raw']
    ac, valid = ev.evaluate_overall(raw)
    if not valid:
        raise ValueError(f"Invalid AC for {row['id']}")
    return dict(ac=ac, qr=source['question_score'], qd=source['diversity'],
                at=row['question_turns'], score=row['score'], perfect=int(row['score']==5))


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--live', action='store_true')
    cli.add_argument('--only-id', type=int)
    args = cli.parse_args()
    load_env()
    CACHE.mkdir(exist_ok=True)
    baseline = ROOT / 'data/baselines/deepseek_nothink_host_high_baseline_zh50_20261215.json'
    rows = []
    for pair in compare(baseline, *FOLDERS):
        key = pair['id']
        if args.only_id is not None and args.only_id != key:
            continue
        for i, (plain, final) in enumerate([('control', 'review'), ('memory', 'combined')]):
            file = FOLDERS[i] / f'id_{key}.json'
            base, = load_file(file)
            result = reviewed(file, base, FOLDERS[i+2])
            for mode, row in [(plain, base), (final, result)]:
                rows.append(dict(id=key, mode=mode, **measure(row, base, args.live)))
    if args.only_id is not None:
        print(args.only_id, len(rows))
        return
    for mode in ('control', 'memory', 'review', 'combined'):
        group = [r for r in rows if r['mode'] == mode]
        print(mode, len(group), {k: mean(r[k] for r in group) for k in list(rows[0])[2:]})
    with (ROOT / 'docs/paired-lateval-r1.csv').open('w', encoding='utf-8-sig', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=rows[0])
        writer.writeheader()
        writer.writerows(rows)


if __name__ == '__main__':
    main()
