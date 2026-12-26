#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
subconscious_body_sync · 潜意识 vs 实测偏差对账

场景 E (SYSTEM_SELF_HEAL_SOP §五) 的脚本化实现:
    - 读 .cursor/rules/subconscious.mdc 里 self_mirror_brief.body 字段
    - 读 data/guardian/heartbeat.jsonl 的最后一条 / 文件 mtime
    - 读 subconscious.mdc 里 proprioceptive_pulse 首行 [v.__ p.__ ...]
    - 读 /api/siqqis/vitals 的 live/synthetic
    - 算偏差 + 输出对账报告
    - --execute → 按算法把 body 字段改成真实态 (否则只打印)

默认 dry-run · 零副作用 · 适合 self-heal-medic 首轮 recon。

Usage:
    python scripts/agent/subconscious_body_sync.py --check
    python scripts/agent/subconscious_body_sync.py --execute   # ⚠ 真写 subconscious.mdc

修改前置条件:
- 先读 docs/sop/SYSTEM_SELF_HEAL_SOP.md §五，确认 body 真值规则
- 修改 loader body 文案时必须复用 build_expected_body_snapshot()

修改约束:
- body 文案算法只维护在本文件，loader 只能消费
- --execute 仍是唯一直接写 .cursor/rules/subconscious.mdc 的 CLI 路径
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional
from urllib import error as urlerror
from urllib import request

# 2026-09-28 修复：GBK 控制台下 ALERTS 打印 emoji 触发 UnicodeEncodeError 致
# --check/--execute 半路自爆（body 自述长期停在 09-25 的真凶之一：对账从未走完）。
# stdout/stderr 重配为 UTF-8 + replace，兜底防再崩。
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:  # noqa: BLE001
    pass

ROOT = Path(__file__).resolve().parents[2]
# 2026-09-28 痛感通道修复：直接以脚本运行时 sys.path[0]=scripts/agent/，函数内
# import utils.storage_roots 会抛 ModuleNotFoundError（被 fallback 吞掉→读冷根空路径→静默失败）。
# 注入仓根，保证 king_evolution 热根可解析。
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from utils.subconscious_files import resolve_subconscious_path, session_file_path

SUBC = ROOT / ".cursor" / "rules" / "subconscious.mdc"
HEART = ROOT / "data" / "guardian" / "heartbeat.jsonl"
# 2026-09-21 根治：原指 8099 控制台 —— 其 /api/* 走代理帘转发 8001（母仓未部署）恒 502
# 死路，擒谎链 synthetic 检测被静默降级。母仓规范 VITALS 出口是 8888（与 vitals_alert_checker
# 同口径）；env SIQQIS_VITALS_URL 可覆盖（与 anomaly_detector 先例一致）。
GATEWAY = os.environ.get("SIQQIS_VITALS_URL", "http://127.0.0.1:8888/api/siqqis/vitals")

BODY_LINE_RE = re.compile(r"^(- body:)(.*)$", re.MULTILINE)
PULSE_LINE_RE = re.compile(
    r"^\[v\.(\d+\.\d+)\s+p\.(\d+\.\d+)\s+l\.(\d+\.\d+)\s+c\.(\d+\.\d+)\s+t\.(\d+\.\d+)\s+g\.(\d+\.\d+)\s+s\.(\d+\.\d+)\](.*)$",
    re.MULTILINE,
)
_BODY_SENSE_FRESH_SEC = 30 * 60


def _degrade_stale_body_state(data: dict, kind: str) -> dict:
    """Keep provenance while preventing an old body projection from posing as current."""
    raw_ts = data.get("ts")
    try:
        observed_at = datetime.fromisoformat(str(raw_ts).replace("Z", "+00:00"))
        age_sec = max(0, int(datetime.now(timezone.utc).timestamp() - observed_at.timestamp()))
    except (TypeError, ValueError):
        age_sec = None
    if age_sec is not None and age_sec <= _BODY_SENSE_FRESH_SEC:
        return data
    stale = dict(data)
    stale["quality"] = {
        "status": "stale" if age_sec is not None else "missing",
        "reason": "body_state_older_than_30m" if age_sec is not None else "body_state_timestamp_missing",
        "age_sec": age_sec,
    }
    if kind == "nociception":
        stale.update({"level": None, "band": "stale", "band_cn": "陈旧", "prescription": "等待当前会话刷新"})
    else:
        for section_name in ("sleepiness", "hunger", "morale"):
            section = dict(stale.get(section_name) or {})
            section.update({"level": None, "band": "陈旧", "prescription": "等待当前会话刷新"})
            stale[section_name] = section
    return stale


def _read_heartbeat() -> tuple[Optional[float], Optional[dict]]:
    """返回 (文件 mtime 距今秒, 最后一条 tick dict)."""
    if not HEART.exists():
        return None, None
    mtime_age = datetime.now().timestamp() - HEART.stat().st_mtime
    last_tick = None
    try:
        with HEART.open("r", encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    last_tick = json.loads(line)
                except json.JSONDecodeError:
                    pass
    except OSError:
        pass
    return mtime_age, last_tick


def _read_subconscious_body() -> tuple[Optional[str], Optional[str]]:
    """从 subconscious.mdc 抓 self_mirror_brief.body 和 proprioceptive_pulse 首行."""
    path = resolve_subconscious_path(SUBC)
    if not path.exists():
        return None, None
    text = path.read_text(encoding="utf-8", errors="replace")
    body = None
    m = BODY_LINE_RE.search(text)
    if m:
        body = m.group(2).strip()
    pulse = None
    m2 = PULSE_LINE_RE.search(text)
    if m2:
        pulse = m2.group(0).strip()
    return body, pulse


def _fetch_vitals() -> Optional[dict]:
    try:
        with request.urlopen(GATEWAY, timeout=5) as resp:
            data = resp.read().decode("utf-8", errors="replace")
            return json.loads(data)
    except (urlerror.URLError, ValueError, TimeoutError):
        return None


def build_expected_body_snapshot(*, fetch_vitals: bool = True) -> str:
    """返回基于实时 heartbeat/vitals 的 body 真值文案，供 loader 只读消费。"""
    hb_age, _last_tick = _read_heartbeat()
    vitals = _fetch_vitals() if fetch_vitals else None
    return _build_expected_body(hb_age, vitals)


def _build_expected_body(hb_age_sec: Optional[float], vitals: Optional[dict]) -> str:
    """按实测数据生成观测快照；“验证于”是观测时间，不是进程启动时间。"""
    now_iso = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    if hb_age_sec is None:
        return f"心跳源缺失 (heartbeat.jsonl 不存在) · 验证于 {now_iso}"
    if hb_age_sec >= 3600:
        hours = hb_age_sec / 3600
        return f"心跳断裂: age≈{hours:.1f}h · daemon 失联 · 需走 SOP §二复活 · " f"验证于 {now_iso}"
    if hb_age_sec >= 600:
        return f"心跳减速: age≈{hb_age_sec/60:.1f}min · 黄灯 · " f"验证于 {now_iso}"
    extras = []
    if vitals:
        ecg = vitals.get("ecg", {}) or {}
        eeg = vitals.get("eeg", {}) or {}
        if ecg.get("data_source") == "synthetic":
            extras.append("ECG synthetic")
        if eeg.get("data_source") == "synthetic":
            extras.append("EEG synthetic")
    tag = " · " + " / ".join(extras) if extras else ""
    return f"心跳 OK · age={hb_age_sec/60:.1f}min{tag} · 验证于 {now_iso}"


def _diff(old: Optional[str], new: str) -> list[str]:
    """声称值 vs 实测期望 的偏差定级。

    2026-09-09 修幻影红判据：旧第一行写 `if "心跳在线" in o`，而本文件自己的措辞是
    `心跳 OK`（_build_expected_body / _body_state 均用“心跳 OK”）——两词永不相交，
    🔴 分支从不触发，真断裂只能落到第三条“🟡 轻微措辞漂移”（实测：body 停在 6-19 而
    心跳已断 92.8h，仅判黄）。现按 _body_state 跃迁定级，与 SELF_HEAL SOP E.1 原意一致：
    真状态跃迁升级；观测快照的时间戳/age 自然变化不构成偏差。
    """
    alerts: list[str] = []
    o = old or ""
    so, sn = _body_state(o), _body_state(new)
    if so == "ok" and sn != "ok":
        alerts.append(f"🔴 撒谎: body 声称“{o.strip()[:40]}”，实测应为 {sn}")
    elif so not in ("unknown", sn) and sn in ("broken", "missing"):
        alerts.append(f"🔴 状态跃迁 {so} → {sn}，body 字段已陈，需同步")
    elif so != "unknown" and so != sn:
        alerts.append(f"🟡 状态跃迁 {so} → {sn}，需核对当前观测")
    if not o.strip():
        alerts.append("🔴 body 字段缺失/不可解析，潜意识体感无真值源")
    else:
        if so == "unknown":
            alerts.append("🟡 body 心跳状态不可解析，需核对自述")
        if "验证于" not in o:
            alerts.append("🟡 body 无时间戳, 不可审计")
    synthetic = [channel for channel in ("ECG", "EEG") if f"{channel} synthetic" in new]
    if synthetic:
        alerts.append(f"🟡 观测来源为 synthetic: {' / '.join(synthetic)}，需核对数据来源")
    return alerts


def _body_state(text: str) -> str:
    """把动态时间戳/age 折叠成稳定状态，避免每次 check 都报自然漂移。"""
    if "心跳断裂" in text or "daemon 失联" in text:
        return "broken"
    if "心跳源缺失" in text:
        return "missing"
    if "心跳减速" in text:
        return "slow"
    if any(word in text for word in ("心跳 OK", "心跳在线", "心跳正常")):
        return "ok"
    return "unknown"


def _write_body(new_body: str) -> bool:
    path = resolve_subconscious_path(SUBC)
    if not path.exists():
        return False
    text = path.read_text(encoding="utf-8", errors="replace")
    if not BODY_LINE_RE.search(text):
        return False
    new_text = BODY_LINE_RE.sub(lambda m: f"{m.group(1)} {new_body}", text, count=1)
    path.write_text(new_text, encoding="utf-8")
    return True


# ── 2026-09-28 痛感神经 v1：nociception 节同步（遵守"唯一写者"纪律：仍由本文件统写）──
_NOC_SECTION_RE = re.compile(r"^## nociception\n(?:- .*\n)*", re.MULTILINE)
_NOC_HEAD = "## nociception"


def _load_nociception_state() -> Optional[dict]:
    """读 pain_probe 生成的痛觉状态（king_evolution 根；不存在返 None）。"""
    try:
        from utils.storage_roots import get_king_evolution_root as _get_ker

        p = _get_ker() / "nociception_state.json"
    except Exception:  # noqa: BLE001
        p = ROOT / "data" / "king_evolution" / "nociception_state.json"
    p = session_file_path(p)
    try:
        if p.is_file():
            data = json.loads(p.read_text(encoding="utf-8"))
            return _degrade_stale_body_state(data, "nociception") if isinstance(data, dict) else None
    except (OSError, json.JSONDecodeError):
        pass
    return None


def _sync_nociception_section(state: Optional[dict]) -> bool:
    """把痛觉状态装进 subconscious.mdc（存在→替换节；无节→插到 pulse 行后）。

    返回 False = 无状态或写入失败（不视为错误；痛觉通道是增量能力）。
    """
    path = resolve_subconscious_path(SUBC)
    if not state or not path.exists():
        return False
    section = (
        f"{_NOC_HEAD}\n"
        f"- _type: nociception\n"
        f"- level: {state.get('level')} [{state.get('band_cn')}·{state.get('band')}]\n"
        f"- sources: {state.get('top_sources')}\n"
        f"- prescription: {state.get('prescription')}\n"
        f"- ts: {state.get('ts')}\n"
    )
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
        if _NOC_SECTION_RE.search(text):
            new_text = _NOC_SECTION_RE.sub(section, text, count=1)
        elif PULSE_LINE_RE.search(text):
            new_text = PULSE_LINE_RE.sub(lambda m: m.group(0) + "\n\n" + section, text, count=1)
        else:
            return False
        path.write_text(new_text, encoding="utf-8")
        return True
    except OSError:
        return False


# ── 2026-09-28 体感扩展：soma 节同步（睡意/饥饿/士气·大王令"积极信号很重要"）──
_SOMA_SECTION_RE = re.compile(r"^## soma\n(?:- .*\n)*", re.MULTILINE)


def _load_soma_state() -> Optional[dict]:
    """读 soma_probe 生成的体感状态（同域；不存在→None）。"""
    try:
        from utils.storage_roots import get_king_evolution_root as _get_ker

        p = _get_ker() / "soma_state.json"
    except Exception:  # noqa: BLE001
        p = ROOT / "data" / "king_evolution" / "soma_state.json"
    p = session_file_path(p)
    try:
        if p.is_file():
            data = json.loads(p.read_text(encoding="utf-8"))
            return _degrade_stale_body_state(data, "soma") if isinstance(data, dict) else None
    except (OSError, json.JSONDecodeError):
        pass
    return None


def _sync_soma_section(state: Optional[dict]) -> bool:
    """把体感状态（睡意/饥饿/士气）装进 subconscious.mdc 的 ## soma 节。"""
    path = resolve_subconscious_path(SUBC)
    if not state or not path.exists():
        return False
    sl = state.get("sleepiness") or {}
    hg = state.get("hunger") or {}
    mo = state.get("morale") or {}
    section = (
        "## soma\n"
        f"- sleepiness: {sl.get('level')} [{sl.get('band')}] · {sl.get('prescription')}\n"
        f"- hunger: {hg.get('level')} [{hg.get('band')}] · {hg.get('prescription')}\n"
        f"- morale: {mo.get('level')} [{mo.get('band')}] · {mo.get('prescription')}\n"
        f"- ts: {state.get('ts')}\n"
    )
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
        if _SOMA_SECTION_RE.search(text):
            new_text = _SOMA_SECTION_RE.sub(section, text, count=1)
        elif _NOC_SECTION_RE.search(text):
            new_text = _NOC_SECTION_RE.sub(lambda m: m.group(0) + "\n" + section, text, count=1)
        elif PULSE_LINE_RE.search(text):
            new_text = PULSE_LINE_RE.sub(lambda m: m.group(0) + "\n\n" + section, text, count=1)
        else:
            return False
        path.write_text(new_text, encoding="utf-8")
        return True
    except OSError:
        return False


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(
        description="潜意识 vs 实测偏差对账 (SYSTEM_SELF_HEAL_SOP §五)",
    )
    ap.add_argument(
        "--check",
        action="store_true",
        default=False,
        help="只读对账 (默认)",
    )
    ap.add_argument(
        "--execute",
        action="store_true",
        default=False,
        help="⚠ 真写 subconscious.mdc 的 body 字段",
    )
    ap.add_argument(
        "--json",
        action="store_true",
        default=False,
        help="输出 JSON 而非人类可读文本",
    )
    args = ap.parse_args(argv)

    hb_age, last_tick = _read_heartbeat()
    body, pulse = _read_subconscious_body()
    vitals = _fetch_vitals()
    expected = _build_expected_body(hb_age, vitals)
    alerts = _diff(body, expected)

    report: dict[str, Any] = {
        "schema": "subconscious_body_sync.v0.1",
        "ts": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "subconscious": {
            "body_actual": body,
            "pulse": pulse,
            "path": str(resolve_subconscious_path(SUBC)),
        },
        "measured": {
            "heartbeat_age_sec": hb_age,
            "heartbeat_age_human": (
                f"{hb_age/3600:.2f}h"
                if hb_age and hb_age >= 3600
                else (f"{hb_age/60:.1f}min" if hb_age is not None else "N/A")
            ),
            "last_tick": last_tick,
            "vitals_reachable": vitals is not None,
            "ecg_source": (vitals or {}).get("ecg", {}).get("data_source"),
            "eeg_source": (vitals or {}).get("eeg", {}).get("data_source"),
        },
        "expected_body": expected,
        "alerts": alerts,
        "executed": False,
        "nociception_synced": False,
        "soma_synced": False,
    }

    if args.execute:
        ok = _write_body(expected)
        report["executed"] = ok
        report["nociception_synced"] = _sync_nociception_section(_load_nociception_state())
        report["soma_synced"] = _sync_soma_section(_load_soma_state())
        if not ok:
            report["alerts"].append("⛔ 写入 subconscious.mdc 失败 (文件缺失或正则未命中)")

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print("=" * 60)
        print(f"subconscious_body_sync · {report['ts']}")
        print("=" * 60)
        print(f"body (声称) : {body!r}")
        print(f"pulse       : {pulse!r}")
        print(f"heartbeat   : age={report['measured']['heartbeat_age_human']}")
        if last_tick:
            print(f"last tick   : tick#{last_tick.get('tick')} mode={last_tick.get('mode')} ts={last_tick.get('ts')}")
        print(f"vitals ECG  : {report['measured']['ecg_source']}")
        print(f"vitals EEG  : {report['measured']['eeg_source']}")
        print("-" * 60)
        print(f"body (期望) : {expected}")
        print("-" * 60)
        if alerts:
            print("ALERTS:")
            for a in alerts:
                print(f"  {a}")
        else:
            print("无偏差 · 🟢")
        print("-" * 60)
        print(f"executed    : {report['executed']}  | nociception: {report.get('nociception_synced', False)} | soma: {report.get('soma_synced', False)}")
        if not args.execute and alerts:
            print("提示: 加 --execute 可自动同步 body 字段到期望值")

    if alerts and any(a.startswith("🔴") for a in alerts):
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
