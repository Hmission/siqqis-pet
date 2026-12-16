# AI 新形象工坊产品与交互契约（AI_WORKSHOP_CONTRACT）

> 判词来源：大王 2026-12-15（工坊改版 6 条反馈）
> 本文件是 AI 新形象工坊入口、能力门控、文案与样式的唯一文档落点。改这些必须同步改这里。

---

## 1. 入口与一级 tab

左侧栏展开态一级 tab 顺序：**形象 / 主题 / 声音 / AI 工坊** ─（分隔线）─ **锁定 / 隐宠** 双按钮条（详见 [SMALL_PETS_VISIBILITY_CONTRACT](SMALL_PETS_VISIBILITY_CONTRACT.md)）。
- 「AI 工坊」独立一级 tab，点击直接打开 AI 新形象工坊（不再藏在「形象」面板里）。
- 「形象」面板只保留：形象包列表（选择卡片高度约 40px；无配饰区——配饰归皮肤；无工坊入口——工坊已独立一级 tab）。
- 工坊打开时「AI 工坊」高亮（`aria-pressed=true` + `.active`），关闭/空白/Esc 清除。
- 同一时刻只允许一个一级面板：打开工坊自动收起 `#gallery`，反之亦然。

## 2. 工坊形态与样式

- 弹层卡片宽度：`min(380px, calc(100% - 24px))`（原 `calc(100% - 24px)`≈536px 收窄）。
- 选中态描边：**四边描边 + 轻底色**（`border: 1px solid var(--primary)` / 皮肤主题 `border-color: var(--maid-gold)`）；
  **禁止** `box-shadow: inset 0 -2px 0 ...` 这类单边下划线。左侧栏、形象行、工坊 tab 同一语言。
- 工坊内只保留两个模式 tab：**文字生成 / 上传图片**。
- **删除「皮肤装饰」生成能力**：移除该 tab、素材类型下拉、底边装饰栏、素材库 DOM/CSS/JS 与 `kind=skin`
  提交路径（后端 `/api/workshop/start` 收到 `kind=skin` 明确拒绝：能力已下线）。

## 3. 能力门控（部署前不可生成）

能力真源：`GET /api/pet/capabilities`（`apps/pet/workshop_capabilities.js`，与 `tools/workshop/toolchain.py` 判据一致）。
打开工坊与停留期间**每次现查**，不再用页面启动时的旧快照。

模式就绪判据（诚实口径）：

| 模式 | 需要就绪的阶段 |
|---|---|
| 上传图片 `image` | `decompose`（See-through）+ `rig`（PSD2Live） |
| 文字生成 `prompt` | `generate`（生图 provider）+ `decompose` + `rig` |
| 打包 `package` | 恒就绪（仓内脚本） |

`runnable_entries` 只在对应模式真就绪时包含它；未就绪为空数组（修掉旧值"恒含 image"的假绿）。

### 3.1 状态机（`#workshop[data-state]`）

```
click #rail-workshop 或 触发
  → open + state=checking（显示"正在检测本地模型…"，隐藏生成区）
  → fetch /api/pet/capabilities
     ├─ runnable 含 prompt/image → state=ready
     │    ├─ 两个模式都就绪：显示 文字生成 / 上传图片 两个 tab
     │    └─ 仅 image 就绪：只显示 上传图片（隐藏文字生成 tab）
     └─ runnable 为空 → state=blocked（只显示部署引导，隐藏 tabs/输入框/开始按钮/进度）
            ├─ 面板打开期间每 3000ms 静默重查 + window focus 重查
            └─ 一旦就绪 → 自动切到 ready 并提示"已检测到本地模型就绪"
```
- 生成进行中（`workshopRunning`）不切面、不重查干扰。
- 关闭工坊即停止轮询。

### 3.2 blocked 态文案（打开即见）

- 标题：`此功能需要本地部署对应模型`
- 说明（固定文案）：
  > 此功能需要本地部署对应模型。点击按钮复制提示词，粘贴到你的 AI 工具里面进行评估和安装后，才能使用此功能。
- 极简状态清单（来自 `stages[]`，不拼成红字）：
  - `✓/○ 拆层（See-through）已就位/未就位`
  - `✓/○ 绑骨（PSD2Live）已就位/未就位`
  - `✓/○ 生图（仅文字生成需要）已配置/未配置`
- 主按钮：`复制部署提示词`（点击后短暂显示 `已复制 ✓`，下方小字：已复制，粘贴到你的 AI 工具里执行即可）
- 次按钮：`重新检测`
- 底部小字：`已有成品形象？不用部署模型，把 zip 交给 AI 走「资产接入」即可。`

### 3.3 指南针提示词（复制按钮的固定内容）

提示词只做「指南针」——让 AI 去读本仓库文档自己评估/安装，不把整篇文档贴出来：

```text
你正在协助部署「硅炁桌宠」AI 新形象工坊所需的本地模型与工具链。

请先定位本机的硅炁桌宠仓库（包含 docs/ai/TOOLCHAIN_CONTRACT.md 与 config/workshop.json 的目录），以此为工作目录，严格按以下步骤做：

1. 先读 docs/ai/TOOLCHAIN_CONTRACT.md（唯一事实源）、config/workshop.json、providers/registry.json 和 apps/pet/workshop_capabilities.js，确认工坊需要的阶段（拆层 See-through、绑骨 PSD2Live；生图 provider 可选）与验收标准，不要猜路径或命令。
2. 评估本机硬件与现状（GPU/显存、Python、已有服务/权重路径/环境变量），先给出缺口清单与推荐部署方案；明确哪些能直接配、哪些需要下载/安装。
3. 任何下载模型权重、安装外部工具、调用付费 API 或改系统配置的动作，先列清单向我请求授权；获批后执行，配置只写 config/workshop.local.json（本机，gitignore）或 config/workshop.json 或约定环境变量，不要回显/提交密钥。
4. 完成部署与配置后，按契约跑验收（npm run doctor、npm run verify、node test/workshop_capabilities.check.mjs 及契约要求的探测），并按 installed / loaded / verified 三态回报实际结果与仍缺项。
5. 若本机硬件不满足，如实说明缺什么并给出替代路径（例如成品形象走 docs/ai/ASSET_IMPORT_CONTRACT.md），不要假报可用。
```

## 4. 本机配置覆盖（可移植出厂态）

- `config/workshop.json` 保持出厂全空（入库、跨机可移植）。
- `config/workshop.local.json`：**机器本机**覆盖（`.gitignore` 排除，不入库），读取优先级：`workshop.local.json` 键 > `workshop.json` 键 > env（`PET_SEE_THROUGH_DIR` 等）。
- 合并规则：顶层键覆盖；`providers` 与 `toolchain` 对象按键合并（local 覆盖同名键，保留 base 其余键）。
- 能力探测与 `tools/workshop/toolchain.py` 读同一份合并结果；测试用显式 `config` 注入不受本机覆盖影响。

## 5. 验收

- `test/ui_layout.check.mjs`：
  - 左侧栏含 形象/主题/声音/AI 工坊/锁定 五个按钮；点 AI 工坊开弹层、高亮；
  - 弹层宽度 ≤380px；只有 文字生成/上传图片 两个 tab（无 皮肤装饰）；
  - 激活 tab 为四边描边（computed box-shadow 不含 `inset` 下划线）；
  - 就绪夹具下：tab/输入/开始按钮可见，gate 隐藏。
- `test/e2e_clean_boot.mjs`（空配置夹具）：
  - 打开工坊即 blocked 态：显示说明文案/阶段清单/复制按钮，输入框与开始按钮不可见；
  - 复制按钮写入指南针提示词（含 `docs/ai/TOOLCHAIN_CONTRACT.md` 与 `config/workshop.local.json` 字样）。
- `test/workshop_capabilities.check.mjs`：空配置 `runnable_entries=[]`；只配生图仍 `[]`；拆层+绑骨就绪才含 `image`，再配生图才含 `prompt`（Node/Python 判据一致）。
- `npm run verify` PASS；本机（有 `config/workshop.local.json`）能力探测：`runnable_entries=["prompt","image"]`。
