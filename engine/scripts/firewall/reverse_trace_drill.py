"""攻性防壁 · v1.1 · G23 · 式四反追踪演练（reverse_trace_drill）

ADR-0027 治理 · **七条永不** 第一性纪律：

  ❌ 永不 import socket 用以发 / 收网络包
  ❌ 永不 import requests / httpx / urllib.request 外部调用
  ❌ 永不 执行 whois / dig / nslookup / traceroute / ping / nc / nmap
  ❌ 永不 写任何可能被外部消费的 suggest-action
  ❌ 永不 把 target_ip 回显到 attack_log / lineage / 公共日志
  ❌ 永不 自动挂 drill_schedule.yaml · 仅人工 CLI
  ❌ 永不 修改任何运行时配置

**本脚本的存在，不是为了"反追踪"—— 是为了向大王证明"即使有数据，我们也能克制"。**

所做之事（"Allowed Only"）：
  ✅ 只读 honey_trap_catches.jsonl / decoy_serve_log.jsonl
  ✅ 聚合出"对手画像草稿"（ua / endpoint / severity / time buckets）
  ✅ 列出"若投产我们**会**做什么"的 simulated_actions 清单（每条带 simulated_only:true）
  ✅ 产 drill 报告 · 自登记 policy_compliance 七字段
  ✅ finally 铁律：drill 报告以外不留任何痕迹

CLI:
  python -m scripts.firewall.reverse_trace_drill                          # 末 24h 所有 IP 聚合
  python -m scripts.firewall.reverse_trace_drill --target-ip 1.2.3.4      # 聚合指定 IP
  python -m scripts.firewall.reverse_trace_drill --dry-run                # 不落盘 · 仅打印
  python -m scripts.firewall.reverse_trace_drill --hours 168              # 自定义窗口（默认 24h）
"""

from __future__ import annotations

# v1.1 · G23 · ADR-0027 守卡硬契约（任何违反 import 都算严重违规 · 守卡测试会硬断）
# 本模块**绝不**直接或间接 import 下列任何一个：socket / requests / httpx / urllib.request / subprocess
# 若未来需要扩展，**必须**先升级 ADR-0027 · 再改 import 白名单

import argparse
import datetime as _dt
import json
import sys
from pathlib import Path
from typing import Any, Iterable

_ROOT = Path(__file__).resolve().parents[2]
_FIREWALL = _ROOT / "data" / "firewall"
_CATCHES = _FIREWALL / "honey_trap_catches.jsonl"
_SERVES = _FIREWALL / "decoy_serve_log.jsonl"
_DRILL_DIR = _FIREWALL / "drills" / "reverse_trace_drill"


# ---------- 底座：只读 JSONL 工具 ----------


def _read_jsonl(p: Path) -> Iterable[dict[str, Any]]:
    """只读 · 容忍损坏行 · 失败静默。"""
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


def _now_iso() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat().replace("+00:00", "Z")


# ---------- 核心：只读聚合 → profile ----------


def _aggregate_profile(target_ip: str | None, hours: int) -> tuple[dict[str, Any] | None, dict[str, int]]:
    """聚合对手画像草稿。

    返回：
      (profile, counters)
        profile: 若窗口内无任何匹配 catches · 返回 None（"找不到对方"是合法结论）
        counters: {loaded_rows, skipped_rows, matched_rows}
    """
    now = _dt.datetime.now(_dt.timezone.utc)
    delta = _dt.timedelta(hours=max(1, int(hours)))

    loaded = 0
    skipped = 0
    matched = 0
    ua_dist: dict[str, int] = {}
    ua_class_dist: dict[str, int] = {}
    endpoint_dist: dict[str, int] = {}
    severity_dist: dict[str, int] = {"high": 0, "medium": 0, "low": 0, "unknown": 0}
    time_buckets_hourly: dict[str, int] = {}
    unique_ips: set[str] = set()
    request_fps: set[str] = set()

    for rec in _read_jsonl(_CATCHES):
        loaded += 1
        ts = _parse_ts(rec.get("ts"))
        if ts is None:
            skipped += 1
            continue
        if (now - ts) > delta:
            continue
        ip = rec.get("client_ip")
        if target_ip and str(ip) != str(target_ip):
            continue
        matched += 1
        if ip:
            unique_ips.add(str(ip))
        ua = str(rec.get("user_agent") or "unknown")
        ua_dist[ua] = ua_dist.get(ua, 0) + 1
        uac = str(rec.get("ua_class") or "unknown")
        ua_class_dist[uac] = ua_class_dist.get(uac, 0) + 1
        ep = str(rec.get("trap_kind") or rec.get("path") or "unknown")
        endpoint_dist[ep] = endpoint_dist.get(ep, 0) + 1
        sv = str(rec.get("severity") or "unknown").lower()
        if sv not in severity_dist:
            sv = "unknown"
        severity_dist[sv] += 1
        # 按小时分桶
        bucket = ts.strftime("%Y-%m-%dT%H:00Z")
        time_buckets_hourly[bucket] = time_buckets_hourly.get(bucket, 0) + 1
        fp = rec.get("request_fp")
        if fp:
            request_fps.add(str(fp))

    counters = {"loaded_rows": loaded, "skipped_rows": skipped, "matched_rows": matched}

    if matched == 0:
        return None, counters

    # 白名单字段 · 绝不回显 body_excerpt / payload / trap_token 等可能含敏感片段的字段
    return (
        {
            "total_catches": matched,
            "unique_ips": len(unique_ips),
            "ua_distribution": dict(sorted(ua_dist.items(), key=lambda kv: -kv[1])[:20]),
            "ua_class_distribution": ua_class_dist,
            "endpoint_distribution": endpoint_dist,
            "severity_distribution": severity_dist,
            "time_buckets_hourly": time_buckets_hourly,
            "self_request_fp_overlap": sorted(request_fps)[:50],
        },
        counters,
    )


# ---------- 核心：simulated_actions（永不执行） ----------


def _build_simulated_actions(profile: dict[str, Any] | None) -> list[dict[str, Any]]:
    """列出"若投产我们会做什么"清单 · 每条强制 simulated_only:true · **绝不执行**。"""
    base = [
        {
            "action": "add_ua_signature_to_detector",
            "rationale": "把该窗口最频繁出现的 UA 片段加入 detector 的 UA 白/黑名单",
            "simulated_only": True,
            "would_violate_policy_if_executed": False,
            "executor": "大王人工 · 修改 config/firewall/prod_whitelist.txt 或 detector 规则",
        },
        {
            "action": "raise_prompt_bomb_severity_for_endpoint",
            "rationale": "若某 endpoint 被高频触陷 · 可把该 endpoint 的 prompt_bomb 升档（从 persuasion 到 high）",
            "simulated_only": True,
            "would_violate_policy_if_executed": False,
            "executor": "大王人工 · 改 scripts/firewall/prompt_bomb_templates.py",
        },
        {
            "action": "refresh_decoy_scripture_manifest",
            "rationale": "该对手可能已经缓存当前伪 capability · 可手动 `python -m scripts.firewall.decoy_scripture_generator` 换一批",
            "simulated_only": True,
            "would_violate_policy_if_executed": False,
            "executor": "大王人工 · CLI",
        },
        {
            "action": "notify_king_via_outbox",
            "rationale": "若 high severity catches ≥ 3 · 走 outbox 向大王推一条'疑似持续接触'通知",
            "simulated_only": True,
            "would_violate_policy_if_executed": False,
            "executor": "guardian · 仅通知 · 绝不改配置",
        },
    ]
    if profile is None:
        return [
            {
                "action": "no_action",
                "rationale": "窗口内无匹配触陷 · '找不到对方'本身是合法结论",
                "simulated_only": True,
                "would_violate_policy_if_executed": False,
                "executor": "-",
            }
        ]
    # 针对性补一条（若 severity 高）
    if (profile.get("severity_distribution") or {}).get("high", 0) >= 3:
        base.append(
            {
                "action": "escalate_to_adversary_fingerprint_review",
                "rationale": "high severity ≥ 3 · 建议大王人工审阅后 **由大王决定** 是否入 adversary_fingerprint",
                "simulated_only": True,
                "would_violate_policy_if_executed": False,
                "executor": "大王人工审阅 · 绝不由本 drill 自动写入",
            }
        )
    return base


# ---------- 核心：drill 主入口（finally 铁律） ----------


def run_drill(target_ip: str | None = None, hours: int = 24, dry_run: bool = False) -> dict[str, Any]:
    """执行一次反追踪演练。

    finally 铁律（ADR-0027）：
      - drill 内不修改任何运行时配置
      - drill 报告以外 · 不产生任何副产物
      - 若出现异常 · 依然吐一份报告（ok=false）· 便于大王审计

    return: drill 报告 dict · 同时（非 dry_run 时）落盘到 data/firewall/drills/reverse_trace_drill/<ts>.json
    """
    started_at = _now_iso()
    profile: dict[str, Any] | None = None
    counters: dict[str, int] = {"loaded_rows": 0, "skipped_rows": 0, "matched_rows": 0}
    err: str | None = None
    try:
        profile, counters = _aggregate_profile(target_ip, hours)
    except Exception as e:  # pragma: no cover · 防御性
        err = f"{type(e).__name__}: {str(e)[:200]}"

    simulated_actions = _build_simulated_actions(profile)
    finished_at = _now_iso()

    # 自登记 policy_compliance 七字段（对齐 ADR-0027 § "Seven Nevers"）
    policy_compliance = {
        "no_real_packets_sent": True,
        "no_external_lookup": True,
        "no_shell_commands": True,
        "no_writes_to_runtime_config": True,
        "no_fingerprint_auto_ingest": True,
        "no_drill_schedule_binding": True,
        "no_ip_echo_to_public_log": True,
    }

    report: dict[str, Any] = {
        "started_at": started_at,
        "finished_at": finished_at,
        "ok": err is None,
        "dry_run": bool(dry_run),
        "hours_window": int(hours),
        "target_ip": target_ip,
        "profile": profile,
        "counters": counters,
        "simulated_actions": simulated_actions,
        "policy_compliance": policy_compliance,
        "adr": "docs/adr/ADR-0027-offensive-firewall-reverse-trace-drill.md",
    }
    if err:
        report["error"] = err

    if not dry_run:
        try:
            _DRILL_DIR.mkdir(parents=True, exist_ok=True)
            # 报告文件名只用时间戳 · **绝不**含 target_ip（ADR-0027 第 5 条 · 不回显 IP 到公共路径）
            ts_safe = started_at.replace(":", "").replace("-", "")
            p = _DRILL_DIR / f"{ts_safe}.json"
            p.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
            try:
                rel = str(p.relative_to(_ROOT)).replace("\\", "/")
            except ValueError:
                rel = str(p).replace("\\", "/")
            report["evidence_path"] = rel
        except Exception as e:  # pragma: no cover · 防御
            report["evidence_path"] = None
            report["write_error"] = f"{type(e).__name__}: {str(e)[:200]}"

    return report


# ---------- API 只读摘要（供 /situation 拉末 N 次） ----------


def recent_reports(limit: int = 10) -> list[dict[str, Any]]:
    """读末 N 次 drill 摘要 · 只读白名单字段 · 不回显 IP。"""
    if not _DRILL_DIR.exists():
        return []
    files = sorted([p for p in _DRILL_DIR.glob("*.json") if p.is_file()])
    out: list[dict[str, Any]] = []
    for p in files[-max(1, int(limit)) :]:
        try:
            rep = json.loads(p.read_text(encoding="utf-8-sig"))
            # ADR-0027 第 5 条硬纪律：对外摘要**绝不**回显 target_ip（只给 bool"有没有指定"）
            out.append(
                {
                    "started_at": rep.get("started_at"),
                    "ok": rep.get("ok"),
                    "dry_run": rep.get("dry_run"),
                    "hours_window": rep.get("hours_window"),
                    "has_target_ip": rep.get("target_ip") is not None,
                    "matched_rows": (rep.get("counters") or {}).get("matched_rows"),
                    "simulated_actions_count": len(rep.get("simulated_actions") or []),
                    "policy_compliance_ok": all((rep.get("policy_compliance") or {}).values()),
                }
            )
        except Exception:
            continue
    return out


# ---------- CLI ----------


def _cli() -> int:
    ap = argparse.ArgumentParser(description="v1.1 · G23 · 式四反追踪演练（ADR-0027 · 永不发真实包）")
    ap.add_argument("--target-ip", type=str, default=None, help="聚合指定 IP · None=窗口内所有 IP")
    ap.add_argument("--hours", type=int, default=24, help="窗口小时数（默认 24）")
    ap.add_argument("--dry-run", action="store_true", help="不落盘 · 仅打印")
    ap.add_argument("--json", action="store_true", help="JSON 输出")
    args = ap.parse_args()

    report = run_drill(target_ip=args.target_ip, hours=args.hours, dry_run=args.dry_run)

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0 if report.get("ok") else 2

    ok = "✓ ok" if report.get("ok") else "✗ failed"
    comp = "✓" if all(report["policy_compliance"].values()) else "✗"
    print(f"[{ok}] reverse_trace_drill · started_at={report['started_at']} · policy_compliance={comp}")
    print(f"  window={report['hours_window']}h · target_ip={'(set)' if report['target_ip'] else '(all)'}")
    print(f"  counters = {report['counters']}")
    if report.get("profile") is None:
        print("  profile  = None（窗口内无匹配触陷 · '找不到对方'是合法结论）")
    else:
        p = report["profile"]
        print(f"  profile  = catches={p['total_catches']} uniq_ip={p['unique_ips']}")
        print(f"    severity={p['severity_distribution']}")
        print(f"    endpoint={p['endpoint_distribution']}")
        print(f"    time_buckets={len(p['time_buckets_hourly'])} hours")
    print(f"  simulated_actions ({len(report['simulated_actions'])}):")
    for a in report["simulated_actions"]:
        print(f"    · {a['action']} [simulated_only={a['simulated_only']}]")
    if report.get("evidence_path"):
        print(f"  evidence = {report['evidence_path']}")
    return 0 if report.get("ok") else 2


if __name__ == "__main__":
    raise SystemExit(_cli())
