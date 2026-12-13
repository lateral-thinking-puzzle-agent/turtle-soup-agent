# LatEval baseline 运行结果

核验日期：2026-12-12。已完成中文题库前 50 道（ID 0–49），无重复记录，50 道均为真实 API 调用且具有有效主持人评分。

## 实验配置

- Player：DeepSeek 官方 `https://api.deepseek.com`，请求 `deepseek-v4-flash`，服务端返回模型名 `deepseek-flash`。
- Host 与覆盖率评测：`https://api.icloud99.cn/v1`，请求与返回模型名均为 `gpt-5.6-terra`；返回名称为服务商标识，未独立核验其底层模型。
- 中文前 50 题，zero 线索模式，最多 20 轮交互，上限后强制作答。原始 Player 流程，未加入结构化记忆或候选问题优化。
- Player temperature=0.9、top_p=0.95；Host 与额外评测 temperature=0.3、top_p=0.7。
- 每题单次实验；网络中断后续跑。已完成题目跳过，未完成题目重新开始。

## 汇总结果

| 指标 | 结果 |
|---|---:|
| 已完成 / 计划题数 | 50 / 50 |
| 有效主持人评分 | 50 / 50 |
| 成功题数（主持人给 5 分） | 26 |
| 成功率 | 52% |
| 平均主持人评分 | 4.14 / 5 |
| 平均提问次数 | 11.66 |
| 平均提问线索覆盖率 | 78.30% |
| 平均答案线索覆盖率 | 76.27% |
| 已保存记录中的 API 调用数 | 1,462 |
| 输入 Token | 3,112,248 |
| 输出 Token | 485,014 |

Token 统计包含已完成题目的 Player、Host 和额外评测调用，不包含接口探测、失败请求以及断连后丢弃的未完成题目调用，因此实际服务商账单可能更高。未根据定价估算费用。

成功率由 Host 主观评分决定，与答案线索覆盖率不完全一致。结果属于这一组服务与模型配置下的单次 baseline，不代表论文历史模型数值，也尚不能证明后续方法是否改进。

## 本地记录

- 完整问答与每题指标：`data/results/live/baseline_deepseek_v4_flash_gpt56terra_20261210.json`
- 机器可读汇总：`data/results/live/baseline_summary_20261212.json`
- 最后续跑日志：`data/results/live/baseline_resume2.stdout.log`

结果目录已被 Git 忽略；本报告不含密钥。后续对比应固定相同题集、Host、生成参数及评测标准。
