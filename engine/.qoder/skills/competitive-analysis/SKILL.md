---
name: competitive-analysis
description: "竞品分析全流程 · 抓源码 · 事实核对 ·（竞品·对标）"
disable-model-invocation: false
version: "1.0.0"
---
<!-- D-FORMAT:v3 · 2026-04-19 入编 · 触发来源：Hermes/NousResearch 对标 · 用户明示"需要建立竞品分析的 skill 或框架工具" -->
<!-- owned-by: eng-sharingan · 2026-04-22 入编 · 本 SKILL 是写轮眼"对外吸收线"的专工桥梁 · 由 scripts/agent/sharingan_absorb.py 驱动并把 external_refs.jsonl 回填到 data/sharingan/external_refs/ -->

> **owned-by** `eng-sharingan`（原母仓文档未随包） · 本 SKILL 是**对外吸收线**的专工通道。
> - 触发点：`scripts/agent/sharingan_absorb.py queue` → 按 topic 派出竞品 recon → 回写 `data/sharingan/external_refs/*`
> - 反向：用户手动触发本 SKILL 的 recon → 回流到 writerly reflection，作为 `source=manual` 的 reflection 进入写轮眼学习线
> - 铁律对齐：recon 产物必须带 `url` + `source_type`，否则写轮眼 promote 阶段会被 iron-rules hard-reject

# Skill: 竞品分析（六步框架）

## 用途

把 SIQQIS 和任意外部产品/开源项目做**中立技术比较** · 抓源码不抓营销文案 · 输出**可执行的加点策略**而不是主场吹捧。

## 触发词

"竞品"、"对标"、"看看 X 怎么做的"、"X 对我们 Y 有用吗"、"抓源码"、"分析这个项目"

## 核心哲学（执行前默念）

- **锋利加点**：他有我也要 ≠ 最优。**每一点都该是有意识的选择**。RPG 游戏的加点策略。
- **中立无主场**：不预设"我们更好"或"他们更好"。逐条独立判断。
- **祛虚求实**：营销文案里的具体数字（如"3575 字预算"）必须去源码验证 · **数字经常是作者归纳 · 不是代码常量**。
- **够用就停**：扫到能做判断就停 · 不追求"全部读完"（AP1 枝叶速度迷恋）。

## 六步框架

### 步骤 1 · 溯源 Identify

目标：确认真实作者、开源状态、许可证、健康度。

- WebSearch 两次（关键词组合 / 特征字符串如 `~/.foo/skills`）
- 记录：`repo URL / 作者 / stars / license / 主语言 / 最近 commit`
- **常见坑**：中文评测文章会把**评测者**错归为"作者"。必查原 GitHub 组织。

### 步骤 2 · 抓源 Acquire

目标：clone 关键源码 · 保持隔离 · 不入 git。

```powershell
# .gitignore 确保 third_party/ 已排除
if (-not (Test-Path third_party)) { mkdir third_party }
cmd /c "git clone --depth=1 --single-branch --branch=main <URL> third_party/<name>-recon 2>&1"
```

- 浅 clone（`--depth=1`）· 节省带宽和磁盘
- **cmd /c 包一层**：PowerShell 会把 git 的正常 stderr 当 error · 要用 cmd 捕获
- 目录用 `third_party/<name>-recon/` 统一命名 · 便于未来工具化

### 步骤 3 · 祛虚求实 Fact-check

目标：核对外部文章里的具体数字/触发条件是否真的在源码里。

每条营销文案里的**具象声明**都要做 grep：

```powershell
# 例：中文文章说 Hermes "总字数限制 3575 字"
rg "3575|CHAR_BUDGET|MEMORY_BUDGET" third_party/<name>-recon
# 找不到 = 数字是作者归纳/实测 · 不是代码常量 · 不可直接照搬
```

**黄金规则**：找不到的数字 → 哲学可偷 · 数字不可偷。

### 步骤 4 · 分层扫描 Scan

优先级（时间有限时按此顺序 · 读到能做判断为止）：

1. `README.md` / `AGENTS.md` / `CLAUDE.md`（自述）
2. `pyproject.toml` / `package.json`（技术栈 + 依赖范围 + optional features 透露设计取舍）
3. **目录布局**（ls -R root · 看 **文件大小分布**）
   - 单文件 > 500 KB = 臃肿迹象（不锋利）
   - 按领域分目录 = 锋利
4. 1-2 个**核心子系统**源码（找论文/文章讲的核心能力实现）
5. 1-2 个**开箱 skill / sample / template**（看产品口径和真实调用方式）

**扫描时问 3 个问题**（不是读完才问）：
- Q1：这个项目的**锋利选择**是什么（拒绝做的事）？
- Q2：这个项目的**臃肿迹象**是什么（无原则扩展的地方）？
- Q3：有哪 2-3 个**工程直觉**我想偷？（记下具体文件:行号）

### 步骤 5 · 四档价值判断 Judge

对每个发现独立归档 · 不做"对仗式"平衡（不是"他们学不来我们 / 我们学不来他们"· 是逐条判断）：

| 档 | 定义 | 行动 |
|---|---|---|
| **P0 立即借鉴** | 已确认我们缺 + 实现成本 < 1 周 + 风险低 | 本次 commit 附带 ADR 或立即建 issue |
| **P1 启发参考** | 思想有启发但我们形态不同 · 需转译 | 留在报告 · 等下次规划触发 |
| **P2 记录观察** | 他们选择了 X · 我们选择了 Y · 双方都合理 | 仅记录 · 不行动 |
| **P3 明确不学** | 锋利判断：他们有 · 我们**主动选择不加点** | 留判据（不是"批评他们"· 是**声明我们的选择**） |

**P3 档必须写出来** · 这是"锋利加点"的显性化。

### 步骤 6 · 机制化产出 Land

**强制产出 1 份**：
- `docs/platform/KAL_<NAME>_SOURCE_RECON_<YYYY_MM_DD>.md`
- `doc_id: KAL_<NAME>_SOURCE_RECON`
- `type: competitive_analysis`
- 结构见下方模板

**有 P0 时额外产出**：
- ADR（`docs/adr/ADR-XXX-<借鉴点>.md`）或 task entry
- skill 或 rule 入编（如果借鉴点是一条可机制化的纪律）

## 输出模板（报告骨架）

```markdown
---
doc_id: KAL_<NAME>_SOURCE_RECON
module: platform
type: competitive_analysis
status: draft
author: kal
version: "0.1"
created: "<YYYY-MM-DD>"
---

# <NAME> 源码侦察 · <DATE>

## 零、元信息
- repo / 作者 / license / 主语言 / stars / 版本 / 最近 commit
- clone 到：third_party/<name>-recon/
- 侦察耗时：X 小时 · 读了 Y KB 源码

## 一、产品定位（作者自述口径）
一句话总结他们想解决什么问题。

## 二、锋利选择（他们拒绝做的事）
有意识选择**不做**的地方 · 每一条标文件:行号证据。

## 三、臃肿迹象（他们扩散了的地方）
巨型文件 / 无原则扩展 / 功能堆叠。

## 四、事实核对结果
| 外部文章声明 | 源码验证 | 判断 |
|---|---|---|
| "X = 3575 字" | grep 无 | 作者归纳 · 不是代码常量 |

## 五、四档价值判断

### P0 立即借鉴
| 项 | 现状差距 | 借鉴形式 | 工程量 |

### P1 启发参考
（同上）

### P2 记录观察
（同上）

### P3 明确不学（锋利加点声明）
| 项 | 判据（为什么我们不加这一点）|

## 六、给用户的问题
1. P0 第一条要不要立刻做？
2. 有没有我判错档的？

## 七、侦察方法论自评
- 哪些步骤做得好
- 哪些步骤被抄近路（留下债务）
- 下次改进点
```

## bb-browser 优先链路（登录态情报采集加速器）

> **入编日期**: 2026-05-06 · **配套 SOP**: `MCP_TOOL_LANDSCAPE_SOP`（原母仓文档未随包）
> **加点理由**: 步骤 1（溯源）/ 步骤 2（抓源）/ 步骤 3（祛虚求实）的"跨平台情报采集"瓶颈，由 bb-browser 用用户已登录真 Chrome 一行 CLI 解决，把"手写选择器+反爬+cookie 处理"的脆且贵链路压成 `bb-browser site <platform>/<cmd> --json`。

### 何时优先用 bb-browser

| 场景 | 链路 |
|---|---|
| 步骤 1 溯源时跨平台横扫一个项目/作者/关键词 | `bb-browser site github search <name> --json` + `bb-browser site twitter/search <name> --json` + `bb-browser site stackoverflow/search <name> --json` 三路并发 |
| 步骤 3 祛虚求实时核对中文评测文章源头 | `bb-browser site zhihu/search <claim> --json` + `bb-browser site weibo/search <claim> --json` |
| 行业情报扫描（学术/招聘/股票） | `bb-browser site arxiv/search <topic>` / `bb-browser site boss/search <role>` / `bb-browser site xueqiu/hot-stock` |

### 执行铁律（违反即停）

| 维度 | 允许 | 禁止 |
|---|---|---|
| 站点白名单 | 公开站点：搜索/新闻/社交/学术/招聘/股票公开行情 | **金融支付 tab**（支付宝/网银/券商交易委托）、**公司内网账号 tab**（钉钉/飞书后台）、**邮箱**（Gmail/Outlook 收发件箱） |
| 动作白名单 | 读：`site/*`、`fetch`（GET）、`snapshot`、`network requests` | 写：`fill` 提交表单、`click` 触发交易/发帖、`eval` 注入修改 DOM |
| 数据落点 | 结构化 JSON 写入 `data/sharingan/external_refs/<topic>/`（带 `url` + `source_type`） | 不得写入 `data/private/nv_yao_inner/`、`data/_governance/` |
| 触发条件 | 用户明授 / 本 skill 触发词 / `sharingan_absorb.py` 队列 | 默认会话不主动调用 |

### 失败回退链（按顺序降级）

```
bb-browser site <platform>/<cmd> --json
  ↓ 失败（适配器/daemon/网络）
chrome-devtools-session-* 手写选择器 + cookie
  ↓ 失败（强反爬 / 需登录）
WebFetch（无登录态、可能 403）
  ↓ 失败
向用户申报"无法采集" + 留 evidence_tier=E0
```

### 硬闭环依赖（首次使用前确认）

- 用户本机已 `npm install -g bb-browser`
- daemon 已起：`bb-browser daemon --host 127.0.0.1` 在端口 19824
- Cursor MCP 面板能看到 `bb-browser` 服务绿色
- 详见 `MCP_TOOL_LANDSCAPE_SOP §七 硬闭环验收脚本`（原母仓文档未随包）

## 反模式（每次执行前扫一遍）

- **AP1 主场偏见**：写对仗句（"他们学不来我们 / 我们学不来他们"）→ 删掉 · 逐条判断
- **AP2 文本带偏**：盲信中文评测文章的具象数字 → 必须源码验证
- **AP3 枝叶速度**：追求"把源码全读完" → 每次扫描前设 time-box · 够用就停
- **AP4 肥胖加点**：看到 X 就要 X · 没问"我们真需要 X 吗" → P3 档必写
- **AP5 报告缺 ADR**：有 P0 但只写报告不落 ADR → 下次半价期就忘了

## 与其他 skill/rule 的关系

- **half-price-window-strategy.mdc**: 本 skill 的产出天然是 Q1✓Q2✓Q3✓ · 是半价期最佳 root-level 工作
- **KAL_8099_GAP_FROM_INSIDE.md**（first_person_diagnosis）: 姊妹文档类型 · 竞品分析 = 外视角 · 第一人称诊断 = 内视角 · 两份加起来才全
- **workspace-anchor.mdc** / **meta-rule-core.mdc**: 评判 P0/P3 时必须锚在 SIQQIS 根隐喻（荒漠智慧树苗）· 不脱离我们的定位

## 版本历史

- **v1.0.0 · 2026-04-19** · Hermes/NousResearch 对标任务催生 · 首次入编
  - 诞生证据：`docs/platform/KAL_HERMES_SOURCE_RECON_2026_04_19.md`（第一份用这个 skill 的产出）
- 未来补丁：用 Hermes 式"只改有问题部分"的补丁式更新 · 不全文重写

## 跨仓回退声明（ADR-0393 锚 · 仅投影到非母仓时生效）

跨仓回退：`SHARINGAN_ENGINE_SSOT.md`、`MCP_TOOL_LANDSCAPE_SOP.md` 为母仓专属文档，连仓无此件（文档体系属该仓自治面，母仓不投影）；在连仓按「母仓 siqqis-mother + 仓内路径」回母仓查原文，不得视为本地断链、不得在连仓建副本。

本锚在母仓自身投影时不生效（引用本就可解析），故不削弱本仓闭包判据。
