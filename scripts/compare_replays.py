"""Compare live control, memory and final review on the same eligible puzzles."""
import argparse
import csv
import hashlib
import json
from pathlib import Path

from src.correction_v32 import first_fork


def reviewed(source, row, folder):
    if row['question_turns'] < row['config']['max_turns']:
        return row
    result, = json.loads((folder / source.name).read_bytes())
    if (not result['reviewed']
            or result['config']['control_sha256'] != hashlib.sha256(source.read_bytes()).hexdigest()
            or result['host_records'][:-2] != row['host_records'][:-2]
            or result['player_records'][:-2] != row['player_records'][:-2]):
        raise ValueError(f'Final replay mismatch at {source.name}')
    return result


def compare(baseline, control, memory, review, combined):
    raw = baseline.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    for base in json.loads(raw):
        n = first_fork(base)
        if not base['valid'] or not base['final_answer'] or n is None:
            continue
        key = base['id']
        name = f'id_{key}.json'
        data = (control / name).read_bytes()
        c, = json.loads(data)
        m, = json.loads((memory / name).read_bytes())
        if not c['config'].get('replay_control') or m['config']['memory_mode'] != 'on_streak':
            raise ValueError(f'Wrong replay mode at {key}')
        for row in (c, m):
            if (row['config']['baseline_sha256'] != digest or row['reused_turns'] != n
                    or row['host_records'][:3+2*n] != base['host_records'][:3+2*n]
                    or row['player_records'][:2+2*n] != base['player_records'][:2+2*n]):
                raise ValueError(f'Prefix mismatch at {key}')
        forced = c['question_turns'] == c['config']['max_turns']
        r = reviewed(control / name, c, review)
        both = reviewed(memory / name, m, combined)
        models = set()
        for row in (c, m, r, both):
            if row['id'] != key or row['offline'] or not row['valid'] or not row['final_answer']:
                raise ValueError(f'Invalid live row at {key}')
            for role in ('player', 'host'):
                for field in ('model', 'base_url', 'reasoning_effort'):
                    k = f'{role}_{field}'
                    if row['config'][k] != c['config'][k]:
                        raise ValueError(f'{k} mismatch at {key}')
            models.update(a['returned_model'] for a in row['api_calls'])
        if len(models) != 1:
            raise ValueError(f'Model mismatch at {key}')
        yield dict(id=key, reused=n, historical=base['score'], control=c['score'],
                   memory=m['score'], review=r['score'], combined=both['score'],
                   forced=int(forced), combined_forced=int(both is not m),
                   combined_calls=both['usage']['calls'] if both is not m else 0,
                   combined_tokens=(both['usage']['prompt_tokens']+both['usage']['completion_tokens']
                                    if both is not m else 0),
                   turns=c['question_turns'], memory_turns=m['question_turns'],
                   control_calls=c['usage']['calls'], review_calls=r['usage']['calls'] if forced else 0,
                   control_tokens=c['usage']['prompt_tokens']+c['usage']['completion_tokens'],
                   review_tokens=r['usage']['prompt_tokens']+r['usage']['completion_tokens'] if forced else 0)


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    for arg in ('baseline', 'control', 'memory', 'review', 'combined', 'output'):
        cli.add_argument(arg, type=Path)
    args = cli.parse_args()
    rows = list(compare(args.baseline, args.control, args.memory, args.review, args.combined))
    with args.output.open('w', encoding='utf-8-sig', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print(len(rows), {k: sum(r[k] for r in rows) for k in rows[0] if k != 'id'})
    for k in ('control', 'memory', 'review', 'combined'):
        print(k, 'perfect', sum(r[k] == 5 for r in rows), 'wins', sum(r[k] > r['control'] for r in rows),
              'losses', sum(r[k] < r['control'] for r in rows))
