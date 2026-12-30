# 能力矩阵

> **历史文档（v1.0 期快照）**：0.4.x/0.5.0 起能力面已变化（core 8899 取代 8099 生命服务、桌宠「模型」面板取代 `SIQQIS_MODEL_*` 作为主配置入口、单发行包内嵌核心）。当前运行时见 [CORE_RUNTIME.md](CORE_RUNTIME.md) 与 [SINGLE_RELEASE_PACKAGE.md](SINGLE_RELEASE_PACKAGE.md)。

> 状态：active · v1.0 · 2026-11-26（2026-12-28 现役修订见下）
> **2026-12-28 现役补充**：单软件核心 47 路由；桌宠工作台（SQLite `chat.db` 会话/ReAct/持久审批单源/停止超时/模式权限/事件审计/分页/交接导出/记忆候选确认）；产品星图 SSOT=`docs/design/organ_manifest.json`（`core_routes` 与运行时双向校验）。
> **2026-12-30 现役补充（0.6.5）**：**桌宠为唯一主界面**；8888 身体窗口 / 旧 Admin UI（`admin_ui` 不随包）与 8099 控制台 Web UI 不属必需（`launch.py` 仅 legacy 可选诊断）；后台周期任务由 `core_scheduler` 承担；宿主完整支持仅 Qoder（其余见 README 宿主表）。
> 这是用户/维护者看的能力契约。内部实现细节见 [ORGAN_MASTER_TREE.md](ORGAN_MASTER_TREE.md)。

## 状态图例

| 状态 | 含义 |
|---|---|
| `live` | 当前公开入口可用，身体窗口实际调用 |
| `ready` | 路由/能力可用，当前 UI 不一定调用 |
| `preview` | 可用但明确是早期形态，可能缺少完整交互 |
| `partial` | 有实现，但数据源、宿主或使用面不完整 |
| `hidden` | 代码在，公开面不展示；不等同于完成 |
| `internal` | 只在生命服务/内部引擎，不直接出用户面 |
| `unverified` | 需要真机验证，不能对外承诺 |
| `not_implemented` | 设计已写，代码尚未落地 |
| `limb` | 依赖外部肢体仓，不在公开 engine |

## 用户能力

| 能力 | 状态 | 用户看到的入口 | 说明 |
|---|---|---|---|
| 生命服务（legacy） | `retired` | 无（桌宠内嵌 core 8899） | 旧 8099/生命服务不再随产品启动；后台由 `core_scheduler` 承担 |
| 身体窗口（legacy 可选） | `optional` | `python launch.py` → `http://127.0.0.1:8888/` | **桌宠不需要 8888**；仅 legacy 诊断，无 Admin UI |
| 公共聊天 M1 / 轻量 ReAct 工作台 | `live` | 右下角对话 → 工作台 | 需配置模型；SQLite 多会话/ReAct/持久审批单源/停止超时/模式权限/事件审计/分页/交接导出/记忆候选确认 |
| 聊天工具/确认 M2 | `live` | 聊天工具卡/确认条/审批接口 | 只读/写工具注册 + 持久审批单源 + 审计（17 读/18 写） |
| 记忆连续性 | `partial` | 对话历史 / 数据根 | 同一数据根持久；跨 IDE 宿主入口未验证 |
| 成长投影 | `partial` | 技能树/上下文增益 | 有投影；自学习完整闭环仍在内部 |
| 自主行动 M3 | `hidden/internal` | 无公开 UI | 设计态；当前不承诺 |
| 分身仓 | `partial` | 能力带 | 公开 engine 无 limb registry 时显示缺测 |
| 安装 payload | `live` | `install.py` | 真实复制、升级保留数据、安装后自检 |
| 宿主支持 | `partial` | 见 README 宿主表 | Qoder 完整（payload + 根 `.qoder` + hook/守卫）；DSH 仅活动 hook；Cursor 仅 payload + T2 |
| 开机自启 | `not_implemented` | 无 | 设计已写；当前 launch 只保证本次运行 |
| 首次模型配置向导 | `not_implemented` | 无 | 当前用 `SIQQIS_MODEL_*` 环境变量 |
| 静态资源压缩/缓存 | `live` | `launch.py` | gzip + max-age；situation 单源拉取 |

## 公开 API 状态

- **2026-12-28 现役**：core 剖面 **47** 条路由（工作台 9 条会话/审批/停止）；历史 v1.0 快照的 29/40 不再作为当前契约。
- 桌宠经 core 8899 消费；`launch.py` 的公开路由白名单仅 legacy 诊断用。
- 未使用的公开路由按 `ready/hidden/ops` 管理，不应被理解为“全部产品能力”。
- `action/request|execute|verify` 存在，但当前公开 UI 不调用，状态为 `hidden`，不是“已完成”。

## 能力声称规则

1. 文档出现“可用”，矩阵必须是 `live` 或有明确 preview 说明。
2. 代码存在但公开面不可达：标 `hidden`，不得写成 ready。
3. 依赖未验证宿主：标 `unverified`，不得承诺 exact API。
4. 缺数据：返回 `null/missing`，不得用 0 或健康值填充。
5. 公开版本不需要全能力；但每个能力必须有状态，不允许静默存在。

## 复跑

```bash
python scripts/audit_release.py
python scripts/verify_engine.py
python scan_purity.py
python -m unittest tests.test_install
```