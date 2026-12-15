"""Runnable LatEval baseline preserving upstream prompts and interaction order."""
import argparse
import json
import os
import re
from pathlib import Path
from chat_api.compatible import USAGE, load_env
from src.host import Host
from src import question_selection as selection
from src import question_selection_v2 as v2
from src import question_selection_v3 as v3
from src.player import Player
from src.evaluate import Eval

ROOT = Path(__file__).resolve().parents[1]


def load_file(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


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
            if history[0]['content'] == v3.PROMPT:
                if calls > 1:
                    return json.dumps(dict(answer='意外' if chinese else 'Accident', gap=''))
                return json.dumps(dict(hypotheses=['A', 'B', 'C'], candidates=[
                    dict(type='premise', question='这是意外吗？' if chinese else 'Was it an accident?', pred='YNN'),
                    dict(type='cause', question='天气有关吗？' if chinese else 'Was weather relevant?', pred='NNN'),
                    dict(type='alternative', question='有人迟到吗？' if chinese else 'Was someone late?', pred='UUU')], answer='', gap=''))
            if history[0]['content'] == v2.PROMPT:
                if calls > 1:
                    return json.dumps(dict(action='answer', answer='意外' if chinese else 'Accident',
                                           core=True, causal=True, consistent=True))
                return json.dumps(dict(action='ask', hypotheses=['A', 'B'], candidates=[
                    dict(question='天气有关吗？' if chinese else 'Was weather relevant?',
                         pred='NN', C=0.3, R=0.3, P=0, type='best', fact=['weather', 'affects', 'event']),
                    dict(question='这是意外吗？' if chinese else 'Was it an accident?',
                         pred='YN', C=1, R=1, P=0.7, type='premise', fact=['event', 'is', 'accident'])]))
            if history[0]['content'] == selection.PROMPT:
                if calls > 1:
                    return json.dumps(dict(action='answer', answer='意外' if chinese else 'Accident'))
                return json.dumps(dict(action='ask', hypotheses=['A', 'B'], candidates=[
                    dict(question='天气有关吗？' if chinese else 'Was weather relevant?',
                         predictions=['no', 'no'], relevance=0.5),
                    dict(question='这是意外吗？' if chinese else 'Was it an accident?',
                         predictions=['yes', 'no'], relevance=1)]))
            if calls == 1:
                return '问题1：这与意外事故有关吗？' if chinese else 'Question 1: Was it an accident?'
            return '答案：这是一起意外。' if chinese else 'Answer: It was an accident.'
        if calls == 1:
            return '好的' if chinese else 'Ready'
        if history[-1]['content'].startswith(('答案', 'Answer')):
            return '分数：0 理由：离线占位答案' if chinese else 'Score: 0 Reason: Offline fixture'
        return '回答1：是' if chinese else 'Response 1: Yes'
    return respond


def play(item, template, args):
    before = dict(USAGE)
    host, player = Host(args.host), Player(args.player)
    if args.offline:
        host.host_api = offline_api('host', args.language)
        player.api_func = offline_api('player', args.language)
    host_get = host.query_host(fill(template['prompt_host'], question=item['question'], answer=item['answer']))
    host.mess_list[-1]['content'] = template['host_replace']
    clues = item['clue'].splitlines()
    used_clues = clues if args.clues_mode == 'all' else clues[:len(clues)//2]
    player_now = fill(template['prompt_player' if args.clues_mode == 'zero' else 'prompt_player_clue'],
                      question=item['question'], clue='\n'.join(used_clues))
    if getattr(args, 'enable_selection', False):
        selector = {1: selection, 2: v2, 3: v3}[getattr(args, 'selection_version', 1)]
        options = dict(max_turns=args.max_turns) if selector in (v2, v3) else {}
        player.selector = selector.QuestionSelector(
            item['question'], [] if args.clues_mode == 'zero' else used_clues,
            args.language, args.num_candidates, **options)
    score, question_turns, invalid, final_answer = None, 0, False, ''
    for _ in range(args.max_turns):
        player_get = player.query_player(player_now)
        if player_get in ('{INVALID}', '{REPEAT}'):
            invalid = player_get == '{INVALID}'
            break
        is_answer = bool(re.search(r'(?:Answer|答案)\s*[:：]', player_get, re.I))
        question_turns += int(not is_answer)
        host_get = host.query_host(player_get)
        if player.selector:
            player.selector.trace[-1]['host_response'] = host_get
        score = parse_score(host_get)
        if is_answer:
            final_answer = player_get
        if score is not None or is_answer:
            break
        player_now = host_get
    if score is None and not invalid and not final_answer:
        tail = fill(template['prompt_tail_player'], Get=host_get)
        if isinstance(player.selector, v2.QuestionSelector):
            tail += '\n' + player.selector.final_instruction()
        final_answer = player.query_player(tail, force_answer=True)
        if final_answer in ('{INVALID}', '{REPEAT}'):
            invalid = True
        else:
            host_get = host.query_host(final_answer)
            score = parse_score(host_get)
    result = dict(item)
    if player.selector:
        result['selection_trace'] = player.selector.trace
    result.update(valid=not invalid and score is not None, score=score,
                  question_turns=question_turns, final_answer=final_answer,
                  offline=args.offline, success=(score == 5) if not args.offline else None)
    if result['valid'] and args.clues_mode == 'zero' and not args.skip_eval and not args.offline:
        Eval(args.player, host.mess_list[3:], item['clue'], template, args.host).evaluate(result)
    result.update(host_records=host.mess_list, player_records=player.mess_list,
                  usage={key: USAGE[key] - before[key] for key in USAGE})
    return result


def positive(value):
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError('必须是正整数')
    return number


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--player', choices=['gpt35', 'gpt4'], default='gpt35')
    parser.add_argument('--host', choices=['gpt35', 'gpt4'], default='gpt35')
    parser.add_argument('--language', type=str.capitalize, choices=['English', 'Chinese'], default='Chinese')
    parser.add_argument('--max_turns', type=positive, default=20)
    parser.add_argument('--number_control', type=positive, default=50)
    parser.add_argument('--clues_mode', choices=['zero', 'half', 'all'], default='zero')
    parser.add_argument('--offline', action='store_true', help='仅验证流程，不调用模型')
    parser.add_argument('--skip-eval', action='store_true', help='跳过额外的线索覆盖率评测调用')
    parser.add_argument('--output', type=Path)
    parser.add_argument('--enable-selection', action='store_true')
    parser.add_argument('--num-candidates', type=positive, default=None)
    parser.add_argument('--selection-version', type=int, choices=[1, 2, 3], default=1)
    args = parser.parse_args(argv)
    if args.num_candidates is None:
        args.num_candidates = 3 if args.selection_version == 3 else 4
    if args.enable_selection and args.selection_version == 3 and args.num_candidates != 3:
        parser.error('V3 uses one candidate per role (--num-candidates 3)')
    load_env()
    config = {key: getattr(args, key) for key in ('player', 'host', 'language', 'max_turns', 'clues_mode', 'offline', 'skip_eval')}
    if args.enable_selection and args.selection_version == 3:
        config.update(selection_version=v3.VERSION, num_candidates=args.num_candidates,
                      phase_preferences=v3.PREFERENCES, prompt_version=v3.PROMPT_VERSION)
    elif args.enable_selection and args.selection_version == 2:
        config.update(selection_version=v2.VERSION, num_candidates=args.num_candidates,
                      phase_weights=v2.WEIGHTS)
    elif args.enable_selection:
        config.update(selection_version=selection.VERSION, num_candidates=args.num_candidates,
                      weights=list(selection.WEIGHTS), duplicate_threshold=selection.DUPLICATE)
    for role in ('player', 'host'):
        effort = os.environ.get(f'LATEVAL_{getattr(args, role).upper()}_REASONING_EFFORT')
        if effort:
            config[role + '_reasoning_effort'] = effort
        config[role + '_model'] = os.environ.get(f'LATEVAL_{getattr(args, role).upper()}_MODEL') or os.environ.get('OPENAI_MODEL', '')
        config[role + '_base_url'] = os.environ.get(f'LATEVAL_{getattr(args, role).upper()}_BASE_URL') or os.environ.get('OPENAI_BASE_URL', 'https://api.openai.com/v1')
    config['base_url'] = os.environ.get('OPENAI_BASE_URL', 'https://api.openai.com/v1')
    template = load_file(ROOT / 'data' / 'prompt_template' / f'{args.language}.json')
    puzzles = load_file(ROOT / 'data' / f'{args.language.lower()}.json')[:args.number_control]
    suffix = f'_selection_k{args.num_candidates}' if args.enable_selection else ''
    if args.enable_selection and args.selection_version in (2, 3):
        version = v3.PROMPT_VERSION if args.selection_version == 3 else args.selection_version
        suffix = f'_selection_v{version}_k{args.num_candidates}'
    output = args.output or ROOT / 'data/results' / ('offline' if args.offline else 'live') / f'{args.language}_{args.player}_{args.host}_{args.clues_mode}{suffix}.json'
    output.parent.mkdir(parents=True, exist_ok=True)
    results = load_file(output) if output.exists() else []
    if any(row.get('config') != config for row in results):
        raise ValueError('输出文件的实验配置不同；请使用新的 --output 路径。')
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
        print(f"id={row['id']} valid={row['valid']} score={row['score']} questions={row['question_turns']}")
    print(f"{'OFFLINE fixture (not benchmark)' if args.offline else 'Completed'}: {output}")


if __name__ == '__main__':
    main()
