# SASES 剩余未完成内容与执行计划

更新时间：2026-12-18 22:25 Asia/Shanghai

## 最新已执行（release49/50）

```text
release49：group 嵌套深度上限 4、自引用保护
release50：group 多输入 input_map 映射、output_node 缺失明确错误
```

本地验证：

```text
自引用 group：failed，si.group cannot reference its own graph
多输入组：video + audio -> group -> mux_audio -> output，RUN completed charged=0
```

## 1. 当前基线

```text
remote B：release48 / 20261218.15
HZ：f15fd5c8 / node-versioning
节点编辑器：CDK 保持关闭，开发预览可访问
节点图运行扣费：0
核心代码：NodeSpec 端口/config_fields、si.output、si.group、图片/3D/视频/音频节点已接入
```

已验证：

```text
图片 -> 3D -> MP4 -> output：远程通过、charged=0
视频 + 音频 -> mux：本地通过
多音频拼接：远程通过
自然语言 -> 4 节点链 -> 运行 -> MP4：远程通过
restart_client 安全重启：通过
HZ node_graphs_status allowlist：通过
group viewer 打开/关闭：无头真实浏览器通过
group 内联子图：远程通过
group graph_uid 引用子图：远程通过
chat/main 输出节点 fallback：远程通过
```

## 2. 尚未完成（按优先级）

### P0：节点编辑器结构收尾

#### 2.1 group 安全边界

现状：group 可以递归执行，但没有完整的嵌套深度、自引用和循环引用保护。

需要：

```text
group 直接引用自己的 graph_uid 时拒绝
group A -> B -> A 拒绝
嵌套超过 N 层拒绝
子图缺少 output_node 时明确错误
子图执行失败时返回可定位的子 run_id
```

验收：

```text
自引用图运行返回明确错误
嵌套 3 层成功
嵌套超过限制失败且不耗资源
错误结果写入 node_graph_results
```

#### 2.2 group 多输入/多输出

现状：

```text
group 目前外部只有一个 any 输入
inner node 的字段注入依靠 input_node/input_field
```

需要：

```text
输入映射：外部多个输入 -> 子图多个内部节点/字段
输出映射：子图多个最终节点 -> 外部多个输出端口
保留单输入兼容
```

验收：

```text
组接收 video + audio
组内部 mux_audio
组输出最终 MP4
组接收图片 + 音频，输出带音频视频
```

#### 2.3 group 图形化编辑完整化

现状：

```text
已有 group viewer 白盒查看/关闭
已有 graph_uid 引用和“打开组图”按钮
尚无组内拖拽编辑、字段映射可视化
```

需要：

```text
打开组图后能编辑并保存
父组引用自动更新
父组运行读取最新子图
组输入/输出映射可视化
```

### P0：主 AGI 前端入口

现状：

```text
chat/main API 已验证能补 si.output
自然语言 intent planner 已验证能生成完整 4 节点链
但浏览器内聊天框真实输入、发送、等待、结果查看未完成回归
```

需要：

```text
节点编辑器聊天框输入自然语言
发送
检查 graph_changed
检查节点与连线
点击运行
检查最终 MP4/STL
```

验收：

```text
从真实浏览器完成
不依赖直接调用服务方法
失败可定位
```

### P0：前端全量回归

当前旧清单仍有未完成：

```text
SASES 登录/注册/重置密码/语言/弹窗
聊天框空输入/英文/Emoji/多行/粘贴/长文本/发送/停止/附件/语音/智能体/模式/更多
智能体页
我的页二维码、账号与安全、授粉计划、记忆、通知、隐私、语言、节点身份、CDK、关于、重启服务、退出登录
发现页
智维空间内部节点/刷新/详情/可见性/新建/地图卡片/返回
节点编辑器 79 个静态按钮 + 动态菜单
好友/群组/Hive/设备与远程/登录/注册/重置密码/价格/转账/能力事件
```

需要改为逐项执行、逐项记录：

```text
动作
实际结果
证据
是否修改数据
失败原因
```

### P1：视觉与媒体质量

现状：

```text
3D 渲染是基础软件渲染
3D 建模是图片浮雕 STL
媒体处理基础但可运行
```

后续：

```text
更高质量 3D 光照/材质/动画
独立帧序列节点
视频/音频多轨时间线
更完整的导出格式
```

### P1：基础设施

```text
HZ 80/443 安全组仍阻断
正式 HTTPS 未完成
临时 port22 重定向/manifest 仍需清理计划
```

## 3. 执行顺序

### 第一批：稳定性

```text
1. group 嵌套深度/自引用/循环保护
2. group 缺 output_node 的错误信息
3. 运行结果中的 sub_run_id 追踪
4. 回归 group inline + graph_uid 两条路径
```

### 第二批：前端主流程

```text
1. 节点编辑器聊天框真实发送
2. 自然语言生成完整链
3. 运行并查看最终产物
4. 记录浏览器证据
```

### 第三批：前端全量

```text
按 INVENTORY.csv 逐页逐按钮执行
优先 P0/P1
不破坏测试账号数据
```

### 第四批：发布

```text
本地验证
构建下一 release
HZ manifest
remote B 内置远程更新
安全重启
回归
回滚路径
```

## 4. 本轮建议立即执行

```text
先做 group 嵌套深度/自引用/循环保护
再对 group inline 与 graph_uid 两条路径做运行回归
之后进入浏览器 chat/main 主流程
```

## 5. 不执行项

```text
不开启 CDK
不绕过节点编辑器计费历史决策
不改其他扣积分路径
不强改 HZ 80/443
不在没有备份时删除远程数据
```
