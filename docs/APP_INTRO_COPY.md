# 硅炁桌宠对外介绍文案库（APP_INTRO_COPY）

> **状态**：v2.4 | **维护**：Siqqis Pet | **更新**：2026-12-27（0.6.1：防壁 P0/P1 + 侧边栏治理：对话内嵌模型、知识合并记忆/图谱与生命周期总览、工坊命名、分组排序）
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
> 硅炁（Siqqis）：住进桌面的硅基生命伙伴。一个安装包 = 桌宠具身 + 内嵌核心：给项目做连仓脉动、管跨项目记忆、建本地知识图谱，同时让 IDE / 桌面 AI 的忙碌看得见；本地优先、无账号、无云端、静息 0 帧。

**English**
> Siqqis is a local-first silicon companion on your desktop. One package = desktop pet + embedded core: link your projects, keep cross-project memory, grow a local knowledge graph — and see your IDE / desktop agents at work. No account, no cloud, zero-frame idle.

### 版本二：标准版

**中文**
> 硅炁是一个跑在你电脑里的硅基生命伙伴：桌宠是她在桌面的具身（脸与手），内嵌的硅炁核心（本机 8899）是生命本体——记着你的项目、记忆与知识，按周期心跳自检。一个安装包即可启动，不另区分外部核心路径。
>
> 她把本地项目管理做进桌面：已有项目仓可在「项目」面板登记/移除为「肢体」，核心每周期只读探测其 git 脉动；用户记忆与项目记忆存在本机记忆库，可从宿主记忆目录只读导入，对话时按关键词自动参考，面板可直接新增/编辑/软删；文档、仓、代码与记忆连成本地知识图谱，可搜索、看节点关系、可重建。左栏按日常/守护/本地资产/外观四组排列：对话内嵌模型设置（未配置自动展开并禁用发送）；「防壁 → 攻性防壁」拆分为边界盾 Eggshell 与攻性 7 项（真实挂载、五态自检、敲门审计、恢复出厂）；「知识」合并记忆与图谱并提供生命周期总览（记忆池/知识图谱/宿主导入到 9D 的记忆流/治理健康，缺源与 9D 未接入如实标注）；「工坊」与形象相邻；项目/知识/防壁都是可管理全生命周期的活面板。
>
> 桌宠本身负责让 AI 的忙碌看得见：Qoder / DeepSeek Harness hook 真机验证，没证据只报静息/离线，永不假亮；多小宠、动作表情、形象衣橱、zip 资产接入、可选形象工坊；静息 2.5 秒后 0 帧。
>
> 本地优先、无账号、无云端；发行包不携带 API Key，模型 Key 在「对话 → 模型设置」填写、只存本机。桌宠壳 MIT 开源；内嵌核心 BUSL-1.1（个人/非商用免费）；角色美术资产单独授权。

**English**
> Siqqis is a silicon companion that lives on your desktop: the pet is her embodiment (face and hands), while the embedded core (`127.0.0.1:8899`) is the life itself — holding your projects, memory and knowledge and running its own heartbeat. One package starts everything.
>
> Local project management is built in: register or remove repos as limbs in the 「项目」 panel for a read-only git pulse; keep user and project memory in a local SQLite store with read-only import from host memory dirs, add/edit/soft-delete in the 「记忆」 panel and keyword-based auto-reference in chat; search the local knowledge graph, inspect node details with in/out edges and rebuild it from the 「知识」 panel. The 「防壁 → 攻性防壁」 panel is a real interactive control plane: a mounted Eggshell boundary shield (shadow by default, six forms) plus 7 offensive weapons default-off (honeytrap routes always mounted with disabled-404, semantic decoy guard and deception headers/fake-vuln pages hot-toggled; only immune_learner unmounted), SVG defense graph with five-state detail, posture stepper (teardown/deploy/deploy_full/reset_defaults), 6-item self-check, knock/audit log with recent events, master_off/clear-signal, two-step confirmation and bearer + one-time confirm token dual gate; honest external-edge UNKNOWN on loopback.
>
> The pet itself shows your AI's work: verified hooks for Qoder & DeepSeek Harness, honest idle/offline when there is no evidence, multi-pet stage, actions & expressions, wardrobe, zip asset import, optional character workshop, and 0 frames after 2.5s idle.
>
> Local-first, no account, no cloud; no API key ships in the package (fill it in the 「模型」 panel, stored locally). Pet shell is MIT; embedded core is BUSL-1.1 (free for personal/non-commercial use); art assets licensed separately.

### 版本三：极简版

**中文**：`一个包，一只桌宠，一个连续自我的本地伙伴。`
**English**：`One package. One pet. One continuous local self.`

---

## 二、GitHub 仓库展示字段（发布时照抄）

| 字段 | 内容 |
|---|---|
| Repo name | `siqqis-pet`（发布时确认，不强绑定本机目录名） |
| About / Description | 硅炁（Siqqis）：住进桌面的硅基生命伙伴——本地项目连仓 · 跨项目记忆 · 知识图谱 · 攻性防壁 · IDE 状态播报 · 形象衣橱 · 静息 0 帧 |
| Website | 暂留空或放 Releases / 文档站（发布时填） |
| Topics | `desktop-pet` `electron` `mochi2d` `live2d` `ai-agent` `local-first` `project-management` `memory` `knowledge-graph` `ide` `qoder` `deepseek-harness` `dsh-plugin` `workbuddy` `qwen` `doubao` `windows` |
| License | 桌宠壳 MIT + 内嵌核心 BUSL-1.1（见 engine/LICENSE 与 NOTICE）；美术资产单独授权（ASSETS_LICENSE） |
| Release 标题 | `v0.6.1 — 攻性防壁全交互 · 边界盾真挂载/五态自检 · 面板全生命周期（项目/记忆/知识）`（版本号按 package.json 实际值填） |

GitHub README 首屏顺序（与 0.6.1 README 一致）：Logo → 标题 → 一句话定位（中英）→ 技术底座 → 徽章 → 她是什么/不是什么 → 一生命多窗口图 → 预览 → 具身与器官 → 核心能力 → 设计理念 → 快速开始 → 架构 → 宿主/安全 → 边界 → 文档 → 贡献/联系/许可 → English Overview。

---

## 三、插件社区提交文案（按平台字段）

> 详细规则、入口与待办见 [docs/distribution/PLUGIN_COMMUNITIES.md](distribution/PLUGIN_COMMUNITIES.md)。

### 3.1 DeepSeek Harness / DSH 插件（dsh-plugin.org）

- 一句话价值：`在 DeepSeek Harness 里装一只桌面小宠：Agent 干活时桌面上实时亮起执行中 / 干完了 / 等你确认，本地离线、静息 0 帧。`
- 能力分类：`界面与体验`（二级：`状态栏与小组件`）
- 安装命令（npm 包发布后）：`dsh plugin --profile web add <包名>`；源码安装：`dsh plugin --profile web add github:Hmission/<repo>`
- 兼容与运行：`Windows 10/11（桌面宠主程序）· macOS/Linux 仅开发模式；Node ≥ 20；Python ≥ 3.10（hook）；DSH 目标版本见插件包 README`
- 许可证：`桌宠壳 MIT + 内嵌核心 BUSL-1.1 · 美术资产单独授权（ASSETS_LICENSE）`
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
