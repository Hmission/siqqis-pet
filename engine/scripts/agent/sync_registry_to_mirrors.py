#!/usr/bin/env python3
r"""sync_registry_to_mirrors.py — 母仓注册表 → 连仓镜像分发器（单源双读）

源:   scripts/agent/agent_router_registry.py（唯一真相源，本仓内）
镜像: 由 config/repo_registry.json 按 repo_id 派生仓根 + MIRROR_REL（禁硬编码散落路径）

用法:
  python scripts/agent/sync_registry_to_mirrors.py --check   # 漂移检测（只对比 keys）
  python scripts/agent/sync_registry_to_mirrors.py --apply   # 源→镜像复制（.bak 备份 + AST 复核）

退出码:
  0 = 无漂移 / apply 成功
  1 = 检出漂移
  2 = INPUT_BAD（注册表不可读 / repo_id 不在表 / 镜像文件缺失）——不兜底、不静默跳过

纪律:
  · 只从源流向镜像，禁止反向手改镜像；
  · apply 前自动备份镜像；apply 后 AST 复核 keys 一致；
  · 技能卡不在本工具范围（资产走 export_ide_assets.py 单源多投影）；
  · 镜像成员资格是策略（MIRROR_REPO_IDS 显式列举），路径是派生（registry 单源）。
    成员资格不自动扩到全部 limb：发行仓/引擎仓/UE 仓不是注册表镜像消费方。
"""
from __future__ import annotations

import argparse
import ast
import datetime
import hashlib
import json
import shutil
import sys
from pathlib import Path

# 家规：守卫/CLI 导入段自钉 UTF-8。Windows 管道下 stdout 回落 GBK，打印中文即
# UnicodeEncodeError；本工具判成败只信退出码 → 崩溃会把漂移伪装成失败。
for _s in (sys.stdout, sys.stderr):
    if hasattr(_s, "reconfigure"):
        _s.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parents[2]  # SIQQIS_CORE 根
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

SRC = ROOT / "scripts" / "agent" / "agent_router_registry.py"
MIRROR_REL = "scripts/agent/agent_router_registry.py"
# 策略面：哪些仓吃注册表镜像。路径不在此写死，由 registry 派生。
MIRROR_REPO_IDS = ("onetake-mvp", "bugshangxue")

INPUT_BAD = 2

IDE_HOSTS = ROOT / "config" / "ide_hosts.json"
STAMP_MARK = "# SIQQIS_GENERATED_MIRROR: do not edit by hand"
LIMB_PREFIX = "limb:"


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _mother_root() -> str:
    """母仓根：由仓清单 authority.mother_repo_id 派生，不硬编码。"""
    from utils.repo_identity import load_registry_with_status, registry_paths

    reg, err = load_registry_with_status()
    if err:
        print(f"[input_bad] 注册表不可用: {err}")
        raise SystemExit(INPUT_BAD)
    mid = str((reg.get("authority") or {}).get("mother_repo_id") or "").strip()
    root = registry_paths(reg).get(mid)
    if not root:
        print(f"[input_bad] 母仓 id={mid!r} 无路径 → 不猜")
        raise SystemExit(INPUT_BAD)
    return str(root).replace("\\", "/").rstrip("/")


def _skill_prefix_rewrite(repo_id: str) -> dict[str, str]:
    """目标仓的 skill_path 前缀改写规则。

    真源＝config/ide_hosts.json 的 repos[<id>].hosts → hosts[].adaptation.path_prefix_rewrite，
    与资产投影器 export_ide_assets.py 消费**同一份**规则，本工具不另立映射表。
    无该仓档案 → 空映射（源口径原样分发，不猜宿主）；多宿主规则冲突 → INPUT_BAD。
    """
    if not IDE_HOSTS.is_file():
        print(f"[input_bad] 宿主档案缺失: {IDE_HOSTS}")
        raise SystemExit(INPUT_BAD)
    try:
        cfg = json.loads(IDE_HOSTS.read_text(encoding="utf-8"))
    except ValueError as exc:
        print(f"[input_bad] 宿主档案解析失败: {type(exc).__name__}")
        raise SystemExit(INPUT_BAD)
    profile = (cfg.get("repos") or {}).get(repo_id) or {}
    host_ids = profile.get("hosts") or []
    hosts = {h.get("id"): h for h in (cfg.get("hosts") or []) if isinstance(h, dict)}
    merged: dict[str, str] = {}
    for hid in host_ids:
        host = hosts.get(hid)
        if host is None:
            print(f"[input_bad] repos[{repo_id}].hosts 含未登记宿主 {hid!r} → 不猜")
            raise SystemExit(INPUT_BAD)
        for src, dst in ((host.get("adaptation") or {}).get("path_prefix_rewrite") or {}).items():
            if src in merged and merged[src] != dst:
                print(f"[input_bad] 宿主 {hid} 与既有规则冲突: {src!r} → {merged[src]!r} vs {dst!r}")
                raise SystemExit(INPUT_BAD)
            merged[src] = dst
    return merged


def _rewrite_skill_paths(src_text: str, mapping: dict[str, str]) -> str:
    """只改 AGENT_REGISTRY 内 skill_path 的字符串字面量。

    按 AST 定位而非全文正则：注释与 summary 里也写着 `.cursor/skills/...`，
    全文替换会改坏叙事文本（本次事故源第 753 行注释即含跨仓约定原文）。
    `limb:` 值一律不动 —— 它已经是目标仓的实际落位，再改写就是二次派生。
    """
    if not mapping:
        return src_text
    tree = ast.parse(src_text)
    spans: list[tuple[int, int, int, int, str]] = []
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Assign) and getattr(node.targets[0], "id", None) == "AGENT_REGISTRY"):
            continue
        for value in node.value.values:
            if not isinstance(value, ast.Dict):
                continue
            for k, v in zip(value.keys, value.values):
                if not (isinstance(k, ast.Constant) and k.value == "skill_path"):
                    continue
                if not (isinstance(v, ast.Constant) and isinstance(v.value, str)):
                    continue
                old = v.value
                if old.startswith(LIMB_PREFIX):
                    continue
                for src, dst in mapping.items():
                    if old.startswith(src):
                        new = dst + old[len(src):]
                        spans.append((v.lineno, v.col_offset, v.end_lineno, v.end_col_offset, new))
                        break
    lines = src_text.splitlines(keepends=True)
    for lineno, col, end_lineno, end_col, new in sorted(spans, reverse=True):
        if lineno != end_lineno:
            print(f"[input_bad] skill_path 字面量跨行（第 {lineno} 行）→ 不做跨行替换")
            raise SystemExit(INPUT_BAD)
        line = lines[lineno - 1]
        lines[lineno - 1] = line[:col] + json.dumps(new, ensure_ascii=False) + line[end_col:]
    return "".join(lines)


def render(repo_id: str, src_text: str) -> tuple[str, str]:
    """源文本 → (镜像全文, 载荷文本)。载荷＝不含生成戳的部分，供反向手改判定。"""
    payload = _rewrite_skill_paths(src_text, _skill_prefix_rewrite(repo_id))
    stamp = (
        f"\n\n{STAMP_MARK}\n"
        f"# 生成器 scripts/agent/sync_registry_to_mirrors.py · 目标仓 {repo_id}\n"
        f"SIQQIS_MIRROR_REPO_ID = {repo_id!r}\n"
        f"SIQQIS_MOTHER_ROOT = {_mother_root()!r}\n"
        f"SIQQIS_MIRROR_SOURCE_SHA256 = {_sha(src_text)!r}\n"
        f"SIQQIS_MIRROR_PAYLOAD_SHA256 = {_sha(payload)!r}\n"
    )
    return payload + stamp, payload


def _mirrors() -> list[tuple[str, Path]]:
    """派生镜像清单。注册表不可读或 id 不在表 → INPUT_BAD，不返回近似清单。"""
    from utils.repo_identity import load_registry_with_status, registry_paths

    reg, err = load_registry_with_status()
    if err:
        print(f"[input_bad] 注册表不可用: {err}")
        raise SystemExit(INPUT_BAD)
    paths = registry_paths(reg)
    out: list[tuple[str, Path]] = []
    for rid in MIRROR_REPO_IDS:
        base = paths.get(rid)
        if not base:
            print(f"[input_bad] repo_id={rid!r} 不在 config/repo_registry.json → 不猜路径")
            raise SystemExit(INPUT_BAD)
        out.append((rid, Path(base) / MIRROR_REL))
    return out


def _keys(path: Path) -> list:
    text = path.read_text(encoding="utf-8")
    for node in ast.walk(ast.parse(text)):
        if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", None) == "AGENT_REGISTRY":
            return [k.value for k in node.value.keys if isinstance(k, ast.Constant)]
    return []


def _split_stamp(text: str) -> tuple[str, dict]:
    """镜像全文 → (载荷, 生成戳字段)。无戳则字段为空 dict。"""
    idx = text.find(STAMP_MARK)
    if idx < 0:
        return text, {}
    payload = text[:idx]
    if payload.endswith("\n\n"):
        payload = payload[:-2]
    fields: dict = {}
    try:
        for node in ast.walk(ast.parse(text[idx:])):
            if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant):
                name = getattr(node.targets[0], "id", None)
                if name:
                    fields[name] = node.value.value
    except SyntaxError:
        return payload, {}
    return payload, fields


def _classify(rid: str, mirror_text: str, src_text: str) -> tuple[str, int, str]:
    """区分三种病：源演进漂移 / 派生规则演进 / **镜像被反向手改**。

    只比 keys 看不出后者（本次事故里镜像出现的 limb: 值即疑为反向手改）。
    判据靠生成戳里的两个哈希：载荷哈希不符＝有人动了镜像；载荷符而源哈希不符＝源往前走了。
    """
    payload, stamp = _split_stamp(mirror_text)
    expected_full, expected_payload = render(rid, src_text)
    if not stamp:
        if mirror_text == expected_payload:
            return "OK", 0, "legacy_unstamped（内容与新派生一致，建议 --apply 补生成戳）"
        return "UNSTAMPED_DRIFT", 1, "镜像无生成戳且内容不符 → 无法区分源演进与反向手改，须 --apply 重建"
    if stamp.get("SIQQIS_MIRROR_PAYLOAD_SHA256") != _sha(payload):
        return "REVERSE_EDIT", 1, "反向改动违例：镜像载荷与生成戳哈希不符 → 有人手改了镜像（禁）"
    if stamp.get("SIQQIS_MIRROR_SOURCE_SHA256") != _sha(src_text):
        return "SRC_DRIFT", 1, "源演进漂移：镜像载荷完好，但源已往前走 → 须 --apply 重分发"
    if payload != expected_payload:
        return "RULE_DRIFT", 1, "派生规则演进：宿主档案改写规则已变 → 须 --apply 重分发"
    if mirror_text != expected_full:
        return "STAMP_DRIFT", 1, "生成戳字段与当前派生不符（仓根/目标仓 id 变了）→ 须 --apply"
    return "OK", 0, ""


def check() -> int:
    src_text = SRC.read_text(encoding="utf-8")
    src_keys = set(_keys(SRC))
    rc = 0
    for rid, m in _mirrors():
        if not m.exists():
            # 缺失与漂移是两种病，不得压成同一个形状（缺失当空集会列出全部 src keys 假装漂移）
            print(f"[check] {rid} {m}: MISSING → INPUT_BAD（不兜底当空集）")
            rc = INPUT_BAD
            continue
        mirror_text = m.read_text(encoding="utf-8")
        mk = set(_keys(m))
        drift = src_keys ^ mk
        print(f"[check] {rid} {m}: {len(mk)} keys vs src {len(src_keys)} -> "
              f"{'OK' if not drift else f'DRIFT {sorted(drift)}'}")
        verdict, code, why = _classify(rid, mirror_text, src_text)
        print(f"[check] {rid} verdict={verdict}" + (f" | {why}" if why else ""))
        if code and rc != INPUT_BAD:
            rc = code
    return rc


SMOKE_AGENT = "nv-yao"  # 大王指定的解阻塞验收锚
SMOKE_CONTEXT = "sync-registry-smoke"
SMOKE_TIMEOUT = 300

_COVERAGE_CHILD = r'''
import sys, json
sys.path.insert(0, sys.argv[1])
from scripts.agent import agent_router_commands as cmd
from scripts.agent import agent_router_registry as reg
rows = []
for aid, a in reg.AGENT_REGISTRY.items():
    sp = a.get("skill_path")
    if not sp:
        rows.append({"agent": aid, "state": "no_skill_key"})
        continue
    try:
        p, src = cmd._resolve_skill_file(sp)
        rows.append({"agent": aid, "skill_path": sp, "source": src,
                     "exists": bool(p.exists()), "path": str(p)})
    except Exception as e:
        rows.append({"agent": aid, "skill_path": sp, "state": type(e).__name__, "error": str(e)})
print(json.dumps(rows))
'''


def _excluded_skill_ids(repo_id: str) -> set[str]:
    """该仓声明不投影的技能 id（ide_hosts.repos[].exclude_skills）。

    分区是既有声明，不是为凑绿现编的白名单：被排除者的技能本就不该在该仓在盘，
    其缺失单独对账，不混进冒烟判据（存量红不进 checks）。
    """
    try:
        cfg = json.loads(IDE_HOSTS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return set()
    profile = (cfg.get("repos") or {}).get(repo_id) or {}
    return {str(x) for x in (profile.get("exclude_skills") or [])}


def coverage_rows(root: Path) -> tuple[list, str]:
    """在目标仓进程内逐条解析注册表 skill_path（只读）。返回 (rows, error)。

    抽成单点是为了让资产成对机检复用**同一个**解析实现 —— 另写一份解析就会漂移。
    """
    import subprocess

    cov = subprocess.run([sys.executable, "-c", _COVERAGE_CHILD, str(root)], cwd=str(root),
                         capture_output=True, text=True, encoding="utf-8", errors="replace",
                         timeout=SMOKE_TIMEOUT)
    if cov.returncode != 0:
        return [], f"解析覆盖子进程 rc={cov.returncode}: {(cov.stderr or '')[-400:]}"
    try:
        return json.loads(cov.stdout), ""
    except ValueError:
        return [], "解析覆盖输出非 JSON"


def _smoke_repo(repo_id: str, root: Path) -> tuple[bool, dict]:
    """apply 后连仓可用性回归：①全条目解析覆盖（只读）②真 route 一次（端到端）。

    为什么不只报 "apply 成功"：2026-11-23 事故里 AST keys 复核全过、备份齐全、
    apply 退 0，而连仓 route 全停 —— 「同步成功」不是「连仓可用」的证据。
    """
    import subprocess

    report: dict = {"repo_id": repo_id, "root": str(root)}
    router = root / "scripts" / "agent" / "agent_router.py"
    if not router.is_file():
        report["fatal"] = f"目标仓无 router: {router}"
        return False, report

    rows, err = coverage_rows(root)
    if err:
        report["fatal"] = err
        return False, report

    excluded = _excluded_skill_ids(repo_id)
    bad, ok_n, excluded_missing = [], 0, []
    for r in rows:
        if r.get("state") == "no_skill_key":
            continue
        if r.get("state"):
            bad.append(r)
        elif r.get("exists"):
            ok_n += 1
        elif r["agent"] in excluded:
            excluded_missing.append(r["agent"])
        else:
            bad.append(r)
    report["resolved_ok"] = ok_n
    report["excluded_missing"] = sorted(excluded_missing)
    report["bad"] = bad

    rt = subprocess.run([sys.executable, str(router), "route", "--agent", SMOKE_AGENT,
                         "--fast", "--context", SMOKE_CONTEXT], cwd=str(root),
                        capture_output=True, text=True, encoding="utf-8", errors="replace",
                        timeout=SMOKE_TIMEOUT)
    report["route_rc"] = rt.returncode
    try:
        payload = json.loads(rt.stdout)
        report["route_ok"] = payload.get("ok")
        report["route_error"] = payload.get("error")
    except ValueError:
        report["route_ok"] = None
        report["route_error"] = (rt.stdout or rt.stderr or "")[-400:]

    good = not bad and rt.returncode == 0 and report["route_ok"] is True
    return good, report


def apply() -> int:
    src_text = SRC.read_text(encoding="utf-8")
    src_keys = _keys(SRC)
    mirrors = _mirrors()
    for rid, m in mirrors:
        if not m.exists():
            print(f"[apply] {rid} {m}: MISSING → INPUT_BAD（拒绝静默跳过）")
            return INPUT_BAD
    # 渲染全部前置：任一仓派生失败必须在写任何一个镜像之前整体拒绝（不得改了一半）
    rendered = {rid: render(rid, src_text) for rid, _m in mirrors}
    backups: dict[str, Path] = {}
    for rid, m in mirrors:
        full, _payload = rendered[rid]
        ast.parse(full)
        bak = m.with_suffix(f".py.bak-{datetime.datetime.now():%Y%m%d_%H%M%S}")
        shutil.copy2(m, bak)
        m.write_text(full, encoding="utf-8", newline="")
        mk = _keys(m)
        assert set(mk) == set(src_keys), f"mirror mismatch after copy: {m}"
        backups[rid] = bak
        print(f"[apply] {rid} {m} <- rendered src ({len(mk)} keys) | backup={bak.name}")

    # ── P2-2 回归闸：写完不等于可用，逐仓实跑 ──
    failed = []
    for rid, m in mirrors:
        good, rep = _smoke_repo(rid, m.parents[2])
        tag = "PASS" if good else "FAIL"
        print(f"[smoke] {rid} {tag} resolved_ok={rep.get('resolved_ok')} "
              f"route_rc={rep.get('route_rc')} route_ok={rep.get('route_ok')} "
              f"bad={len(rep.get('bad') or [])} excluded_missing={len(rep.get('excluded_missing') or [])}")
        if rep.get("fatal"):
            print(f"[smoke] {rid} FATAL {rep['fatal']}")
        for r in (rep.get("bad") or []):
            print(f"[smoke] {rid} BAD {r.get('agent')} {r.get('skill_path')} "
                  f"{r.get('state') or 'missing'} {r.get('error') or ''}")
        if rep.get("route_error"):
            print(f"[smoke] {rid} route_error={rep['route_error']}")
        if not good:
            failed.append(rid)
    if failed:
        print(f"[apply] RED 连仓冒烟失败 {failed} → 不报成功。"
              f"回滚件: {[str(backups[r]) for r in failed if r in backups]}（不自动回滚，交人裁定）")
        return 1
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="SIQQIS_CORE registry -> mirrors sync")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--repo", help="只处理这一个镜像仓（只许收窄 MIRROR_REPO_IDS，不许扩权新增）")
    args = ap.parse_args()
    if args.repo:
        if args.repo not in MIRROR_REPO_IDS:
            print(f"[input_bad] --repo {args.repo!r} 不在成员资格策略 {MIRROR_REPO_IDS} 内 → 不扩权")
            sys.exit(INPUT_BAD)
        MIRROR_REPO_IDS = (args.repo,)
    if args.apply:
        sys.exit(apply())
    sys.exit(check())