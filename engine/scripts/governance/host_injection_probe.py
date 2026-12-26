#!/usr/bin/env python3
"""host_injection_probe.py — 宿主注入体量探针（W6.1 · 权限面/上下文面两杠杆分离）。

为什么需要：manju 11-23 实测揭底——**仓内技能描述只占注入清单约 7%，一个第三方插件占 45.8%**，
所以「压上下文」的杠杆在插件级按需，不在仓内瘦身。母仓此前无此量具，
于是「瘦身有没有用」只能靠猜。本件把占比变成读数。

两杠杆分离（manju TOOL_OWNERSHIP:23-30）：
  · **权限面** = tools 白名单（谁能用什么）
  · **上下文面** = MCP/技能是否常驻注入（注入多少字节）
  两者独立调节，禁混为一谈。排除 ≠ 卸载：`enabled:true` 而 0 工具属正常，
  判据以**工具可见面**为准，不看 enabled（黑名单#2）。

三态读数纪律（manju CONTEXT_LOADING_CLOSURE_20261123）：
  measured    = 本地真能测到的真值
  unavailable = 本地数据源根本没有（**读不到的 0 不是没花钱**）
  blocked     = 须跨窗/用户级权限，AI 不代改（常驻位三处视野：项目级/用户级/插件级）

**改配置 ≠ 降上下文**：本件读数须在一个全新窗口复测才算硬闭环；
接力续窗的聚合值与新窗全量 catalog 不是同一口径，不得据此声称下降。

用法：
  python scripts/governance/host_injection_probe.py
  python scripts/governance/host_injection_probe.py --out data/_tmp_probe/injection.json
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path
from typing import Any

for _s in (sys.stdout, sys.stderr):
    if hasattr(_s, "reconfigure"):
        _s.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parents[2]
SKILL_SOURCE = ROOT / ".cursor" / "skills"        # 单源
SKILL_PROJECTED = ROOT / ".qoder" / "skills"      # 生成物
MCP_SSOT = ROOT / "config" / "mcp_ssot.json"
IDE_HOSTS = ROOT / "config" / "ide_hosts.json"
PROJECT_SETTINGS = ROOT / ".qoder" / "settings.json"
USER_SETTINGS = Path.home() / ".qoder-cn" / "settings.json"
PLUGIN_CACHE = Path.home() / ".qoder-cn" / "plugins" / "cache"

_DESC_RE = re.compile(r"^description:\s*(.*(?:\n(?:[ \t]+.*|\n))*)", re.M)


def _skill_description(md: Path) -> str | None:
    """取 frontmatter 的 description。缺字段返回 None，不兜底空串当 0（GT02）。"""
    try:
        text = md.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    if not text.startswith("---"):
        return None
    end = text.find("\n---", 3)
    if end < 0:
        return None
    fm = text[3:end]
    m = _DESC_RE.search(fm)
    if not m:
        return None
    return " ".join(m.group(1).split())


def _measure_skill_face(root: Path) -> dict[str, Any]:
    if not root.is_dir():
        return {"state": "unavailable", "reason": f"目录不在盘: {root}", "skills": 0, "desc_bytes": 0}
    descs: list[int] = []
    missing: list[str] = []
    no_md: list[str] = []
    for d in sorted(root.iterdir()):
        if not d.is_dir():
            continue
        md = d / "SKILL.md"
        if not md.is_file():
            no_md.append(d.name)
            continue
        desc = _skill_description(md)
        if desc is None:
            missing.append(d.name)
            continue
        descs.append(len(desc.encode("utf-8")))
    total = sum(descs)
    return {
        "state": "measured",
        "path": str(root),
        "skill_dirs": len([d for d in root.iterdir() if d.is_dir()]),
        "skills_with_description": len(descs),
        "missing_description": missing,
        "missing_skill_md": no_md,
        "desc_bytes_total": total,
        "desc_bytes_max": max(descs) if descs else None,
        "desc_bytes_avg": round(total / len(descs), 1) if descs else None,
    }


def _measure_plugin_face() -> dict[str, Any]:
    """插件级技能描述体量。视野限制如实报：只覆盖本地插件缓存，不覆盖用户级启用态。"""
    if not PLUGIN_CACHE.is_dir():
        return {"state": "unavailable", "reason": f"插件缓存不在盘: {PLUGIN_CACHE}",
                "vision_limit": "看不见用户级/远端插件位，不得把扫不到当不存在"}
    per_plugin: dict[str, int] = {}
    count = 0
    for md in PLUGIN_CACHE.rglob("SKILL.md"):
        desc = _skill_description(md)
        if desc is None:
            continue
        parts = md.relative_to(PLUGIN_CACHE).parts
        plugin = parts[1] if len(parts) > 1 else parts[0]
        per_plugin[plugin] = per_plugin.get(plugin, 0) + len(desc.encode("utf-8"))
        count += 1
    total = sum(per_plugin.values())
    top = sorted(per_plugin.items(), key=lambda kv: -kv[1])[:8]
    return {
        "state": "measured",
        "path": str(PLUGIN_CACHE),
        "plugin_skills_with_description": count,
        "desc_bytes_total": total,
        "top_plugins_by_desc_bytes": [{"plugin": k, "bytes": v,
                                       "share_of_plugin_face": round(v / total, 4) if total else None}
                                      for k, v in top],
        "vision_limit": "只覆盖本地插件缓存目录；用户级启用态与远端插件位不在视野内（黑名单#3 常驻位三处）",
    }


def _measure_mcp_face() -> dict[str, Any]:
    if not MCP_SSOT.is_file():
        return {"state": "unavailable", "reason": f"MCP 真源不在盘: {MCP_SSOT}"}
    try:
        data = json.loads(MCP_SSOT.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        return {"state": "unavailable", "reason": f"MCP 真源解析失败: {type(e).__name__}"}
    servers = data.get("servers") or {}
    excluded = None
    if PROJECT_SETTINGS.is_file():
        try:
            ps = json.loads(PROJECT_SETTINGS.read_text(encoding="utf-8"))
            excluded = (ps.get("mcp") or {}).get("excluded")
        except (OSError, json.JSONDecodeError):
            excluded = "unavailable（项目 settings 解析失败）"
    return {
        "state": "measured",
        "registered_servers": len(servers) if hasattr(servers, "__len__") else None,
        "server_ids": sorted(servers.keys()) if isinstance(servers, dict) else None,
        "targets": data.get("targets"),
        "user_targets": data.get("user_targets"),
        "project_mcp_excluded": excluded if excluded is not None else "未设置（项目级排除杠杆未用）",
        "_note": "登记面 ≠ 会话实际注入面：插件级 server 不在本真源视野内，须以工具可见面为准",
    }


def _measure_hosts_face() -> dict[str, Any]:
    if not IDE_HOSTS.is_file():
        return {"state": "unavailable", "reason": f"宿主登记不在盘: {IDE_HOSTS}"}
    try:
        data = json.loads(IDE_HOSTS.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        return {"state": "unavailable", "reason": f"宿主登记解析失败: {type(e).__name__}"}
    hosts = data.get("hosts") or []
    ids = [h.get("id") for h in hosts if isinstance(h, dict)]
    projected = [d.name for d in SKILL_PROJECTED.parent.iterdir() if d.is_dir()] if SKILL_PROJECTED.parent.is_dir() else []
    return {
        "state": "measured",
        "registered_hosts": ids,
        "registered_count": len(ids),
        "_note": "登记宿主数 ≠ 实投宿主数；差额须逐个定性（未启用 vs 漏投），不得默认全投",
        "qoder_projection_present": SKILL_PROJECTED.is_dir(),
    }


def _user_level_face() -> dict[str, Any]:
    """用户级启用态属跨窗环境：只报在盘与否，**不代改**（manju CLOSURE §二 blocked 先例）。"""
    return {
        "state": "blocked",
        "path": str(USER_SETTINGS),
        "exists": USER_SETTINGS.is_file(),
        "reason": "用户级 settings 与插件启用态属跨窗环境改动，AI 不代改；须大王逐项点头后自己动手",
        "remedy": "项目级 .qoder/settings.json 的 mcp.excluded 作用于会话发现面（排除≠卸载），"
                  "改后须**完全重启宿主并在全新窗口**复测本探针才算硬闭环",
    }


def probe() -> dict[str, Any]:
    source = _measure_skill_face(SKILL_SOURCE)
    projected = _measure_skill_face(SKILL_PROJECTED)
    plugin = _measure_plugin_face()
    repo_bytes = source.get("desc_bytes_total") or 0
    proj_bytes = projected.get("desc_bytes_total") or 0
    plug_bytes = plugin.get("desc_bytes_total") or 0
    denom = proj_bytes + plug_bytes
    share = {
        "state": "measured" if denom else "unavailable",
        "repo_projected_desc_bytes": proj_bytes,
        "plugin_desc_bytes": plug_bytes,
        "combined_desc_bytes": denom,
        "repo_share": round(proj_bytes / denom, 4) if denom else None,
        "plugin_share": round(plug_bytes / denom, 4) if denom else None,
        "_lever_hint": "占比决定杠杆在哪：仓内占比小则继续压仓内描述收益极小，杠杆在插件级按需。"
                       "**禁照搬 manju 的 7%/45.8% 当母仓读数**——那是它的实测，不是本仓的。",
        "_not": "本占比是技能描述面，不含 MCP 工具 catalog 体量；后者须以会话工具可见面另测",
    }
    return {
        "_type": "host_injection_probe",
        "_reading_discipline": "measured/unavailable/blocked 三态；读不到的 0 不是没花钱；改配置≠降上下文",
        "_rerun_requirement": "须在全新窗口复测；接力续窗聚合值与新窗全量 catalog 不是同一口径",
        "skill_source_single": source,
        "skill_projected_qoder": projected,
        "source_vs_projected_drift": {
            "state": "measured" if source.get("state") == projected.get("state") == "measured" else "unavailable",
            "desc_bytes_equal": repo_bytes == proj_bytes,
            "skill_count_equal": source.get("skills_with_description") == projected.get("skills_with_description"),
            "_note": "单源多投影应逐字节镜像；不等即漂移，走 export_ide_assets skills --check 定位",
        },
        "plugin_face": plugin,
        "mcp_registered_face": _measure_mcp_face(),
        "ide_hosts_face": _measure_hosts_face(),
        "user_level_face": _user_level_face(),
        "description_share": share,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="宿主注入体量探针（两杠杆分离 + 三态读数）")
    ap.add_argument("--out", help="读数落盘路径（JSON）")
    args = ap.parse_args(argv)
    data = probe()
    text = json.dumps(data, ensure_ascii=False, indent=2)
    if args.out:
        p = Path(args.out)
        if not p.is_absolute():
            p = ROOT / p
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        print(f"[out] {p}")
    brief = {
        "skill_source": {k: data["skill_source_single"].get(k) for k in ("state", "skills_with_description", "desc_bytes_total", "desc_bytes_max", "desc_bytes_avg")},
        "skill_projected": {k: data["skill_projected_qoder"].get(k) for k in ("state", "skills_with_description", "desc_bytes_total")},
        "drift": data["source_vs_projected_drift"],
        "plugin_face": {k: data["plugin_face"].get(k) for k in ("state", "plugin_skills_with_description", "desc_bytes_total", "top_plugins_by_desc_bytes")},
        "mcp_registered": {k: data["mcp_registered_face"].get(k) for k in ("state", "registered_servers", "project_mcp_excluded")},
        "hosts": {k: data["ide_hosts_face"].get(k) for k in ("state", "registered_count", "registered_hosts")},
        "user_level": {k: data["user_level_face"].get(k) for k in ("state", "exists")},
        "share": data["description_share"],
    }
    print(json.dumps(brief, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())