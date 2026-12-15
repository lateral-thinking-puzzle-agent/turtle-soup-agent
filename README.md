# 海龟汤推理 Agent：LatEval 基线复现

参考 [THUKElab/LatEval](https://github.com/THUKElab/LatEval)，已复制原始代码、双语数据与提示词，并修复 API 和评测流程的运行问题。来源版本与修改边界见 [docs/UPSTREAM.md](docs/UPSTREAM.md)。本次实现原始基线；结构化记忆和候选问题优化留待后续实现。

## 环境

Python 3.10+，默认 API 基线与测试仅依赖标准库。已在当前目录创建 `.venv`，无需安装 GPU 依赖。

重建环境（需要本机可用的 Python）：

```powershell
python -m venv .venv
```

## 先验证流程（不需要密钥）

```powershell
.\.venv\Scripts\python.exe -m src.game --offline --language Chinese --number_control 2 --max_turns 2
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

离线模式使用固定回复，验证交互、保存和评分解析，不代表真实模型效果，结果中的 `success` 为 `null`。离线记录保存到 `data/results/offline/`。

## 运行真实模型

```powershell
Copy-Item .env.example .env
```

编辑 `.env`，填写 `OPENAI_API_KEY`、`OPENAI_MODEL` 和服务商的 `OPENAI_BASE_URL`（一般以 `/v1` 结尾）。程序调用 `{OPENAI_BASE_URL}/chat/completions`，需要服务支持 `messages`、`temperature`、`top_p` 参数；Azure 原生专用接口不在此适配范围内。

```powershell
# 先用一道题验证真实接口；zero 模式默认还会调用模型评估线索覆盖率
.\.venv\Scripts\python.exe -m src.game --player gpt35 --host gpt35 --language Chinese --max_turns 20 --number_control 1 --clues_mode zero

# 50 道题的基线实验（产生 API 费用）
.\.venv\Scripts\python.exe -m src.game --player gpt35 --host gpt35 --language Chinese --max_turns 20 --number_control 50 --clues_mode zero
```

`gpt35` 和 `gpt4` 是兼容上游的别名，实际模型由 `.env` 的 `OPENAI_MODEL` 决定。可用 `LATEVAL_GPT35_MODEL`、`LATEVAL_GPT4_MODEL` 分别覆盖；程序不会把别名当作服务商真实模型名。

两家服务可分别配置 `LATEVAL_GPT35_API_KEY/BASE_URL/MODEL` 和 `LATEVAL_GPT4_API_KEY/BASE_URL/MODEL`。例如用 `--player gpt35 --host gpt4`，即可让 Player 使用 DeepSeek 官方服务、Host 使用另一家兼容接口。各别名的密钥与地址优先于公共 `OPENAI_*` 配置。运行 `powershell -STA -File scripts/enter-keys.ps1` 可用本机密码框输入密钥。设置环境变量 `LATEVAL_TRACE=1` 可查看各次调用请求及返回的模型名，不显示密钥。

汇总已保存的真实记录：

```powershell
.\.venv\Scripts\python.exe scripts/summarize_baseline.py data/results/live/你的结果文件.json
```

参数说明：

- `--language Chinese|English`：双语数据，支持小写输入。
- `--clues_mode zero|half|all`：不给线索、给前一半线索、给全部线索。
- `--max_turns 20`：最多交互轮数，达到上限后额外强制提交答案，保持上游流程。
- `--number_control 50`：本次题集前 N 道，已完成题目自动跳过。
- `--skip-eval`：跳过额外的线索覆盖率评测，仍保留主持人评分。
- `--output 路径`：指定独立实验结果文件。配置不同会拒绝混写，请换路径。

真实记录保存在 `data/results/live/`，每题包含问答历史、最终答案、0–5 分主持人评分、有效性、提问次数、模型配置及 API 返回的 token 用量。`success` 定义为主持人打 5 分；无评分记为无效，覆盖率输出异常则用对应有效性字段标记。API 没有提供 usage 时用量记为 0，不能据此认为没有消耗。未内置服务商定价，实际成本按账单核对。

同一路径会续跑已保存题目。若需重试无效题或重复实验，指定新的输出文件。每题完成后写入，运行中失败时已完成记录保留；当前未完成题再次运行会重新开始。结果包含主持人的真相上下文，属于评测日志，不应作为 Player 的输入。

## V3.2 连续否定后的按需纠偏

配置 Player 为 gpt35（`LATEVAL_GPT35_REASONING_EFFORT=none`），Host 为 gpt4。模型与服务地址应与原始中文零线索基线一致。两者各自使用独立的消息列表。每段连续否定首次达到五次且仍有提问预算时，仅本次生成候选的 Player 请求使用 `high`。普通 Player 对打乱后的有效候选投票。下一轮恢复原始提示词，直到出现新的连续否定段。未交卷时沿用基线的最终作答流程。

将 `$baseline` 指向原始 50 题 JSON。以下命令使用固定回复检查复用流程。

```powershell
$baseline = 'data/results/live/deepseek_nothink_host_high_baseline_zh50_20261215.json'
python -m scripts.replay_correction --baseline $baseline --exclude-id 20 --offline --output data/results/offline/v32.json
```

正式运行需要调用收费 API。使用 `--only-id` 可选择单题。

```powershell
python -m scripts.replay_correction --baseline $baseline --exclude-id 20 --output data/results/live/v32.json
```

如需从头评测，可在原始基线命令中添加 `--adaptive-correction`。此时从第一轮开始实时判断，未触发时沿用原始 Player 调用。

续跑仅包含有触发点的题。程序核对汤面和消息历史，在首次触发前截断双方记录，不把后续问答和评分传入模型。记录中的 `reused_turns` 是复用轮数，`question_turns` 包含复用轮数，`usage` 仅统计新增的调用。后续触发根据新反馈重新计算。若 Host 对问题直接打分，该评分会被丢弃，同一问题最多原样重试五次。若仍然提前评分，仅给 Host 一次回答格式提醒并在轨迹标记，防止提前泄露答案。

## 验证状态

已完成双语及三种线索模式的离线测试、轮数上限、Player 答案隔离、断点续跑、评测分支和 API 请求格式测试。V3.2 测试覆盖连续否定触发、消息隔离与请求级思考强度切换。原始提示词与题库未改动；历史 GPU 后端保留在 `chat_api/` 中供参考，不属于本次可运行入口。
