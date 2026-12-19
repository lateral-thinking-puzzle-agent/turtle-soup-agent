# 海龟汤推理 · 按需工作记忆与交卷复核

提交方案在首次连续五次否定且仍有提问机会时启动工作记忆，每隔五问更新一次，最多三次。触发后用完预算的玩家在交卷时做一次高强度复核。提前交卷保持原样。该组合不启用候选投票。无参数运行仍保留普通 Baseline。

[四组配对结果与成本](docs/paired-metrics-r1.md)记录了相同的 23 道触发题，来自中文前 50 题。组合组均分 2.65/5，满分 8/23。没有在全部 50 题上重新运行组合方案。

```powershell
# 从随仓库提供的逐题 CSV 复算指标与配对区间，无需密钥
python -m scripts.workflow_summary
# 离线检查组合入口
python -m src.game --memory-mode on_streak --streak-v1 --review-final --offline --number_control 2
# 运行测试
python -m unittest discover -s tests
```

在线从头运行需配置 .env 并去掉 --offline，会产生费用。--streak-v1 使用本次历史实验的校验上限（180 字、每项 4 个引用），省略该选项使用放宽版。复现配对续跑时，对记忆组加入 --memory-only --streak-v1，然后运行 scripts.replay_final。完整日志仅在本地保存。下文介绍独立的 V3.2 实验及其他运行方式。

## LatEval 与 V3.2 按需纠偏

项目基于 [THUKElab/LatEval](https://github.com/THUKElab/LatEval)，包含双语题库、原始游戏提示词、API 适配和评测工具。来源与修改范围见 [上游说明](docs/UPSTREAM.md)。

V3.2 尝试解决玩家沿同一错误方向持续提问的问题。**每段连续否定达到五次后，玩家用一次高思考强度请求生成三个新问题，再用普通模式选出一问。** 其他轮次沿用 Baseline，默认运行仍为 Baseline。

## 一次纠偏是怎样发生的

假设第 1 至 5 轮的回答都是“不是”，且还有提问次数。

1. **判断是否触发。** 第 6 轮开始前，本地程序检查真实反馈。只有“不是”或“否”计入连续否定。“是”和“与此无关”都会打断计数。
2. **生成候选。** Player 临时使用 `reasoning_effort=high`，根据汤面和公开问答检查未验证的前提，提出三个方向不同的是否问题。生成请求看不到汤底、主持人的评分理由或未来问答。
3. **选出一问。** 本地过滤格式错误、与历史或其他候选归一化后相同的问题。至少两个合格时，程序按汤面与轮次打乱顺序，另用一次 `none` 请求选出编号。只有选中的问题进入正式对话。
4. **恢复普通模式。** 第 7 轮恢复原始 Player 调用。即使第 6 轮仍然得到否定，同一段连续否定也不会再次触发。计数中断后，新一段连续五次否定可以再次触发。
5. **结束游戏。** 普通轮次可直接交卷，到达上限后沿用 Baseline 的强制作答提示词。纠偏不会增加可向 Host 提问的次数。

只有一个有效候选时直接使用。投票编号无效时选择生成顺序中第一个合格候选，没有有效候选时回退到一次普通 Player 调用。正常纠偏轮比普通提问多一次 Player 请求。触发阈值是实验设定，连续否定也可能发生在有效的排除过程中。

| 代码入口 | 职责 |
|---|---|
| [src/correction_v32.py](src/correction_v32.py) | 连续否定检测、生成与选择、候选记录 |
| [src/game.py](src/game.py) | 游戏循环、恢复历史、轮数限制及评分 |
| [scripts/replay_correction.py](scripts/replay_correction.py) | 根据已保存的 Baseline 找到首次触发位置并续跑 |
| [tests/test_correction_v32.py](tests/test_correction_v32.py) | 验证触发边界、请求强度切换和评分隔离 |

## 快速开始

在项目根目录使用 Python 3.10+。以下 PowerShell 命令只需标准库，离线模式使用固定回复，得分不代表真实模型表现。

```powershell
python -m unittest discover -s tests -v
python -m src.game --offline --player gpt35 --host gpt4 --language Chinese --clues_mode zero --adaptive-correction --number_control 2
```

### 配置真实模型

首次配置时将 [.env.example](.env.example) 复制为 `.env`，填写自己的密钥。不要提交密钥。日常运行的日志保存在 Git 忽略的 `data/results/` 下。`gpt35` 和 `gpt4` 是程序内的角色别名。以下是本轮实验的配置。

```dotenv
LATEVAL_GPT35_API_KEY=<Player 密钥>
LATEVAL_GPT35_BASE_URL=https://api.deepseek.com
LATEVAL_GPT35_MODEL=deepseek-v4-flash
LATEVAL_GPT35_REASONING_EFFORT=none
LATEVAL_GPT4_API_KEY=<Host 密钥>
LATEVAL_GPT4_BASE_URL=https://api.deepseek.com
LATEVAL_GPT4_MODEL=deepseek-v4-flash
LATEVAL_GPT4_REASONING_EFFORT=high
LATEVAL_TIMEOUT=180
LATEVAL_MAX_RETRIES=2
```

### 从头运行

下列命令会调用付费 API。V3.2 目前支持中文、零初始线索、`gpt35` Player。使用 `--adaptive-correction` 开启，不与旧版本的 `--enable-selection` 同用。两组分别保存，重复使用同一输出文件会跳过已完成的题目。

```powershell
$baseline = 'data/results/live/baseline_zh50.json'
python -m src.game --player gpt35 --host gpt4 --language Chinese --clues_mode zero --max_turns 20 --number_control 50 --output $baseline
python -m src.game --player gpt35 --host gpt4 --language Chinese --clues_mode zero --max_turns 20 --number_control 50 --adaptive-correction --output data/results/live/v32_full.json
```

### 仓库附带的 DeepSeek 基线

[下载中文 50 题 Baseline 原始记录](data/baselines/deepseek_nothink_host_high_baseline_zh50_20261215.json)。这份 2026 年 12 月 15 日的记录使用 DeepSeek V4 Flash，Player 为 `none`，Host 和覆盖率评测为 `high`。中文 ID 0–49，零初始线索，最多 20 轮。旧版 [12 月 12 日报告](docs/baseline-results-20261212.md) 使用了不同的 Host。

文件保留 50 条原始记录、双方问答、评分、覆盖率及用量，包含汤底，仅用于评测和复现。ID 20 的 Host 提前给出 3 分，原程序标记为有效，但 Player 的 `final_answer` 为空。复现时保留该条记录并通过 `--exclude-id 20` 排除它。

| 统计范围 | 满分题数 | 满分率 | 平均得分 |
|---|---:|---:|---:|
| 原始 50 题（含提前评分） | 15/50 | 30.00% | 2.84 |
| 排除 ID 20 后 | 15/49 | 30.61% | 2.84 |
| 其中符合纠偏触发条件的 23 题 | 4/23 | 17.39% | 2.13 |

### 从 Baseline 的首次触发点续跑

以下命令使用仓库附带的基线，无需重新调用 API 生成基线。脚本只取有触发点且仍有提问预算的题，核对双方历史后截断，保留原来的轮数预算。后续触发根据新反馈重新计算。新生成的基线可能有不同的触发题目和轮次。

```powershell
$baseline = 'data/baselines/deepseek_nothink_host_high_baseline_zh50_20261215.json'
# 使用真实历史和固定回复做离线检查
python -m scripts.replay_correction --baseline $baseline --exclude-id 20 --offline --output data/results/offline/v32_replay.json
# 真实续跑会产生费用，可追加 --only-id 单独选择一道符合条件的题
python -m scripts.replay_correction --baseline $baseline --exclude-id 20 --output data/results/live/v32_replay.json
python -m scripts.summarize_selection data/results/live/v32_replay.json
```

历史输入应使用与本次模型、地址和思考配置一致的中文零线索 Baseline，并保留默认的线索覆盖率评估。输出中的 `reused_turns` 是复用轮数，`question_turns` 包含复用轮数，`usage` 只统计新增调用。`selection_trace` 记录续跑后的触发轮次、候选、展示顺序、投票、回退及反馈。完整记录含 Host 的私有上下文，只用于评测。

## 23 题配对实验

在中文前 50 题的历史记录中，24 题达到触发条件。ID 20 因 Host 提前评分、缺少最终答案而排除。其余 23 题共复用 277 轮问答，发生 24 次纠偏。按题目 ID 与原 Baseline 配对，Host 评分为 0 至 5 分，满分才算成功。

| 指标 | Baseline | V3.2 |
|---|---:|---:|
| 满分题数 | 4/23 | 5/23 |
| 满分率 | 17.39% | 21.74% |
| 平均得分 | 2.13 | 2.04 |
| 平均提问轮数 | 19.61 | 19.30 |
| 问题覆盖率 | 71.81% | 78.84% |
| 答案覆盖率 | 46.30% | 40.00% |

8 题提分、8 题持平、7 题降分。新增两道满分题，丢失一道满分题，总分从 49 降至 47。这个小样本只覆盖触发题，同时改变了思考强度和提问选择方式，无法单独归因于筛选算法。

**评分异常处理** 若 Host 对问题直接打分，程序丢弃该回复，最多原样重试五次，仍失败时仅向 Host 重申一次回答格式。ID 24 原样重试成功，ID 33 需要格式提醒。两题均在 Player 正式交卷后评分。

## 基线通用参数与输出

参数说明：

- `--language Chinese|English`：双语数据，支持小写输入。
- `--clues_mode zero|half|all`：不给线索、给前一半线索、给全部线索。
- `--max_turns 20`：最多交互轮数，达到上限后额外强制提交答案，保持上游流程。
- `--number_control 50`：本次题集前 N 道，已完成题目自动跳过。
- `--skip-eval`：跳过额外的线索覆盖率评测，仍保留主持人评分。
- `--output 路径`：指定独立实验结果文件。配置不同会拒绝混写，请换路径。

真实记录保存在 `data/results/live/`，每题包含问答历史、最终答案、0–5 分主持人评分、有效性、提问次数、模型配置及 API 返回的 token 用量。`success` 定义为主持人打 5 分；无评分记为无效，覆盖率输出异常则用对应有效性字段标记。API 没有提供 usage 时用量记为 0，不能据此认为没有消耗。未内置服务商定价，实际成本按账单核对。

同一路径会续跑已保存题目。若需重试无效题或重复实验，指定新的输出文件。每题完成后写入，运行中失败时已完成记录保留；当前未完成题再次运行会重新开始。结果包含主持人的真相上下文，属于评测日志，不应作为 Player 的输入。

## 合并实验与按需记忆

[结构化记忆原实验](docs/structured-memory.md)保留了独立的 50 题结果。两个分支的基线 JSON 解析后相同。排除未交卷的 ID 20，按原始基线是否在预算内触发五连否分组，直接汇总两组历史 Host 原始分数。

| 基线分组 | 题数 | 基线总分 | 原结构化记忆总分 | 升 / 平 / 降 |
| --- | ---: | ---: | ---: | ---: |
| 触发 | 23 | 49 | 56 | 8 / 10 / 5 |
| 未触发 | 26 | 90 | 76 | 5 / 10 / 11 |

这是事后分组。记忆组的对话可能在触发前就已变化，不能据此推算新策略的分数。原实验报告对相同答案共享评分，这里的原始分数未做该修正。

新模式 `--memory-mode on_streak` 在首次连续五次否定且还有提问机会时整理公开问答，此后每隔五问更新，最多三次。未触发时不调用记忆模型。可叠加 `--adaptive-correction`，此时生成和投票会单独收到公开记忆，触发判定仍只读原始回答。原模式 `--memory-mode mechanism_working` 保留第 6、11、16 问更新和仅 Host 评分。记忆模式仅支持中文零线索，最多 20 问，默认关闭。

```powershell
$baseline = 'data/baselines/deepseek_nothink_host_high_baseline_zh50_20261215.json'
python -m scripts.replay_correction --baseline $baseline --exclude-id 20 --memory-only --offline --output data/results/offline/memory.json
python -m src.game --offline --memory-mode on_streak --adaptive-correction --number_control 2
```

第一条回放命令仅在触发后启用记忆，不进行候选投票。离线使用占位回复，不生成真实记忆或有效分数。在线复测需配置模型、去掉 `--offline` 并更换输出路径，会产生 API 费用。应先在相同前缀下比较普通续跑、单独记忆和候选纠偏，记录评分、满分率和 token 开销。

## 同一接口下的配对实验

- `python -m scripts.replay_correction --control` 使用原玩家从首次五连否后继续，配合前述基线、排除 ID 和输出参数使用。对照和记忆实验按题分别指定 `--only-id N` 和 `--output 目录/id_N.json`。
- `python -m src.game --review-final` 仅在预算用尽前曾出现五连否、最终仍用完提问预算时，用高推理强度生成一次答案。可与 `--memory-mode on_streak` 合用。提前交卷不变。
- `python -m scripts.replay_final 对照或记忆目录/id_N.json 复核目录/id_N.json` 复用完整问答，仅重新交卷和评分，跳过额外覆盖率评测。提前交卷的题目不生成新文件，汇总时直接沿用原记录。
- `python -m scripts.compare_replays 基线文件 对照目录 记忆目录 对照复核目录 记忆复核目录 输出.csv` 核对历史前缀、模型、原始文件摘要和复核前后的问答一致性。

在线命令会消耗 API 额度。评测结果及使用限制见[同接口配对报告](docs/paired-autodl-r1.md)。
