"""Runnable LatEval baseline preserving upstream prompts and interaction order."""
import argparse
import json
import os
import re
from pathlib import Path
from src.memory_working_mechanism import MEMORY_VERSION, WorkingMechanismMemory, streak_class
from chat_api.compatible import REQUESTS, USAGE, load_env
from src.host import Host
from src import question_selection as selection
from src import question_selection_v2 as v2
from src import question_selection_v3 as v3
from src.player import Player
from src import correction_v32 as v32
from src.evaluate import Eval

FINAL_REVIEW = """交卷前独立复核。把猜测和主持人确认的事实分开，逐项检查题面中反常的细节。
对复合问题的否定只排除整个命题，无关不代表否定。不要沿用已被否定的前提。
在心中比较两种不同的解释，选择能同时说明关键细节、额外假设最少的一种。
明确写出关键原因、发生的过程及结果，避免堆列可能性。只输出一条“答案：...”及故事内容。"""


def needs_review(history):
    replies = [m['content'] for m in history[4::2]]
    return any(v32.triggered(replies[:i]) for i in range(5, len(replies)))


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
            if history[0]['content'] == v32.GENERATE:
                return json.dumps(dict(questions=['时间有关吗？', '天气有关吗？', '有人迟到吗？']))
            if history[0]['content'] == v32.VOTE:
                return '1'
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
            if calls == 1 and kwargs.get('request_purpose') != 'final_review':
                return '问题1：这与意外事故有关吗？' if chinese else 'Question 1: Was it an accident?'
            return '答案：这是一起意外。' if chinese else 'Answer: It was an accident.'
        if len(history) == 2:
            return '好的' if chinese else 'Ready'
        if history[-1]['content'].startswith(('答案', 'Answer')):
            return '分数：0 理由：离线占位答案' if chinese else 'Score: 0 Reason: Offline fixture'
        return '回答1：是' if chinese else 'Response 1: Yes'
    return respond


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


def play(item, template, args, *, fork=None):
    before, request_offset = dict(USAGE), len(REQUESTS)
    host, player = Host(args.host), Player(args.player)
    if args.offline:
        host.host_api = offline_api('host', args.language)
        player.api_func = offline_api('player', args.language)
    if fork is None:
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
    mode = getattr(args, 'memory_mode', 'none')
    if mode not in ('none', 'mechanism_working', 'on_streak'):
        raise ValueError('Unknown memory mode')
    memory = None
    if mode != 'none':
        if args.language != 'Chinese' or args.clues_mode != 'zero' or player.selector or (fork and mode != 'on_streak'):
            raise ValueError('Working memory requires Chinese zero clues without ranking or full-memory replay')
        memory_class = streak_class(args) if mode == 'on_streak' else WorkingMechanismMemory
        memory = memory_class(None if args.offline else host.host_api, item['question'], [], args.language)
        memory.budget = args.max_turns
        memory.initialize()
        player.strict_json = memory.strict_json
        player.memory_delivery = memory.delivery
    score, question_turns, invalid, final_answer = None, 0, False, ''
    if fork is not None:
        question_turns = fork['completed']
        host.mess_list = fork['host'][:]
        player.mess_list = fork['player'][:]
        if memory:
            for i in range(question_turns):
                memory.observe(player.mess_list[2 + 2*i]['content'], host.mess_list[4 + 2*i]['content'])
        player_now = host_get = host.mess_list[-1]['content']
    if ((fork is not None and mode == 'none' and not getattr(args, 'control', False)
         and not getattr(args, 'review_final', False))
            or getattr(args, 'adaptive_correction', False)):
        player.selector = v32.Correction(item['question'], args.max_turns)
    for _ in range(question_turns, args.max_turns):
        player_get = player.query_player(player_now, memory.render() if memory else None)
        if player_get in ('{INVALID}', '{REPEAT}'):
            invalid = player_get == '{INVALID}'
            break
        is_answer = player_is_final_answer(player_get)
        if is_answer and memory and not args.offline:
            player_get = memory.ground_answer(player_get)
            player.mess_list[-1]['content'] = player_get
        question_turns += int(not is_answer)
        adaptive = isinstance(player.selector, v32.Correction)
        host_get = host.query_host(player_get) if is_answer or adaptive else host.query_binary(player_get)
        if host_get == '{HOST_PROTOCOL_ERROR}':
            invalid = True
            break
        if adaptive and not is_answer and parse_score(host_get) is not None:
            # Do not expose a premature score or explanation to the player.
            for retry in range(1, 6):
                player.selector.trace[-1]['premature_score_retries'] = retry
                del host.mess_list[-2:]
                host_get = host.query_host(player_get)
                if parse_score(host_get) is None:
                    break
            else:
                # Only this retry sees the formatting reminder, never the player.
                player.selector.trace[-1]['host_format_reminder'] = True
                reminder = '\n本轮是是否问题，请按规则1只返回回答编号和是、不是或与此无关，尚未提交答案。'
                host_get = host.host_api(host.mess_list[:-2] + [
                    dict(role='user', content=player_get + reminder)], temperature=0.3, top_p=0.7)
                if not re.fullmatch(r'回答\s*\d+\s*[:：]\s*(是|不是|与此无关)', host_get.strip('` \n。')):
                    raise RuntimeError('Host did not provide a valid reply')
                host.mess_list[-1]['content'] = host_get
        if player.selector:
            player.selector.trace[-1]['host_response'] = host_get
        score = parse_score(host_get)
        if is_answer:
            final_answer = player_get
        if score is not None or is_answer:
            break
        if memory:
            memory.observe(player_get, host_get)
        player_now = host_get
    reviewed = False
    if score is None and not invalid and not final_answer:
        tail = fill(template['prompt_tail_player'], Get=host_get)
        if isinstance(player.selector, v2.QuestionSelector):
            tail += '\n' + player.selector.final_instruction()
        reviewed = (getattr(args, 'review_final', False) and question_turns == args.max_turns
                    and needs_review(host.mess_list))
        if reviewed:
            tail += '\n' + FINAL_REVIEW
        final_answer = player.query_player(tail, memory.render() if memory else None,
                                           force_answer=True, review=reviewed)
        if final_answer in ('{INVALID}', '{REPEAT}'):
            invalid = True
        else:
            if memory and not args.offline:
                final_answer = memory.ground_answer(final_answer)
                player.mess_list[-1]['content'] = final_answer
            host_get = host.query_host(final_answer)
            score = parse_score(host_get)
    result = dict(item)
    if getattr(args, "review_final", False):
        result["reviewed"] = reviewed
    if fork is not None:
        result['reused_turns'] = fork['completed']
    if player.selector:
        result['selection_trace'] = player.selector.trace
    result.update(valid=not invalid and score is not None, score=score,
                  question_turns=question_turns, final_answer=final_answer,
                  offline=args.offline, success=(score == 5) if not args.offline else None)
    if result['valid'] and args.clues_mode == 'zero' and not args.skip_eval and not args.offline:
        Eval(args.player, host.mess_list[3:], item['clue'], template, args.host).evaluate(result)
    result.update(host_records=host.mess_list, player_records=player.mess_list,
                  host_protocol_events=host.protocol_events, api_calls=REQUESTS[request_offset:],
                  usage={key: USAGE[key] - before[key] for key in USAGE})
    if memory:
        result.update(memory_state=memory.to_dict(), memory_trace=memory.trace, memory_sources=memory.sources,
                      memory_version=memory.version, memory_usage=memory.usage,
                      memory_answer_checks=memory.answer_checks,
                      memory_answer_valid=(all(c['error'] is None for c in memory.answer_checks) if memory.answer_checks else None),
                      memory_valid=all(row['status'] == 'updated' for row in memory.trace),
                      memory_requests=memory.requests, memory_reads=memory.reads,
                      memory_writer_events=memory.writer_events, memory_deliveries=getattr(player, 'memory_deliveries', []),
                      memory_writer_valid=all(e['status'] == 'accepted' for e in memory.writer_events),
                      memory_dialogue_usage={key: result['usage'][key] - memory.usage[key] for key in memory.usage})
    return result


def positive(value):
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError('必须是正整数')
    return number


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--player', choices=['gpt35', 'gpt4'], default='gpt35')
    parser.add_argument('--host', choices=['gpt35', 'gpt4'], default='gpt4')
    parser.add_argument('--language', type=str.capitalize, choices=['English', 'Chinese'], default='Chinese')
    parser.add_argument('--max_turns', type=positive, default=20)
    parser.add_argument('--number_control', type=positive, default=50)
    parser.add_argument('--clues_mode', choices=['zero', 'half', 'all'], default='zero')
    parser.add_argument('--offline', action='store_true', help='仅验证流程，不调用模型')
    parser.add_argument('--skip-eval', action='store_true', help='跳过额外的线索覆盖率评测调用')
    parser.add_argument('--memory-mode', choices=['none', 'mechanism_working', 'on_streak'], default='none')
    parser.add_argument('--streak-v1', action='store_true', help='Use the original 23-puzzle memory validation limits')
    parser.add_argument('--puzzle-ids', type=int, nargs='+')
    parser.add_argument('--output', type=Path)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument('--review-final', action='store_true', help='High effort at the budget limit after a five-no streak')
    modes.add_argument('--enable-selection', action='store_true')
    modes.add_argument('--adaptive-correction', action='store_true', help='V3.2 five-no trigger')
    parser.add_argument('--num-candidates', type=positive, default=None)
    parser.add_argument('--selection-version', type=int, choices=[1, 2, 3], default=1)
    args = parser.parse_args(argv)
    if args.streak_v1 and args.memory_mode != 'on_streak':
        parser.error('--streak-v1 requires --memory-mode on_streak')
    if args.review_final and (args.language != 'Chinese' or args.clues_mode != 'zero' or args.memory_mode == 'mechanism_working'):
        parser.error('Final review requires Chinese zero clues with optional on_streak memory')
    if args.memory_mode != 'none':
        if args.language != 'Chinese' or args.clues_mode != 'zero' or args.enable_selection or args.max_turns > 20:
            parser.error('Working memory requires Chinese zero clues, at most 20 turns and no ranked selection')
        if args.memory_mode == 'mechanism_working':
            args.skip_eval = True
    if args.adaptive_correction:
        if (args.language, args.player, args.clues_mode) != ('Chinese', 'gpt35', 'zero'):
            parser.error('V3.2 requires Chinese, gpt35 Player and zero clues')
        if args.num_candidates not in (None, 3):
            parser.error('V3.2 uses three candidates')
        args.num_candidates = 3
    if args.num_candidates is None:
        args.num_candidates = 3 if args.selection_version == 3 else 4
    if args.enable_selection and args.selection_version == 3 and args.num_candidates != 3:
        parser.error('V3 uses one candidate per role (--num-candidates 3)')
    load_env()
    config = {key: getattr(args, key) for key in ('player', 'host', 'language', 'max_turns', 'clues_mode', 'offline', 'skip_eval')}
    if args.adaptive_correction:
        if not args.offline and os.environ.get('LATEVAL_GPT35_REASONING_EFFORT') != 'none':
            parser.error('V3.2 requires LATEVAL_GPT35_REASONING_EFFORT=none')
        config.update(selection_version='3.2', trigger_negatives=5, correction_effort='high',
                      num_candidates=args.num_candidates)
    elif args.enable_selection and args.selection_version == 3:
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
    puzzles = select_puzzles(load_file(ROOT / 'data' / f'{args.language.lower()}.json'),
                             args.puzzle_ids, args.number_control)
    if args.puzzle_ids:
        config['puzzle_ids'] = args.puzzle_ids
    suffix = f'_selection_k{args.num_candidates}' if args.enable_selection else ''
    if args.enable_selection and args.selection_version in (2, 3):
        version = v3.PROMPT_VERSION if args.selection_version == 3 else args.selection_version
        suffix = f'_selection_v{version}_k{args.num_candidates}'
    if args.adaptive_correction:
        suffix = '_adaptive_v32'
    if args.memory_mode != 'none':
        suffix += '_' + args.memory_mode + ('_v1' if args.streak_v1 else '')
        config.update(memory_mode=args.memory_mode, memory_version=streak_class(args).version if args.memory_mode == 'on_streak' else MEMORY_VERSION)
    if args.review_final:
        suffix += '_review_final'
        config.update(review_final='v1', final_effort='high')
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
