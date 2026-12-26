"""Writer Liveness Registry · SSOT for writer_kind taxonomy.

从 ORDER-OBSERVABILITY-WRITER-003（2026-04-22 后夜 kal-hei-xiong-jing）开始：
把"`EVENT_DRIVEN_STALE_LOGS` 硬编码 set"升级为"writer_kind 类型系统"。

ORDER-OBSERVABILITY-WRITER-004（同日 后夜 kal-zhuo-mu-niao）扩展：
把"静态 kind 契约"升级为"静态契约 + 动态 probe"双维度。
- 新纳管 HEARTBEAT 实例（guardian_loop.heartbeat/breathing）
- Registry 加 process_hints 字段 · 供 writer_liveness_probe 按进程 cmdline 匹配
- stale 告警此后携带 probe_status · alive/dead/unknown/n-a 四态

治理动机
────────
上游观测链的告警质量取决于"对 writer 行为模型的正确假设"。
历史上 `check_log_health` 仅有二元状态（白名单 / 非白名单），导致：

- 事件驱动写手无事件时误报"stale"（ORDER-OBSERVABILITY-WRITER-002 根因）
- 周期写手漏读一轮就假警，可用性压不下来
- 真心跳写手真死时反应迟钝（24h 阈值太宽）

本文件提供语义化分类，让 stale 判定从"是否在白名单"进化为"按 writer kind 给不同阈值"。

分类法（WriterKind）
────────────────────
- EVENT_DRIVEN     : 仅在业务事件触发时写 · 无事件 = 健康静默 · 永不 stale 告警
- ON_DEMAND        : 仅用户手动触发时写 · 同上 · 永不 stale 告警
- PERIODIC         : 周期写（需 period_hours）· stale 阈值 = period_hours × 3 倍漏读容忍
- HEARTBEAT        : 真心跳（需 period_hours）· stale 阈值 = period_hours × 2（秒级告警）
- CONTINUOUS       : 持续写（默认阈值 · 如 24h）· 未注册文件走此默认

判定接口
────────
- get_writer_kind(rel_path) -> WriterKind | None
- get_stale_threshold_hours(rel_path, default_hours) -> float | None
    返回 None 表示"豁免"（event_driven / on_demand）
    返回数值表示该写手专属 stale 判定阈值
- get_process_hints(rel_path) -> list[str]   # ORDER-004 · probe 上游匹配词
- is_event_driven_silent(rel_path) -> bool   # 向后兼容助手

依赖链
──────
- 上游消费者: scripts/governance/governance_health_check.py::check_log_health
- 主动探活:   scripts/governance/writer_liveness_probe.py (ORDER-004)
- 测试: tests/test_smoke_governance.py（共享产物落盘纪律见 TestSharedArtifactSinkDiscipline）
- SOP: docs/sop/SYSTEM_SELF_HEAL_SOP.md §走过记录 G.4 · G.5

账目纠正（ADR-0380 W4 · 2026-09-09 实测）
────────────────────────────────────────
本节原先还声明两条，经文件系统 + git 全历史双向核验后**已删除**，原因记在这里防止
被人"照旧文档补回来"：

- `tests/platform/test_governance_log_health.py` / `test_writer_liveness.py` /
  `test_writer_liveness_probe.py`：文件系统无、`git log --all` 0 commits、且 `tests/`
  **不在** gitignore 覆盖区 → 判定为"母仓从未存在"。SOP §G.4/G.5（2026-04-22）写的
  "44/44 全绿"因此是**不可复核的历史断言**，不作为今天的活性证据。
- `data/_governance/WRITER_LIVENESS_REGISTRY_SSOT.md`：被 .gitignore 的 `data/` 覆盖 →
  属"无法回溯"，既不能判它存在，也不能判它从未存在（本文 §11 盲区条款）。
"""
from __future__ import annotations

from enum import Enum
from typing import Dict, List, Optional


class WriterKind(str, Enum):
    """写手行为模型 · 决定 stale 判定阈值策略。"""

    EVENT_DRIVEN = "event_driven"
    ON_DEMAND = "on_demand"
    PERIODIC = "periodic"
    HEARTBEAT = "heartbeat"
    CONTINUOUS = "continuous"


# ─────────────────────────────────────────────────────────────
# Registry · {rel_path: {kind, period_hours?, process_hints?, note}}
#
# period_hours    : 对 PERIODIC / HEARTBEAT 必填
# process_hints   : list[str] · 上游 owner 进程 cmdline 匹配词（子串任一命中即 alive）
#                   对 PERIODIC / HEARTBEAT / CONTINUOUS 建议填
#                   对 EVENT_DRIVEN / ON_DEMAND 可省（probe 返回 "n/a"）
# note            : 3-4 行摘要 · 为未来 agent 提供分诊直觉。
# ─────────────────────────────────────────────────────────────
WRITER_REGISTRY: Dict[str, Dict[str, object]] = {
    # ───── EVENT_DRIVEN · 无事件 = 健康静默（条数以 registry_summary() 为准，别在此写死）─────
    "data/king_evolution/lineage.jsonl": {
        "kind": WriterKind.EVENT_DRIVEN,
        "note": "agent 提出/接受/拒绝 lineage 行动时写 · 无演化活动 = 健康",
    },
    "data/governance/8099_change_events.jsonl": {
        "kind": WriterKind.EVENT_DRIVEN,
        "note": "8099 服务配置变更时写 · 无变更 = 健康",
    },
    "data/governance/log_alerts.jsonl": {
        "kind": WriterKind.EVENT_DRIVEN,
        "note": "告警累积流 · 无新告警 = 系统健康（pitfall EXP-GOV-008）",
    },
    "logs/runtime_gate.jsonl": {
        "kind": WriterKind.EVENT_DRIVEN,
        "note": "gate 审计流 · 无 gate 触发 = 健康",
    },
    "logs/subprocess_popup_tracker.jsonl": {
        "kind": WriterKind.EVENT_DRIVEN,
        "note": "子进程弹窗追踪 · 无弹窗 = 健康",
    },
    "logs/execution_stability_packets.jsonl": {
        "kind": WriterKind.EVENT_DRIVEN,
        "note": "执行稳定性包 · 无执行事件 = 健康",
    },
    "logs/anchor_borrow_audit.jsonl": {
        "kind": WriterKind.EVENT_DRIVEN,
        "note": "跨窗口缺本窗锚时由 gate guard 写入 · 无借锚事件 = 健康",
    },
    "logs/mind_bootstrap_identity_gap.jsonl": {
        "kind": WriterKind.EVENT_DRIVEN,
        "note": "心智门禁无法识别窗口身份时写入 · 无身份缺口 = 健康",
    },
    "logs/funnel_enforce.jsonl": {
        "kind": WriterKind.EVENT_DRIVEN,
        "note": "漏斗守卫观测流 · 仅 Skill/Task/SearchCodebase 被调用时写 · 无此三类调用 = 健康静默；"
                "供 funnel_calibration 按 funnel 自身口径（search_codebase）攒分布，禁与 search-depth-guard 口径互推",
    },
    "logs/manju_build_audit.jsonl": {
        "kind": WriterKind.ON_DEMAND,
        "note": "曼殊构建命令执行时写入 · 未运行构建不应判陈旧",
    },
    "data/king_evolution/agent_routing_log.jsonl": {
        "kind": WriterKind.EVENT_DRIVEN,
        "note": "agent_router_state.py route/return 触发 · 会话不穿 gate 时天然静默",
    },
    "logs/audit_agents.jsonl": {
        "kind": WriterKind.EVENT_DRIVEN,
        "note": "api/audit_agents.py · director/qc 被调用触发 · 无调用 = 健康",
    },
    "logs/governance/phantom_write_alerts.jsonl": {
        "kind": WriterKind.EVENT_DRIVEN,
        "note": "blind_spot_probe + write-readback-verify · C9b/C9c race 触发 · 无 race = 健康",
    },
    "logs/editing_preview_boundary_events.jsonl": {
        "kind": WriterKind.EVENT_DRIVEN,
        "note": "剪辑台预览边界事件 · 用户进入对应预览流才写 · 无预览事件 = 健康静默",
    },
    "data/governance/execution_persist_failures/20260426.jsonl": {
        "kind": WriterKind.EVENT_DRIVEN,
        "note": "执行持久化失败审计历史 · 仅失败发生时写 · 无新增失败 = 健康静默",
    },
    "logs/browser_mcp_lease_guard.jsonl": {
        "kind": WriterKind.EVENT_DRIVEN,
        "note": (
            "Cursor preToolUse hook · .cursor/hooks/browser-mcp-lease-guard.py · "
            "仅在 mcp_chrome-devtools-session-* 工具被调用时写入 · "
            "无浏览器调试会话时长期静默属正常态（H4 SSOT fix · 2026-05-11）"
        ),
    },
    "data/governance/personhood_scores.jsonl": {
        "kind": WriterKind.EVENT_DRIVEN,
        "note": "人格情商横评旧档（无版本号原型）· 2026-09-19 收口：v12 为现役榜真源，v0/v11 冻结保存 · 冻结档无写入=正常",
    },
    "data/governance/personhood_scores_v11.jsonl": {
        "kind": WriterKind.EVENT_DRIVEN,
        "note": "人格情商横评 v11 档 · 2026-09-19 收口：已被 v12 取代并冻结 · 无写入=正常（去假 stale）",
    },
    "logs/gt_selfdesc_hint.jsonl": {
        "kind": WriterKind.EVENT_DRIVEN,
        "note": "Qoder hook · .qoder/hooks/gt-selfdesc-guard.py · 自描述提示事件时写 · 无提示事件=健康静默（W34 登记去假 stale）",
    },
    "logs/mind_bootstrap_readonly_pass.jsonl": {
        "kind": WriterKind.EVENT_DRIVEN,
        "note": "Qoder hook · .qoder/hooks/mind-bootstrap-guard.py · 只读豁免放行事件时写（ADR-0383）· 无豁免事件=健康静默（W34 登记去假 stale）",
    },
    "logs/host_payload_probe.jsonl": {
        "kind": WriterKind.EVENT_DRIVEN,
        "note": "scripts/agent/host_payload_probe.py · 宿主载荷事件时写 · 无载荷事件长期静默属正常（W34 登记去假 stale）",
    },
    "logs/ide_takeover_backups/codex_hook_payload_evidence_20260919.jsonl": {
        "kind": WriterKind.EVENT_DRIVEN,
        "note": "IDE 接管取证备份（2026-09-19 建档）· 一次性留档 · 建档后无写入=正常（W34 登记去假 stale）",
    },
    "logs/session_mind_events.jsonl": {
        "kind": WriterKind.EVENT_DRIVEN,
        "note": (
            "session_mind 审计事件流 · 写者三处：scripts/agent/session_mind_events.py::log_event"
            "（write/query 事件）· .cursor|.qoder/hooks/gate-guard.py（首 turn 播报）· "
            "session_mind_query 下钻 · 无事件=健康静默（W5c 登记去假 stale）"
        ),
    },
    # ───── ON_DEMAND · 用户手动触发才写 ─────
    "data/governance/code_facts_critique_history.jsonl": {
        "kind": WriterKind.ON_DEMAND,
        "note": "code_facts_healer 批判历史 · Q.15 西塞罗等手动系列触发",
    },
    "data/governance/code_facts_healer.jsonl": {
        "kind": WriterKind.ON_DEMAND,
        "note": "code_facts 自愈主日志 · 用户触发 heal 才写 · 无请求 = 静默（G.3 尾巴）",
    },
    "data/governance/context_cost_report/history.jsonl": {
        "kind": WriterKind.ON_DEMAND,
        "note": "上下文成本报告历史 · 开工/闭环/手动诊断触发 · 无诊断请求 = 健康静默",
    },
    "logs/wenpu_feedback.jsonl": {
        "kind": WriterKind.ON_DEMAND,
        "note": "问谱（洋葱KG检索）反馈流 · 仅在 wenpu 查询触发时写 · 无查询 = 健康静默（2026-09-19 收口）",
    },
    "data/governance/personhood_scores_v12.jsonl": {
        "kind": WriterKind.ON_DEMAND,
        "note": "人格情商横评 v12 现役榜真源 · 仅 personhood_cross_eval harness 手动跑时写 · 无跑=静默（2026-09-19 收口）",
    },
    # ───── PERIODIC（2 条 · 含条件降级）· 周期 * 3 倍容忍 ─────
    "data/king_evolution/triage_log.jsonl": {
        "kind": WriterKind.PERIODIC,
        "period_hours": 2.0,
        "process_hints": ["evolution_triage", "daemon/evolution_triage.py"],
        "note": "daemon/evolution_triage.py 每 2h · 依赖 DATABASE_URL；PG 缺失时 rules 路径降级 skipped · daemon 生死由 guardian 监控域",
    },
    "data/governance/starmap_timeline.jsonl": {
        "kind": WriterKind.PERIODIC,
        # 排班真源＝king_agent_daemon 的 PATROL-27 调用点（cycle % 480 == 360），
        # 480 cycles × 30s = 4h；周期值须与 scripts/governance/patrol_registry.py 的
        # PATROL-27 period_cycles 一致（test_log_timeline_hygiene_w5c 对账，禁各写一份）。
        "period_hours": 4.0,
        "process_hints": ["king_agent_daemon", "daemon/patrol_impl"],
        "note": (
            "PATROL-27 星图双向对齐 → check_starmap_bidirectional_alignment._append_timeline_snapshot "
            "→ starmap_query snapshot 追加 · 阈值 12h（3× 漏读容忍）。"
            "2026-11-25 W5c：此前**未登记** → 阈值回落默认 24h 且 writer_kind=None，"
            "而真实写链断在 argparse（--event snapshot 不在 choices），冻结 39h 无人判活"
        ),
    },
    # ───── HEARTBEAT · period × 2（秒级严响）· ORDER-004 纳管 ─────
    "data/guardian/heartbeat.jsonl": {
        "kind": WriterKind.HEARTBEAT,
        # normal 180s · low_power 1800s；阈值取 low_power 上限兜底 → 0.5h × 2 = 1.0h
        "period_hours": 0.5,
        "process_hints": ["guardian_loop", "guardian_loop.py", "scripts/guardian"],
        "note": "scripts/guardian/guardian_loop.py::_step_heartbeat · 每 tick 追加 · guardian 生死核心信号",
    },
    "data/guardian/breathing.jsonl": {
        "kind": WriterKind.HEARTBEAT,
        "period_hours": 0.5,
        "process_hints": ["guardian_loop", "guardian_loop.py", "scripts/guardian"],
        "note": "guardian_loop::_step_breathing · 聚合最近 30 次心跳写一次 · 与 heartbeat 同节律",
    },
}


# ─────────────────────────────────────────────────────────────
# SHARED_ARTIFACT_SINKS · 「这个产物有几个写者、它们共不共一把锁」
#
# 与 WRITER_REGISTRY 的分工（刻意分开，别合并）：
#   WRITER_REGISTRY      : rel_path → 写手**行为模型**（喂 stale 阈值）
#   SHARED_ARTIFACT_SINKS: rel_path → 写手**清单 + 锁纪律**（喂落盘出口守卫）
#   合成一个字典会顺手改掉 stale 告警语义（未注册→CONTINUOUS 默认），凭空给大王
#   收件箱加一条噪声规则 —— 那是要的结果的反面。
#
# 字段：
#   basename         : 产物文件名（守卫按它做跨文件别名不动点，字面搜文件名会漏）
#   writers          : 已登记的 "文件::函数" 全清单（少一个 = 观测面断链）
#   lock             : 共用的锁文件命名口径（<产物文件>.lock）
#   lock_holders     : {"file::func": "<持有锁的外层上下文>"} —— 锁不在函数体内、
#                      而由调用方持有的设计（outbox_body 的 _outbox_mutex 纪律），
#                      必须显式声明，否则会被误判成"未共锁"。
#   unlocked_baseline: 已知未收编写者（只锁增量用；收编一条划掉一条）
#
# 登记前提（ADR-0380 W4c 实测得出，不是偏好）：
#   1. **写者必须是被量出来的**，不是被猜出来的 —— 口径在
#      `_checks._scan_shared_artifact_sinks`，本清单只存声明，判据负责双向对账；
#   2. **一个 basename 只能有一条登记**。判据按文件名收写者（路径是运行时拼出来的，
#      没法静态比字符串），同名异目录产物同时登记会互相污染；奴家试过，
#      `STATE_FILE` 一个名字就在 decoy 状态文件与 system_state.json 之间点出过假写者；
#   3. **键写「确证的落点」，不写「计划里说的那个路径」**。例：system_state.json 曾按
#      计划文本拟登 `data/king_evolution/…`，逐个查赋值证据后坐实全部写者都指
#      `data/agent_inbox/…` —— 照计划登记就是亲手写一条假账。
# ─────────────────────────────────────────────────────────────
SHARED_ARTIFACT_SINKS: Dict[str, Dict[str, object]] = {
    # 键写热根口径（W1 · 2026-11-25）：权威落点由 `utils.storage_roots.get_king_evolution_root()`
    # 解析到 `_hot_data/data/king_evolution/`。仓库冷根 `data/king_evolution/outbox_to_user.json`
    # **不是 seed**：实测仍有 209 条真实告警 / 26 未读，是旧双写留下的 legacy 快照面（非权威、
    # 内容未核验；禁自动合并、禁按 seed 删除）。按字面冷根路径登记等于给台账写假账。
    "_hot_data/data/king_evolution/outbox_to_user.json": {
        "basename": "outbox_to_user.json",
        "writers": [
            "siqqis_core/src/siqqis_core/services/siqqis/outbox_body.py::_save_locked",
            "scripts/agent/agent_inbox_utils.py::_ko_direct_write",
            "daemon/governance.py::_flush_outbox_digest_if_due",
        ],
        "lock": "outbox_to_user.json.lock",
        "lock_holders": {
            "siqqis_core/src/siqqis_core/services/siqqis/outbox_body.py::_save_locked":
                "_outbox_mutex",
        },
        # daemon/governance.py 的写者位被另一条线（ADR-0297 分域）占着，母仓当前不可
        # 叠改（P7 血证）→ 先进基线，文件干净后按同口径收编并**从本清单删除**。
        "unlocked_baseline": [
            "daemon/governance.py::_flush_outbox_digest_if_due",
        ],
        "note": (
            "大王收件箱出口 · 单一权威落点 = 热根（get_king_evolution_root() → "
            "_hot_data/data/king_evolution/）。冷根同名文件是旧双写留下的 legacy 快照面"
            "（实测 209 条/26 未读，非 seed、非权威、内容未核验），禁自动合并、禁直接删除。"
            "3 写者共用一把跨进程锁（口径出自 outbox_body._outbox_mutex："
            "file_mutex(<file>.name + '.lock', timeout=15.0)）。"
            "ADR-0380 W4 实测：只堵其中一个写者 = 没堵（W1b 当时只堵了 outbox_body）。"
            "2026-09-19 W1：guardian 直写（_write_outbox）删除，改单通道 pending→drain——"
            "旧双通道同条告警必成对重复。"
            "2026-11-25 W1：agent_inbox_utils._ko_direct_write 删除 get_data_root()/king_evolution "
            "第二落点（同条告警两本账：热根 3015 / 冷根 209），本键随之由字面冷根路径改为热根口径。"
        ),
    },
    # ───── 以下三条由 ADR-0380 W4c 量数登记 · 全部未共锁（挂账待收编）─────
    "data/governance/latest_check.json": {
        "basename": "latest_check.json",
        "writers": [
            "database/bridges/governance_bridge.py::save_check",
            "scripts/governance/verify_governance_single_source.py::_run_experiment",
        ],
        "lock": "latest_check.json.lock",
        "unlocked_baseline": [
            "database/bridges/governance_bridge.py::save_check",
            "scripts/governance/verify_governance_single_source.py::_run_experiment",
        ],
        "note": (
            "全检结果快照 · 治理分的落地面。写者走 atomic_write_json（单次调用内原子）"
            "但**不共用跨写者锁** → RMW 仍可在两个写者之间互盖。"
            "§0 P5 的「19 个 writer_id」是运行时归因轴，与本清单的文件级写点轴不是一回事。"
        ),
    },
    "data/doc_index.json": {
        "basename": "doc_index.json",
        "writers": [
            "scripts/search/build_all_indexes_impl/_body.py::main",
        ],
        "lock": "doc_index.json.lock",
        "note": (
            "文档索引唯一落盘口（经同文件包装器 `_write_json` → `_tmp.rename(path)` 原子替换）。"
            "登记它的理由不是「有几个写者」，而是「只有一个」这个事实本身从未被任何观测面"
            "记录过 —— 而它是 2026-09-09 全 NUL 损坏事故的主角（§10A.9）。"
        ),
    },
    "data/agent_inbox/system_state.json": {
        "basename": "system_state.json",
        "writers": [
            "database/bridges/agent_bridge.py::save_system_state",
            "scripts/agent/agent_inbox_utils.py::_dual_write_system_state",
            "scripts/agent/agent_router_state.py::update_system_state",
            "scripts/governance/longrun_chain_cleanup.py::_clear_longrun_block",
            "scripts/governance/post_commit_refresh_uncommitted.py::_atomic_write_state",
            "scripts/governance/verify_governance_single_source.py::_run_experiment",
        ],
        "lock": "system_state.json.lock",
        "unlocked_baseline": [
            "database/bridges/agent_bridge.py::save_system_state",
            "scripts/agent/agent_inbox_utils.py::_dual_write_system_state",
            "scripts/agent/agent_router_state.py::update_system_state",
            "scripts/governance/longrun_chain_cleanup.py::_clear_longrun_block",
            "scripts/governance/post_commit_refresh_uncommitted.py::_atomic_write_state",
            "scripts/governance/verify_governance_single_source.py::_run_experiment",
        ],
        "note": (
            "结构化记忆/现状快照 · 6 个文件级写者全未共锁。另有本地 vs NAS 双根分叉"
            "（读侧已靠 resolve_newest_system_state_path 择新，已有 check_state_file_split 管）"
            "→ 本条只声明「本地键」，不把 NAS 分叉重复记账。"
        ),
    },
}


def get_writer_kind(rel_path: str) -> Optional[WriterKind]:
    """查 rel_path 对应的 WriterKind · 未注册返回 None（调用方按 CONTINUOUS 默认处理）。"""
    entry = WRITER_REGISTRY.get(rel_path)
    if not entry:
        return None
    kind = entry.get("kind")
    return kind if isinstance(kind, WriterKind) else None


def get_stale_threshold_hours(
    rel_path: str,
    default_hours: float,
) -> Optional[float]:
    """返回该 writer 的 stale 判定阈值（小时）。

    - None           : 豁免 stale 告警（event_driven / on_demand）
    - float          : 该 writer 专属阈值（periodic × 3 · heartbeat × 2 · continuous 用 default）

    调用方应：
        threshold = get_stale_threshold_hours(rel, default_stale_hours)
        if threshold is None:
            skip  # 豁免
        elif hours_since > threshold:
            emit stale alert with writer_kind
    """
    entry = WRITER_REGISTRY.get(rel_path)
    if not entry:
        return float(default_hours)  # 未注册 → continuous 默认

    kind = entry.get("kind")
    if kind in (WriterKind.EVENT_DRIVEN, WriterKind.ON_DEMAND):
        return None  # 豁免

    if kind == WriterKind.PERIODIC:
        period = float(entry.get("period_hours", 1.0))
        return period * 3.0  # 3 倍漏读容忍

    if kind == WriterKind.HEARTBEAT:
        period = float(entry.get("period_hours", 1.0 / 60.0))
        return period * 2.0  # 2 倍严格响应

    return float(default_hours)  # CONTINUOUS 或其他


def get_process_hints(rel_path: str) -> List[str]:
    """查 rel_path 对应的 owner 进程 cmdline 匹配词列表（ORDER-004 probe 用）。

    - 空列表 = 该 writer 未声明 owner 进程（event_driven / on_demand 常态 · probe → "n/a"）
    - 非空 = 传给 psutil · 任一子串命中进程 cmdline 即 alive
    """
    entry = WRITER_REGISTRY.get(rel_path)
    if not entry:
        return []
    hints = entry.get("process_hints")
    if isinstance(hints, list):
        return [str(h) for h in hints]
    return []


def is_event_driven_silent(rel_path: str) -> bool:
    """向后兼容助手 · 等价于"该 writer 在旧 EVENT_DRIVEN_STALE_LOGS set 中"的语义。

    语义：属于 EVENT_DRIVEN 或 ON_DEMAND（无事件 = 天然静默）。
    """
    kind = get_writer_kind(rel_path)
    return kind in (WriterKind.EVENT_DRIVEN, WriterKind.ON_DEMAND)


def get_event_driven_paths() -> frozenset[str]:
    """派生向后兼容的 frozenset（替代历史上硬编码的 EVENT_DRIVEN_STALE_LOGS）。"""
    return frozenset(
        path
        for path, entry in WRITER_REGISTRY.items()
        if entry.get("kind") in (WriterKind.EVENT_DRIVEN, WriterKind.ON_DEMAND)
    )


def registry_summary() -> Dict[str, int]:
    """分类计数摘要 · 诊断/展示用。"""
    counts: Dict[str, int] = {k.value: 0 for k in WriterKind}
    for entry in WRITER_REGISTRY.values():
        kind = entry.get("kind")
        if isinstance(kind, WriterKind):
            counts[kind.value] += 1
    counts["_total_registered"] = len(WRITER_REGISTRY)
    return counts


__all__ = [
    "WriterKind",
    "WRITER_REGISTRY",
    "get_writer_kind",
    "get_stale_threshold_hours",
    "get_process_hints",
    "is_event_driven_silent",
    "get_event_driven_paths",
    "registry_summary",
]


# ═════════════════════════════════════════════════════════════
# SIQQIS_CORE Capability Manifest · 星图投影锚点（ORDER-004 本域图谱）
# ─────────────────────────────────────────────────────────────
# 本模块是 writer-liveness 双维度系统的"静态契约"层：
# 回答"该 writer 该被怎么算作 stale"（行为模型 SSOT）。
# 与 scripts/governance/writer_liveness_probe.py（动态证据）
# 一起，被 governance_health_check + settings_siqqis_vitals
# 联合消费；投影到硅炁 writer_liveness_monitor 面板。
# ═════════════════════════════════════════════════════════════
__siqqis_core_manifest__ = {
    "dimension": "self_programming",
    "capabilities": [
        {
            "id": "governance_writer_liveness_registry",
            "type": "module",
            "tier": "core",
            "health_probe": {
                "method": "file_exists",
                "target": "utils/writer_liveness.py",
            },
            "upstream": [
                "data/_governance/WRITER_LIVENESS_REGISTRY_SSOT.md",
            ],
            "downstream": [
                "scripts/governance/writer_liveness_probe.py",
                "scripts/governance/governance_health_check.py",
                "api/settings_siqqis_vitals.py",
            ],
            "observability_surface": {
                "siqqis_panel": "writer_liveness_monitor",
                "api_endpoint": None,
                "rationale_if_none": None,
            },
            "upstream_doc": "docs/platform/SIQQIS_SELF_STARMAP.md",
            "sop_ref": "docs/sop/SYSTEM_SELF_HEAL_SOP.md#g5",
            "adr_trace": "ORDER-OBSERVABILITY-WRITER-003 + ORDER-OBSERVABILITY-WRITER-004",
            "notes": "静态契约层 · WRITER_REGISTRY 14 条 · writer_kind 5 类 · process_hints 行为模型 SSOT",
        }
    ],
}
