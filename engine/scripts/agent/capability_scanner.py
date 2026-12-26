"""
SIQQIS_CORE 能力扫描器 v3.0 — 技能树基础设施

从 Python 文件中提取 __siqqis_core_manifest__ 声明，汇聚到 capability_manifest.json。
AST 静态解析，不 import 模块，不执行代码，零副作用。

CLI:
  python scripts/agent/capability_scanner.py --full     # 全量扫描
  python scripts/agent/capability_scanner.py --files a.py b.py  # 只提示改动范围；清单仍全仓重建（见 main 里的封锁说明）
  python scripts/agent/capability_scanner.py --allow-shrink     # 承认能力数下降（C2）·旧账先整份留痕
  python scripts/agent/capability_scanner.py --stats   # 仅输出统计

输出契约：capability_manifest.json 是全仓能力的唯一投影，因此**任何入口都只做全量重建**。
增量写入会把未入库的生成物洗成部分集且无 git 可回滚（ADR-0377 §11 D10 血证）。
全量重建只能还原「源码声明面」·还原不了 autopatch / registrar / evidence_ceiling 三条
不经源码的注入通道·所以写盘前必过 check_shrink（C2：能力数单调不减）。
"""

from __future__ import annotations

import ast
import json
import logging
import re
import sys
import time
from pathlib import Path

logger = logging.getLogger(__name__)

# 家规：守卫/CLI 导入段自钉 UTF-8。Windows 管道下 stdout/stderr 回落 GBK，
# logger 打中文即乱码（本波实测：拒收清单在管道下全成乱码，读不出被拒的是哪些件）。
for _s in (sys.stdout, sys.stderr):
    if hasattr(_s, "reconfigure"):
        _s.reconfigure(encoding="utf-8", errors="replace")

BASE_DIR = Path(__file__).resolve().parent.parent.parent
MANIFEST_PATH = BASE_DIR / "config" / "capability_manifest.json"
DIMENSIONS_PATH = BASE_DIR / "config" / "skill_tree_dimensions.json"
OBSERVABILITY_PATH = BASE_DIR / "config" / "observability_manifest.json"
# 有声缩减时旧账的留痕落点（本清单在 .gitignore 里，不留痕就永远查不到洗掉了什么）
PRE_SHRINK_PATH = BASE_DIR / "data" / "governance" / "capability_manifest_pre_shrink.json"

# W34 体检修复：tmp/ 是 .gitignore 临时区，不属于「全仓能力面」——备份残留
# （如 tmp/w1_backup/daemon__llm.py）曾在清单里造成同 id 重复（daemon_llm_caller）。
SKIP_DIRS = {"node_modules", ".git", "__pycache__", ".venv", "venv", "video_tasks", ".tmp_", "tmp"}
# 2026-10-20 治理低分修复 W2：能力清单 189 条里只有 94 个唯一 ID，重复全部来自两处——
# `body-context-isolation/SIQQIS_CORE/**`（母仓的隔离副本，96 个声明文件，同 id 同实现第二份）
# 与 `data/**`（运行时产物根，12 个全是窗口取证探针 _tmp_probe/*.py）。
# 只按**仓库根第一层**判：实测中层无同名目录，故不会误吞 siqqis_core/data 之类正常源路径；
# 若改成任意层匹配 parts，就会把中层同名目录一起吞掉（那是另一种假干净）。
SKIP_ROOT_DIRS = {"data", "body-context-isolation", "tmp"}


class ManifestShrinkRejected(RuntimeError):
    """写盘前发觉在盘已有能力条目会消失 → 拒绝静默覆盖。"""


class ForeignCapabilityPathRejected(RuntimeError):
    """清单条目的 file 不在本仓 → 拒绝写入（契约 C9 · 母子分域，无放行开关）。"""


# 注入类写者 catch 用的守卫异常元组 —— 单一来源，不让三个写者各自硬编类名
# （类名一改，硬编的 catch 会静默失效，守卫退化成 traceback）。
MANIFEST_GUARD_ERRORS: tuple[type, ...] = (ManifestShrinkRejected, ForeignCapabilityPathRejected)


# ================================================================
# __siqqis_core_manifest__ · 元元治理自登记（pipeline-capability-manifest-discipline §2）
# 扫描器自身也是一条治理能力 · 不自登记即"元元漂移"· 此处按 CAP-MANIFEST-01/02/03 补齐。
# ================================================================
__siqqis_core_manifest__ = {
    "dimension": "governance",
    "chain": "siqqis_core-capability-governance",
    "description": (
        "SIQQIS_CORE 能力扫描器 v3.0 · AST 静态解析 services/**/*.py 与 api/**/*.py 的 __siqqis_core_manifest__ "
        "声明 · 零副作用不 import 模块 · 汇聚写入 config/capability_manifest.json 作为能力 SSOT · "
        "供星图投影 / 双向对齐 / undeclared 预算三件套下游消费"
    ),
    "upstream": [
        "services/**/*.py (__siqqis_core_manifest__)",
        "api/**/*.py (__siqqis_core_manifest__)",
        "scripts/**/*.py (__siqqis_core_manifest__)",
        "config/skill_tree_dimensions.json",
    ],
    "downstream": [
        "config/capability_manifest.json",
        "scripts/governance/build_starmap_projection.py",
        "scripts/governance/check_starmap_bidirectional_alignment.py",
        "scripts/governance/undeclared_capabilities_ledger.py",
    ],
    "capabilities": [
        {
            "id": "capability_scanner",
            "file": "scripts/agent/capability_scanner.py",
            "kind": "governance_scanner",
            "type": "scanner",
            "tier": "core",
            "description": (
                "AST 静态扫描器 · 遍历仓库 Python 文件提取 __siqqis_core_manifest__ · 按维度组织为 "
                "capability_manifest.json v3.0 格式 · 所有入口一律全量重建（清单是全仓的账，"
                "不允许部分集写回）· 统计走 --stats"
            ),
            "health_probe": {
                "method": "file_exists",
                "target": "scripts/agent/capability_scanner.py",
            },
            "upstream": [
                "services/**/*.py",
                "api/**/*.py",
                "scripts/**/*.py",
                "config/skill_tree_dimensions.json",
            ],
            "downstream": [
                "config/capability_manifest.json",
            ],
            "observability_surface": {
                "siqqis_panel": None,
                "api_endpoint": None,
                "rationale_if_none": (
                    "离线 AST 扫描器 · 无 HTTP 服务面 · 产物写 config/capability_manifest.json · "
                    "健康信号由 scripts/governance/build_starmap_projection.py 与 "
                    "scripts/governance/check_starmap_bidirectional_alignment.py 下游消费 · "
                    "回指硅炁能力总览面板 /settings/observability/siqqis_core_self_starmap · "
                    "详见 docs/platform/SIQQIS_SELF_STARMAP.md §二 双向契约"
                ),
            },
            "sop_ref": "docs/sop/UNDECLARED_CAPABILITIES_SOP.md",
        }
    ],
    "relates": [
        "docs/sop/UNDECLARED_CAPABILITIES_SOP.md",
        "docs/platform/SIQQIS_SELF_STARMAP.md",
        ".cursor/rules/pipeline-capability-manifest-discipline.mdc",
        "docs/adr/ADR-0022-undeclared-capabilities-budget-governance.md",
    ],
}


def extract_manifest_from_source(source: str, filepath: Path) -> dict | None:
    """从源码文本 AST 提取 __siqqis_core_manifest__ 声明（文本已由调用方读好，不重复读盘）。"""
    manifest, _reason = extract_with_reason(source, filepath)
    return manifest


def extract_with_reason(source: str, filepath: Path) -> tuple:
    """同上，但把「为什么提不出」一起回：不能让真声明与提到一句同形。

    返回 (manifest | None, reason | None)：
      (dict, None)        正常
      (None, "not_top_level")  只在注释/字符串/函数里出现·本来就不是声明
      (None, "syntax_error")   文件语法本身炸了
      (None, "unparseable")    顶层有赋值但不是可 eval 的字面量
      (dict, "no_capabilities") 提出来了但没有可用 capabilities 列表（另一套同名 schema）
    """
    try:
        tree = ast.parse(source, filename=str(filepath))
    except (SyntaxError, UnicodeDecodeError):
        return None, "syntax_error"

    for node in ast.iter_child_nodes(tree):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == "__siqqis_core_manifest__":
                    try:
                        value = ast.literal_eval(node.value)
                    except (ValueError, TypeError):
                        logger.warning("无法解析 %s 中的 __siqqis_core_manifest__", filepath)
                        return None, "unparseable"
                    if not isinstance(value, dict) or not isinstance(value.get("capabilities"), list) or not value["capabilities"]:
                        return value, "no_capabilities"
                    return value, None
    return None, "not_top_level"


def extract_manifest_from_file(filepath: Path) -> dict | None:
    """从单个 Python 文件中 AST 提取 __siqqis_core_manifest__ 声明。"""
    try:
        source = filepath.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return None
    return extract_manifest_from_source(source, filepath)


# scan_all 的副产品：写了 __siqqis_core_manifest__ 但进不了清单的文件·
# 供 build_manifest 落进 scan_stats·免得「声明了」与「在册」同形。
LAST_SCHEMA_REJECTS: list[dict] = []

# 声明形态的廉价文本门：只抓「行首就是 __siqqis_core_manifest__ =」的·
# 避免把注释/字符串里提到这个词的文件当声明报（实测 12 条误报 10 条）。
_DECL_RE = re.compile(r"^\s*__siqqis_core_manifest__\s*=", re.M)


def scan_all(base_dir: Path | None = None) -> dict:
    """全量扫描：遍历所有 .py 文件提取 manifest。"""
    base = base_dir or BASE_DIR
    results = {}
    scanned = 0
    found = 0
    rejects: list[dict] = []

    for py_file in base.rglob("*.py"):
        if any(skip in py_file.parts for skip in SKIP_DIRS):
            continue
        try:
            rel_parts = py_file.relative_to(base).parts
        except ValueError:
            rel_parts = py_file.parts
        if rel_parts and rel_parts[0] in SKIP_ROOT_DIRS:
            continue
        scanned += 1
        try:
            source = py_file.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        if not _DECL_RE.search(source):
            continue
        rel_path = py_file.relative_to(base).as_posix()
        manifest, reason = extract_with_reason(source, py_file)
        if reason in (None, "no_capabilities") and isinstance(manifest, dict) and manifest.get("capabilities"):
            reason = None
        if reason is None:
            found += 1
            results[rel_path] = manifest
            continue
        if reason == "not_top_level":
            # 只在注释/字符串里提到这个词·不是声明·不报（否则报警器一响一半是误报）
            continue
        if reason == "syntax_error":
            # 文件本身语法炸了·归语法守卡管·不在此叠报
            continue
        rejects.append({
            "file": rel_path,
            "reason": reason,
            "top_keys": sorted(str(k) for k in (manifest or {}).keys())[:8] if manifest else [],
        })

    LAST_SCHEMA_REJECTS[:] = rejects
    if rejects:
        print(
            f"[capability_scanner] {len(rejects)} 个文件写了 __siqqis_core_manifest__ 但进不了能力清单"
            "（详情已写进 scan_stats.schema_rejects）：",
            file=sys.stderr,
        )
        for r in rejects[:10]:
            print(f"    - {r['file']}  {r['reason']}  {r.get('top_keys', '')}", file=sys.stderr)

    logger.info("全量扫描完成: %d files scanned, %d manifests found", scanned, found)
    return results


def scan_incremental(file_list: list[str], base_dir: Path | None = None) -> dict:
    """增量扫描：仅扫描指定文件列表。"""
    base = base_dir or BASE_DIR
    results = {}
    for fp in file_list:
        filepath = base / fp if not Path(fp).is_absolute() else Path(fp)
        if filepath.suffix == ".py" and filepath.exists():
            manifest = extract_manifest_from_file(filepath)
            if manifest:
                try:
                    results[filepath.relative_to(base).as_posix()] = manifest
                except ValueError:
                    results[filepath.as_posix()] = manifest
    return results


class DimensionSourceUnavailable(Exception):
    """维度枚举真源缺失/为空 → INPUT_BAD。不得让值域门静默失效（缺表时任何值都能建桶＝假绿）。"""


def build_manifest(scan_results: dict) -> dict:
    """将扫描结果按维度组织为 capability_manifest.json 格式。"""
    dimensions_def = {}
    if DIMENSIONS_PATH.exists():
        with open(DIMENSIONS_PATH, "r", encoding="utf-8") as f:
            dim_data = json.load(f)
            dimensions_def = dim_data.get("dimensions", {})
    if not dimensions_def:
        raise DimensionSourceUnavailable(
            f"维度枚举真源不可用: {DIMENSIONS_PATH}（缺失或 dimensions 为空）"
            " → 值域门不得静默失效，拒建清单"
        )
    legal_dims = set(dimensions_def)
    observability_overrides = _load_observability_overrides()

    manifest = {
        "_d_format": "v1",
        "_type": "capability_manifest",
        "version": "3.0",
        "last_scan": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "scan_stats": {
            "files_scanned": len(scan_results),
            "manifests_found": len(scan_results),
            "schema_rejects": list(LAST_SCHEMA_REJECTS),
        },
        "dimensions": {},
        "connectivity_graph": {"nodes": [], "edges": []},
    }

    dimension_rejects: list[dict] = []
    for filepath, file_manifest in scan_results.items():
        # 值域门：dimension 必须是真源枚举内的值。越界/未声明 → 进既有 rejects 通道，
        # 不建桶、不静默收录（旧写法 dimensions_def.get(dim_id, {}) 让任何字符串都能开桶，
        # 实测造出 18 桶其中 10 桶越界而 schema_rejects 为空）。
        dim_id = file_manifest.get("dimension")
        if not isinstance(dim_id, str) or dim_id not in legal_dims:
            dimension_rejects.append({
                "file": filepath,
                "reason": "dimension_not_in_enum",
                "declared": dim_id,
                "legal": sorted(legal_dims),
                "top_keys": sorted(str(k) for k in file_manifest.keys())[:8],
            })
            continue
        if dim_id not in manifest["dimensions"]:
            dim_info = dimensions_def.get(dim_id, {})
            manifest["dimensions"][dim_id] = {
                "name": dim_info.get("name", dim_id),
                "capabilities": [],
                "score": {"T1_exists": 0, "T2_healthy": 0, "T3_integrated": 0, "total": 0},
            }

        for cap in file_manifest.get("capabilities", []):
            # W4-4 hardening: 防御式跳过畸形 manifest（早期 __siqqis_core_manifest__ 可能
            # 把 capability 写成字符串而非 dict，会让扫描器崩溃）。
            if not isinstance(cap, dict) or not cap.get("id"):
                logger.warning("skip malformed capability in %s: %r", filepath, cap)
                continue
            # ADR-0022 · Phase B Sprint 1 首班教训：保留扩展字段（observability_surface /
            # adr_trace / sop_ref / notes 等）· 以前 whitelist 丢字段，现在 blacklist 只覆盖
            # 受控的六个基础字段，其他 __siqqis_core_manifest__ 里写的都透传。
            cap_entry = dict(cap)  # 浅拷贝保留所有扩展字段
            cap_entry["id"] = cap["id"]
            cap_entry["file"] = filepath
            # 两轴正交：dimension=能力性质（12 维枚举·受值域门约束），
            # domain=业务域（自由值·不受枚举约束）。越界旧值归位时降为 domain，信息不丢。
            if file_manifest.get("domain"):
                cap_entry["domain"] = file_manifest["domain"]
            cap_entry["type"] = cap.get("type", "unknown")
            cap_entry["tier"] = cap.get("tier", "auxiliary")
            cap_entry["health_probe"] = cap.get("health_probe")
            cap_entry["upstream"] = cap.get("upstream", [])
            cap_entry["downstream"] = cap.get("downstream", [])
            _apply_observability_override(cap_entry, observability_overrides.get(cap_entry["id"]))
            # F3-1 漂移防御: observability_surface 全空时自动填充 rationale
            if not _surface_has_signal(cap_entry.get("observability_surface")):
                cap_entry["observability_surface"] = {
                    "siqqis_panel": None,
                    "api_endpoint": None,
                    "rationale_if_none": (
                        f"平台基础能力({cap_entry['id']}) · 无独立 panel · "
                        f"通过相关主面板或治理链路间接可观测"
                    ),
                }
            manifest["dimensions"][dim_id]["capabilities"].append(cap_entry)

            manifest["connectivity_graph"]["nodes"].append({"id": cap["id"], "dimension": dim_id, "file": filepath})
            for ds in cap.get("downstream", []):
                manifest["connectivity_graph"]["edges"].append(
                    {
                        "from": cap["id"],
                        "to": ds,
                        "type": "data_produces",
                        "verified": False,
                        "last_check": None,
                        "status": "unverified",
                    }
                )

    manifest["scan_stats"]["legal_dimensions"] = sorted(legal_dims)
    manifest["scan_stats"]["dimension_enum_rejects"] = len(dimension_rejects)
    if dimension_rejects:
        manifest["scan_stats"]["schema_rejects"] = list(LAST_SCHEMA_REJECTS) + dimension_rejects
        logger.error(
            "%d 个文件的 dimension 不在 12 维枚举内，已拒收不建桶（详情见 scan_stats.schema_rejects）",
            len(dimension_rejects),
        )
        for r in dimension_rejects[:10]:
            logger.error("  %s: declared=%r", r["file"], r["declared"])

    return manifest


def _load_observability_overrides() -> dict[str, dict]:
    """Map observability_manifest panels back to capability observability surfaces."""
    if not OBSERVABILITY_PATH.exists():
        return {}
    try:
        with open(OBSERVABILITY_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError):
        return {}

    overrides: dict[str, dict] = {}
    for panel in data.get("panels", []):
        if not isinstance(panel, dict):
            continue
        cap_id = str(panel.get("capability_ref") or "").strip()
        if not cap_id:
            continue
        siqqis_panel = str(panel.get("siqqis_panel") or "").strip()
        api_endpoint = str(panel.get("api_endpoint") or "").strip()
        rationale = str(panel.get("rationale_if_none") or "").strip()
        if not siqqis_panel and not api_endpoint and not rationale:
            if panel.get("panel_id") or panel.get("starmap_node_id"):
                siqqis_panel = "/settings/kg"
        overrides[cap_id] = {
            "siqqis_panel": siqqis_panel or None,
            "api_endpoint": api_endpoint or None,
            "rationale_if_none": rationale or None,
        }
    return overrides


def _surface_has_signal(surface: dict | None) -> bool:
    if not isinstance(surface, dict):
        return False
    return any(
        isinstance(surface.get(key), str) and surface.get(key).strip()
        for key in ("siqqis_panel", "api_endpoint", "rationale_if_none")
    )


def _apply_observability_override(cap_entry: dict, override: dict | None) -> None:
    if not override or _surface_has_signal(cap_entry.get("observability_surface")):
        return
    cap_entry["observability_surface"] = dict(override)


def _cap_ids(manifest: dict) -> set:
    ids = set()
    for block in (manifest.get("dimensions") or {}).values():
        for cap in (block or {}).get("capabilities") or []:
            if isinstance(cap, dict) and cap.get("id"):
                ids.add(str(cap["id"]))
    return ids


def check_shrink(new_manifest: dict, *, allow_shrink: bool = False) -> list:
    """契约 C2：能力条数单调不减·不得静默变少（UNDECLARED_CAPABILITIES_SOP §八 C2）。

    缩减本身未必是错（源码真的 sunset 了一条能力），但必须是一次「有声的缩减」：
      - 默认拒绝·指名少了哪几条 id 与补救开关；
      - 显式 allow_shrink 时先把在盘旧账整份留痕到 PRE_SHRINK_PATH 再放行。

    血证：2026-09-07 实跑 `--files` 把全仓 81 条能力洗到 1 条·而本清单在 .gitignore 里
    （无 git 可回滚）；同时旧清单里 ~225 条由 autopatch / registrar / evidence_ceiling
    三条不经源码的通道注入·AST 全量重建一次性吃光·事后无法逐值对账。
    """
    if not MANIFEST_PATH.exists():
        return []
    try:
        old = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        # 旧账读坏了不能当成「没有旧账」·那是把损坏伪装成空白
        raise ManifestShrinkRejected(
            f"在盘清单读失败·拒绝覆盖：{type(exc).__name__}: {exc}"
        )
    lost = sorted(_cap_ids(old) - _cap_ids(new_manifest))
    if not lost:
        return []
    if not allow_shrink:
        sample = "、".join(lost[:12]) + (" …" if len(lost) > 12 else "")
        raise ManifestShrinkRejected(
            f"拒写：本轮重建会让能力清单少 {len(lost)} 条（C2 契约：单调不减）。\n"
            f"    消失的 id：{sample}\n"
            f"    确认这是真 sunset（而非误洗）后·重跑并加 --allow-shrink；"
            f"届时旧账会整份留痕到 {PRE_SHRINK_PATH.relative_to(BASE_DIR).as_posix()}"
        )
    PRE_SHRINK_PATH.parent.mkdir(parents=True, exist_ok=True)
    PRE_SHRINK_PATH.write_text(
        json.dumps(old, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    logger.warning(
        "--allow-shrink 放行：能力清单将减 %d 条·旧账已留痕到 %s",
        len(lost),
        PRE_SHRINK_PATH,
    )
    return lost


def _iter_caps(manifest: dict):
    for dname, block in (manifest.get("dimensions") or {}).items():
        if not isinstance(block, dict):
            continue
        for cap in block.get("capabilities") or []:
            if isinstance(cap, dict):
                yield str(dname), cap


def find_foreign_files(manifest: dict, *, root: Path | None = None) -> list:
    """挑出 file 不在本仓的能力条目：返回 [(id, file, 定性)]。"""
    base = root or BASE_DIR
    bad = []
    for _dname, cap in _iter_caps(manifest):
        rel = str(cap.get("file") or "").strip().replace("\\", "/")
        cid = str(cap.get("id") or "<no-id>")
        if not rel:
            bad.append((cid, "<empty>", "无 file 字段"))
            continue
        if rel.startswith("/") or re.match(r"^[A-Za-z]:", rel) or rel.startswith("../"):
            bad.append((cid, rel, "绝对路径或跳出本仓"))
            continue
        if not (base / rel).exists():
            bad.append((cid, rel, "本仓查无此文件"))
    return bad


def check_foreign_files(manifest: dict, *, root: Path | None = None) -> list:
    """契约 C9：能力清单只准记本仓实体（ADR-0377 铁律①② · 一表定尊卑 + 母子分域）。

    与 C2 的区别是这里**不给放行开关**：C2 防的是“洗小”（真 sunset 会发生），
    C9 防的是“混进来”（肢体仓的能力永远不该挂母仓账，确认也不该放行）。

    血证：2026-09-07 取证发现旧母仓清单 308 条里有 228 条 file 指向
    <业务仓>（repo_registry role=limb），其中 165 条指向母仓根本
    不存在的 `api/` 顶层目录；而本清单是 6D / 治理分 / 星图的输入源 —— 肢体账
    就这样进了母仓分数（authority.rule 明写不得）。当时没人拒写，是因为三个注入
    写者各自 write_text 直写清单、绕过了唯一的守卫入口。
    """
    bad = find_foreign_files(manifest, root=root)
    if not bad:
        return []
    sample = "\n    ".join(f"{cid} ← {f}（{why}）" for cid, f, why in bad[:10])
    more = f"\n    …共 {len(bad)} 条" if len(bad) > 10 else ""
    raise ForeignCapabilityPathRejected(
        f"拒写：能力清单里 {len(bad)} 条的 file 不在本仓（C9 契约：只准记本仓实体）。\n"
        f"    {sample}{more}\n"
        "    这些是其他仓（常见为 role=limb 分身仓）的能力，不得挂进母仓账：\n"
        "      · 确属本仓 → 修正条目 file 为仓内相对路径后重跑；\n"
        "      · 确属外仓 → 从数据源（注入器 TARGET / 声明文件）拿掉，不要手改清单后交差；\n"
        "      · 想让肢体能力被看到 → 走分身 export（SIQQIS_SUBSTATUS.json）+ 肢体矩阵面，\n"
        "        绝不并进母仓清单（ADR-0377 铁律②）。本守卫不给 --allow-foreign。"
    )


def write_manifest_file(manifest: dict, *, allow_shrink: bool = False) -> None:
    """唯一落盘口：四个写者（扫描器 / autopatch / registrar / evidence_ceiling）都必须走这里。

    守卫在口上而不是在各写者里：分头自查必然漏一个 —— 这就是 C2 上线后仍被三个
    直写者绕过的原因（ADR-0377 §11 D20）。
    """
    check_foreign_files(manifest)
    check_shrink(manifest, allow_shrink=allow_shrink)
    MANIFEST_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(MANIFEST_PATH, "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)


def save_manifest(manifest: dict, *, allow_shrink: bool = False) -> None:
    """统一评分（T1/T2/T3）后保存 manifest，作为技能树机器主账本。"""
    from scripts.agent.manifest_scoring import apply_manifest_scoring

    lost = check_shrink(manifest, allow_shrink=allow_shrink)
    apply_manifest_scoring(manifest)
    write_manifest_file(manifest, allow_shrink=True)  # 上面已检过·这里不重复扫盘
    if lost:
        logger.warning("本次保存是有声缩减（-%d 条能力）", len(lost))
    logger.info("Manifest saved to %s (%d dimensions)", MANIFEST_PATH, len(manifest.get("dimensions", {})))


def update_manifest_incremental(file_list: list[str]) -> dict:
    """增量更新：扫描指定文件，合并到现有 manifest。全量重建。"""
    existing = {}
    if MANIFEST_PATH.exists():
        with open(MANIFEST_PATH, "r", encoding="utf-8") as f:
            existing = json.load(f)

    new_results = scan_incremental(file_list)
    if not new_results:
        return existing

    all_scan = scan_all()
    manifest = build_manifest(all_scan)
    save_manifest(manifest)
    return manifest


def main() -> None:
    """CLI 入口：全量扫描并生成 manifest。"""
    import argparse
    import sys

    if str(BASE_DIR) not in sys.path:
        sys.path.insert(0, str(BASE_DIR))

    parser = argparse.ArgumentParser(description="SIQQIS_CORE 能力扫描器 v3.0")
    parser.add_argument("--full", action="store_true", help="全量扫描")
    parser.add_argument("--files", nargs="*", help="提示本轮改动范围（清单仍全仓重建）")
    parser.add_argument("--stats", action="store_true", help="仅输出统计信息")
    parser.add_argument(
        "--allow-shrink",
        action="store_true",
        help="承认能力数下降（C2 契约）·放行前旧账整份留痕",
    )
    args = parser.parse_args()

    if args.files:
        # 【危险路径已封】旧写法在这里只扫 args.files 就 build_manifest + 落盘，
        # 等于把整张能力清单洗成「本轮改过的那几个」—— 2026-09-07 实跑过一次：
        # `--files subrepo_view.py` 后全仓 81 条能力只剩 1 条，而本清单在 .gitignore 里
        # （config/capability_manifest.json 属生成物），洗掉了没 git 可回滚。
        # 清单是全仓的账，不是本轮改动的账 —— 所以任何入口都必须全量重建（与 return 钩子、
        # daemon PATROL-11 同口径），--files 只保留为「本轮改了哪些」的提示。
        print(f"[capability_scanner] --files 共 {len(args.files)} 个（提示用）；清单仍按全仓重建", file=sys.stderr)

    try:
        manifest = build_manifest(scan_all())
        save_manifest(manifest, allow_shrink=args.allow_shrink)
    except ForeignCapabilityPathRejected as exc:
        # 不用 emoji：GBK 控制台打不出会 UnicodeEncodeError 把脚本直接弄死
        print(f"[capability_scanner] [C9-REJECT] {exc}", file=sys.stderr)
        raise SystemExit(3)
    except ManifestShrinkRejected as exc:
        # 不用 emoji：GBK 控制台打不出会 UnicodeEncodeError 把脚本直接弄死
        print(f"[capability_scanner] [C2-REJECT] {exc}", file=sys.stderr)
        raise SystemExit(2)
    except DimensionSourceUnavailable as exc:
        print(f"[capability_scanner] [DIM-INPUT-BAD] {exc}", file=sys.stderr)
        raise SystemExit(2)

    if args.stats:
        print(
            json.dumps(
                {
                    "dimensions": len(manifest["dimensions"]),
                    "total_capabilities": sum(len(d["capabilities"]) for d in manifest["dimensions"].values()),
                    "connectivity_nodes": len(manifest["connectivity_graph"]["nodes"]),
                    "connectivity_edges": len(manifest["connectivity_graph"]["edges"]),
                },
                indent=2,
            )
        )
    else:
        print(
            json.dumps(
                {
                    "ok": True,
                    "dimensions": len(manifest["dimensions"]),
                    "capabilities": sum(len(d["capabilities"]) for d in manifest["dimensions"].values()),
                    "path": str(MANIFEST_PATH),
                },
                ensure_ascii=False,
            )
        )


if __name__ == "__main__":
    main()
