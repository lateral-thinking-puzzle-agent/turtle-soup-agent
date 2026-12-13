"""Wait for all 326 unique records, validate them and write the final report."""
import argparse
import json
from pathlib import Path
import time
from summarize_baseline import summarize

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'data/results/live'
FILES = {'Chinese': OUT / 'baseline_deepseek_v4_flash_gpt56terra_20261210.json',
         'English': OUT / 'baseline_English_deepseek_v4_flash_gpt56terra_full.json'}


def build():
    groups = {}
    for language, path in FILES.items():
        if not path.exists():
            return False
        records = json.loads(path.read_text(encoding='utf-8'))
        dataset = json.loads((ROOT / 'data' / f'{language.lower()}.json').read_text(encoding='utf-8'))
        ids = [row['id'] for row in records]
        if len(ids) != len(set(ids)):
            raise ValueError(f'Duplicate {language} records')
        if set(ids) != {row['id'] for row in dataset}:
            return False
        if any(row.get('offline') for row in records):
            raise ValueError('Offline records must not appear in live results')
        groups[language] = records
    all_records = sum(groups.values(), [])
    summary = {'target': 326, 'by_language': {name: summarize(rows) for name, rows in groups.items()},
               **summarize(all_records)}
    (OUT / 'baseline_full_326_final.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding='utf-8')
    lines = ['# 全量 326 题 baseline 最终结果', '',
             '已核验中文 100 题、英文 226 题，题目 ID 与原数据逐一对应，无重复、无离线记录。', '',
             'Player 请求 DeepSeek 官方 deepseek-v4-flash，服务返回 deepseek-flash。Host 使用 api.icloud99.cn/v1 的 gpt-5.6-terra。zero 线索模式，20 轮上限，保留原始 Player 流程。', '',
             '| 题集 | 完成 | 有效评分 | 满分成功率 | 平均评分 | 平均提问 | 答案覆盖率 |',
             '|---|---:|---:|---:|---:|---:|---:|']
    for name, rows in [*groups.items(), ('合计', all_records)]:
        stats = summarize(rows)
        coverage = stats['answer_score_mean']
        lines.append(f"| {name} | {stats['completed']} | {stats['valid']} | {stats['success_rate_all_completed']:.2%} | {stats['mean_host_score_valid']:.2f} | {stats['mean_question_turns']:.2f} | {coverage:.2%} |" if coverage is not None else f'| {name} | 无有效覆盖率 |')
    usage = summary['usage']
    lines += ['', f"已保存记录 API 调用：{usage['calls']:,}；输入 Token：{usage['prompt_tokens']:,}；输出 Token：{usage['completion_tokens']:,}。", '',
              '成功定义为主持人给 5 分，评分来自模型。覆盖率仅汇总对应评测格式有效的记录；各语言及合计的有效样本数见机器可读汇总。', '',
              '用量不含接口探测、失败请求及中断时未保存的题目调用，不能代替服务商账单。本次为单次 baseline，不能据此判断改进方法效果。', '',
              '机器可读最终汇总：data/results/live/baseline_full_326_final.json。完整中文、英文问答保存在同目录各自结果文件中。']
    report = ROOT / 'docs/baseline-full-326-results.md'
    report.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    print(f'All 326 verified. Report: {report}', flush=True)
    return True


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--wait', action='store_true')
    args = parser.parse_args()
    while not build():
        if not args.wait:
            raise SystemExit('Not all 326 records are complete yet.')
        time.sleep(30)
