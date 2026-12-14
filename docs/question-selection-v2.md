# 候选筛选 V2

不传 --enable-selection 时仍运行原始 Player。仅传 --enable-selection 保留 V1，显式加 --selection-version 2 启用 V2。无需独立记忆服务，题目之间没有共享状态。

~~~powershell
python -m unittest discover -s tests -v
python -m src.game --offline --player gpt35 --host gpt4 --language Chinese --max_turns 20 --number_control 50 --clues_mode zero --enable-selection --selection-version 2 --num-candidates 4
~~~

以下命令使用本地 .env 产生 API 费用，先检查两个服务的模型和地址。结果按题保存，已完成的同配置题目自动跳过。

~~~powershell
python -u -m src.game --player gpt35 --host gpt4 --language Chinese --max_turns 20 --number_control 50 --clues_mode zero --enable-selection --selection-version 2 --num-candidates 4 --output data/results/live/selection_v2_k4_zh50.json
python -m scripts.summarize_selection data/results/live/selection_v2_k4_zh50.json
~~~

## 决策过程

- 每轮正常只调用一次玩家模型。首选、前提检查、因果验证、替代解释为四个生成方向。模型可以减少候选；每个假设仅在当轮用于评分。公开历史只写入真正发出的行动。
- 最近三次否定或两次无关触发 reset；五次否定后提示至少生成两个不同方向。刚得到肯定或只剩三轮及以下时进入 verify。预算紧张时优先验证。
- 本地以 C 核心验证、R 相关性、P 前提检查和 G 区分度计分。前三项取模型给出的 0–1 数值。G 为已知是/否预测的熵乘以有效预测占比。各阶段权重依次为 explore 0.35/0.25/0.20/0.20，reset 0.25/0.20/0.45/0.10，verify 0.55/0.30/0.10/0.05。G 相同或缺失时其余项归一化。分差在 0.02 内优先比较 C、R。
- 完全相同的归一化文本或已选事实三元组会过滤。同主体同关系下，对象字符二元组相似度达到 0.85 扣 0.12 分。依赖模型稳定标注三元组，无法保证识别语义同义、指代和所有复合问题。汇总脚本的文本重复率仍采用 V1 口径，便于跨版本比较。
- 主动提交前由模型自查反常现象、因果完整性及反馈一致性，若有具体未验证缺口可发出一条补问。同一归一化缺口不再触发第二次直接补问。超过轮数后在原强制作答提示中追加一致性检查。自查不是独立裁判。
- 解析失败、无可用候选、无法通过自检且无可用补问时额外调用原 Player，计入 fallback。轨迹记录 action（ask、verify 补问、answer、fallback 或 invalid）、phase、recent、remaining 以及对应候选分项或自检结果。阶段 verify 和动作 verify 分别表示当前策略与实际补问。
