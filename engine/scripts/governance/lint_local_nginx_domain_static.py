"""
lint_local_nginx_domain_static — 本地 nginx.conf 域级 static 反代对齐扫描。

检测所有 *_app.py 中 register_domain_static_file_route 注册的域前缀，
对比 nginx/nginx.conf 是否有对应的 location 覆盖（精确或长前缀复用）。

report-only：退出码始终 0，结果写入 data/governance/local_nginx_static_audit.json。

ADR-0122 Wave G + Wave T5 · 2026-05-23
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

_BASE = Path(__file__).resolve().parent.parent.parent
_NGINX_CONF = _BASE / "nginx" / "nginx.conf"
_OUTPUT = _BASE / "data" / "governance" / "local_nginx_static_audit.json"


def _find_domain_static_prefixes() -> list[dict]:
    """扫所有 Python 文件，提取 register_domain_static_file_route 调用的 prefix。

    返回 [{prefix, app_file, proxy_upstream, context}]
    """
    prefixes: list[dict] = []
    # 搜索全仓库——包括 *_app.py、app.py 等
    py_files = list(_BASE.rglob("*.py"))
    # 过滤非脚本目录
    py_files = [f for f in py_files if "node_modules" not in f.parts and ".venv" not in f.parts]

    for fpath in py_files:
        try:
            text = fpath.read_text(encoding="utf-8")
        except Exception:
            continue
        # 跳过脚本自身（注释中的引用）
        if "lint_local_nginx_domain_static" in str(fpath):
            continue
        # 匹配 register_domain_static_file_route(app, "<prefix>", ...)
        for m in re.finditer(
            r'register_domain_static_file_route\s*\(\s*app\s*,\s*"([^"]+)"',
            text,
        ):
            prefix = m.group(1).rstrip("/")
            # 推断 upstream: 找同一文件里 upstream 声明或 proxy_pass 中的 upstream 名
            upstream = _infer_upstream(text, prefix)
            prefixes.append({
                "prefix": prefix,
                "app_file": str(fpath.relative_to(_BASE)),
                "proxy_upstream": upstream,
            })
    return prefixes


def _infer_upstream(app_text: str, prefix: str) -> str:
    """根据 app.py 内容和前缀推断对应的 nginx upstream 名。"""
    # 常见映射表（app.py 内 port 声明 → nginx/nginx.conf 的 upstream 名）
    port_map = {
        8000: "main_app",
        8051: "editing_app",
        8070: "dashboard_app",
        8080: "settings_app",
        8052: "course_app",
        8053: "meiyu_app",
        8054: "review_board_app",
        8055: "lab_app",
        8056: "api_config_app",
        8057: "dispatch_app",
        8058: "digital_teacher_app",
        8060: "billing_app",
        8010: "archive_app",
        8020: "pipeline_app",
        8030: "kg_app",
        8040: "creative_app",
        8050: "edu_app",
        8091: "gov_gw_app",
    }
    # 从 app.py 找 _DEFAULT_PORT 或 PORT env
    port_m = re.search(r'(?:PORT|_DEFAULT_PORT)\s*[=:]\s*(\d+)', app_text)
    if port_m:
        port = int(port_m.group(1))
        if port in port_map:
            return port_map[port]
    # 按域名启发式
    parts = prefix.strip("/").split("/")
    if parts and parts[0] in ("editing", "dashboard", "settings", "courses", "meiyu", "lab", "api_config", "dispatch", "digital_teacher", "billing", "archive", "pipeline", "kg", "creative", "edu", "review", "console"):
        return f"{parts[0]}_app"
    return "unknown"


def _parse_nginx_locations() -> list[dict]:
    """解析 nginx/nginx.conf 的所有非正则 location 块。

    返回 [{location, proxy_pass, upstream_name, content_before_next_location}]
    """
    if not _NGINX_CONF.exists():
        return []
    text = _NGINX_CONF.read_text(encoding="utf-8")

    locations: list[dict] = []
    # 逐块匹配 location <path> { ... }
    # 简化：用正则找所有 location（排除 ~* 正则 location）
    loc_pattern = re.compile(
        r'location\s+(?!~\*|~)\s*([a-zA-Z0-9_/\-.]+)\s*\{',
    )
    for m in loc_pattern.finditer(text):
        loc_path = m.group(1).rstrip("/")
        start = m.end()
        # 找对应的 closing brace（简单计数）
        brace_depth = 1
        pos = start
        while brace_depth > 0 and pos < len(text):
            if text[pos] == "{":
                brace_depth += 1
            elif text[pos] == "}":
                brace_depth -= 1
            pos += 1
        block = text[start:pos-1]

        # 从 block 中提取 proxy_pass
        pp_m = re.search(r'proxy_pass\s+http://([a-zA-Z_]\w*)', block)
        upstream = pp_m.group(1) if pp_m else ""

        locations.append({
            "location": loc_path,
            "proxy_pass": upstream,
            "block": block.strip()[:120],  # 摘要
        })
    return locations


def _check_coverage(prefix: str, expected_upstream: str, locations: list[dict]) -> dict:
    """检查一个 prefix 是否被 nginx location 覆盖。

    判定逻辑：
    (a) 精确 location <prefix>/ 命中 → OK
    (b) 最短 prefix location 覆盖（如 /dashboard 覆盖 /dashboard/static/）
        且 proxy_pass 到同一 upstream → OK（长前缀复用兜底）
    (c) 两者都不命中 → 报告 MISSING
    """
    # 精确匹配
    for loc in locations:
        loc_path = loc["location"].rstrip("/")
        if loc_path == prefix and loc["proxy_pass"] == expected_upstream:
            return {"status": "ok", "match_type": "exact", "matched_location": loc["location"]}

    # 长前缀复用：找最短的 prefix location 覆盖
    # 如 /dashboard 覆盖 /dashboard/static，前提是 proxy_pass 到同一 upstream
    candidates = []
    for loc in locations:
        loc_path = loc["location"].rstrip("/")
        if not loc_path:
            continue
        # 排除正则 location（已在上方过滤）
        # /dashboard 是否覆盖 /dashboard/static: prefix=/dashboard/static, loc=/dashboard
        if prefix.startswith(loc_path + "/") or prefix == loc_path:
            candidates.append((len(loc_path), loc))

    if candidates:
        # 取最长匹配的精简 location（最精确的短前缀）
        candidates.sort(key=lambda x: -x[0])
        best = candidates[0][1]
        if best["proxy_pass"] == expected_upstream or not expected_upstream or not best["proxy_pass"]:
            # 允许一方未知
            if best["proxy_pass"] == expected_upstream:
                return {"status": "ok", "match_type": "long_prefix_reuse", "matched_location": best["location"]}
            else:
                return {"status": "warn", "match_type": "long_prefix_upstream_mismatch",
                        "matched_location": best["location"],
                        "nginx_upstream": best["proxy_pass"], "expected_upstream": expected_upstream}

    return {"status": "missing", "match_type": "none"}


def main() -> None:
    prefixes = _find_domain_static_prefixes()
    locations = _parse_nginx_locations()

    report = {
        "tool": "lint_local_nginx_domain_static",
        "report_version": "1.0",
        "nginx_conf": str(_NGINX_CONF.relative_to(_BASE)),
        "prefixes_found": len(prefixes),
        "locations_found": len(locations),
        "results": {},
        "summary": {"ok": 0, "warn": 0, "missing": 0},
    }

    for entry in prefixes:
        prefix = entry["prefix"]
        expected_upstream = entry["proxy_upstream"]
        result = _check_coverage(prefix, expected_upstream, locations)
        result["prefix"] = prefix
        result["app_file"] = entry["app_file"]
        result["proxy_upstream"] = expected_upstream
        report["results"][prefix] = result
        report["summary"][result["status"]] += 1

    # 写入输出文件
    _OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    _OUTPUT.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

    # stdout 摘要
    print(f"[lint_local_nginx_domain_static] report -> {_OUTPUT.relative_to(_BASE)}")
    for prefix, r in report["results"].items():
        emoji = {"ok": "  OK", "warn": " WRN", "missing": " MISS"}[r["status"]]
        print(f"  {emoji}  {prefix:30s}  [{r['match_type']:25s}]  {r.get('matched_location', '')}")
    print(f"  ---  ok={report['summary']['ok']}  warn={report['summary']['warn']}  missing={report['summary']['missing']}")
    print(f"  -> exit 0 (report-only)")


if __name__ == "__main__":
    main()
    sys.exit(0)
