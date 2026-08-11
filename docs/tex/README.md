# 论文第 5.5 节与第 8.3 节 TeX 优化稿

本目录中的两个 `.tex` 文件是可直接替换到论文对应位置的正文片段，不包含文档类和导言区：

- `chapter5_5_property_directed_reduction_optimized.tex`：替换第 5.5 节“使用扩展会话类型缩减验证复杂度”；
- `chapter8_3_collaboration_verification_optimized.tex`：替换第 8.3 节“协作业务流程验证的多场景案例验证”。

优化稿保持原论文目录结构：第 5.5 节仍包含 3 个小节，第 8.3 节仍包含 3 个小节。公式、表格和算法均使用 `\label`/`\ref` 自动编号，不写死“表 8-x”或“式（5.x）”。

## 依赖

论文现有导言区已经使用以下宏包，优化稿沿用这些依赖：

```tex
\usepackage{amsmath,amssymb}
\usepackage{graphicx}
\usepackage{booktabs,tabularx,array}
\usepackage[ruled,vlined,linesnumbered]{algorithm2e}
\usepackage{listings}
\usepackage{url}
```

## 数据核对来源

- 规模实验：`results/verification_reduction/verification_reduction_results.json` 与 `verification_reduction_summary.csv`；
- 常规实际案例：`results/verification_real_cases/real_case_results.json` 与 `real_case_summary.csv`；
- 复杂青岛港案例：`results/verification_real_cases/qingdao_port_resource_limited.json`；
- 算法行为与适用边界：`property_reduction.py`、`trace_semantics.py` 和对应单元测试。

稿件只讨论论文原有的五类 ConDec 业务约束，不包含上一轮讨论的其他性质版本。
