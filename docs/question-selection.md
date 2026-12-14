# 候选提问实验

默认不开启。开启后每轮用一次 Player 请求生成当轮假设、候选、预测反馈和相关性，或直接作答。
输入仅含汤面、允许的线索、语言、K 和公开问答。无跨轮假设记忆。到达上限沿用原强制作答。
仅在无法解析或没有可用候选时额外调用原 Player，网络错误沿用现有 API 重试策略。

本地评分为 0.5 × 区分度 + 0.3 × 相关性 + 0.2 × 新颖性。区分度取预测是/否的二元熵乘以有效预测占比，
仅为估计。预测缺失时该项记零，少于两个假设时只用后两项并归一化。
新颖性为 1 减去与历史问题的最大字符二元组 Jaccard 相似度。
历史相似度达到 0.85 则过滤，候选之间重复时优先保留高分项。文本去重无法覆盖所有同义表达。
selection_trace 仅供事后分析，包含候选、得分、过滤原因、被选问题、反馈或回退原因。

## 从项目根目录运行

~~~powershell
python -m unittest discover -s tests -v
python -u -m src.game --player gpt35 --host gpt4 --language Chinese --max_turns 20 --number_control 50 --clues_mode zero --enable-selection --num-candidates 4 --offline
~~~

以下命令使用 .env 的 gpt35 玩家和 gpt4 主持人并产生真实费用。先核对两端与基线报告一致。
中断后重复同一命令，已保存题目会跳过，未保存题目从头运行。

~~~powershell
python -u -m src.game --player gpt35 --host gpt4 --language Chinese --max_turns 20 --number_control 50 --clues_mode zero --enable-selection --num-candidates 4 --output data/results/live/selection_k4_zh50.json
python -m scripts.summarize_selection data/results/live/selection_k4_zh50.json --output data/results/live/selection_k4_zh50_summary.json
~~~

汇总脚本也接受原始基线逐题 JSON。重复率、完全重复率、无关率的分母都是实际提问总数，
回退率分母为选择器调用总数（包括主动答题，不含强制作答）。重复率包含完全重复。
使用相同参数比较不同组，核对 completed 和 valid。离线固定回复不用于计算效果。
修改算法或提示词时递增 VERSION 并换输出路径。
