"""Resume all Chinese and English puzzles with separate worker processes."""
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from summarize_baseline import summarize

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'data/results/live'
FILES = {
    'Chinese': OUT / 'baseline_deepseek_v4_flash_gpt56terra_20261210.json',
    'English': OUT / 'baseline_English_deepseek_v4_flash_gpt56terra_full.json',
}


def rows(language):
    path = FILES[language]
    return json.loads(path.read_text(encoding='utf-8')) if path.exists() else []


def publish(states, targets):
    combined = []
    by_language = {}
    for language in FILES:
        records = rows(language)
        combined.extend(records)
        by_language[language] = {
            'target': len(targets[language]), 'state': states[language]['state'],
            **summarize(records),
        }
    report = {'target': sum(map(len, targets.values())),
              'by_language': by_language, **summarize(combined)}
    path = OUT / 'baseline_full_326_summary.json'
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    temporary.replace(path)
    return report


def launch(language, target, state):
    log = open(OUT / f'baseline_full_{language}.log', 'ab', buffering=0)
    command = [sys.executable, '-u', '-m', 'src.game', '--player', 'gpt35',
               '--host', 'gpt4', '--language', language, '--max_turns', '20',
               '--number_control', str(len(target)), '--clues_mode', 'zero',
               '--output', str(FILES[language])]
    print(f'Start {language}: {len(rows(language))}/{len(target)} saved', flush=True)
    state.update(process=subprocess.Popen(command, cwd=ROOT, stdout=log,
                  stderr=subprocess.STDOUT), log=log, state='running',
                  started_count=len(rows(language)))


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    targets = {}
    states = {}
    for language in FILES:
        dataset = json.loads((ROOT / 'data' / f'{language.lower()}.json').read_text(encoding='utf-8'))
        targets[language] = {item['id'] for item in dataset}
        states[language] = {'state': 'pending', 'failures': 0, 'retry_at': 0}
    while True:
        for language, state in states.items():
            saved = rows(language)
            ids = {row['id'] for row in saved}
            if len(ids) != len(saved) or not ids <= targets[language]:
                raise ValueError(f'{language}: duplicate or unexpected IDs in saved results')
            if state['state'] == 'running':
                code = state['process'].poll()
                if code is None:
                    continue
                state['log'].close()
                if ids == targets[language]:
                    state['state'] = 'complete'
                    print(f'Complete {language}: {len(saved)} records', flush=True)
                    continue
                state['failures'] = 1 if len(saved) > state['started_count'] else state['failures'] + 1
                state['state'] = 'failed' if state['failures'] >= 3 else 'pending'
                state['retry_at'] = time.monotonic() + 30 * state['failures']
                print(f'{language} exited {code}; {len(saved)} saved; state={state["state"]}', flush=True)
            if state['state'] == 'pending' and time.monotonic() >= state['retry_at']:
                if ids == targets[language]:
                    state['state'] = 'complete'
                else:
                    launch(language, targets[language], state)
        report = publish(states, targets)
        if all(state['state'] in ('complete', 'failed') for state in states.values()):
            print(json.dumps(report, ensure_ascii=False, indent=2), flush=True)
            return 0 if all(state['state'] == 'complete' for state in states.values()) else 1
        time.sleep(15)


if __name__ == '__main__':
    os.environ['LATEVAL_TRACE'] = '1'
    raise SystemExit(main())
