# P1-2 手机本地完整 agent：依赖审计记录

## 目标

手机端在离线状态也能运行完整 `agent_loop`，而不是 `chat_reply` 单次回复。
审计由本地 SASES 主 AGI 执行，只读、未修改文件。

## 执行记录

| run | 范围 | 结果 |
| --- | --- | --- |
| 1162 | 第一轮依赖审计，8 步 | 顶层 8 个模块缺失；`tool_gateway` 需 `core/harness_models`，`swarm.llm_parser` 需 `core/config` + `openai`；12 个模块未展开 |
| 1163 | 第二轮依赖审计，12 步 | 15 个模块与 2 个新增模块的直接依赖已核对；S0–S7 阶段建议形成；仍受预算截断 |
| 1164 | 补充 import 面/符号/表名，8 步 | `core/config` 纯标准库；`harness_loader` 只需 `harness_models`；mobile `security.py` 已具备 `decrypt_api_key`/`normalize_provider`；确认 4 个桌面模块和 2 张表；剩 5 个表名与 `agi/tools` 位置 |
| 1165 | S1 首次执行，10 步 | 只读调查，未写入；预算截断 |
| 1166 | S1 机械复制，6 步 | 7 个纯模块已写入 mobile；py_compile 与逐模块 import 通过（本地主 AGI 运行仍标记 waiting_user） |
| 1167 | 最后表名/工具路径审计，6 步 | 补齐 `agent_compact`、`incident_service`、`ops_inspection_service` 表名；纠正 `agi/tools` 是 `agi/tools.py` 且存在；剩 `mcp_client`/`model_runtime` 表名与 `agi/tools.py` 依赖面 |
| 1168 | 表名与工具 registry 审计，5 步 | `mcp_client` → `mcp_servers`/`mcp_tools`；`model_runtime` → `model_configs`；管理员补读 `agi/tools.py`：只依赖标准库，`ToolRegistry`/`build_default_registry` 存在，但工厂 import 桌面工具模块，不能原样复制 |
| 1169 | S2 首次执行，10 步 | 只做定位/规划，未写入；预算截断 |
| 1170 | S2 机械复制，5 步 | `agent_memory.py`、`todo_service.py` 已写入 mobile；mobile `core/db.py` 原有 5 张表，无需迁移；py_compile/import 通过（运行状态仍 `waiting_user`） |
| 1171 | S3 移植+迁移，12 步 | `agent_compact.py`、`incident_service.py` 写入; `core/db.py` 新增 `agent_incidents`/`agent_retry_guard`/`execution_attempts`；py_compile/import 通过（运行状态仍 `waiting_user`） |
| 1172 | S4a import 链，10 步 | 复制 `agent_loop.py`、`tool_gateway.py`、`swarm/prompts.py`、`config.py`；未写 harness_models/llm_parser/init |
| 1173 | S4a 收尾，8 步 | 写入 stdlib `harness_models.py`、`swarm/__init__.py`；未写 `llm_parser.py`；管理员补 provider 占位与 `主AGI.md` 后 import 通过 |
| 1174 | S4b1 provider 适配，12 步 | 写入 `llm_parser.py`、`llm_client.py`、`model_runtime.py`；管理员 mock HTTP 验证 POST /v1/chat/completions 与 tool_calls/usage 通过；agent_loop import 通过 |

## 已确认的依赖分类

- 纯 Python 模块（7）：`token_meter`、`tool_pruner`、`run_control_service`、`task_result`、`tool_visibility`、`run_context`、`agent_policy`。
- 第三方包（3）：`openai`（`swarm/llm_parser`）、`httpx`（`model_runtime`）、`pydantic`（`core/harness_models`）。
- 需 DB（7）：`agent_memory`、`todo_service`、`agent_compact`、`incident_service`、`ops_inspection_service`、`mcp_client`、`model_runtime`。
- 需桌面/子进程（4）：`syntax_service`（subprocess）、`mcp_client`（subprocess+线程）、`harness_runtime`（依赖 harness_loader 与外部 harness 模块目录）、`agi/tools.py`（纯 stdlib 注册表类，但 `build_default_registry()` 直接 import `fs_tools`、`shell_tools`、`web_tools` 等桌面工具，不能原样复制）。
- 手机端必须具备自己的工具注册表/降级桩，不能把桌面 `build_default_registry()` 直接装进 APK。
- 新增模块：`core/config` 纯标准库；`core/harness_loader` 只需 stdlib + `harness_models`；mobile `core/security.py` 已有 `encrypt_api_key`/`decrypt_api_key`/`normalize_provider`。
- 已确认 DB 表：`agent_messages`、`agent_summary`、`agent_goals`、`users`（agent_memory），`agent_todos`（todo_service），`agent_incidents`、`agent_retry_guard`、`execution_attempts`（incident_service），`ops_inspections`、`ops_findings`（ops_inspection_service），`mcp_servers`、`mcp_tools`（mcp_client），`model_configs`（model_runtime）。`agent_compact` 使用 `agent_summary` 与 `agent_messages`。

## 接入点（主 AGI 报告）

- provider 接入点 2 处；
- tool 接入点 3 处，另有 4 个降级桩；
- 计划回滚开关：`SASES_MOBILE_AGENT_LOOP`。

## 审计闭环状态

已完成：

- 15 个 agent_loop 依赖模块与 2 个新增模块的直接依赖；
- 所有已识别 DB 表名；
- `core/config`、`harness_loader`、`agi/tools.py` 的 import 面；
- mobile `security.py` 所需符号确认。

剩余实现风险（不属于审计缺口）：

- `agi/tools.py` 的工厂不能直接用，手机端需自建工具注册表/降级桩；
- `syntax_service`、`mcp_client`、`harness_runtime` 涉及桌面 subprocess/线程/外部目录；
- 本地主 AGI 的完整报告仍因多次预算截断标记 `partial`。

## S1 已落地

本地主 AGI（run 1166）将以下 7 个文件复制到
`mobile/android/app/src/main/python/core/services/`：

- `agent_policy.py`
- `run_context.py`
- `run_control_service.py`
- `task_result.py`
- `token_meter.py`
- `tool_pruner.py`
- `tool_visibility.py`

管理员验收：

```text
py_compile: 0
IMPORT_OK
```

提交：

```text
私有仓 b2065bd8 feat: port pure agent-loop modules to mobile (S1)
公开仓 d8b44f2 feat: port pure agent-loop modules to mobile (S1)
```

提示：`agent_loop` 尚未装配，`SASES_MOBILE_AGENT_LOOP` 未启用，本阶段不构建/发布 APK。

公开仓事故：S1 同步时带入了含 HZ 字面量的边界测试，preflight 阻断；已从公开仓移除该测试，当前 preflight 通过（公开 HEAD `e968ef3`）。

## S2 已落地

本地主 AGI（run 1170）机械复制：

- `agent_memory.py`
- `todo_service.py`

到 `mobile/android/app/src/main/python/core/services/`。

发现：mobile `core/db.py` 已经包含 `agent_messages`、`agent_summary`、`agent_goals`、`agent_todos`、`users`，S2 无需新增迁移。

管理员验收：

```text
py_compile: 0
IMPORT_OK
```

提交：

```text
私有仓 5c8406e9 feat: port DB conversation/todo services to mobile (S2)
公开仓 617253e feat: port DB conversation/todo services to mobile (S2)
```

## S3 已落地

本地主 AGI（run 1171）复制：

- `agent_compact.py`
- `incident_service.py`

并在 mobile `core/db.py` 中新增：

- `agent_incidents`
- `agent_retry_guard`
- `execution_attempts`

管理员验收：

```text
py_compile: 0
IMPORT_OK
```

提交：

```text
私有仓 a777c9f0 feat: port compact/incident services and DB tables to mobile (S3)
公开仓 da1510f feat: port compact/incident services and DB tables to mobile (S3)
```

S1-S3 休眠模块已随正式版本同步：

```text
APK: 1.25.74（versionCode 100）
HZ: .109
HZ health commit: 1a6dc5bd
```

未启用 `SASES_MOBILE_AGENT_LOOP`，未装配 agent_loop。

## S4 预检

`core/tool_gateway.py` 依赖 `core.harness_models.ToolInvokeResponse`；`core/harness_models.py` 使用 pydantic。
`core/services/swarm/llm_parser.py` 依赖 `openai` 和 `core.config`。mobile `build.gradle` 当前没有 pydantic/openai。

因此 S4 不能机械复制 agent_loop；需要选择：
- 为 mobile 提供 stdlib 兼容的 `harness_models` 与 provider 适配；或
- 增加并验证 Android 可用的 pydantic/openai 依赖。

### 依赖可行性测试（负结果）

临时在 Chaquopy 加入 `openai==3.13.0`、`pydantic==2.13.5` 构建：

```text
openai 需要 jiter>=0.16.0
ERROR: No matching distribution found for jiter<1,>=0.16.0
BUILD FAILED
```

`jiter` 是原生扩展，当前 Chaquopy/Android 无可用发行版。构建失败在 `jiter`，pydantic 未能进入验证；pydantic 2 的 `pydantic-core` 也有同类原生依赖风险。

已回滚 `build.gradle` 依赖改动；没有发布新 APK/HZ。S4 采用 stdlib 兼容 shim 路线：自建 `harness_models` 与 OpenAI/Ollama 兼容 provider client，继续不启用开关。

## S4a 已落地：mobile 可 import agent_loop

本地主 AGI（run 1172/1173）复制/创建：

- `core/services/agent_loop.py`
- `core/tool_gateway.py`
- `core/config.py`
- `core/harness_models.py`（stdlib，不依赖 pydantic）
- `core/services/swarm/prompts.py`
- `core/services/swarm/__init__.py`
- 管理员补 `core/services/swarm/llm_parser.py` provider 占位 + `主AGI.md`

验收：

```text
py_compile: 0
IMPORT_OK True
PROVIDER_STUB_FAILS_CLOSED mobile provider not implemented
```

- `client.chat.completions.create` 调用明确抛错，不伪造；
- NODE_ID 默认从 `node-A` 改为 `mobile`，避免客户端写入开发节点名；
- `agent_loop` 仅 import 通，`run()` 仍未启用/未调用；
- 本阶段不构建/发布 APK。

提交：

```text
私有仓 95fe9e22 feat: make agent_loop importable on mobile with stdlib shims (S4a)
公开仓 482f5c6 feat: make agent_loop importable on mobile with stdlib shims (S4a)
```

## S4b1 已落地：httpx provider client

本地主 AGI（run 1174）替换 provider 占位，新增：

- `core/services/swarm/llm_parser.py`：OpenAICompatClient 入口、refresh_model、_call_llm；
- `core/services/swarm/llm_client.py`：httpx client，读取 mobile primary model；
- `core/services/model_runtime.py`：provider endpoint 映射。

管理员验收（本地 mock HTTP，无真实网络）：

```text
py_compile: 0
IMPORT_OK True
MOCK_LLM_OK /v1/chat/completions
```

覆盖：

- messages、tools 请求体；
- choices[0].message.content / tool_calls / usage 响应；
- qwen=兼容端点，zhipu=bigmodel，claude=anthropic；custom 必须显式 http(s) base_url；
- api key 经 mobile security.decrypt_api_key / normalize_provider；
- local/ollama 使用 node_url + /v1；不使用 openai/pydantic 包。

提交：

```text
私有仓 d6743718 feat: add httpx mobile provider client (S4b1)
公开仓 cb86917 feat: add httpx mobile provider client (S4b1)
```

本阶段仍未启用 agent_loop，未构建/发布新 APK。

## S4b2a 已落地：mobile harness runtime shell

管理员补齐：

- `core/harness_runtime.py`：空工具注册表；`list_tools()` 返回 `[]`；调用未实现工具时明确抛错；
- `core/services/fast_agent.py`：提供 `_tool_schemas()` 需要的 `tool_schema`。

验收：

```text
SCHEMAS_OK ['ask_user_question']
```

说明：

- `agent_loop` 已能枚举工具 schema；
- `ask_user_question` 为内置；其他手机设备工具尚未注册；
- 浏览器工具桥因 mobile 无 `agi` 包被捕获，不影响流程；
- 未启用 `SASES_MOBILE_AGENT_LOOP`，未发布 APK/HZ。

提交：

```text
私有仓 746b3d69 feat: add mobile harness runtime shell and fast_agent schema helper (S4b2a)
公开仓 c2e0f26 feat: add mobile harness runtime shell and fast_agent schema helper (S4b2a)
```

S4a-S4b2a 休眠模块已随正式版本同步：

```text
APK: 1.25.75（versionCode 101）
HZ: .110
HZ health commit: 1e0701c4
```

仍未启用 `SASES_MOBILE_AGENT_LOOP`。

## S4b2b 已落地：离线入口接线（最初默认关闭；现已默认开启，见“默认启用”）

`local_core.chat_reply` 新增：

```text
SASES_MOBILE_AGENT_LOOP=1
  → agent_loop.run(..., max_steps=16, budget_tokens=200000, multi_agent=False)
  → 成功保存回复，mode=offline_agent_loop
  → 空结果/异常返回结构化错误
默认 0（当时）：保持 E_OFFLINE_AGENT_UNAVAILABLE；后续已改为默认 1，见“默认启用”
```

管理员用临时 `SASES_DB_PATH` + fake `agent_loop.run` 集成测试：

```text
mode offline_agent_loop
status completed
reply PONG
messages [('user','ping'), ('assistant','PONG')]
OFFLINE_WIRING_OK
```

提交：

```text
私有仓 e409bdce feat: wire mobile offline chat to agent_loop behind flag (S4b2b)
公开仓 b95e338 feat: wire mobile offline chat to agent_loop behind flag (S4b2b)
```

尚未注册手机工具；真实 provider/外网未在此集成测试中验证。

## S4b2c 已落地：真实手机 bridge 工具

Java：

- `SasesMobileControlBridge` 构造从 `Activity` 改为 `Context`，MainActivity 传 Activity 兼容；
- `launchApp` 保留 `FLAG_ACTIVITY_NEW_TASK`；
- JSON 字段 `activityName` 保持；
- 授权/控制开关/敏感页拦截仍由原 bridge/service 逻辑执行。

Python `harness_runtime` 注册 9 个手机工具：

```text
mobile.state / mobile.snapshot / mobile.tap_node / mobile.set_text /
mobile.key / mobile.launch_app / mobile.scroll / mobile.long_press / mobile.swipe
```

验收：

```text
SCHEMAS [...mobile.tap_node..., ask_user_question]
MOBILE_TOOLS_OK
```

fake bridge 测试：

- mobile.state 成功；
- mobile.tap_node 成功；
- mobile.launch_app 返回 blocked 时映射为失败；
- APK 构建成功（Java 编译通过）。

未做真实手机设备实测；本阶段未发布新 APK/HZ。

提交：

```text
私有仓 66f11f73 feat: register real mobile bridge tools in harness runtime (S4b2c)
公开仓 405eab2 feat: register real mobile bridge tools in harness runtime (S4b2c)
```

S4b2b/c 已随正式版本同步：

```text
APK: 1.25.76（versionCode 102）
HZ: .111
HZ health commit: 6effcdde
```

APK 内 `app.imy` 已确认含 `SASES_MOBILE_AGENT_LOOP` 与 `mobile.tap_node`。当时默认开关仍关闭（后续已默认开启）。

## S4b2b 离线端到端（mock provider）

管理员用临时 `SASES_DB_PATH`、配置 custom provider 指向本地 mock HTTP，并开启 `SASES_MOBILE_AGENT_LOOP=1`：

```text
chat_reply → agent_loop → provider client → mock /v1/chat/completions
mode=offline_agent_loop
status=ok
reply=PONG
tools=13（9 个 mobile.* + browser_* + ask_user_question）
```

这是真实 agent_loop 链路（未 monkeypatch loop），但仍使用 mock provider，不是真实外网模型。

同时观察到非致命缺模块警告：

```text
ops_inspection_service / skill_service / memory_service /
delegation_policy_service / agent_context / steering_service
```

agent_loop 仍完成回复；这些属于 P1-2 后续补齐项。

## S4b3 已落地：可选运行时模块

补齐 7 个模块：

```text
ops_inspection_service / skill_service / memory_service /
delegation_policy_service / steering_service /
personality_service / chat_event_service
```

验收：

```text
py_compile + import: OK
离线 E2E mock: mode=offline_agent_loop, reply=PONG
```

剩余运行时警告仅：

```text
agent_context → 依赖 project_service → local_embedding
```

本轮未强行移植该依赖链；agent_loop 仍能完成回复。没有发布新 APK/HZ。

提交：

```text
私有仓 f44881ef feat: add mobile agent loop optional runtime modules (S4b3)
公开仓 604dcc7 feat: add mobile agent loop optional runtime modules (S4b3)
```

## S4b4 已落地：上下文依赖链

补齐：

- `agent_context.py`
- `project_service.py`
- `local_embedding.py`

验收：

```text
py_compile + import: OK
E2E: mode=offline_agent_loop, reply=PONG
```

运行时告警已消除；只剩预期的 embedding 降级提示：

```text
[LocalEmbedding] Missing deps, fallback to API mode
```

`local_embedding` 在没有 ONNX/transformers 时不会伪造模型，后续可用 API 语义检索或补齐移动端依赖。

提交：

```text
私有仓 047b006e feat: add mobile agent context and project runtime (S4b4)
公开仓 b06a028 feat: add mobile agent context and project runtime (S4b4)
```

S4b3/b4 已随正式版本同步：

```text
APK: 1.25.77（versionCode 103）
HZ: .112
HZ health commit: 359592ff
```

APK 内 `app.imy` 已确认包含 agent_context / project_service / local_embedding / memory_service / skill_service。当时开关仍默认关闭（后续已默认开启）。

## 真实 provider 验收（S4b4 之后）

管理员用临时 DB 注入本机已有 DeepSeek 配置（密钥只在内存解密，不输出；临时 DB 用完删除），并开启 flag：

```text
chat_reply → agent_loop → DeepSeek
mode=offline_agent_loop
status=ok
reply=PONG
model=deepseek-v4-flash
tools=4（runtime tool pruning/selection）
```

结果：真实外网 provider 可用；未启用默认开关；未在手机真机上运行。

## 默认启用

`local_core.chat_reply` 的本地 agent_loop 开关已改为默认开启：

```text
SASES_MOBILE_AGENT_LOOP 未设置 → 使用本地 agent_loop
SASES_MOBILE_AGENT_LOOP=0 → 回滚到 E_OFFLINE_AGENT_UNAVAILABLE
```

管理员在不设环境变量的情况下用临时 DB + mock provider 复测：

```text
env_flag None
mode=offline_agent_loop
status=ok
reply=PONG
```

已发布：

```text
APK: 1.25.78（versionCode 104）
HZ: .113
HZ health commit: 35e90f6c
```

这是首个默认开启本地 agent_loop 的 APK；尚未在真机安装验证，仍可用环境变量 0 回滚。

## S4b5 已落地：离线附件上下文

新增 `core/services/mobile_attachments.py`，并在 `chat_reply` 的 agent_loop goal 追加同 turn 附件上下文：

- 文本文件读取前 5000 字；
- 图片通过 primary OpenAI-compatible provider 以 image_url 输入请求视觉描述；
- 图片过大/不存在/视觉失败时返回可见标记，不静默丢弃；
- 用户消息仍只保存原文，附件上下文只进入本轮 agent goal。

验收：

```text
ATTACHMENTS_CONTEXT_OK
ATTACHMENTS_E2E_OK
mode=offline_agent_loop
attach_in_provider=True
```

说明：最初结构用 fake `_vision_describe` 验证；随后用真实 DeepSeek 配置 + 红色测试 PNG 复测：

```text
[用户发了一张图片 red.png] 图片描述：画面为正方形，通体是均匀的纯红色，没有任何可见的物体、文字、图案或明暗变化。
contains_failure False
```

真实图片视觉路径可用；密钥未输出，临时文件和临时 DB 已删除。

提交：

```text
私有仓 0dfe7ca5 feat: carry mobile attachments into offline agent loop (S4b5)
公开仓 dfecd11 feat: carry mobile attachments into offline agent loop (S4b5)
```

S4b5 已随正式版本同步：

```text
APK: 1.25.79（versionCode 105）
HZ: .114
HZ health commit: 08995221
```

APK 内 `app.imy` 含 `mobile_attachments.pyc`。

## S4b6：真实 provider 暴露的工具名修复

真实 DeepSeek 图片+文字 E2E 首次失败：

```text
provider=deepseek 返回 HTTP 400
Invalid 'tools[0].function.name': ... ^[a-zA-Z0-9_-]+$
```

原因：`mobile.state` 等工具名含点，不符合 provider 函数名正则。

修复：

- 全部更名为 `mobile_state` / `mobile_snapshot` / `mobile_tap_node` 等；
- `_invoke_mobile` 兼容旧点形式；
- `_tool_schemas` 所有名称通过 `^[a-zA-Z0-9_-]+$` 校验。

修复后真实 E2E：

```text
mode=offline_agent_loop
status=ok
reply=红色
tools=13
IMAGE_TEXT_AGENT_E2E OK
```

真实工具调用 E2E（fake bridge，真实 DeepSeek）：

```text
calls=['mobile_state']
reply=STATE=connected
mode=offline_agent_loop
status=ok
REAL_TOOL_CALL OK
```

说明：provider 真实调用，Java bridge 由 fake 替代（无 Android 运行时），验证了模型确实选择并调用 `mobile_state`。同时出现非致命警告 `async_task_service` 缺失，工具路由回退后仍成功。

已发布：

```text
APK: 1.25.80（versionCode 106）
HZ: .115
HZ health commit: 232b1e4d
```

提交：

```text
私有仓 0854fe48 fix: use provider-safe mobile tool names
公开仓 b5b4dac fix: use provider-safe mobile tool names
```

## S4b7 已落地：问题/异步任务服务

补齐：

- `agent_question_service.py`
- `async_task_service.py`

验收：

```text
py_compile + import: OK
离线 E2E mock: mode=offline_agent_loop, reply=PONG
```

`async_task_service` 缺失告警消失。`agent_question_service` 使 agent_loop 可创建等待问题，但离线 H5 的 `/agent/questions` 回答端点与本地 run 恢复尚未接入；P1-1 的离线问题卡仍不完整。

提交：

```text
私有仓 5f6246ae feat: add mobile question and async task services (S4b7)
公开仓 ff64561 feat: add mobile question and async task services (S4b7)
```

S4b7 已随正式版本同步：

```text
APK: 1.25.81（versionCode 107）
HZ: .116
HZ health commit: dad10b11
```

APK 内已确认包含 question/async services。

## 真机安装与 P0-4 反向验收

用户反馈“没看到需要安装的入口”。管理员通过 adb 发起 1.25.81 安装，由手机系统安装确认完成（未绕过）：

```text
versionCode=107
versionName=1.25.81
```

随后真实 HZ controller 向手机入队 `agent.task`：

```text
command 261
running → completed
result: {"ok":true,"action":"agent.task","reply":"PONG"}
```

P0-4 桌面→手机反向链路首次真机通过。当前手机已绑定 HZ，在线聊天走 HZ 完整 agent；真机“无 HZ 绑定的本地离线 agent”尚未隔离验证，mobile_* bridge 的 Java 真机调用也尚未单独验证。

## 真机离线本地 agent 与 Java bridge 验收

在真机 1.25.81 上：

1. `/remote-hz/config` 临时 `enabled=false`（保留 token）；
2. adb reverse 暴露 host mock provider，临时添加本地模型；
3. 默认本地 agent 发送“只回复 PONG” → `mode=offline_agent_loop`, `status=ok`, `reply=PONG`；
4. 要求调用 `mobile_state`：
   - 真实 Java bridge 返回 `{'enabled': False, 'connected': False, ..., 'status': 'not_enabled'}`；
   - 严格 mock 在 tool 消息中确认该 JSON 后回复 `TOOL_STATE_OK`；
5. 删除临时模型，恢复 HZ `enabled=true`（token_present=true）。

未授权动作真机验证：

```text
mobile_tap_node
→ 真实 Java bridge 返回 E_UNAVAILABLE / accessibility service is not connected
→ mock reply TAP_BLOCKED
→ 临时模型删除、HZ 恢复
```

授权动作真机验证（用户已开启无障碍与控制授权）：

```text
mobile_launch_app(com.android.settings)
→ 真实 Java bridge 返回 {'ok': True, 'launched': 'com.android.settings'}
→ mock reply LAUNCH_DONE
→ 临时模型删除、HZ 恢复、SASES 重新拉到前台
```

UI 快照与 tap 真机验证：

```text
mobile_snapshot
→ enabled=True, connected=True, status=ok
→ 节点含“搜索设置项”等真实 Settings 节点

mobile_tap_node(text="搜索设置项")
→ {'ok': True, 'clicked': True, 'mode': 'action_click', 'text': '搜索设置项'}
→ mock reply TAP_OK
→ 临时模型删除、HZ 恢复、SASES 重新拉到前台
```

set_text / key 序列：

```text
tap 搜索设置项 → ok=true
mobile_set_text("搜索设置项","WLAN") → {'ok': True, 'set': True, ...}
mobile_key("back") → {'ok': True, 'performed': True, 'key': 'back'}
三步均 mock reply TOOL_OK；临时模型删除、HZ 恢复。
```

手势/长按真机验证：

```text
mobile_swipe → swiped=True, mode=gesture
mobile_scroll(view_id=dashboard_container, forward) → scrolled=True, mode=gesture
mobile_long_press("显示与亮度") → long_pressed=True,
  viewId=android:id/title, bounds=186,1667,966,1732
```

滚动后目标离屏时长按正确返回 `E_NODE_NOT_FOUND`；强制重启 Settings 到首页后长按成功。临时模型删除、HZ 恢复。

结论：

- 真机默认本地 agent 可运行；
- 未授权时设备动作被明确拒绝（E_UNAVAILABLE），没有绕过授权；
- 用户授权后 launch_app 真实执行成功；tap/输入等动作仍需逐一验收；
- 真机 Python→Java `SasesMobileControlBridge` Context 构造与 `mobile_state` 调用成功；
- 无障碍未开启时返回 `not_enabled`，不是伪造；
- HZ 用户登录未被清除；
- 实际 tap/launch 等授权动作、离线问题回答/run 恢复仍需真机验收。

## S4b8 已落地：手机离线附件上传与真机图片闭环

问题：`/upload` 只代理 HZ；HZ 不可用时手机离线附件无法上传，本地 agent 的附件上下文实际不可用。

修复：

- `local_server.py` 在 HZ 代理不可用时本地处理 `/upload/file`、`/upload/image`；
- base64 解码后写入本地 uploads，返回 success/url/file_id/mime_type/size；
- 30MB 上限；HZ 可用时仍走 HZ 代理。

真机 1.25.82 验收（HZ 临时禁用 + 临时本地 mock 模型）：

```text
upload -> success=True, url=/uploads/local_...png, mime_type=image/png
离线图片+文字 -> vision_requests=1
mode=offline_agent_loop
status=ok
reply=ATTACH_OK
```

收尾：临时模型删除、HZ 恢复、SASES 重新前台。

## S4b9 已落地：本地 ask_user_question 同 run 恢复

补齐链路：

- `local_core.chat_reply` 在离线 agent 前创建 `supervisor_runs` 记录并传 run_id；
- `ask_user_question` 返回 awaiting_user 时，回传 question_id/run_id/options/allow_input/multi_select/questions；
- `agent_question_service.get` 解码 options/questions；
- `local_server` 新增离线 `POST /agent/questions/{id}/answer`；
- 回答后调用 `execution_gateway.resume_after_ask`，把最终回复写入会话；
- `chat.js` 收到 question_id 时派发 `sases_ask_user`；
- `chat_ask.js` 在 resumed 后派发最终回复并追加。

Host 验收：

```text
PONG -> mode=offline_agent_loop, status=ok, reply=PONG
ask -> awaiting_user, question_id=1, options=[红色,蓝色]
resume -> ok=True, status=completed, content=ANSWER_RED
会话消息 -> user, assistant(ANSWER_RED)
```

真机 1.25.83 验收（HZ 临时禁用 + 临时本地 mock）：

```text
ask -> awaiting_user, question_id=1, run_id=1, options=[红色,蓝色]
answer -> status=ok, resumed=True, assistant_reply=ANSWER_RED
delete_model, HZ restore enabled=True/token=True
```

1.25.83 APK assets 检查：`chat.js` 含 `sases_ask_user`，`chat_ask.js` 含 `sases_answer_final`。

非致命告警：H5 广播模块 `core.api_routes` 与 `approval_service`/`swarm.helpers` 在手机端缺失，回答恢复仍成功。

浏览器回归（S4b9 后）：

```text
PASS login-single-entry
PASS interactive-budget-no-implicit-default
PASS settings-reopen-after-back
PASS pull-refresh-single-indicator
PASS memory-manager-load
PASS devices-delete-and-no-online-label
PASS wisdom-sky-layout-and-center
PASS overlay-audit-status
PASS real-explorers-no-test-accounts
PASS device-direction-role-aware
PASS mobile-agent-task-executes
PASS provider-options-six
PASS ask-single-1/2
PASS ask-multi-sequential
REGRESSION_OK
```

## S4b10：MediaProjection 截图工具与本地页授权入口

实现：

- `SasesMobileControlBridge.captureScreenshot()`：
  - 无障碍未连接 → `E_UNAVAILABLE`；
  - 敏感页/密码页 → `E_SENSITIVE_PAGE`；
  - MediaProjection 未授权 → `E_SCREEN_CAPTURE_UNAUTHORIZED`；
  - 截图失败 → `E_SCREEN_CAPTURE_FAILED`；
  - 成功返回 PNG base64 与 source=MediaProjection。
- `SasesAccessibilityService.isCurrentPageSensitive()` fail-closed。
- `harness_runtime` 注册 `mobile_screenshot`（工具总数 14），把截图存到 uploads 并返回 URL。
- `SasesMobileControlBridge` 补 `getScreenshotStatus` / `requestScreenshotPermission` / `captureScreenshotBase64`；
- `LocalFullActivity` 补 `onActivityResult` 处理 MediaProjection 回传。

真机过程：

- 1.25.84 安装后 Android 自动关闭无障碍；screenshot 返回 `E_UNAVAILABLE`（正确的 fail-closed）。
- 用户重新开启无障碍后仍返回 `E_SCREEN_CAPTURE_UNAUTHORIZED`；根因是 LocalFullActivity 的 NativeBridge 缺少 H5 所需的三个 bridge 方法。
- 1.25.85 修复后，H5 手机控制页显示“申请截图权限”，`SasesScreenCaptureService` 在前台运行，页面状态显示“已授权”；但 agent bridge 仍返回 `E_SCREEN_CAPTURE_UNAUTHORIZED`，系统 `dumpsys media_projection` 为 null。

结论（最终）：

- 截图工具的安全边界已实现并可验证 fail-closed；
- 屏幕录制授权入口已在本地完整页补齐；
- 1.25.84/1.25.85 的失败是 H5 旧页面状态或用户未完成系统弹窗，不是 Python bridge 单独错误；
- 1.25.86 用户完成系统 MediaProjection 弹窗后：
  - 系统显示 `(com.sases.mobile): TYPE_SCREEN_CAPTURE`；
  - `mobile_screenshot` 返回 `ok=true`、`source=MediaProjection`、PNG 220113 字节；
  - mock agent 最终 SCREENSHOT_OK；
- 1.25.87 新增本地 `/uploads/...` GET；HZ 临时禁用时返回 PNG 220113 字节，本地附件/截图 URL 可读；
- 未绕过系统授权弹窗。

历史失败记录：

- 重新打开 H5 手机控制页后徽标显示“未授权”，先前“已授权”为旧页面状态；
- 1.25.85 系统弹窗后仍无活动 MediaProjection，agent bridge 返回 `E_SCREEN_CAPTURE_UNAUTHORIZED`；
- R-85/R-86 为当时 BLOCKED 记录，已由 R-87/R-88 的后续真机验收覆盖。

## P1-2 overlay 真机启停

真机 1.25.87：

```text
SYSTEM_ALERT_WINDOW: allow
H5 手机控制页：滑动到“悬浮按钮”区域
点击“开启悬浮按钮”
→ SasesFloatingOverlayService 运行
→ mc-overlay-badge=开启 / mc-overlay-toggle=关闭悬浮按钮
点击“关闭悬浮按钮”
→ 服务停止 / badge=关闭
再次点击“开启悬浮按钮”
→ 服务恢复 / badge=开启
```

前台服务、Audit 状态、权限来源与停止路径均已真机验证；未绕过系统悬浮权限。

## 下一步

1. 完成 P1-3 完整验收；不得把 HZ URL、凭据或桌面路径写入客户端。

## 边界

- S1-S3 模块、S4a import 链、S4b1 provider adapter、S4b2a runtime shell、S4b2b 离线接线、S4b2c 手机 bridge 工具、S4b3/b4 运行时与上下文模块、S4b5 附件上下文、S4b7 问题/异步服务已落地；
- 离线 agent_loop 已通过 mock provider 与真实 DeepSeek 的端到端验收；
- harness_runtime 注册 10 个 provider-safe `mobile_*` 工具 + 内置 `ask_user_question`；
- `SASES_MOBILE_AGENT_LOOP` 现已默认开启；设 0 可回滚到 `E_OFFLINE_AGENT_UNAVAILABLE`；
- `agent_question_service` 与离线 `/agent/questions/{id}/answer`、同 run 恢复已接通；H5 问题卡事件已进 APK；
- 真机已安装 1.25.87；桌面→手机 `agent.task`、无 HZ 绑定的本地 agent、mobile_state Java bridge、未授权 tap 拒绝、授权 launch_app/snapshot/tap/set_text/key/swipe/scroll/long_press、离线图片上传+本地 agent 视觉闭环、离线 ask→answer 同 run 恢复真机通过；
- `mobile_screenshot` 工具（14 tools）已通过 fail-closed、敏感页/授权边界与已授权 MediaProjection 真机验收；本地 uploads GET 路由已通过；
- P1-2 overlay 权限 allow、前台服务启停与 H5 badge 真机通过；
- 未绕过系统安装确认；
- 不触碰生产积分账本/Hive 拓扑/凭据。
