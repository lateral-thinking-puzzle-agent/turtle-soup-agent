"""Frozen current working-memory50 against the coworker's immutable baseline50.

Reuse eligible complete memory games before paying for missing IDs.
No score-based retries or case replacements.
Resume skips saved games and retains every previous charge; ambiguous partial
attempts stop for inspection instead of silently repeating a paid generation.
"""
import argparse
import copy
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import random
import shutil
import sys
import time
from types import SimpleNamespace
from unittest.mock import patch
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from chat_api.budget_guard import BudgetStop, DeepSeekBudgetGuard
from chat_api.compatible import REQUESTS, USAGE
from scripts.common import digest, read
from scripts.common import paired_value
from scripts.common import BASELINE, SOURCE_HASH, check_baseline, runtime_environment
from scripts.common import audit, failed_row
from scripts.working_checkpoint import ExactPublicCheckpoint
from src.frozen_results import verify_hashes
from src.game import play
from src.memory_working_mechanism import WORKING_PROMPT

DIRECTORY = ROOT / 'data/results/live/working_mechanism_full50_r1'
SEED = 2026121803


def archive(manifest):
    return DIRECTORY / manifest.get('source_snapshot_directory', 'source_snapshot')


def now():
    return datetime.now(timezone.utc).isoformat()


def save(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix('.tmp')
    for attempt in range(6):
        try:
            temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
            temporary.replace(path)
            return
        except PermissionError:
            if attempt == 5:
                raise
            time.sleep(.05 * 2 ** attempt)


def freeze(budget_cny=9.0):
    path = DIRECTORY / 'manifest.json'
    if path.exists():
        manifest = read(path)
        verify_hashes(ROOT, manifest['hashes'], archive(manifest), complete=manifest['status'] == 'complete')
        return manifest
    assert digest(ROOT / BASELINE) == SOURCE_HASH, 'Historical baseline must stay unchanged'
    check_baseline(read(ROOT / BASELINE))
    ids = list(range(50))
    random.Random(SEED).shuffle(ids)
    files = {*(p.relative_to(ROOT).as_posix() for name in ('src', 'chat_api', 'scripts', 'tests')
               for p in (ROOT / name).glob('*.py')),
             BASELINE, 'data/chinese.json', 'data/prompt_template/Chinese.json'}
    manifest = {'status': 'frozen', 'created_utc': now(), 'ids': ids, 'expected_ids': list(range(50)),
                'seed': SEED, 'repetitions': 1, 'new_paid_games': 50, 'new_paid_baseline_games': 0,
                'baseline': BASELINE, 'baseline_sha256': SOURCE_HASH,
                'baseline_source_commit': '7a7163720972318a3098533aecc0fa7135af0fd5',
                'baseline_known_protocol_anomalies': [20],
                'model_requested': 'deepseek-v4-flash', 'max_questions': 20,
                'player': {'thinking': 'none', 'max_tokens': 2048, 'temperature': .9, 'top_p': .95},
                'host': {'thinking': 'high', 'max_tokens': 4096, 'temperature': .3, 'top_p': .7},
                'memory_writer': {'thinking': 'high', 'max_tokens': 8192, 'temperature': 0, 'top_p': .7, 'rounds': [6, 11, 16]},
                'new_budget_cny': budget_cny, 'balance_reserve_cny': .05,
                'policy': 'User clarified: REUSE coworker baseline50; only50 current memory games, no fresh baseline calls. All IDs0..49 exactly once, shuffled before calls. Current working memory unchanged; common Player action parser includes post-cold10 fix. Frozen sources, no tuning/rerolls/regrades/case replacement. Full story cold start, no saved prefixes. Main Host grade0..5, invalid new games contribute0 to fixed50 denominator. Identical nonempty final answers share historical control grade, raw new grades retained. All50 retained including historical ID20 premature grade; report predeclared sensitivity excluding20 separately. No score decline offset by fewer questions. Historical comparison with possible service/model and runtime differences, no claim of randomized contemporaneous causality or unseen holdout. Old baseline includes auxiliary evaluations; new memory skips those, so their total Token usage is not directly comparable. Every completion balance-checked and reserve<1 CNY, no overdraft/topup, uncertain transport stops. Resume only known saved game boundaries, costs retained; no replay of ambiguous incomplete attempt. Default remains none.',
                'hashes': {name: digest(ROOT / name) for name in sorted(files)}}
    for name in files:
        target = DIRECTORY / 'source_snapshot' / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / name, target)
    save(path, manifest)
    return manifest


def restore_guard(key, path):
    """Retain reservations, original balance floor and limit across invocations."""
    data = read(path)
    if any(e['status'] in ('reserved', 'uncertain_failure_reserved_and_stopped') or e.get('upper_bound_exceeded')
           for e in data['events']):
        raise BudgetStop('Uncertain prior paid request; inspect before any new completion')
    guard = DeepSeekBudgetGuard.__new__(DeepSeekBudgetGuard)
    guard.key, guard.path = key, Path(path)
    guard.transport = urllib.request.urlopen
    guard.max_output_tokens = data['max_output_tokens']
    guard.limit, guard.reserve = data['limit_cny'], .05
    guard.start_balance, guard.floor = data['starting_balance_cny'], data['balance_floor_cny']
    guard.spent_upper, guard.events = data['peak_estimated_upper_spent_cny'], data['events']
    guard.blocked = False
    balance = guard.balance()
    if balance <= guard.floor + guard.reserve or guard.spent_upper >= guard.limit:
        raise BudgetStop('Original budget/prepaid reserve still exhausted; no completion started')
    guard.events.append({'status': 'resumed_at_saved_game_boundary', 'balance_cny': balance, 'utc': now()})
    guard.save()
    return guard


def make_pair(control, treatment):
    value = paired_value(control, treatment)
    if not control['valid'] or not treatment['valid'] or not control['final_answer']:
        value['treatment_score'] = treatment['score']
        value['identical_answer_grade_shared'] = False
    value.update(id=treatment['id'], memory_reads=len(treatment.get('memory_reads', [])),
                 memory_calls=treatment.get('memory_usage', {}).get('calls', 0),
                 invalid_writer_updates=sum(e['status'] != 'accepted' for e in treatment.get('memory_writer_events', [])),
                 technical_error=treatment.get('technical_error'))
    return value


def metrics(pairs, denominator=50):
    baseline = sum((p['baseline_score'] or 0) for p in pairs) / denominator
    memory = sum((p['treatment_score'] or 0) for p in pairs) / denominator
    bq = sum(p['baseline_questions'] for p in pairs) / denominator
    mq = sum(p['treatment_questions'] for p in pairs) / denominator
    all_valid = len(pairs) == denominator and all(p['baseline_valid'] and p['treatment_valid'] for p in pairs)
    return {'planned_cases': denominator, 'completed_cases': len(pairs), 'all_valid': all_valid,
            'baseline_mean_score': baseline, 'memory_mean_score': memory, 'score_delta': memory - baseline,
            'baseline_mean_questions': bq, 'memory_mean_questions': mq,
            'baseline_valid': sum(p['baseline_valid'] for p in pairs), 'memory_valid': sum(p['treatment_valid'] for p in pairs),
            'improved': sum((p['treatment_score'] or 0) > (p['baseline_score'] or 0) for p in pairs),
            'tied': sum((p['treatment_score'] or 0) == (p['baseline_score'] or 0) for p in pairs),
            'declined': sum((p['treatment_score'] or 0) < (p['baseline_score'] or 0) for p in pairs),
            'recorded_score_objective_met': all_valid and memory > baseline,
            'recorded_equal_or_higher_score_fewer_questions': all_valid and memory >= baseline and mq < bq,
            'scope': 'Historical baseline comparison; incomplete scores use fixed planned denominator. Descriptive, not proof of stable/causal gain.'}


def summary(manifest, pairs, guard):
    # Include reused results even before their position in the shuffled run
    # order, so the saved-completion count never drops while filling gaps.
    available = {p['id']: p for p in pairs}
    controls = None
    for identifier in manifest['ids']:
        target = DIRECTORY / 'working' / ('id_' + str(identifier) + '.json')
        if identifier not in available and target.exists():
            if controls is None:
                controls = {p['id']: p for p in read(ROOT / BASELINE)}
            available[identifier] = make_pair(controls[identifier], read(target)[0])
    pairs = [available[identifier] for identifier in manifest['ids'] if identifier in available]
    paid = [e for e in guard.events if e['status'] == 'returned']
    data = {'status': manifest['status'], 'updated_utc': now(), 'assessment': metrics(pairs), 'pairs': pairs,
            'baseline_reference': manifest['baseline'], 'new_paid_baseline_games': 0,
            'reused_complete_games': len(manifest.get('reuse_sources', [])),
            'planned_new_unique_memory_games': 50 - len(manifest.get('reuse_sources', [])),
            'extra_repeats_retained': len(list((DIRECTORY / 'additional_repeats').glob('*.json'))),
            'new_paid_calls': len(paid),
            'new_paid_tokens': sum(e['usage']['prompt_tokens'] + e['usage']['completion_tokens'] for e in paid),
            'new_fee_upper_cny': guard.spent_upper, 'budget_limit_cny': guard.limit,
            'last_balance_event': next((e for e in reversed(guard.events) if e['status'] == 'final_balance'), None),
            'default_changed': False, 'historical_protocol_anomalies': [20]}
    save(DIRECTORY / 'pairs.json', pairs)
    save(DIRECTORY / 'summary.json', data)
    return data


def main():
    global DIRECTORY
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-dir', type=Path, help='???????????????')
    parser.add_argument('--budget-cny', type=float, default=9.0, help='?????????')
    parser.add_argument('--freeze-only', action='store_true')
    parser.add_argument('--resume', action='store_true')
    parser.add_argument('--report-only', action='store_true')
    args = parser.parse_args()
    if args.output_dir is not None:
        DIRECTORY = args.output_dir.resolve()
        if not DIRECTORY.is_relative_to(ROOT):
            raise ValueError('??????????')
    if args.budget_cny <= 0:
        parser.error('--budget-cny????0')
    manifest = freeze(args.budget_cny)
    if args.report_only:
        print(json.dumps(read(DIRECTORY / 'summary.json')['assessment'], ensure_ascii=False, indent=2))
        return
    if args.freeze_only:
        print('Frozen FULL50 memory only; historical baseline reused:', manifest['ids'])
        return
    if manifest['status'] == 'complete':
        raise ValueError('Complete batch is immutable; use --report-only, no paid reruns')
    budget_path = DIRECTORY / 'budget.json'
    if budget_path.exists() and not args.resume:
        raise ValueError('Existing paid progress requires --resume, never reset budget')
    if (DIRECTORY / 'active_attempt.json').exists():
        attempt = read(DIRECTORY / 'active_attempt.json')
        if not (DIRECTORY / 'working' / ('id_' + str(attempt['id']) + '.json')).exists():
            raise ValueError('Unrecorded partial game; inspect paid journal before continuing, do not replay')
    lock = DIRECTORY / 'run.lock'
    descriptor = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    os.write(descriptor, str(os.getpid()).encode())
    os.close(descriptor)
    guard, pairs = None, []
    try:
        env = runtime_environment()
        env.update(LATEVAL_MAX_RETRIES='0', LATEVAL_TRACE='0', LATEVAL_GPT35_RESPONSE_FORMAT='text',
                   LATEVAL_GPT4_RESPONSE_FORMAT='text', LATEVAL_GPT35_MAX_TOKENS='2048', LATEVAL_GPT4_MAX_TOKENS='4096')
        os.environ.update(env)
        guard = (restore_guard(env['LATEVAL_GPT35_API_KEY'], budget_path) if budget_path.exists() else
                 DeepSeekBudgetGuard(env['LATEVAL_GPT35_API_KEY'], budget_path, limit_cny=manifest['new_budget_cny'], max_output_tokens=8192))
        controls = {p['id']: p for p in read(ROOT / BASELINE)}
        puzzles = {p['id']: p for p in read(ROOT / 'data/chinese.json')}
        template = read(ROOT / 'data/prompt_template/Chinese.json')
        actual, active = [], {}
        checkpoint = None

        def transport(request, *a, **kw):
            body = json.loads(request.data)
            if body['max_tokens'] > 4096 and (body['max_tokens'] != 8192 or body['messages'][0]['content'] != WORKING_PROMPT):
                raise BudgetStop('8192 allowed only for public memory writer')
            if checkpoint is not None:
                cached = checkpoint.response(request)
                if cached is not None:
                    if body['messages'][0] == {'role': 'system', 'content': 'You are a player.'}:
                        value = json.loads(cached.getvalue())
                        actual.append({'messages': copy.deepcopy(body['messages']), 'thinking': body.get('thinking'),
                                       'temperature': body['temperature'], 'top_p': body['top_p'], 'status': 'returned',
                                       'raw_output': value['choices'][0]['message'].get('content')})
                    return cached
            upper = ((len(request.data) + 512 * len(body['messages']) + 4096) * guard.INPUT_CNY_PER_M
                     + body['max_tokens'] * guard.OUTPUT_CNY_PER_M) / 1e6 * 1.1
            if upper >= 1:
                raise BudgetStop('Single paid reserve>=1 CNY')
            number = len(guard.events)
            journal = DIRECTORY / 'transport_journal' / ('id_' + str(active['id'])) / (str(number) + '.json')
            receipt = None
            if body['messages'][0] == {'role': 'system', 'content': 'You are a player.'}:
                receipt = {'messages': copy.deepcopy(body['messages']), 'thinking': body.get('thinking'),
                           'temperature': body['temperature'], 'top_p': body['top_p'], 'status': 'attempted'}
                actual.append(receipt)
            # No Authorization header or reasoning_content is written to disk.
            save(journal, {'status': 'before_transport', 'request': body, 'utc': now()})
            response = guard(request, *a, **kw)
            payload = json.loads(response.getvalue())
            retained = copy.deepcopy(payload)
            for choice in retained.get('choices', []):
                choice.get('message', {}).pop('reasoning_content', None)
            save(journal, {'status': 'returned', 'request': body, 'response': retained, 'utc': now()})
            if receipt is not None:
                receipt.update(status='returned', raw_output=payload['choices'][0]['message'].get('content'))
            return response

        manifest.update(status='running', last_started_utc=now())
        save(DIRECTORY / 'manifest.json', manifest)
        with patch('urllib.request.urlopen', transport):
            for position, identifier in enumerate(manifest['ids'], 1):
                if (DIRECTORY / 'pause_after_game.flag').exists():
                    raise RuntimeError('Paused at saved game boundary by control flag')
                target = DIRECTORY / 'working' / ('id_' + str(identifier) + '.json')
                prior = None
                if target.exists():
                    row = read(target)[0]
                    if args.resume and row.get('technical_error') == {'type': 'BudgetStop', 'message': 'Balance check failed; paid requests stopped'}:
                        prior = copy.deepcopy(row)
                        paths = list((DIRECTORY / 'transport_journal' / ('id_' + str(identifier))).glob('*.json'))
                        checkpoint = ExactPublicCheckpoint(prior, paths)
                        saved_prior = DIRECTORY / 'interruptions' / ('id_' + str(identifier) + '_pre_balance_resume.json')
                        if not saved_prior.exists():
                            save(saved_prior, [prior])
                    else:
                        pairs.append(make_pair(controls[identifier], row))
                        continue
                verify_hashes(ROOT, manifest['hashes'], archive(manifest))
                actual.clear()
                active['id'] = identifier
                save(DIRECTORY / 'active_attempt.json', {'id': identifier, 'position': position, 'utc': now()})
                before, offset, event_offset = dict(USAGE), len(REQUESTS), len(guard.events)
                config = SimpleNamespace(player='gpt35', host='gpt4', language='Chinese', offline=False,
                                         memory_mode='mechanism_working', max_turns=20, clues_mode='zero', skip_eval=True)
                print('Starting FULL50', position, '/50 id', identifier, 'missing memory result; baseline reused', flush=True)
                started, fatal = time.monotonic(), None
                try:
                    row = play(puzzles[identifier], template, config)
                except Exception as exc:
                    row = failed_row(puzzles[identifier], exc, before, offset)
                    if guard.blocked or isinstance(exc, BudgetStop) or not isinstance(exc, (ValueError, RuntimeError)):
                        fatal = exc
                row.update(actual_player_transports=copy.deepcopy(actual), arm='working', config=vars(config),
                           result_origin='new_generation_this_batch',
                           episode_seconds=time.monotonic() - started, recorded_utc=now())
                returned = [e for e in guard.events[event_offset:] if e['status'] == 'returned']
                row['paid_returned_usage'] = {'calls': len(returned),
                                             'prompt_tokens': sum(e['usage']['prompt_tokens'] for e in returned),
                                             'completion_tokens': sum(e['usage']['completion_tokens'] for e in returned)}
                if prior is not None:
                    for key in row['paid_returned_usage']:
                        row['paid_returned_usage'][key] += prior['paid_returned_usage'][key]
                    row['api_calls'][:len(prior['api_calls'])] = copy.deepcopy(prior['api_calls'])
                    for i, old_request in enumerate(prior.get('memory_requests', [])):
                        if old_request.get('api_calls'):
                            assert row['memory_requests'][i]['input'] == old_request['input']
                            row['memory_requests'][i] = copy.deepcopy(old_request)
                    row['episode_seconds'] += prior['episode_seconds']
                    row['checkpoint_resume'] = {'cached_paid_requests': checkpoint.position, 'first_live_request_matched': checkpoint.live_started,
                                                'new_paid_requests': len(returned), 'prefix_paid_retries': 0,
                                                'interruption_record': saved_prior.relative_to(DIRECTORY).as_posix()}
                    checkpoint = None
                save(target, [row])
                audit(row, 'working')
                pair = make_pair(controls[identifier], row)
                pairs.append(pair)
                save(DIRECTORY / 'active_attempt.json', {'id': identifier, 'position': position, 'status': 'saved', 'utc': now()})
                summary(manifest, pairs, guard)
                print('FULL50', position, '/50 id', identifier, pair['baseline_score'], '->', pair['treatment_score'],
                      'questions', pair['baseline_questions'], '->', pair['treatment_questions'], 'valid', row['valid'], flush=True)
                if fatal:
                    raise fatal
        verify_hashes(ROOT, manifest['hashes'], archive(manifest))
        assert len(pairs) == 50 and {p['id'] for p in pairs} == set(range(50))
        manifest.update(status='complete', completed_utc=now())
    except Exception as exc:
        manifest.update(status='stopped', error_type=type(exc).__name__, stopped_utc=now())
        raise
    finally:
        save(DIRECTORY / 'manifest.json', manifest)
        if guard is not None:
            try:
                print('Prepaid CNY:', guard.finish(), flush=True)
            except Exception as exc:
                save(DIRECTORY / 'balance_error.json', {'type': type(exc).__name__})
            data = summary(manifest, pairs, guard)
            print(json.dumps({k: v for k, v in data.items() if k != 'pairs'}, ensure_ascii=False, indent=2), flush=True)
        lock.unlink(missing_ok=True)


if __name__ == '__main__':
    main()
