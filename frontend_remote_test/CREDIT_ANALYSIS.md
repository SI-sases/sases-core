# 节点编辑器积分扣除链路分析

## 1. 远程 B 账号与积分

远程 B 本地 users.db 实测：

```text
users:
  id=1 username=saa555555 credits=0
  id=2 remote_non18m credits=0
  id=4 remote_9btdll credits=0
  id=6 remote-agi-38 credits=0

credit_accounts: []
```

为测试节点编辑器运行，通过远程 B 的本地 `credit_service.add_credit` 写入：

```text
user_id = 1
amount = 20
action = 管理员测试积分
detail = node editor run verification
event_type = admin_test
```

结果：

```text
ADD True
BAL 20.0
```

该方式通过 `credit_service.add_credit` 走：

```text
mint:credits -> user:1
写 credit_ledger
同步 users.credits 投影
写 contribution_log
```

不是直接 UPDATE users.credits。

## 2. 当前节点编辑器扣积分位置

文件：

```text
core/services/node_graph_run_service.py
```

价格：

```text
NODE_PRICES = {"si.agent": 2.0, "si.subagent": 2.0}
```

当前只对：

```text
si.agent
si.subagent
```

报价 2 积分；其他节点价格为 0。

## 3. 扣积分时机

```text
GET /node-graphs/{graph_uid}/quote
POST /node-graphs/{graph_uid}/run {dry_run:true}
```

只报价/计划，不扣款。

真正扣款仅发生在：

```text
POST /node-graphs/{graph_uid}/run
POST /node-graphs/{graph_uid}/run-async
     -> node_graph_run_service.run(dry_run=false)
```

实际顺序：

```text
1. 计算 quote_graph 的 estimated_cost
2. 校验 max_cost
3. 创建 node_graph_runs
4. 如果 cost > 0：
   credit_ledger_service.hold_cur(
     user:<id> -> graph_run:<run_id>, cost,
     business_type=graph_run
   )
5. 执行节点图
6. 如果 status == completed：
   settle_cur(graph_run -> platform:pool)
7. 如果 status != completed：
   refund_cur(graph_run -> user)
8. sync users.credits 投影
```

## 4. 余额不足时的行为

余额不足时，`hold_cur` 会抛出：

```text
insufficient funds
```

`run-async` 外层捕获异常并把 run 标记为 failed；没有进入节点执行。
前端看到：

```text
运行 failed ... 失败: insufficient funds
```

这与当前 B 账号 `credits=0` 的历史结果一致。

## 5. 与节点编辑器功能按钮的关系

以下操作当前没有找到独立扣积分代码：

```text
保存图
版本历史
新建图
添加/删除节点
报价
导出/导入
发布
框选/缩放/小地图/适应画布
对话/AGI帮我
```

节点编辑器的积分扣除集中在“运行节点图”。

## 6. 其他扣积分代码

搜索到但不属于节点编辑器运行链路的旧/独立扣积分逻辑：

```text
core/services/message/send.py
  脚本执行扣 3 积分

core/services/supervisor/runs.py
  自主模式按轮次扣 CREDITS_PER_ROUND

core/services/market_service.py
core/services/agent_service.py
core/services/group_task_service.py
core/services/credit_service.py
```

这些不应当在“节点编辑器积分”调查中混入，除非执行路径实际调用它们。

## 7. 历史来源

git 记录：

```text
6bd98b36 feat: graph run quote and credit hold
9852a858 feat: async graph runs with polling
```

`NODE_PRICES` 和 hold/refund 逻辑可追溯到 2026-12-13 的 graph run quote/credit hold 提交。

## 8. 判断

当前节点编辑器扣积分是：

```text
旧版本引入的 agent/subagent 节点运行押金/结算逻辑
不是所有按钮都扣
不是前端页面直接扣
```

用户本次只要求查清楚和加测试积分；本轮没有修改扣积分代码。

## 9. 需要进一步验证的问题

```text
1. 加积分后，节点编辑器运行是否真正成功
2. 成功运行后扣 2 积分，还是因节点失败而退款
3. 异常/中断/服务重启时，graph_run 的 hold 是否会泄漏
4. run-async 外层异常是否可能在 hold 后没有 refund
5. 是否应该把 credit 计费从旧节点图运行器迁移到统一计费入口
6. si.agent / si.subagent 之外的节点是否应收费（需要产品决定）
```

## 10. 本次已执行与验证

### 10.1 积分写入

在远程 B 的 PowerShell 中通过 `credit_service.add_credit` 写入测试积分：

```text
user_id=1
amount=20
```

结果：

```text
ADD True
BAL 20.0
```

远程 B 查询结果：

```text
USERS [(1,'saa555555',20.0), (2,'remote_non18m',0.0), (4,'remote_9btdll',0.0), (6,'remote-agi-38',0.0)]
ACCOUNTS [('user:1',20.0), ('mint:credits',-20.0)]
```

说明积分写入已经进入 ledger 账户和 users.credits 投影。

### 10.2 直接服务运行验证异常

尝试直接在远程 B 用：

```python
node_graph_run_service.run(
  user_id=1,
  owner_sases_id="sases_c038b9fj",
  graph_uid="g_dc2b138c2526f143",
  dry_run=False,
  approve=True,
  max_cost=2.0
)
```

结果：

```text
KeyError: graph not found
```

但同一远程 B 的 users.db 可以查询到：

```text
用户 sases_id = sases_c038b9fj
图 g_dc2b138c2526f143 的 owner_sases_id = sases_c038b9fj
DB_PATH = D:\sases\core\..\users.db
```

同时前端可以通过带 `graph_uid` 的 URL 打开这张图。

因此在做任何扣积分代码修改前，必须先查清：

```text
服务层 get_graph 使用的 owner/graph 参数是否与直接服务调用一致
是否存在服务器进程与脚本的 DB_PATH / 数据库连接差异
前端 API 请求实际使用的用户/owner 映射
是否存在 graph_uid 字符串或缓存差异
```

在查清前，不把“加积分后节点图运行”标记为通过。

## 11. 本地已关闭节点图扣费

已修改本地源码：

```text
core/services/node_graph_run_service.py
```

将：

```python
NODE_PRICES = {"si.agent": 2.0, "si.subagent": 2.0}
```

改为：

```python
NODE_PRICES: dict[str, float] = {}
```

并修改本地 `static/node_editor.html`：

```text
预计 0 积分 -> 确认后开始执行
节点图运行免费
报价无费用时显示免费
```

本地验证结果：

```text
NODE_PRICES {}
quote_graph({si.agent, si.subagent}) -> estimated_cost 0.0
```

当前已推进到远程：

```text
2026-12-18：构建 release35（20261218-release35-full）
HZ manifest：已更新
remote B：已热更新到 release35 / 20261218.2
包内已验证 NODE_PRICES = {}
旧 hold/settle/refund 代码目前只是因 NODE_PRICES 为空而不会触发
```

仍未完成：

```text
release35 的 quote=0 与“运行不产生 graph_run 扣费”尚未通过前端/API重新回归
graph not found 服务层异常尚未解决
主 AGI 的 DSML tool-call 输出问题仍阻止自动诊断
```

## 12. 当前建议

先不改扣积分代码；先完成一次有积分的运行回归：

```text
运行前：users.credits = 20
运行节点图
运行后：确认 users.credits、credit_accounts、credit_ledger
若 completed：预期 platform:pool 收到 2，用户扣 2
若 failed/partial：预期退款回用户 2
```

只有确认上述链路后，再决定是否修复旧逻辑、统一计费或取消节点图扣费。


## 13. graph not found 根因（2026-12-18）

通过 SASES 内置远程 `node_graphs_status` 取得真实数据：

```text
user id=1 username=saa555555 sases_id=sases_c038b9fj
graph g_dc2b138c2526f143 owner_sases_id=sases_c038b9fj
```

此前直接服务测试传入的是 `sases_c038b9f`（少最后的 j），因此报 `graph not found`。

结论：

```text
不是 node_graph_service 或 DB_PATH 的 bug
是测试参数抄错 owner_sases_id
正确 owner：sases_c038b9fj
```

远端 release35 已包含 NODE_PRICES = {}；仍需用正确 owner 做 quote/run 回归。

## 14. DSML tool-call 修复（release36）

主 AGI 调用工具时返回原始 DSML：

```text
<｜｜DSML｜｜ calls>
<｜｜DSML｜｜ invoke name="...">
```

本地 `agent_loop.py` 已增加 DSML -> OpenAI tool_calls 适配：

```text
_parse_dsml_tool_calls(content)
```

并构建 release36：

```text
version：20261218.3
build：20261218-release36-full
```

release36 已更新到远程 B，主 AGI 通过内置远程成功执行 run_python（DSML 解析已验证）。

## 15. release36 最终验证结果（2026-12-18）

通过 SASES 内置远程 `main_agi_task` 在远程 B 实际执行：

```text
FOUND True
NODE_PRICES {}
QUOTE 0.0
```

随后实际调用节点图运行（图 g_dc2b138c2526f143）：

```text
RUN failed gr_adaac68e96fe42a1 0
RESULTS [{"ok": false, "error": "si.agent requires config.prompt"}]
BAL 20.0
```

结论：

```text
graph not found 已确认是旧测试 owner 少 j，不再存在
节点图报价 0
运行 charged=0
用户余额仍为 20
运行失败原因是 si.agent 缺少 prompt 配置，不是积分不足
```

内置远程 main AGI 已能执行工具并返回 stdout；DSML 解析修复生效。

排查中还发现并已恢复：

```text
restart_client 会 taskkill run_forever 进程树，连同 client_ops_agent 一起杀掉
因此重启后远程 ops 队列停摆，必须手工重启 SASES 和 ops agent
```

该问题已在本地修复并进入 release37：

```text
client_ops_agent.restart_client 不再 taskkill run_forever 进程树
改为调用受监督的 /system/restart
由 run_forever 重启 uvicorn
ops agent 保持存活
```

release37 已更新到远程 B（20261218.4 / 20261218-release37-full）。

release37 实际验证：

```text
status：release37
restart_client：{"restarting": true, "mode": "supervised_endpoint"}
restart 后 status：done，agent_pid 保持不变
```

安全重启修复生效：server 重启后 ops agent 不再被杀。
```
