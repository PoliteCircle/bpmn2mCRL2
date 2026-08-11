# 排他网关下“必然响应/可能响应”示例

该目录是独立示例，不修改既有实验。协作包含两个参与方：

1. `Coordinator` 先准备，再执行 `Send_request`（活动 A）并发送请求消息；
2. `Executor` 执行 `Receive_request`，随后通过排他网关二选一；
3. 批准分支执行 `Approve_request`（活动 B）；
4. 拒绝分支执行 `Reject_request`（活动 C）。

业务约束为 A 到 B 的响应约束。示例同时验证：

- 必然响应：每次 A 后，所有后续最大执行都必须最终发生 B；
- 可能响应：每次 A 后，至少存在一条后续执行能够最终发生 B。

预期结果是必然响应为 `FALSE`，可能响应为 `TRUE`。运行命令：

```powershell
python scripts\demo_possible_response.py
```

结果写入 `results/possible_response_example`。
