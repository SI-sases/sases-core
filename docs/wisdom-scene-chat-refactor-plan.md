# Wisdom Space 渲染统一（SceneRenderer）与节点编辑器聊天统一（ChatTransport）分阶段计划

- 日期：2026-12-27
- 状态：计划文档（只读分析产出，**本轮不修改任何代码、不发布、不读凭据、不改积分账本或 Hive 拓扑**）
- 原则：**智维空间与节点编辑器界面不合并，只合并数据 / 引擎 / 传输**；不把 `/messages/stream` 直接塞进节点编辑器；不改变当前生产 UI 行为。

---

## 0. 证据来源与阅读范围

本轮只读检查（未做任何写入，除本文档）：

| 文件 | 关注点 |
|---|---|
| `static/modules/discover.js` | `sceneSlot`（L266）、`renderMapNodes`（L451，调用点 L285 / L854）、`renderDemoNodes`（L948，调用点 L288 / L1011）、`renderSceneObjects`（L419，调用点 L405）、`openSceneObjectMenu` 与 `oncontextmenu`/`pointerdown` 长按（L437-443、L1022-1044）、画布 `wheel` 缩放与 `pointerdown` 平移/双指 pinch（L656-751） |
| `static/node_editor.html` | 内联 `chatAdd`、`persistChat`（L279-284，经 `window.ChatEnvelope.normalize`）、`/node-graphs/{uid}/intent` 发送路径（L258）、`quoteBar`/`chatQuoteBar`（L154/160/272-273）、附件 `attachBtn`/`attachMenu`/`attach-chip`（L23/163）、消息引用 `.msg-quote`/`.quote-chip`（L52/57） |
| `static/modules/chat_view.js`、`static/modules/chat.js`、`static/modules/chat_ui.js`、`static/chat_envelope.js`、`static/chat_message.js`、`static/file_reference.js`、`static/modules/context_chips.js`、`static/modules/chat_draft.js`、`static/modules/chat_plus_panel.js`、`static/modules/chat_turn_store.js` | 现有 ChatView 宿主、消息信封、附件/引用 chip、草稿与发送路径 |

> 说明：本轮工具调用预算内只完成了定位级阅读（函数名、行号、调用点、事件绑定方式）。下文凡标注「待确认」的细节，需在对应阶段开工前用一次定向阅读补齐，不在本轮臆测。

---

## 1. 当前三套 Wisdom 渲染的差异与重复点

### 1.1 三套渲染入口

| 渲染函数 | 位置 | 数据源 | 槽位键 | 主要 DOM |
|---|---|---|---|---|
| `renderSceneObjects(objects)` | `discover.js:419` | 场景对象数组（`node_uid` / `node_id` / `sceneIndex`） | `sceneSlot('scene', node_uid||node_id||idx, idx, total)` | 场景对象卡片/节点元素 |
| `renderMapNodes(mapData)` | `discover.js:451` | `mapData.tasks`（`task.id`），调用点 L285（主渲染）、L854（推荐态传 `tasks: []`） | `sceneSlot('task', task.id, idx, total)` | 任务节点元素 |
| `renderDemoNodes(mapData)` | `discover.js:948` | `mapData` 中的用户/图标项（`item.id || item.label`），调用点 L288、L1011（`window.__wisdomData` 重渲染） | `sceneSlot('user', id||label, i, total)` | 用户/演示节点元素 |
| （第四处）节点列表渲染 | `discover.js:1018` | `ms`（节点数组，`node_uid || title`） | `sceneSlot('node', node_uid||title, i, ms.length)` | 节点条目 |

### 1.2 共同点（可合并的重复）

1. **槽位计算重复**：四处都调用同一个 `sceneSlot(kind, key, index, total)`（L266），说明「槽位/布局坐标」已经是事实上的共享引擎，只是调用方各自散落。
2. **右键/长按菜单重复**：`renderSceneObjects` 内联 `oncontextmenu` + `pointerdown` 650ms 长按 + `dataset.longpress` 去重（L437-443）；节点列表渲染处又写了一遍几乎相同的 `oncontextmenu` / `pointerdown` / `contextmenu` 三件套（L1022-1044）。两处都调用同一个 `openSceneObjectMenu(obj, x, y)`，且都用 `pointerdown` 全局监听关闭菜单（L378-381、L413-414）。
3. **画布手势集中在一处**：`wheel` 缩放（L656）、`pointerdown` 平移 `beginPan`、双指 `beginPinch`/pinch 缩放（L669-751）只绑定在 canvas 上，并已有「节点/按钮上的 pointerdown 不启动画布拖拽，避免 setPointerCapture 吞掉 click」的注释（L676）——这是必须保留的行为约束。
4. **重渲染入口分散**：`renderMapNodes` 被 L285 与 L854 两处调用；`renderDemoNodes` 被 L288 与 L1011 两处调用；`renderSceneObjects` 被 L405 调用。数据变更后各调各的，没有统一的「一次数据 → 一次渲染」入口。

### 1.3 差异点（不可合并的 UI 行为）

| 维度 | 场景对象 | 任务节点 | 用户/演示节点 | 节点列表 |
|---|---|---|---|---|
| 数据语义 | 场景实体（可打开菜单操作） | 任务（推荐态为空数组） | 用户/图标（`label` 兜底） | 图节点（`title` 兜底） |
| 空态处理 | 待确认 | L854 显式传空数组表示「推荐态无任务」 | 待确认 | 待确认 |
| 交互 | 右键 + 长按菜单 | 待确认（是否挂菜单需在阶段 1 核对） | 待确认 | 右键 + 长按菜单 |
| 视觉 | 场景卡片 | 任务节点 | 头像/图标 | 节点条目 |

**结论**：可统一的是「数据 → item → 槽位 → DOM 工厂 → 事件绑定」这条管线；不可统一的是各类型的**视觉样式、空态语义、菜单项集合、点击后的业务动作**。

---

## 2. 统一 item schema 与 SceneRenderer 边界

### 2.1 统一 item schema（建议）

```js
// WisdomItem —— 只描述「这是什么」，不描述「长什么样」
{
  kind: 'task' | 'user' | 'facility' | 'scene_object' | 'manifest' | 'node',
  id: string,              // 稳定唯一键（node_uid / task.id / item.id / label 兜底）
  slotKey: string,         // 传给 sceneSlot 的 key，默认 = id
  title: string,
  subtitle?: string,
  icon?: string,           // 资源路径或 emoji
  status?: string,         // 任务态/在线态等，语义由 kind 决定
  meta?: object,           // 原始对象引用（只读），供菜单/业务动作取用
  actions?: string[],      // 允许的动作 id 列表（open/menu/run/...），由 kind 决定
  raw: object              // 原始数据，渲染层不解释
}
```

适配器（纯函数，无 DOM）：

- `fromSceneObject(o, idx, total) -> WisdomItem`（kind: `scene_object`）
- `fromTask(t, idx, total) -> WisdomItem`（kind: `task`）
- `fromUserOrDemo(item, i, total) -> WisdomItem`（kind: `user`）
- `fromNode(m, i, total) -> WisdomItem`（kind: `node`）
- 预留 `facility` / `manifest` 适配器（当前无数据源，先只定义 schema 与类型守卫，不接渲染）

### 2.2 SceneRenderer 边界

**SceneRenderer 负责（可合并）：**

1. `normalize(items)`：校验 kind、补 `slotKey`、去重。
2. `layout(items)`：统一调用 `sceneSlot(kind, slotKey, index, total)` 计算槽位。
3. `mount(container, items, registry)`：按 `kind` 从 registry 取 DOM 工厂，创建元素并写入 `dataset.kind` / `dataset.id`。
4. `bindInteractions(el, item, handlers)`：统一绑定 `oncontextmenu` + `pointerdown` 长按（650ms）+ `dataset.longpress` 去重 + 全局 `pointerdown` 关闭菜单；**菜单内容由调用方通过 `handlers.openMenu(item, x, y)` 提供**。
5. `diff/update(container, items)`：按 `slotKey` 复用已有 DOM，避免整块重建（阶段 3 才引入，前两阶段保持全量重建以零风险对齐现状）。

**SceneRenderer 不负责（明确不合并）：**

- 各 kind 的 CSS 类名、卡片结构、图标尺寸（由 `registry[kind].render(item)` 提供）。
- 菜单项集合与业务动作（`openSceneObjectMenu` 等仍归调用方）。
- 画布手势：`wheel` 缩放、`beginPan`、`beginPinch` 仍留在 `discover.js` 的 canvas 监听里，SceneRenderer **不接管**，只保证「节点上的 pointerdown 不冒泡成画布拖拽」这一约束不被破坏（L676 注释）。
- 空态文案与「推荐态传空数组」这类业务语义（L854）。
- 节点编辑器的图渲染（节点编辑器有自己的画布/连线模型，不接入 SceneRenderer）。

---

## 3. 分阶段迁移顺序（每阶段：改什么 / 回滚 / 真实浏览器验收）

> 通用回滚手段：每阶段独立提交，回滚 = `git revert` 该提交；阶段 1-2 通过 feature flag（如 `window.__SASES_SCENE_RENDERER__`）灰度，flag 关闭即回到旧路径。**验收必须用真实浏览器**（打开对应页面、实际操作、截图留档），不能只跑单测。

### 阶段 0：基线固化（只加不改）

- 改什么：新增 `static/modules/wisdom_item.js`（schema + 4 个适配器 + 类型守卫），不接入任何渲染路径；新增 `docs` 内的验收清单。
- 最小文件集合：`static/modules/wisdom_item.js`（新增）、`static/modules/boot.js` 或 `app-entry.js`（仅注册模块，不调用）。
- 回滚：删除新文件与注册行。
- 浏览器验收：打开智维空间页面，确认 DOM 结构、节点数量、控制台无报错，与改动前截图逐像素对比一致（因为未接入）。

### 阶段 1：SceneRenderer 接管「槽位 + 事件绑定」（场景对象与节点列表两处）

> 2026-12-27 validation finding: `renderWisdomScene()` calls only
> `renderMapNodes` and `renderDemoNodes`; it intentionally does not call
> `renderSceneObjects` (source comment: scene_objects must never be rendered
> directly on the Wisdom map). The scene-object SceneRenderer migration is
> therefore code-only/future and cannot be browser-validated on the live map.
> The `/scene/objects` API also defaults to published graphs only; the local test
> graphs are draft. Resolve this product-boundary question before treating the
> scene-object path as live.

- 改什么：新增 `static/modules/scene_renderer.js`（`normalize/layout/mount/bindInteractions`）；把 `renderSceneObjects`（L419-443）与节点列表渲染（L1018-1044）中重复的 `sceneSlot` 调用、`oncontextmenu`/`pointerdown` 长按/`dataset.longpress`/全局关闭菜单逻辑，替换为 `SceneRenderer.bindInteractions`。DOM 工厂仍用原内联代码，CSS 类名不变。
- 最小文件集合：`static/modules/scene_renderer.js`（新增）、`static/modules/discover.js`（仅 L419-443、L1018-1044 两段）。
- 回滚：flag 关闭 → 走原内联分支；或 revert 该提交。
- 浏览器验收（桌面 + 移动视口各一次）：
  1. 桌面：右键场景对象 → 菜单在鼠标位置弹出；点击空白处菜单关闭；右键节点条目同样行为。
  2. 移动（DevTools 触摸模拟）：长按 650ms 弹菜单；长按后抬手不触发 click（`dataset.longpress` 去重生效）；短按仍正常触发原点击行为。
  3. 画布：滚轮缩放、拖拽平移、双指 pinch 仍正常；点击节点不被 `setPointerCapture` 吞掉（L676 约束）。
  4. 截图对比改动前后 DOM 结构与视觉一致。

### 阶段 2：SceneRenderer 接管 `renderMapNodes` / `renderDemoNodes` 的布局与挂载

- 改什么：`renderMapNodes`（L451）与 `renderDemoNodes`（L948）改为「适配器 → `SceneRenderer.mount`」，DOM 工厂从原函数体抽出为 `registry.task.render` / `registry.user.render`，保持输出 HTML 完全一致。调用点 L285/L854/L288/L1011 不改签名。
- 最小文件集合：`static/modules/scene_renderer.js`、`static/modules/discover.js`（L451-520、L948-1011 区间）。
- 回滚：flag 关闭回旧函数体。
- 浏览器验收：
  1. 智维空间首屏：任务节点、用户/演示节点数量与位置与基线一致。
  2. 推荐态（L854 传 `tasks: []`）：任务区为空且无报错。
  3. `window.__wisdomData` 变更触发 L1011 重渲染：节点更新正确、无重复 DOM。
  4. 截图对比。

### 阶段 3：SceneRenderer 增量更新（可选，收益明确才做）

- 改什么：`mount` 增加按 `slotKey` 复用 DOM 的 diff 路径，减少重渲染抖动。
- 最小文件集合：`static/modules/scene_renderer.js`。
- 回滚：flag 关闭回全量重建。
- 浏览器验收：连续触发 3 次数据更新，观察节点不闪烁、不重复、事件监听不叠加（用 `getEventListeners` 或计数日志确认）。

### 阶段 4：ChatTransport 抽象（不改任何 UI）

> 2026-12-27 implementation finding: the node editor's normal send path calls
> `/node-graphs/{uid}/chat/main` (near the send button handler), while the
> `/intent` call at line 258 is the retry path (`retryLastIntent`). ChatTransport
> therefore needs an endpoint override and must cover both paths rather than
> blindly replacing only line 258. The transport module now accepts
> `endpoint`; node-editor integration was completed on 2026-12-27: the normal
> `/chat/main` send and the `/intent` retry both go through ChatTransport, and
> `api()` now accepts an optional AbortSignal. Browser smoke confirmed both
> paths: opening the chat panel, a mocked `/chat/main` failure produced the
> visible retry button, and clicking it invoked `/intent` through ChatTransport.
> Phase 4 is implemented; phase 5 (ChatView host migration) remains pending.

- 改什么：新增 `static/modules/chat_transport.js`，定义统一接口（见 §4），先只实现「节点编辑器 intent 发送」这一条现有路径的适配，`node_editor.html` 的 `api('POST','/node-graphs/{uid}/intent', ...)`（L258）改为调用 `ChatTransport.sendIntent(...)`，请求体与响应处理逐字段保持一致。
- 最小文件集合：`static/modules/chat_transport.js`（新增）、`static/node_editor.html`（仅 L258 附近发送调用）。
- 回滚：revert 该提交（单点替换）。
- 浏览器验收：
  1. 节点编辑器输入指令 → 发送 → 返回 ops → 画布应用修改，与基线一致。
  2. 构造一次失败响应（断网/后端 4xx），确认错误提示文案与基线一致。
  3. 截图对比聊天面板消息呈现。

### 阶段 5：节点编辑器聊天面板接入 ChatView 宿主（仅消息呈现与输入区）

- 改什么：把 `node_editor.html` 内联的 `chatAdd`、`persistChat`（L279-284，已用 `ChatEnvelope.normalize`）、`quoteBar`/`chatQuoteBar`（L154/160/272-273）、附件 `attachBtn`/`attachMenu`/`attach-chip`（L23/163）、`.msg-quote`/`.quote-chip`（L52/57）迁移到 `ChatView` 的宿主模式：节点编辑器提供容器与 `ChatTransport` 实例，ChatView 负责消息列表渲染、引用 chip、附件 chip、草稿。**不引入 `/messages/stream`**，节点编辑器仍走 intent 请求-响应。
- 最小文件集合：`static/node_editor.html`（移除内联 chatAdd/persistChat/quote/attach 逻辑，保留容器与样式）、`static/modules/chat_view.js`（新增宿主挂载入口）、`static/modules/chat_transport.js`。
- 回滚：flag `window.__NODE_EDITOR_CHATVIEW__` 关闭 → 走原内联实现（保留一个版本周期）。
- 浏览器验收：
  1. 节点编辑器：发送消息 → 消息气泡出现 → 引用节点 chip 显示 → 附件 chip 显示 → 点击引用跳转节点。
  2. 消息持久化：刷新页面后历史消息仍在（`persistChat` 行为等价）。
  3. 与智维空间聊天页对比：消息信封字段一致（`ChatEnvelope.normalize` 输出一致）。
  4. 截图对比。

### 阶段 6：清理

- 改什么：删除 flag 与旧内联分支、删除 `discover.js` 中被替换的重复事件绑定代码。
- 最小文件集合：`static/modules/discover.js`、`static/node_editor.html`、`static/modules/scene_renderer.js`、`static/modules/chat_transport.js`。
- 回滚：revert。
- 浏览器验收：重跑阶段 1-5 全部验收项。

---

## 4. ChatTransport 边界

### 4.1 接口（建议）

```js
// ChatTransport —— 只负责「把一条消息送出去并拿回结果」，不碰 DOM
{
  send(envelope, { signal, onEvent }): Promise<Result>,
  retry(envelope, { attempt, signal }): Promise<Result>,   // 仅对幂等/可重试错误
  cancel(handle): void,
  capabilities: {
    streaming: boolean,      // 节点编辑器 = false；聊天页 = true
    attachments: boolean,
    references: boolean,
    retry: boolean
  }
}
```

### 4.2 边界规则

- **发送**：输入统一为 `ChatEnvelope.normalize(...)` 产出的信封（`role/content/attachments/references`），节点编辑器现有 `persistChat`（L279-284）已走这条归一化，直接复用。
- **重试**：仅当 `capabilities.retry === true` 且错误属于可重试类别（网络超时、5xx）时由 transport 内部重试一次；4xx 与业务错误不重试，原样抛给 UI。重试不重复写本地消息（去重键 = envelope 的本地 id）。
- **流式**：`capabilities.streaming` 由宿主声明。**节点编辑器声明 `streaming: false`，不接 `/messages/stream`**；聊天页保持现有流式路径不变。`onEvent` 回调在非流式 transport 下只在最终结果时调用一次。
- **附件**：附件上传/选择 UI 归 ChatView 宿主；transport 只接收已归一化的附件描述（`file_reference.js` 的引用结构），不负责文件选择与预览。
- **引用**：引用 chip 的渲染归 ChatView；transport 只透传 `references` 数组。
- **取消**：`cancel(handle)` 通过 `AbortController` 中断在途请求；节点编辑器取消后不产生半截消息。

### 4.3 节点编辑器作为 ChatView 宿主的迁移步骤

1. 在 `node_editor.html` 保留聊天面板容器 DOM 与现有 CSS（`.chat-panel`、`.attach-bar`、`.quote-chip` 等），移除内联 `chatAdd`/`persistChat` 实现。
2. 实例化 `ChatView.mount(container, { transport: ChatTransport.createIntentTransport({ graphUid }), capabilities: { streaming: false, attachments: true, references: true, retry: true } })`。
3. `ChatTransport.createIntentTransport` 内部封装现有 `POST /node-graphs/{uid}/intent`（L258）与 `persistChat` 的持久化调用，请求/响应字段与现状逐字段对齐。
4. 引用节点：沿用 `quoteBar`/`chatQuoteBar` 的数据结构（`chatRefs`），由 ChatView 的引用 chip 组件渲染，点击行为仍由节点编辑器提供回调（跳转到对应节点）。
5. 附件：沿用 `attachBtn`/`attachMenu`/`attach-chip` 的交互，由 ChatView 的附件组件接管，文件引用结构走 `file_reference.js`。
6. 灰度：`window.__NODE_EDITOR_CHATVIEW__` 开关，默认关闭，验收通过后默认开启，下一版本删除旧分支。

---

## 5. 风险清单与明确不做的事项

### 5.1 风险

| 风险 | 影响 | 缓解 |
|---|---|---|
| `setPointerCapture` 吞掉节点 click（L676 注释） | 节点点击失效 | SceneRenderer 不接管 canvas 手势；验收项显式覆盖 |
| 长按 650ms 与移动端滚动冲突 | 误弹菜单 | 保留 `dataset.longpress` 去重与 `pointerdown` 全局关闭逻辑，移动视口实测 |
| `renderMapNodes` / `renderDemoNodes` 多处调用点（L285/L854/L288/L1011） | 漏改导致某路径仍走旧渲染 | 阶段 2 只改函数体不改签名，调用点零改动 |
| 节点编辑器 `persistChat` 与 ChatView 持久化格式不一致 | 历史消息丢失/字段错位 | 阶段 4 先做 transport 适配并对比 `ChatEnvelope.normalize` 输出 |
| 误把 `/messages/stream` 引入节点编辑器 | 行为改变、违反约束 | `capabilities.streaming: false` 硬约束 + 代码评审检查 |
| 内联脚本与模块加载顺序 | `ChatView` 未就绪时调用 | 宿主挂载前做 `ready` 检查，失败回退旧内联分支 |
| 样式类名冲突（`.chat-panel` 等在两处定义） | 视觉回归 | 阶段 5 只迁移逻辑不迁移 CSS，截图对比 |

### 5.2 明确不做

- 不合并智维空间与节点编辑器的界面/布局/CSS。
- 不把 `/messages/stream` 接入节点编辑器。
- 不改动 `sceneSlot` 的槽位算法与画布平移/缩放/pinch 手势实现。
- 不改动 `openSceneObjectMenu` 的菜单项集合与业务动作。
- 不引入 `facility` / `manifest` 的实际数据源（只定义 schema）。
- 不改积分账本、Hive 拓扑、发布流程、凭据读取。
- 不在本轮修改任何生产代码（本文档为唯一产出）。

---

## 6. 各阶段最小文件改动集合汇总

| 阶段 | 文件 | 改动性质 |
|---|---|---|
| 0 | `static/modules/wisdom_item.js`（新）、`static/modules/boot.js` 或 `app-entry.js` | 新增模块 + 注册 |
| 1 | `static/modules/scene_renderer.js`（新）、`static/modules/discover.js`（L419-443、L1018-1044） | 新增 + 替换事件绑定 |
| 2 | `static/modules/scene_renderer.js`、`static/modules/discover.js`（L451-520、L948-1011） | 替换布局/挂载 |
| 3 | `static/modules/scene_renderer.js` | 增量 diff（可选） |
| 4 | `static/modules/chat_transport.js`（新）、`static/node_editor.html`（L258 附近） | 新增 + 单点替换 |
| 5 | `static/node_editor.html`、`static/modules/chat_view.js`、`static/modules/chat_transport.js` | 宿主迁移 |
| 6 | `static/modules/discover.js`、`static/node_editor.html`、`static/modules/scene_renderer.js`、`static/modules/chat_transport.js` | 清理旧分支 |

---

## 7. 未决问题（需在对应阶段开工前确认）

1. `renderMapNodes` 与 `renderDemoNodes` 是否也绑定了右键/长按菜单？本轮只确认了 `renderSceneObjects`（L437-443）与节点列表（L1022-1044）两处。
2. `facility` / `manifest` 两类 item 的真实数据源与字段尚未确认，schema 先占位。
3. 节点编辑器 `persistChat` 的持久化目标（本地存储还是后端接口）需在阶段 4 前确认，以决定 transport 是否包含持久化。
4. `chat_view.js` 当前是否已有「宿主模式」挂载入口，还是只服务聊天页，需在阶段 5 前定向阅读确认。
5. 移动端长按 650ms 与浏览器原生 contextmenu 的触发顺序在目标 WebView 上的实际表现需真机验证。
