"""Replay only forced answers from matched controls or memory runs. Early answers remain unchanged."""
import argparse
import hashlib
import json
import os
from pathlib import Path
from types import SimpleNamespace

from chat_api.compatible import load_env
from scripts.replay_correction import prefix
from src.game import ROOT, load_file, needs_review, play


def replay(source, output, offline=False):
    raw = source.read_bytes()
    row, = json.loads(raw)
    cfg = row['config']
    n = cfg['max_turns']
    memory = cfg.get('memory_mode') == 'on_streak'
    if (not (cfg.get('replay_control') or memory) or cfg['offline'] or not row['valid']
            or not row['final_answer'] or cfg['language'] != 'Chinese' or cfg['clues_mode'] != 'zero'):
        raise ValueError('Expected valid Chinese zero-clue control or memory results')
    if row['question_turns'] < n:
        return
    if not offline:
        load_env()
        for role in ('player', 'host'):
            for field in ('model', 'base_url', 'reasoning_effort'):
                key = f"LATEVAL_{cfg[role].upper()}_{field.upper()}"
                if os.getenv(key) != cfg[f'{role}_{field}']:
                    raise ValueError(f'Mismatched {key}')
    config = dict(cfg, replay_control=False, skip_eval=True, review_final='v1', final_effort='high',
                  offline=offline, control_sha256=hashlib.sha256(raw).hexdigest())
    if output.exists():
        old, = load_file(output)
        if old['config'] != config:
            raise ValueError('Different experiment at output path')
        return
    template = load_file(ROOT / 'data/prompt_template/Chinese.json')
    item = next(p for p in load_file(ROOT / 'data/chinese.json') if p['id'] == row['id'])
    # The last user message includes the forced-answer instruction. Rebuild it
    # from the host reply, never importing the control answer or grade.
    fork = prefix(row, item, template, n)
    if not needs_review(fork['host']):
        raise ValueError('Missing eligible streak')
    # The public prefix already contains all moves influenced by the writer.
    # At the question limit working memory emits no memo. Never run it again.
    args = SimpleNamespace(**config)
    args.memory_mode = 'none'
    result = play(item, template, args, fork=fork)
    result['config'] = config
    output.parent.mkdir(parents=True, exist_ok=True)
    tmp = output.with_suffix('.tmp')
    tmp.write_text(json.dumps([result], ensure_ascii=False, indent=2), encoding='utf8')
    tmp.replace(output)
    print(row['id'], row['score'], result['score'], result['valid'])


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--offline', action='store_true')
    args = parser.parse_args()
    replay(args.source, args.output, args.offline)
