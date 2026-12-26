# -*- coding: utf-8 -*-
"""
鉴权配置漂移检测（Auth Config Drift Check）。

2026-06-16 鉴权事故修复 · C1 落地。
定期或按需检测鉴权相关环境变量是否漂移：
  - ENVIRONMENT 值是否预期
  - AUTH_LOCAL_EXEMPT 是否与 ENVIRONMENT 一致
  - JWT_SECRET 是否为开发值
  - proxy_headers 相关配置

使用方式：
    # 独立运行（可挂 cron / Task Scheduler）
    python -m auth.config_drift_check

    # 从代码中调用
    from auth.config_drift_check import run_drift_check
    result = run_drift_check()

输出：
  - data/runtime_health/auth_config_drift.json（漂移时写入）
  - 控制台输出漂移摘要
"""

from __future__ import annotations

import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Any, List


def _find_project_root() -> Path:
    """向上查找项目根（含 .env.production 的目录）。"""
    current = Path(__file__).resolve().parent
    for _ in range(5):
        if (current / ".env.production").exists():
            return current
        parent = current.parent
        if parent == current:
            break
        current = parent
    return Path(__file__).resolve().parent.parent


def _truthy(val: str | None, default: bool = False) -> bool:
    if val is None:
        return default
    v = val.strip().lower()
    if not v:
        return default
    return v in ("1", "true", "yes", "on")


def run_drift_check() -> Dict[str, Any]:
    """执行鉴权配置漂移检测，返回漂移报告。"""
    # ADR-0221 v2 修复：仅在 ENVIRONMENT 未设置时才调用 bootstrap()。
    # 当被 run_production_safety_checks() 调用时，环境变量已由
    # _load_env_production_for_checks() 设置，无需触发 bootstrap 全局状态。
    if not (os.getenv("ENVIRONMENT") or "").strip():
        try:
            from utils.env_bootstrap import bootstrap
            bootstrap(verbose=False)
        except Exception:
            pass

    env = (os.getenv("ENVIRONMENT") or "").strip().lower()
    is_prod = env in ("production", "prod")
    auth_local_exempt_raw = os.getenv("AUTH_LOCAL_EXEMPT")
    auth_local_exempt = _truthy(auth_local_exempt_raw, default=True)
    jwt_secret = (os.getenv("JWT_SECRET") or "").strip()

    drifts: List[Dict[str, str]] = []
    warnings: List[str] = []

    # ── 检查 1: ENVIRONMENT 必须显式声明 ──
    if not env:
        drifts.append({
            "key": "ENVIRONMENT",
            "actual": "(empty)",
            "expected": "production 或 testing",
            "severity": "CRITICAL",
            "detail": "ENVIRONMENT 未设置，auth/middleware.py 硬约束 (not _ENV_PROD) 默认为 True，"
                      "AUTH_LOCAL_EXEMPT 可能被绕过。",
        })

    # ── 检查 2: 生产环境下 AUTH_LOCAL_EXEMPT=true 是私网豁免开启（ADR-0221 v2 降级为 WARNING）──
    # 回环豁免已由 AUTH_LOOPBACK_EXEMPT 独立控制（永开），不影响本机管理员通道。
    # AUTH_LOCAL_EXEMPT=true 在 production 下会使 RFC1918 私网 IP 豁免鉴权，需注意。
    if is_prod and auth_local_exempt:
        warnings.append(
            f"ENVIRONMENT={env}（生产）但 AUTH_LOCAL_EXEMPT={auth_local_exempt_raw}（开启私网豁免）。"
            "本机回环 (127.0.0.1/::1) 由 AUTH_LOOPBACK_EXEMPT 独立控制（永开），不受影响。"
            "此设置使局域网内 RFC1918 私网 IP 也豁免鉴权——确认是预期行为。"
        )

    # ── 检查 3: 生产环境下 JWT_SECRET 不应为开发值 ──
    insecure_prefixes = ("dev-insecure-", "dev-", "changeme", "test-")
    if is_prod and jwt_secret and any(jwt_secret.lower().startswith(p) for p in insecure_prefixes):
        warnings.append(
            f"JWT_SECRET 使用开发默认值 ({jwt_secret[:20]}...)。"
            "建议替换为强随机密钥。"
        )

    # ── 检查 4: 非生产环境下 AUTH_LOCAL_EXEMPT 应该开启（防开发者被锁）──
    if not is_prod and not auth_local_exempt:
        warnings.append(
            f"ENVIRONMENT={env}（非生产）但 AUTH_LOCAL_EXEMPT=false。"
            "本地开发者可能需要执行 `python -m auth.dev_token` 获取 JWT，"
            "或将 AUTH_LOCAL_EXEMPT 改回 true。"
        )

    # ── 检查 5: proxy_headers 环境变量（如存在）──
    proxy_headers_env = os.getenv("SIQQIS_PROXY_HEADERS")
    if is_prod and proxy_headers_env is not None and not _truthy(proxy_headers_env):
        drifts.append({
            "key": "SIQQIS_PROXY_HEADERS",
            "actual": proxy_headers_env,
            "expected": "true 或未设置",
            "severity": "WARNING",
            "detail": "SIQQIS_PROXY_HEADERS=false 可能导致 nginx 反代后 client IP 丢失。",
        })

    result = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "environment": env or "(empty)",
        "is_production": is_prod,
        "drifts": drifts,
        "warnings": warnings,
        "healthy": len(drifts) == 0,
        "checks_run": 5,
    }

    return result


def write_drift_report(result: Dict[str, Any]) -> str:
    """将漂移报告写入 data/runtime_health/auth_config_drift.json。"""
    project_root = _find_project_root()
    health_dir = project_root / "data" / "runtime_health"
    health_dir.mkdir(parents=True, exist_ok=True)
    output_path = health_dir / "auth_config_drift.json"

    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)

    return str(output_path)


def main() -> None:
    result = run_drift_check()

    if result["drifts"]:
        print(f"[AUTH DRIFT] 发现 {len(result['drifts'])} 项配置漂移！", file=sys.stderr)
        for d in result["drifts"]:
            print(
                f"  [{d['severity']}] {d['key']}: "
                f"actual={d['actual']!r}, expected={d['expected']!r}",
                file=sys.stderr,
            )
            print(f"    → {d['detail']}", file=sys.stderr)

    if result["warnings"]:
        for w in result["warnings"]:
            print(f"  [WARN] {w}", file=sys.stderr)

    if result["healthy"]:
        print(f"[AUTH DRIFT] 全部 {result['checks_run']} 项检查通过 ✓")
    else:
        path = write_drift_report(result)
        print(f"[AUTH DRIFT] 报告已写入: {path}", file=sys.stderr)

    # 退出码：有 CRITICAL 漂移时返回 1（供 Task Scheduler 判断）
    has_critical = any(d["severity"] == "CRITICAL" for d in result["drifts"])
    sys.exit(1 if has_critical else 0)


if __name__ == "__main__":
    main()
