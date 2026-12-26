"""攻性防壁 · v1.1 · G24 · 检测多源合判器

只读脚本 · 永不改任何配置 · 无副作用。

三源合判：
  - `data/firewall/latest_verdict.json`      — detector 最新判定（quiet/watch/alert/engage · lineage 信号）
  - `data/firewall/honey_trap_catches.jsonl` — 诱饵物理触陷（severity × client_ip × ua_class）
  - `data/firewall/decoy_serve_log.jsonl`    — 灰度 serve 真注入次数（G17 + G20 共享埋点）

输出 **verdict_v2** 四档（与业界 SOC tier 对齐）：
  - **quiet**    · 静默（三源皆无信号）
  - **watchful** · 关注（detector=watch 或 低 severity catches 1-2 单）
  - **alarmed**  · 告警（detector=alert 或 high catches ≥ 1 或 uniq_ip ≥ 2）
  - **engaged**  · 接战（detector=engage 或 high catches ≥ 3 或 uniq_ip ≥ 3）

每次合判吐"原因链"（reason chain）· 透明化升档依据 · 永不隐瞒降级证据。

CLI:
  python -m scripts.firewall.detection_correlator                 # 默认窗口 24h
  python -m scripts.firewall.detection_correlator --minutes 15    # 自定义窗口
  python -m scripts.firewall.detection_correlator --json          # 机器友好

纪律：
  - 只读三源 · 永不改盘
  - 不触发任何武器 · 不污染 adversary_fingerprint · 不写 attack_log
  - verdict_v2 只做"建议"· detector 的 verdict 仍是 SSOT（兼容旧 UI）
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import sys
from pathlib import Path
from typing import Any, Iterable

_ROOT = Path(__file__).resolve().parents[2]
_FIREWALL = _ROOT / "data" / "firewall"
_LATEST_VERDICT = _FIREWALL / "latest_verdict.json"
_CATCHES = _FIREWALL / "honey_trap_catches.jsonl"
_SERVES = _FIREWALL / "decoy_serve_log.jsonl"

# v1.3 · G30 · verdict_v2 历史时序
_HISTORY_DIR = _FIREWALL / "detection_correlation"
_HISTORY_FILE = _HISTORY_DIR / "history.jsonl"
_HISTORY_MAX_RECORDS = 365  # 滚动截断上限（≈ 1 年）

_VERDICT_V2_ORDER = ["quiet", "watchful", "alarmed", "engaged"]


def _read_jsonl(p: Path) -> Iterable[dict[str, Any]]:
    if not p.exists():
        return
    try:
        with p.open("r", encoding="utf-8-sig") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    yield json.loads(line)
                except Exception:
                    continue
    except Exception:
        return


def _parse_ts(s: Any) -> _dt.datetime | None:
    if not isinstance(s, str):
        return None
    try:
        return _dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
    except Exception:
        return None


def _in_window(ts: _dt.datetime | None, now: _dt.datetime, minutes: int) -> bool:
    if minutes <= 0:
        return True
    if ts is None:
        return False
    return (now - ts) <= _dt.timedelta(minutes=minutes)


def _read_detector_verdict() -> dict[str, Any]:
    """读 detector 最新裁决（若缺文件 · 返回 quiet 兜底）."""
    if not _LATEST_VERDICT.exists():
        return {"verdict": "quiet", "ts": None, "present": False}
    try:
        d = json.loads(_LATEST_VERDICT.read_text(encoding="utf-8-sig"))
        return {
            "verdict": str(d.get("verdict") or "quiet").lower(),
            "ts": d.get("ts"),
            "suspicious_signal_count": d.get("suspicious_signal_count"),
            "present": True,
        }
    except Exception:
        return {"verdict": "quiet", "ts": None, "present": False, "error": "parse_failed"}


def _aggregate_catches(minutes: int) -> dict[str, Any]:
    """窗口内 catches 聚合（severity × uniq_ip × ua_class × endpoint）."""
    now = _dt.datetime.now(_dt.timezone.utc)
    catches = 0
    sev: dict[str, int] = {"high": 0, "medium": 0, "low": 0, "unknown": 0}
    uniq_ips: set[str] = set()
    ua_class: dict[str, int] = {}
    endpoint_hits: dict[str, int] = {}
    last_ts: str | None = None
    for rec in _read_jsonl(_CATCHES):
        ts = _parse_ts(rec.get("ts"))
        if not _in_window(ts, now, minutes):
            continue
        catches += 1
        s = str(rec.get("severity") or "unknown").lower()
        if s not in sev:
            s = "unknown"
        sev[s] += 1
        ip = rec.get("client_ip")
        if ip:
            uniq_ips.add(str(ip))
        uac = str(rec.get("ua_class") or "unknown")
        ua_class[uac] = ua_class.get(uac, 0) + 1
        ep = str(rec.get("trap_kind") or rec.get("path") or "unknown")
        endpoint_hits[ep] = endpoint_hits.get(ep, 0) + 1
        ts_str = rec.get("ts")
        if isinstance(ts_str, str) and (last_ts is None or ts_str > last_ts):
            last_ts = ts_str
    return {
        "catches": catches,
        "unique_ips": len(uniq_ips),
        "severity": sev,
        "ua_class": ua_class,
        "endpoint_hits": endpoint_hits,
        "last_catch_at": last_ts,
    }


def _aggregate_serves(minutes: int) -> dict[str, Any]:
    """窗口内 serve_log 聚合（n_injections × endpoint）."""
    now = _dt.datetime.now(_dt.timezone.utc)
    serves = 0
    by_endpoint: dict[str, int] = {}
    last_ts: str | None = None
    for rec in _read_jsonl(_SERVES):
        ts = _parse_ts(rec.get("ts"))
        if not _in_window(ts, now, minutes):
            continue
        serves += 1
        ep = str(rec.get("endpoint") or "unknown")
        by_endpoint[ep] = by_endpoint.get(ep, 0) + 1
        ts_str = rec.get("ts")
        if isinstance(ts_str, str) and (last_ts is None or ts_str > last_ts):
            last_ts = ts_str
    return {
        "serves": serves,
        "by_endpoint": by_endpoint,
        "last_serve_at": last_ts,
    }


def _read_last_history() -> dict[str, Any] | None:
    """v1.3 · G30 · 读 history.jsonl 最后一条（append-on-change 去重用）."""
    if not _HISTORY_FILE.exists():
        return None
    try:
        with _HISTORY_FILE.open("rb") as f:
            # 简单版：读全量最后一行（history ≤ 365 · 文件小）
            lines = [ln.decode("utf-8-sig").strip() for ln in f.readlines() if ln.strip()]
            if not lines:
                return None
            try:
                return json.loads(lines[-1])
            except Exception:
                return None
    except Exception:
        return None


def _should_append_history(snap: dict[str, Any], last: dict[str, Any] | None, heartbeat_hours: float = 4.0) -> bool:
    """v1.3 · G30 · append-on-change OR 每 heartbeat_hours 一次心跳。"""
    if last is None:
        return True
    if str(last.get("verdict_v2")) != str(snap.get("verdict_v2")):
        return True
    last_ts = _parse_ts(last.get("computed_at"))
    now_ts = _parse_ts(snap.get("computed_at"))
    if last_ts is None or now_ts is None:
        return True
    return (now_ts - last_ts) >= _dt.timedelta(hours=heartbeat_hours)


def _append_history(snap: dict[str, Any], heartbeat_hours: float = 4.0) -> bool:
    """v1.3 · G30 · append-only 写历史 · 滚动截断 _HISTORY_MAX_RECORDS · 去重心跳。

    纪律：
      - append-only · 永不改旧行（即使截断也是整体重写但保留原顺序）
      - verdict_v2 档位 **不** 从这里读回去决策（防自我污染）
      - 记录字段裁剪：verdict_v2 · detector.verdict · catches/serves 计数
    """
    try:
        last = _read_last_history()
        if not _should_append_history(snap, last, heartbeat_hours=heartbeat_hours):
            return False
        _HISTORY_DIR.mkdir(parents=True, exist_ok=True)
        cw = snap.get("catches_window") or {}
        sw = snap.get("serves_window") or {}
        det = snap.get("detector") or {}
        trimmed = {
            "computed_at": snap.get("computed_at"),
            "verdict_v2": snap.get("verdict_v2"),
            "verdict_v2_rank": snap.get("verdict_v2_rank"),
            "detector_verdict": det.get("verdict"),
            "catches": int(cw.get("catches") or 0),
            "catches_high": int((cw.get("severity") or {}).get("high") or 0),
            "unique_ips": int(cw.get("unique_ips") or 0),
            "serves": int(sw.get("serves") or 0),
        }
        with _HISTORY_FILE.open("a", encoding="utf-8") as f:
            f.write(json.dumps(trimmed, ensure_ascii=False) + "\n")
        # 滚动截断（读全量 → 写末段）
        with _HISTORY_FILE.open("r", encoding="utf-8-sig") as f:
            lines = [ln for ln in f.readlines() if ln.strip()]
        if len(lines) > _HISTORY_MAX_RECORDS:
            tail = lines[-_HISTORY_MAX_RECORDS:]
            with _HISTORY_FILE.open("w", encoding="utf-8") as f:
                f.writelines(tail)
        return True
    except Exception:
        # 历史写失败 · 绝不影响主流程
        return False


def read_history(days: int = 30, limit: int | None = None) -> list[dict[str, Any]]:
    """v1.3 · G30 · 读最近 N 天历史时序（UI sparkline 用 · 只读）."""
    if not _HISTORY_FILE.exists():
        return []
    cutoff = _dt.datetime.now(_dt.timezone.utc) - _dt.timedelta(days=max(0, days))
    out: list[dict[str, Any]] = []
    for rec in _read_jsonl(_HISTORY_FILE):
        ts = _parse_ts(rec.get("computed_at"))
        if ts is None:
            continue
        if days > 0 and ts < cutoff:
            continue
        out.append(rec)
    if limit and limit > 0 and len(out) > limit:
        out = out[-limit:]
    return out


def _decide_verdict_v2(
    detector: dict[str, Any], catches: dict[str, Any], serves: dict[str, Any]
) -> tuple[str, list[dict[str, Any]]]:
    """四档合判 · 吐 verdict_v2 + 原因链（每步说明为什么升档）."""
    reasons: list[dict[str, Any]] = []

    det = detector.get("verdict", "quiet")
    c_total = int(catches.get("catches", 0))
    c_high = int((catches.get("severity") or {}).get("high", 0))
    uniq_ip = int(catches.get("unique_ips", 0))
    s_total = int(serves.get("serves", 0))

    # 从 quiet 起步 · 任何一条命中都升档
    verdict = "quiet"
    reasons.append({"level": "quiet", "rule": "baseline", "note": "三源皆无信号时的默认档位"})

    # → watchful
    if det == "watch":
        verdict = "watchful"
        reasons.append({"level": "watchful", "rule": "detector_watch", "note": "detector=watch · 单条可疑信号"})
    elif c_total >= 1 and c_high == 0:
        verdict = "watchful"
        reasons.append(
            {
                "level": "watchful",
                "rule": "catches_low_only",
                "note": f"窗口内 catches={c_total} · 无 high severity · 疑似自动化探测",
            }
        )
    elif s_total >= 1 and c_total == 0:
        # serve 有动作但没实际触陷 —— 说明爬虫拿到了伪能力但没踩诱饵 · 仍属 watchful
        verdict = "watchful"
        reasons.append(
            {
                "level": "watchful",
                "rule": "serves_without_catch",
                "note": f"窗口内 serves={s_total} · 爬虫解析了伪 capability 但未触诱饵",
            }
        )

    # → alarmed
    if det == "alert":
        verdict = "alarmed"
        reasons.append({"level": "alarmed", "rule": "detector_alert", "note": "detector=alert · ≥2 条可疑信号"})
    if c_high >= 1:
        verdict = "alarmed"
        reasons.append(
            {"level": "alarmed", "rule": "catches_high_1plus", "note": f"窗口内 high severity catches={c_high}"}
        )
    if uniq_ip >= 2:
        verdict = "alarmed"
        reasons.append(
            {"level": "alarmed", "rule": "multi_source_ip", "note": f"窗口内 unique_ips={uniq_ip} · 多源触陷"}
        )

    # → engaged
    if det == "engage":
        verdict = "engaged"
        reasons.append({"level": "engaged", "rule": "detector_engage", "note": "detector=engage · ≥3 条可疑信号"})
    if c_high >= 3:
        verdict = "engaged"
        reasons.append(
            {"level": "engaged", "rule": "catches_high_3plus", "note": f"窗口内 high severity catches={c_high}"}
        )
    if uniq_ip >= 3:
        verdict = "engaged"
        reasons.append({"level": "engaged", "rule": "multi_source_ip_3plus", "note": f"窗口内 unique_ips={uniq_ip}"})

    return verdict, reasons


def correlate(minutes: int = 24 * 60, persist_history: bool = False) -> dict[str, Any]:
    """对三源做多源合判 · 只读 · 永不改盘（业务数据）。

    v1.2 · G27：reasons 附上 reason_rule 反馈权重（agree/disagree/defer）· 仅影响展示排序 ·
    **绝不**影响 verdict_v2 档位决策（档位由硬规则决定 · detector 仍是 SSOT）。

    v1.3 · G30：`persist_history=True` 时 · 将本次合判结果 append 到
    `data/firewall/detection_correlation/history.jsonl`（append-on-change + 4h 心跳 · 滚动 ≤ 365）·
    仅作"历史时序留痕"· **绝不**回流影响当前 verdict_v2 决策。
    """
    now = _dt.datetime.now(_dt.timezone.utc)
    detector = _read_detector_verdict()
    catches = _aggregate_catches(minutes)
    serves = _aggregate_serves(minutes)
    verdict_v2, reasons = _decide_verdict_v2(detector, catches, serves)

    # v1.2 · G27 · 原因链权重叠加（只读反馈 · 不改档位决策）
    reasons_weighted = reasons
    try:
        from scripts.firewall import correlator_feedback as _cf  # type: ignore

        reasons_weighted = _cf.apply_weights_to_reasons(reasons)
    except Exception:
        # 反馈模块缺失不影响 verdict_v2 主逻辑
        pass

    snap = {
        "computed_at": now.isoformat().replace("+00:00", "Z"),
        "window_minutes": minutes,
        "verdict_v2": verdict_v2,
        "verdict_v2_rank": _VERDICT_V2_ORDER.index(verdict_v2),
        "detector": detector,
        "catches_window": catches,
        "serves_window": serves,
        "reasons": reasons,
        "reasons_weighted": reasons_weighted,
        "policy_note": "verdict_v2 仅建议 · detector 仍是 SSOT · 不触发任何武器 · 永不自动记账 · 反馈只影响原因链显示权重 · 绝不改档位决策",
    }

    # v1.3 · G30 · 历史时序 append-only（可选 · 仅 /situation 与 CLI 使用）
    if persist_history:
        try:
            appended = _append_history(snap)
            snap["history_appended"] = bool(appended)
        except Exception:
            snap["history_appended"] = False

    return snap


def _cli() -> int:
    ap = argparse.ArgumentParser(description="v1.1 · G24 · 检测多源合判（只读）")
    ap.add_argument("--minutes", type=int, default=24 * 60, help="窗口分钟数（默认 1440=24h）")
    ap.add_argument("--json", action="store_true", help="JSON 输出")
    ap.add_argument(
        "--persist-history",
        action="store_true",
        help="v1.3 · G30 · 写 history.jsonl（append-on-change + 4h 心跳 · ≤365）",
    )
    ap.add_argument("--show-history", type=int, default=0, help="v1.3 · G30 · 打印最近 N 天历史（不做合判）")
    args = ap.parse_args()

    if args.show_history > 0:
        hist = read_history(days=args.show_history)
        if args.json:
            print(json.dumps(hist, ensure_ascii=False, indent=2))
            return 0
        print(f"[history] last {args.show_history} days · {len(hist)} records")
        for rec in hist[-30:]:
            print(
                f"  {rec.get('computed_at')} · {rec.get('verdict_v2')} (det={rec.get('detector_verdict')}) · c={rec.get('catches')} s={rec.get('serves')}"
            )
        return 0

    snap = correlate(minutes=args.minutes, persist_history=args.persist_history)

    if args.json:
        print(json.dumps(snap, ensure_ascii=False, indent=2))
        return 0

    print(f"[verdict_v2] {snap['verdict_v2']} · window={snap['window_minutes']}min")
    print(f"  detector = {snap['detector'].get('verdict')} (present={snap['detector'].get('present')})")
    cw = snap["catches_window"]
    print(
        f"  catches  = {cw['catches']} (uniq_ip={cw['unique_ips']}) · H={cw['severity']['high']} M={cw['severity']['medium']} L={cw['severity']['low']}"
    )
    sw = snap["serves_window"]
    print(f"  serves   = {sw['serves']} · by_endpoint={sw['by_endpoint']}")
    print("  reasons:")
    for r in snap["reasons"]:
        print(f"    → [{r['level']}] {r['rule']}: {r['note']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(_cli())
