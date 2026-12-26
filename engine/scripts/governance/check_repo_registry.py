#!/usr/bin/env python3
"""连仓注册表自检（ADR-0377 W1）：这张表是否配得上"唯一真源"。

设计分寸（刻意）：
  - 不作为新检查项进 governance_health_check 的 52 项 → 不在改架构的同时悄悄挪动分数基线；
    是否入全检由大王单独定。本脚本以 CLI + 单测断言两种形态在岗。
  - 只报不修：dead copy / 未登记仓 / 二级引擎母 一律只出声，绝不代改子仓（ADR-0297 §2.5 红线）。
  - 不兜底：注册表缺失/损坏 → exit 2 并报错，绝不返回空清单继续跑（v1 的"降级返回空清单"是假在岗温床）。

用法：
  python scripts/governance/check_repo_registry.py            # 人读
  python scripts/governance/check_repo_registry.py --json     # 机读
  python scripts/governance/check_repo_registry.py --write    # 落 data/governance/repo_registry_health.json
退出码：0=ok；1=存在 fail 级问题；2=注册表缺失或损坏

谁在跑本自检（ADR-0377 W8-E 起）：daemon PATROL-31 每 6h 一次自更新产物 + 收件箱出声；
人跑 CLI 只是补查。节拍声明在注册表 `patrol.registry_check_phase`，且本脚本会反解 daemon
调用点验证它真的接上了 —— 不再允许「写了个自检但没人调度」回到无声状态。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path

BASE = Path(__file__).resolve().parents[2]
REGISTRY = BASE / "config" / "repo_registry.json"
DAEMON = BASE / "king_agent_daemon.py"
OUT_ARTIFACT = BASE / "data" / "governance" / "repo_registry_health.json"
# 正向面流水：每轮一行（含 ok）。本文件是这两个产物的唯一户主 —— daemon 巡逻不另定一份路径，
# 否则两边各写一个文件、查时又要拼两个名字（ADR-0377 §11 D20：守卫与路径都只应住一个地方）。
HISTORY_ARTIFACT = BASE / "data" / "governance" / "repo_registry_health_history.jsonl"

VALID_ROLES = {"mother", "limb"}
VALID_TIERS = {"full", "light", "passive"}
# ADR-0403 v3：仓型 × 生命周期，与 role/tier 四者正交，各管一件事
VALID_KINDS = {"mother", "agent_independent", "agent_light", "resource", "artifact"}
VALID_LIFECYCLES = {"active", "paused", "archived"}
# 旧字段禁返场：双轨必然漂移（ADR-0403 备选 C 已驳回）
FORBIDDEN_LEGACY_KEYS = ("engine_source",)
# 在册调用点名：肢体脉动（历史上新 _patrol_ 前缀后又改过名，两个都认）与尊卑表自检自身
_PULSE_CALLS = ("repo_pulse", "patrol_30_subrepo_worktree_integrity")
_SELF_CALLS = ("_patrol_repo_registry_health",)
# 证据保质期容差：只吸收「测量在前、落盘在后」的亚分钟偏斜，不是兜底（ADR-0401 §三）
EVIDENCE_SKEW_TOLERANCE_S = 120


def load_registry() -> dict:
    """加载注册表。缺失/损坏/BOM/NUL 污染 → 直接失败，不降级为空清单。"""
    if not REGISTRY.is_file():
        raise FileNotFoundError(f"注册表缺失: {REGISTRY}")
    raw = REGISTRY.read_bytes()
    if raw[:3] == b"\xef\xbb\xbf":
        raise ValueError("注册表带 UTF-8 BOM（会让下游 json.loads 失败）")
    if b"\x00" in raw:
        raise ValueError("注册表含 NUL 字节（UTF-16LE 污染特征，见 .gitignore 事故先例）")
    return json.loads(raw.decode("utf-8"))


def phase_from_daemon(candidates=_PULSE_CALLS) -> dict:
    """从 daemon 真实调用点反解调度相位（注册表声明必须与之一致）。

    细节：必须取调用点**上方最近**的那个 `cycle % N == M`，而不是回溯窗口里的第一个
    匹配——本函数初版就因取错匹配而误报了相邻 patrol 的相位（cycle % 10 == 3）。
    """
    try:
        text = DAEMON.read_text(encoding="utf-8")
    except Exception as e:
        return {"ok": False, "reason": f"daemon 读取失败 {type(e).__name__}"}
    for fn in candidates:
        idx = text.find(fn + "(")
        while idx != -1:
            line_start = text.rfind("\n", 0, idx) + 1
            line = text[line_start: text.find("\n", idx)]
            if "import" not in line and "def " not in line:
                window = text[max(0, line_start - 300):line_start]
                matches = list(re.finditer(r"cycle\s*%\s*(\d+)\s*==\s*(\d+)", window))
                if matches:  # 取靠近调用点的最后一个
                    m = matches[-1]
                    return {"ok": True, "call": fn,
                            "modulus": int(m.group(1)), "offset": int(m.group(2))}
            idx = text.find(fn + "(", idx + 1)
    return {"ok": False, "reason": "未找到调用点相位表达式"}


def discover_unregistered(reg: dict, roots, depth: int = 2) -> list:
    """向后兼容的单一入口：只要名单，不要缺口（新代码请用 discover_unregistered_with_gaps）。

    探测结果只出声，绝不自动纳入 —— 扫到不等于登记，也不等于纳管。"""
    return discover_unregistered_with_gaps(reg, roots, depth)[0]


def discover_unregistered_with_gaps(reg: dict, roots, depth: int = 2):
    """返回 (未登记仓名单, 探测缺口)。

    为什么缺口必须单独出声（2026-09-06 ADR-0377 复查）：旧版遇到 scan root 不存在、
    iterdir 抛 OSError 时一律 `continue` 静默跳过 —— 「扫不动」与「确实没有未登记仓」
    运行时同形，于是本表号称唯一真源却能一边瞎着一边报绿。探测不完整时不得宣称没有未登记仓。

    为什么必须扫到第二层（2026-09-06 W6 取证实测）：旧的单层扫描给出的结论是「除已登记
    9 仓外仅多 <外部仓>」，而真正危险的那份藏在第二层 <外部仓> —— 具身码的第二份拷贝
    （git init 但零 commit、无 origin、无 config/repo_registry.json、核心码比母仓旧 60~110 天），
    8100 端口正由它对外服务，另有一个每 15 分钟的仓外计划任务在维护它。单层看不见二层
    = 本表号称「唯一真源」却漏掉一个会自称具身的目录，正是 ADR-0377 要根治的那个病。
    """
    known = set()
    for r in reg.get("repos") or []:
        try:
            known.add(os.path.normcase(str(Path(str(r.get("path") or "")).resolve())))
        except OSError:
            continue
    found = set()
    gaps = []
    for root in roots or []:
        rp = Path(root)
        if not rp.is_dir():
            gaps.append({"kind": "scan_root_unavailable", "detail": str(root)})
            continue
        frontier = [rp]
        for _ in range(max(1, int(depth or 1))):
            nxt = []
            for cur in frontier:
                try:
                    kids = [c for c in cur.iterdir() if c.is_dir()]
                except OSError as e:
                    gaps.append({"kind": "scan_truncated", "detail": str(cur), "reason": type(e).__name__})
                    continue
                for c in kids:
                    if not (c / ".git").exists():
                        nxt.append(c)      # 不是仓 → 还能往下看一层
                        continue
                    try:
                        key = os.path.normcase(str(c.resolve()))
                    except OSError:
                        key = os.path.normcase(str(c))
                    if key not in known:
                        found.add(str(c).replace("\\", "/"))
                    # 已是仓 → 不钻进去（它的内部子目录不归本探测管）
            frontier = nxt
            if not frontier:
                break
    return sorted(found), gaps


def _last_scheduled_run(path: Path | None = None) -> dict:
    """从正向面流水取最近一条「真相位」跑的时刻（runner=daemon_patrol）。

    人工 CLI 跑的那一行不算在岗证据 —— 否则一次手点就能假扮「daemon 一直在调度」
    （同 pulse_one_repo 拒绝落盘的道理，ADR-0377 W4）。
    state 分开返：missing（首轮）/ empty（有文件但无真相位轮）/ found / unreadable。
    """
    target = path or HISTORY_ARTIFACT
    if not target.is_file():
        return {"state": "missing", "observed_at": "", "detail": f"流水不存在 {target.name}"}
    try:
        lines = target.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError as e:
        return {"state": "unreadable", "observed_at": "", "detail": f"{type(e).__name__}: {e}"}
    for raw in reversed(lines):
        raw = raw.strip()
        if not raw:
            continue
        try:
            row = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if isinstance(row, dict) and row.get("scheduled"):
            return {"state": "found", "observed_at": str(row.get("observed_at") or ""), "detail": ""}
    return {"state": "empty", "observed_at": "", "detail": f"{len(lines)} 行里没有 scheduled=true 的轮次"}


def _evidence_shelf_life(ev: dict, owner: str) -> list:
    """证据保质期闸（ADR-0377 §2 第 5 铁律 / ADR-0401）。

    为什么需要它：既有 evidence_stale 只算「自报 probed_at 距今天数」，而那个时刻是
    被检对象自己写的 —— 拿它当证据等于让被告自证清白。实测血证（2026-11-24）：
    3 条 unregistered_watch 共用 `2026-11-24T03:05:27Z`，引用的探针产物却全是 09-06，
    于是 79 天前的读数被当现状引用，还与其他窗口的实测直接矛盾。

    判据：声明了产物指针（artifact 优先、回落 probe）→ 文件必须在，且
    probed_at ≤ 文件 mtime + 容差。指针必须是**产物**不是脚本：脚本重跑不改 mtime，
    所以「citing 脚本 + 声称今天跑过」必然被拦，这正是想要的行为。
    未声明指针者不适用（repos[] 带 branch/head 等 live git 读数，由 pulse 每轮重测）。
    """
    probed = str(ev.get("probed_at") or "")
    pointer = str(ev.get("artifact") or ev.get("probe") or "").strip()
    if not probed or not pointer:
        return []
    path = Path(pointer)
    if not path.is_absolute():
        path = BASE / path
    if not path.is_file():
        return [{"kind": "evidence_artifact_missing", "repo": owner,
                 "detail": f"证据指针 {pointer} 不存在 → 声称的实测无法复核（不降级为绿）",
                 "action": "重跑探针并落新产物，或把指针改到真实产物上"}]
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", probed):
        return [{"kind": "evidence_probed_at_date_only", "repo": owner,
                 "detail": f"声明了产物指针却只给日期 {probed!r} → 无法与产物 mtime 对表",
                 "action": "probed_at 写完整 ISO 时刻（含时区）"}]
    try:
        claimed = datetime.fromisoformat(probed.replace("Z", "+00:00"))
    except ValueError:
        return []                      # 解析失败由既有 evidence_unparseable 判，不重复出声
    if claimed.tzinfo is None:
        claimed = claimed.astimezone()  # 无时区按本机本地时间解，与既有 mktime 口径一致
    artifact_at = datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc)
    ahead_s = (claimed.astimezone(timezone.utc) - artifact_at).total_seconds()
    if ahead_s > EVIDENCE_SKEW_TOLERANCE_S:
        return [{"kind": "evidence_timestamp_ahead_of_artifact", "repo": owner,
                 "detail": f"probed_at={probed} 比产物 {pointer} 的 mtime"
                           f"（{artifact_at.astimezone().strftime('%Y-%m-%d %H:%M:%S')}）新 {ahead_s / 86400:.1f}d"
                           f" → 旧证据盖新戳",
                 "action": "重跑探针落新产物后再更新 probed_at；禁止只改时间戳"}]
    return []


def run() -> dict:
    reg = load_registry()
    repos = reg.get("repos") or []
    issues, notes = [], []

    auth = reg.get("authority") or {}
    mother_id = auth.get("mother_repo_id")
    ids = [r.get("id") for r in repos]
    if len(ids) != len(set(ids)):
        issues.append({"kind": "duplicate_id", "detail": "repos[].id 存在重复"})
    if any(not i for i in ids):
        issues.append({"kind": "missing_id", "detail": "存在无 id 的仓条目"})

    mothers = [r for r in repos if r.get("role") == "mother"]
    if len(mothers) != 1:
        issues.append({"kind": "mother_count_invalid",
                       "detail": f"role=mother 计数={len(mothers)}，必须恰为 1"})
    elif mothers[0].get("id") != mother_id:
        issues.append({"kind": "mother_id_mismatch",
                       "detail": f"authority.mother_repo_id={mother_id} 与实际 mother 条目 {mothers[0].get('id')} 不一致"})

    idset = set(x for x in ids if x)
    max_age_days = float(reg.get("evidence_max_age_days") or 30)
    for r in repos:
        rid = r.get("id") or "?"
        if r.get("role") not in VALID_ROLES:
            issues.append({"kind": "role_invalid", "repo": rid, "detail": f"role={r.get('role')!r}"})
        if r.get("tier") not in VALID_TIERS:
            issues.append({"kind": "tier_invalid", "repo": rid, "detail": f"tier={r.get('tier')!r}"})
        if r.get("kind") not in VALID_KINDS:
            issues.append({"kind": "kind_invalid", "repo": rid, "detail": f"kind={r.get('kind')!r}"})
        elif (r.get("kind") == "mother") != (r.get("role") == "mother"):
            issues.append({"kind": "kind_role_mismatch", "repo": rid,
                           "detail": f"role={r.get('role')!r} 与 kind={r.get('kind')!r} 必须同为 mother 或同为非 mother"})
        if r.get("lifecycle") not in VALID_LIFECYCLES:
            issues.append({"kind": "lifecycle_invalid", "repo": rid,
                           "detail": f"lifecycle={r.get('lifecycle')!r}"})
        for legacy in FORBIDDEN_LEGACY_KEYS:
            if legacy in r:
                issues.append({"kind": "legacy_key_forbidden", "repo": rid,
                               "detail": f"旧字段 {legacy} 禁返场（ADR-0403 禁双轨）：请改用 capability_source／runtime_depends_on"})
        cap = r.get("capability_source")
        if cap is not None and cap not in idset:
            issues.append({"kind": "capability_source_dangling", "repo": rid,
                           "detail": f"capability_source={cap} 不在本表 id 内"})
        rt = r.get("runtime_depends_on")
        if rt is not None:
            if rt not in idset:
                issues.append({"kind": "runtime_depends_on_dangling", "repo": rid,
                               "detail": f"runtime_depends_on={rt} 不在本表 id 内"})
            elif rt != mother_id:
                # 母仓唯一性：任何仓的运行时依赖只能是唯一母仓（ADR-0403 判据 2）
                issues.append({"kind": "runtime_depends_on_non_mother", "repo": rid,
                               "detail": f"runtime_depends_on={rt} 不是唯一母仓 {mother_id}（第二个引擎母＝事故源）"})
        if r.get("role") == "mother" and r.get("kind") == "mother" and (cap or rt):
            issues.append({"kind": "mother_has_source", "repo": rid,
                           "detail": "母仓自身不得声明 capability_source／runtime_depends_on"})
        p = str(r.get("path") or "")
        if not p:
            issues.append({"kind": "path_missing", "repo": rid, "detail": "path 为空"})
        elif not os.path.isdir(p):
            issues.append({"kind": "unreachable", "repo": rid, "detail": f"path 不存在: {p}"})
        ev = r.get("evidence") or {}
        probed = str(ev.get("probed_at") or "")
        if not probed:
            issues.append({"kind": "evidence_missing", "repo": rid,
                           "detail": "evidence.probed_at 缺失（禁凭印象登记）"})
        else:
            try:
                t = time.strptime(probed[:10], "%Y-%m-%d")
                age = (time.time() - time.mktime(t)) / 86400.0
                if age > max_age_days:
                    issues.append({"kind": "evidence_stale", "repo": rid,
                                   "detail": f"probed_at={probed} 距今 {age:.0f}d > {max_age_days:g}d，须重测"})
            except ValueError:
                issues.append({"kind": "evidence_unparseable", "repo": rid, "detail": f"probed_at={probed!r}"})
        issues.extend(_evidence_shelf_life(ev, rid))
        if r.get("role") != "mother" and r.get("tier") in ("light", "full") and not r.get("status_export"):
            notes.append({"kind": "export_not_declared", "detail": f"{rid}: tier={r.get('tier')} 但未声明 status_export"})

    # ignore 形状：写成裸字符串会被读方静默过滤 = “以为屏蔽了其实没屏蔽”（<外部仓> worktree 副本会因被重复巡检）
    for n, ig in enumerate(reg.get("ignore") or []):
        if not isinstance(ig, dict) or not ig.get("path"):
            issues.append({"kind": "ignore_shape_invalid", "detail": f"ignore[{n}] 必须是 {{path, reason}} 对象"})
        elif not str(ig.get("reason") or "").strip():
            issues.append({"kind": "ignore_reason_missing", "detail": f"ignore[{n}] 缺 reason（白名单必须说明为何不采）"})

    # 二级引擎母：已由 runtime_depends_on_non_mother 判为 issue（不再只作 note）——
    # 2026-11-24 zhangdan/onetakesketch 曾双双依赖旧混合母仓 OneTakeMVP，note 级从未有人看。

    # 死拷贝监视（只报不删）
    for w in reg.get("dead_copy_watch") or []:
        wp = str(w.get("path") or "")
        if wp and os.path.exists(wp):
            notes.append({"kind": "dead_copy_present", "detail": wp,
                          "action": "由分身自查删除，母仓不代修"})

    # 调度相位一致性（v1 的 interval_minutes 零消费者先例）
    declared = str((reg.get("patrol") or {}).get("daemon_phase") or "")
    live = phase_from_daemon()
    if not live.get("ok"):
        notes.append({"kind": "phase_unverified", "detail": str(live.get("reason"))})
    else:
        want = f"cycle % {live['modulus']} == {live['offset']}"
        if declared.replace(" ", "") != want.replace(" ", ""):
            issues.append({"kind": "phase_divergent",
                           "detail": f"注册表声明 {declared!r} 与 daemon 实调 {want!r} 不一致"})

    # 自接线验证（ADR-0377 W8-E）：本函数一直在反解别人的相位，而「有没有人调度本自检」
    # 无人验 —— 结果就是产物躺在 data/governance/ 里靠人手动 --write（2026-09-07 实测：
    # 全仓除单测/CLI/文档外零调用点，在盘产物已 11.9h 未更新而没有任何地方说这件事）。
    # 拿 v1 `interval_minutes` 零消费者的教训反向用：声明了却没接上调用点 = fail。
    rc_declared = str((reg.get("patrol") or {}).get("registry_check_phase") or "")
    rc_live = phase_from_daemon(_SELF_CALLS)
    rc_want = (f"cycle % {rc_live['modulus']} == {rc_live['offset']}" if rc_live.get("ok") else "")
    if not rc_declared:
        issues.append({"kind": "registry_check_phase_undeclared",
                       "detail": "patrol.registry_check_phase 未声明：本自检没人排班，"
                                 "迟早退回人工抽查（宁可红在这一条，也不拿「没人看」当「一切都好」）"})
    elif not rc_live.get("ok"):
        issues.append({"kind": "registry_check_not_wired",
                       "detail": f"声明了 {rc_declared!r} 但 daemon 里找不到调用点"
                                 f"（{rc_live.get('reason')}）—— 假在岗"})
    elif rc_declared.replace(" ", "") != rc_want.replace(" ", ""):
        issues.append({"kind": "registry_check_phase_divergent",
                       "detail": f"注册表声明 {rc_declared!r} 与 daemon 实调 {rc_want!r} 不一致"})
    scheduler = {"declared_phase": rc_declared or None, "live_phase": rc_want or None,
                 "wired": bool(rc_declared and rc_live.get("ok")
                               and rc_declared.replace(" ", "") == rc_want.replace(" ", "")),
                 "stale_after_hours": (reg.get("patrol") or {}).get("registry_check_stale_after_hours")}

    # 巡逻自己在不在跑：本轮「没发现问题」不得冒充「本轮按时发生了」。没有这一条，
    # 上面的接线验证只能被巡逻自己跑到才成立 —— daemon 停摆时既没人跑也没人报，
    # 产物会停在旧值上继续假装健康（W8-D 同型病只是换了层级）。
    rc_stale_h = float((reg.get("patrol") or {}).get("registry_check_stale_after_hours") or 0)
    last = _last_scheduled_run()
    scheduler["last_scheduled_at"] = last.get("observed_at") or None
    scheduler["last_scheduled_state"] = last.get("state")
    if rc_stale_h <= 0:
        notes.append({"kind": "registry_check_age_unbounded",
                      "detail": "patrol.registry_check_stale_after_hours 未声明 → 只回显上轮时刻、不判超龄"})
    elif last["state"] == "found" and last["observed_at"]:
        gap_h = None
        try:
            _dt = datetime.fromisoformat(str(last["observed_at"]).replace("Z", "+00:00"))
            gap_h = (datetime.now(timezone.utc) - _dt.astimezone(timezone.utc)).total_seconds() / 3600.0
        except ValueError:
            issues.append({"kind": "registry_check_last_run_unparseable",
                           "detail": f"流水里的 observed_at={last['observed_at']!r} 解不了 → 不假设「刚跑过」"})
        if gap_h is not None:
            scheduler["gap_hours"] = round(gap_h, 2)
            if gap_h > rc_stale_h:
                issues.append({"kind": "registry_check_patrol_stale",
                               "detail": f"上一轮到本轮隔了 {gap_h:.1f}h > {rc_stale_h:g}h → daemon 停摆 / "
                                         f"相位被摘 / 巡逻被绕过（不是「表变干净了」）",
                               "action": "核 daemon 是否在跑与 king_agent_daemon.py 里 PATROL-31 调用点；"
                                         "确实改节拍则同一批翻迁注册表声明与上限"})

    # 未登记仓必须挂账：发现了却没登记也没声明 = 具身又瞎了一块（2026-09-06 <外部仓> 血证）
    depth = int(reg.get("unregistered_scan_depth") or 2)
    watch = {}
    for n, w in enumerate(reg.get("unregistered_watch") or []):
        if not isinstance(w, dict) or not str(w.get("path") or "").strip():
            issues.append({"kind": "unregistered_watch_shape_invalid",
                           "detail": f"unregistered_watch[{n}] 必须是 {{path, reason, evidence}} 对象"})
            continue
        pth = str(w["path"]).replace("\\", "/").rstrip("/")
        if not str(w.get("reason") or "").strip():
            issues.append({"kind": "unregistered_watch_reason_missing", "detail": f"{pth} 缺 reason"})
        ev = str((w.get("evidence") or {}).get("probed_at") or "") if isinstance(w.get("evidence"), dict) else ""
        if not ev:
            issues.append({"kind": "unregistered_watch_evidence_missing",
                           "detail": f"{pth} 缺 evidence.probed_at（挂账也得是实测，不许凭印象）"})
        else:
            try:
                age = (time.time() - time.mktime(time.strptime(ev[:10], "%Y-%m-%d"))) / 86400.0
                if age > max_age_days:
                    issues.append({"kind": "unregistered_watch_stale",
                                   "detail": f"{pth} 的定性证据距今 {age:.0f}d > {max_age_days:g}d，须重测"})
            except ValueError:
                issues.append({"kind": "unregistered_watch_evidence_unparseable",
                               "detail": f"{pth} evidence.probed_at={ev!r} 解不了"})
        wev = w.get("evidence") if isinstance(w.get("evidence"), dict) else {}
        if ev and not str(wev.get("artifact") or wev.get("probe") or "").strip():
            issues.append({"kind": "unregistered_watch_probe_undeclared",
                           "detail": f"{pth} 挂账声称实测却没有产物指针 → 无法复核",
                           "action": "补 evidence.artifact（探针输出）+ 可重跑命令"})
        issues.extend(_evidence_shelf_life(wev, pth))
        watch[pth.lower()] = w

    found_now, scan_gaps = discover_unregistered_with_gaps(reg, reg.get("scan_roots"), depth)
    for u in found_now:
        key = u.replace("\\", "/").rstrip("/").lower()
        w = watch.get(key)
        if w is None:
            issues.append({"kind": "unregistered_repo_undeclared", "detail": u,
                           "action": "扫到未登记 git 仓：要么登记进 repos[]（给身份），要么写进 "
                                     "unregistered_watch（声明已知并说理）——不许无声存在"})
        else:
            notes.append({"kind": "unregistered_repo_declared", "detail": u,
                          "reason": str(w.get("reason") or ""),
                          "scan_depth": depth})

    # 探测缺口 = 本表可能漏东西的已知区间，当成 fail：宁可错报为红，也不允许「没人管」与「没人看见」同形。
    # 但命中 ignore 声明的缺口降为已知项 —— 正解不是静默跳过、也不是永远报警，而是「声明已知 + 说明理由」；
    # 声明之外的一切缺口都算 fail（2026-09-06 首次生效实例：F:\System Volume Information 非管理员必进不去）。
    ign = {str(x.get("path") or "").replace("\\", "/").rstrip("/").lower()
           for x in reg.get("ignore") or [] if isinstance(x, dict)}
    for g in scan_gaps:
        gd = str(g.get("detail") or "").replace("\\", "/").rstrip("/").lower()
        if gd in ign:
            notes.append({"kind": "scan_gap_declared", "detail": g.get("detail"),
                          "reason": str(g.get("reason") or "")})
            continue
        issues.append({"kind": g["kind"], "detail": g["detail"],
                       "reason": g.get("reason", ""),
                       "action": "探测不完整时不得宣称「没有未登记仓」：要么恢复该路径可达/可读，"
                                 "要么把它从 scan_roots 摘掉并在 unregistered_watch 里说明为何不扫"})

    # 域声明实测重验（2026-10-21）：肢体的 owns_domains.paths 不得覆盖母仓已入库路径。
    # 实例：`creative_editing` 2026-09-09 登记时母仓确无 tests/platform，母仓 2026-10-10 建了
    # 该目录 → 旧声明把母仓自己的测试目录判成别人的域，读方据此记 skip（消音器）。
    # 实测拿不到（git 不可用/超时）时同样记 fail：判不了就不能当作没这回事。
    import subprocess

    try:
        _tr = subprocess.run(
            ["git", "-c", "core.quotePath=false", "ls-files"],
            cwd=str(BASE), capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=30,
        )
        if _tr.returncode != 0:
            raise RuntimeError((_tr.stderr or "").strip()[:120] or "git ls-files 非零退出")
        import sys as _sys

        if str(BASE) not in _sys.path:
            _sys.path.insert(0, str(BASE))
        from utils.repo_identity import claim_residence_conflicts

        for prob in claim_residence_conflicts(reg, _tr.stdout.split()):
            issues.append({
                "kind": "claim_covers_mother_tracked", "detail": prob,
                "action": "从该 owns_domains.paths 里收回这条（母仓自有域），或把域改成只圈肢体独有路径；"
                          "禁止用外部域的 skip 来消母仓的声",
            })
    except Exception as _ce:
        issues.append({
            "kind": "claim_residence_unmeasurable",
            "detail": f"域声明实测无法完成（{type(_ce).__name__}: {str(_ce)[:120]}）→ 不降级、不静默放行",
        })

    return {
        "schema": reg.get("schema"),
        "version": reg.get("version"),
        "repos_total": len(repos),
        "mother_id": mother_id,
        "tiers": {t: sum(1 for r in repos if r.get("tier") == t) for t in sorted(VALID_TIERS)},
        "issues": issues,
        "notes": notes,
        "scan_gaps": scan_gaps,
        "scan_depth": depth,
        "scheduler": scheduler,
        "ok": not issues,
        "checked_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }


def write_artifact(res: dict, *, runner: str, out: Path | None = None) -> Path:
    """唯一落盘口：CLI --write 与 daemon PATROL-31 都必须走这道门。

    为什么只允许一个门（ADR-0377 §11 D20 同型教训）：两个写者各自 write_text，
    就会出现一扇门上不了守卫、另一扇门把 `runner` 归因盖没 —— 产物上「谁写的」
    这条一失真，下游就无法区分「巡逻写的健康」与「三周前某人手跑的一次」。
    """
    target = out or OUT_ARTIFACT
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = dict(res)
    payload["runner"] = runner
    tmp = target.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, target)
    return target


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--write", action="store_true", help="落 data/governance/repo_registry_health.json")
    args = ap.parse_args()
    try:
        res = run()
    except Exception as e:
        msg = f"注册表不可用（不降级、不返回空清单）: {type(e).__name__}: {e}"
        print(json.dumps({"ok": False, "error": msg}, ensure_ascii=False)
              if args.json else "FATAL " + msg)
        return 2

    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        print("[repo_registry] schema=%s repos=%s mother=%s tiers=%s" % (
            res["schema"], res["repos_total"], res["mother_id"], res["tiers"]))
        for i in res["issues"]:
            print("  FAIL", i.get("kind"), i.get("repo") or "-", i.get("detail"))
        for n in res["notes"]:
            print("  note", n.get("kind"), n.get("detail"))
        print("  =>", "OK" if res["ok"] else f"{len(res['issues'])} 项 fail")
        sch = res.get("scheduler") or {}
        print(f"  调度: 声明={sch.get('declared_phase')} 实调={sch.get('live_phase')} "
              f"wired={sch.get('wired')} 上轮={sch.get('last_scheduled_at')} "
              f"gap={sch.get('gap_hours')}h/上限={sch.get('stale_after_hours')}h")

    if args.write:
        p = write_artifact(res, runner="manual_cli")
        print("  已落", p)
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    import sys
    sys.exit(main())
