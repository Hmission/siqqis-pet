# -*- coding: utf-8 -*-
"""巡逻编号注册表 —— 巡逻编号/名称/执行者的唯一分配真源（W5a · 2026-11-25）。

为什么要有这个文件
──────────────────
在它之前，"巡逻几号是谁"有三个互不相认的来源：

  · daemon 的排班调用点（谁真的在跑）；
  · `daemon/patrol_impl/_checks.py` 等各函数 docstring 首行的自称（`PATROL-N: ...`）；
  · `docs/platform/PATROL_TASKS_REF.md` 里的小节（谁被写进了账本）。

2026-11-25 实测三方 29 / 26 / 16，并且：
  · `PATROL-18` 同时被「认知蒸馏草案生成」与「模块知识图谱 SOP 刷新」冒充；
  · `PATROL-33` 同时被 due 包装 `_patrol_memory_mirror_if_due` 与其基底
    `_patrol_memory_mirror` 自称（同一件事的两层，被误判成撞车）；
  · 5 个真在排的函数**连号都没有**（编号体系外的孤儿）。

既有守卫用 `LEDGER_CLASH_BASELINE` / `LEDGER_UNREGISTERED_BASELINE` 两张手写基线
"存量放行"。基线不是判据：它只记住昨天的账，明天新长出来的号照样能混过去。

本模块的做法
────────────
编号在这里**一次性、唯一地分配**（代码即真源，可 review、可 AST 检查）。docstring 首行
的自称降级为"声称"，由 `scripts/governance/patrol_ledger.py` 与本表的对账来验证：

  · 撞车 0：一个号只有一个 owner；同号实现函数必须显式登记在 `impl` 里
    （这比按 `_inner`/`_impl` 后缀猜要诚实：后缀是命名巧合，登记是声明）。
  · 未登记 0：daemon 真排的每个 `_patrol_*` 都必须在这里有号。
  · 状态不许撒谎：`on_demand` / `handover` / `retired` 一律不得再被排班。

刻意不做的事
────────────
不自动把新函数"顺手"编号：`violations()` 与台账只负责把缺口喊红，号由人（或后续的
显式登记波）分配 —— 自动编号正是本审计点名的"把说到当成做到"。

`claim_deferred_*` 字段只用于一种情况：编号已在本表分配，但函数的 `PATROL-N` 首行位于
另一个窗口正在改的文件里，本波按裁定不得编辑。它是**协调记录**，不是免检通行证：
台账仍会扫描该文件的声称；声称在且对得上就算落实，声称缺失才按此字段解释归谁补。

用法
───
    python -c "from scripts.governance.patrol_registry import summary; print(summary())"
"""
from __future__ import annotations

from dataclasses import dataclass

ACTIVE = "active"
ON_DEMAND = "on_demand"
HANDOVER = "handover"
RETIRED = "retired"

STATUSES = (ACTIVE, ON_DEMAND, HANDOVER, RETIRED)

# daemon 主循环默认 30s/cycle（10 cycles ≈ 5 分钟）。周期只用于文档/阈值换算，
# 不是排班真源 —— 排班真源永远是 `king_agent_daemon.py` 的调用点。
SECONDS_PER_CYCLE = 30

# 历史编号占位说明（不许被后人"回收再造"）：5 / 13 / 30 都曾有过语义，
# 复用会让"同号异义"在同一号上重生，因此新号一律从最大号往后取。
#   5  = `_patrol_knowledge_graph_cleanup`（落点从未存在，ADR-0380 W2 撤）
#   13 = `_patrol_main_service_heartbeat`（监视对象已消失的幽灵心跳，ADR-0380 W2 撤）
#   30 = 子仓 tracked 完整性巡逻 → ADR-0377 W2 升格为 `repo_pulse`（并入 PATROL-31）


@dataclass(frozen=True)
class PatrolEntry:
    """一个巡逻编号的登记项。

    字段即元数据契约（ID / 名称 / 执行者 / 说明）：
      · `number`      编号（唯一分配，正整数）
      · `title`       名称/一句话说明（文档投影直接使用，不再手抄）
      · `status`      active / on_demand / handover / retired
      · `owner`       daemon 排班入口函数名（active 必填，也是"执行者"真身）
      · `impl`        与 owner 同号共义的实现函数（基底/内层，显式声明而非后缀猜测）
      · `period_cycles` 排班周期（cycle 数）；trigger 驱动可空
      · `period_note` 周期/偏移/到期语义的补充说明（只解释，不参与判据）
      · `reason`      非 active 的处置理由（必填），或 active 的特殊语义说明
      · `claim_deferred_file` / `claim_deferred_reason`
                      编号已分配、但 `PATROL-N` 首行在他窗脏文件里的协调记录
    """

    number: int
    title: str
    status: str
    owner: str | None = None
    impl: tuple[str, ...] = ()
    period_cycles: int | None = None
    period_note: str = ""
    reason: str = ""
    claim_deferred_file: str = ""
    claim_deferred_reason: str = ""


ENTRIES: tuple[PatrolEntry, ...] = (
    # ───── ACTIVE · daemon 真排 ─────
    PatrolEntry(1, "索引分级保鲜（doc/code/block/chain/node/graph）", ACTIVE,
                owner="_patrol_refresh_indexes", period_cycles=40),
    PatrolEntry(2, "文档治理同步（relates/README）", ACTIVE,
                owner="_patrol_doc_sync", period_cycles=60),
    PatrolEntry(3, "Git 未提交文件监控", ACTIVE,
                owner="_patrol_git_status", period_cycles=120),
    PatrolEntry(4, "完整 git 治理（索引→文档→add→commit→push）", ACTIVE,
                owner="_patrol_git_governance",
                impl=("_patrol_git_governance_inner",),
                period_cycles=120,
                period_note="trigger 驱动（data/governance/triggers/*.json）优先，无 trigger 时 120 cycles"),
    PatrolEntry(6, "链路健康巡检（governance_health_check --quick）", ACTIVE,
                owner="_patrol_chain_health", period_cycles=240),
    PatrolEntry(7, "反馈系统健康巡检", ACTIVE,
                owner="_patrol_feedback_health", period_cycles=40),
    PatrolEntry(8, "事件系统健康巡检", ACTIVE,
                owner="_patrol_event_health", period_cycles=120),
    PatrolEntry(9, "Pipeline 健康巡检", ACTIVE,
                owner="_patrol_pipeline_health", period_cycles=240),
    PatrolEntry(10, "预见性治理巡检", ACTIVE,
                owner="_patrol_predictive_governance", period_cycles=480),
    PatrolEntry(11, "能力账本/技能树扫描", ACTIVE,
                owner="_patrol_skill_tree_scan", period_cycles=240),
    PatrolEntry(12, "九链 + 跨链桥健康分数巡检", ACTIVE,
                owner="_patrol_nine_chain_bridge", period_cycles=120),
    PatrolEntry(14, "模型用量异常检测", ACTIVE,
                owner="_patrol_model_usage_anomaly", period_cycles=120),
    PatrolEntry(15, "git trigger 超龄检测", ACTIVE,
                owner="_patrol_git_trigger_aging", period_cycles=20),
    PatrolEntry(16, "8099 对齐口径健康巡检", ACTIVE,
                owner="_patrol_8099_alignment_health", period_cycles=120),
    PatrolEntry(17, "潜意识启动核预热", ACTIVE,
                owner="_patrol_subconscious_prewarm", period_cycles=4,
                period_note="首轮 cycle 0 立即执行，之后每 4 cycles"),
    PatrolEntry(18, "认知蒸馏草案生成（仅 drafts/，quiet_hours 外低频）", ACTIVE,
                owner="_patrol_cognitive_distill_trigger", period_cycles=1440),
    PatrolEntry(23, "CIP 锁健康度巡检（chain_continuity 根因观测）", ACTIVE,
                owner="_patrol_cip_lock_health", period_cycles=240),
    PatrolEntry(27, "星图双向对齐巡检（含 timeline 快照追加）", ACTIVE,
                owner="_patrol_starmap_bidirectional_alignment", period_cycles=480),
    PatrolEntry(28, "执行引擎健康巡检", ACTIVE,
                owner="_patrol_execution_engine_health", period_cycles=120),
    PatrolEntry(29, "SSE 连接压力巡检", ACTIVE,
                owner="_patrol_sse_connection_pressure", period_cycles=10),
    PatrolEntry(31, "仓注册表/母子仓脉动自检", ACTIVE,
                owner="_patrol_repo_registry_health", period_cycles=720,
                period_note="repo_pulse 母子仓脉动并入本号（原 PATROL-30）"),
    PatrolEntry(32, "知识检索 recall 评测闸门", ACTIVE,
                owner="_patrol_kg_eval", period_cycles=720),
    PatrolEntry(33, "记忆镜像保鲜＋观测（due 语义 · 默认 6h）", ACTIVE,
                owner="_patrol_memory_mirror_if_due",
                impl=("_patrol_memory_mirror",),
                period_cycles=1,
                period_note="每 cycle 查到期；真实周期由持久化 last_attempt 决定（默认 6h）"),
    PatrolEntry(34, "模块知识图谱 SOP 刷新", ACTIVE,
                owner="_patrol_module_knowledge_sop", period_cycles=240,
                reason="原误用 PATROL-18（文档 18 是认知蒸馏）；W5a 改由注册表分配 34"),
    PatrolEntry(35, "session_mind 快照刷新（含 stale 自愈）", ACTIVE,
                owner="_patrol_session_mind_refresh", period_cycles=10),
    PatrolEntry(36, "session_mind 指标聚合", ACTIVE,
                owner="_patrol_session_mind_metrics", period_cycles=120),
    PatrolEntry(37, "调度-审校长跑巡检（system_state 采样）", ACTIVE,
                owner="_patrol_dispatch_review_longrun", period_cycles=4,
                period_note="首轮 cycle 0 立即执行，之后每 4 cycles",
                claim_deferred_file="daemon/dispatch_review_longrun.py",
                claim_deferred_reason="该文件由他窗持有未提交改动；工作区已加 PATROL-37 首行，W5a 不编辑"),
    PatrolEntry(38, "NSSM 域服务端口探活（D24）", ACTIVE,
                owner="_patrol_nssm_service_ports", period_cycles=2,
                period_note="文档旧称「PATROL-0（NSSM 端口探活）」指本函数；正式编号序列从 1 起，0 不入册",
                claim_deferred_file="daemon/health.py",
                claim_deferred_reason="该文件由他窗持有未提交改动；工作区已加 PATROL-38 首行，W5a 不编辑"),
    PatrolEntry(39, "异盘冷备份（<灾备位> · 2h 轮询/日备）", ACTIVE,
                owner="_patrol_offsite_backup", period_cycles=240,
                period_note="2h 轮询 + manifest 20h 阈值 → 实际日备一次；日志沿用 [PATROL-BACKUP] 标签"),

    # ───── 历史占用 · 不得回收复用 ─────
    PatrolEntry(5, "知识图谱清理（落点从未存在）", RETIRED,
                reason="ADR-0380 W2 撤：`_patrol_knowledge_graph_cleanup` 的落点从未被创建，"
                       "属「把说到当成做到」；编号保留占位，不许复用"),
    PatrolEntry(13, "主服务心跳（监视对象已消失）", RETIRED,
                reason="ADR-0380 W2 撤：`_patrol_main_service_heartbeat` 监视的对象已下线，"
                       "跳过分支只在 debug 级可见（DECLARATION_IMPL_RUNTIME_AUDIT §(f)）；编号保留占位"),
    PatrolEntry(30, "子仓 tracked 完整性巡逻", RETIRED,
                reason="ADR-0377 W2 升格为 `repo_pulse` 并挂到 PATROL-31；旧号保留占位，"
                       "`patrol_30_subrepo_integrity.jsonl` 键名沿用不改（公开契约）"),

    # ───── 已随业务分域移交（ADR-0380 W2）· 文档保留移交小节 ─────
    PatrolEntry(19, "创编五闸仪表盘刷新", HANDOVER,
                reason="ADR-0380 W2 随业务分域移交 onetake-mvp"),
    PatrolEntry(20, "创编业务链断链巡检（CR-01~07）", HANDOVER,
                reason="ADR-0380 W2 随业务分域移交 onetake-mvp"),
    PatrolEntry(21, "创编四入口装填契约 smoke", HANDOVER,
                reason="ADR-0380 W2 随业务分域移交 onetake-mvp"),
    PatrolEntry(22, "弃用路由流量巡检", HANDOVER,
                reason="ADR-0380 W2 随业务分域移交 onetake-mvp"),
    PatrolEntry(24, "剪辑工作台三入口夜巡", HANDOVER,
                reason="ADR-0380 W2 随业务分域移交 onetake-mvp"),
    PatrolEntry(25, "剪辑工作台三入口 live 烟测", HANDOVER,
                reason="ADR-0380 W2 随业务分域移交 onetake-mvp"),

    # ───── 按需工具（非周期排班）─────
    PatrolEntry(26, "代码自省（CAD-FL）告警自治器", ON_DEMAND,
                reason="按需工具：scripts/agent/code_facts_healer.py（含 CLI --task 入口），"
                       "daemon 不排周期（ADR-0007.1 §J）"),
)


def by_number() -> dict[int, PatrolEntry]:
    """编号 → 登记项（只读副本，调用方改不到真源）。"""
    return {e.number: e for e in ENTRIES}


def function_numbers() -> dict[str, int]:
    """函数名 → 编号（owner + impl 全量）。"""
    out: dict[str, int] = {}
    for e in ENTRIES:
        if e.owner:
            out[e.owner] = e.number
        for fn in e.impl:
            out[fn] = e.number
    return out


def active_numbers() -> set[int]:
    return {e.number for e in ENTRIES if e.status == ACTIVE}


def active_entries() -> tuple[PatrolEntry, ...]:
    return tuple(e for e in ENTRIES if e.status == ACTIVE)


def claim_deferreds() -> dict[str, PatrolEntry]:
    """函数名 → 登记项：编号已分配、但首行声称在他窗文件里的协调记录。"""
    return {
        e.owner: e for e in ENTRIES
        if e.owner and e.claim_deferred_file
    }


def period_hours(entry: PatrolEntry) -> float | None:
    """排班周期换算成小时（trigger 驱动 / 无周期 → None）。"""
    if entry.period_cycles is None:
        return None
    return round(entry.period_cycles * SECONDS_PER_CYCLE / 3600.0, 4)


def summary() -> dict[str, int]:
    counts = {s: 0 for s in STATUSES}
    for e in ENTRIES:
        counts[e.status] = counts.get(e.status, 0) + 1
    counts["_total"] = len(ENTRIES)
    return counts


def violations(entries: tuple[PatrolEntry, ...] = ENTRIES) -> list[str]:
    """注册表自洽性检查 —— 返回**事实违规清单**，不做任何自动修复。

    `entries` 可注入，供测试用临时数据证明"重复编号/重复 owner/状态撒谎"确实会被
    抓住；生产调用永远传默认真源，避免"判据只在测试里跑"。
    """
    out: list[str] = []
    seen_numbers: dict[int, str] = {}
    seen_functions: dict[str, int] = {}

    for e in entries:
        if not isinstance(e.number, int) or isinstance(e.number, bool) or e.number < 1:
            out.append(f"PATROL-{e.number}: 编号必须为正整数")
        if e.number in seen_numbers:
            out.append(f"PATROL-{e.number}: 编号重复分配（{seen_numbers[e.number]} / {e.title}）")
        seen_numbers.setdefault(e.number, e.title)

        if e.status not in STATUSES:
            out.append(f"PATROL-{e.number}: 非法状态 {e.status!r}（允许 {STATUSES}）")
        if not e.title.strip():
            out.append(f"PATROL-{e.number}: 缺标题（账本不许留空名）")

        if e.status == ACTIVE:
            if not e.owner:
                out.append(f"PATROL-{e.number}: active 必须登记 owner（排班入口函数）")
            elif not e.owner.startswith("_patrol_"):
                out.append(f"PATROL-{e.number}: owner={e.owner} 不是 `_patrol_*` 排班函数")
        else:
            if not e.reason.strip():
                out.append(f"PATROL-{e.number}: status={e.status} 必须给理由（不许无声消失）")
            if e.owner:
                out.append(f"PATROL-{e.number}: 非 active 不得登记 owner（状态自相矛盾）")
            if e.impl:
                out.append(f"PATROL-{e.number}: 非 active 不得登记 impl（实现函数只服务 active 排班）")
            if e.period_cycles is not None:
                out.append(f"PATROL-{e.number}: 非 active 却登记了排班周期（状态自相矛盾）")

        if bool(e.claim_deferred_file) != bool(e.claim_deferred_reason):
            out.append(
                f"PATROL-{e.number}: claim_deferred_file / claim_deferred_reason 必须成对出现"
            )

        for fn in (([e.owner] if e.owner else []) + list(e.impl)):
            if not fn.startswith("_patrol_"):
                out.append(f"PATROL-{e.number}: 函数名 {fn} 不在 `_patrol_*` 命名域内")
            if fn in seen_functions:
                out.append(
                    f"PATROL-{e.number}: 函数 {fn} 同时挂在 PATROL-{seen_functions[fn]}"
                    "（一个函数只能服务一个编号）"
                )
            seen_functions.setdefault(fn, e.number)
            if e.owner and fn == e.owner and fn in e.impl:
                out.append(f"PATROL-{e.number}: owner 不得同时列为自己的 impl")

    return out


__all__ = [
    "ACTIVE",
    "ON_DEMAND",
    "HANDOVER",
    "RETIRED",
    "STATUSES",
    "SECONDS_PER_CYCLE",
    "PatrolEntry",
    "ENTRIES",
    "by_number",
    "function_numbers",
    "active_numbers",
    "active_entries",
    "claim_deferreds",
    "period_hours",
    "summary",
    "violations",
]