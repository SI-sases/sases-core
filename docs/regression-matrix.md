# SASES 代表性回归矩阵（2026-12-30）

环境基线：

```text
local SASES: 127.0.0.1:8001
HZ runtime: .88
HZ APK: 1.25.59
Phone: 1.25.59
HZ Hive leader: (private HZ)
```

自动化脚本：

```powershell
.\venv312\Scripts\python.exe scripts\regression_chat_ui.py
```

最近结果：

```text
PASS login-single-entry
PASS interactive-budget-no-implicit-default
PASS settings-reopen-after-back
PASS pull-refresh-single-indicator
PASS memory-manager-load
PASS devices-delete-and-no-online-label
INFO wisdom-no-real-explorers-yet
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

| 编号 | 场景 | 验证方式 | 结果 | 证据/说明 |
|---|---|---|---|---|
| R-01 | 登录首屏只有一个主登录入口 | Playwright 真实 Chrome | PASS | `#login-btn` 可见数为 1；无 `hz-remote-login`；无可见“本地模式” |
| R-02 | 单问题 ask_user_question | Playwright 真实 Chrome | PASS | 输入区替换；`1.A/2.B`；按 1 后 POST answer=A；输入区恢复 |
| R-03 | 顺序多问题 ask_user_question | Playwright 真实 Chrome | PASS | `1/2` → 第一题，按 1；`2/2` → 第二题，按 2；POST 答案 JSON 为 A/D |
| R-04 | HZ 真实工具调用 | HZ `/messages/stream` + HZ DB | PASS | HZ `.78` q12/run40；生成两题 `questions_json` |
| R-05 | 手机 HZ 单问题卡 UI | 真实手机 Chrome + HZ | PASS | q8 answered=A；同一 run 37 继续 q9 |
| R-06 | 手机 HZ 多问题卡 UI | 真实手机 Chrome + HZ | PASS | q12 答案 JSON：[{"question":"多题一？","answer":"A"},{"question":"多题二？","answer":"D"}]；同一 run 40 继续 q13 |
| R-07 | 手机 HZ answer 代理 | 手机 `/agent/questions/` → HZ | PASS | q8 由手机 UI 提交；HZ q8 answered；run 37 继续 |
| R-08 | HZ SSE ask 会话 ID 对齐 | 手机 UI + HZ SSE | PASS | 手机本地会话 7 vs HZ 471；修复后 ask 卡出现 |
| R-09 | HZ SSE `questions` 数组 | HZ `.78` | PASS | q11/run39 的 ask 事件包含两题完整 questions |
| R-10 | HZ main-AGI 上游本地化 | HZ `/agi/ask` + 反向 SSH 隧道 | PASS（配置级） | HZ 18099 → 本地 8099；`/agi/ask` 200；HZ main-AGI worker inactive/server active |
| R-11 | 手机离线无 HZ 时不再 chat_reply | 手机 1.25.32 代码/安装 | 已实现，运行态未重测 | 返回 E_OFFLINE_AGENT_UNAVAILABLE，结构含 reason/attempted/next |
| R-12 | 手机→电脑执行 / 电脑→手机执行 | 设备协作回归 | 前序已有通过，本轮未重跑 | 需下一轮纳入自动化/真实设备矩阵 |
| R-13 | 手机本地完整 agent_loop | P1-2 | 未开始 | 当前无手机本地 agent_loop，离线显示结构错误 |
| R-14 | 悬浮按钮/overlay/前台服务/敏感页面拦截 | P1-2 | 部分实现 | 收起/展开、打开/关闭、位置持久化、敏感包隐藏、真实服务状态已实现；真实敏感页/小窗/本地 agent 待验 |
| R-15 | HZ 交互聊天 agent_loop 本地化 | 架构迁移 | 未做 | HZ `/messages` 仍由 HZ SASES 执行；`/agi` 已本地 |
| R-16 | Hive 拓扑变更 | 硬约束 | 未做 | 保持 Hive leader 不变 |
| R-17 | 深圳 node-A 启动 main-AGI | 架构 | 未做 | 仅数据库副本；未改生产库/同步 |
| R-18 | 设置页返回后第二次点击 | Playwright 真实 Chrome | PASS | 打开账号子页→返回→再次打开，标题一致 |
| R-19 | 消息/智能体下拉刷新不重复指示器 | Playwright 真实 Chrome | PASS | 连续 3 次 initMessages 后 `#view-messages .pull-indicator` 仍为 1 |
| R-20 | 记忆管理加载 | Playwright 真实 Chrome + 手机代理 | PASS | 根 API 200；手机 `/memory/type` 从 404 修到 200；页面无“加载失败” |
| R-21 | 设备删除/去在线标签 | Playwright 真实 Chrome + API | PASS | 每行有删除按钮；设备行无“在线/离线”；`DELETE /devices/__probe_not_exist__` 200 |
| R-22 | 智维空间 sky 分布/回到中心 | Playwright 真实 Chrome | PASS | 测试账号过滤后真实探索者为 0；地图/中心按钮仍可用；有真实节点时检查分散/不重叠 |
| R-23 | 悬浮按钮审计 UI | Playwright 真实 Chrome（mock 桥） | PASS | 子页显示最近启动/停止/敏感页隐藏时间 |
| R-24 | 真实探索者无测试账号 | Playwright 真实 Chrome + 本地 API | PASS | `/wisdom-space/explorers` 不返回 test/qa 账号；当前为空 |
| R-25 | 设备互传按当前设备渲染目标动作 | Playwright 真实 Chrome（mock 设备 API） | PASS | 桌面显示“让手机执行”；手机显示“让电脑执行”；设备行无在线/离线；发送 POST 带 source_device，target 为 mobile/desktop |
| R-26 | 交互聊天无隐式预算默认值 | OpenAPI schema | PASS | SendMessageRequest/StreamMessageRequest 的 budget_tokens 无 default；预算由 run_service 写入 run |
| R-27 | run 预算持久化 | pytest `tests/test_run_budget.py` | PASS | 默认 800000/显式 1234 都写入 supervisor_runs.budget_tokens |
| R-28 | 手机 H5 执行 agent.task | Playwright 真实 Chrome（mock 命令/聊天 API） | PASS | claim 后调用 /messages/send，回传 result.reply=PONG |
| R-29 | 手机→桌面 agent.task | 真实手机 HZ controller + 桌面 poller | PASS | 命令 257：pending→running→completed，result=PONG |
| R-30 | 双向自然语言命令 payload | Playwright 真实 Chrome（mock 设备/命令 API） | PASS | 桌面→手机、手机→桌面都提交 `{action:"agent.task",text:...}`；source/target 正确 |
| R-31 | 同 turn 多图片附件 | pytest `tests/test_multi_attachments.py` | PASS | 3 图片+1 文件全部进入 attachments_ai_context，不丢后续图片 |
| R-32 | 手机目标设备通用命令 | 真实手机 HZ command | PASS | 命令 259 mobile.state → done；命令 260（HZ .104 归一化后）pending→completed；返回手机状态数据 |
| R-33 | 长文本+引用同 turn | pytest `tests/test_long_text_turn.py` | PASS | 20,000 字用户正文完整保留；引用内容独立限长 1000 字 |
| R-34 | P0-3 provider UI | Playwright 真实 Chrome | PASS | 添加 API Key 表单包含 deepseek/openai/claude/zhipu/qwen/custom |
| R-35 | 设备命令完成状态归一化 | pytest `tests/test_device_command_status.py` | PASS | done/ok/success/completed → completed；error/failed 保留 |
| R-36 | 预算/步数失败兜底结构化 | 代码审查 + HZ .106 health | PASS | budget_exceeded/max_steps 兜底含原因、已尝试、下一步、重试 |
| R-37 | P0-1 预算耗尽端到端 | 本地 API `/messages/send`，测试账号，`budget_tokens=1` | PASS | 返回最终总结：已完成/未完成/结论/下一步/是否建议重试；非裸错误 |
| R-38 | P0-4 controller 认证 | 手机本地 HZ 代理 `/devices/commands` | PASS | 无 token / 无效 token 都返回 403 controller authentication required |
| R-39 | P0-1 步数上限端到端 | 本地 API `/messages/send`，测试账号，`max_steps=1` | PASS | 返回最终总结：已完成/未完成/结论/下一步/是否建议重试；非裸 max_steps 错误 |
| R-40 | APK 版本/边界修正 | aapt + HZ .107 | PASS | 真实 manifest 1.25.72/versionCode 98；移除 APK 内 HZ URL；修正此前 1.25.70/.71 元数据与实际 1.25.69 不一致 |
| R-41 | APK assets 不含 HZ 地址 | pytest `tests/test_mobile_asset_boundary.py` + build | PASS | `syncSharedFrontend` 排除 `apk_version.json`；1.25.73 APK 扫描通过；HZ .108 |
| R-42 | P1-2 S1 纯模块移植 | py_compile + import mobile 包 | PASS | 7 个模块写入；`IMPORT_OK`；agent_loop 未装配、开关未启用 |
| R-43 | P1-2 S2 DB 会话/待办模块 | py_compile + import mobile 包 | PASS | `agent_memory.py`、`todo_service.py` 写入；mobile DB 原有 5 张表；`IMPORT_OK` |
| R-44 | P1-2 S3 compact/incident | py_compile + import mobile 包 | PASS | `agent_compact.py`、`incident_service.py` 写入；db.py 新增 3 张表；`IMPORT_OK` |
| R-45 | P1-2 S1-S3 阶段同步 | 正式构建/发布 | PASS | APK 1.25.74/versionCode 100；HZ .109；health commit 1a6dc5bd；模块休眠 |
| R-46 | S4 直接依赖可行性 | Chaquopy build | FAIL→REVERT | `openai==3.13.0` 需原生 jiter，无 Android 发行版；build.gradle 已回滚；改用 stdlib shim |
| R-47 | P1-2 S4a agent_loop import | py_compile + import + fail-closed provider | PASS | `IMPORT_OK True`；provider 占位抛 `mobile provider not implemented`；未启用 |
| R-48 | P1-2 S4b1 httpx provider | py_compile/import + mock HTTP | PASS | POST /v1/chat/completions；messages/tools/usage/tool_calls 正确；qwen/zhipu/claude 端点映射；未启用 |
| R-49 | P1-2 S4b2a harness shell | py_compile + `_tool_schemas()` | PASS | `SCHEMAS_OK ['ask_user_question']`；harness 工具表为空；未启用 |
| R-50 | P1-2 S4a-S4b2a 阶段同步 | 正式构建/发布 | PASS | APK 1.25.75/versionCode 101；HZ .110；health commit 1e0701c4；agent_loop 休眠未启用 |
| R-51 | P1-2 S4b2b 离线入口接线 | 临时 DB + fake agent_loop.run | PASS | `offline_agent_loop`、reply PONG、消息落库；默认开关关闭；HZ 路径不变 |
| R-52 | P1-2 S4b2c 手机 bridge 工具 | fake bridge + APK build | PASS | 9 个 mobile.* 工具注册；state/tap 成功、launch_app 拒绝映射；Java 构建通过；未设备实测 |
| R-53 | P1-2 S4b2b/c 阶段同步 | 正式构建/发布 + APK 内 pyc 检查 | PASS | APK 1.25.76/102；HZ .111；health 6effcdde；APK 内含 flag 与 mobile.tap_node；默认关闭 |
| R-54 | P1-2 离线 loop 端到端（mock provider） | 临时 DB + 本地 mock HTTP + flag on | PASS | chat_reply → agent_loop → provider；mode=offline_agent_loop；reply PONG；请求含 mobile.*/browser_*/ask_user_question 工具 |
| R-55 | P1-2 S4b3 可选运行时模块 | py_compile/import + 离线 E2E mock | PASS | 7 个模块补齐；E2E 仍 reply PONG；仅 agent_context 缺 |
| R-56 | P1-2 S4b4 上下文依赖链 | py_compile/import + 离线 E2E mock | PASS | agent_context/project_service/local_embedding 补齐；E2E reply PONG；仅预期 embedding 降级提示 |
| R-57 | P1-2 S4b3/b4 阶段同步 | 正式构建/发布 + APK imy 检查 | PASS | APK 1.25.77/103；HZ .112；health 359592ff；agent_context/project_service/local_embedding 均在 APK |
| R-58 | P1-2 离线 loop 真实 provider | 临时 DB + deepseek 配置 + flag on | PASS | chat_reply → agent_loop → deepseek-v4-flash；mode=offline_agent_loop；reply PONG；密钥未输出；临时 DB 已删除 |
| R-59 | P1-2 本地 agent 默认启用 | 临时 DB + mock、不设 env；正式发布 | PASS | env 未设置时 mode=offline_agent_loop；APK 1.25.78/104；HZ .113；health 35e90f6c；`SASES_MOBILE_AGENT_LOOP=0` 可回滚 |
| R-60 | P0-3 离线附件进入 agent_loop | 单测 fake vision + E2E 文本附件 | PASS | 图片/文本进入同一 turn 上下文；provider 请求含 `HELLO_ATTACH`；真实图片视觉未测 |
| R-61 | P1-2 S4b5 附件阶段同步 | 正式构建/发布 + APK imy 检查 | PASS | APK 1.25.79/105；HZ .114；health 08995221；APK 含 mobile_attachments.pyc |
| R-62 | P0-3 真实图片视觉 | 临时 DB + DeepSeek 配置 + 红色测试图 | PASS | 图片描述为“均匀纯红色，无文字/图案”；无视觉失败标记；密钥未输出；临时文件已删除 |
| R-63 | 工具名符合 provider 正则 | 真实 DeepSeek 调用 + `_tool_schemas` | PASS | 原 `mobile.state` 触发 HTTP 400；改为 `mobile_state` 等下划线后通过 `^[a-zA-Z0-9_-]+$` |
| R-64 | P0-3 图片+文字真实 agent E2E | 默认本地 agent + 真实 DeepSeek + 红色 PNG | PASS | 修复工具名后 reply=红色；mode=offline_agent_loop, status=ok, tools=13 |
| R-65 | 真实 DeepSeek 工具调用 | 临时 DB + fake bridge + 默认本地 agent | PASS | 模型调用 mobile_state；calls=['mobile_state']；reply STATE=connected；status=ok |
| R-66 | P1-2 S4b7 question/async services | py_compile/import + 离线 E2E mock | PASS | 两个模块写入；E2E reply PONG；async_task_service 告警消失；离线问题卡 UI 未接 |
| R-67 | P1-2 S4b7 阶段同步 | 正式构建/发布 + APK imy 检查 | PASS | APK 1.25.81/107；HZ .116；health dad10b11；APK 含 question/async services |
| R-68 | P0-4 桌面→手机 agent.task | 真机 1.25.81 + 真实 HZ controller/手机 H5 | PASS | 命令 261：running→completed；result.ok=true；reply=PONG |
| R-69 | 真机离线本地 agent | 真机 1.25.81 + 临时本地 mock 模型 + HZ 临时禁用 | PASS | 默认本地 agent 返回 PONG；HZ 绑定已恢复；临时模型已删除 |
| R-70 | 真机 Java bridge 工具调用 | 真机 1.25.81 + 真实 mobile_state + 严格 mock | PASS | tool_payload 为 `status=not_enabled` 真实 JSON；reply TOOL_STATE_OK；HZ 已恢复 |
| R-71 | 真机未授权动作拒绝 | 真机 1.25.81 + 真实 mobile_tap_node + 严格 mock | PASS | tool_payload: E_UNAVAILABLE/accessibility not connected；reply TAP_BLOCKED；HZ 已恢复 |
| R-72 | 真机已授权设备动作 | 真机 1.25.81 + 无障碍/控制授权 + 真实 mobile_launch_app | PASS | bridge 返回 ok=true launched=com.android.settings；reply LAUNCH_DONE；HZ 已恢复 |
| R-73 | 真机 UI 快照 | 真机 1.25.81 + 真实 mobile_snapshot（设置页） | PASS | enabled/connected=true, status=ok；返回真实节点（搜索设置项等）；HZ 已恢复 |
| R-74 | 真机授权 tap | 真机 1.25.81 + 真实 mobile_tap_node("搜索设置项") | PASS | bridge 返回 clicked=true/mode=action_click；reply TAP_OK；HZ 已恢复 |
| R-75 | 真机 set_text/key 序列 | 真机 1.25.81 + 真实 tap→set_text→back | PASS | tap clicked、set_text set=true、key performed；三步均 TOOL_OK；HZ 已恢复 |
| R-76 | 真机 swipe/scroll | 真机 1.25.81 + 真实 Settings | PASS | swipe swiped=true；scroll scrolled=true；手势模式；HZ 已恢复 |
| R-77 | 真机 long_press | 真机 1.25.81 + 真实 Settings 首页 | PASS | long_pressed=true，捕获 viewId=android:id/title/bounds；HZ 已恢复 |
| R-78 | 手机本地离线上传兜底 | 真机 1.25.82 + HZ 临时禁用 + `/upload/image` | PASS | 上传返回 success/url/mime；文件落本地 uploads；HZ 已恢复 |
| R-79 | 真机离线图片+本地 agent | 真机 1.25.82 + mock vision + 默认本地 agent | PASS | 视觉请求 1 次（RED_IMAGE）；最终 ATTACH_OK；HZ 已恢复 |
| R-80 | 真机离线 ask→answer 同 run | 真机 1.25.83 + 本地 mock + H5 本地 answer 端点 | PASS | ask awaiting_user/options；answer resumed=true；ANSWER_RED；HZ 已恢复 |
| R-81 | 本地 ask UI 进 APK | 1.25.83 APK assets 检查 | PASS | chat.js 含 sases_ask_user；chat_ask.js 含 sases_answer_final |
| R-82 | S4b9 后浏览器回归 | `scripts/regression_chat_ui.py` | PASS | 15 项全 PASS：登录/预算/设置/刷新/记忆/设备/智慧地图/overlay/设备方向/agent.task/provider/ask 单题多题 |
| R-83 | mobile_screenshot 注册/授权边界 | 1.25.84 + 真机本地 agent | PASS | 14 tools；无障碍不可用时 E_UNAVAILABLE；MediaProjection 未授权时 E_SCREEN_CAPTURE_UNAUTHORIZED；均不伪造 |
| R-84 | 本地页屏幕录制授权入口 | 1.25.85 + H5 手机控制页 | PASS | H5 显示“申请截图权限”；ScreenCaptureService 前台运行；但 agent bridge 仍读取到未授权 |
| R-85 | 真机 MediaProjection 截图 | 1.25.85 + 用户声明授权 | BLOCKED | 系统 dumpsys media_projection=null；agent bridge 返回 E_SCREEN_CAPTURE_UNAUTHORIZED；未验证成功截图 |
| R-86 | 屏幕录制授权回调 | 真机 1.25.85 + 系统弹窗点“立即开始” | BLOCKED | 重新打开手机控制页显示“未授权”；系统弹窗后仍无活动 MediaProjection；onActivityResult/setup 未完成 |
| R-87 | 真机已授权 MediaProjection 截图 | 1.25.86 + 系统弹窗点“立即开始” | PASS | 系统显示 (com.sases.mobile): TYPE_SCREEN_CAPTURE；mobile_screenshot ok=true，PNG 220113 字节，source=MediaProjection；HZ 已恢复 |
| R-88 | 手机本地 uploads GET | 1.25.87 + HZ 临时禁用 | PASS | /uploads/screenshot_...png 返回 PNG 220113；本地附件 URL 可读；HZ 已恢复 |
| R-89 | P1-2 悬浮按钮真机启停 | 真机 1.25.87 + H5 手机控制页 | PASS | H5 开启 → SasesFloatingOverlayService 前台；关闭 → 服务停止；再次开启恢复；权限 allow |
| R-90 | 设置页移除重复悬浮入口 | 1.25.88 + H5 回归 | PASS | 设置菜单无 `#set-floating`；手机控制页保留 `mc-overlay-audit`；16 项回归 PASS |
| R-91 | 智维空间移除四个基地站 | H5 回归 + `/base/facilities` 名称过滤 | PASS | 智维地图不含补给站/进化站/强化站/结晶站；基地数据仍保留 6 站 |
| R-92 | 云宠战役入口改为基地主页 | H5 回归真实点击`#map-yunchong-node` | PASS | 入口进入“基地”；6 个站房、底部 4 导航、无任务列表；1.25.90 |
| R-93 | 基地角色大厅/仓库基础页 | H5 浏览器验证 | PASS | 角色大厅 14 个角色可选并保存；仓库显示当前资源；1.25.90 |
| R-94 | 智维空间移除全部基地设施节点 | H5 回归 | PASS | 通讯站/采集站也移除；智维地图无 `.wisdom-facility-node`；基地仍保留 6 站 |
| R-95 | 云宠任务接取幂等 | 单元 + H5 回归 | PASS | 已接取任务返回继续状态且不重复扣积分；过期/无权有明确原因；1.25.92 |
| R-96 | 角色不设稀有度/属性 | H5 回归 | PASS | 角色大厅 14 个角色无 `.yc-char-meta`、无 SSR；1.25.92 |
| R-97 | 节点编辑器 game 框架 | 后端运行/发布 + 浏览器 | PASS | 颜色、角色、布局、根节点、输出连接产出 game；发布 content.type=game；1.25.93 |
| R-98 | game 节点与角色节点进入智维 | 浏览器 | PASS | 智维显示已发布 game 节点；点击打开 game_view；角色库节点显示为角色头像节点；1.25.93 |
| R-99 | 系统指定云宠节点 | H5 回归 | PASS | 智维不再显示硬编码 `map-yunchong-node`；系统入口返回已发布 game 节点；1.25.94 |
| R-100 | 公共 14 角色节点层 | H5 回归 | PASS | 所有用户看到 14 个角色头像节点；角色卡无 C-SSR/属性；不进入真实探索者接口；1.25.94 |
| R-101 | 推荐返回后角色节点不重叠 | H5 回归 | PASS | 附近→推荐→附近后 14 个角色节点坐标唯一；隐藏节点不参与碰撞；1.25.95 |
| R-102 | 游戏返回回到智维 | H5 回归 | PASS | game_view 返回关闭游戏标签并回到原智维标签；不落到发现页；1.25.95 |
| R-103 | 解救流程 safety_log | H5 回归 | PASS | 补建 safety_log 表；点击任务并开始解救进入“解救任务”，无 500；1.25.95 |
| R-104 | 角色卡移除说明句 | H5 回归 | PASS | 点击角色节点后不再显示“角色不设置 C–SSR、属性或种族；这些只属于宠物”；1.25.95 |
| R-105 | 嵌入节点编辑器顶栏与入口 | H5 回归 | PASS | embed 模式 header 恢复；对话、AGI、我的节点、保存、更多可见；iframe 缓存版本已更新；1.25.96 |
| R-106 | 发布节点通用返回 | H5 回归 | PASS | 发布节点统一当前标签打开；页面返回按钮和浏览器 Back 均回 app.html#wisdom；1.25.96 |
| R-107 | 节点编辑器前端对话执行 | H5 回归 | PASS | 主 AGI 通过前端对话完成 update_node、add_node、connect；验证图 v7→v9；正式 YunChong 图仍由后端服务构建，未以全量对话重建验证 |

已知边界：

- HZ `/messages` 交互聊天仍在 HZ SASES，不是本地 main-AGI；
- HZ main-AGI server 保留，worker 已停止/禁用；
- HZ `/agi/ask`、feedback、scheduled 等 main-AGI 上游经反向 SSH 隧道走本地 8099；
- 本地 8099 依赖 Windows 在线与登录启动的 `sases-local-agi-tunnel.vbs`；
- 手机 HZ ask 卡走 HZ SSE，不是 HZ WebSocket；
- 手机端没有本地完整 agent_loop，P1-2 待实现；
- 测试遗留 HZ pending q/A/B/C/D 已清理；当前无已知 pending ask。

维护约定：

1. 每次发布 HZ/手机后先跑 R-01~R-03 自动化；
2. HZ ask/手机 HZ ask 变化后补 R-04~R-09 真实 HZ/手机记录；
3. P0/P1 未完成项保持矩阵中“未开始/未重跑”，不写成通过；
4. 凭据、token、HZ 拓扑和 .env 不写入本文。
| R-108 | 工作流重新打开与续编 | H5 回归 | PASS | 无记忆时弹工作流库；选择已发布云宠图后 28 节点；刷新后自动恢复上次图；1.25.97 |
| R-109 | 节点编辑器口语生成走规划器 | H5 回归 | PASS | 自然口语请求生成节点与连线，不写独立 HTML；规划器优先；1.25.97 |
| R-110 | 文件入口与运行结果 | H5 回归 | PASS | 顶栏文件/结果入口；PPTX 导入读取；PPTX 生成后结果面板可下载；无需发布；1.25.97 |
| R-111 | 主 AGI 图工具误报清理 | H5/后端回归 | PASS | 节点编辑器对话不再声称不存在的 graph_get/graph_patch/graph_run；图执行由目录感知规划器完成；1.25.97 |
| R-112 | 嵌入输入展开对话 | H5 回归 | PASS | 嵌入父容器发送后节点编辑器对话面板自动展开；1.25.97 |
| R-113 | 游戏音乐循环 | H5/后端回归 | PASS | 音乐节点→si.game.audio→游戏根；发布后公共音频路由 audio/wav；game_view 循环播放/暂停按钮；1.25.98 |
| R-114 | 聊天面板输入框 | H5 回归 | PASS | 节点编辑器聊天面板内含输入框，能转发到原发送逻辑并清空；1.25.98 |
| R-115 | 主 AGI 节点目录/缺口工具 | 工具回归 | PASS | node.catalog 返回实时节点类型/端口/配置；PPT 查询命中 si.document.read/write；node.gaps 返回开放缺口；本地主 AGI 已重载；1.25.98/HZ .134 |
| R-116 | 完整云宠口语规划 | 规划器回归 | PASS | 核心规划器生成 29 个新增节点、28 条连线，覆盖 14 角色/6 站房/音频节点/根/输出；未改正式图 |
| R-117 | 节点目录检索上限 | 规划器回归 | PASS | 详情候选固定 28 个；79 个节点紧凑索引 1.8k 字符；不再 8k 截断；PPT/视频/完整游戏请求均命中；1.25.98/HZ .135 |
| R-118 | need_nodes 二段检索与工具上限 | 规划器/工具回归 | PASS | 缺少详情时模型可返回 need_nodes 重试；node.catalog 默认返回 24 个，limit 可控；1.25.98/HZ .135 |
| R-119 | 失败节点诊断与部分结果 | 运行器/API回归 | PASS | 失败节点保留 id/type/error；si.output 上游缺失返回自身失败并 partial；/failures 选出根因 v1 与下游 out1；1.25.99/HZ .136 |
| R-120 | 失败节点视觉与修复上下文 | H5/后端回归 | PASS | 失败节点红填充/红描边/失败文字；repair 与节点对话注入根因/上游/下游，不要求重读整图；1.25.99/HZ .136 |
| R-121 | 节点缓存与增量重跑 | 运行器/API回归 | PASS | 首次失败后修改节点配置，reuse_cache 重试复用独立成功节点（缓存 1），失败节点与输出重新执行；1.25.100/HZ .137 |
| R-122 | 只重跑失败分支入口 | H5 回归 | PASS | 修复条提供“只重跑失败分支”；调用 reuse_cache=true；嵌入 iframe 版本已更新；1.25.100/HZ .137 |
| R-123 | SASES agent 工具动态加载 | 真实 agent 回归 | PASS | 初始 23 个工具 schema；search_tools 后下一轮 34 个；真实任务完成 |
| R-124 | agent_compact 去掉无用工具 schema | 代码/运行回归 | PASS | tool_choice=none 的压缩调用不再附带 56 个工具 schema |
| R-125 | commander 工具清单按需化 | 代码/工具回归 | PASS | 56 个工具/3957 字符缩为 19 个/1308 字符；允许搜索扩展 |
| R-126 | 节点编辑器聊天进度流 | 真实浏览器/SSE | PASS | /chat/main/stream 返回 status/result；Playwright Edge 捕获 SSE 200、进度条显示、无 pageerror；1.25.101/HZ .139 |
| R-127 | 节点编辑器聊天进度流客户端 | 前端回归 | PASS | transport 支持 SSE，404/405 同步回退；聊天面板显示进度；交互仍走 planner-first；1.25.101/HZ .139 |
| R-128 | 最终输出节点预览 | 真实浏览器/预览回归 | PASS | 修复 graph.nodes→graph.graph.nodes；final 数据提取；游戏输出预览显示 2 个角色卡片；1.25.102/HZ .140 |
| R-129 | 移除无障碍自动弹窗/通知 | Android 构建/源码回归 | PASS | 启动页不再自动弹窗，后台不再自动通知，更新后不再置位；设置页手动状态保留；1.25.102 |
| R-130 | 新工具默认 extension | 注册治理单测 | PASS | 新 manifest 默认 extension；旧 56 个核心工具兼容保留；agent/commander/fast_agent/协调器使用全池+选择；1.25.102/HZ .140 |
| R-131 | MCP 工具目标限流 | 注册治理单测 | PASS | MCP 工具按目标上限选择（默认 8），不再整批 schema 注入；1.25.102/HZ .140 |
| R-132 | 桌面 HZ 只读积分 | 本地/HZ 接口回归 | PASS | `/credits/balance` 与 `/user/profile` 返回 HZ source；修复缓存 SQL 占位符；本地只读不覆盖 HZ 余额；1.25.103/HZ .141 |
| R-133 | HZ 账号模型同步 | 本地/HZ 回归 | PASS | 桌面/手机同步自定义 API 模型与加密 Key；启动器配置跳过；本地仍直接调用模型；1.25.103/HZ .141 |
| R-134 | 旧四角色提示清理 | 提示词回归 | PASS | 旧 21k 规划提示压缩到约 5.8k；保留输出格式；当前默认主链不受影响；1.25.103/HZ .141 |
| R-135 | 主 AGI 执行契约 | 提示词回归 | PASS | 用户委托→主 AGI→子 AGI；自然表达；情感角色扮演不替代执行；桌面/手机同步；1.25.103/HZ .141 |
