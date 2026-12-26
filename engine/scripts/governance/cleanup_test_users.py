"""
测试夹具用户清理 · Test Fixture User Cleanup

锚定:
    大王 2026-04-20 指令: "把你测试新建的这些用户删掉，只保留我们原本真实用户，
    以后测试用的测试完都删掉，不然库会越来越脏。"

为什么要这个脚本:
    e2e/smoke/probe 测试留下大量形如 `alice_e2e_<hex>` / `admin_e2e_<hex>` /
    `smoke_<hex>` / `*_sync_probe` 的夹具账户 · 这些账户在用户管理页一字排开,
    视觉污染且产生合规/审计噪声。人工一条条删易错, 因此固化为带识别规则的脚本。

识别规则 (只有同时满足"匹配任一模式 + 非管理员 + 无真实邮箱域"才标记为可删):
    MODE A 命名模式:
      - `*_e2e_<8+hex>`                      → e2e 测试夹具
      - `^smoke_`                            → smoke 测试夹具
      - `.*_sync_probe$` / `.*_probe$`       → 状态探针夹具
      - `^g_admin_e2e_`, `^admin_e2e_`, ... 等 e2e 前缀
    MODE B 邮箱域兜底:
      - `@x.com` / `@example.com` / `@test.local` 认为非真实邮箱

白名单 (永不删除):
    - 'alice' 单字母/常用 fixture 名但邮箱在 @example.com 时需要大王确认,
      默认标记为 REQUIRE_CONFIRM 不自动删。

安全护栏:
    - 默认 dry-run (--apply 才真删)
    - 删除走 API (软删 deleted_at) · 不直接改 DB / JSON
    - 保留详尽审计输出

SSOT:
    docs/platform/TEST_FIXTURE_CLEANUP_SOP.md (本次同批交付)
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.request
import urllib.error
from pathlib import Path
from typing import List, Dict, Any, Tuple

DEFAULT_BASE = "http://127.0.0.1:8001"
DEFAULT_PATH_HASH_FILE = Path("config/management_path.json")
DEFAULT_TOKEN_FILE = Path("config/system_token.txt")

# ── 识别规则 ────────────────────────────────────────────────────────────
FIXTURE_USERNAME_PATTERNS = [
    re.compile(r"_e2e_[0-9a-f]{6,}$", re.IGNORECASE),
    re.compile(r"^smoke_[0-9a-f]+", re.IGNORECASE),
    re.compile(r"_sync_probe$", re.IGNORECASE),
    re.compile(r"_probe$", re.IGNORECASE),
    re.compile(r"^g_admin_e2e_", re.IGNORECASE),
    re.compile(r"^admin_e2e_", re.IGNORECASE),
    re.compile(r"^tm_admin_e2e_", re.IGNORECASE),
    re.compile(r"^dup_e2e_", re.IGNORECASE),
    re.compile(r"^bob_e2e_", re.IGNORECASE),
    re.compile(r"^alice_e2e_", re.IGNORECASE),
    re.compile(r"^carol_e2e_", re.IGNORECASE),
]

FIXTURE_EMAIL_DOMAINS = {"x.com", "test.local"}

# 邮箱在 example.com 但用户名不匹配显式 fixture 规则的 → 需人工确认
CONFIRM_EMAIL_DOMAINS = {"example.com"}

# 真实用户的邮箱域名 (识别后跳过)
REAL_EMAIL_DOMAINS = {"zensign.cn", "localhost"}


def _classify(u: Dict[str, Any]) -> Tuple[str, str]:
    """
    返回 (verdict, reason):
      - "delete"   : 可安全删除
      - "confirm"  : 需大王确认后才删
      - "keep"     : 真实用户/保护对象, 不动
    """
    username = str(u.get("username") or u.get("user_id") or "")
    email = str(u.get("email") or "")
    role = str(u.get("role") or "")
    email_domain = email.split("@", 1)[1].lower() if "@" in email else ""

    # 护栏: 管理员绝不自动删 (避免"删掉唯一管理员"风险)
    if role.lower() == "admin":
        return ("keep", f"角色=admin · 受保护")

    # 真实邮箱域直接保留
    if email_domain in REAL_EMAIL_DOMAINS:
        return ("keep", f"邮箱域 @{email_domain} 为真实域")

    # 命名模式匹配 → 删除
    for pat in FIXTURE_USERNAME_PATTERNS:
        if pat.search(username):
            return ("delete", f"用户名匹配 fixture 规则: {pat.pattern}")

    # 邮箱在 x.com / test.local → 删除
    if email_domain in FIXTURE_EMAIL_DOMAINS:
        return ("delete", f"邮箱域 @{email_domain} 为测试域")

    # 邮箱在 example.com 但名字不匹配显式 fixture → 需人工确认
    if email_domain in CONFIRM_EMAIL_DOMAINS:
        return ("confirm", f"邮箱域 @{email_domain} · 需大王确认")

    return ("keep", "无匹配规则 · 默认保留")


def _load_defaults() -> Tuple[str, str]:
    """从本地配置文件加载 path_hash 与 system token。"""
    path_hash = ""
    token = ""
    if DEFAULT_PATH_HASH_FILE.exists():
        try:
            path_hash = json.loads(DEFAULT_PATH_HASH_FILE.read_text(encoding="utf-8")).get("path_hash", "")
        except Exception:
            pass
    if DEFAULT_TOKEN_FILE.exists():
        try:
            token = DEFAULT_TOKEN_FILE.read_text(encoding="utf-8").strip()
        except Exception:
            pass
    return path_hash, token


def _http(method: str, url: str, token: str) -> Tuple[int, Any]:
    req = urllib.request.Request(url, method=method)
    req.add_header("X-System-Token", token)
    req.add_header("Accept", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            body = resp.read().decode("utf-8", errors="replace")
            try:
                return resp.getcode(), json.loads(body)
            except json.JSONDecodeError:
                return resp.getcode(), {"raw": body}
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace")
        return e.code, {"error": body}


def main() -> int:
    ap = argparse.ArgumentParser(description="测试夹具用户清理 · dry-run 默认")
    ap.add_argument("--base", default=DEFAULT_BASE, help="server base URL")
    ap.add_argument("--path-hash", default=None, help="override management path hash")
    ap.add_argument("--token", default=None, help="override X-System-Token")
    ap.add_argument("--apply", action="store_true", help="真删; 默认 dry-run")
    ap.add_argument("--include-confirm", action="store_true", help="一并删除标记为 confirm 的用户 (大王手动确认后使用)")
    args = ap.parse_args()

    path_hash_default, token_default = _load_defaults()
    path_hash = args.path_hash or path_hash_default
    token = args.token or token_default
    if not path_hash or not token:
        print(
            "[ERR] 缺少 path_hash 或 system token · 请确保 "
            "config/management_path.json 与 config/system_token.txt 存在",
            file=sys.stderr,
        )
        return 2

    users_url = f"{args.base.rstrip('/')}/api/admin/users?limit=500"
    req = urllib.request.Request(users_url)
    req.add_header("X-System-Token", token)
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            data = json.loads(r.read().decode("utf-8"))
    except Exception as e:
        print(f"[ERR] 获取用户列表失败: {e}", file=sys.stderr)
        return 3

    users = data.get("users") if isinstance(data, dict) else data
    if not isinstance(users, list):
        print("[ERR] 用户列表格式异常", file=sys.stderr)
        return 4

    buckets: Dict[str, List[Tuple[Dict[str, Any], str]]] = {"delete": [], "confirm": [], "keep": []}
    for u in users:
        verdict, reason = _classify(u)
        buckets[verdict].append((u, reason))

    print(f"═══ 测试夹具用户清理 · 总用户 {len(users)} ═══")
    print(f"  delete  : {len(buckets['delete']):2d} 人")
    print(f"  confirm : {len(buckets['confirm']):2d} 人 (需大王拍板)")
    print(f"  keep    : {len(buckets['keep']):2d} 人 (真实用户/管理员)")
    print()

    for tag, header in [("keep", "保留 (keep)"), ("confirm", "需确认 (confirm)"), ("delete", "可删除 (delete)")]:
        if not buckets[tag]:
            continue
        print(f"── {header} ──")
        for u, reason in buckets[tag]:
            uname = u.get("username") or u.get("user_id")
            print(
                f"  [{tag}] {str(uname)[:24]:24s} {str(u.get('email',''))[:40]:40s} role={str(u.get('role',''))[:10]:10s} · {reason}"
            )
        print()

    if not args.apply:
        print("[DRY-RUN] 未执行任何删除 · 加 --apply 真删")
        if buckets["confirm"]:
            print("[DRY-RUN] 若要一并处理 confirm 列表: 加 --include-confirm")
        return 0

    targets = list(buckets["delete"])
    if args.include_confirm:
        targets += list(buckets["confirm"])

    print(f"═══ 开始软删除 {len(targets)} 名测试用户 ═══")
    ok, fail = 0, 0
    for u, reason in targets:
        uid = u.get("user_id") or u.get("username")
        url = f"{args.base.rstrip('/')}/api/system/management/{path_hash}/users/{uid}"
        code, payload = _http("DELETE", url, token)
        if 200 <= code < 300:
            ok += 1
            print(f"  [OK ] {uid} ← {reason}")
        else:
            fail += 1
            print(f"  [ERR {code}] {uid} · payload={payload}")

    print()
    print(f"═══ 完成 · 成功 {ok} 人 · 失败 {fail} 人 ═══")
    return 0 if fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
