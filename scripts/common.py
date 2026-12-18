"""Utilities shared by the retained50-puzzle runner and offline report."""
import copy
import hashlib
import json
import os
from pathlib import Path
from chat_api.compatible import REQUESTS, USAGE, load_env
from src.public_evidence import PublicEvidenceMemory
ROOT = Path(__file__).resolve().parents[1]
BASELINE = "data/baselines/coworker_deepseek_nothink_host_high_zh50_20261215.json"
SOURCE_HASH = "c9b02c53af43b5dcc3f56f4943b52b143bd5efe1dad545001b155de08c77e1f1"

def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))

def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()

def check_baseline(rows):
    if len(rows) != 50 or {r['id'] for r in rows} != set(range(50)):
        raise ValueError('Expected coworker baseline IDs 0-49 exactly once.')
    puzzles = {p['id']: p for p in read(ROOT / 'data/chinese.json')}
    for row in rows:
        cfg = row['config']
        for role, effort in [('player', 'none'), ('host', 'high')]:
            if (cfg.get(role + '_model'), cfg.get(role + '_base_url'), cfg.get(role + '_reasoning_effort')) != (
                    'deepseek-v4-flash', 'https://api.deepseek.com', effort):
                raise ValueError('Baseline provider/thinking mismatch.')
        if cfg['max_turns'] != 20 or cfg['offline'] or cfg['skip_eval'] or cfg['clues_mode'] != 'zero' or cfg['language'] != 'Chinese':
            raise ValueError('Baseline task configuration mismatch.')
        if any(row[key] != puzzles[row['id']][key] for key in ('question', 'answer', 'clue')):
            raise ValueError('Puzzle contents differ from canonical dataset.')
        if row['id'] != 20 and (not row.get('valid') or not row.get('final_answer', '').strip()):
            raise ValueError('Unexpected invalid historical result; do not silently exclude it.')

def runtime_environment():
    load_env()
    env = dict(os.environ, PYTHONUTF8='1')
    key = env.get('LATEVAL_GPT35_API_KEY') or env.get('OPENAI_API_KEY')
    if not key:
        raise ValueError('Configure the DeepSeek key locally first.')
    for alias, effort in [('GPT35', 'none'), ('GPT4', 'high')]:
        env.update({f'LATEVAL_{alias}_API_KEY': key,
                    f'LATEVAL_{alias}_MODEL': 'deepseek-v4-flash',
                    f'LATEVAL_{alias}_BASE_URL': 'https://api.deepseek.com',
                    f'LATEVAL_{alias}_REASONING_EFFORT': effort})
    env['LATEVAL_TIMEOUT'] = '180'
    env.update(LATEVAL_MAX_RETRIES='0', LATEVAL_GPT35_MAX_TOKENS='2048', LATEVAL_GPT4_MAX_TOKENS='4096',
               LATEVAL_GPT35_RESPONSE_FORMAT='text', LATEVAL_GPT4_RESPONSE_FORMAT='text')
    return env

def paired_value(original,treatment):
    # Identical final text has identical answer quality. Do not count stochastic
    # grader changes after one extra Yes as an algorithmic score improvement.
    same=original['final_answer']==treatment['final_answer']
    return {'baseline_score':original['score'],'raw_treatment_score':treatment['score'],
            'treatment_score':original['score'] if same else treatment['score'],
            'identical_answer_grade_shared':same,'baseline_valid':original['valid'],
            'treatment_valid':treatment['valid'],'baseline_questions':original['question_turns'],
            'treatment_questions':treatment['question_turns']}

def failed_row(item, error, before, offset):
    """Keep observable partial game without retrying a paid generation."""
    local = {}
    trace = error.__traceback__
    while trace:
        if trace.tb_frame.f_code.co_name == 'play' and trace.tb_frame.f_globals.get('__name__') == 'src.game':
            local = trace.tb_frame.f_locals
        trace = trace.tb_next
    row = {**item, 'valid': False, 'score': None, 'question_turns': local.get('question_turns', 0),
           'final_answer': local.get('final_answer', ''), 'success': False, 'offline': False,
           'technical_error': {'type': type(error).__name__, 'message': str(error)},
           'api_calls': copy.deepcopy(REQUESTS[offset:]),
           'usage': {k: USAGE[k] - before[k] for k in USAGE}}
    if 'player' in local:
        row['player_records'] = copy.deepcopy(local['player'].mess_list)
    if 'host' in local:
        row['host_records'] = copy.deepcopy(local['host'].mess_list)
    memory = local.get('memory')
    if memory:
        row.update(memory_state=memory.to_dict(), memory_sources=copy.deepcopy(memory.sources),
                   memory_requests=copy.deepcopy(memory.requests), memory_usage=copy.deepcopy(memory.usage),
                   memory_reads=copy.deepcopy(memory.reads), memory_writer_events=copy.deepcopy(memory.writer_events),
                   memory_answer_checks=copy.deepcopy(memory.answer_checks))
    return row

def audit(row, arm):
    assert 0 <= row['question_turns'] <= 20
    for n, receipt in enumerate(row['actual_player_transports'], 1):
        assert receipt['thinking'] == {'type': 'disabled'}
        assert receipt['temperature'] == .9 and receipt['top_p'] == .95
        expected = row['player_records'][:2 * n]
        assert receipt['messages'][:-1] == expected[:-1]
        actual_last = receipt['messages'][-1]['content']
        raw_last = expected[-1]['content']
        assert actual_last == raw_last or actual_last.startswith(raw_last + '\n\n<public_memory_note>\n')
        assert sum(m['role'] == 'system' for m in receipt['messages']) == 1
    assert not any('<public_memory_note>' in r['content'] for r in row.get('player_records', []))
    for call in row['api_calls']:
        assert call['requested_model'] == 'deepseek-v4-flash'
        assert call['base_url'] == 'https://api.deepseek.com'
        if call['purpose'] == 'memory_working_update':
            assert arm == 'working' and call['reasoning_effort'] == 'high' and call['max_tokens'] == 8192
            assert call['temperature'] == 0 and call['top_p'] == .7
        elif call['alias'] == 'gpt35':
            assert call['reasoning_effort'] == 'none' and call['max_tokens'] == 2048
            assert call['temperature'] == .9 and call['top_p'] == .95
        else:
            assert call['reasoning_effort'] == 'high' and call['max_tokens'] == 4096
            assert call['temperature'] == .3 and call['top_p'] == .7
    if arm == 'working':
        assert all(not c['action_changed'] for c in row.get('memory_answer_checks', []))
        assert all(6 <= r['turn'] < 20 for r in row.get('memory_reads', []))

def verify_public_memory(row):
    ledger = PublicEvidenceMemory(row['question'])
    snapshots = {0: ledger.state()}
    for question, response in zip(row['host_records'][3::2], row['host_records'][4::2]):
        if len(snapshots) > row['question_turns']:
            break
        if response['content'] == '{HOST_PROTOCOL_ERROR}':
            break
        ledger.observe(question['content'], response['content'])
        snapshots[ledger.turn] = ledger.state()
    assert ledger.sources == row['memory_sources']
    for category in ('confirmed_facts', 'excluded_hypotheses'):
        assert ledger.state()[category] == row['memory_state'][category]
    expected_keys = {'public_story', 'as_of_turn', 'public_sources', 'public_state',
                     'previous_hypotheses_as_of_turn', 'previous_unverified_hypotheses',
                     'previous_unresolved_gaps'}
    for request in row['memory_requests']:
        data, turn = request['input'], request['turn']
        assert turn in (6, 11, 16) and set(data) == expected_keys
        assert data['public_story'] == row['question'] and data['as_of_turn'] == turn
        assert data['public_sources'] == ledger.sources[1:turn + 1]
        assert data['public_state'] == snapshots[turn]
        known = {source['id'] for source in ledger.sources[:turn + 1]}
        for key in ('previous_unverified_hypotheses', 'previous_unresolved_gaps'):
            for note in data[key]:
                assert set(note['evidence']) <= known
                assert note['as_of_turn'] <= turn
    views = iter(row['memory_reads'])
    delivered = 0
    for transport in row['actual_player_transports']:
        content = transport['messages'][-1]['content']
        if '\n\n<public_memory_note>\n' not in content:
            continue
        view = next(views)
        packet_text = content.split('\n\n<public_memory_note>\n', 1)[1]
        assert packet_text.endswith('\n</public_memory_note>')
        note = packet_text[:-len('\n</public_memory_note>')]
        packet = json.loads(note.split('\n', 1)[1])
        assert packet == view['state'] and len(note) == view['characters'] <= 2400
        turn = packet['as_of_turn']
        assert packet['confirmed_facts'] == snapshots[turn]['confirmed_facts'][-2:]
        assert packet['excluded_hypotheses'] == snapshots[turn]['excluded_hypotheses'][-2:]
        assert packet['latest_public_feedback'] == ledger.sources[turn]
        assert packet['hypotheses_as_of_turn'] <= turn < 20
        known = {source['id'] for source in ledger.sources[:turn + 1]}
        for key, status in (('pending_hypotheses', 'unverified_mechanism'),
                            ('open_questions', 'unresolved_premise')):
            assert len(packet[key]) <= 2
            for note_row in packet[key]:
                assert note_row['status'] == status and set(note_row['evidence']) <= known
        delivered += 1
    assert next(views, None) is None
    return delivered
