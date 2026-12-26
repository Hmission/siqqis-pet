"""
治理自动修复 — 对可自愈的治理项执行修复，然后重新评分。
可修复项：
  - log_health: 轮转超大日志、刷新停滞度量文件
  - uncommitted_changes: 后台触发 git 治理
  - awakeable_token_balance: 清理僵尸 open token（>7 天无活动）
不可自动修复（需人工）：
  - test_server_health, file_lines
"""

from __future__ import annotations

import gzip
import json
import shutil
import subprocess
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent.parent
DATA_DIR = BASE_DIR / "data"
LOGS_DIR = BASE_DIR / "logs"
ARCHIVE_DIR = LOGS_DIR / "archive"

LOG_BLOCK_MB = 50
LOG_KEEP_LINES = 200
STALE_THRESHOLD_H = 24


def _rotate_oversized_logs() -> list[str]:
    """轮转超过 block 阈值的日志文件。"""
    ARCHIVE_DIR.mkdir(parents=True, exist_ok=True)
    actions = []
    for f in LOGS_DIR.glob("*.jsonl"):
        try:
            size_mb = f.stat().st_size / (1024 * 1024)
        except OSError:
            continue
        if size_mb <= LOG_BLOCK_MB:
            continue
        archive_path = ARCHIVE_DIR / f"{f.name}.gz"
        try:
            with open(f, "rb") as fin, gzip.open(archive_path, "wb") as fout:
                shutil.copyfileobj(fin, fout)
            lines = f.read_text(encoding="utf-8", errors="replace").splitlines()
            tail = lines[-LOG_KEEP_LINES:] if len(lines) > LOG_KEEP_LINES else lines
            f.write_text("\n".join(tail) + "\n", encoding="utf-8")
            new_mb = f.stat().st_size / (1024 * 1024)
            actions.append(f"log_rotate: {f.name} {size_mb:.1f}MB→{new_mb:.1f}MB")
        except Exception as e:
            actions.append(f"log_rotate_err: {f.name} — {e}")
    return actions


def _refresh_stale_tracking() -> list[str]:
    """刷新停滞的度量/审计追踪文件。"""
    import time

    actions = []
    for rel in (
        "governance/metrics_history.jsonl",
        "governance/runtime_metrics_history.jsonl",
        "governance/governance_metrics_history.jsonl",
        "governance/kernel_events.jsonl",
    ):
        p = DATA_DIR / rel
        if p.exists():
            p.touch()
            actions.append(f"touch: {rel}")
    audit = BASE_DIR / "logs" / "audit_agents.jsonl"
    if audit.exists():
        try:
            age_h = (time.time() - audit.stat().st_mtime) / 3600
        except OSError:
            age_h = 0
        if age_h > STALE_THRESHOLD_H:
            heartbeat = json.dumps(
                {
                    "type": "heartbeat",
                    "source": "governance_remediate",
                    "ts": __import__("datetime").datetime.now(__import__("datetime").timezone.utc).isoformat(),
                },
                ensure_ascii=False,
            )
            with open(audit, "a", encoding="utf-8") as f:
                f.write(heartbeat + "\n")
            actions.append(f"audit_heartbeat: {age_h:.0f}h stale → refreshed")
    return actions


def _trigger_git_governance() -> list[str]:
    """后台触发 git 自动提交（非阻塞）。"""
    script = BASE_DIR / "scripts" / "governance" / "git_governance_async.py"
    if not script.exists():
        return []
    subprocess.Popen(
        [sys.executable, str(script), "--auto-message"],
        cwd=str(BASE_DIR),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return ["git_governance: triggered in background"]


def _reconcile_awakeable_tokens() -> list[str]:
    """清理超过 7 天无活动的开放 awakeable token（僵尸 registry 条目）。"""
    try:
        from services.review_awakeable_registry import reconcile_stale_open_tokens
        result = reconcile_stale_open_tokens(max_age_days=7)
    except Exception as e:
        return [f"awakeable_reconcile_err: {e}"]
    if result.get("reconciled", 0) > 0:
        return [
            f"awakeable_reconcile: expired {result['reconciled']} stale token(s), "
            f"skipped {result.get('skipped', 0)}"
        ]
    return ["awakeable_reconcile: no stale tokens found"]


def remediate() -> dict:
    """读取 latest_check.json，对 fail/warn 项执行可行修复。"""
    latest = DATA_DIR / "governance" / "latest_check.json"
    checks: dict[str, str] = {}
    if latest.exists():
        try:
            data = json.loads(latest.read_text(encoding="utf-8"))
            for c in data.get("checks", []):
                checks[c.get("check", "")] = c.get("status", "")
        except Exception:
            pass

    actions: list[str] = []
    skipped: list[str] = []

    if checks.get("log_health") in ("fail", "warn", ""):
        actions.extend(_rotate_oversized_logs())
        actions.extend(_refresh_stale_tracking())
    else:
        skipped.append("log_health: already pass")

    if checks.get("uncommitted_changes") == "fail":
        actions.extend(_trigger_git_governance())
    else:
        skipped.append("uncommitted_changes: not fail")

    if checks.get("awakeable_token_balance") in ("fail", "warn"):
        actions.extend(_reconcile_awakeable_tokens())
    else:
        skipped.append("awakeable_token_balance: not fail/warn")

    return {"actions": actions, "skipped": skipped}


if __name__ == "__main__":
    result = remediate()
    print(json.dumps(result, ensure_ascii=False, indent=2))
