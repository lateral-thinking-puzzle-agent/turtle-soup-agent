# 海龟汤推理Agent：baseline与结构化记忆

本目录仅保留50题实际使用的两种模式：`none`（baseline）和`mechanism_working`（结构化记忆）。旧实验、其他记忆版本及未采用的小修原型已移除。

50题历史对照：平均评分 **2.84→2.66**，平均提问 **17.80→17.78**，13升、20平、17降。当前未达到整体优化目标，默认仍为baseline。

## 文档

- [结构化记忆测试结果](结构化记忆测试结果.md)：汇总、敏感性统计、调用开销及50题逐题结果，仅列结果。
- [结构化记忆方案](结构化记忆方案.md)：四类记忆、动态更新、模型配置、信息隔离及效果一般的原因分析。

## 直接数据位置

| 内容 | 位置 |
| --- | --- |
| baseline原始50题记录 | [baseline JSON](../data/baselines/coworker_deepseek_nothink_host_high_zh50_20261215.json) |
| 记忆组逐题完整问答、记忆及API记录 | [working目录](../data/results/live/working_mechanism_full50_r1/working/)（`id_0.json`至`id_49.json`） |
| 逐题对比表 | [comparison50.csv](../data/results/live/working_mechanism_full50_r1/comparison50.csv) |
| 汇总与全部配对 | [summary.json](../data/results/live/working_mechanism_full50_r1/summary.json)、[pairs.json](../data/results/live/working_mechanism_full50_r1/pairs.json) |
| 审计、敏感性及用量统计 | [offline_audit.json](../data/results/live/working_mechanism_full50_r1/offline_audit.json) |
| 冻结方案与费用记录 | [manifest.json](../data/results/live/working_mechanism_full50_r1/manifest.json)、[budget.json](../data/results/live/working_mechanism_full50_r1/budget.json) |
| 原始冻结交接包及校验 | [structured_memory_full50.zip](../data/results/live/working_mechanism_full50_r1/handoff/structured_memory_full50.zip)、[package_manifest.json](../data/results/live/working_mechanism_full50_r1/handoff/package_manifest.json) |

原始冻结包用于复核历史源码、10题复用来源、额外4次重复和调用日志。工作目录已清理冗余的展开副本，包及原始评分没有改动。本次50题正式结果随分支保存；其他临时测试输出仍被Git忽略。

## 环境与API配置

Python 3.10+，仅使用标准库，无GPU依赖。

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

编辑`.env`并填写自己的DeepSeek密钥，不要覆盖已有有效配置，也不要提交密钥。Player和Host均使用官方`deepseek-v4-flash`请求名：Player关闭思考，Host开启high思考，记忆整理器使用独立high调用。`gpt35`与`gpt4`是代码别名。

## 基础运行

离线检查流程，不调用API，也不代表真实推理效果：

```powershell
python -m src.game --offline --memory-mode mechanism_working --number_control 1 --max_turns 2 --skip-eval --output data/results/offline_smoke.json
python -m unittest discover -s tests -v
```

只读查看已完成50题的结果，不调用API：

```powershell
python scripts/run_working_full50.py --report-only
```

离线核对原始记录并重新生成`docs/结构化记忆测试结果.md`，不调用API：

```powershell
python scripts/report_working_full50.py
```

单题实际运行会产生API费用；以下分别运行记忆组和baseline，均最多20问：

```powershell
python -m src.game --player gpt35 --host gpt4 --memory-mode mechanism_working --puzzle-ids 0 --max_turns 20 --skip-eval --output data/results/memory_new_id0.json
python -m src.game --player gpt35 --host gpt4 --memory-mode none --puzzle-ids 0 --max_turns 20 --skip-eval --output data/results/baseline_new_id0.json
```

需要重新运行整组50题时，必须指定新目录，不能覆盖已交付结果。以下复用baseline，只重新运行记忆组，费用守卫逐次检查预付余额，费用上限1元可能不足以完成全部题目：

```powershell
python scripts/run_working_full50.py --output-dir data/results/live/working_memory_new50 --budget-cny 1
```

## 代码位置

- `src/game.py`：baseline/记忆组运行入口与评分。
- `src/memory_working_mechanism.py`：50题使用的结构化工作记忆。
- `src/public_evidence.py`、`src/memory_base.py`：公开证据账本和公共记录接口。
- `src/player.py`、`src/host.py`：完整对话、消息副本注入与Host反馈。
- `chat_api/`：API兼容层及余额守卫。
- `scripts/`：50题运行、结果复核及检查点辅助。

源自[THUKElab/LatEval](https://github.com/THUKElab/LatEval)，原始来源提交`1d36f364181f81a1f23e428d9ccd087a32f1b21b`，保留中文数据与主游戏提示词；该上游提交未附LICENSE文件。baseline来自同伴提交`7a7163720972318a3098533aecc0fa7135af0fd5`。当前对照是历史结果比较，不能直接解释为同一时点、同一模型权重下的纯记忆因果增益。
