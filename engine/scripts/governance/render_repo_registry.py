#!/usr/bin/env python3
"""把 config/repo_registry.json 投影到 SOP §十二（ADR-0377 W1）。

为什么要它：SOP 的 markdown 连仓表此前是**手工第二份真源**，且已实测漂移——
母仓副本 3 行、子仓副本 4 行（子仓多一条 OnetakeSketch），任何程序都不读它，
但它长得像权威清单，正好用来把人带偏。本脚本把它降级为**生成物**：
表由注册表算出来，改仓只改注册表，SOP 里的手改会被 --check 当场抓住。

用法：
  python scripts/governance/render_repo_registry.py            # 写回 SOP（幂等）
  python scripts/governance/render_repo_registry.py --check    # 只比对，漂移则 exit 1
  python scripts/governance/render_repo_registry.py --stdout   # 打印将生成的块，不落盘
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parents[2]
REGISTRY = BASE / "config" / "repo_registry.json"
SOP = BASE / "docs" / "adr" / "SIQQIS_REPO_LINK_ENGINE_SYNC_SOP.md"

BEGIN = "<!-- REPO_REGISTRY:BEGIN 生成物，勿手改（源=config/repo_registry.json，改后跑 render_repo_registry.py） -->"
END = "<!-- REPO_REGISTRY:END -->"
# 防写错对象：锁文档身份（frontmatter doc_id），而不是锁某个猜的格式串
# （本件真实标记是 D-FORMAT: v3 + doc_id，初版拿「L2-doc | SIQQIS_CORE 知识体系 | 主题: repo_link」
#  当守卫属于凭印象造条件，会把正常文件误判为不可写）
DOC_ID_MARK = "doc_id: SIQQIS_REPO_LINK_ENGINE_SYNC_SOP"


def load_registry() -> dict:
    raw = REGISTRY.read_bytes()
    if raw[:3] == b"\xef\xbb\xbf":
        raise ValueError("注册表带 BOM")
    return json.loads(raw.decode("utf-8"))


def _fmt(v, dash="—"):
    s = "" if v is None else str(v)
    return s.strip() or dash


def _domain_block(repos: list) -> str:
    """域归属表（ADR-0380 W2）：把「母仓找不到 X」与「X 从未实现」分开的前提。

    单开一节而不往主表加列：owns_domains 是富对象（paths / 证据 / 决策源），
    摊进 10 列宽表会把表压成不可读，而主表回答的是“仓在哪·什么档”；
    本表回答的是“哪些域已移交、凭何判定”。不写死的仓不预设为搬迁（ADR-0376 三态）。
    """
    rows = []
    for r in repos:
        for d in r.get("owns_domains") or []:
            if isinstance(d, dict):
                rows.append((str(r.get("id") or "?"), d))
    if not rows:
        return "### 域归属（ADR-0380 W2）\n\n_注册表内暂无任何仓声明 `owns_domains`_。\n\n"
    rows.sort(key=lambda x: (x[0], str(x[1].get("id"))))
    out = [
        "### 域归属（ADR-0380 W2 · 分域边界可机判）",
        "",
        "> 母仓巡逻遇到已移交域的 `missing` 不判事故（ADR-0376「未部署≠故障」）；"
        "域声明缺失时不得自行推断“搬迁”，只能报“从没做过”。",
        "",
        "| 仓 | 域 id | 标签 | 路径数 | 声明日 | 判定证据 | 决策源 |",
        "|---|---|---|---|---|---|---|",
    ]
    for rid, d in rows:
        ev = d.get("evidence") or {}
        paths = d.get("paths") or []
        probe = _fmt(ev.get("probe"))
        if ev.get("mother_absent") is not None or ev.get("limb_present") is not None:
            probe += f"（母仓无 {_fmt(ev.get('mother_absent'))} / 肢体有 {_fmt(ev.get('limb_present'))}）"
        out.append(
            "| `{rid}` | `{id}` | {label} | {npaths} | {at} | {probe} | {src} |".format(
                rid=rid, id=_fmt(d.get("id")), label=_fmt(d.get("label")),
                npaths=len(paths) or "—", at=_fmt(d.get("declared_at")),
                probe=probe, src=_fmt(d.get("decision_source")),
            )
        )
    for rid, d in rows:
        paths = d.get("paths") or []
        if paths:
            out.append("")
            out.append(f"- `{rid}` / `{_fmt(d.get('id'))}` 域内路径："
                       + "、".join(f"`{p}`" for p in paths))
    quiet_limbs = [r for r in repos
                   if r.get("role") != "mother" and not (r.get("owns_domains") or [])]
    out += [
        "",
        f"- 母仓自留域：上表**未命中**的其余路径全部算母仓自己域，由 "
        "`utils/repo_identity.domain_for_path()` 现算（返回 None 即自己域），不另立第二份清单；"
        "自己域里的文件不在就是事故，必须出声。",
        f"- 未声明域的肢体仓（{len(quiet_limbs)} 个："
        + "、".join(f"`{_fmt(r.get('id'))}`" for r in quiet_limbs)
        + "）：母仓仍按自身域巡检，不得拿本表当“所有域已登记”的证据；"
          "登记入口只有一个 `config/repo_registry.json::owns_domains`。",
        "",
    ]
    return "\n".join(out)


def build_block(reg: dict) -> str:
    repos = reg.get("repos") or []
    mother = _fmt(reg.get("authority", {}).get("mother_repo_id"))
    lines = [
        BEGIN,
        "",
        f"> **本表是生成物**：唯一真源 = `config/repo_registry.json`（schema `{_fmt(reg.get('schema'))}`）。"
        f"新增/注销/改采集强度一律改注册表再重跑投影；手改本表会被 `render_repo_registry.py --check` 判漂移。"
        f"证据实测日：{_fmt((repos[0].get('evidence') or {}).get('probed_at') if repos else None)}。",
        "",
        f"具身母仓（role=mother，全表唯一）：**`{mother}`**。肢体健康不进九链分数/治理分/技能树分（具身与肢体分域呈现）。",
        "",
        "| id | 名称 | 路径 | 角色 | 仓型 | 能力来源 | 运行时依赖 | 生命周期 | 采集档 | 分支 | DWS 后缀 | 连仓日期 | junction |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in repos:
        ev = r.get("evidence") or {}
        lines.append("| `{id}` | {name} | `{path}` | {role} | {kind} | {cap} | {rt} | {life} | {tier} | {branch} | {suffix} | {linked} | {jn} |".format(
            id=_fmt(r.get("id")), name=_fmt(r.get("name")), path=_fmt(r.get("path")),
            role=_fmt(r.get("role")), kind=_fmt(r.get("kind")),
            cap=_fmt(r.get("capability_source")), rt=_fmt(r.get("runtime_depends_on")),
            life=_fmt(r.get("lifecycle")),
            tier=_fmt(r.get("tier")), branch=_fmt(r.get("branch")),
            suffix=_fmt(r.get("dws_session_suffix")), linked=_fmt(r.get("linked_at")),
            jn=_fmt(ev.get("junction_count")),
        ))

    limbs = [r for r in repos if r.get("role") != "mother"]
    ec = reg.get("export_contract") or {}
    lines += [
        "",
        _domain_block(repos),
        "### 采集档语义（ADR-0377 §7）",
        "- `passive`：只读 git 三态（分支 / ahead-behind / porcelain 计数）",
        f"- `light`：git 三态 + 自愿 export（`{_fmt(ec.get('filename'))}` · 契约见 "
        "docs/platform/SIQQIS_SUBSTATUS_EXPORT_CONTRACT.md · 白名单外的值进不了母仓）+ "
        "已声明端口的 TCP 连通",
        "- `full`：light + 服务态（须母仓工具链，禁裸调 nssm，见 AGENTS §8）",
        "",
        "### 已知边界与欠账（只报不修 · ADR-0297 §2.5）",
    ]
    for r in limbs:
        for d in r.get("known_debt") or []:
            lines.append(f"- `{_fmt(r.get('id'))}`：{d}")
    # 未登记仓也要在运行手册里露出来：它们不在 repos[] 里，但确实是本机上的实体（挂账 ≠ 纳入）
    for w in reg.get("unregistered_watch") or []:
        if not isinstance(w, dict):
            continue
        ev = w.get("evidence") or {}
        lines.append(f"- 未登记仓 `{_fmt(w.get('path'))}`（挂账不纳入；扫查深度 "
                     f"{_fmt(reg.get('unregistered_scan_depth'))}）：{_fmt(w.get('reason'))} "
                     f"［实测 {_fmt(ev.get('probed_at'))}］")
    lines += [
        "",
        "### 健康巡检（批量读注册表，不再手写仓清单）",
        "_旧版本节含一份与注册表并存的人工仓清单，已改为从 JSON 读取；历史详情见 ADR-0377。_",
        "_两者都已接进 daemon 低频相位自己跑（ADR-0377 W2 / W8-E），下面两条是人工补查入口；"
        f"相位直读本表：脉动 `{_fmt((reg.get('patrol') or {}).get('daemon_phase'))}`、"
        f"尊卑表自检 `{_fmt((reg.get('patrol') or {}).get('registry_check_phase'))}`（摘掉调用点会被自检报 fail）_",
        "```powershell",
        "# 采集对象由注册表决定；此处仅调用，不重复维护清单",
        "python scripts/governance/check_repo_registry.py",
        "python -m daemon.patrol_impl._checks --registry-check --dry   # 单跑一轮尊卑表自检（--dry 不落产物不告警）",
        "python -m daemon.patrol_impl._checks --repo-pulse --dry   # 全肢体走查一轮（不落产物、不告警）",
        "python scripts/governance/export_siqqis_core_substatus.py --dry-run   # 分身接入 export 契约前的自检样板",
        "# 分域显示：/siqqis_core（具身自感知）· /siqqis/subrepos（肢体矩阵，只读产物不现采）",
        "$subrepos = (Get-Content config/repo_registry.json -Raw | ConvertFrom-Json).repos | "
        "Where-Object { $_.role -ne 'mother' } | ForEach-Object { $_.path }",
        "foreach ($repo in $subrepos) {",
        '  Write-Host "=== $repo ==="',
        '  $hooks = Get-Item "$repo\\.qoder\\hooks" -ErrorAction SilentlyContinue',
        '  if ($hooks -and $hooks.LinkType -eq "Junction") { Write-Host "  hooks: Junction -> $((Resolve-Path "$repo\\.qoder\\hooks").Target)" }',
        '  else { Write-Host "  hooks: 非 junction 或不存在" }',
        "}",
        "```",
        END,
    ]
    return "\n".join(lines)


def splice(text: str, block: str) -> str:
    """把 block 塞进 BEGIN/END 之间；无标记则整节替换（保留标题）。幂等。"""
    if BEGIN in text and END in text:
        a = text.index(BEGIN)
        b = text.index(END, a) + len(END)
        return text[:a] + block + text[b:]
    # 首次迁移：定位旧表区间 = 「## 十二、」之后到下一个独立「### 健康巡检命令」段末的 ``` 块
    head = "## 十二、连仓健康巡检 + 子仓注册表"
    if head not in text:
        raise ValueError(f"SOP 未找到节标题 {head!r}（结构变更需同步本脚本）")
    i = text.index(head) + len(head)
    nl = text.index("\n", i)
    j = text.find("\n---\n", nl)
    if j < 0:
        raise ValueError("SOP 未找到节末分隔线，拒绝猜测替换区间")
    return text[:nl + 1] + "\n" + block + "\n" + text[j:]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="只比对，漂移则 exit 1")
    ap.add_argument("--stdout", action="store_true")
    args = ap.parse_args()

    reg = load_registry()
    block = build_block(reg)
    if args.stdout:
        print(block)
        return 0

    text = SOP.read_text(encoding="utf-8")
    if DOC_ID_MARK not in text:
        print(f"目标文档缺身份标记 {DOC_ID_MARK!r}，拒绝写入（防写错文件）")
        return 2
    new = splice(text, block)
    if args.check:
        if new != text:
            print("SOP §十二 与注册表漂移（请跑 render_repo_registry.py 重投影）")
            return 1
        print("SOP §十二 与注册表一致（生成物无漂移）")
        return 0
    if new == text:
        print("无变化（幂等）")
        return 0
    SOP.write_text(new, encoding="utf-8", newline="\n")
    print("已重投影 SOP §十二")
    return 0


if __name__ == "__main__":
    sys.exit(main())
