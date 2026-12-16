# 开源与插件社区发布手册（PLUGIN_COMMUNITIES）

> **核验时间**：2026-12-15（规则与入口会变，提交前以官方页面为准）
> **适用范围**：硅炁桌宠（本仓）的 GitHub 开源首发，以及 DeepSeek Harness（DSH）、Qoder、千问办公、WorkBuddy、豆包等生态的插件/扩展上架执行路线。
> **免责声明**：DSH 插件市场 `dsh-plugin.org` 为社区维护的非官方市场；各平台审核要求以官方最新文档为准。

---

## 0. 一句话结论（先看这张表）

| 渠道 | 能不能上 | 上什么 | 当前缺口 | 优先级 |
|---|---|---|---|---|
| **GitHub** | ✅ 主阵地 | 源码仓库 + README + License + Releases + Issue/PR 模板 | 建仓/配 remote、补截图与首批 Release、仓库字段 | P0 |
| **DeepSeek Harness / DSH** | ✅ 可上（社区市场自动收录；官方插件中心需 npm） | 独立的**DSH 插件包装**（导出 `apply(ctx)`），负责唤起/接入桌宠；不是把桌面 App 源码直接标 topic | 需新建 DSH 插件包（独立仓库或 monorepo 子包）+ `dsh-plugin` topic + README 收录声明 + npm 包（可选） | P1 |
| **Qoder** | ✅ 可上（开放平台发布中心审核） | 含 `.qoder-plugin/plugin.json` 的插件 ZIP：Skill + Hook（桌宠安装/接入/状态播报） | 需按 Qoder 插件规范打包 ZIP + 图标 + 16:9 截图 + 自测报告，走 open.qoder.cn 提交审核 | P1 |
| **千问办公**（含原 QoderWork 拓展生态） | ✅ 可上（客户端内「我的发布」自助提交 → 审核） | 优先 **Skill**（`SKILL.md`）；可升级 **Plugin**（`.qoder-plugin/plugin.json` + `skills/`）；不建议 Connector（需公网 HTTPS + OAuth + 企业核验） | 需写 Skill 文档与可执行步骤、机审前自查（无 TODO/占位符/密钥） | P2 |
| **WorkBuddy** | 🟡 类型支持，公开上架入口待核实 | 插件包 = Skill + Hook（WorkBuddy 支持 Skill/MCP/Hook/Agent/Rule） | 截至 2026-12-15 未检索到公开自助上架文档；可走「添加第三方插件市场地址」（插件页 `+`），或待官方入口开放后提交 | P2 |
| **豆包（豆包工作）** | 🟡 门槛高（需企业资质） | 「商店插件」公开上架 | 官方文档：企业插件 vs 商店插件；公开上架由豆包平台审核且**需要企业资质认证（ISV）**；个人自由上架未开放 | P3（观察） |

---

## 1. GitHub 开源首发（P0）

### 1.1 发布前必须闭环的门（已在本仓完成的部分）

- [x] `npm run verify` 在干净克隆（无模型资产）可 PASS；`doctor` 缺模型时给 WARN 不 FAIL
- [x] 死依赖/死测试清理：移除已迁出社交链路的 `test/e2e_dom.mjs` / `local_nostr_relay.mjs`、`nostr-tools`；`ws` 仅测试用已移入 devDependencies
- [x] 文档与代码口径对齐：T0 分状态 TTL（90s / working 600s）、宿主支持范围（Qoder / DSH 已验证，Cursor 明确拒绝）、本机绝对路径清理
- [x] 社区健康文件：README（中英）· CONTRIBUTING · CODE_OF_CONDUCT · SECURITY · CHANGELOG · Issue/PR 模板
- [x] 新品牌资产：官方 logo / 托盘 / 多尺寸 ico 已入库（`tools/brand/` 主图可复现）
- [x] 静息功耗契约与异步状态探针（实测：静息 0 帧 / DWM 0；主进程不阻塞）

### 1.2 发布动作（需大王/维护者操作）

1. 在 GitHub 创建公开仓库（建议名 `siqqis-pet`），绑定 remote 并推送 `master`。
2. 仓库设置：About 描述与 Topics 照抄 [APP_INTRO_COPY §二](../APP_INTRO_COPY.md)；开启 Issues / Discussions（可选）；保护 `master`（要求 PR）。
3. 打首个 tag / Release（如 `v0.1.0`）：附 `node scripts/package.mjs` 生成的源码包（`package/` 已 gitignore，手动上传 Release Assets）。
4. 补 3–6 张 16:9 界面截图到 `docs/assets/screenshots/`（角色资产窗口定稿后拍，尺寸 1280×720 或 1920×1080，单张 ≤1MB），并回写 README 截图区。
5. 确认 `.gitignore` 不含误提交：`data/`、`petpacks/*`、`dist/`、`node_modules/`、`package/`、`tmp/`。
6. 合规三件在仓库根且被 README 链接：`LICENSE`、`ASSETS_LICENSE`、`TRADEMARK`；`THIRD_PARTY_NOTICES.md` 随 Release 分发。

### 1.3 定位口径（对外统一）

- 产品名：**硅炁桌宠 / Siqqis Pet**；启动器产物：`硅炁桌宠.exe`（旧名 `PetLauncher.exe` 已废弃，不再出现在对外文档）。
- 一句话：住进桌面的开源 AI 伙伴——IDE / 桌面 AI 状态播报 · 形象衣橱 · 形象生成。
- 宿主口径：Qoder / DeepSeek Harness 已 hook 实证；Cursor 等未验证宿主走「进程存在档」（只报 idle/offline，绝不假亮）；其它 IDE / 桌面 AI 通过通用状态面 + 插件包装逐步接入。

---

## 2. DeepSeek Harness（DSH）插件社区（P1）

### 2.1 公开事实（2026-12-15 核验）

- DSH 是 DeepSeek 的插件化 Agent 框架，一切皆插件（模型适配器、工具、会话日志、Agent loop 都是插件），插件需导出 `apply(ctx)`。
- 社区市场 **dsh-plugin.org**（非官方）：自动扫描带 GitHub topic `dsh-plugin` 的公开仓库；**硬性收录条件**：
  1. 公开仓库 + GitHub Topics 含 `dsh-plugin`；
  2. 根目录有 `package.json`（含包名/版本）；
  3. 插件导出 `apply(ctx)`；
  4. README 包含收录声明原文：`本项目授权 [DSH Plugin](https://dsh-plugin.org/) 收录本仓库，并在该站展示插件信息。`
  5. README 含可复制安装命令（`dsh plugin --profile web add <包名>` 或 `... github:<owner>/<repo>`）。
- DSH 客户端「插件中心」只展示已发布 npm、可用 `dsh plugin --profile web add <包名>` 一键安装的插件；只发 GitHub 也能被社区市场展示（源码安装）。
- 能力分类（11 类）：界面与体验 / 会话与消息 / 记忆与上下文 / 工具与能力 / 技能与智能体 / 工作流与自动化 / 集成与连接 / 模型与推理 / 开发与运维 / 数据与知识 / 娱乐。硅炁桌宠归 **界面与体验**（二级：状态栏与小组件）。

### 2.2 执行方案（我们需要做的）

- **不要把主仓直接标 `dsh-plugin`**：主仓是 Electron 桌面 App，不导出 `apply(ctx)`，直接标 topic 会被审核打回且污染主仓。
- 新建 DSH 插件包装（独立仓库如 `dsh-siqqis-pet`，或后续 monorepo 子包）：
  1. `package.json`（`name: dsh-siqqis-pet`，`version`，`main`/`exports` 指向入口，`keywords: ["dsh-plugin"]`）；
  2. 入口导出 `apply(ctx)`：注册命令/工具——「启动/接入硅炁桌宠」（调用主仓安装路径或提示获取 Release）、「把当前任务状态写到桌宠活动根」（可选直写 `pet_activity.json`，省去依赖主仓 hook）；
  3. README：一句价值 + 安装命令 + 收录声明 + 权限/外部依赖/平台限制（Windows 主程序，macOS/Linux 仅开发）；
  4. 自测：在 DSH 里 `dsh plugin --profile web add github:Hmission/dsh-siqqis-pet` 装载 → 启停命令可用 → 桌宠状态亮起；
  5. 发布：push GitHub → 仓库加 topic `dsh-plugin` → 必要时发 npm（进入官方插件中心）→ 按 dsh-plugin.org 提交模板提 Issue。
- 提交前自查（官方清单）：README 收录声明 / 仓库公开 / topic / 安装命令 / `apply(ctx)` / 根 `package.json`。

---

## 3. Qoder 插件社区（P1）

### 3.1 公开事实（2026-12-15 核验）

- Qoder 插件 = Skill / MCP / Agent / Command / Rule / Hook 的任意组合包；客户端入口：`扩展 → 插件 → 添加插件 → 导入插件`（ZIP）或 Plugin Creator。
- 公开发布：在 [Qoder 开放平台](https://open.qoder.cn/) 发布中心提交 → 审核通过自动上架开放市场并同步 Qoder 全家族产品；客户端 **扩展 → 插件 → 添加插件 → 上架到公开市场** 可直达发布页。
- 交付物与规格：
  - 插件 ZIP ≤ **20 MB**，**顶层不套多余目录**，必须含 `.qoder-plugin/plugin.json`；
  - 图标 PNG/JPG/GIF/WebP/SVG ≤ 1 MB；
  - 展示案例图 ≤ 6 张（16:9，640×360 ~ 3840×2160，单张 ≤1 MB）；
  - 自测报告 PDF/DOCX/Markdown ≤ 10 份（单份 ≤ 20 MB）。
- 常见驳回：ZIP 结构错误/缺 `plugin.json`；凭据泄漏（Key、`.env`、Token）；无法复现验证；介绍夸大或没写前置依赖；应用型插件缺交互截图/自测。

### 3.2 执行方案

- 做一个 **Qoder 插件包装**（建议放 `plugin-qoder/` 或独立仓库，ZIP 打包时只打内容层）：
  - `.qoder-plugin/plugin.json`（名称/版本/描述/图标等元数据）；
  - `skills/siqqis-pet/SKILL.md`（安装、接 hook、换形象、启动器说明，调用本仓 `install.md` / 三份契约）；
  - `hooks/`：内置本仓 `pet_activity_hook.py` 的调用说明，或提供一键注册脚本引用（注意：Qoder 插件市场审核会审脚本与外部依赖，必须写明 PowerShell/Python 依赖，不内置未知二进制）；
  - `README.md`、图标（`apps/pet/public/icon.png` 或 512 PNG）、16:9 截图（UI 定稿后拍）。
- 提交步骤：完成发布者资料与认证 → 我的扩展 → 开始发布 → 选「插件」→ 上传 ZIP → 填名称/简介/详细说明/前置依赖/已知限制 → 上传截图与自测报告 → 提交审核 → **我的扩展** 跟进 → 上线后在 Qoder 客户端验证搜索与安装。
- 本地预验：先 `扩展 → 插件 → 添加插件 → 导入插件` 装本地 ZIP，走完「安装 → 接 hook → 桌宠亮起」全链路再提审。

---

## 4. 千问办公（原 QoderWork 拓展生态）（P2）

### 4.1 公开事实（2026-12-15 核验）

- 阿里云《QoderWork 拓展发布指南（Skill / Plugin / Connector）》：四类拓展（Skill / Plugin(专家套件) / Connector / 工作台）共享自助上架通道——**QoderWork 内「我的发布 → 提交新拓展」→ 审核 → 公开市场**，可在「我的发布」管理版本与信息。
- **Skill**（最轻）：独立文件夹 + `SKILL.md`（YAML frontmatter：`name` 小写字母数字连字符 ≤64、`description` 第三人称写职责与触发关键词、`version` 语义化版本）+ 可选 `references/`；机审为主，通常数分钟；避免 TODO/占位符/伪代码/密钥。
- **Plugin（专家套件）**：`.qoder-plugin/plugin.json` + `skills/` + 可选 `agents/`、`.mcp.json`、`CONNECTORS.md`、`README.md`；围绕真实岗位组织（2–6 字）；依赖的 Connector 必须是市场已上架条目；客户端结构预检 + 机审。
- **Connector**：须为公网 HTTPS MCP Server + 完整 OAuth 2.0 + 企业实名/电话核验 + 隐私政策/服务条款 + 自测报告（含近 7 天可用性），审核 3–5 工作日——**硅炁桌宠不做 Connector**（本机桌面程序，无公网 OAuth Server）。
- 另有千问 AI 平台技能/MCP 市场（platform.qianwenai.com）；入口与字段以上述官方页面为准。

### 4.2 执行方案

- 先交 **Skill**（机审快、风险低）：`siqqis-pet/SKILL.md`——描述当前任务的「执行中 / 完成 / 等待确认」如何同步到桌宠；给出前置环境检查（Windows、Node≥20、Python≥3.10）、安装步骤（GitHub Release / 本仓 `install.md`）、接 hook（`install_hook.py --host qoder|dsh`）、验收三态、失败如实报；`references/` 可放 `docs/ai` 三份契约摘要。
- 若审核/运营需要更强整合，再升级为 **Plugin**：`.qoder-plugin/plugin.json` + 同名 skill + README/图标；不要引入 Connector。
- 提交入口：QoderWork/千问办公客户端 → 设置 → 我的发布 → 提交新拓展 → 选择 Skill/Plugin → 填公开信息（名称/简介/图标/分类）→ 上传 ZIP → 等机审。
- 注意：发布指南明确 Skill 发布后 `name` 不可改；先用 `siqqis-pet` 占位并确认。

---

## 5. WorkBuddy 插件（P2，入口待核实）

- WorkBuddy 5.12.0 起把「专家 / 技能 / 连接器」整合为「插件」（官方文档插件系统列 5 类：Skill / MCP / Hook / Agent / Rule）。
- 分发能力：插件管理页支持 `+` 添加**第三方插件市场地址**（输入市场地址后浏览/安装）；文档中也支持对话式创建插件（plugin-creator）。
- **截至 2026-12-15 未检索到 WorkBuddy 公开商店自助上架文档**（仅有第三方市场地址/分享路径）。因此：
  1. 先准备 WorkBuddy 插件包（Skill `SKILL.md` + Hook 脚本 + README/图标），在 WorkBuddy 客户端用「自定义/导入/插件市场地址」跑通；
  2. 关注官方开发者文档/发布入口；入口开放后按其要求提交（属于待官方核实项，不在对外文案写「已上架 WorkBuddy 商店」）。

---

## 6. 豆包（豆包工作）插件（P3，门槛高）

- 官方文档（open.doubao.com）：插件按发布范围分 **企业插件**（本企业成员，企业审核，设仅自己可见时无需审核）与 **商店插件（公开上架）**（所有豆包用户可搜装，**豆包平台审核**，**需要企业资质认证 ISV**）。
- 公开资料显示豆包技能/连接器生态以官方自研 + 企业私有自定义为主，未开放全网自由上架集市（需以官方最新文档为准）。
- 结论：个人/开源首发阶段**不投豆包公开商店**；可保持进程兜底（桌宠 T2 档可显示「豆包」在运行但无 hook 时只报静息），待主体具备企业资质或官方开放社区插件后再评估。

---

## 7. 执行顺序与工单清单

### Phase 0 — GitHub 首发（本窗口可完成文档/门禁，建仓推送需大王）
- [x] 修 TTL 测试红 / 清死依赖与死测试 / verify 干净克隆可过 / doctor 不再因缺模型 FAIL
- [x] README（中英）+ 文案库、CONTRIBUTING / CODE_OF_CONDUCT / SECURITY / CHANGELOG / Issue+PR 模板
- [x] 建 GitHub 仓库并配 remote、About/Topics、首个 Release（`Hmission/siqqis-pet` · `v0.1.0` 已发布）
- [x] 界面预览截图与演示视频已入 `docs/assets/preview/`（7 张截图 + 4 段视频，README 预览区已挂）

### Phase 1 — DSH 插件包装（P1）
- [x] 独立仓库 `Hmission/dsh-siqqis-pet`：导出 `apply(ctx)`，注册 `siqqis_pet_connect / siqqis_pet_report / siqqis_pet_status` 工具并监听 DSH 生命周期写活动根；根 `package.json` + `cordis.patch.yml`
- [x] README 收录声明 + 安装命令 + 权限/限制；`node --test` 4/4 通过（2026-12-16）
- [x] GitHub 公开仓库 + topic `dsh-plugin`（dsh-plugin.org 自动扫描收录）
- [ ] 本地 DSH 客户端装载烟测（本机无 `dsh` CLI，待装有 DSH 的环境复验）
- [ ] npm 发布（可选，进入 DSH 官方插件中心；本机 npm 未登录）

### Phase 2 — Qoder 插件（P1）
- [x] `plugins/qoder/siqqis-pet/`：`.qoder-plugin/plugin.json` + `skills/siqqis-pet/SKILL.md` + `references/` 四份契约 + 图标 + README
- [x] 打 ZIP（顶层不套目录，0.16 MB ≤20MB）+ 图标 + 6 张 16:9 截图 + `SELF_TEST_REPORT.md`（`plugins/dist/qoder/`）
- [x] 离线校验器对插件目录与 ZIP 均 `OK: no issues found`
- [ ] 本地导入预验 → open.qoder.cn 发布中心提交审核 → 上线后客户端搜索/安装验收（需 Qoder 客户端与发布者登录）

### Phase 3 — 千问办公（P2）
- [x] Skill 源码与提交 ZIP 备好：`plugins/qianwen/siqqis-pet/` + `plugins/dist/qianwen/siqqis-pet-1.0.0.zip`（ZIP 已调整为根目录直含 `SKILL.md`）
- [x] 已提交千问AI平台技能市场审核（2026-12-16）：`siqqis-pet` v1.0.0 候选版本 / 状态「审核中」；完整标识 `@user_nedkg/siqqis-pet`
- [ ] 等待审核结果并在上线后客户端安装验收
- [ ] （可选）升级 Plugin（`.qoder-plugin/plugin.json` + skills/）

### Phase 4 — WorkBuddy（P2） / 豆包（P3）
- [x] WorkBuddy 备包：`plugins/workbuddy/siqqis-pet/`（Skill + `hooks/pet_activity_hook.py` + references + icon）+ `plugins/dist/workbuddy/siqqis-pet-0.1.0.zip`
- [ ] WorkBuddy：客户端第三方市场地址/本地导入验证（Hook 注册格式待真机验证）；官方入口开放后再提审
- [ ] 豆包：保持进程兜底；只在获得企业 ISV 资质后评估商店插件（个人阶段忽略）

---

## 8. 参考来源（2026-12-15 核验）

- Qoder 发布指南（开放平台发布中心 / ZIP 规格 / 审核）: https://docs.qoder.cn/developers/publishing/overview
- Qoder 自定义扩展发布指南（插件导入/上架入口）: https://docs.qoder.cn/qoder/extension-publishing
- Qoder 插件说明（组件与市场）: https://docs.qoder.com/zh/qoder/plugins
- QoderWork 拓展发布指南（Skill / Plugin / Connector 规范与上架）: https://www.alibabacloud.com/help/zh/lingma/qoderwork-extension-release-guide-skill-plugin-connector
- DSH Plugin 市场与收录要求: https://dsh-plugin.org/zh/plugins 、 https://dsh-plugin.org/zh/submit
- WorkBuddy 插件系统（插件类型 / 第三方市场地址）: https://www.workbuddy.cn/docs/workbuddy/Plugins
- 豆包开放平台开发文档（企业插件 vs 商店插件 / ISV）: https://open.doubao.com/document
- 千问 AI 平台自定义 MCP / Skills: https://platform.qianwenai.com/docs/agent-infra/managed-agents/best-practices/custom-mcp-skills
- 参照开源呈现: https://github.com/Hmission/pocketpal-ai-fork

---

## 9. 2026-12-16 上架包装执行记录

- **DSH**：新建公开仓库 <https://github.com/Hmission/dsh-siqqis-pet>（topic `dsh-plugin`），`node --test` 4/4 通过；安装命令 `dsh plugin --profile web add github:Hmission/dsh-siqqis-pet`。本机无 `dsh` CLI、npm 未登录，客户端装载烟测与 npm 发布待补。
- **Qoder**：源码 `plugins/qoder/siqqis-pet/`；提交包 `plugins/dist/qoder/siqqis-pet-0.1.0.zip`（0.16 MB）、6 张 16:9 截图、`SELF_TEST_REPORT.md`；离线校验器目录与 ZIP 均 `OK: no issues found`。待客户端预验与 open.qoder.cn 提交。
- **千问办公**：已通过千问AI平台技能市场（`qianwenai.com/hub/skills`）提交 Skill 审核：`siqqis-pet` v1.0.0，候选版本状态「审核中」，完整标识 `@user_nedkg/siqqis-pet`（2026-12-16）；提交包根目录直含 `SKILL.md`。
- **Qoder**：暂停提交（2026-12-16 大王令：审核有问题）；已预填发布者资料但未提交。
- **WorkBuddy**：Skill + Hook 备包 `plugins/workbuddy/siqqis-pet/` 与 `plugins/dist/workbuddy/siqqis-pet-0.1.0.zip`；公开入口与 hook 格式待核实。
- **汇总清单**：`plugins/dist/PLUGIN_SUBMISSION_PACK.md`（其中 `plugins/dist/` 已 gitignore，仅本地提交素材）。
