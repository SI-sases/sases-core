# 节点编辑器聊天可观测性（2026-12-31）

## 改动

- `POST /node-graphs/{graph_uid}/chat/main` 现在返回真实 `ops`，不再固定 `ops: []`。
- SSE `chat/main/stream` 新增：
  - `status.applied`：实际应用的节点图修改数量；
  - `trace`：`ops` 数量、`graph_changed`、图版本、最终状态、总耗时；
  - 原有 `status.planning`、`status.finalizing`、`result` 保持兼容。
- `static/modules/chat_transport.js` 透传 `trace` 事件，移动端静态副本同步。

## 真实测试

临时图发送“添加一个立方体”：

```text
result_ops = 3
graph_changed = true
SSE = status.planning
      status.applied ("已应用 3 个节点图修改…")
      status.finalizing
      trace (ops=3)
      result
```

测试图已清理，未保留到用户节点图列表。

## 边界

- 仍是阶段/操作 trace，不是逐 token 文本流。
- 不改变节点规划器、工具权限或图修改执行逻辑；只补齐已执行修改的返回与事件。
