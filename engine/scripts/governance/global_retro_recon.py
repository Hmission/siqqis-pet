"""
Global retro recon writer.

Collects multi-source reconnaissance outputs, writes JSON/Markdown artifacts,
and supports cross-round readback for Pareto-oriented decisions.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
# Windows 管道/PowerShell 重定向下 stdout 回落 GBK，打印 ✅/❌/🔒/↔ 等字符即 UnicodeEncodeError；
# 本脚本判成败只信退出码 → 崩溃会把全绿伪装成失败（家规先例: safe_stage.py / hook_health.py /
# check_code_norms.py）。自含导入 + 异常不抛：补保护绝不反碎宿主脚本。
try:
    import sys as _siqqis_core_guard_sys
    for _siqqis_core_guard_s in (_siqqis_core_guard_sys.stdout, _siqqis_core_guard_sys.stderr):
        if hasattr(_siqqis_core_guard_s, "reconfigure"):
            _siqqis_core_guard_s.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

_NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
BASE_DIR = Path(__file__).resolve().parents[2]
_str_root = str(BASE_DIR)
if _str_root not in sys.path:
    sys.path.insert(0, _str_root)
DEFAULT_DATA_DIR = BASE_DIR / "data" / "governance" / "retro_runs"
# DOC_GOVERNANCE_SPEC §三.5（ADR-0365 §1.3）：docs/platform/retro_runs/ 是档案分区，
# 不入 git/INDEX/bundle、不承担第一读，且**后续新 retro 一律落 data/ 运行区，不再进 docs/**。
# 旧默认值仍写 docs/ → 每跑一次 return 自动复盘就往治理视野里塞一篇无 frontmatter 的裸 md，
# 被文档存量基线闸判为「新件违规」。故默认落点归位到运行区；确需写 docs 须显式 --md-dir。
DEFAULT_MD_DIR = DEFAULT_DATA_DIR


@dataclass
class CmdResult:
    command: list[str]
    exit_code: int
    stdout: str
    stderr: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "command": self.command,
            "exit_code": self.exit_code,
            "stdout": self.stdout,
            "stderr": self.stderr,
        }


def _safe_slug(text: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9_\-\u4e00-\u9fff]+", "-", text.strip())
    slug = slug.strip("-")
    return slug or "retro"


def _run_cmd(command: list[str], timeout_s: int = 30) -> CmdResult:
    proc = subprocess.run(
        command,
        cwd=str(BASE_DIR),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout_s,
        creationflags=_NO_WINDOW,
    )
    return CmdResult(command=command, exit_code=proc.returncode, stdout=proc.stdout, stderr=proc.stderr)


def _extract_first_json_block(raw: str) -> dict[str, Any] | None:
    start = raw.find("{")
    end = raw.rfind("}")
    if start == -1 or end == -1 or end <= start:
        return None
    try:
        return json.loads(raw[start : end + 1])
    except json.JSONDecodeError:
        return None


def _collect_commands(args: argparse.Namespace) -> list[list[str]]:
    commands: list[list[str]] = [
        ["python", "scripts/agent/cognitive_map.py", "--brief"],
        ["python", "scripts/search/project_search.py", "--pitfall", args.domain],
    ]
    for keyword in args.docs:
        commands.append(["python", "scripts/search/project_search.py", "--docs", keyword])
    for keyword in args.codes:
        commands.append(["python", "scripts/search/project_search.py", "--code", keyword])
    for chain in args.chains:
        commands.append(["python", "scripts/search/project_search.py", "--chain", chain])
    for symbol in args.impacts:
        commands.append(["python", "scripts/search/project_search.py", "--impact-code", symbol])
    return commands


def _load_recent_runs(data_dir: Path, topic: str, lookback: int) -> list[dict[str, Any]]:
    if lookback <= 0 or not data_dir.exists():
        return []
    files = sorted(data_dir.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    runs: list[dict[str, Any]] = []
    for path in files:
        try:
            item = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            continue
        run_topic = str(item.get("topic", ""))
        if topic and topic not in run_topic:
            continue
        runs.append(item)
        if len(runs) >= lookback:
            break
    return runs


def _derive_pareto(corpus: str, pitfall_ids: list[str]) -> list[dict[str, Any]]:
    buckets: dict[str, dict[str, Any]] = {
        "pipeline": {
            "keywords": ["pipeline", "连线", "兜底", "端口映射", "EXP-013", "EXP-014", "EXP-018", "EXP-019"],
            "weight": 3,
        },
        "router-sovereignty": {
            "keywords": ["主权", "activation-first", "agent-router", "EXP-023", "EXP-026"],
            "weight": 3,
        },
        "state-observability": {
            "keywords": ["stale", "告警", "治理分", "inbox", "口径", "health"],
            "weight": 2,
        },
        "memory-9d": {
            "keywords": ["9D", "短记忆", "lineage", "D5", "D6", "D7", "D8", "memory_bus"],
            "weight": 2,
        },
    }

    results: list[dict[str, Any]] = []
    for name, conf in buckets.items():
        hits = 0
        matched: list[str] = []
        for kw in conf["keywords"]:
            if kw in corpus:
                hits += 1
                matched.append(kw)
        extra = sum(1 for pid in pitfall_ids if pid in matched)
        score = hits * int(conf["weight"]) + extra * 2
        results.append({"bucket": name, "score": score, "hits": hits, "matched": matched})
    results.sort(key=lambda x: x["score"], reverse=True)
    return results


def _build_markdown(report: dict[str, Any]) -> str:
    lines = [
        "# 全局复盘侦察写盘",
        "",
        f"- 时间: {report['generated_at']}",
        f"- 主题: {report['topic']}",
        f"- 领域: {report['domain']}",
        "",
        "## 关键结论",
        f"- 治理分: {report.get('governance_score') if report.get('governance_score') is not None else 'unknown'}",
        f"- 高危伤疤: {', '.join(report.get('pitfall_ids', [])) or 'none'}",
        "",
        "## 帕累托候选",
    ]
    for item in report.get("pareto_candidates", [])[:3]:
        lines.append(
            f"- {item['bucket']}: score={item['score']} hits={item['hits']} matched={','.join(item['matched'])}"
        )
    lines.extend(["", "## 指令轨迹"])
    for cmd in report.get("commands", []):
        cmd_str = " ".join(cmd.get("command", []))
        mark = "" if cmd.get("exit_code") == 0 else " ⚠FAIL"
        lines.append(f"- `{cmd_str}` -> exit={cmd.get('exit_code')}{mark}")
    health = report.get("recon_health") or {}
    if health.get("commands_failed"):
        lines.append(
            f"- ⚠ 侦察断供: {health['commands_failed']}/{health.get('commands_total')} 条命令失败，报告数据可能不完整"
        )
    lines.extend(
        ["", "## 下一轮采样计划", "- 补充未覆盖链路", "- 对TOP1桶做根因闭环验证", "- 写入RETRO主文档并执行readback"]
    )
    return "\n".join(lines) + "\n"


def collect(args: argparse.Namespace) -> int:
    data_dir = Path(args.out_dir).resolve()
    md_dir = Path(args.md_dir).resolve()
    data_dir.mkdir(parents=True, exist_ok=True)
    md_dir.mkdir(parents=True, exist_ok=True)

    commands = _collect_commands(args)
    results = [_run_cmd(cmd, timeout_s=args.timeout) for cmd in commands]

    failed_results = [r for r in results if r.exit_code != 0]
    recon_health = {
        "commands_total": len(results),
        "commands_failed": len(failed_results),
        "failed_commands": [" ".join(r.command) for r in failed_results],
    }

    combined_stdout = "\n\n".join(r.stdout for r in results)
    pitfall_ids = sorted(set(re.findall(r"EXP-\d{3}", combined_stdout)))
    cognitive_obj = _extract_first_json_block(results[0].stdout) if results else None
    governance_score = None
    if cognitive_obj and isinstance(cognitive_obj, dict):
        governance_score = (cognitive_obj.get("governance") or {}).get("score")

    recent_runs = _load_recent_runs(data_dir, args.topic, args.lookback)
    historical_top = [
        run.get("pareto_candidates", [{}])[0].get("bucket") for run in recent_runs if run.get("pareto_candidates")
    ]

    pareto = _derive_pareto(combined_stdout, pitfall_ids)
    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "topic": args.topic,
        "domain": args.domain,
        "governance_score": governance_score,
        "pitfall_ids": pitfall_ids,
        "historical_top_buckets": historical_top,
        "recon_health": recon_health,
        "pareto_candidates": pareto,
        "commands": [r.to_dict() for r in results],
    }

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    slug = _safe_slug(args.topic)
    json_path = data_dir / f"{stamp}_{slug}.json"
    md_path = md_dir / f"{stamp}_{slug}.md"
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    md_path.write_text(_build_markdown(report), encoding="utf-8")

    retro_state_applied = None
    if getattr(args, "retro_state", "none") != "none":
        from scripts.agent.agent_router_maintenance_commands import persist_retrospective_state

        increment = args.retro_state == "increment"
        st = persist_retrospective_state(increment_count=increment)
        retro_state_applied = {
            "mode": args.retro_state,
            "last_retrospective": st.get("last_retrospective"),
            "retrospective_count": st.get("retrospective_count"),
        }

    out_payload: dict[str, Any] = {
        "ok": True,
        "action": "collect",
        "json": str(json_path.relative_to(BASE_DIR)).replace("\\", "/"),
        "markdown": str(md_path.relative_to(BASE_DIR)).replace("\\", "/"),
        "pareto_top": [x["bucket"] for x in pareto[:3]],
        "recon_health": recon_health,
    }
    if retro_state_applied is not None:
        out_payload["retro_state"] = retro_state_applied
    print(json.dumps(out_payload, ensure_ascii=False))
    return 0


def readback(args: argparse.Namespace) -> int:
    data_dir = Path(args.out_dir).resolve()
    runs = _load_recent_runs(data_dir, args.topic, args.last)
    if not runs:
        print(json.dumps({"ok": False, "action": "readback", "reason": "no_runs"}, ensure_ascii=False))
        return 1

    bucket_count: dict[str, int] = {}
    pitfall_count: dict[str, int] = {}
    for run in runs:
        for item in run.get("pareto_candidates", [])[:3]:
            bucket = item.get("bucket")
            if bucket:
                bucket_count[bucket] = bucket_count.get(bucket, 0) + 1
        for pid in run.get("pitfall_ids", []):
            pitfall_count[pid] = pitfall_count.get(pid, 0) + 1

    top_buckets = sorted(bucket_count.items(), key=lambda x: x[1], reverse=True)
    top_pitfalls = sorted(pitfall_count.items(), key=lambda x: x[1], reverse=True)
    payload = {
        "ok": True,
        "action": "readback",
        "topic": args.topic,
        "runs": len(runs),
        "top_buckets": top_buckets[:5],
        "top_pitfalls": top_pitfalls[:10],
    }
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Global retro recon writer")
    sub = parser.add_subparsers(dest="command", required=True)

    collect_cmd = sub.add_parser("collect", help="Run multi-source recon and persist artifacts")
    collect_cmd.add_argument("--topic", required=True, help="Retro topic")
    collect_cmd.add_argument("--domain", default="复盘", help="Pitfall domain")
    collect_cmd.add_argument("--docs", action="append", default=["9D", "治理"], help="project_search --docs keyword")
    collect_cmd.add_argument("--codes", action="append", default=[], help="project_search --code keyword")
    collect_cmd.add_argument("--chains", action="append", default=[], help="project_search --chain value")
    collect_cmd.add_argument("--impacts", action="append", default=[], help="project_search --impact-code symbol")
    collect_cmd.add_argument("--lookback", type=int, default=3, help="Historical runs to read before scoring")
    collect_cmd.add_argument("--timeout", type=int, default=30, help="Per-command timeout seconds")
    collect_cmd.add_argument("--out-dir", default=str(DEFAULT_DATA_DIR), help="JSON output directory")
    collect_cmd.add_argument("--md-dir", default=str(DEFAULT_MD_DIR), help="Markdown output directory")
    collect_cmd.add_argument(
        "--retro-state",
        choices=["none", "increment", "timestamp_only"],
        default="none",
        help="同步治理页「复盘状态」: increment=等同 retro-done(累计+1); timestamp_only=只刷新上次复盘时间; none=不写 king_evolution/retrospective_state.json",
    )
    collect_cmd.set_defaults(func=collect)

    readback_cmd = sub.add_parser("readback", help="Read recent runs and summarize repeated hotspots")
    readback_cmd.add_argument("--topic", default="", help="Filter by topic substring")
    readback_cmd.add_argument("--last", type=int, default=5, help="Read last N runs")
    readback_cmd.add_argument("--out-dir", default=str(DEFAULT_DATA_DIR), help="JSON run directory")
    readback_cmd.set_defaults(func=readback)

    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
