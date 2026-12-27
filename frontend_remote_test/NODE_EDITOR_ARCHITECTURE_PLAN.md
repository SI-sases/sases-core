# 节点编辑器执行链与 ComfyUI 式结构改造方案

## 已实施的第一段结构改造（release38）

```text
官方节点 si.output：最终输出节点，接收 any 输入，保存最终结果与 artifact
si.media.video.mux_audio：输入端口扩展为 video + audio 两个端口
通用媒体上游绑定：从 edge 的上游结果自动填充 path/video/audio 配置
官方资产同步：确保新官方节点进入 node_assets 调色板
前端：si.output 端口/分组、mux_audio 双输入
```

本地 smoke：

```text
si.3d.box -> si.output
RUN completed charged=0
si.output 返回 final、artifact_id、url、format=stl
```

远程 release38 验证（通过 SASES 内置远程 main_agi_task）：

```text
GRAPH g_495b9902d1c7f432
RUN completed 0
OUT si.output:
  source_type：si.3d.box
  output：D:\sases\data\artifacts\box_8ced05c27bcd4ac2.stl
  artifact_id：art_8770d226d88857e1
  format：stl
  final：true
```

后续仍待实施：前端完整回归。

## release45：config schema 统一

```text
node_spec_service.CONFIG_FIELDS
  统一节点配置字段定义
node_asset_service /node-assets
  返回 config_fields
前端 node_editor
  删除硬编码 MEDIA_FORM_FIELDS
  从 /node-assets 动态填充
```

已覆盖媒体、图片加载、3D 图片和 3D 渲染等配置字段。

## release46：内置浏览器验证路径修复

```text
verify_ui 增加用户目录 Chrome 和 Edge 路径
支持 %LOCALAPPDATA%\Google\Chrome\Application\chrome.exe
支持 Microsoft Edge 作为 fallback
```

changelog：

```text
release46 已构建并进入远程更新
```

远程 release45 验证：

```text
si.image.load [['path','图片路径']]
si.3d.render [['frames','帧数'],['fps','帧率'],['width','宽度'],['height','高度']]
si.media.video.mux_audio [['video','视频'],['audio','音频'],['output','输出路径（可选）']]
```

## release44：组节点白盒查看

```text
节点编辑器 inspector 增加“查看组子图”
弹出 SVG 白盒视图，展示 config.graph 内部节点和连线
支持关闭
仍通过 config JSON 编辑组子图
```

真实浏览器已刷新 release44 节点编辑器页面并加载成功。

release46 无头 Chrome/Edge 自动验证：

```text
点击 si.group 节点
点击 groupView
GROUP_VIEWER_OPEN exists=true
点击 groupViewerClose
CLOSED_AFTER exists=true
ERR exists=false
```

组子图白盒打开和关闭已通过真实浏览器验证。

## release43：NodeSpec-aware 主 AGI 图规划

```text
node_graph_intent_service
  可用节点注入 ports
  prompt 要求完整链路：
    图片 -> si.image.load -> si.3d.image -> si.3d.render -> si.output
    视频 + 音频 -> mux_audio -> output
    多音频/多视频 -> concat -> output
  最终必须接入 si.output
  不再只生成孤立节点
```

远程 release43 自然语言端到端验证：

```text
请求：输入一张图片，生成3D模型，并渲染成8帧MP4，最后输出结果
生成 ops：7 条
节点类型：
  si.image.load
  si.3d.image
  si.3d.render
  si.output
RUN completed 0
output：D:\sases\data\artifacts\render_44516101c16c4288.mp4
artifact_id：art_d66737beb3c9d997
si.output final=true
```

## release42：NodeSpec 端口注册表

```text
core/services/node_spec_service.py
  统一 PORT_TYPES
node_graph_service
  使用 node_spec_service.PORT_TYPES，不再维护重复字典
node_asset_service
  /node-assets 返回每个节点的 ports
前端 node_editor
  从 /node-assets 的 ports 构建 MEDIA_PORTS
  删除硬编码 MEDIA_PORTS
```

本地 API 验证：

```text
si.output -> {in:[any], out:[]}
si.group -> {in:[any], out:[any]}
si.media.video.mux_audio -> {in:[video,audio], out:[video]}
si.image.load -> {in:[], out:[image]}
```

远程 release42 验证（内置远程 main_agi_task）：

```text
si.output {in:[any], out:[]}
si.group {in:[any], out:[any]}
si.media.video.mux_audio {in:[video,audio], out:[video]}
si.image.load {in:[], out:[image]}
```

前端浏览器验证：

```text
remote B 已在 UU 远程桌面浏览器刷新 release42 节点编辑器
页面加载成功
节点和端口渲染正常
未出现 PORT_TYPES/MEDIA_PORTS JavaScript 中断
```

## release41：内联 si.group 组节点

```text
si.group
  config.graph：内联子图
  config.input_node / input_field：外部输入注入到子图节点配置
  config.output_node：指定子图输出节点
  执行：创建临时子图运行 -> 递归运行 -> 删除临时子图
  返回：sub_run_id + final
```

本地 smoke：

```text
si.image.load
  -> si.group(
       graph: si.3d.image -> si.output,
       input_node=m, input_field=path, output_node=o
     )
  -> si.output
RUN completed charged=0
group result sub_run_id=gr_bf54f86f627ca3ec
final stl artifact=art_9920928209ea60b2
```

远程 release41 验证：

```text
GRAPH g_d115e57b14ce8049
RUN completed 0
group sub_run_id=gr_da1aa901a593d95c
final STL:
  D:\sases\data\artifacts\image_dd3f27cd1022465f.stl
  artifact_id=art_aa0e58aed8721a5b
si.output final=true
```

## release40：多视频/多音频拼接

```text
si.media.audio.concat / si.media.video.concat
  允许同一输入端口连接多条边（MULTI_INPUT_NODES）
  上游结果按边顺序组装为 config.inputs
  前端端口类型改为 audio/video
```

本地 smoke：

```text
两个 si.media.audio.load
  -> si.media.audio.concat
  -> si.output
RUN completed charged=0
output=media_c83afd10fac349cc.wav
```

远程 release40 验证：

```text
GRAPH g_b7df3b16ef3577fa
RUN completed 0
inputs:
  D:\sases\data\artifacts\release40_remote_a1.wav
  D:\sases\data\artifacts\release40_remote_a2.wav
output: data\artifacts\media_a5a03e61053244f8.wav
artifact_id: art_41fb01f07754ad52
```

## release39 继续实施的结构能力

```text
si.image.load：图片输入节点
si.3d.image：支持 image 输入端口，可从上游图片建模
si.3d.render：把上游几何渲染为 MP4（纯 Python 软件渲染 + ffmpeg）
si.media.video.mux_audio：video + audio 双输入，自动绑定上游配置
```

本地端到端 smoke 已验证：

```text
si.image.load -> si.3d.image -> si.output         RUN completed charged=0
si.3d.box -> si.3d.render -> si.output             RUN completed charged=0，输出 MP4
si.media.video.load + si.media.audio.load
  -> si.media.video.mux_audio -> si.output          RUN completed charged=0，输出 MP4
```

远程 release39 端到端验证（SASES 内置远程 main_agi_task）：

```text
GRAPH g_bfc2cccdd8d7cb34
RUN completed 0
si.image.load -> si.3d.image -> si.3d.render -> si.output
si.3d.render output:
  D:\sases\data\artifacts\render_f218b088acbe4650.mp4
  format=mp4, frames=8, fps=8, 256x256
  artifact_id=art_3dabd9cc16e4497b
si.output final=true
```

## 1. 本次先查到的现状

### 1.1 CDK 与扣积分

```text
feature_flag_service.DEFAULTS：node_editor=False
CDK：cdk_service / features/cdk/redeem
当前远程 B：节点编辑器未激活（开发预览）
```

节点编辑器现在还没有正式开启，执行节点图再扣积分不合理。

已检查扣积分位置：

```text
core/services/node_graph_run_service.py

NODE_PRICES 原来：
  si.agent = 2
  si.subagent = 2
```

扣积分时机：

```text
报价 GET /quote：不扣
run dry_run=true：不扣
run/run-async dry_run=false：
  hold user -> graph_run
  执行节点图
  completed：settle 到 platform:pool
  failed/partial：refund 回 user
```

这是 2026-12-13 的旧 graph run quote / credit hold 逻辑，属于节点图运行器的旧计费实现，不是前端按钮扣费。

### 1.2 已在本地做的扣费关闭

已修改本地代码：

```text
core/services/node_graph_run_service.py
  NODE_PRICES = {}
```

并调整节点编辑器前端提示：

```text
有费用：显示“预计 N 积分”
无费用：显示“确认后开始执行。”
报价：显示“当前节点图运行免费”
计划：显示“免费”
```

本地验证：

```text
NODE_PRICES {}
quote_graph({si.agent, si.subagent}) -> estimated_cost 0.0
```

注意：

```text
当前只是本地源码修改
远程 B 仍运行 release34，尚未热更新
旧 hold/settle/refund 代码尚未删除，只是价格清零
```

### 1.3 当前节点编辑器结构

前端已有：

```text
节点
连线
节点输入/输出端口颜色
MEDIA_PORTS
拓扑顺序执行
节点结果
导出节点：
  si.image.export
  si.media.video.export
  si.3d.export
  si.document.write
  si.music.midi.export
```

但当前存在结构性问题。

## 2. 当前执行链的主要问题

### 2.1 端口类型定义重复

```text
core/services/node_graph_service.py: PORT_TYPES
static/node_editor.html: MEDIA_PORTS
```

两处维护同一套端口定义，容易漂移。

### 2.2 执行引擎没有统一上游数据绑定

`node_graph_run_service.py` 目前按节点类型写了很多分支：

```text
图片/文档：部分通过上游结果填 config.path
音乐：把 upstream 传给 music_service
3D：把 upstream 传给 geometry_service
媒体：多数只读取 config.path / config.inputs
agent：只读取 config.prompt，不接收上游
```

所以当前不是任意：

```text
A -> B -> C
```

都能自动传递数据。

### 2.3 多输入节点不完整

当前一些多输入节点把输入写在 config 中：

```text
si.media.video.mux_audio：config.video / config.audio
si.media.video.concat：config.inputs
si.media.audio.concat：config.inputs
si.image.composite：config.layers
si.document.write：config.content
```

没有完整的多输入端口和连线自动绑定。

### 2.4 没有统一的结果节点

当前每个节点各自把结果写入 `node_graph_results`，部分节点注册 artifact，但没有一个通用的：

```text
结果/输出节点
最终预览面板
最终导出节点
```

### 2.5 没有组节点/子图

当前 catalog 中没有：

```text
group node
subgraph node
输入组节点
输出组节点
```

无法把“图片 -> 3D -> 渲染 -> 视频 -> 音频合成 -> MP4”封装成一个可复用组。

### 2.6 图片到 3D 到 MP4 的链路缺少节点

当前有：

```text
si.3d.image -> si.3d.transform -> si.3d.export
```

但还缺少：

```text
图片输入节点（通用）
3D 渲染为视频帧/视频节点
3D 动画/序列节点
3D 到最终 MP4 的统一输出节点
```

### 2.7 主/子 AGI 只能提图修改，不能完整白盒交付

当前：

```text
node_graph_intent_service：
  prompt + 当前图 + catalog
  只输出 ops
  有 3D 特定规则
  但没有完整端口契约、输入绑定、导出结果验收
```

它还不能稳定做到：

```text
自然语言 -> 输入绑定 -> 全节点图 -> 执行 -> 修复 -> 最终文件
```

## 3. 目标结构

目标：让节点编辑器成为 ComfyUI 式的白盒 DAG 执行系统。

### 3.1 统一 NodeSpec

每个节点由服务端注册一份 NodeSpec：

```json
{
  "node_type": "si.media.video.mux_audio",
  "title": "混入音频",
  "category": "media/video",
  "inputs": [
    {"name": "video", "type": "video", "required": true},
    {"name": "audio", "type": "audio", "required": true}
  ],
  "outputs": [
    {"name": "video", "type": "video"}
  ],
  "config_schema": {...},
  "capabilities": ["video", "audio", "ffmpeg"],
  "exportable": true
}
```

前端不再维护第二套 `MEDIA_PORTS`，直接从 `/node-assets` 渲染端口。

### 3.2 统一数据协议

每条边：

```json
{
  "from": "node-a",
  "from_port": "image",
  "to": "node-b",
  "to_port": "image"
}
```

节点结果统一成：

```json
{
  "status": "ok",
  "outputs": {
    "video": {
      "artifact_id": "art_xxx",
      "path": "data/artifacts/xxx.mp4",
      "url": "/artifacts/xxx.mp4",
      "type": "video",
      "format": "mp4",
      "mime": "video/mp4"
    }
  },
  "artifacts": [],
  "logs": [],
  "error": ""
}
```

执行器只做：

```text
取上游输出 -> 按端口绑定输入 -> 调用 NodeSpec handler -> 写入输出
```

不再为每个节点类型写散乱的 config.path 注入。

### 3.3 通用执行引擎

```text
validate graph
  -> cycle check
  -> port type check
  -> required input check
  -> config schema check
  -> topological order
  -> dependency-ready queue
  -> per-node timeout/retry
  -> per-node result/artifact/log
  -> failure feedback
  -> output node collection
```

支持：

```text
多输入端口
多输出端口
多张图片
多段视频
多段音频
可选输入
组节点
```

### 3.4 最终输出节点

新增官方节点：

```text
si.output
或 si.result.export
```

能力：

```text
接收 any 类型的最终结果
显示预览
显示 artifact 名称、格式、大小
导出文件
记录最终产物
```

输出节点作为最终验收点：

```text
没有 output 节点：提示“未指定最终输出”
有 output 节点：显示最终产物并允许下载
```

## 4. 节点链设计示例

### 4.1 输入图片 -> 3D 建模 -> 导出

目标链路：

```text
si.image.load（新增）
  -> si.3d.image
  -> si.3d.transform
  -> si.3d.export
  -> si.output
```

输入：

```text
用户上传图片或输入 /uploads/xxx.png
```

输出：

```text
STL/OBJ/GLB 文件
```

需要新增或改造：

```text
si.image.load：通用图片输入节点
si.3d.image：input port image，不再只读 config.path
si.3d.export：output port artifact
si.output：最终文件输出
```

### 4.2 图片 -> 3D 建模 -> 渲染 -> MP4

目标链路：

```text
si.image.load
  -> si.3d.image
  -> si.3d.transform
  -> si.3d.render（新增）
  -> si.media.video.frames_to_video（新增）
  -> si.output
```

视频节点还需要支持：

```text
帧序列输入
FPS
分辨率
时长
编码格式
```

### 4.3 视频 + 音频 -> MP4

现有节点需要端口化：

```text
si.media.video.load -> video
si.media.audio.load -> audio
si.media.video.mux_audio(video, audio) -> video
si.media.video.export -> output
si.output
```

当前 `si.media.video.mux_audio` 需要改成：

```text
inputs: video, audio
outputs: video
```

不再依赖：

```text
config.video / config.audio
```

### 4.4 音乐节点 -> 音频 -> 视频

```text
si.music.score
  -> si.music.render
  -> audio
si.media.video.load
  -> video
video + audio -> si.media.video.mux_audio
  -> si.output
```

### 4.5 多视频/多音频拼接

```text
video1 + video2 + video3 -> si.media.video.concat -> output
audio1 + audio2 -> si.media.audio.concat -> output
```

需要支持：

```text
可变数量输入端口
或数组输入端口
```

## 5. 组节点/子图

新增：

```text
si.group
```

或把图作为子图引用：

```text
组节点 inputs:
  暴露当前图的外部输入
组节点 outputs:
  暴露当前图的最终输出
```

内部结构：

```text
si.group(image)
  -> image -> 3d -> render -> mux_audio -> output
```

组节点白盒显示：

```text
展开：看到内部全部节点/连线/输入/输出
折叠：作为一个节点接入主图
```

执行：

```text
主图将输入绑定到组输入
递归执行子图
子图 output 成为组输出
```

必须限制：

```text
最大嵌套深度
防止循环引用
子图版本
子图输入输出类型校验
```

## 6. 主/子 AGI 白盒工作流

目标：用户只给自然语言和输入文件，主/子 AGI 自主完成。

### 6.1 输入绑定

用户上传图片：

```text
附件 -> 创建或复用 si.image.load
附件 URL/file_id -> config
```

用户要求“做一个 3D 模型”：

```text
主 AGI 读取 NodeSpec
自动生成：
si.image.load -> si.3d.image -> si.3d.transform -> si.3d.export -> si.output
```

### 6.2 规划与确认

```text
1. 读取自然语言
2. 读取 NodeSpec 和当前图
3. 生成 ops
4. 服务端 validate_graph
5. 前端显示白盒计划：
   输入、节点、连线、预计输出
6. 用户确认后执行
7. 每个节点显示运行状态
8. 失败节点带错误反馈
9. 子 AGI 修复
10. output 节点输出最终文件
```

### 6.3 主 AGI / 子 AGI 职责

```text
主 AGI：
  理解目标
  拆解步骤
  选择节点链
  调度子 AGI
  汇总结果
  给用户最终输出

子 AGI：
  生成局部节点图
  填配置
  检查端口类型
  修复失败节点
  不私自修改非目标节点
```

### 6.4 白盒要求

必须展示：

```text
原始输入
节点类型
节点配置
节点输入输出端口
连线
执行顺序
节点状态
节点日志
artifact 路径
最终 output
导出格式
```

不能只显示“已完成”而不显示节点链。

## 7. 分阶段实施

### Phase 0：关闭节点编辑器扣费

已完成本地：

```text
NODE_PRICES={}
前端无费用提示
```

待完成：

```text
构建 release35
热更新 remote B
验证 quote=0
验证 run 不调用 credit hold
验证 credit_ledger 无新增 graph_run 扣费
```

暂不开启 CDK。

### Phase 1：统一端口与执行协议

```text
NodeSpec 统一
删除 PORT_TYPES / MEDIA_PORTS 重复
边使用 from_port/to_port
结果统一 outputs/artifacts
执行器统一 upstream resolver
多输入/多输出支持
```

验收：

```text
image -> image
image -> 3D
video + audio -> mux
music -> audio -> video
```

### Phase 2：最终输出节点

```text
新增 si.output
新增最终结果面板
支持 mp4/wav/png/stl/obj/glb/docx
显示 artifact 并导出
```

验收：

```text
没有 output 节点时有提示
有 output 节点时可下载最终产物
```

### Phase 3：媒体/3D 组合

```text
图片输入节点
3D 渲染节点
帧转视频节点
视频/音频多输入端口
3D -> 视频
```

验收：

```text
输入一张图片 -> 3D 模型 -> 渲染 -> MP4
视频 + 音频 -> MP4
音乐渲染 -> 音频 -> 视频 -> MP4
```

### Phase 4：组节点/子图

```text
si.group
组输入/输出
组展开/折叠
递归执行
```

验收：

```text
多节点流程封装成组
组作为节点接入主图
执行结果等价
```

### Phase 5：主/子 AGI 白盒编排

```text
NodeSpec 注入 planner
自然语言 -> 图
附件 -> 输入节点
validate
repair
execute
output
```

验收：

```text
用户只说自然语言 + 图片
主/子 AGI 自动建图
前端展示全部节点
执行成功
output 返回最终文件
```

### Phase 6：发布

```text
本地测试
构建 release
HZ 上传
remote B 内置热更新
回归测试
失败回滚
```

## 8. 需要保持的边界

```text
节点编辑器仍由 CDK 锁定
暂不开启节点编辑器
不要绕过 CDK
不要改其他计费：脚本执行、自主模式、市场、群组
不要直接改远程 B 前端源码
不要在没有备份的情况下改数据库
```

## 9. 验收场景

```text
场景 1：图片 -> 3D 模型 -> STL/GLB -> output
场景 2：图片 -> 3D -> 渲染 -> MP4 -> output
场景 3：视频 + 音频 -> mux -> MP4 -> output
场景 4：音乐 -> 渲染 -> 音频 -> 视频 -> MP4 -> output
场景 5：多个视频/音频拼接 -> output
场景 6：组节点复用完整链路
场景 7：自然语言 + 附件，由主/子 AGI 自动生成并执行
```

所有场景必须满足：

```text
节点图可见
端口/连线可见
输入输出可追踪
节点失败可定位
最终产物可下载
无隐藏执行步骤
```