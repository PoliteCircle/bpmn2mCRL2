# 全模型与性质相关缩减模型对比结果

本目录由下列命令生成：

```powershell
python scripts\benchmark_verification_reduction.py --repetitions 5
```

- `verification_reduction_results.json` 保存六档规模的逐次分阶段计时、逐约束真值、
  全模型规模以及每个缩减模型的规模；
- `verification_reduction_summary.csv` 保存论文表格使用的汇总指标；
- `reduced_models/<scale>/<constraint>/behavior.rpst` 是约束对应的参与方流程树与
  消息流；
- `specification.mcrl2` 是该缩减行为生成的可复核 mCRL2 规范；
- `reduction.json` 记录性质字母表、保留活动、保留原因、局部化发送端和保留消息流。

两条验证路径均从原始 BPMN 开始独立计时。全模型路径构造并线性化一个模型，
供 8 条性质共享；缩减路径从同一扩展全局行为为每条性质分别构造并线性化一个
`C_phi`。奇偶重复交替执行顺序。显式 LTS 生成只用于统计状态和迁移数，不计入
端到端验证时间。

本次正式实验每档重复 5 次。每条路径共完成 240 次判定，缩减前后 240 对结果
全部一致，并分别与预设真值 240/240 匹配。
