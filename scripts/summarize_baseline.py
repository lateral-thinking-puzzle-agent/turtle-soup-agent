"""Summarize saved live baseline records without reading credentials."""
import argparse
import json
from pathlib import Path
from statistics import mean


def summarize(rows):
    live = [row for row in rows if not row.get('offline')]
    valid = [row for row in live if row.get('valid')]
    metrics = {
        'completed': len(live), 'valid': len(valid),
        'successes': sum(row.get('success') is True for row in live),
        'success_rate_all_completed': mean(row.get('success') is True for row in live) if live else None,
        'mean_host_score_valid': mean(row['score'] for row in valid) if valid else None,
        'mean_question_turns': mean(row.get('question_turns', 0) for row in live) if live else None,
        'usage': {key: sum(row.get('usage', {}).get(key, 0) for row in live)
                  for key in ('calls', 'prompt_tokens', 'completion_tokens')},
    }
    for name in ('question_score', 'answer_score'):
        evaluated = [row[name] for row in live if name in row and row.get(name + '_is_valid') and row.get('yn_valid')]
        metrics[name + '_valid_count'] = len(evaluated)
        metrics[name + '_mean'] = mean(evaluated) if evaluated else None
    return metrics


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('input', type=Path)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    result = summarize(json.loads(args.input.read_text(encoding='utf-8')))
    text = json.dumps(result, indent=2, ensure_ascii=False)
    if args.output:
        args.output.write_text(text + '\n', encoding='utf-8')
    print(text)
