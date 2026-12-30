# 工具、节点与 MCP 注册契约

日期：2026-12-31
适用：SASES 主 AGI、子 AGI、Harness 工具、节点、MCP 服务器、外部控制 SASES 的其他 AGI。

## 1. 核心规则

1. **先注册，再使用。** 任何新工具、节点或 MCP 能力，造出来的同时必须完成注册、分类、权限、说明和测试；不允许“先生成、后补位置”。
2. **默认最小暴露。** 新 Harness 工具未声明 `tier` 时默认 `extension`；新节点默认 `user/private`、不自动进官方、不自动成为主 AGI 重点详情。
3. **禁止全量注入核心提示词。** 新增能力不得直接追加到 `agent_loop`、commander、planner 的全量工具/节点列表。走检索、按需发现或动态 schema 加载。
4. **核心升级必须显式审批。** `tier=core`、official node、核心工具列表属于管理员版本化变更，必须有回归验证和 token 预算证明。

## 2. Harness 工具

`harness_modules/<id>/manifest.json` 至少需要：

```json
{
  "id": "example.tool",
  "name": "工具名",
  "description": "一句话说明；写清楚能力、边界和必要参数",
  "tier": "extension",
  "category": "general",
  "aliases": [],
  "params": {},
  "permissions": [],
  "risk": "read"
}
```

- `tier`：`core` 或 `extension`；未声明默认 `extension`。
- `core` 只能由管理员评审；新工具不得为了“能被调用”写成 core。
- `description` 控制在必要范围；长参数和小众说明放在工具响应或 `search_tools` 检索中。
- 工具必须提供实际 handler、错误处理和权限；不能只写 manifest。
- 现有 56 个核心工具通过兼容列表保留；新工具不在兼容列表中即进入 extension 路径。
- agent/subagent 候选池是完整工具池，但初始只按目标给核心+相关；其他工具通过 `search_tools` 动态补 schema。

## 3. 节点

- 新节点必须通过 `node_catalog_service` 注册：`node_uid`、标题、分类、端口、配置字段、输出类型、风险与预览方式。
- AGI 自造节点默认 `scope=user`、`visibility=private`，不自动成为 official，不自动发布。
- 节点规划器使用“压缩索引 + 目标检索详情”；不能把新节点的完整规格追加进每一轮 prompt。
- 官方节点只有管理员版本化升级后进入 official；发布到智维空间是额外审核/质押流程，不等于注册。
- 节点产物预览必须不依赖发布；未发布时也应能从运行结果预览。

## 4. MCP 与外部 AGI

- MCP 工具命名必须是 `mcp.<server_id>.<tool>`，并带服务器清单、描述、输入 schema、风险/权限与归属。
- MCP 工具默认 `extension`，不允许批量变成 core。
- SASES 对 MCP 工具做目标限流；默认最多 8 个 schema（`SASES_MCP_TOOL_LIMIT` 可调），不整服务器全量注入。
- 外部 AGI 控制 SASES 只能调用已注册、已授权的 MCP/HTTP 入口（如任务提交、查询），不得直接写内部 prompt、工具注册表或核心列表。
- 外部 MCP 服务器应提供有界工具集；服务器扩展工具数量时，先更新注册清单、分类和 token 预算，再启用。

## 5. 创建完成后的强制验收

新能力交付前必须确认：

- [ ] ID 唯一，归属与分类明确；
- [ ] manifest/节点注册字段完整；
- [ ] 默认 tier/scope 正确，未新增全量注入；
- [ ] 动态检索或按需发现可用；
- [ ] 权限、审批、可见性没有被绕过；
- [ ] 至少一个真实调用/真实浏览器验证；
- [ ] 记录 token 影响和回归用例。

## 6. 当前审计（2026-12-31）

- Harness 工具：67 个；原有 56 个核心工具保留；11 个 extension。
- 65 个旧 manifest 原本未写 `tier`，依赖默认 `core`；现已改为：
  - 未声明 tier 的旧工具按兼容清单保留核心；
  - 新造工具默认 extension；
  - agent/commander/fast_agent 候选池改为全工具箱，初始仍只注入核心+相关；
  - MCP 工具按目标限流。
- 节点：新节点默认 user/private；节点规划器为“详情检索 + 压缩索引”。
- 类似待优化点：
  - `agi/planner.py` 旧固定工具表仍为 59 个工具，需要改为检索/按需；
  - `supervisor/decider` 等其他辅助路径仍需持续审计；
  - 大节点图上下文仍可能达到 12,000 字符，后续应改为节点摘要/边摘要；
  - 管理员 DSH 长会话与 SASES 单用户请求成本必须分开治理。
