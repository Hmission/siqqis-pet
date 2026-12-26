#!/usr/bin/env python3
"""export_ide_assets.py — SIQQIS_CORE IDE 资产投影器（IDE接管统一方案 W1 · 单源多投影）

单源（母仓唯一手工编辑面）：
  skills   → .cursor/skills/（语义升格为宿主中立技能源）
  agents   → scripts/agent/agent_router_registry.py::AGENT_REGISTRY（复用 export_cursor_agents.render_agent 单一实现）
  commands → .cursor/commands/
生成物（禁止手改 · hash 对账）：
  .qoder/skills|agents|commands …（后续宿主在 config/ide_hosts.json 登记后同法投影）

用法：
  python scripts/agent/export_ide_assets.py skills   --apply|--check [--host qoder] [--force]
  python scripts/agent/export_ide_assets.py agents   --apply|--check
  python scripts/agent/export_ide_assets.py commands --apply|--check
  python scripts/agent/export_ide_assets.py all      --apply|--check
  python scripts/agent/export_ide_assets.py contracts --apply|--check   # 宿主薄契约（WORKBUDDY.md / .opencode/AGENTS.md）
  python scripts/agent/export_ide_assets.py baseline          # W0 冻结快照（只读外仓）

纪律：
  · 单源：任何宿主表面内容问题一律改源后重投影，禁止在生成物上打补丁；
  · 防手改：目标文件在 manifest 记录之后又被改动 → --apply 拒绝覆盖（除非 --force）；
  · 不做兜底：三方对账（源=生成物=manifest）任何不一致都以 exit 1 显式失败；
  · 引用闭包门（ADR-0393）：命令面委派目标须在目标宿主可解析集内（否则须 `宿主回退：` 锚且该行点名）；技能面相对引用按目标位置解析须存在；--check 记为漂移，--apply 默认拒投影（--force 显式放行）。
  · skills/commands 为逐字节镜像；agents 沿用 SIQQIS_GENERATED_CURSOR_AGENT 标记（Qoder 版仅替换 frontmatter 行）。
  · 技能源 SKILL.md frontmatter 必须含 name+description（宿主智能体/技能面硬要求）；--check 检出、--apply 默认拒绝直至修源（2026-09-18 血证：缺 description 的 SKILL.md 被投进 .qoder/skills 后 Qoder 智能体报“未启用”）。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

# 本工具输出（[check]/[apply] 行数与“漂移=N”）是被管道与守卫消费的面，管道下 stdout 回落 GBK
# → 下游按 UTF-8 读全是乱码（实证：子仓面验收探针因此把 rc=0 的全绿误判为 FAIL）。
# 家规：守卫/CLI 脚本导入段自钉 UTF-8，不依赖 import safe_stage 的被动副作用。
for _s in (sys.stdout, sys.stderr):
    if hasattr(_s, "reconfigure"):
        _s.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = ROOT / "config" / "ide_hosts.json"
MANIFEST_PATH = ROOT / "data" / "governance" / "ide_assets_manifest.json"
BASELINE_PATH = ROOT / "data" / "governance" / "ide_takeover_w0_baseline.json"

# 跨仓投影（W2.2）：源永远在母仓（ROOT），目标仓根可切换。默认 None = 投本仓，
# 此时一切行为与改造前逐字节相同（保住母仓既有三宿主漂移=0 的绿态）。
TARGET_ROOT: Path | None = None
TARGET_REPO_ID: str | None = None


def target_root() -> Path:
    return TARGET_ROOT if TARGET_ROOT is not None else ROOT


def manifest_path() -> Path:
    """跨仓投影用独立 hash 账本，禁污染母仓自己的 manifest。"""
    if TARGET_REPO_ID:
        return ROOT / "data" / "governance" / f"ide_assets_manifest_{TARGET_REPO_ID}.json"
    return MANIFEST_PATH


def set_target_repo(repo_id: str) -> None:
    """按 repo_registry 派生目标仓根（W0.3 单点），不在表 → INPUT_BAD 不猜路径。"""
    global TARGET_ROOT, TARGET_REPO_ID
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from utils.repo_identity import load_registry_with_status, registry_paths

    reg, err = load_registry_with_status()
    if err:
        raise SystemExit(f"[INPUT_BAD] 注册表不可用: {err}")
    p = registry_paths(reg).get(repo_id)
    if not p:
        raise SystemExit(f"[INPUT_BAD] repo_id={repo_id!r} 不在 config/repo_registry.json → 不猜路径")
    mother = str((reg.get("authority") or {}).get("mother_repo_id") or "")
    if repo_id == mother:
        raise SystemExit("[INPUT_BAD] 目标是母仓自身，请用不带 --repo 的常规投影（避免账本分叉）")
    TARGET_ROOT = Path(p)
    TARGET_REPO_ID = repo_id

QODER_TOOLS_LINE = "tools: Read, Grep, Glob, Bash, Write, Edit"
OPENCODE_PERMISSIONS = ("bash", "read", "edit", "write", "glob", "grep", "webfetch", "task", "todowrite", "skill", "agent")
HOST_CONTRACT_MARKER = "<!-- SIQQIS_GENERATED_HOST_CONTRACT: do not edit by hand -->"
# 生成件档头标记（P9-3 验收条：技能卡若纳入分发须为生成件）。
# 为什么 opt-in：母仓三宿主既有投影是逐字节镜像且漂移=0，无条件加标记会把它们全部打成漂移。
# 故只在宿主 adaptation 显式声明 generated_marker 时插入（当前只有跨仓 reasonix 面）。
GENERATED_MARKER_SKILL = "<!-- SIQQIS_GENERATED_SKILL: do not edit by hand -->"
GENERATED_MARKER_PROMPT = "<!-- SIQQIS_GENERATED_SUBAGENT_PROMPT: do not edit by hand -->"
SKIP_DIR_NAMES = {"__pycache__"}
SKIP_SUFFIXES = {".pyc", ".pyo"}
SKIP_FILE_NAMES = {".DS_Store", "Thumbs.db"}

# ── 引用闭包（ADR-0393）──
DELEGATE_RE = re.compile(r'subagent_type\s*=\s*"([A-Za-z0-9_.-]+)"')
LINK_RE = re.compile(r"\]\(([^)\s]+)\)")
SKIP_LINK_PREFIX = ("http://", "https://", "#", "mailto:")
FALLBACK_ANCHOR_RE = re.compile(r"宿主回退[:：]")
CROSS_REPO_FALLBACK_RE = re.compile(r"跨仓回退[:：]")
_DFORMAT_COMMENT_RE = re.compile(r"^<!--\s*D-FORMAT:.*-->\s*$")
REASONIX_HOST_LINE = (
    "你运行在 Reasonix 宿主中。遵循 rules/query/skill/check/exec 指引；"
    "超出 not-my-domain 的请求礼貌拒绝并建议正确的专工。"
)

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


# ================================================================
# __siqqis_core_manifest__ · 元元治理自登记（pipeline-capability-manifest-discipline §2）
# 本投影器是 IDE 宿主资产域的唯一投影出口：单源→生成物→manifest 三方对账。
# ================================================================
__siqqis_core_manifest__ = {
    "dimension": "governance",
    "chain": "siqqis_core-ide-host-takeover",
    "description": (
        "SIQQIS_CORE IDE 资产投影器（IDE接管统一方案 W1/W7）· 母仓单源（.cursor/skills · AGENT_REGISTRY · "
        ".cursor/commands）向各宿主表面（.qoder/skills|agents|commands …）生成 · hash 三方对账 "
        "（源=生成物=manifest）+ 引用闭包门（命令委派/技能引用，ADR-0393）· 防手改护栏 · 宿主清单见 config/ide_hosts.json"
    ),
    "upstream": [
        "config/ide_hosts.json",
        ".cursor/skills/**",
        ".cursor/commands/**",
        "scripts/agent/agent_router_registry.py",
        "scripts/agent/export_cursor_agents.py (render_agent 单一实现)",
    ],
    "downstream": [
        ".qoder/skills/**",
        ".qoder/agents/**",
        ".qoder/commands/**",
        "data/governance/ide_assets_manifest.json",
    ],
    "capabilities": [
        {
            "id": "ide_asset_projector",
            "file": "scripts/agent/export_ide_assets.py",
            "kind": "ide_host_projection",
            "type": "script",
            "tier": "core",
            "description": (
                "IDE 宿主资产投影器：skills/agents/commands 单源多投影 · --check 三方对账（源=生成物=manifest）"
                "+ 引用闭包门（ADR-0393）· 防手改护栏（--force 显式覆盖）· baseline 冻结快照（只读外仓）"
            ),
            "health_probe": {"method": "file_exists", "target": "scripts/agent/export_ide_assets.py"},
            "upstream": ["config/ide_hosts.json", ".cursor/skills/**", "scripts/agent/agent_router_registry.py"],
            "downstream": [".qoder/skills/**", ".qoder/agents/**", "data/governance/ide_assets_manifest.json"],
            "observability_surface": {
                "siqqis_panel": None,
                "api_endpoint": None,
                "rationale_if_none": (
                    "离线投影器 · 无 HTTP 服务面 · 漂移信号由 --check exit 1 显式暴露（pytest 契约 + 提交链）；"
                    "IDE 域星图节点铺陈属后续波次。"
                ),
            },
            "sop_ref": "docs/platform/IDE_HOST_UNIFICATION_SSOT.md",
        },
    ],
    "relates": [
        "config/ide_hosts.json",
        ".cursor/rules/pipeline-capability-manifest-discipline.mdc",
        "docs/platform/IDE_HOST_UNIFICATION_SSOT.md",
    ],
}


# ── 基础设施 ──────────────────────────────────────────────

def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str:
    return _sha256_bytes(path.read_bytes())


def load_config() -> dict:
    return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))


def select_hosts(config: dict, host_ids: list[str] | None) -> list[dict]:
    hosts = config["hosts"]
    if host_ids:
        wanted = set(host_ids)
        picked = [h for h in hosts if h["id"] in wanted]
        unknown = wanted - {h["id"] for h in picked}
        if unknown:
            raise SystemExit(f"未知宿主: {sorted(unknown)}（可选: {[h['id'] for h in hosts]}）")
        return picked
    return [h for h in hosts if h.get("projection", {}).get("enabled")]


class Unit:
    __slots__ = ("target_rel", "source_rel", "content")

    def __init__(self, target_rel: str, source_rel: str, content: bytes):
        self.target_rel = target_rel
        self.source_rel = source_rel
        self.content = content


def _walk_files(root: Path) -> list[Path]:
    if not root.is_dir():
        return []
    out = []
    for p in sorted(root.rglob("*")):
        if not p.is_file():
            continue
        if any(part in SKIP_DIR_NAMES for part in p.parts):
            continue
        if p.suffix in SKIP_SUFFIXES or p.name in SKIP_FILE_NAMES:
            continue
        out.append(p)
    return out


# ── 技能源 frontmatter 校验（Qoder 智能体/技能面硬要求：name + description）──

def _skill_frontmatter_issues(root: Path) -> list[tuple[str, str]]:
    """返回 [(相对路径, 缺失字段列表)]。空列表=全部合规。"""
    issues: list[tuple[str, str]] = []
    for p in _walk_files(root):
        if p.name != "SKILL.md":
            continue
        text = p.read_text(encoding="utf-8")
        fm = ""
        if text.startswith("---"):
            parts = text.split("---", 2)
            fm = parts[1] if len(parts) > 1 else ""
        fmlines = [ln.strip() for ln in fm.splitlines()]
        miss = [k for k in ("name", "description") if not any(ln.startswith(f"{k}:") for ln in fmlines)]
        if miss:
            issues.append((p.relative_to(root).as_posix(), ",".join(miss)))
    return issues


# ── 单元构建（源 → 期望生成物）────────────────────────────

def _reasonix_parts(src_text: str) -> tuple[str, str] | None:
    """拆母仓 SKILL 为 (description, 正文)。正文剥 D-FORMAT 标记行并去前导空行。

    规则由逐字节复现普查反推并证实：26 个既有 -agent 变体中 10 个用本规则完全复现，
    其余 15 个的差异全部另有已定性原因（9 个 bian-ju 家族用 1004 驱动另一套模板、
    3 个子仓陈旧、3 个子仓自持），**没有一个是格式误差**。
    注意只剥 D-FORMAT 标记，owned-by/created/provenance 等注释一律保留。
    """
    m = re.match(r"^---\n(.*?)\n---\n(.*)$", src_text, re.S)
    if not m:
        return None
    fm, body = m.group(1), m.group(2)
    d = re.search(r"^description:\s*(.+)$", fm, re.M)
    desc = d.group(1).strip().strip('"') if d else ""
    lines = [ln for ln in body.split("\n") if not _DFORMAT_COMMENT_RE.match(ln)]
    while lines and not lines[0].strip():
        lines.pop(0)
    return desc, "\n".join(lines).rstrip("\n")


def _reasonix_identity(desc: str) -> str:
    return f"你是 SIQQIS_CORE 专工「{desc}」。以下是你的人设、职责、工具纪律与工作流（D-FORMAT）：\n\n"


def _reasonix_variant_bytes(sid: str, src_text: str, host_line: str, suffix: str = "-agent") -> bytes | None:
    p = _reasonix_parts(src_text)
    if p is None:
        return None
    desc, body = p
    return (
        f"---\nname: {sid}{suffix}\ndescription: {desc}\ninvocation: manual\nrunAs: subagent\n---\n\n"
        f"{_reasonix_identity(desc)}{body}\n\n{host_line}\n"
    ).encode("utf-8")


def _reasonix_prompt_bytes(src_text: str, host_line: str) -> bytes | None:
    p = _reasonix_parts(src_text)
    if p is None:
        return None
    desc, body = p
    # prompt 面**无尾换行**（实测既有 25 件全部如此）
    return f"{_reasonix_identity(desc)}{body}\n\n{host_line}".encode("utf-8")


def _role_template_package(host: dict) -> dict | None:
    """读 role/duty 单源包（如 config/bianju_roles.json）。缺文件/形状错 → 出声拒用，不静默跳过。"""
    ad = host.get("adaptation") or {}
    rel = ad.get("role_template_source")
    if not rel:
        return None
    p = ROOT / rel
    if not p.is_file():
        raise SystemExit(f"[INPUT_BAD] role_template_source 指向的文件不存在: {rel}")
    try:
        pkg = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        raise SystemExit(f"[INPUT_BAD] role 包解析失败 {rel}: {type(e).__name__}")
    if not isinstance(pkg.get("roles"), list) or not pkg.get("prompt_template") or not pkg.get("skill_template"):
        raise SystemExit(f"[INPUT_BAD] role 包缺 roles[]/prompt_template/skill_template: {rel}")
    return pkg


def _role_template_units(config: dict, host: dict, face: str) -> list[Unit]:
    """role/duty 模板面：由单源包渲染，**不由技能源派生**（内部位无独立平台技能正文）。

    收编自 _bianju_team_sync_to_child_20261004.py：搬前以驱动渲染器对子仓既有 16 件产物
    做逐字节复现验证 16/16 通过，确认表是当前的，才允许接管（搬旧表会回退子仓内容）。
    """
    pkg = _role_template_package(host)
    if not pkg:
        return []
    ad = host.get("adaptation") or {}
    excluded = _excluded_ids(host, "skills")
    suffix = pkg.get("id_suffix", "-agent")
    units = []
    for r in pkg["roles"]:
        rid = str(r.get("rid") or "")
        # 排除按**变体 id** 判，不按 plain rid：内部位的 plain 平台技能形态本就不投子仓
        # （子仓只用 -agent 形态），若按 plain rid 排除会把该生成的变体也误杀。
        if not rid or f"{rid}{suffix}" in excluded:
            continue
        try:
            if face == "skills":
                tgt = f"{host['projection']['skills']}/{rid}{suffix}/SKILL.md"
                text = pkg["skill_template"].format(**r)
            else:
                tgt = f"{host['projection']['agents']}/{rid}.prompt.md"
                text = pkg["prompt_template"].format(**r)
        except KeyError as e:
            raise SystemExit(f"[INPUT_BAD] role {rid} 缺模板字段 {e}（不兜底空串）")
        units.append(Unit(tgt, f"role_template:{rid}", _adapt_content(text.encode("utf-8"), ad)))
    return units


def _reasonix_prompt_units(config: dict, host: dict) -> list[Unit]:
    """reasonix 的 agents 面＝.reasonix/subagents/<id>.prompt.md（由技能源派生，非 registry 渲染）。"""
    from scripts.agent.agent_router_registry import AGENT_REGISTRY

    src_root = ROOT / config["sources"]["skills"]
    tgt_root = host["projection"]["agents"]
    ad = host.get("adaptation") or {}
    host_line = ((ad.get("skill_variant") or {}).get("host_line")) or REASONIX_HOST_LINE
    excluded = _excluded_ids(host, "skills")  # 变体归属跟随源技能分区
    units = []
    for src in _walk_files(src_root):
        if src.name != "SKILL.md":
            continue
        rel = src.relative_to(src_root).as_posix()
        sid = rel.split("/")[0]
        if rel != f"{sid}/SKILL.md":
            continue  # 只取顶层技能，子技能不派生 subagent
        if sid not in AGENT_REGISTRY:
            continue  # 只为注册表专工派生，避免过度生成
        if sid in excluded or sid.endswith("-agent"):
            continue
        data = _reasonix_prompt_bytes(src.read_text(encoding="utf-8"), host_line)
        if data is None:
            continue
        units.append(Unit(f"{tgt_root}/{sid}.prompt.md", f"{config['sources']['skills']}/{rel}",
                          _adapt_content(data, ad)))
    units.extend(_role_template_units(config, host, "agents"))
    return units


def _skill_units(config: dict, host: dict) -> list[Unit]:
    src_root = ROOT / config["sources"]["skills"]
    tgt_root = host["projection"]["skills"]
    ad = host.get("adaptation") or {}
    excluded = _excluded_ids(host, "skills")
    units = []
    for src in _walk_files(src_root):
        rel = src.relative_to(src_root).as_posix()
        if rel.split("/")[0] in excluded:
            continue  # 自持区不参与投影也不参与漂移判定（分区单源，非 merge）
        units.append(Unit(f"{tgt_root}/{rel}", f"{config['sources']['skills']}/{rel}",
                          _adapt_content(src.read_bytes(), ad)))
    # reasonix 变体面：<id>-agent/SKILL.md。**归属跟随源技能分区**——源被排除则变体不生成，
    # 于是 1004 驱动持有的 bian-ju 家族与子仓自持件自动不参与，无需另维护一张变体排除表。
    sv = ad.get("skill_variant") or {}
    if sv:
        from scripts.agent.agent_router_registry import AGENT_REGISTRY

        host_line = sv.get("host_line") or REASONIX_HOST_LINE
        suffix = sv.get("suffix", "-agent")
        role_pkg = _role_template_package(host)
        role_rids = {str(r.get("rid") or "") for r in (role_pkg or {}).get("roles", [])}
        for src in _walk_files(src_root):
            if src.name != "SKILL.md":
                continue
            rel = src.relative_to(src_root).as_posix()
            sid = rel.split("/")[0]
            if rel != f"{sid}/SKILL.md":
                continue  # 只顶层技能派生变体
            # 变体只为**注册表专工**生成：普通平台技能（north-star/six-d-governance 等）无 subagent 身份，
            # 给它们造 -agent 目录等于凭空生成子仓从来没有的产物（过度生成）。
            if sid not in AGENT_REGISTRY:
                continue
            if sid in role_rids:
                continue  # role/duty 模板面优先：同一目标不得有两套生成器
            if sid in excluded or sid.endswith(suffix):
                continue
            data = _reasonix_variant_bytes(sid, src.read_text(encoding="utf-8"), host_line, suffix)
            if data is None:
                continue
            units.append(Unit(f"{tgt_root}/{sid}{suffix}/SKILL.md",
                              f"{config['sources']['skills']}/{rel}", _adapt_content(data, ad)))
    units.extend(_role_template_units(config, host, "skills"))
    return units


def _excluded_ids(host: dict, kind: str) -> set[str]:
    """显式登记的自持区清单（禁靠 -agent 后缀或名字启发式猜归属）。"""
    key = "exclude_skills" if kind == "skills" else "exclude_agents"
    prof = _repo_profile()
    return set((prof.get(key) or []) if prof else (host.get(key) or []))


def _repo_profile() -> dict:
    if not TARGET_REPO_ID:
        return {}
    cfg = load_config()
    return (cfg.get("repos") or {}).get(TARGET_REPO_ID) or {}


def _excluded_rel(rel: str, kind: str, hosts: list[dict]) -> bool:
    """该目标路径是否属显式登记的自持区（分区单源：自持区不参与漂移判定）。"""
    ids: set[str] = set()
    for h in hosts:
        if kind == "agents" and h.get("projection", {}).get("agent_format") == "reasonix":
            # reasonix 的 agents 面是 subagents prompt，归属跟随**技能源分区**，
            # 不适用 .qoder/agents 那 6 件业务契约的排除表（否则会漏检 hong-yan/nv-yao prompt）
            ids |= _excluded_ids(h, "skills")
        else:
            ids |= _excluded_ids(h, kind)
    if not ids:
        return False
    parts = rel.replace("\\", "/").split("/")
    if kind == "agents":
        stem = parts[-1]
        for suf in (".prompt.md", ".md"):
            if stem.endswith(suf):
                stem = stem[: -len(suf)]
                break
        return stem in ids or any(p in ids for p in parts[:-1])
    return any(p in ids for p in parts)


def _insert_generated_marker(content: bytes, marker: str) -> bytes:
    """插生成标记，且**不得破坏 frontmatter 在字节 0**（宿主靠它认 name/description）。

    有 frontmatter → 插到闭合 `---` 之后；无 frontmatter（prompt 面）→ 置首行。
    幂等：已带标记则原字节返回，重投影不会叠加。
    """
    text = content.decode("utf-8")
    m = re.match(r"^---\n.*?\n---\n", text, re.S)
    if m:
        if text[m.end():].lstrip("\n").startswith(marker):
            return content
        return (text[:m.end()] + "\n" + marker + "\n" + text[m.end():]).encode("utf-8")
    if text.startswith(marker):
        return content
    return (marker + "\n\n" + text).encode("utf-8")


def _adapt_content(content: bytes, ad: dict) -> bytes:
    """按宿主适配层（opt-in）。无 adaptation 块 → 原字节返回，母仓既有投影逐字节不变。

    实测依据：连仓 47 个共享技能中 39 个在「路径前缀改写 + 行尾归一」后与母仓完全等价，
    差异本质是 `.cursor/skills/` → `.reasonix/skills/` 与 CRLF/LF，不是陈旧副本。
    不做适配就整份镜像＝打断这 39 个正确适配（子仓无 .cursor/skills 目录）。
    """
    if not ad:
        return content
    rewrites = ad.get("path_prefix_rewrite") or {}
    le = ad.get("line_endings")
    mark = bool(ad.get("generated_marker"))
    if not rewrites and not le and not mark:
        return content
    text = content.decode("utf-8")
    if le == "lf":
        text = text.replace("\r\n", "\n").replace("\r", "\n")
    elif le == "crlf":
        text = text.replace("\r\n", "\n").replace("\n", "\r\n")
    for old, new in rewrites.items():
        text = text.replace(old, new)
    out = text.encode("utf-8")
    if mark:
        # 面别由结构判定而非猜名字：带 YAML frontmatter 的是技能卡，不带的是 subagent prompt
        has_fm = re.match(r"^---\n.*?\n---\n", text, re.S) is not None
        out = _insert_generated_marker(out, GENERATED_MARKER_SKILL if has_fm else GENERATED_MARKER_PROMPT)
    return out


def _render_opencode_command(text: str, rel: str) -> bytes:
    """opencode 命令面要求 frontmatter description；本函数注入 agent: general。缺 frontmatter 显式失败。"""
    if not text.startswith("---\n"):
        raise RuntimeError(f"命令源缺 frontmatter（opencode 面要求 description）: {rel}")
    head, sep, rest = text.partition("\n---")
    if not sep or "\ndescription:" not in "\n" + head:
        raise RuntimeError(f"命令源 frontmatter 不完整（缺 description 或未闭合）: {rel}")
    return (head + "\nagent: general" + sep + rest).encode("utf-8")


def _command_units(config: dict, host: dict) -> list[Unit]:
    src_root = ROOT / config["sources"]["commands"]
    tgt_root = host["projection"]["commands"]
    fmt = host["projection"].get("command_format", "copy")
    units = []
    for src in _walk_files(src_root):
        rel = src.relative_to(src_root).as_posix()
        data = src.read_bytes()
        if fmt == "opencode":
            data = _render_opencode_command(src.read_text(encoding="utf-8"), rel)
        units.append(Unit(f"{tgt_root}/{rel}", f"{config['sources']['commands']}/{rel}", data))
    return units


def _render_agent_for_host(agent_id: str, info: dict, agent_format: str) -> bytes:
    from scripts.agent.export_cursor_agents import render_agent

    text = render_agent(agent_id, info)
    if agent_format == "qoder":
        if "model: inherit" not in text:
            raise RuntimeError(f"render_agent 契约变更：{agent_id} 产物缺少 'model: inherit' 行，拒绝盲替换")
        # per-agent tools 覆盖（2026-10-04 编剧小组：门禁主脑需派发能力 Task/Agent）；
        # 缺省=全局 QODER_TOOLS_LINE，向后兼容不动其他专工。
        tools_line = str(info.get("qoder_tools") or QODER_TOOLS_LINE)
        text = text.replace("model: inherit", tools_line, 1)
    elif agent_format == "opencode":
        if not text.startswith("---\nname: ") or "model: inherit" not in text:
            raise RuntimeError(f"render_agent 契约变更：{agent_id} 产物结构不符（opencode 转换依赖 name 行与 model 行）")
        lines = text.split("\n")
        del lines[1]  # opencode 无 name 字段（名字由目录/文件名承载）
        perm_block = "mode: primary\npermission:\n" + "\n".join(f"  {k}: allow" for k in OPENCODE_PERMISSIONS)
        text = "\n".join(lines).replace("model: inherit", perm_block, 1)
    elif agent_format != "cursor":
        raise RuntimeError(f"未知 agent_format: {agent_format}")
    return text.encode("utf-8")


def _agent_units(config: dict, host: dict) -> list[Unit]:
    from scripts.agent.agent_router_registry import AGENT_REGISTRY

    tgt_root = host["projection"]["agents"]
    agent_format = host["projection"].get("agent_format", host["id"])
    if agent_format == "reasonix":
        # reasonix 的 agents 面是 subagents/<id>.prompt.md，由技能源派生而非 registry 渲染
        return _reasonix_prompt_units(config, host)
    units = []
    excluded = _excluded_ids(host, "agents")
    for agent_id, info in AGENT_REGISTRY.items():
        if agent_id in excluded:
            continue  # 连仓业务角色契约属自持区，母仓不得覆盖（实测内容包含率近零）
        safe = re.sub(r"[^a-zA-Z0-9_.-]+", "-", agent_id).strip("-")
        rel = f"{safe}/agents/{safe}.md" if agent_format == "opencode" else f"{safe}.md"
        units.append(
            Unit(
                f"{tgt_root}/{rel}",
                f"{config['sources']['agents']}::{agent_id}",
                _render_agent_for_host(agent_id, info, agent_format),
            )
        )
    return units


# ── 宿主薄契约（contracts）────────────────────────

CONTRACT_DELTAS = {
    "workbuddy": (
        "- **注入面**：WorkBuddy 每轮自动注入仓根 `WORKBUDDY.md`（薄壳入口）；完整执行契约 = `AGENTS.md`（同一套治理体系，规则禁止分叉）。\n"
        "- **接线**：用户级 `~/.workbuddy/settings.json` 指向母仓 runner（2026-09-18 重定位；回滚见 `logs/ide_takeover_backups/`）；项目级 `.workbuddy/settings.json` 随仓。\n"
        "- **会话身份**：先证后定（`host_payload_probe.py` 采集中；定案前不依赖 env 恢复身份）。\n"
        "- **手册**：`docs/platform/WORKBUDDY_HOST_TAKEOVER_PLAYBOOK.md`"
    ),
    "opencode": (
        "- **注入面**：本文件即 OpenCode 宿主契约入口；完整执行契约 = 仓根 `AGENTS.md`。\n"
        "- **接线**：`.opencode/hooks.json`（`host_wire.py` 渲染）；skills/agents/commands 全部为母仓投影生成物（禁手改）。\n"
        "- **会话身份**：先证后定（探针已嵌 hooks.json；W3b 定案）。\n"
        "- **手册**：`docs/platform/OPENCODE_SIQQIS_PARALLEL_SETUP.md`"
    ),
}


def _render_host_contract(host: dict) -> str:
    hid = host["id"]
    disp = host.get("display", hid)
    delta = CONTRACT_DELTAS.get(hid, "- （通用宿主，无差异声明）")
    return (
        f"# 宿主契约（{disp}）· SIQQIS_CORE 薄壳入口\n\n"
        f"{HOST_CONTRACT_MARKER}\n\n"
        "> 本文件由 `scripts/agent/export_ide_assets.py` 投影生成（源=宿主模板 + `config/ide_hosts.json`）；禁手改。\n"
        "> 域 SSOT：`docs/platform/IDE_HOST_UNIFICATION_SSOT.md`；单源宿主清单：`config/ide_hosts.json`。\n\n"
        "## §0 心智恢复协议（每轮三步）\n\n"
        "```\n🧭 心智锚点：在做什么？基准？方法论？\n🔭 能力扫描：星图/KG/6D/专工/记忆 → 用哪些？\n🦅 视野校验：管中窥豹？更大上下文？边界声明。\n```\n\n"
        "## §1 门禁协议\n\n"
        "1. 首个动作：`python scripts/agent/agent_router.py gate`（会话主权以宿主侧 DWS_SESSION 机制为准）。\n"
        "2. gate 通过后 route 到专工；任务完 return 收口。\n"
        "3. 会话主权与逃生态权威定义：`AGENTS.md §3` 与 `.qoder/settings.json`。\n\n"
        "## §2 宿主差异面\n\n"
        f"{delta}\n\n"
        "## §3 收尾协议\n\n"
        "小结四行：①做了什么 ②自闭环 ③成功标准 ④风险；非 SOP 追加四格（这一步/卡在哪/下一步/证据）；`update_memory` 写入决策+遗留+经验。\n"
    )


def _contract_units(config: dict, host: dict) -> list[Unit]:
    target = host["projection"].get("contract")
    if not target:
        return []
    return [
        Unit(
            target,
            f"scripts/agent/export_ide_assets.py::contracts::{host['id']}",
            _render_host_contract(host).encode("utf-8"),
        )
    ]


KIND_BUILDERS = {
    "skills": _skill_units,
    "commands": _command_units,
    "agents": _agent_units,
    "contracts": _contract_units,
}


def build_units(kind: str, config: dict, host: dict) -> list[Unit]:
    projection = host.get("projection", {})
    key = "contract" if kind == "contracts" else kind
    if not projection.get(key):
        return []
    return KIND_BUILDERS[kind](config, host)


# ── 引用闭包校验（ADR-0393：文件级对账之外的引用级断言）──

def _host_agent_ids() -> set[str]:
    """目标宿主当前可解析的执行体集（单一源=AGENT_REGISTRY；宿主适配需要时按 host 分叉）。"""
    from scripts.agent.agent_router_registry import AGENT_REGISTRY

    return {re.sub(r"[^a-zA-Z0-9_.-]+", "-", aid).strip("-") for aid in AGENT_REGISTRY}


def reference_closure_issues(kind: str, config: dict, hosts: list[dict]) -> list[tuple[str, str]]:
    """返回 [(target_rel, issue)]；空列表=引用闭包全绿。

    规则（ADR-0393）：
      · commands：每个 subagent_type="X" 须 ∈ 宿主可解析执行体集；否则命令文本须含
        `宿主回退：` 锚行且该行点名 X（降级声明显式化）。
      · skills：每个相对 markdown 引用按目标位置解析须存在（跳过 URL/锚/绝对路径）。
    """
    issues: list[tuple[str, str]] = []
    if kind not in ("skills", "commands"):
        return issues
    for host in hosts:
        units = build_units(kind, config, host)
        if kind == "commands":
            resolvable = _host_agent_ids()
            for unit in units:
                text = unit.content.decode("utf-8", "replace")
                fallback_lines = [ln for ln in text.splitlines() if FALLBACK_ANCHOR_RE.search(ln)]
                for m in DELEGATE_RE.finditer(text):
                    target = m.group(1)
                    if target in resolvable:
                        continue
                    if any(target in ln for ln in fallback_lines):
                        continue
                    issues.append((unit.target_rel, f"委派 {target} 不在宿主可解析集且缺宿主回退锚"))
        else:
            for unit in units:
                text = unit.content.decode("utf-8", "replace")
                base = (target_root() / unit.target_rel).parent
                # 跨仓回退锚（沿用命令面 `宿主回退：` 同一纪律：降级声明必须显式且点名）。
                # 为什么需要：母仓技能引用母仓 docs，投到连仓后那些文档不存在，而文档是连仓自治面
                # 母仓不得投影过去。故允许源里显式声明「此引用为母仓专属，跨仓降级为指针」。
                # 母仓自身投影时引用本就可解析，锚永不生效 ⇒ 不削弱本仓判据。
                xrepo_lines = [ln for ln in text.splitlines() if CROSS_REPO_FALLBACK_RE.search(ln)]
                for m in LINK_RE.finditer(text):
                    ref = m.group(1)
                    if ref.startswith(SKIP_LINK_PREFIX) or ref.startswith("/"):
                        continue
                    clean = ref.split("#", 1)[0]
                    if not clean:
                        continue
                    if (base / clean).resolve().exists():
                        continue
                    name = clean.rsplit("/", 1)[-1]
                    if any(clean in ln or name in ln for ln in xrepo_lines):
                        continue
                    issues.append((unit.target_rel, f"相对引用断链: {clean}"))
    return issues


# ── manifest ────────────────────────────────────────────

def read_manifest() -> dict:
    mp = manifest_path()
    if mp.is_file():
        data = json.loads(mp.read_text(encoding="utf-8"))
        data.setdefault("targets", {})
        return data
    return {"schema": "siqqis_core.ide_assets_manifest.v1", "targets": {}}


def write_manifest(manifest: dict, ts: str) -> None:
    mp = manifest_path()
    mp.parent.mkdir(parents=True, exist_ok=True)
    manifest["schema"] = "siqqis_core.ide_assets_manifest.v1"
    manifest["generated_at"] = ts
    manifest["targets"] = {k: manifest["targets"][k] for k in sorted(manifest["targets"])}
    mp.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


# ── apply / check ────────────────────────────────────────

def _now() -> str:
    import time
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


def cmd_apply(kind: str, config: dict, hosts: list[dict], force: bool) -> int:
    from datetime import datetime

    ts = _now()
    manifest = read_manifest()
    if kind == "skills":
        fm_issues = _skill_frontmatter_issues(ROOT / config["sources"]["skills"])
        if fm_issues:
            lines = "\n".join(f"  - {rel}: 缺 {miss}" for rel, miss in fm_issues)
            if not force:
                raise SystemExit(
                    "[拒投影] 技能源 frontmatter 不合规（宿主面要求 name+description），先改源再重投影：\n"
                    + lines
                    + "\n  确需强行投影请加 --force（不推荐，宿主会报未启用）。"
                )
            print("[warn] 技能源 frontmatter 不合规（--force 放行）：\n" + lines)
    closure_issues = reference_closure_issues(kind, config, hosts)
    if closure_issues:
        lines = "\n".join(f"  - {rel}: {msg}" for rel, msg in closure_issues[:25])
        more = "" if len(closure_issues) <= 25 else f"\n  … 其余 {len(closure_issues) - 25} 条略"
        if not force:
            raise SystemExit(
                "[拒投影] 引用闭包校验未过（ADR-0393：命令委派/技能引用断链），先改源再重投影：\n"
                + lines
                + more
                + "\n  确需强行投影请加 --force（不推荐，宿主面会带断链）。"
            )
        print("[warn] 引用闭包校验未过（--force 放行）：\n" + lines + more)
    written, unchanged = [], []
    for host in hosts:
        for unit in build_units(kind, config, host):
            tpath = target_root() / unit.target_rel
            new_content = unit.content
            old = tpath.read_bytes() if tpath.is_file() else None
            if old == new_content:
                unchanged.append(unit.target_rel)
                manifest["targets"][unit.target_rel] = {
                    "sha256": _sha256_bytes(new_content),
                    "source": unit.source_rel,
                    "host": host["id"],
                    "kind": kind,
                    "generated_at": manifest["targets"].get(unit.target_rel, {}).get("generated_at", ts),
                }
                continue
            if old is not None:
                recorded = manifest["targets"].get(unit.target_rel, {}).get("sha256")
                if recorded is None:
                    # 首次纳管：旧实现无条件 raise，文案却叫人用 --force ⇒ 文案与实现漂移。
                    # 护栏本意是防「静默覆盖手工件」，显式 --force + 留痕的纳管是文书允许的路径。
                    if not force:
                        raise SystemExit(
                            f"[拒绝覆盖] {unit.target_rel} 已存在且未纳管（手改护栏）。\n"
                            f"  如确认将其纳入投影，请先人工核对/移除该文件，或显式使用 --force。"
                        )
                    print(f"[warn] 首次纳管（--force 留痕）: {unit.target_rel} 原为手工/他驱动维护，本次纳入投影账本")
                elif _sha256_bytes(old) != recorded and not force:
                    raise SystemExit(
                        f"[拒绝覆盖] {unit.target_rel} 在 manifest 记录之后被改动（疑似手改）。\n"
                        f"  生成物禁手改：请改源后重投影；确需覆盖请用 --force（并留痕原因）。"
                    )
            tpath.parent.mkdir(parents=True, exist_ok=True)
            tpath.write_bytes(new_content)
            written.append(unit.target_rel)
            manifest["targets"][unit.target_rel] = {
                "sha256": _sha256_bytes(new_content),
                "source": unit.source_rel,
                "host": host["id"],
                "kind": kind,
                "generated_at": ts,
            }
    write_manifest(manifest, ts)
    hosts_label = ",".join(h["id"] for h in hosts) or "(none)"
    print(f"[apply] kind={kind} hosts={hosts_label} 写入={len(written)} 未变={len(unchanged)}")
    for p in written:
        print(f"  + {p}")
    return 0


def cmd_check(kind: str, config: dict, hosts: list[dict]) -> int:
    manifest = read_manifest()
    fm_issues: list[tuple[str, str]] = []
    if kind == "skills":
        fm_issues = _skill_frontmatter_issues(ROOT / config["sources"]["skills"])
    expected: dict[str, tuple[str, str]] = {}  # rel -> (hash, source)
    expected_bytes: dict[str, bytes] = {}
    target_roots: list[str] = []
    for host in hosts:
        units = build_units(kind, config, host)
        proj = host["projection"].get("contract" if kind == "contracts" else kind)
        if proj:
            target_roots.append(proj)
        for unit in units:
            expected[unit.target_rel] = (_sha256_bytes(unit.content), unit.source_rel)
            expected_bytes[unit.target_rel] = unit.content

    closure_issues = reference_closure_issues(kind, config, hosts)

    managed = {
        rel: meta
        for rel, meta in manifest["targets"].items()
        if meta.get("kind") == kind and meta.get("host") in {h["id"] for h in hosts}
    }

    disk: dict[str, str] = {}
    for root_rel in target_roots:
        root = target_root() / root_rel
        if root.is_file():
            disk[root.relative_to(target_root()).as_posix()] = _sha256_file(root)
            continue
        for p in _walk_files(root):
            rel = p.relative_to(target_root()).as_posix()
            # expected 优先于排除：投影器明确生成的目标即纳管件，必须参与判定。
            # 否则 role 模板生成的 <rid>.prompt.md 会被 plain rid 的排除表误剔出 disk 扫描，
            # 造成 apply 说「未变」而 check 说「漂移」的口径分裂（本波实撞）。
            if rel not in expected and _excluded_rel(rel, kind, hosts):
                continue
            disk[rel] = _sha256_file(p)

    to_apply, hand_modified, stale, orphan, extra = [], [], [], [], []
    for rel, (exp_hash, _src) in sorted(expected.items()):
        d_hash = disk.get(rel)
        m_hash = managed.get(rel, {}).get("sha256")
        if d_hash != exp_hash:
            if m_hash is not None and d_hash is not None and d_hash != m_hash:
                hand_modified.append(rel)
            else:
                to_apply.append(rel)
        elif m_hash != exp_hash:
            stale.append(rel)
    for rel in sorted(managed):
        if rel not in expected:
            orphan.append(rel)
    for rel in sorted(disk):
        if rel not in expected and rel not in managed:
            extra.append(rel)

    # 漂移分类：字节哈希器分不清「仅行尾差」与「真内容变」，会把正确适配误报成待投影。
    # 分类后读数才可行动（实测依据：连仓 47 共享技能中 39 个仅 EOL/路径前缀差）。
    buckets: dict[str, list[str]] = {"missing": [], "eol_only": [], "content_changed": []}
    for rel in to_apply:
        dp = target_root() / rel
        if not dp.is_file():
            buckets["missing"].append(rel)
            continue
        try:
            db = dp.read_bytes()
        except OSError:
            buckets["content_changed"].append(rel)
            continue
        eb = expected_bytes.get(rel, b"")
        if db.replace(b"\r\n", b"\n").replace(b"\r", b"\n") == eb.replace(b"\r\n", b"\n").replace(b"\r", b"\n"):
            buckets["eol_only"].append(rel)
        else:
            buckets["content_changed"].append(rel)

    drift_total = sum(len(x) for x in (to_apply, hand_modified, stale, orphan, extra)) + len(fm_issues) + len(closure_issues)
    hosts_label = ",".join(h["id"] for h in hosts) or "(none)"
    print(f"[check] kind={kind} hosts={hosts_label} 期望={len(expected)} 漂移={drift_total}")
    for label, items in (
        ("技能源frontmatter不合规", [f"{rel}(缺{miss})" for rel, miss in fm_issues]),
        ("引用闭包断链", [f"{rel}: {msg}" for rel, msg in closure_issues]),
        ("待投影(缺失/源已变)", to_apply),
        ("  ├ 目标缺失", buckets["missing"]),
        ("  ├ 仅行尾差(语义等价)", buckets["eol_only"]),
        ("  └ 真内容变", buckets["content_changed"]),
        ("手工改动(禁手改违规)", hand_modified),
        ("源已更新待重投", stale),
        ("孤儿(源已移除)", orphan),
        ("未纳管多余文件", extra),
    ):
        if items:
            print(f"  [{label}] {len(items)}")
            for p in items[:30]:
                print(f"    - {p}")
            if len(items) > 30:
                print(f"    … 其余 {len(items) - 30} 条略")
    return 1 if drift_total else 0


# ── baseline（W0 冻结快照）────────────────────────────────

def cmd_baseline(config: dict) -> int:
    ts = _now()
    snapshot: dict[str, dict] = {}
    for root_str in config.get("baseline_roots", []):
        root = Path(root_str)
        if root.is_file():
            snapshot[root_str] = {"kind": "file", "sha256": _sha256_file(root)}
        elif root.is_dir():
            files = {p.relative_to(root).as_posix(): _sha256_file(p) for p in _walk_files(root)}
            snapshot[root_str] = {"kind": "dir", "file_count": len(files), "files": files}
        else:
            snapshot[root_str] = {"kind": "missing"}
    payload = {
        "schema": "siqqis_core.ide_takeover_baseline.v1",
        "generated_at": ts,
        "roots": snapshot,
    }
    BASELINE_PATH.parent.mkdir(parents=True, exist_ok=True)
    BASELINE_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"[baseline] {BASELINE_PATH.relative_to(ROOT).as_posix()}")
    for root_str, meta in snapshot.items():
        detail = meta.get("file_count", meta.get("kind"))
        print(f"  {root_str} -> {detail}")
    return 0


# ── CLI ──────────────────────────────────────────────────

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="SIQQIS_CORE IDE 资产投影器（单源多投影）")
    sub = parser.add_subparsers(dest="cmd", required=True)
    for name in ("skills", "agents", "commands", "contracts", "all"):
        p = sub.add_parser(name, help=f"投影 {name}")
        mode = p.add_mutually_exclusive_group()
        mode.add_argument("--apply", action="store_true", help="写入生成物并更新 manifest")
        mode.add_argument("--check", action="store_true", help="三方对账（源=生成物=manifest），有漂移则 exit 1")
        p.add_argument("--host", action="append", default=None, help="限定宿主（可多次；默认全部 enabled）")
        p.add_argument("--force", action="store_true", help="允许覆盖被手改过的生成物（需留痕）")
        p.add_argument("--repo", help="跨仓投影目标 repo_id（仓根从 config/repo_registry.json 派生）；"
                                     "宿主取该仓 profile.hosts，账本独立不污染母仓")
    p_base = sub.add_parser("baseline", help="W0 冻结快照（只读）")
    p_base.add_argument("--host", action="append", default=None, help=argparse.SUPPRESS)

    args = parser.parse_args(argv)
    config = load_config()

    if args.cmd == "baseline":
        return cmd_baseline(config)

    host_ids = args.host
    if getattr(args, "repo", None):
        set_target_repo(args.repo)
        prof = _repo_profile()
        if not prof:
            raise SystemExit(f"[INPUT_BAD] config/ide_hosts.json 缺 repos.{args.repo} profile → 不猜宿主与排除清单")
        if not host_ids:
            host_ids = prof.get("hosts") or []
        if not host_ids:
            raise SystemExit(f"[INPUT_BAD] repos.{args.repo}.hosts 为空 → 不猜宿主")
        print(f"[repo] 目标仓={args.repo} 根={target_root()} 宿主={host_ids} 账本={manifest_path().name}")

    hosts = select_hosts(config, host_ids)
    if not hosts:
        print("[skip] 无 enabled 宿主命中（--host 指定了未启用投影的宿主？）")
        return 0
    kinds = ["skills", "agents", "commands", "contracts"] if args.cmd == "all" else [args.cmd]
    rc = 0
    for kind in kinds:
        if args.apply:
            rc |= cmd_apply(kind, config, hosts, force=args.force)
        elif args.check:
            rc |= cmd_check(kind, config, hosts)
        else:
            total = sum(len(build_units(kind, config, h)) for h in hosts)
            print(f"[dry-run] kind={kind} 宿主={','.join(h['id'] for h in hosts)} 预计单元={total}（加 --apply 执行 / --check 对账）")
    return rc


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))