# 可扩展协作业务流程验证基准

本目录复用论文异常检测实验的六档参与方/消息流规模，并为协作流程验证增加排他块、并行块、跨参与方链式依赖和性质局部性维度。

| 规模 | 参与方 | 消息流 | 活动 | 排他块 | 并行块 | 链边 | 业务约束 |
|---|---:|---:|---:|---:|---:|---:|---:|
| scale_01 | 5 | 12 | 27 | 1 | 1 | 1 | 10 |
| scale_02 | 7 | 20 | 46 | 2 | 2 | 2 | 10 |
| scale_03 | 9 | 32 | 74 | 3 | 3 | 4 | 10 |
| scale_04 | 12 | 48 | 110 | 4 | 4 | 6 | 10 |
| scale_05 | 16 | 72 | 162 | 5 | 5 | 8 | 10 |
| scale_06 | 20 | 96 | 214 | 6 | 6 | 10 | 10 |

每个 `collaboration.bpmn` 内嵌五类 ConDec 约束的正、负对照各一条：响应存在、共存、响应、前置和后继。约束位置覆盖参与方内、相邻消息端点、排他分支敏感及跨参与方长距离关系。`constraints.json` 保存预期真值、局部性和说明，`manifest.json` 保存全部规模配置和 SHA-256 摘要。

## 复现

```powershell
python scripts\generate_verification_benchmark.py
python -m unittest discover -s tests -v
python scripts\benchmark_verification_reduction.py --warmups 2 --repetitions 20
python scripts\benchmark_real_cases.py --warmups 2 --repetitions 20
python scripts\benchmark_qingdao_resource_limited.py --timeout-seconds 180
```

规模实验采用每档 2 次预热、20 次配对重复、平衡随机执行顺序和固定随机种子 20260810。结果写入 `results/verification_reduction`，包括 JSON/CSV 汇总、逐次原始数据、LPS/PBES/LTS 指标以及每条性质对应的可审计缩减模型。八个常规论文案例采用相同重复设计，复杂青岛港案例采用每个工具阶段 180 s 的资源边界，结果写入 `results/verification_real_cases`。

基准适用前提为结构化、有限、无环流程，活动标签在验证范围内唯一，消息端点无歧义。越界输入由缩减器显式拒绝。
