# 排他网关下“必然响应/可能响应”验证结果

## 1. 示例结构

该示例完全位于新增目录中，不依赖对既有案例文件的修改。

```text
Coordinator: Start -> Prepare_request -> A: Send_request -> End
                                             |
                                             | request message
                                             v
Executor:    Start -> Receive_request -> XOR
                                      +-------> B: Approve_request ----+
                                      +-------> C: Reject_request  ----+-> End
```

业务约束为响应约束 `response(A, B)`：发送请求后应当得到批准。

## 2. 两种性质公式

| 版本 | mCRL2 模态 μ 演算公式 | 精确含义 |
|---|---|---|
| 必然响应 | `[true*.Send_request](mu X.([!Approve_request]X && <true>true))` | 对每次 `Send_request`，所有最大后续执行都必须最终出现 `Approve_request` |
| 可能响应 | `[true*.Send_request]<true*.Approve_request>true` | 对每次 `Send_request`，至少存在一条后续执行能够到达 `Approve_request` |

可能版本并不是把最外层的“每次 A”弱化掉。外层仍使用盒模态 `[true*.A]` 检查每个可达的 A；仅将 A 之后的延续要求由“所有延续最终到达 B”改为“存在一条延续能够到达 B”。

## 3. 两条排他分支

| XOR 分支 | 从 LTS 枚举出的完整最大轨迹 | 单轨迹上的 `response(A,B)` |
|---|---|---:|
| 批准 | `Prepare_request, Send_request, Receive_request, Approve_request` | TRUE |
| 拒绝 | `Prepare_request, Send_request, Receive_request, Reject_request` | FALSE |

拒绝分支证明 B 不是必然发生，因此必然性质不成立；批准分支证明 B 仍然可达，因此可能性质成立。

## 4. 模型检测结果

验证链为 `BPMN -> 过程树 -> mCRL2 -> LPS -> PBES -> pbes2bool`；同时通过 `lps2lts` 得到含 5 个状态、5 条迁移的完整 LTS，并从中枚举出上表两条最大执行轨迹。

| 性质 | pbes2bool 结果 | 解释 |
|---|---:|---|
| 必然响应 | **FALSE** | 排他网关允许选择拒绝分支，存在 A 后不发生 B 的执行 |
| 可能响应 | **TRUE** | 排他网关也允许选择批准分支，A 后存在能够发生 B 的执行 |

因此，组合反馈 `必然 = FALSE、可能 = TRUE` 应解释为：**目标活动不是流程保证，但仍具有可达性；问题来自分支选择，而不是目标活动完全不可执行。** 这比只返回必然性质的 `FALSE` 能向协作参与方提供更精确的决策信息。

机器可读结果见 `verification_results.json`，两份实际送入 mCRL2 工具链的性质见 `model/must_response.mcf` 和 `model/may_response.mcf`。
