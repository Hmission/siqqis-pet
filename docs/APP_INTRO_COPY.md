# 硅炁桌宠对外介绍文案库（APP_INTRO_COPY）

> **状态**：v1.0 | **维护**：Siqqis Pet | **更新**：2026-12-15
> 本文档是项目对外介绍文案的唯一权威来源（SSOT）。改文案先改这里，再同步到 README / 各插件市场提交页。

## 维护契约

1. 版本一（简短版）= GitHub About / 插件市场一句话简介 / 宣传卡片；版本二（标准版）= README · 插件详情页 · 安装引导；版本三（极简版）= 社交签名 / 分享卡片。
2. 对外文案遵循：**说人话、用户视角、正向表达**；只承诺仓内已验证能力；未验证宿主明确写「进程存在档 / 待接入」，不写「全平台已支持」。
3. 改能力边界（如新增宿主 hook 验证、上新插件市场）→ 同步修改本文档与 README 宿主支持矩阵。
4. 不泄露个人绝对路径、内部机器名、私密联系信息（对外联系只用 `qiaomimi1314@gmail.com` 与 GitHub `Hmission`）。

## 版本矩阵

| 版本 | 用途 | 字数目标 |
|---|---|---|
| 版本一：简短版 | GitHub About / 插件市场一句话价值 / 应用卡片 | 40–80 字 |
| 版本二：标准版 | README 简介 / Qoder·DSH·千问办公插件详情页 | 150–300 字 |
| 版本三：极简版 | 签名 / 分享卡片 / Banner 副标 | ≤ 20 字 |
| 平台文案 | 各插件社区提交页专用（见 §三） | 按平台字段 |
| 演示脚本 | 30–60 秒上手视频 / 图文帖 | 5 步以内 |

---

## 一、三版式（中文 / English）

### 版本一：简短版

**中文**
> 硅炁桌宠（Siqqis Pet）：住进桌面的开源 AI 伙伴。你在 IDE / 桌面 AI 里干活，脚下小宠实时亮起「执行中 / 干完了 / 等你确认」；无需账号与云端，本地运行，静息 0 帧不打扰。

**English**
> Siqqis Pet is an open-source desktop companion for your IDE and desktop AI agents. It lights up as your agents work — working, done, waiting for approval — fully local, no account, no cloud, zero-frame idle.

### 版本二：标准版

**中文**
> 硅炁桌宠是一个透明置顶的桌面小宠：接上 IDE 或桌面 AI 办公软件的 hook 后，你在里面干活时，脚下对应平台的小宠会亮起「执行中」，答完转「干完了」，需要你点头时变「等待确认」。
>
> 它本地优先、离线可用：状态来自本机证据文件（没证据只报静息/离线，永不假亮），渲染由本地 Mochi2D 完成，不靠账号、不靠云端。内置形象衣橱（换形象 / 变体 / 配饰 / 主题），支持把一个 zip 交给 AI 直接装形象，也能把立绘生成可动形象。静息 2.5 秒后 0 帧渲染，不偷占你的桌面。
>
> 代码 MIT 开源；角色美术资产单独授权。

**English**
> Siqqis Pet is a transparent, always-on-top desktop companion. Once connected to your IDE / desktop AI hook, the pet at your feet lights up as *working*, turns to *done* when the agent finishes, and waits when you need to approve something.
>
> It is local-first and offline-capable: status comes from local evidence files (no evidence → idle/offline, never fakes *working*), rendering is local via Mochi2D — no account, no cloud. It ships a character wardrobe (packs, variants, accessories, themes), lets an AI install a character from a zip, and can turn an illustration into an animated `.moc3` character. After 2.5s idle it renders 0 frames.
>
> Code is MIT-licensed; character art is licensed separately.

### 版本三：极简版

**中文**：`让 AI 的忙碌，看得见。`
**English**：`See your AI working.`

---

## 二、GitHub 仓库展示字段（发布时照抄）

| 字段 | 内容 |
|---|---|
| Repo name | `siqqis-pet`（发布时确认，不强绑定本机目录名） |
| About / Description | 硅炁桌宠：住进桌面的开源 AI 伙伴——IDE / 桌面 AI 状态播报 · 形象衣橱 · 形象生成 · 本地 0 帧静息 |
| Website | 暂留空或放 Releases / 文档站（发布时填） |
| Topics | `desktop-pet` `electron` `mochi2d` `live2d` `ai-agent` `ide` `qoder` `deepseek-harness` `dsh-plugin` `workbuddy` `qwen` `doubao` `windows` `mit-license` |
| License | MIT（美术资产单独授权，见 ASSETS_LICENSE） |
| Release 标题 | `v0.1.0 — 硅炁桌宠首个开源预览版`（版本号按 package.json 实际值填） |

GitHub README 首屏顺序（与现有 README 一致）：Logo → 标题 → 一句话定位（中英）→ 技术底座 → License 徽章 → 简介 → 理念 → 功能 → 宿主支持 → 快速开始 → 底层设计 → 文档表 → 贡献/联系/许可。

---

## 三、插件社区提交文案（按平台字段）

> 详细规则、入口与待办见 [docs/distribution/PLUGIN_COMMUNITIES.md](distribution/PLUGIN_COMMUNITIES.md)。

### 3.1 DeepSeek Harness / DSH 插件（dsh-plugin.org）

- 一句话价值：`在 DeepSeek Harness 里装一只桌面小宠：Agent 干活时桌面上实时亮起执行中 / 干完了 / 等你确认，本地离线、静息 0 帧。`
- 能力分类：`界面与体验`（二级：`状态栏与小组件`）
- 安装命令（npm 包发布后）：`dsh plugin --profile web add <包名>`；源码安装：`dsh plugin --profile web add github:Hmission/<repo>`
- 兼容与运行：`Windows 10/11（桌面宠主程序）· macOS/Linux 仅开发模式；Node ≥ 20；Python ≥ 3.10（hook）；DSH 目标版本见插件包 README`
- 许可证：`MIT（代码）· 美术资产单独授权（ASSETS_LICENSE）`
- README 收录声明（硬性，放入插件包 README）：
  `本项目授权 [DSH Plugin](https://dsh-plugin.org/) 收录本仓库，并在该站展示插件信息。`

### 3.2 Qoder 插件（Qoder 开放平台 / 发布中心）

- 插件名：`硅炁桌宠 · Siqqis Pet`
- 简介（≤ 80 字）：`把硅炁桌宠接入 Qoder：干活时桌面小宠亮起执行中、干完转完成、等你确认即等待；本地离线、静息 0 帧、一键安装。`
- 详细说明要点：适用场景（Qoder 内写代码 / 审查 / 跑任务时的桌面状态可视化）；前置依赖（Windows、Node ≥20、Python ≥3.10，首次需从 GitHub Releases 获取桌宠主程序）；典型提问示例（「帮我接上硅炁桌宠」「帮我装这个形象」）；已知限制（hook 仅 Qoder / DSH 已验证；其它宿主走进程兜底）。
- 交付物：含 `.qoder-plugin/plugin.json` 的 ZIP（≤20MB，顶层不套目录）+ 图标（≤1MB）+ 16:9 展示图（≤6 张，单张 ≤1MB）+ 自测报告（Markdown/PDF/DOCX）。

### 3.3 千问办公（原 QoderWork 拓展生态）

- 推荐类型：优先 **Skill**（`SKILL.md` + `references/`，机审数分钟）；如需完整岗位套件则按 **Plugin**（`.qoder-plugin/plugin.json` + `skills/` + 可选 `.mcp.json`）。
- 一句话：`让硅炁桌宠盯着你的 AI 干活：装好后说一句「接上桌宠」，桌面小宠实时播报执行中 / 干完了 / 等你确认。`
- SKILL.md frontmatter 示例：

```yaml
---
name: siqqis-pet
description: 启动并接入硅炁桌宠（Siqqis Pet），把当前 AI 任务的执行中 / 完成 / 等待确认状态同步到桌面小宠。适用于用户提到桌宠、桌面宠物、硅炁、Siqqis、小人状态灯时。
version: 1.0.0
---
```

- 注意：Connector 类型要求公网 HTTPS + OAuth 2.0 + 企业身份核验，本产品不适用；不要按 Connector 提交。

### 3.4 WorkBuddy 插件

- 类型：`Skill + Hook` 组合（WorkBuddy 插件支持 Skill / MCP / Hook / Agent / Rule）。
- 一句话：`给 WorkBuddy 配一只桌面小宠：任务进行时桌面上亮起执行中，完成或等你确认都有状态提示，本地运行不联网。`
- 分发：内置市场公开提交入口以 WorkBuddy 官方页面为准（截至 2026-12 未见公开自助上架文档）；可先按「第三方插件市场地址」方式分发 GitHub 仓库/市场清单，待官方入口确认后提交。

### 3.5 豆包（豆包工作）

- 一句话：`把 AI 工作状态搬到桌面：硅炁桌宠实时显示执行中 / 完成 / 等待确认，本地离线、静息 0 帧。`
- 门槛提示：公开「商店插件」需企业资质认证（ISV）+ 平台审核；个人/社区自由上架未放开。近期只建议走企业插件/内部私有或等待开放（详见发布手册）。

---

## 四、短视频 / 图文演示脚本（30–60 秒）

1. **0–5s 钩子**：桌面右下角一只蓝发小女仆安静待机；字幕「给你的 AI 配个桌面同桌」。
2. **5–15s 亮起**：在 IDE 里发一条任务 → 小宠脚下 Qoder 小宠亮「执行中」；字幕「hook 事件一落盘，桌面 5 秒内亮起」。
3. **15–25s 完成与确认**：任务完成转「干完了」；弹出权限确认转「等你确认」；字幕「没证据只报静息，绝不假亮」。
4. **25–35s 换形象**：拖一个 zip 给 AI 说「装这个形象」→ 衣橱切换新形象；字幕「一份 zip 换一套形象，AI 帮你装」。
5. **35–50s 静息功耗**：静置 3 秒 → 任务管理器 GPU / 帧计数归零；字幕「静息 0 帧，DWM 0，不偷你性能」。
6. **收尾**：显示 GitHub 仓库与 License 徽章；口播「开源 MIT，桌宠 + 状态面 + AI 契约，欢迎 Star 和共建」。

---

## 五、禁用表述清单

- 不写「支持所有 IDE」→ 写「Qoder / DSH 已 hook 实证；其它宿主走进程存在档，插件适配路线见发布手册」。
- 不写「完全离线生成形象」→ 生成依赖外部图像 API / See-through / PSD2Live，缺件如实报。
- 不写「角色资产随仓开源」→ 代码 MIT，美术资产单独授权。
- 不写未经核实的插件市场名称或入口 URL；发布前以官方文档复核并回写发布手册。
