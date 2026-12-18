"""Validate the saved50 records and regenerate the results-only document offline."""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.common import BASELINE, SOURCE_HASH, audit, digest, read, verify_public_memory
from src.frozen_results import verify_hashes


def report(directory):
    manifest = read(directory / 'manifest.json')
    summary = read(directory / 'summary.json')
    details = read(directory / 'offline_audit.json')
    assert manifest['status'] == summary['status'] == 'complete'
    archive = directory / manifest.get('source_snapshot_directory', 'source_snapshot')
    verify_hashes(ROOT, manifest['hashes'], archive, complete=True)
    assert digest(ROOT / BASELINE) == SOURCE_HASH
    baseline = {r['id']: r for r in read(ROOT / BASELINE)}
    pairs = {p['id']: p for p in summary['pairs']}
    assert set(pairs) == set(baseline) == set(range(50))
    for identifier in range(50):
        row = read(directory / 'working' / ('id_' + str(identifier) + '.json'))[0]
        pair = pairs[identifier]
        assert row['id'] == identifier and row['score'] == pair['raw_treatment_score']
        assert row['question_turns'] == pair['treatment_questions']
        assert baseline[identifier]['score'] == pair['baseline_score']
        audit(row, 'working')
        verify_public_memory(row)
    package = directory / 'handoff/structured_memory_full50.zip'
    if package.exists():
        assert digest(package) == read(package.parent / 'package_manifest.json')['sha256']
    a = summary['assessment']
    sensitivity = details['predeclared_sensitivity_excluding_historical_id20']
    lines = ['# 结构化记忆测试结果', '',
             '50题，ID 0—49。baseline复用既有50题记录；结构化记忆结果由10题兼容记录和40题补测组成。', '',
             '| 指标 | baseline | 结构化记忆 | 差值 |', '| --- | ---: | ---: | ---: |',
             f"| 平均评分（0—5） | {a['baseline_mean_score']:.2f} | {a['memory_mean_score']:.2f} | {a['score_delta']:+.2f} |",
             f"| 平均提问次数 | {a['baseline_mean_questions']:.2f} | {a['memory_mean_questions']:.2f} | {a['memory_mean_questions']-a['baseline_mean_questions']:+.2f} |",
             f"| 满分题数 | {details['baseline_successes']} | {details['memory_successes']} | {details['memory_successes']-details['baseline_successes']:+d} |",
             f"| 满分率 | {details['baseline_successes']/50:.0%} | {details['memory_successes']/50:.0%} | {(details['memory_successes']-details['baseline_successes'])*2:+d}个百分点 |",
             f"| 记录的有效题数 | {a['baseline_valid']}/50 | {a['memory_valid']}/50 | — |", '',
             f"评分变化：{a['improved']}题提高，{a['tied']}题持平，{a['declined']}题下降。", '',
             f"平均分差的配对题目重抽样区间（95%）：{details['paired_case_bootstrap_95pct_delta']}。", '',
             '## 排除baseline提前评分记录ID20后的49题', '',
             '| 指标 | baseline | 结构化记忆 |', '| --- | ---: | ---: |',
             f"| 平均评分 | {sensitivity['baseline_mean_score']:.4f} | {sensitivity['memory_mean_score']:.4f} |",
             f"| 平均提问 | {sensitivity['baseline_mean_questions']:.4f} | {sensitivity['memory_mean_questions']:.4f} |", '',
             '## 调用与记忆记录', '',
             '| 指标 | 数值 |', '| --- | ---: |',
             f"| 本批新增completion调用（含4次额外重复） | {summary['new_paid_calls']:,} |",
             f"| 本批新增Token（含4次额外重复） | {summary['new_paid_tokens']:,} |",
             f"| 选入50题的总调用（含复用记录） | {details['selected50_model_calls']:,} |",
             f"| 选入50题的总Token（含复用记录） | {details['selected50_model_tokens']:,} |",
             f"| high记忆整理调用 | {details['memory_writer_calls']} |",
             f"| high记忆整理Token | {details['memory_writer_tokens']:,} |",
             f"| 未通过要求的记忆更新 | {details['invalid_writer_updates']} |",
             f"| 实际记忆读取 | {details['memory_actual_reads']} |",
             f"| 首次记忆读取前结束的题目 | {', '.join(map(str, details['cases_without_memory_reads']))} |",
             f"| 本批费用保守上界 | {summary['new_fee_upper_cny']:.6f}元 |",
             f"| 本批结束时余额观测 | {details['last_observed_prepaid_cny']:.2f}元 |", '',
             '## 逐题结果', '',
             '| ID | baseline评分 | 记忆评分 | 分差 | baseline提问 | 记忆提问 |',
             '| --- | ---: | ---: | ---: | ---: | ---: |']
    for identifier in range(50):
        p = pairs[identifier]
        b, m = p['baseline_score'], p['treatment_score']
        lines.append(f"| {identifier} | {b:g} | {m:g} | {m-b:+g} | {p['baseline_questions']} | {p['treatment_questions']} |")
    destination = ROOT / 'docs/结构化记忆测试结果.md'
    destination.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    print('Verified50 original records, baseline and frozen archive; no API requests.')
    print(destination)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--directory', type=Path, default=ROOT / 'data/results/live/working_mechanism_full50_r1')
    args = parser.parse_args()
    report(args.directory.resolve())


if __name__ == '__main__':
    main()
