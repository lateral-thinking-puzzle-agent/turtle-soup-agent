# 五连否按需记忆首次在线续跑

从 DeepSeek 官方 50 题基线中排除未交卷的 ID 20，选择还有提问预算的 23 道五连否触发题。另 26 道未触发题未重跑。复用 277 轮公开问答，逐题核对双方历史。AutoDL 返回 DeepSeek-V4-Flash-0731，沿用 Player none、Host high。仅启用按需记忆，不做候选投票。服务商和采样变化会影响对比。

| 23 道配对题 | 历史基线 | 本次续跑 |
| --- | ---: | ---: |
| 总分 | 49 | 51 |
| 均分 | 2.13 | 2.22 |
| 满分 | 4 | 4 |
| 平均提问 | 19.61 | 18.74 |

全部交卷有效，10 升、5 平、8 降。ID 7 从 0 升至 5，ID 33 从 5 降至 0。41 次记忆更新中 34 次成功，4 次达到输出上限，3 次内容校验失败。ID 13、25、35 全程未收到记忆，合计仍增加 5 分。其余 20 题合计下降 3 分。这是按运行结果分组的描述，无法据此估计记忆的因果作用。建议保持默认关闭，下一轮用同服务商、相同前缀的无记忆续跑做对照。

记录到 464 次 API 调用，输入 488801 tokens，输出 366962 tokens，含评分和覆盖率评估。原始逐题日志仅保存在本地 data/results/live/streak_autodl_r1。逐题数字见 [CSV](streak-autodl-r1.csv)。

复核本地数据可运行以下命令。

    python -m scripts.report_streak data/baselines/deepseek_nothink_host_high_baseline_zh50_20261215.json data/results/live/streak_autodl_r1

原续跑命令增加 --allow-provider-change 才允许不同的 HTTPS 接口，仍校验模型和思考强度。每题使用 --memory-only --only-id N 并写入独立文件 id_N.json。
