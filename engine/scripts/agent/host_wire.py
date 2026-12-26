#!/usr/bin/env python3
"""host_wire.py — 宿主接线器官（IDE接管统一方案 W2/W3）

职责：把「接线」从手工改配置升级为可渲染/可对账/可回滚的器官。
  · opencode  --project  渲染并部署 .opencode/hooks.json（camelCase 事件 + failClosed:false）
  · workbuddy --project  渲染并部署 .workbuddy/settings.json（相对路径指向本仓 .qoder/hooks/）
  · workbuddy --user     用户级 ~/.workbuddy/settings.json：
        --check       现状 vs 目标态（残留旧 runner 前缀 / 探针在场）
        --apply       重定位（业务仓 runner → 母仓 runner；只改 hooks 段，其余键原样）
        --probe-on    注册 payload 探针（UserPromptSubmit + PreToolUse .*）
        --probe-off   撤除探针（定案后不留驻）
        --restore <bak>  从备份回滚

纪律：
  · 用户级文件任何写操作前必先备份到 logs/ide_takeover_backups/ 并留痕 logs/ide_takeover_changes.jsonl；
  · 只动 hooks 段；其余键原样保留；JSON 写入后必须回读校验；失败一律 restore；
  · 路径一律正斜杠（PortableGit bash 会吞反斜杠转义）；禁止硬编业务仓路径（引擎母唯一 = 本仓）。
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ROOT_FWD = ROOT.resolve().as_posix()
HOOKS_DIR = f"{ROOT_FWD}/.qoder/hooks"
RUNNER = f"{HOOKS_DIR}/_guard_runner.py"
PROBE = f"{ROOT_FWD}/scripts/agent/host_payload_probe.py"
GATE_CMD = f"python {ROOT_FWD}/scripts/agent/agent_router.py gate"
WORKBUDDY_USER_SETTINGS = Path.home() / ".workbuddy" / "settings.json"
BACKUP_DIR = ROOT / "logs" / "ide_takeover_backups"
TRACE = ROOT / "logs" / "ide_takeover_changes.jsonl"
CODEX_PROJECT_CONFIG = ROOT / ".codex" / "config.toml"
CODEX_SKILLS_LINK = ROOT / ".agents" / "skills"
CODEX_SKILLS_TARGET = ROOT / ".cursor" / "skills"
CODEX_AGENTS_LINK = ROOT / ".codex" / "agents"
CODEX_AGENTS_TARGET = ROOT / ".cursor" / "agents"

# 旧引擎母前缀（业务仓）——重定位的靶子；正/反斜杠两态
OLD_PREFIXES = (
    "<业务仓>/.qoder/hooks/",
    "<业务仓>\\.qoder\\hooks\\",
)

# ================================================================
# __siqqis_core_manifest__ · 元元治理自登记（pipeline-capability-manifest-discipline §2）
# ================================================================
__siqqis_core_manifest__ = {
    "dimension": "governance",
    "chain": "siqqis_core-ide-host-takeover",
    "description": (
        "宿主接线器官（IDE接管统一方案 W2/W3）· 渲染并部署各宿主 wiring（opencode hooks.json / "
        "workbuddy 用户级与项目级 settings.json）· 用户级改动备份+留痕+回滚 · payload 探针注册/撤除"
    ),
    "upstream": ["config/ide_hosts.json", ".qoder/hooks/*.py", "scripts/agent/host_payload_probe.py"],
    "downstream": [".opencode/hooks.json", ".workbuddy/settings.json", "~/.workbuddy/settings.json"],
    "capabilities": [
        {
            "id": "host_wire",
            "file": "scripts/agent/host_wire.py",
            "kind": "ide_host_wiring",
            "type": "script",
            "tier": "core",
            "description": "接线器官：--check/--apply/--probe-on/--probe-off/--restore；引擎母唯一（禁止硬编业务仓路径）",
            "health_probe": {"method": "file_exists", "target": "scripts/agent/host_wire.py"},
            "upstream": ["config/ide_hosts.json"],
            "downstream": [".opencode/hooks.json", ".workbuddy/settings.json"],
            "observability_surface": {
                "siqqis_panel": None,
                "api_endpoint": None,
                "rationale_if_none": "离线接线器 · 漂移由 --check exit 1 显式暴露 · 变更留痕 logs/ide_takeover_changes.jsonl。",
            },
            "sop_ref": "docs/platform/WORKBUDDY_HOST_TAKEOVER_PLAYBOOK.md",
        }
    ],
    "relates": ["docs/platform/IDE_HOST_UNIFICATION_SSOT.md", "docs/platform/OPENCODE_SIQQIS_PARALLEL_SETUP.md"],
}


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


def _trace(action: str, file: str, extra: dict | None = None) -> None:
    TRACE.parent.mkdir(parents=True, exist_ok=True)
    rec = {"ts": _now(), "action": action, "file": file, "reason": "IDE接管统一方案 W2/W3"}
    if extra:
        rec.update(extra)
    with TRACE.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(rec, ensure_ascii=False) + "\n")


def _backup(path: Path, tag: str) -> Path:
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    bak = BACKUP_DIR / f"{tag}.{time.strftime('%Y%m%d_%H%M%S')}.bak"
    shutil.copy2(path, bak)
    return bak


def _dump_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    json.loads(path.read_text(encoding="utf-8"))  # 回读校验，失败即抛


def _py(hook: str) -> str:
    return f"python {HOOKS_DIR}/{hook}.py"


def _runner(hook: str) -> str:
    return f"python {RUNNER} {hook}.py"


# ── 渲染：opencode ───────────────────────────────────────

def render_opencode_hooks() -> dict:
    return {
        "version": 1,
        "hooks": {
            "sessionStart": [
                {"command": GATE_CMD, "failClosed": False},
            ],
            "preToolUse": [
                {"command": f"python {PROBE} --host opencode", "matcher": "", "failClosed": False},
                {"command": _py("nssm-guard"), "matcher": "bash", "failClosed": False},
                {"command": _py("git-global-reset-guard"), "matcher": "bash", "failClosed": False},
                {"command": _py("funnel-enforce-guard"), "matcher": "skill,task", "failClosed": False},
            ],
            "postToolUse": [
                {"command": _py("post-edit-lint-hint"), "matcher": "edit,write", "failClosed": False},
                {"command": _py("kg-preflight-guard"), "matcher": "grep,glob,read", "failClosed": False},
            ],
            "beforeSubmitPrompt": [
                {"command": _py("zero-shot-inject"), "failClosed": False},
            ],
        },
    }


# ── 渲染：workbuddy ─────────────────────────────────────

# (事件, matcher, [hook 名]) —— 与用户级现状逐项等价的 10 hook 链
WORKBUDDY_CHAIN: list[tuple[str, str, list[str]]] = [
    ("UserPromptSubmit", "", ["zero-shot-inject"]),
    ("PreToolUse", ".*", ["mind-bootstrap-guard", "gate-guard"]),
    ("PreToolUse", "Bash", ["nssm-guard", "git-global-reset-guard", "nginx-restart-guard", "tool-sequence-combined"]),
    ("PreToolUse", "Write|Edit", ["scope-filename-guard"]),
    ("PreToolUse", "Grep|Glob|Read", ["scope-filename-guard", "tool-sequence-combined"]),
    ("PreToolUse", "Skill|Task", ["funnel-enforce-guard"]),
    ("PostToolUse", "Write|Edit", ["post-edit-lint-hint", "engine-worker-stale-guard"]),
    ("PostToolUse", ".*", ["search-depth-guard", "pitfall-inject-guard"]),
]


def render_workbuddy_settings(relative: bool) -> dict:
    """relative=True → 命令用 「python .qoder/hooks/<h>.py」（项目级）；否则走母仓 runner（用户级目标态）。"""
    hooks: dict[str, list[dict]] = {}
    for event, matcher, names in WORKBUDDY_CHAIN:
        entries = []
        for name in names:
            cmd = f"python .qoder/hooks/{name}.py" if relative else _runner(name)
            entries.append({"type": "command", "command": cmd, "timeout": 15})
        hooks.setdefault(event, []).append({"matcher": matcher, "hooks": entries} if matcher else {"hooks": entries})
    return {"hooks": hooks}


def _needs_retarget(data: dict) -> int:
    count = 0
    for blocks in (data.get("hooks") or {}).values():
        for block in blocks:
            for h in block.get("hooks") or []:
                cmd = h.get("command") or ""
                if any(p in cmd for p in OLD_PREFIXES):
                    count += 1
    return count


def _has_probe(data: dict) -> bool:
    for blocks in (data.get("hooks") or {}).values():
        for block in blocks:
            for h in block.get("hooks") or []:
                if "host_payload_probe" in (h.get("command") or ""):
                    return True
    return False


def _apply_retarget(data: dict) -> int:
    count = 0
    for blocks in (data.get("hooks") or {}).values():
        for block in blocks:
            for h in block.get("hooks") or []:
                cmd = h.get("command") or ""
                new = cmd
                for p in OLD_PREFIXES:
                    new = new.replace(p, f"{HOOKS_DIR}/")
                if new != cmd:
                    h["command"] = new
                    count += 1
    return count


def _probe_entry(tool_side: bool) -> dict:
    entry = {"type": "command", "command": f"python {PROBE} --host workbuddy", "timeout": 10}
    return {"matcher": ".*", "hooks": [entry]} if tool_side else {"hooks": [entry]}


def _remove_probe(data: dict) -> int:
    removed = 0
    for event, blocks in list((data.get("hooks") or {}).items()):
        for block in blocks:
            kept = []
            for h in block.get("hooks") or []:
                if "host_payload_probe" in (h.get("command") or ""):
                    removed += 1
                else:
                    kept.append(h)
            block["hooks"] = kept
        data["hooks"][event] = [b for b in blocks if b.get("hooks")]
    return removed


# ── 各目标执行 ───────────────────────────────────────────

# ── 渲染：codex（项目级 .codex/config.toml [hooks]，W6b 实证触发）──

# (事件, matcher, [hook 名]) —— Codex 事件名 PascalCase；hook subprocess cwd=项目根
CODEX_CHAIN: list[tuple[str, str, list[str]]] = [
    ("SessionStart", "", ["mind-bootstrap-guard"]),
    ("UserPromptSubmit", "", ["zero-shot-inject"]),
    ("PreToolUse", ".*", ["gate-guard"]),
    ("PreToolUse", "Bash", ["nssm-guard", "git-global-reset-guard"]),
]


def _toml_str(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def render_codex_hooks_toml() -> str:
    """渲染 .codex/config.toml 的 [hooks] 段（Codex 原生 schema：事件=数组，元素={matcher?,hooks:[{type,command,timeoutSec?}]}）。"""
    lines = ["# SIQQIS_CORE Codex 宿主接线（由 scripts/agent/host_wire.py codex --project --apply 渲染；禁手改）", "[hooks]"]
    by_event: dict[str, list[tuple[str, list[str]]]] = {}
    for event, matcher, names in CODEX_CHAIN:
        by_event.setdefault(event, []).append((matcher, names))
    for event, groups in by_event.items():
        parts = []
        for matcher, names in groups:
            handlers = ", ".join(
                "{ type = " + _toml_str("command") + ", command = " + _toml_str(_py(name)) + ", timeoutSec = 15 }"
                for name in names
            )
            if matcher:
                parts.append("{ matcher = " + _toml_str(matcher) + ", hooks = [" + handlers + "] }")
            else:
                parts.append("{ hooks = [" + handlers + "] }")
        lines.append(event + " = [" + ", ".join(parts) + "]")
    return "\n".join(lines) + "\n"


_CODEX_HOOKS_MARK = "# SIQQIS_CORE Codex 宿主接线"


def _strip_codex_hooks_section(text: str) -> str:
    """移除既有 SIQQIS_CORE hooks 段（标记行 + [hooks] 表，直到下一个顶层 [section]），保留其余键。"""
    out: list[str] = []
    skipping = False
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith(_CODEX_HOOKS_MARK):
            skipping = True
            continue
        if skipping:
            # 下一个顶层 section 头（以 [ 开头且非 [hooks...]）→ 停止跳过并保留该行
            if stripped.startswith("[") and not stripped.startswith("[hooks"):
                skipping = False
                out.append(line)
            # 否则（[hooks] 本体/事件行/空行）继续跳过
            continue
        out.append(line)
    while out and not out[-1].strip():
        out.pop()
    return "\n".join(out)


def merge_codex_config(existing: str, rendered: str) -> str:
    """把 rendered([hooks] 段) 合并进 existing（保留用户其他键/段）。"""
    base = _strip_codex_hooks_section(existing).rstrip("\n")
    return (base + "\n\n" if base else "") + rendered


# ── junction 直读器官（单源零复制；W6c）──

def _junction_ok(link: Path, target: Path) -> bool:
    """link 是指向 target 的 junction 且 target 存在 → True。"""
    if not target.is_dir():
        return False
    try:
        if not (link.exists() and (link.is_junction() if hasattr(link, "is_junction") else os.path.isjunction(link))):
            return False
    except OSError:
        return False
    try:
        return os.path.realpath(link) == os.path.realpath(target)
    except OSError:
        return False


def _make_junction(link: Path, target: Path) -> None:
    """建 junction（Windows mklink /J，CREATE_NO_WINDOW）。已存在则先移除。"""
    import subprocess
    if link.exists():
        try:
            link.rmdir()
        except OSError:
            import shutil
            shutil.rmtree(link)
    link.parent.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(link), str(target)],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if proc.returncode != 0:
        raise SystemExit(f"[fail] junction 创建失败 {link} -> {target}: {proc.stdout}{proc.stderr}")


JUNCTIONS: list[tuple[Path, Path]] = [
    (CODEX_SKILLS_LINK, CODEX_SKILLS_TARGET),
    (CODEX_AGENTS_LINK, CODEX_AGENTS_TARGET),
]


def act_codex_project(mode: str, dry: bool) -> int:
    rendered = render_codex_hooks_toml()
    if mode == "check":
        drift = 0
        if not CODEX_PROJECT_CONFIG.is_file():
            print("[check] .codex/config.toml 缺失 → 需 --apply")
            drift += 1
        else:
            current = CODEX_PROJECT_CONFIG.read_text(encoding="utf-8")
            if current != merge_codex_config(current, rendered):
                print("[check] .codex/config.toml 漂移 → 需 --apply")
                drift += 1
            else:
                print("[check] .codex/config.toml 一致")
        for link, target in JUNCTIONS:
            if _junction_ok(link, target):
                print(f"[check] junction 一致 {link.relative_to(ROOT).as_posix()} -> {target.relative_to(ROOT).as_posix()}")
            else:
                rel = link.relative_to(ROOT).as_posix()
                tgt = target.relative_to(ROOT).as_posix()
                print(f"[check] junction 缺失/漂移 {rel} -> {tgt} → 需 --apply")
                drift += 1
        for i in policy_conformance():
            tag = "[check][policy][pending]" if i.startswith("PENDING ") else "[check][policy]"
            print(f"{tag} {i[len('PENDING '):] if i.startswith('PENDING ') else i}")
            if not i.startswith("PENDING "):
                drift += 1
        return 1 if drift else 0
    if dry:
        print(rendered[:500])
        for link, target in JUNCTIONS:
            print(f"[dry-run] junction {link.relative_to(ROOT).as_posix()} -> {target.relative_to(ROOT).as_posix()}")
        return 0
    existed = CODEX_PROJECT_CONFIG.is_file()
    CODEX_PROJECT_CONFIG.parent.mkdir(parents=True, exist_ok=True)
    existing = CODEX_PROJECT_CONFIG.read_text(encoding="utf-8") if existed else ""
    CODEX_PROJECT_CONFIG.write_text(merge_codex_config(existing, rendered), encoding="utf-8")
    _trace("codex_project_hooks_apply", ".codex/config.toml", {"merged": existed})
    print("[apply] .codex/config.toml [hooks] 段已合并写入（其余键保留）")
    for link, target in JUNCTIONS:
        if _junction_ok(link, target):
            print(f"[apply] junction 已在位 {link.relative_to(ROOT).as_posix()}")
            continue
        _make_junction(link, target)
        _trace("codex_project_junction_apply", link.relative_to(ROOT).as_posix(),
               {"target": target.relative_to(ROOT).as_posix()})
        print(f"[apply] junction 已建 {link.relative_to(ROOT).as_posix()} -> {target.relative_to(ROOT).as_posix()}")
    return 0


# ── 政策一致性（P1-A：wiring_policy 的生产消费点）─────────────

_HOSTS_CONFIG = ROOT / "config" / "ide_hosts.json"


def load_hosts_config() -> dict:
    return json.loads(_HOSTS_CONFIG.read_text(encoding="utf-8"))


def _hook_name_from_cmd(cmd: str) -> str | None:
    """从 hook 命令串提取 hook 脚本名（<name>.py），非 hook 命令返回 None。"""
    if ".qoder/hooks/" not in cmd:
        return None
    tail = cmd.split(".qoder/hooks/")[-1].strip()
    name = tail.split()[0] if tail else ""
    if name.endswith(".py"):
        name = name[:-3]
    if name.startswith("_guard_runner"):
        return None
    return name or None


def _qoder_cn_project_guard_set() -> set[str]:
    """从项目级接线 SSOT（.qoder/settings.json）解析实际承载的守卫集——Qoder CN 直读同一面，
    以真实接线而非第二份清单参与政策对账（防『台账有、执法面无』的纸面闭环）。"""
    settings = ROOT / ".qoder" / "settings.json"
    if not settings.is_file():
        return set()
    data = json.loads(settings.read_text(encoding="utf-8-sig"))
    out: set[str] = set()
    for cmd in _flat_hook_cmds(data):
        name = _hook_name_from_cmd(cmd)
        if name:
            out.add(name)
    return out


def _host_guard_sets() -> dict[str, set[str]]:
    """各宿主渲染链实际承载的守卫集合。"""
    oc: set[str] = set()
    for _ev, arr in render_opencode_hooks()["hooks"].items():
        for it in arr:
            n = _hook_name_from_cmd(it.get("command", ""))
            if n:
                oc.add(n)
    wb = {n for _e, _m, ns in WORKBUDDY_CHAIN for n in ns}
    cx = {n for _e, _m, ns in CODEX_CHAIN for n in ns}
    qcn = _qoder_cn_project_guard_set() | {n for _e, _m, ns in QODER_CN_USER_CHAIN for n in ns}
    return {"opencode": oc, "workbuddy": wb, "codex": cx, "qoder-cn": qcn}


def policy_conformance() -> list[str]:
    """校验各宿主渲染链与 wiring_policy 一致。返回违规清单（空=合规）。

    规则：
      · safety_all_hosts     —— 所有宿主必备（无非业务豁免）；
      · session_critical     —— 所有宿主必备，除非 policy._conformance_exemptions 显式声明 pending；
      · scope_onetake_mvp_only —— 仅 business_hosts 可投，其余宿主不得出现。
    """
    cfg = load_hosts_config()
    pol = cfg["wiring_policy"]
    safety = set(pol["safety_all_hosts"])
    crit = set(pol["session_critical"])
    biz = set(pol["scope_onetake_mvp_only"])
    business_hosts = set(pol.get("business_hosts", []))
    exempt = pol.get("_conformance_exemptions", {})

    issues: list[str] = []
    for host, guards in _host_guard_sets().items():
        ex = exempt.get(host, {})
        ex_crit = set(ex.get("session_critical", []))
        missing_safety = safety - guards
        missing_crit = crit - guards
        pending_crit = missing_crit & ex_crit
        real_missing_crit = missing_crit - ex_crit
        illegal_biz = (guards & biz) if host not in business_hosts else set()
        if missing_safety:
            issues.append(f"{host}: 缺 safety_all_hosts {sorted(missing_safety)}")
        if real_missing_crit:
            issues.append(f"{host}: 缺 session_critical {sorted(real_missing_crit)}")
        if pending_crit:
            reason = ex.get("reason", "")
            issues.append(f"PENDING {host}: session_critical {sorted(pending_crit)} 后置（{reason}）")
        if illegal_biz:
            issues.append(f"{host}: 非业务宿主误投业务守卫 {sorted(illegal_biz)}")
    return issues


def act_policy(mode: str, dry: bool) -> int:
    issues = policy_conformance()
    hard = [i for i in issues if not i.startswith("PENDING ")]
    pending = [i for i in issues if i.startswith("PENDING ")]
    if mode == "check":
        for i in pending:
            print(f"[policy][pending] {i[len('PENDING '):]}")
        if hard:
            print("[policy] 不合规：")
            for i in hard:
                print(f"  - {i}")
            return 1
        print("[policy] 合规（wiring_policy 与各宿主渲染链一致；pending 项如上，计划内后置）" if pending
              else "[policy] 合规（wiring_policy 与各宿主渲染链一致）")
        return 0
    # dry / apply 对 policy 无写入语义，仅输出
    print(json.dumps(load_hosts_config()["wiring_policy"], ensure_ascii=False, indent=2))
    return 0 if not issues else 1


def act_opencode_project(mode: str, dry: bool) -> int:
    target = ROOT / ".opencode" / "hooks.json"
    rendered = render_opencode_hooks()
    if mode == "check":
        if not target.is_file():
            print("[check] opencode hooks.json 缺失 → 需 --apply")
            return 1
        current = json.loads(target.read_text(encoding="utf-8"))
        ok = current == rendered
        print(f"[check] opencode hooks.json {'一致' if ok else '漂移（需 --apply）'}")
        pol_issues = policy_conformance()
        for i in pol_issues:
            tag = "[check][policy][pending]" if i.startswith("PENDING ") else "[check][policy]"
            print(f"{tag} {i[len('PENDING '):] if i.startswith('PENDING ') else i}")
        hard = [i for i in pol_issues if not i.startswith("PENDING ")]
        return 0 if (ok and not hard) else 1
    if dry:
        print(json.dumps(rendered, ensure_ascii=False, indent=2)[:400])
        return 0
    existed = target.is_file()
    _dump_json(target, rendered)
    _trace("opencode_hooks_json_apply", ".opencode/hooks.json", {"overwrote": existed})
    print("[apply] .opencode/hooks.json 已写入")
    return 0


def act_workbuddy_project(mode: str, dry: bool) -> int:
    target = ROOT / ".workbuddy" / "settings.json"
    rendered = render_workbuddy_settings(relative=True)
    if mode == "check":
        if not target.is_file():
            print("[check] .workbuddy/settings.json 缺失 → 需 --apply")
            return 1
        current = json.loads(target.read_text(encoding="utf-8"))
        ok = current == rendered
        print(f"[check] .workbuddy/settings.json {'一致' if ok else '漂移（需 --apply）'}")
        pol_issues = policy_conformance()
        for i in pol_issues:
            tag = "[check][policy][pending]" if i.startswith("PENDING ") else "[check][policy]"
            print(f"{tag} {i[len('PENDING '):] if i.startswith('PENDING ') else i}")
        hard = [i for i in pol_issues if not i.startswith("PENDING ")]
        return 0 if (ok and not hard) else 1
    if dry:
        print(json.dumps(rendered, ensure_ascii=False, indent=2)[:400])
        return 0
    _dump_json(target, rendered)
    _trace("workbuddy_project_settings_apply", ".workbuddy/settings.json")
    print("[apply] .workbuddy/settings.json 已写入")
    return 0


def render_workbuddy_user_hooks() -> dict:
    """用户级 hooks 段（事件字典）：WORKBUDDY_CHAIN 以母仓 runner 格式渲染。"""
    return render_workbuddy_settings(relative=False)["hooks"]


def _merge_user_hooks(data: dict, rendered_hooks: dict) -> tuple[dict, int]:
    """保留非 hooks 键 + 探针条目；hooks 段替换为 rendered。返回 (new_data, 探针数)。"""
    probes: list[tuple[str, dict]] = []
    for event, blocks in (data.get("hooks") or {}).items():
        for b in blocks:
            for h in b.get("hooks", []):
                if "host_payload_probe" in (h.get("command") or ""):
                    entry = {"type": "command", "command": h["command"]}
                    if "timeout" in h:
                        entry["timeout"] = h["timeout"]
                    probes.append((event, {"matcher": b.get("matcher", ""), "hooks": [entry]}))
    for event, block in probes:
        rendered_hooks.setdefault(event, []).append(block)
    new = {k: v for k, v in data.items() if k != "hooks"}
    new["hooks"] = rendered_hooks
    return new, len(probes)


def act_workbuddy_user(mode: str, dry: bool, restore_from: str | None) -> int:
    path = WORKBUDDY_USER_SETTINGS
    if not path.is_file():
        print(f"[fail] 用户级 settings 不存在: {path}")
        return 1

    if mode == "restore":
        if not restore_from:
            print("[fail] --restore 需要备份文件路径")
            return 1
        src = Path(restore_from)
        if not src.is_file():
            print(f"[fail] 备份不存在: {src}")
            return 1
        bak = _backup(path, "workbuddy_user_settings_pre_restore")
        shutil.copy2(src, path)
        json.loads(path.read_text(encoding="utf-8"))
        _trace("workbuddy_user_restore", str(path), {"from": str(src), "pre_restore_backup": bak.name})
        print(f"[restore] 已回滚自 {src}（回滚前快照={bak.name}）")
        return 0

    data = json.loads(path.read_text(encoding="utf-8"))

    if mode == "check":
        need = _needs_retarget(data)
        probe = _has_probe(data)
        print(f"[check] 用户级 hooks：待重定位={need} 探针在场={probe}")
        drift = need > 0
        if drift:
            print("   → 需 --apply（重定位）")
        return 1 if drift else 0

    if mode == "sync":
        rendered_hooks = render_workbuddy_user_hooks()
        new_data, nprobes = _merge_user_hooks(data, rendered_hooks)
        # 校验：safety_all_hosts 齐全
        flat = {h.get("command", "") for blocks in new_data["hooks"].values() for b in blocks for h in b.get("hooks", [])}
        missing = [g for g in ("nssm-guard", "git-global-reset-guard") if not any(g in c for c in flat)]
        if missing:
            print(f"[fail] sync 渲染缺安全线: {missing}")
            return 1
        if dry:
            print(f"[dry-run] sync：hooks 段 → WORKBUDDY_CHAIN（{sum(len(b.get('hooks',[])) for bl in new_data['hooks'].values() for b in bl)} 条，探针={nprobes}）")
            return 0
        bak = _backup(path, "workbuddy_user_settings_pre_sync")
        _dump_json(path, new_data)
        verify = json.loads(path.read_text(encoding="utf-8"))
        vflat = {h.get("command", "") for blocks in verify["hooks"].values() for b in blocks for h in b.get("hooks", [])}
        vmiss = [g for g in ("nssm-guard", "git-global-reset-guard") if not any(g in c for c in vflat)]
        if vmiss:
            shutil.copy2(bak, path)
            print(f"[fail] sync 回读缺安全线 {vmiss}，已回滚（备份={bak.name}）")
            return 1
        _trace("workbuddy_user_sync", str(path), {"probes": nprobes, "backup": bak.name})
        print(f"[apply] 用户级 sync 完成（WORKBUDDY_CHAIN 全量，探针={nprobes}，备份={bak.name}）")
        return 0

    if mode in ("probe-on", "probe-off"):
        hooks = data.setdefault("hooks", {})
        if mode == "probe-on":
            if _has_probe(data):
                print("[no-op] 探针已在场")
                return 0
            hooks.setdefault("PreToolUse", []).insert(0, _probe_entry(tool_side=True))
            hooks.setdefault("UserPromptSubmit", []).append(_probe_entry(tool_side=False))
            write_desc, count = "探针注册", 2
        else:
            count = _remove_probe(data)
            if count == 0:
                print("[no-op] 探针不在场")
                return 0
            write_desc = "探针撤除"
        if dry:
            print(f"[dry-run] 将执行：{write_desc}（条目={count}）")
            return 0
        bak = _backup(path, "workbuddy_user_settings")
        _dump_json(path, data)
        _trace(f"workbuddy_user_probe_{'on' if mode == 'probe-on' else 'off'}", str(path),
               {"entries": count, "backup": bak.name})
        print(f"[apply] {write_desc} 完成（条目={count}，备份={bak.name}）")
        return 0

    # mode == "apply"：重定位
    count = _apply_retarget(data)
    if count == 0:
        print("[no-op] 无旧前缀可重定位（已是目标态）")
        return 0
    if dry:
        print(f"[dry-run] 将重定位 {count} 条命令 → 母仓 runner")
        return 0
    bak = _backup(path, "workbuddy_user_settings")
    _dump_json(path, data)
    verify = json.loads(path.read_text(encoding="utf-8"))
    left = _needs_retarget(verify)
    if left:
        shutil.copy2(bak, path)
        print(f"[fail] 重写后仍有 {left} 条旧前缀，已自动回滚（备份={bak.name}）")
        return 1
    _trace("workbuddy_user_retarget", str(path), {"commands": count, "backup": bak.name})
    print(f"[apply] 用户级重定位完成（{count} 条 → 母仓 runner，备份={bak.name}）")
    return 0


# ── 渲染：qoder-cn（W8 · 2026-10-09 全面接管）────────────────
# 实证面（本窗取证）：Qoder CN = @qoder-ai/qoder-cn-agent-sdk（Claude-Code 血统换牌），
# 项目级 `.qoder/{settings.json,hooks,skills,agents,commands}` 兼容面直读生效（30 条 hooks
# 拦过本窗、62 skills/27 agents/5 commands 在会话内可见）；用户级面 = ~/.qoder-cn/。
# 用户级只接「所有宿主必备」安全线：nssm/git-global-reset 按命令文本判型，跨项目零误拦；
# 心智/gate 链依赖本仓 state 目录，留项目级，避免在其他项目空转或误阻断。
QODER_CN_USER_SETTINGS = Path.home() / ".qoder-cn" / "settings.json"
SIQQIS_HOOK_MARK = ".qoder/hooks/"

QODER_CN_USER_CHAIN: list[tuple[str, str, list[str]]] = [
    ("PreToolUse", "Bash", ["nssm-guard", "git-global-reset-guard"]),
]


def render_qoder_cn_user_hooks() -> dict:
    hooks: dict[str, list[dict]] = {}
    for event, matcher, names in QODER_CN_USER_CHAIN:
        entries = [{"type": "command", "command": _runner(name), "timeout": 15} for name in names]
        hooks.setdefault(event, []).append({"matcher": matcher, "hooks": entries})
    return hooks


def _merge_hooks_preserving_foreign(data: dict, rendered_hooks: dict) -> tuple[dict, int]:
    """多租户合并：剔掉 SIQQIS_CORE 自有条目（命令含 .qoder/hooks/）后替换为 rendered，
    其余条目（宿主自有/第三方 hook、探针）原样保留。返回 (new_data, 保留的外来条目数)。"""
    foreign: dict[str, list[dict]] = {}
    foreign_count = 0
    for event, blocks in (data.get("hooks") or {}).items():
        for block in blocks:
            kept = []
            for h in block.get("hooks") or []:
                cmd = h.get("command") or ""
                if SIQQIS_HOOK_MARK in cmd and "host_payload_probe" not in cmd:
                    continue
                kept.append(h)
                foreign_count += 1
            if kept:
                foreign.setdefault(event, []).append({**{k: v for k, v in block.items() if k != "hooks"}, "hooks": kept})
    merged: dict[str, list[dict]] = {}
    for event, blocks in foreign.items():
        merged.setdefault(event, []).extend(blocks)
    for event, blocks in rendered_hooks.items():
        merged.setdefault(event, []).extend(blocks)
    new = {k: v for k, v in data.items() if k != "hooks"}
    new["hooks"] = merged
    return new, foreign_count


def _flat_hook_cmds(data: dict) -> set[str]:
    return {h.get("command", "")
            for blocks in (data.get("hooks") or {}).values()
            for b in blocks for h in b.get("hooks", [])}


def act_qoder_cn_user(mode: str, dry: bool, restore_from: str | None) -> int:
    path = QODER_CN_USER_SETTINGS
    if not path.is_file():
        print(f"[fail] 用户级 settings 不存在: {path}")
        return 1
    data = json.loads(path.read_text(encoding="utf-8-sig"))

    if mode == "restore":
        if not restore_from:
            print("[fail] --restore 需要备份文件路径")
            return 1
        src = Path(restore_from)
        if not src.is_file():
            print(f"[fail] 备份不存在: {src}")
            return 1
        bak = _backup(path, "qoder_cn_user_settings_pre_restore")
        shutil.copy2(src, path)
        json.loads(path.read_text(encoding="utf-8"))
        _trace("qoder_cn_user_restore", str(path), {"from": str(src), "pre_restore_backup": bak.name})
        print(f"[restore] 已回滚自 {src}（回滚前快照={bak.name}）")
        return 0

    if mode == "check":
        flat = _flat_hook_cmds(data)
        missing = [g for g in ("nssm-guard", "git-global-reset-guard") if not any(g in c for c in flat)]
        stale = [c for c in flat if SIQQIS_HOOK_MARK in c and not c.startswith(f"python {RUNNER}")
                 and "host_payload_probe" not in c]
        siqqis_core_n = len([c for c in flat if SIQQIS_HOOK_MARK in c])
        if missing or stale:
            if missing:
                print(f"[check] 用户级安全线缺失 {missing} → 需 --apply")
            if stale:
                print(f"[check] 非 runner 形态的 SIQQIS_CORE hook {len(stale)} 条 → 需 --apply 收敛")
            return 1
        print(f"[check] 用户级 hooks 一致（SIQQIS_CORE 条目={siqqis_core_n}，safety_all_hosts 齐全）")
        for i in policy_conformance():
            tag = "[check][policy][pending]" if i.startswith("PENDING ") else "[check][policy]"
            print(f"{tag} {i[len('PENDING '):] if i.startswith('PENDING ') else i}")
        return 1 if [i for i in policy_conformance() if not i.startswith("PENDING ")] else 0

    if mode in ("probe-on", "probe-off"):
        hooks = data.setdefault("hooks", {})
        if mode == "probe-on":
            if _has_probe(data):
                print("[no-op] 探针已在场")
                return 0
            entry = {"type": "command", "command": f"python {PROBE} --host qoder-cn", "timeout": 10}
            hooks.setdefault("PreToolUse", []).insert(0, {"matcher": ".*", "hooks": [entry]})
            hooks.setdefault("UserPromptSubmit", []).append({"hooks": [entry]})
            desc, count = "探针注册", 2
        else:
            count = _remove_probe(data)
            if count == 0:
                print("[no-op] 探针不在场")
                return 0
            desc = "探针撤除"
        if dry:
            print(f"[dry-run] 将执行：{desc}（条目={count}）")
            return 0
        bak = _backup(path, "qoder_cn_user_settings")
        _dump_json(path, data)
        _trace(f"qoder_cn_user_probe_{'on' if mode == 'probe-on' else 'off'}", str(path),
               {"entries": count, "backup": bak.name})
        print(f"[apply] {desc} 完成（条目={count}，备份={bak.name}）")
        return 0

    # apply/sync：hooks 段 → QODER_CN_USER_CHAIN（保留外来条目，只替换 SIQQIS_CORE 自有段）
    rendered = render_qoder_cn_user_hooks()
    new_data, kept = _merge_hooks_preserving_foreign(data, rendered)
    flat = _flat_hook_cmds(new_data)
    missing = [g for g in ("nssm-guard", "git-global-reset-guard") if not any(g in c for c in flat)]
    if missing:
        print(f"[fail] 渲染缺安全线: {missing}")
        return 1
    if dry:
        print(f"[dry-run] sync：hooks 段 → QODER_CN_USER_CHAIN（保留外来条目={kept}）")
        print(json.dumps(new_data["hooks"], ensure_ascii=False, indent=2)[:600])
        return 0
    bak = _backup(path, "qoder_cn_user_settings_pre_sync")
    _dump_json(path, new_data)
    verify = json.loads(path.read_text(encoding="utf-8"))
    vflat = _flat_hook_cmds(verify)
    vmiss = [g for g in ("nssm-guard", "git-global-reset-guard") if not any(g in c for c in vflat)]
    if vmiss:
        shutil.copy2(bak, path)
        print(f"[fail] 回读缺安全线 {vmiss}，已回滚（备份={bak.name}）")
        return 1
    _trace("qoder_cn_user_sync", str(path), {"foreign_kept": kept, "backup": bak.name})
    print(f"[apply] 用户级 sync 完成（QODER_CN_USER_CHAIN，保留外来条目={kept}，备份={bak.name}）")
    return 0


def act_qoder_cn_project(mode: str, dry: bool) -> int:
    """项目级对账：`.qoder/settings.json` 即接线 SSOT（手改面），本器只判健康不写。"""
    settings = ROOT / ".qoder" / "settings.json"
    if not settings.is_file():
        print("[check] .qoder/settings.json 缺失 → Qoder CN 项目级执法面无源")
        return 1
    data = json.loads(settings.read_text(encoding="utf-8-sig"))
    flat = _flat_hook_cmds(data)
    need = {
        "mind-bootstrap-guard": "session_critical",
        "gate-guard": "session_critical",
        "zero-shot-inject": "session_critical",
        "nssm-guard": "safety_all_hosts",
        "git-global-reset-guard": "safety_all_hosts",
        "host_session_anchor": "host_identity(W8)",
    }
    missing = [f"{g}({tag})" for g, tag in need.items() if not any(g in c for c in flat)]
    if missing:
        print("[check] Qoder CN 项目级接线漂移：")
        for m in missing:
            print(f"   - 缺 {m}")
        return 1
    if mode == "check":
        print(f"[check] Qoder CN 项目级接线健康（SIQQIS_CORE hook 条目={len(flat)}，关键守卫 6/6 在场，含 SessionStart 身份登记）")
        return 0
    if dry:
        print("[dry-run] 项目级面无需渲染：改 .qoder/settings.json 源即可（本器不写）")
        return 0
    print("[apply] 项目级 SSOT 即 .qoder/settings.json，内容由手改源承担；本器 --project 仅提供 --check 对账。")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="SIQQIS_CORE 宿主接线器官（W2/W3/W8）")
    parser.add_argument("host", choices=["workbuddy", "opencode", "codex", "qoder-cn"])
    scope = parser.add_mutually_exclusive_group(required=True)
    scope.add_argument("--user", action="store_true", help="用户级（workbuddy / qoder-cn）")
    scope.add_argument("--project", action="store_true", help="项目级（仓内）")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--apply", action="store_true")
    mode.add_argument("--sync", action="store_true", help="用户级 hooks 段 → WORKBUDDY_CHAIN 全量投影（保留非 hooks 键+探针）")
    mode.add_argument("--probe-on", action="store_true")
    mode.add_argument("--probe-off", action="store_true")
    mode.add_argument("--restore", metavar="BACKUP_FILE")
    mode.add_argument("--policy", action="store_true", help="仅校验 wiring_policy 与各宿主渲染链一致性")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    if args.policy:
        return act_policy("check", args.dry_run)

    if args.user and args.host not in ("workbuddy", "qoder-cn"):
        print("[fail] --user 目前仅 workbuddy / qoder-cn 支持")
        return 1
    if args.project and args.host == "qoder-cn":
        return act_qoder_cn_project("check" if args.check else "apply", args.dry_run)
    if args.project and args.host == "workbuddy":
        return act_workbuddy_project("check" if args.check else "apply", args.dry_run)
    if args.project and args.host == "opencode":
        return act_opencode_project("check" if args.check else "apply", args.dry_run)
    if args.project and args.host == "codex":
        return act_codex_project("check" if args.check else "apply", args.dry_run)
    if args.user and args.host == "qoder-cn":
        if args.check:
            return act_qoder_cn_user("check", args.dry_run, None)
        if args.apply or args.sync:
            return act_qoder_cn_user("sync", args.dry_run, None)
        if args.probe_on:
            return act_qoder_cn_user("probe-on", args.dry_run, None)
        if args.probe_off:
            return act_qoder_cn_user("probe-off", args.dry_run, None)
        if args.restore:
            return act_qoder_cn_user("restore", False, args.restore)
    if args.user:
        if args.check:
            return act_workbuddy_user("check", args.dry_run, None)
        if args.apply:
            return act_workbuddy_user("apply", args.dry_run, None)
        if args.sync:
            return act_workbuddy_user("sync", args.dry_run, None)
        if args.probe_on:
            return act_workbuddy_user("probe-on", args.dry_run, None)
        if args.probe_off:
            return act_workbuddy_user("probe-off", args.dry_run, None)
        if args.restore:
            return act_workbuddy_user("restore", False, args.restore)
    print("[fail] 未识别的参数组合")
    return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))