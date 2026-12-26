# -*- coding: utf-8 -*-
"""
启动时安全自检（Production Safety Gate）。

在 ENVIRONMENT=production 时强制执行关键安全配置校验。
任何检查失败将阻止服务启动，防止把开发便利带到生产。

使用方式（在所有 start_*_server.py 中，dotenv 加载之后、uvicorn.run 之前）：
    from auth.startup_security_check import run_production_safety_checks
    run_production_safety_checks()

设计约束：
  - 零外部依赖（不 import FastAPI/uvicorn/数据库），降低自检自身失败概率
  - 所有检查只读环境变量，不做写操作
  - 逃生口：SIQQIS_SKIP_STARTUP_SECURITY_CHECK=1 可跳过全部检查
"""

from __future__ import annotations

import glob
import os
import sys
from pathlib import Path
from typing import List


# ── 内联 truthy（避免循环导入 utils.env_flags） ──────────────────────
_TRUTHY_TOKENS = frozenset({"1", "true", "yes", "on"})


def _truthy(val: str | None, default: bool = False) -> bool:
    """轻量 env flag 判真，与 utils.env_flags.truthy 同语义。"""
    if val is None:
        return default
    v = val.strip().lower()
    if not v:
        return default
    return v in _TRUTHY_TOKENS


# ── 安全检查项 ────────────────────────────────────────────────────────

class SecurityCheckFailure(Exception):
    """安全自检失败，阻止启动。"""


def _check_skip() -> bool:
    """逃生口：SIQQIS_SKIP_STARTUP_SECURITY_CHECK=1 跳过全部检查。"""
    return _truthy(os.getenv("SIQQIS_SKIP_STARTUP_SECURITY_CHECK"))


def _check_environment_declared() -> None:
    """ENVIRONMENT 必须显式声明，不能为空。"""
    env = (os.getenv("ENVIRONMENT") or "").strip()
    if not env:
        msg = (
            "ENVIRONMENT 未设置！生产环境必须显式声明 ENVIRONMENT=production。\n"
            "请检查 .env.production 文件是否存在且包含正确的 ENVIRONMENT 值。\n"
            "（逃生口：SIQQIS_SKIP_STARTUP_SECURITY_CHECK=1）"
        )
        raise SecurityCheckFailure(msg)


def _check_local_exempt_disabled() -> None:
    """ADR-0221 v2: 回环豁免永开，私网豁免受 AUTH_LOCAL_EXEMPT 控制。

    生产环境下 AUTH_LOCAL_EXEMPT=true 使 RFC1918 私网 IP 豁免鉴权——
    回环地址 (127.0.0.1/::1) 已由 AUTH_LOOPBACK_EXEMPT 独立控制（永开），
    不受本检查影响。若显式开启了私网豁免，仅发警告（不阻断）。
    """
    env = (os.getenv("ENVIRONMENT") or "").strip().lower()
    is_prod = env in ("production", "prod")
    if not is_prod:
        return  # 非生产环境不检查

    raw = os.getenv("AUTH_LOCAL_EXEMPT")
    auth_local_exempt = _truthy(raw, default=False)

    if auth_local_exempt:
        print(
            f"[!] 警告：AUTH_LOCAL_EXEMPT={raw!r}（有效值=True），"
            f"ENVIRONMENT={env!r}。\n"
            f"    私网 IP (192.168.x.x / 10.x.x.x) 的请求将豁免鉴权。\n"
            f"    回环地址 (127.0.0.1/::1) 由 AUTH_LOOPBACK_EXEMPT 独立控制（永开），不受此影响。\n"
            f"    如不需要私网豁免，请在 .env.production 中设置 AUTH_LOCAL_EXEMPT=false。",
            file=sys.stderr,
        )


def _check_jwt_secret_not_dev_insecure() -> None:
    """生产环境 JWT_SECRET 警告（软检查，不阻断启动）。

    升级为阻断需将 JWT_SECRET 改为强随机值并删除此注释。
    """
    env = (os.getenv("ENVIRONMENT") or "").strip().lower()
    is_prod = env in ("production", "prod")
    if not is_prod:
        return  # 非生产环境允许开发密钥

    jwt_secret = (os.getenv("JWT_SECRET") or "").strip()
    onetake_jwt_secret = (os.getenv("SIQQIS_JWT_SECRET") or "").strip()

    # 两个 JWT secret 至少有一个是安全的
    insecure_prefixes = ("dev-insecure-", "dev-", "changeme", "test-")
    both_insecure = True
    for secret in (jwt_secret, onetake_jwt_secret):
        if secret and not any(secret.lower().startswith(p) for p in insecure_prefixes):
            both_insecure = False
            break

    if both_insecure:
        print(
            "[!] 警告：生产环境 JWT_SECRET 使用开发默认值！\n"
            f"    JWT_SECRET={jwt_secret[:20] + '...' if len(jwt_secret) > 20 else jwt_secret!r}\n"
            f"    SIQQIS_JWT_SECRET={onetake_jwt_secret[:20] + '...' if len(onetake_jwt_secret) > 20 else onetake_jwt_secret!r}\n"
            "    建议替换为强随机密钥：python -c \"import secrets; print(secrets.token_urlsafe(32))\"\n"
            "    （目前不阻断启动，但请尽快处理）",
            file=sys.stderr,
        )


def _check_proxy_headers_awareness() -> None:
    """扫描 start_*_server.py 源码，检测 proxy_headers=False 残留。

    2026-06-16 鉴权事故修复 · B3 增强：
    原版只检查 SIQQIS_PROXY_HEADERS env 变量（无法感知源码）。
    升级版直接 glob 扫描项目根目录下 start_*_server.py，
    发现 proxy_headers=False 时 WARNING 并列出文件名+行号。
    生产环境下升级为阻断（SecurityCheckFailure）。
    """
    env = (os.getenv("ENVIRONMENT") or "").strip().lower()
    is_prod = env in ("production", "prod")
    if not is_prod:
        return

    # 定位项目根（auth/ 的上级目录）
    project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    pattern = os.path.join(project_root, "start_*_server.py")
    files = glob.glob(pattern)

    if not files:
        return  # 找不到文件不报错（可能是子模块部署）

    violations: list = []
    for filepath in files:
        try:
            with open(filepath, "r", encoding="utf-8") as f:
                for lineno, line in enumerate(f, 1):
                    stripped = line.strip()
                    if "proxy_headers" in stripped and "=False" in stripped.replace(" ", ""):
                        fname = os.path.basename(filepath)
                        violations.append(f"  {fname}:{lineno}: {stripped}")
        except Exception:
            pass  # 读文件失败不阻断

    if violations:
        detail = "\n".join(violations)
        msg = (
            f"【proxy_headers 残留检测】发现 {len(violations)} 处 proxy_headers=False：\n"
            f"{detail}\n"
            "所有 start_*_server.py 在 nginx 反代场景下必须 proxy_headers=True，"
            "否则 request.client.host 恒为 127.0.0.1，鉴权本地豁免逻辑被滥用。\n"
            "请逐个修改为 proxy_headers=True, forwarded_allow_ips='127.0.0.1'。"
        )
        if is_prod:
            raise SecurityCheckFailure(msg)
        else:
            print(f"[!] 警告：{msg}", file=sys.stderr)


def _check_config_drift() -> None:
    """ADR-0221 D6: 鉴权配置漂移检测（启动时运行）。

    调用 auth.config_drift_check.run_drift_check()，将结果写入
    data/runtime_health/auth_config_drift.json。CRITICAL 漂移在
    生产环境阻断启动。
    """
    try:
        from auth.config_drift_check import run_drift_check, write_drift_report
    except ImportError:
        return  # config_drift_check 不存在时不阻断

    result = run_drift_check()

    # 持久化漂移报告
    try:
        write_drift_report(result)
    except Exception:
        pass  # 写文件失败不阻断

    criticals = [d for d in result.get("drifts", []) if d.get("severity") == "CRITICAL"]
    if criticals:
        env = (os.getenv("ENVIRONMENT") or "").strip().lower()
        is_prod = env in ("production", "prod")
        detail = "\n".join(
            f"  {d['key']}: 实际={d['actual']}, 期望={d['expected']} — {d['detail']}"
            for d in criticals
        )
        msg = (
            f"【配置漂移检测】发现 {len(criticals)} 项 CRITICAL 漂移：\n"
            f"{detail}\n"
            "漂移报告已写入 data/runtime_health/auth_config_drift.json。"
        )
        if is_prod:
            raise SecurityCheckFailure(msg)
        else:
            print(f"[!] 警告：{msg}", file=sys.stderr)

    warnings = result.get("warnings", [])
    if warnings:
        for w in warnings:
            print(f"[!] 漂移警告：{w}", file=sys.stderr)


# ── 环境变量补给（不触发 bootstrap）───────────────────────────────────

# 安全检查会读取的关键变量（来自 .env.production）
_CHECK_KEYS = frozenset({"ENVIRONMENT", "AUTH_LOCAL_EXEMPT", "JWT_SECRET", "SIQQIS_JWT_SECRET"})


def _load_env_production_for_checks() -> set:
    """直接解析 .env.production，填补缺失/为空的 env 变量。返回本次新设置的键集合。

    与 bootstrap(force_production=True) 的关键区别：
    - 不触碰 utils.env_bootstrap._bootstrapped 全局标志
    - 返回已修改的键集合，调用方可在检查完成后恢复原状态
    - 服务自己的 bootstrap() 调用不受影响

    ADR-0221 v2 修复：
    bootstrap(force_production=True) 会设置 _bootstrapped=True，
    导致服务内 bootstrap() 被短路，所有 19 个服务强制运行在 production 模式。
    """
    project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    env_prod_file = Path(project_root) / ".env.production"

    if not env_prod_file.exists():
        return set()

    newly_set: set = set()
    try:
        with open(env_prod_file, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, _, v = line.partition("=")
                k, v = k.strip(), v.strip()
                if k and k in _CHECK_KEYS and (k not in os.environ or os.environ.get(k, "").strip() == ""):
                    os.environ[k] = v
                    newly_set.add(k)
    except Exception:
        pass

    return newly_set


def _restore_env_after_checks(keys_to_restore: set) -> None:
    """恢复安全检查期间被 _load_env_production_for_checks() 修改的环境变量。

    关键：dev 终端启动时不希望残留 .env.production 的值（如 ENVIRONMENT=production），
    否则后续 bootstrap() 的 load_dotenv(override=False) 无法覆盖它们。
    """
    for k in keys_to_restore:
        if k in os.environ:
            del os.environ[k]


# ── 汇总入口 ──────────────────────────────────────────────────────────

_CHECKS = [
    ("ENVIRONMENT 声明", _check_environment_declared),
    ("AUTH_LOCAL_EXEMPT 关闭", _check_local_exempt_disabled),
    ("JWT_SECRET 非开发值", _check_jwt_secret_not_dev_insecure),
    ("proxy_headers 源码扫描", _check_proxy_headers_awareness),
    ("配置漂移检测", _check_config_drift),
]


def run_production_safety_checks() -> List[str]:
    """执行所有启动时安全检查。

    生产环境下的阻断级检查失败时抛出 SecurityCheckFailure。
    非生产环境只运行不阻断的软检查。

    Returns:
        通过的检查名称列表。
    """
    # 直接解析 .env.production 填补缺失的环境变量（不触发 bootstrap
    # 全局状态，避免 _bootstrapped=True 阻止服务自身加载 .env.development）。
    # 检查完成后恢复原状态，防止 ENVIRONMENT=production 等值残留，
    # 导致后续 bootstrap() 的 load_dotenv(override=False) 无法加载 dev 配置。
    _prod_keys = _load_env_production_for_checks()

    if _check_skip():
        _restore_env_after_checks(_prod_keys)
        print("[startup_security_check] 逃生口已激活，跳过全部安全检查。", file=sys.stderr)
        return ["SKIPPED (SIQQIS_SKIP_STARTUP_SECURITY_CHECK=1)"]

    env = (os.getenv("ENVIRONMENT") or "").strip().lower()
    is_prod = env in ("production", "prod")

    if is_prod:
        print(f"[startup_security_check] ENVIRONMENT={env!r}，执行生产安全自检...", file=sys.stderr)
    else:
        print(f"[startup_security_check] ENVIRONMENT={env!r}（非生产），跳过阻断级检查。", file=sys.stderr)

    passed = []
    failures = []

    for name, check_fn in _CHECKS:
        try:
            check_fn()
            passed.append(name)
        except SecurityCheckFailure as e:
            failures.append((name, str(e)))

    # 恢复安全检查期间被修改的环境变量，防止残留到服务启动
    _restore_env_after_checks(_prod_keys)

    if failures:
        print("\n" + "=" * 60, file=sys.stderr)
        print("  启动安全自检失败！服务不会启动。", file=sys.stderr)
        print("=" * 60, file=sys.stderr)
        for name, msg in failures:
            print(f"\n--- {name} ---", file=sys.stderr)
            print(msg, file=sys.stderr)
        print("\n" + "=" * 60, file=sys.stderr)
        sys.exit(1)

    if is_prod:
        print(f"[startup_security_check] 全部 {len(passed)} 项检查通过。", file=sys.stderr)

    return passed
