"""LatEval baseline and the working-memory variant evaluated on50 Chinese puzzles."""
import argparse
import json
import os
from pathlib import Path
import re
from chat_api.compatible import REQUESTS, USAGE, load_env, reasoning_options
from src.host import Host
from src.player import Player
from src.memory_working_mechanism import MEMORY_VERSION, WorkingMechanismMemory
ROOT = Path(__file__).resolve().parents[1]

def load_file(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))

def player_is_final_answer(text):
    """Prefer explicit action lines over quoted format examples in a preamble.

    Classification only: keep the original output and common routing for both
    baseline and memory. Preserve legacy free-form answer recognition when no
    explicit question/answer action line is present.
    """
    actions = list(re.finditer(
        r'^[ \t]*(?:```[ \t]*)?(?:\*\*)?(?P<kind>问题[ \t]*\d*|Question[ \t]*\d*|答案|Answer)[ \t]*[:：]',
        text, re.I | re.M))
    if actions:
        return actions[-1].group('kind').casefold() in ('答案', 'answer')
    return bool(re.search(r'(?:Answer|答案)\s*[:：]', text, re.I))

def parse_score(text):
    match = re.search(r'(?:Score|分数)\s*[:：]\s*([0-5])(?:\.0)?(?![\d.])', text, re.I)
    return float(match[1]) if match else None

def fill(template, **values):
    for key, value in values.items():
        template = template.replace('{' + key + '}', value)
    return template

def offline_api(role, language):
    """Scripted plumbing fixture: no reasoning, no real benchmark scores."""
    calls = 0
    def respond(history, **kwargs):
        nonlocal calls
        calls += 1
        chinese = language == 'Chinese'
        if role == 'player':
            if calls == 1:
                return '问题1：这与意外事故有关吗？' if chinese else 'Question 1: Was it an accident?'
            return '答案：这是一起意外。' if chinese else 'Answer: It was an accident.'
        if calls == 1:
            return '好的' if chinese else 'Ready'
        if history[-1]['content'].startswith(('答案', 'Answer')):
            return '分数：0 理由：离线占位答案' if chinese else 'Score: 0 Reason: Offline fixture'
        return '回答1：是' if chinese else 'Response 1: Yes'
    return respond

def positive(value):
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError('必须是正整数')
    return number

def select_puzzles(puzzles, identifiers=None, limit=50):
    if identifiers is None:
        return puzzles[:limit]
    if len(set(identifiers)) != len(identifiers):
        raise ValueError('--puzzle-ids 不允许重复 ID。')
    by_id = {item['id']: item for item in puzzles}
    missing = [identifier for identifier in identifiers if identifier not in by_id]
    if missing:
        raise ValueError(f'题库中不存在这些 ID：{missing}')
    return [by_id[identifier] for identifier in identifiers]


def play(item, template, args):
    before, request_offset = dict(USAGE), len(REQUESTS)
    host, player = Host(args.host), Player(args.player)
    if args.offline:
        host.host_api = offline_api('host', args.language)
        player.api_func = offline_api('player', args.language)
    host_get = host.query_host(fill(template['prompt_host'], question=item['question'], answer=item['answer']))
    host.mess_list[-1]['content'] = template['host_replace']
    if args.clues_mode != 'zero':
        raise ValueError('The evaluated version uses zero clues only')
    player_now = fill(template['prompt_player'], question=item['question'])
    mode = getattr(args, 'memory_mode', 'none')
    if mode not in ('none', 'mechanism_working'):
        raise ValueError('Only none and mechanism_working are retained')
    memory = None
    if mode == 'mechanism_working':
        memory = WorkingMechanismMemory(None if args.offline else host.host_api, item['question'], [], args.language)
        memory.budget = args.max_turns
        memory.initialize()
        player.strict_json = memory.strict_json
        player.memory_delivery = memory.delivery
    score, question_turns, invalid, final_answer = None, 0, False, ''
    for _ in range(args.max_turns):
        player_get = player.query_player(player_now, memory.render() if memory else None)
        if player_get in ('{INVALID}', '{REPEAT}'):
            invalid = player_get == '{INVALID}'
            break
        is_answer = player_is_final_answer(player_get)
        if is_answer and memory and not args.offline:
            player_get = memory.ground_answer(player_get)
            player.mess_list[-1]['content'] = player_get
        question_turns += int(not is_answer)
        host_get = host.query_host(player_get) if is_answer else host.query_binary(player_get)
        if host_get == '{HOST_PROTOCOL_ERROR}':
            invalid = True
            break
        score = parse_score(host_get)
        if is_answer:
            final_answer = player_get
        if score is not None or is_answer:
            break
        if memory:
            memory.observe(player_get, host_get)
        player_now = host_get
    if score is None and not invalid and not final_answer:
        final_answer = player.query_player(fill(template['prompt_tail_player'], Get=host_get), memory.render() if memory else None)
        if final_answer in ('{INVALID}', '{REPEAT}'):
            invalid = True
        else:
            if memory and not args.offline:
                final_answer = memory.ground_answer(final_answer)
                player.mess_list[-1]['content'] = final_answer
            host_get = host.query_host(final_answer)
            score = parse_score(host_get)
    result = dict(item)
    result.update(valid=not invalid and score is not None, score=score, question_turns=question_turns,
                  final_answer=final_answer, offline=args.offline, success=(score == 5) if not args.offline else None)
    result.update(host_records=host.mess_list, player_records=player.mess_list,
                  host_protocol_events=host.protocol_events, api_calls=REQUESTS[request_offset:],
                  usage={key: USAGE[key] - before[key] for key in USAGE})
    if memory:
        result.update(memory_state=memory.to_dict(), memory_trace=memory.trace, memory_sources=memory.sources,
                      memory_version=MEMORY_VERSION, memory_usage=memory.usage,
                      memory_answer_checks=memory.answer_checks,
                      memory_answer_valid=(all(c['error'] is None for c in memory.answer_checks) if memory.answer_checks else None),
                      memory_valid=all(row['status'] == 'updated' for row in memory.trace),
                      memory_requests=memory.requests, memory_reads=memory.reads,
                      memory_writer_events=memory.writer_events, memory_deliveries=getattr(player, 'memory_deliveries', []),
                      memory_writer_valid=all(e['status'] == 'accepted' for e in memory.writer_events),
                      memory_dialogue_usage={key: result['usage'][key] - memory.usage[key] for key in memory.usage})
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--player', choices=['gpt35', 'gpt4'], default='gpt35')
    parser.add_argument('--host', choices=['gpt35', 'gpt4'], default='gpt4')
    parser.add_argument('--language', type=str.capitalize, choices=['Chinese'], default='Chinese')
    parser.add_argument('--max_turns', type=positive, default=20)
    parser.add_argument('--number_control', type=positive, default=50)
    parser.add_argument('--puzzle-ids', type=int, nargs='+')
    parser.add_argument('--clues_mode', choices=['zero'], default='zero')
    parser.add_argument('--offline', action='store_true', help='离线验证流程，不调用API')
    parser.add_argument('--skip-eval', action='store_true', default=True, help='兼容参数：本版本仅运行主Host评分')
    parser.add_argument('--memory-mode', choices=['none', 'mechanism_working'], default='none')
    parser.add_argument('--output', type=Path)
    args = parser.parse_args(argv)
    if args.max_turns > 20:
        parser.error('最多20问')
    if args.memory_mode == 'mechanism_working' and args.clues_mode != 'zero':
        parser.error('mechanism_working仅支持zero线索')
    load_env()
    if not args.offline:
        from scripts.common import runtime_environment
        os.environ.update(runtime_environment())
    puzzles = select_puzzles(load_file(ROOT / 'data' / (args.language.lower() + '.json')), args.puzzle_ids, args.number_control)
    template = load_file(ROOT / 'data/prompt_template' / (args.language + '.json'))
    config = {key: value for key, value in vars(args).items() if key != 'output'}
    for role in ('player', 'host'):
        alias = getattr(args, role).upper()
        config[role + '_model'] = os.environ.get('LATEVAL_' + alias + '_MODEL', '')
        config[role + '_reasoning_effort'] = os.environ.get('LATEVAL_' + alias + '_REASONING_EFFORT', '')
    output = args.output or ROOT / 'data/results' / ('offline' if args.offline else 'live') / (args.language + '_' + args.memory_mode + '.json')
    output.parent.mkdir(parents=True, exist_ok=True)
    results = load_file(output) if output.exists() else []
    if any(row.get('config') != config for row in results):
        raise ValueError('输出配置不同；请使用新的--output路径')
    done = {row['id'] for row in results}
    for item in puzzles:
        if item['id'] in done:
            continue
        row = play(item, template, args)
        row['config'] = config
        results.append(row)
        temporary = output.with_suffix(output.suffix + '.tmp')
        temporary.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding='utf-8')
        temporary.replace(output)
        print('id=' + str(row['id']) + ' score=' + str(row['score']) + ' questions=' + str(row['question_turns']))
    print(('OFFLINE fixture: ' if args.offline else 'Completed: ') + str(output))


if __name__ == '__main__':
    main()
