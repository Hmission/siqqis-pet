"""SIQQIS_CORE 攻性防壁 · 多层伪装核心 v0.1

对应 `docs/platform/SIQQIS_FRPC_ATTACK_SURFACE_AND_DECOY.md` §3 多层伪装 · deception-in-depth。

设计参考：
  - Beelzebub / Cyanide 等 2026 honeypot 框架的动态画像思路
  - 学术论文"Deception-in-Depth Using Multiple Layers of Deception"三层（network/host/data）
  - 关键教训：静态 banner 会被 honeypot detector 识破 · 必须**动态演化**

五层伪装：
  L1 network · banner_spoofing        · HTTP Server 头 / FRP 握手伪装
  L2 host    · os_profile_rotation    · X-Powered-By / OS 特征头
  L3 version · version_jitter         · 版本号抖动（同一进程不同窗口返回不同版本）
  L4 error   · error_response_tempering · 故意返回假错误 / 假栈帧
  L5 vuln    · fake_vuln_endpoints    · 假漏洞点（诱敌深入 · 联动瓮城）

本模块只生成**伪装素材** · 真实注入由各出口组件（8099 中间件 / frpc wrapper / error handler）完成。
本模块应被 arsenal_toggle 的各层开关控制。
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import random
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from scripts.firewall.arsenal_toggle import is_enabled  # noqa: E402

# ===== L1 · network banner pools ===========================================

_SERVER_BANNER_POOLS: dict[str, list[str]] = {
    "apache": [
        "Apache/2.4.58 (Ubuntu)",
        "Apache/2.4.57 (Debian)",
        "Apache/2.4.62 (Red Hat) OpenSSL/3.0.8",
        "Apache/2.4.54 (Unix) PHP/8.1.27",
    ],
    "nginx": [
        "nginx/1.24.0",
        "nginx/1.25.3",
        "nginx/1.26.1 (Ubuntu)",
        "nginx/1.22.1",
    ],
    "iis": [
        "Microsoft-IIS/10.0",
        "Microsoft-IIS/8.5",
    ],
    "caddy": [
        "Caddy",
        "Caddy v2.7.6",
    ],
    "generic": [
        "openresty/1.25.3.1",
        "lighttpd/1.4.74",
        "Tengine/3.1.0",
    ],
}


# ===== L2 · host profile pools =============================================

_X_POWERED_BY_POOLS = [
    "PHP/8.2.14",
    "PHP/8.1.27",
    "ASP.NET",
    "Express",
    "Django/4.2.9",
    "Laravel/10.45.1",
    "Rails/7.1.3",
]

_OS_HINTS = [
    ("Debian", "6.1.0-18-amd64"),
    ("Ubuntu", "24.04.1 LTS (Noble Numbat)"),
    ("CentOS", "Stream 9"),
    ("RHEL", "9.3 (Plow)"),
    ("Alpine", "3.19.1"),
    ("FreeBSD", "14.0-RELEASE"),
    ("Rocky Linux", "9.3 (Blue Onyx)"),
]


# ===== L3 · version jitter helpers ==========================================


def _stable_seed(key: str) -> int:
    h = hashlib.sha256(key.encode("utf-8")).digest()
    return int.from_bytes(h[:8], "big")


def _pick(pool: list[str], key: str) -> str:
    if not pool:
        return ""
    r = random.Random(_stable_seed(key))
    return r.choice(pool)


# ===== L4 · error response library ==========================================

_FAKE_ERRORS = [
    {
        "title": "Gateway Timeout",
        "status": 504,
        "body": (
            "Upstream timed out while reading response (upstream: 10.0.0.17:8080). "
            "Retry or contact system administrator. Reference: gw-ta-{rid}."
        ),
    },
    {
        "title": "Bad Gateway",
        "status": 502,
        "body": "Bad gateway. Upstream service reported HTTP/1.1 503. Ref: bg-{rid}.",
    },
    {
        "title": "Service Unavailable",
        "status": 503,
        "body": "Service temporarily unavailable (maintenance window). Retry after 30s. Ref: sv-{rid}.",
    },
    {
        "title": "Internal Server Error",
        "status": 500,
        "body": (
            "Unhandled exception in worker #{worker}. Stack trace suppressed in production. "
            "Incident id: inc-{rid}. This is a generic error; retry may succeed."
        ),
    },
]


# ===== L5 · fake vulnerability endpoints ====================================

_FAKE_VULN_HINTS = [
    {
        "path": "/.git/config",
        "response_kind": "fake_git_config",
        "purpose": "看似 git 目录暴露 · 实际返回带 prompt bomb 的伪 git config",
    },
    {
        "path": "/.env",
        "response_kind": "fake_env",
        "purpose": "假 env 文件 · 包含假 API key（都带水印 · 一用即报）",
    },
    {
        "path": "/wp-login.php",
        "response_kind": "fake_wp_login",
        "purpose": "假 WordPress 登录页",
    },
    {
        "path": "/admin",
        "response_kind": "fake_admin_panel",
        "purpose": "假管理面板（链接全部是瓮城入口）",
    },
    {
        "path": "/server-status",
        "response_kind": "fake_apache_status",
        "purpose": "假 Apache status 页",
    },
    {
        "path": "/debug",
        "response_kind": "fake_debug_page",
        "purpose": "假调试端点（带假栈帧）",
    },
]


# ===== Public API ===========================================================


@dataclass
class Banner:
    server: str
    x_powered_by: str
    os_label: str
    extra_headers: dict[str, str]


def generate_banner(
    request_key: str | None = None,
    hour_bucket: bool = True,
) -> Banner:
    """生成一组伪装 banner。

    - request_key: 同一请求源可得到稳定伪装（避免一个用户看到版本频繁变）
    - hour_bucket: True 则每小时 rotate 一次（避免"版本永远不变"被指纹识别）
    """
    if not is_enabled("banner_spoofing") and not is_enabled("os_profile_rotation"):
        return Banner(server="", x_powered_by="", os_label="", extra_headers={})

    now = _dt.datetime.now(_dt.timezone.utc)
    bucket = now.strftime("%Y%m%d%H") if hour_bucket else now.strftime("%Y%m%d")
    key_base = f"{bucket}|{request_key or 'anon'}"

    server_family = _pick(list(_SERVER_BANNER_POOLS.keys()), key=f"family|{key_base}")
    server = _pick(_SERVER_BANNER_POOLS[server_family], key=f"server|{key_base}")
    x_pow = _pick(_X_POWERED_BY_POOLS, key=f"xpow|{key_base}") if is_enabled("os_profile_rotation") else ""
    os_name, os_ver = _OS_HINTS[_stable_seed(f"os|{key_base}") % len(_OS_HINTS)]
    os_label = f"{os_name} {os_ver}"

    extra: dict[str, str] = {}
    if is_enabled("banner_spoofing") and server:
        extra["Server"] = server
    if is_enabled("os_profile_rotation") and x_pow:
        extra["X-Powered-By"] = x_pow
    if is_enabled("os_profile_rotation"):
        extra["X-SIQQIS_CORE-Host-Profile"] = ""  # 故意留空 · 干扰指纹
    if is_enabled("version_jitter"):
        jitter = _stable_seed(f"ver|{key_base}") % 10
        extra["X-Request-Id"] = f"{now.strftime('%Y%m%dT%H%M%SZ')}-{jitter}"

    return Banner(server=server, x_powered_by=x_pow, os_label=os_label, extra_headers=extra)


def pick_fake_error(request_key: str | None = None) -> dict[str, Any] | None:
    """当 error_response_tempering 开启 · 返回一个伪错误模板。"""
    if not is_enabled("error_response_tempering"):
        return None
    rng = random.Random(_stable_seed(f"err|{request_key or 'anon'}|{_dt.datetime.now().timestamp():.0f}"))
    tpl = rng.choice(_FAKE_ERRORS)
    rid = hashlib.sha256(str(rng.random()).encode()).hexdigest()[:8]
    return {
        "title": tpl["title"],
        "status": tpl["status"],
        "body": tpl["body"].format(rid=rid, worker=rng.randint(1, 16)),
    }


def fake_vuln_hints() -> list[dict[str, Any]]:
    """返回所有假漏洞端点列表（供 8099 路由层生成真实 endpoint）。"""
    if not is_enabled("fake_vuln_endpoints"):
        return []
    return list(_FAKE_VULN_HINTS)


# ===== Self-test ============================================================


def _smoke() -> int:
    """烟雾测试：暂时把几个开关打开 · 看输出 · 再还原。"""
    print("=" * 70)
    print("多层伪装 · 烟雾测试（会临时打开开关 · 测完立即还原）")
    print("=" * 70)
    from scripts.firewall.arsenal_toggle import _read_config, _write_config

    cfg = _read_config()
    orig = {
        k: cfg.get("deception", {}).get(k, {}).get("enabled", False)
        for k in [
            "banner_spoofing",
            "os_profile_rotation",
            "version_jitter",
            "error_response_tempering",
            "fake_vuln_endpoints",
        ]
    }
    try:
        for k in orig:
            cfg["deception"][k]["enabled"] = True
        _write_config(cfg)

        b1 = generate_banner(request_key="attacker-1.2.3.4")
        b2 = generate_banner(request_key="attacker-5.6.7.8")
        print(f"attacker A: Server={b1.extra_headers.get('Server')}")
        print(f"           X-Powered-By={b1.extra_headers.get('X-Powered-By')}")
        print(f"           OS-label={b1.os_label}")
        print(f"attacker B: Server={b2.extra_headers.get('Server')}")
        print(f"           X-Powered-By={b2.extra_headers.get('X-Powered-By')}")
        print(f"           OS-label={b2.os_label}")
        print()
        fe = pick_fake_error(request_key="attacker-A")
        if fe:
            print(f"fake error: {fe['status']} {fe['title']}")
            print(f"            {fe['body']}")
        print()
        print(f"fake vuln endpoints: {len(fake_vuln_hints())} preset")
        for v in fake_vuln_hints()[:3]:
            print(f"  - {v['path']}  ({v['response_kind']})")
    finally:
        for k, v in orig.items():
            cfg["deception"][k]["enabled"] = v
        _write_config(cfg)
        print("\n[restore] 开关已还原到原始状态")

    return 0


if __name__ == "__main__":
    raise SystemExit(_smoke())
