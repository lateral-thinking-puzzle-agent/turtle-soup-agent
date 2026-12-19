"""Audit the 23-puzzle workflow using committed CSVs. --costs needs local logs."""
import argparse
import csv
import random
from statistics import mean

from scripts.score_paired import ROOT, FOLDERS, load_file, reviewed

DOCS = ROOT / 'docs'
MODES = ('control', 'review', 'memory', 'combined')


def read(name):
    with (DOCS / name).open(encoding='utf-8-sig', newline='') as f:
        return list(csv.DictReader(f))


def costs():
    rows = []
    for pair in read('paired-autodl-r1.csv'):
        key = pair['id']
        for i in range(2):
            path = FOLDERS[i] / f'id_{key}.json'
            base, = load_file(path)
            final = reviewed(path, base, FOLDERS[i+2])
            # These runs all ended with answer, grade, and three coverage calls.
            calls = base['api_calls']
            if ([x['alias'] for x in calls[-5:]] != ['gpt35'] + ['gpt4']*4
                    or not all(base.get(k) for k in ('yn_valid','eval_question','eval_answer'))):
                raise ValueError(f'Unexpected tail at {key}')
            for mode, result in zip(MODES[2*i:2*i+2], (base, final)):
                used = calls[:-3]
                if result is not base:
                    if [a['purpose'] for a in result['api_calls']] != ['final_review', 'dialogue']:
                        raise ValueError(f'Unexpected review at {key}')
                    used = calls[:-5] + result['api_calls']
                if not result['valid'] or result['score'] != float(pair[mode]):
                    raise ValueError(f'Score mismatch at {key}')
                rows.append(dict(id=key, mode=mode, calls=len(used),
                                 tokens=sum(a['prompt_tokens'] + a['completion_tokens'] for a in used)))
    with (DOCS / 'paired-costs-r1.csv').open('w', encoding='utf-8-sig', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def interval(diffs):
    rng = random.Random(42)
    n = len(diffs)
    samples = sorted(sum(rng.choices(diffs, k=n))/n for _ in range(20000))
    return mean(diffs), samples[499], samples[19499]


def summary():
    pairs = read('paired-autodl-r1.csv')
    keys = [(p['id'], mode) for p in pairs for mode in MODES]
    data = {k: {} for k in keys}
    if len(data) != 92:
        raise ValueError('Expected 23 distinct puzzle IDs')
    for table in ('lateval', 'dimensions', 'costs'):
        rows = read(f'paired-{table}-r1.csv')
        if len(rows) != len(keys) or {(x['id'], x['mode']) for x in rows} != set(keys):
            raise ValueError(f'Incomplete or duplicate rows in {table}')
        for row in rows:
            data[row.pop('id'), row.pop('mode')].update({k: float(v) for k,v in row.items()})
    for mode in MODES:
        group = [data[p['id'], mode] for p in pairs]
        if any(x['score'] != float(p[mode]) for x,p in zip(group,pairs)):
            raise ValueError(f'Inconsistent scores for {mode}')
        print(mode, {k:round(mean(x[k] for x in group), 5) for k in group[0]})
    for mode in MODES[:-1]:
        for metric in ('score', 'ac', 'overall'):
            diffs = [data[p['id'], 'combined'][metric]-data[p['id'], mode][metric] for p in pairs]
            print('combined -', mode, metric, tuple(round(v, 5) for v in interval(diffs)))


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--costs', action='store_true')
    if cli.parse_args().costs:
        costs()
    summary()
