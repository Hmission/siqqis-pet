# 桌面陪伴形态 · 设计方案 v2.1（0.3.0 规划）

> **历史文档（0.3.0 规划稿）**：桌宠已按 Mochi2D 路线落地（见 [README](../../README.md)）；0.5.0 起本仓为单发行包（桌宠 + 内嵌硅炁核心）。

> 状态：草案 v2.1 · 路线：参数化 2D 骨骼（Live2D 类） · 目标版本：0.3.0 · 基线：`main @ fcaa768`
> v2.1 增补：AI 拆图与半自动绑定管线（See-through → PSD → PSD2Live → moc3）。

## 1. 路线修正：从「预生成视频」到「参数化骨骼」

v1 的问题：每个动作都要预生成片段/视频，资产重、动作不可复用、换肤等于换一整套视频。

v2 的做法：形象 = 分层贴图 + 网格绑定 + 参数；动作 = 参数曲线（motion），不是帧序列。

- 动作由参数驱动：转头、眨眼、呼吸、口型、身体摆动都是参数值/曲线。
- 动作库可复用：皮肤只要遵循同一套标准参数，就能直接吃内置动作库。
- 换肤 = 换模型包，不需要重新生成视频。
- 体积主要来自贴图，不来自动作。

## 2. 运行时选型（核心决策）

| 路线 | 代表 | 许可证 | 能吃什么模型 | 成熟度 | 风险 |
|---|---|---|---|---|---|
| MOC3 兼容运行时 | PurismCore / Mochi2D | MIT | 现成 Live2D `.moc3` 模型 | PurismCore 58★；Mochi2D 2★（很新） | 复刻版年轻；IP/法务需评估；模型版权仍归作者 |
| 自有开放格式 | Inochi2D | BSD-2 | Inochi2D 模型（需用其编辑器绑定） | 主仓 1.9k★，编辑器 1.3k★；Web 运行时弱 | 生态小；Web 运行时需自建/移植 |
| 骨骼运行时 | DragonBones | MIT（JS runtime） | DragonBones 模型 | runtime 866★；编辑器生态老化 | 表现力/管线不如 Live2D |
| 官方 Live2D | Cubism SDK | 专有 + 发行许可 | `.moc3` | 最成熟 | 商业发行需 Release License，不符合免费开源前提 |

**推荐**：D1 做双 runtime spike，**Mochi2D（集成最快） vs PurismCore（更底层）**；两者都是 MIT，能直接吃现成 Live2D 模型，符合「不生成视频 + 一键换形象」。法务预审不过则回退 **Inochi2D**（BSD-2，零授权风险）。

- Mochi2D：纯 TypeScript/WebGL，项目自称与官方运行时逐位一致（moc3 v1–6、动作/表情/物理/姿势/眨眼/呼吸/口型）；`pixi` 集成；MIT。很新（2★），必须 vendor 锁版本 + 自建一致性测试。
- PurismCore：C99、MIT、Live2D Cubism Core 的 API/ABI 兼容重实现，提供 WASM；可配官方 Cubism Web Framework 或自写渲染层。项目自称无需 Live2D 特别许可——这是项目声明，不是法律意见。
- Inochi2D：BSD-2，自有开放格式；编辑器 Inochi Creator 免费（itch/Steam）；官方 Web 运行时薄弱（TS 版停在 2023，Rust 版 inox2d 仍是原型、动作未完成），如走此路需自建运行时。

**法务红线**：MOC3 兼容路线在商业发行前必须做许可证/IP 评估；不随包分发 Live2D 官方样本模型；用户自带模型必须自证授权。P3：不在未评估前把 MOC3 运行时作为唯一路径。

美术上游的现实：See-through → PSD → PSD2Live → `.moc3` 的开源链路已存在（见 §5.5），MOC3 兼容路线更容易落地；Inochi2D 需要额外的 PSD→Inochi 绑定路径。

## 3. 渲染器抽象（Provider）

宠物壳只依赖接口，不依赖具体运行时：

```
PetRenderer
  load(pack) -> void
  setParam(id, value) -> void
  playMotion(name, {loop, fade}) -> void
  setExpression(name) -> void
  render(ctx) -> void
  hitTest(x, y) -> string | null
```

- Provider `moc3`：Mochi2D 或 PurismCore。
- Provider `inochi2d`：inox2d / 官方 D 运行时（后续）。
- Provider `dragonbones`：可选，不首发。
- 包 manifest 声明 `runtime`；壳按 provider 加载，换运行时不动窗口层。

## 4. 动作系统（参数化，收尾相接）

- Motion = 参数曲线（内置 JSON/二进制格式），支持 fade-in/out、loop、叠加。
- 类型：
  - `idle`：呼吸/眨眼/视线/轻微摆动的参数循环（可多层叠加）。
  - `action`：intro → loop → outro，用 fade/loop 表达；结束回 idle 参数集。
  - `event`：打招呼、完成、失败、摸头、睡觉。
  - `expression`：表情参数集（可临时覆盖）。
- 硬规则：
  - 每个 action 的 `next` 必须是 idle；outro 播完才回 idle。
  - 打断只在 loop 边界或 fade 过渡；idle 不可被同级动作反复打断。
- 调度器：优先级、冷却、权重、队列上限 1–2；规则源=时间/空闲/聊天/健康/触摸；防刷屏。
- **siqqis 标准绑定档案（rig profile）**：约定必需参数（头部角度、眼开合、口型、身体摆动、呼吸、手臂等），保证换肤后动作库仍可复用；第三方 Live2D 模型多数使用标准参数 ID，通用动作可直接驱动，专属动作随包提供。

## 5. 形象包契约（v2）

```
siqqis-petpack/
  manifest.json          # schema siqqis.petpack.v2
  model/                 # moc3 + model3.json / 或 inochi2d .inp
  textures/
  motions/*.json
  expressions/*.json
  physics/*.json
  icons/
  sounds/
```

**manifest 要点**

```json
{
  "schema": "siqqis.petpack.v2",
  "id": "default-siqqis",
  "name": "硅炁 · 默认形象",
  "version": "0.1.0",
  "license": "BUSL-1.1",
  "runtime": "moc3",
  "model": "model/siqqis.model3.json",
  "profile": "siqqis.rig.v1",
  "motions": { "idle": ["motions/idle-1.json"], "wave": "motions/wave.json" },
  "hitboxes": [{ "id": "head", "shape": "rect", "x": 180, "y": 80, "w": 120, "h": 120, "action": "headpat" }]
}
```

**一键换肤**

1. 拖拽 zip 或托盘「更换形象」→ 画廊。
2. 校验：schema、runtime、路径穿越、zip 炸弹、大小上限、可选 sha256。
3. 预览 idle → 应用 → 热切换；失败保留当前包。
4. **禁止可执行代码**；只收声明式模型/动作/贴图。
5. 用户包不入仓、不进发行 payload；内置包才随版本走。

## 5.5 AI 拆图与半自动绑定管线（v2.1 增补）

一张图进入、多张语义透明图层出来、再变成可驱动的 Live2D 模型，这条链已有开源组合：

```
单张立绘
  → See-through（拆图：语义层 + 遮挡补全 + 深度排序 → PSD）
  → 人工清理（发丝/瞳孔/嘴型/配饰；按绑定需求补拆）
  → PSD2Live（自动绑定：网格/变形器/参数/物理/初版动作 → .cmo3/.moc3）
  → Cubism 精修（可选）
  → 我们的 MOC3 Runtime（Mochi2D/PurismCore）
```

| 工具 | 规模/许可 | 能力 | 限制 |
|---|---|---|---|
| See-through | 6.1k★ · 代码 Apache-2.0 · 权重继承上游 Open RAIL | 动漫角色单图拆层，最多 23 层，深度排序 + 遮挡补全，输出 PSD；官方训练集含 Live2D 模型 | 不是 Image-to-Live2D：绑定/网格/物理不在范围；发梢、小配饰、裙裤前后关系需人工修 |
| Ming-Image-0.2-Design-Layer | 346★ · MIT · 6B | 角色部件级拆解（最多 35 个部件），按遮挡顺序输出、支持边界框引导提取；明确面向 2D 动画/绑定 | 官方推荐单卡 80GiB；权重约 65GB；很新（2026-12-02），无在线 demo |
| Qwen-Image-Layered | 2.2k★ · Apache-2.0 | 通用单图 → 多 RGBA 语义层（默认 4 层，可增减） | 偏通用设计分层，不保证 Live2D 部件语义与遮挡补全 |
| PSD2Live | 1.3k★ · GPL-3.0/MIT 双许可 | 分层 PSD → 自动网格/变形器/参数/物理/初版动作 → 导出 .cmo3/.moc3；自带 MCP 本地服务 | 自动绑定是初版，质量需人工精修；GPL 工具如随包分发需评估许可 |
| Stable-Layers | Stability AI 研究框架 | 在 Qwen-Image-Layered 上用 GRPO 微调，降低废层率 | 研究阶段，非开箱即用产品 |

**现实结论**：AI 已把「拆图」从几小时压到几分钟，但「符合 Live2D 播放逻辑」还差绑定、物理与动作曲线；这正是 PSD2Live + Cubism 精修的位置。对 siqqis 的意义：美术管线从「每个动作生成视频」变成「一次拆图 + 一次绑定 + 动作曲线复用」。

**硬件实测参考**：社区工作流 `jpg-to-live2d-workflow`（MIT）在 **8GB 显存**（RTX 4060 Laptop）跑通 See-through → PSD → PSD2Live → moc3；我们的工作站显存更充裕。

**产品边界**：拆图/绑定是**创作者侧工具链**，不随宠物运行时打包；终端用户的「一键换形象」只加载现成 petpack，不在本机跑生成模型。

## 5.6 A1 实测记录（2026-12-07）

- 输入：本地 ComfyUI（p-image-oss）生成 3:4 立绘 2496×3360；选用 clean 版（棕发毛衣）。
- 拆图：See-through v0.0.2 + Marigold；22 层（左右手/眼/耳/眉已拆）；输出 1280×1280 PSD。
- 绑定：PSD2Live 3.9.1 CLI；Cubism 5 moc3；22 层 / 25 drawable / 38 变形器 / 61 参数；5 动作（Idle/Blink/Nod/Shake/Talk）+ 7 表情 + 物理 + 4096 贴图。
- 已知限制：嘴（7px）/眉（10px）低于网格下限，默认姿态被压扁（mesh 8 与 32 警告相同）；人物边缘有半透明噪点；首跑 57 分钟（含 13.4GB 权重下载），缓存重跑约 16.5 分钟。
- 运行时验证：Mochi2D 0.24.1 `validate --strict` 通过（moc3 v5）；渲染 1280×1280 成功；Blink、`ParamMouthOpenY`、表情可驱动；45° 转头幅度偏弱（自动九轴绑定限制）。背景噪点为合成预览伪影，真实渲染干净。
- 结论：`本地生图 → 拆图 → 半自动绑定 → moc3 → 运行时渲染` 全链路已跑通；下一步进宠物壳集成，并用人工/更强绑定改善头部转动与嘴型细节。

## 5.7 D1 壳 spike（2026-12-07）

- Electron 45.6.1：透明、无边框、置顶、可拖拽；窗口 560×760，落在主屏右下角。
- Mochi2D 0.24.1：加载 moc3（61 参数），Idle 启动；桌面合成截图验证透明生效、无白底。
- 托盘：显示/隐藏、点击穿透开关、退出；点击穿透与托盘交互尚未逐项手测。
- 开发期 Electron 报 CSP 警告，生产版需设置内容安全策略。
- 原型路径：`F:\Cursor\LLM_Local\deploy\siqqis_pet_spike`（不入仓、不入发行包）。

## 5.8 D3 生命服务联动（2026-12-07）

- 端口归属对账：8099 是上层治理控制台（king-console，非硅炁生命服务）；8888 是硅炁投影面（body/brand/growth/chat）；8001 是按需启动的业务主 API。
- 路由缺口已修：`/api/siqqis/*` 特判 → 8888，业务 API 仍走 8001；官方重启 8099 后 `/api/siqqis/body` 实测 200（此前 502 是未特判导致，不是硅炁生命服务故障）。
- 桌宠代理已改 8888：`/api/siqqis/body` 200（evidence_quality=partial，body/recovery/emotion=missing），在线态正常、不伪造健康；`chat/stream` 端点存在（空消息返回「请输入消息」）。
- body 15s 轮询、25–45s 空闲动作调度、聊天 SSE 解析（token/set/done/error）已接；真实聊天待模型/上游可用后验。
- 已用 8099 的 502 验证错误气泡；改 8888 后在线态与桌面合成截图通过。

## 5.9 主线进度快照（2026-12-07）

| 模块 | 状态 | 证据 / 缺口 |
|---|---|---|
| 美术管线 A1 | 原型完成 | 本地生图 2496×3360 → See-through 22 层 → PSD2Live moc3 → Mochi2D 渲染 |
| 运行时 | 可用原型 | moc3 v5 严格校验；61 参数；眨眼/张嘴/表情可驱动；45° 转头弱 |
| 桌面壳 D1 | 可用原型 | Electron 透明/置顶/托盘/拖拽；桌面合成截图通过 |
| 生命联动 D3 | 部分 | 8888 body 200（partial/missing）；chat 端点存在；离线降级与动作调度已接；真实聊天/情绪数据待验 |
| 换肤 D2 | V1+V1.5+V2a+V2b-1+V2c-1 已接 | 两包 + AI 工坊（提示词/上传→生图→拆图→绑定→petpack→应用/回退）；衣橱缩略图；配饰显隐；四色变体；AI 写实金冠（预绑定）；单 rig 热插拔未做 |
| 打包发行 | 未开始 | Electron 打包、CSP、开机自启、载荷剥离、法务预审 |

- 判定：端到端可运行原型（alpha），不是可发行版；主线是桌宠 0.3.0，0.2.0 发行整改另行闭环。
- 8001 清理：公共引擎默认、用户提示与端口注册表已去除 8001；治理服务 ID 仍属内部快照，留给载荷裁剪。
- 眼睛层序修复：See-through 出图后按 eyewhite → eyelash → irides 重建 eye 组；银发版左眼白斑已修复。
- 服装层序修复：legwear → footwear → bottomwear；红帽哥特前裙片被腿部盖住的缺口已修复。
- 实测包：红帽哥特（提示词生成，61 参数，moc3 v5，`PartHeadAccessories` 配饰开关 + 黑/红/米白/金四色变体，已套用桌宠）。
- 下一刀：V2c 单 rig 内热插拔 + 参考条件角度资产 + 真实服务联动 + 绑定质量（转头/2048）。

## 5.10 AI 换装工坊（V1 已落地，2026-12-07）

- 替代 zip 导入：提示词或上传立绘 → 本地生图/拆图/绑定 → 新 petpack → 应用/回退。
- 桌面入口：`AI 生成` 按钮 → 工坊弹窗（文字/上传、名字、进度、失败回退、完成立即换上/留衣橱）。
- 后端编排：Node 作业 → 本地 ComfyUI（自动拉起，生图后 `/free` 释放显存）→ See-through 离线拆层 → 左右校准 → 眼睛层序修复 → PSD2Live → petpack/index。
- 中文提示词：本地 MarianMT zh→en；失败回退原文；英文原样使用。
- 两种换法：
  - 整皮生成：新图 → 新 rig；衣服/发型/配饰一起变；本地 GPU 约 5–15 分钟/张。
  - 局部混搭：同一身体换部件；需要模块化 rig（部件开关/同拓扑），工程更大，放 V2。
- 路线：V1 整皮工坊；V1.5 预生成衣橱（缩略图 + 切换即时）；V2a 配饰显隐；V2b-1 预绑定配饰变体；V2c 真实形状替换。
- V2a 已接：pack manifest 声明 `accessory` + `PartHeadAccessories` 的 `setPartOpacity`；红帽哥特可摘/戴帽子耳环；无配饰包显示“配饰：无”。
- V2b-1 已接：同一 PSD 身体，头饰像素着色生成黑/红/米白/金四套预绑定变体；配饰菜单切换，身体不变；`摘下配饰` 仍可单独隐藏。颜色变体是工程样张，金/米白帽顶部暗部与材质待打磨，黑/红更稳。
- V2c-1 已接：AI 写实金冠，同一 PSD 身体，`headwear` 换成 h3 生成的金冠（背景去除）后重绑；预绑定模型切换，5 个变体可选。单 rig 内热插拔 ArtMesh 仍未做。
- 质量闸：正面/全身/干净背景；eye 层序 + 服装层序修复；PSD2Live 检查；失败保留当前形象；旧包不删。
- 已验：上传链路端到端；提示词红帽哥特端到端；衣橱三包缩略图切换；配饰开/关；四色变体切换；Mochi2D moc3 v5 严格校验。
- 隐私：本地生成与绑定，不上传云端；用户图片授权自负。

## 5.11 动作 / 表情 / 角度升级规划（2026-12-07）

### 现状诊断

- 红帽哥特 61 参数，自动动作只有 idle / nod / shake / talk，曲线保守；身体强度默认 1.0。
- 现在动作小不是模型上限，是动作库太薄、幅度没拉起来、没有屏幕位移/位移过渡；此外动作结束后没有自动回 idle，会显得“站着不动”。
- 当前自动绑定只有头/身/脸/物理参数，没有手臂/腿骨控制；挥手、跳跃、走路、坐姿等大动作不能只靠 motion3，需要重绑加骨或姿势/角度资产。
- 当前只做了正面 rig；没有角度资产，没有真正的转身。

### 分层路线

1. **动作库（先做，不换资产）**：呼吸/重心/张望/点头/摇头/害羞/犯困/好奇/前倾/后仰/屏息/体态弹跳/转头。程序化生成 motion3，页面事件触发、淡入淡出、动作结束回 idle。
2. **伪转身（先做，不换资产）**：先盘点可用头/身参数；重新绑定或调高 head/body strength；做转头/体态转身峰值 + 侧移/倾斜/屏幕弹跳，先把“活起来”做出来。
3. **双角度/姿势资产 spike（后做，需资产）**：正面 + 左右 3/4（3/4 可镜像），必要时加挥手/坐姿等姿势资产；petpack 增 `views`/`poses`；锚点/缩放对齐；120–180ms 交叉淡入；跑通再考虑背面。手臂/腿骨动作优先走姿势资产，不在旧 rig 上硬拧。
4. **表情/互动**：现有 7 表情上补微表情、眼/嘴/眉组合、情绪映射、说话口型；摸头/点身体/拖拽/双击/鼠标跟随/空闲行为。
5. **形象与质量**：V2c 真实配件形状替换；角度资产与衣橱/配饰组合治理；2048/物理/性能/CSP/自启/法务。

### 转身设计决策

- 多套同角色不同角度资产切换是 2D 真转身的正解，但它是换资产，不是骨骼连续转。
- 采用混合：小幅用参数，大角度/背面用角度资产；在转身峰值交叉淡入，用位移/缩放/动作遮住切换。
- 限量英雄角度：先正面 + 3/4，不铺 360；角度数 × 服装 × 配饰会组合爆炸。
- 最大风险是身份/比例一致性、切换跳变；同提示词/同种子/参考图 + 人工 QA + 锚点对齐。
- 观测面（雨幕/星图）属另一窗口，不在本节范围。

### 验收

- 动作库至少 10 条，点按/空闲/聊天可触发，切换无明显跳变。
- 伪转身可连续播放，不穿模；双角度 spike 切换 <200ms、无明显身份漂移。
- 不回归现有换肤/衣橱/配饰变体；单测/语法/真机截图留证。

### 执行进度（2026-12-07）

- 已生成 11 条 motion3：LookAround / Shy / Sleepy / Curious / Surprise / Lean / Sway / Bounce / Happy / TurnLook / Stretch；装入底模 + 黑/红/米白/金变体。
- 页面：动作结束 100ms 后自动回 idle；tap 随机反应；空闲调度扩展到 12 个动作组。
- Mochi2D 已渲染校验 TurnLook / Happy / LookAround；真机点按有反应，动作后回 idle。
- TurnLook 是头/身转头 + 眼动（头 ±40°、身 ±7°），不是 180° 转身；真正背对需双角度/姿势资产。
- 双角度 spike（2026-12-07）：同提示词/种子生成 3/4 视角，服装（短裙/靴型/腰饰）与体型漂移，判定“不同造型”而非同一资产，未接入桌宠。
- 结论：纯文本生图不能保证同角色跨角度一致性；本机 h3 ComfyUI 没有 Qwen-Image-Edit/ControlNet/IP-Adapter 可用，角度资产下一步需装参考编辑模型或走 3D 角色转台/人工绘制，否则保留 TurnLook。
- 表情/互动（2026-12-07）：新增得意/疑惑/嫌弃/兴奋/委屈 5 个表情，共 12 个；页面加头部/身体分区点按、双击开心、情绪映射；Mochi2D 表情渲染校验通过。
- 动作增强：Bounce/Happy 加整只桌宠屏幕跳，Sway/Lean/TurnLook 加侧移+轻旋转；页面已加载，点击自动化受另一 Electron 观测窗遮挡，最终手点复验。
- V2c-1：AI 写实金冠已接入（黑/红/米白/金/金冠 5 变体，16 动作/12 表情）；moc3 v5 校验、runtime 渲染和页面冒烟均通过。
- 页面级冒烟（Playwright/Edge）：5 变体菜单→金冠 URL/渲染；头部/身体点按无 pageerror（仅 favicon 404）；另一窗口的 `obs_rain.js` 观测叠层已注入同一页面，未触碰。
- 未做：参考条件角度资产、单 rig 热插拔、更多姿势资产/复杂互动。

## 5.12 消费入口与拆图层级治理（2026-12-08）

### 消费入口

- 页面：头部/身体点按、双击、空闲调度、聊天触发。
- 托盘：新增“动作/表情”子菜单，直接调用 `model.startMotion` / `model.setExpression`；16 动作、12 表情都可手动触发，动作结束回 idle。
- 托盘菜单不依赖页面按钮，观测窗遮挡桌宠时仍可用。

### A2 拆图后处理（针对帽子/裙子/袖子）

- **帽子完整性**：当前 `headwear` 被 See-through 的遮挡裁成月牙，不能靠调 draw order 解决；需要完整帽饰资产替换（AI 黑贝雷/手工补全）或 LaMa/手工补全。完整帽子放在后发之上、前发之下；头转时不再穿帮。
- **裙子前后分层**：单层 `bottomwear` 无法同时做到“腿在前裙后、后裙前”；用 depth（`seg_wdepth`/自定义）把 bottomwear 拆成 front/back，顺序 back → legwear → front，再 PSD2Live。
- **袖子**：`tblr_split` 的 handwear-l/r 左右拆分对袖子没有必要；后处理合并为单层；眼睛仍保留 tblr_split。
- **重建策略**：A2 后处理 PSD → PSD2Live → 重新生成黑/红/米白/金/金冠 5 变体；当前包保留回退，先做一个角色样张验收。
- **验收**：45°/30° 转头无帽子穿帮；前裙/后裙与腿遮挡正确；袖子无破洞；moc3/runtime/页面冒烟通过。
- **成本**：一次 A2 约 1–2 小时/角色，5 变体重绑；不影响已有包。

### A2 执行结果（2026-12-08）

- LaMa 本机未装；本轮用 AI 完整黑贝雷资产兜底。帽子已完整落在头上，35° 转头无穿帮。
- 裙子：后片保留整条 bottomwear（腿后），前片取 depth 靠前区域（腿前）；顺序 back→legwear→front；羽化 3px。35° runtime 渲染通过。
- 袖子：handwear-l/r 合并为单层；眼睛仍保留左右拆。
- 样张包 `a2-sample`：16 动作/12 表情，moc3 v5 valid，Playwright 页面冒烟通过；当前衣橱 4 个包。
- 当前旧包保留回退；A2 样张只有黑帽，红/米白/金/金冠变体尚未从 A2 底模重建。

### 后续优先级

1. 从 A2 底模重建红/米白/金 + 金冠 5 变体（复用 a2-sample 的身体/裙/袖修复）。
2. 真角度：参考条件编辑模型或 3D 转台；纯文本 3/4 已判定不可用；透明通道编辑模型本地无，LaMa 需另装。
3. 单 rig 内配件热插拔。
4. 真实生命服务联动与打包发行。

## 6. 壳与窗口

- D1 双栈 spike：Electron 基线（OpenPets/PPet 已验证） vs Tauri 2（体积小）。
- 窗口：透明、无边框、置顶、命中区穿透、托盘、拖拽、多屏/DPI。
- 渲染层纯 Web（`pet/index.html`），浏览器可预览；壳只做窗口/系统集成。
- 开机自启 V1 不做，沿用安装矩阵 `not_implemented` 口径。

## 7. 与生命服务

- 复用 `127.0.0.1:8099` 的 WS/SSE 与 `/api/siqqis/chat*`；V1 不新增后端。
- 事件适配层：聊天回复 → 说话口型 + 气泡；健康低 → 休息动作；久未互动 → 主动小动作；点击头 → 摸头；时间段 → 晨/夜 idle。
- 后续可加 `/api/siqqis/pet/events` 聚合端点。

## 8. 工程与预算

- 渲染：WebGL（Mochi2D/PurismCore 均为 WebGL/WASM 路径）；贴图压缩（WebP/PNG）；模型懒加载。
- 预算：idle CPU < 1%、RAM < 150MB、冷启动 < 2s、默认模型包 < 20MB、换肤 < 1s。
- 打包：新增 `pet/` payload 与 Windows 壳二进制；遵守发行方案 B1 载荷剥离规则（禁私域/运行态文件入包）。

## 9. 里程碑（0.3.0）

| 波次 | 内容 | 工期 | 验收 |
|---|---|---|---|
| D0 | 许可证/IP 预审（MOC3 兼容路线） | 1–2 天（并行） | 结论：可走 / 只可实验 / 回退 Inochi2D |
| D1 | runtime spike：Mochi2D vs PurismCore；壳：Electron vs Tauri | 5–7 天 | 模型加载、动作/物理、透明窗、性能四项实测，选型落定 |
| A1 | 美术管线 spike：See-through → PSD → PSD2Live → moc3 → Runtime | 与 D1 并行 | 一张测试立绘跑通拆图→绑定→加载；记录质量/耗时/显存 |
| D2 | Provider 接口 + 内置模型 + idle/3 动作/2 事件 | 1–2 周 | 动作收尾必回 idle；CPU/RAM 达标 |
| D3 | 生命服务联动（气泡/口型/情绪/健康/触摸） | 1 周 | 状态驱动动作正确 |
| D4 | 换肤导入 + 画廊 + 回退 | 1 周 | 导入/预览/切换/失败回退全绿 |
| D5 | 打包与发行 | 1 周 | 与 0.2.0 同一套载荷审计通过 |

回退顺序：Mochi2D → PurismCore → Inochi2D；任一路径在 D1 不达标就降级，不硬扛。

## 10. 竞品借鉴（更新）

| 项目 | 可借鉴 | 不学 |
|---|---|---|
| Inochi2D（1.9k, BSD-2） | 自有开放格式、免费编辑器/运行时、模型可程序化生成 | Web 运行时薄弱；整栈 D 语言 |
| PurismCore（58, MIT, C99/WASM） | 与 Live2D Core ABI 兼容、可替换 Core、WASM | 复刻版年轻；IP 需评估 |
| Mochi2D（2, MIT, TS/WebGL） | 纯 TS 直接读 moc3；动作/表情/物理/口型齐全；PixiJS 集成 | 2★ 太新；必须 vendor + 自测 |
| See-through（6.1k, Apache-2.0 代码/Open RAIL 权重） | 动漫角色单图拆层，最多 23 层，深度排序+遮挡补全，输出 PSD | 不是 Image-to-Live2D；发梢/配饰/裙裤需人工修 |
| PSD2Live（1.3k, GPL-3.0/MIT） | 分层 PSD 自动绑定 → .cmo3/.moc3；MCP 本地服务 | 自动绑定是初版；GPL 工具分发需评估 |
| Ming-Image-0.2-Design-Layer（MIT, 6B） | 角色部件级拆解，最多 35 部件；边界框提取 | 80GiB 显存推荐；很新 |
| Qwen-Image-Layered（2.2k, Apache-2.0） | 通用单图 → 多 RGBA 语义层 | 非 Live2D 专用；部件语义/遮挡不保证 |
| BongoCat（25k, Apache-2.0, Rust/GPUI） | 模型导入/激活/模型库 UX | 原生 GPUI 不复用 Web 渲染层 |
| OpenPets（1.4k, MIT, Electron） | 动作片段命名、宠物画廊、本地优先 | 插件 SDK 对 V1 过重 |
| VPet（7.3k, Apache-2.0） | ModMaker/工坊/PNGAnimation 生态 | WPF 绑 Windows |
| DyberPet（1k, GPL-3.0） | MOD 生态、动画设计器 | Qt 原生渲染 |
| DragonBonesJS（866, MIT） | Web 原生骨骼 runtime、MIT | 编辑器生态老化、表现力弱 |

## 11. 风险

| 风险 | 缓解 |
|---|---|
| MOC3 复刻版 IP/许可证风险 | D0 法务预审；不把单一复刻 runtime 当唯一路径；保留 Inochi2D 兜底 |
| 复刻 runtime 成熟度 | vendor 锁版本 + 一致性测试 + 性能/内存回归；Provider 可换 |
| 模型版权 | 内置模型自制/授权；用户模型自证授权；不随包分发官方样本 |
| 透明窗/穿透平台差异 | D1 双壳 spike；保留浏览器内嵌降级 |
| 两套界面维护 | 共用生命服务与事件协议；渲染层独立 |
| 换肤包安全 | 只收声明式资产；路径/大小/炸弹校验；失败回退 |
| 美术管线迁移 | A1 同步验证拆图/绑定/导出工具链与导出质量 |
| 拆图模型许可 | See-through 权重 Open RAIL、Ming MIT、Qwen Apache：仅内部生产；不随包分发权重；输出资产自行负责 |
| 自动绑定质量 | PSD2Live 初版 + Cubism 精修；定义验收样例（眨眼/口型/发梢） |
| 拆图硬件成本 | See-through 8GB+ 可跑；Ming 80GB 走云端；批量任务排队 |

## 12. 待定

- D0 结论：MOC3 兼容路线是否可商用。
- D1 选型：Mochi2D / PurismCore / Inochi2D；Electron / Tauri。
- 拆图主模型：See-through（V1 默认，8GB 可跑） vs Ming（35 部件/80GB）；Qwen 通用备份。
- 一键拆图是否随发行包：建议只做创作者工具/云端，不随宠物运行时打包。
- 内置形象的绑定来源（自制 / 委托 / 现有 3D 角色 2D 化）。
- 社区换肤首发是否只做本地导入（建议是）。