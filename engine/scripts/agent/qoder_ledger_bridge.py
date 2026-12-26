#!/usr/bin/env python3
"""qoder_ledger_bridge.py — eng-sharingan 台账线（V1 · 2026-09-09 接回经验脐带）。

把 Qoder 宿主会话台账（%APPDATA%/QoderCN/SharedClientCache/cli/projects/<proj>/
<task_id>.session.execution.jsonl，parts 形）物化为仓根 `agent-transcripts/`
（Cursor 形 role+message.content 块），使 sharingan_reflect --source transcript /
transcript_distiller / observe_skill_library_need 三个既有消费方零改动复活。

SSOT: docs/platform/SHARINGAN_ENGINE_SSOT.md §五/§八 · SOP: docs/sop/SHARINGAN_SOP.md 台账线
Gap:  SSOT G-07（三症同源：transcripts_not_found / atoms=1 / distinct_used=0）

铁律：
  - 输出目录 agent-transcripts/ 已 .gitignore（对话隐私永不入库）
  - 源台账 append-only → 按字节 offset 断点续传，只读增量，不回写宿主目录
  - 零 LLM、零三方依赖；失败跳过不吞账（逐文件记账 errors）

Usage:
  python scripts/agent/qoder_ledger_bridge.py                    # 默认只桥母仓窗（f--SIQQIS_CORE）
  python scripts/agent/qoder_ledger_bridge.py --all-projects     # 全项目
  python scripts/agent/qoder_ledger_bridge.py --dry-run --json
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT_DIR = ROOT / "agent-transcripts"
STATE_PATH = ROOT / "data" / "sharingan" / "bridge_state.json"
# 归属判定单点＝utils.repo_identity.repo_id_for_host_project（精确 token 匹配，不用子串）


def _qoder_projects_root() -> Path | None:
    appdata = os.environ.get("APPDATA", "")
    if not appdata:
        return None
    p = Path(appdata) / "QoderCN" / "SharedClientCache" / "cli" / "projects"
    return p if p.is_dir() else None


def _ide_conversation_roots() -> list[Path]:
    """IDE 面板会话根（与 Quest/CLI 面不同的另一半）。

    2026-09-09 复查波：桥旧实现只扫 `SharedClientCache/cli/projects`，而 IDE 面板里的会话
    （实测本机 8 份，**包括正在与大王对话的这一窗**）落在
    `~/.qoder-cn/cache/projects/<proj>/conversation-history/<task>/<task>.jsonl` → 从未进台账。
    """
    home = Path.home()
    out = []
    for base in (home / ".qoder-cn", home / ".qoder"):
        p = base / "cache" / "projects"
        if p.is_dir():
            out.append(p)
    return out


def _iter_ide_sources(all_projects: bool = False) -> list[Path]:
    """枚举 IDE 面会话文件，归属过滤与 CLI 面同一口径（默认只本仓）。"""
    srcs: list[Path] = []
    for proot in _ide_conversation_roots():
        for d in sorted(proot.iterdir()):
            if not d.is_dir():
                continue
            if not all_projects and not _is_self_project(d.name):
                continue
            ch = d / "conversation-history"
            if ch.is_dir():
                srcs += sorted(ch.rglob("*.jsonl"))
    return srcs


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _parts_to_cursor_lines(obj: dict) -> list[dict]:
    """一行 Qoder 记录 → 0..N 行 Cursor 形记录。parts 形经 2026-09-09 探针取证。

    映射：
      user/text / assistant/text        → content[{type:text}]
      assistant/tool_call               → content[{type:tool_use, name, input(解析后)}]
      tool/tool_result                  → role=user content[{type:tool_result}]
      reasoning / finish                → skip（噪声地板：distiller/reflect 只吃 text+tool_use）
    """
    role = obj.get("role") or ""
    if "parts" not in obj and isinstance(obj.get("message"), dict):
        # IDE 面板会话面本就是 Cursor 形（实测 top keys = [role, message]）→ 直接规范化，不重造映射
        content = (obj["message"] or {}).get("content")
        if isinstance(content, str):
            content = [{"type": "text", "text": content}]
        return [{
            "role": role,
            "message": {"content": content or []},
            "session_id": obj.get("session_id") or obj.get("taskId") or "",
            "uuid": obj.get("id") or obj.get("uuid") or "",
            "timestamp": obj.get("created_at") or obj.get("timestamp") or "",
            "model": obj.get("model") or "",
            "source_surface": "ide",  # 归属显式（复查波红线：混池即污染）
        }]
    content: list[dict] = []
    for part in obj.get("parts") or []:
        if not isinstance(part, dict):
            continue
        pt = part.get("type")
        data = part.get("data") or {}
        if pt == "text":
            text = data.get("text") or ""
            if text.strip():
                content.append({"type": "text", "text": text})
        elif pt == "tool_call":
            raw_input = data.get("input")
            try:
                parsed = json.loads(raw_input) if isinstance(raw_input, str) else (raw_input or {})
            except (json.JSONDecodeError, TypeError):
                parsed = {"raw": str(raw_input)[:2000]}
            content.append(
                {
                    "type": "tool_use",
                    "id": data.get("id", ""),
                    "name": data.get("name", ""),
                    "input": parsed if isinstance(parsed, dict) else {"value": parsed},
                }
            )
        elif pt == "tool_result":
            content.append(
                {
                    "type": "tool_result",
                    "tool_use_id": data.get("tool_use_id", ""),
                    "name": data.get("name", ""),
                    "content": str(data.get("content", ""))[:8000],
                }
            )
        # reasoning / finish 等：跳过
    if not content:
        return []
    line = {
        "role": role,
        "message": {"content": content},
        "session_id": obj.get("session_id", ""),
        "uuid": obj.get("id", ""),
        "timestamp": obj.get("created_at", ""),
        "model": obj.get("model", ""),
    }
    return [line]


def _load_state() -> dict:
    try:
        return json.loads(STATE_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _save_state(state: dict) -> None:
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    STATE_PATH.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")


def _rel(p: Path) -> str:
    """展示/记账用相对路径：不在仓根下（输出被外指或测试临时目录）则回退绝对路径。"""
    try:
        return str(p.relative_to(ROOT)).replace("\\", "/")
    except ValueError:
        return str(p).replace("\\", "/")


def _project_of(src_key: str) -> str:
    """源路径 → Qoder 项目目录名（f--SIQQIS_CORE / SIQQIS_CORE-7969a8a7 / f--pp ...）。

    归属真源就是 state 的 key 本身（源全路径），不另建 sidecar/新账本。
    铁律：取 `projects` 后那一段，不能取 parts[-2]——CLI 面文件直放在项目目录下（parts[-2] 恰好对），
    而 IDE 面多一层 `conversation-history/<task>/`，parts[-2] 会变成 task 名 → 曾把本仓会话误判跨仓清掉。
    """
    parts = list(Path(src_key).parts)
    if "projects" in parts:
        i = parts.index("projects")
        if i + 1 < len(parts):
            return parts[i + 1]
    return parts[-2] if len(parts) >= 2 else ""


def _identity_fns():
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from utils.repo_identity import repo_id_for_host_project, self_repo_id

    return repo_id_for_host_project, self_repo_id


_SELF_RID_CACHE: list = []


def _self_rid() -> str | None:
    if not _SELF_RID_CACHE:
        _for_host, _self = _identity_fns()
        _SELF_RID_CACHE.append(_self())
    return _SELF_RID_CACHE[0]


def _is_self_project(name: str) -> bool:
    """采集口径：只有精确判定为本仓才收（认不出→跳过，非破坏性）。"""
    for_host, _self = _identity_fns()
    return for_host(name) == _self_rid()


def _is_foreign(src_key: str) -> bool:
    """清理口径：**已知他仓**才算 foreign。认不出的不清——purge 会删物化面，
    身份不明时宁可留着报 unresolved，也不得误删本仓经验（不兜底的另一面：不猜着删）。
    """
    for_host, _self = _identity_fns()
    rid = for_host(_project_of(src_key))
    return bool(rid) and rid != _self_rid()


def purge_foreign(state: dict, dry: bool = False) -> dict:
    """清掉历史 `--all-projects` 灌进来的跨仓物化面 + 对应 state 条目。

    2026-09-09 复查波：guardian 旧写法每日带 --all-projects 跑一次，把 pp/OneTakeMVP/
    BugShangxue 等其它仓的会话当本仓经验蒸馏（115 份物化中仅 23 份属本仓）。
    止污染源后必须同步收史账面，否则“改窄口径”等于没改。
    可逆性：源台账全部仍在盘（实测 153/153 存在），跨仓内容如需采证可显式重跑 --all-projects。
    留痕：每次清理追写 data/sharingan/ledger_foreign_purge_log.jsonl。
    """
    kept, dropped_keys, dropped_files = {}, 0, 0
    removed = []
    for key, ent in state.items():
        if not _is_foreign(key):
            kept[key] = ent
            continue
        dropped_keys += 1
        out = (ent or {}).get("out") if isinstance(ent, dict) else None
        if out:
            target = ROOT / str(out)
            if target.is_file():
                try:
                    sess_dir = target.parent
                    if not dry:
                        target.unlink()
                        if not any(sess_dir.iterdir()):
                            sess_dir.rmdir()
                    dropped_files += 1
                    removed.append({"source": key, "out": str(out), "project": _project_of(key)})
                except OSError:
                    pass
    if removed and not dry:
        log = STATE_PATH.parent / "ledger_foreign_purge_log.jsonl"
        log.parent.mkdir(parents=True, exist_ok=True)
        stamp = _utc_now()
        with log.open("a", encoding="utf-8") as f:
            for r in removed:
                r["purged_at"] = stamp
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
    return {"dropped_state_keys": dropped_keys, "dropped_materialized": dropped_files,
            "kept_state_keys": len(kept)}


def bridge_one(src: Path, state: dict, dry: bool) -> dict:
    """单文件桥接：按 offset 续传增量。返回 {file, status, new_lines, converted_lines}"""
    st = src.stat()
    key = str(src.resolve())
    ent = state.get(key, {})
    offset = int(ent.get("offset", 0))
    task_id = src.name
    for suf in (".session.execution.jsonl", ".jsonl"):
        if task_id.endswith(suf):
            task_id = task_id[: -len(suf)]
            break
    conv_dir = OUT_DIR / task_id
    conv_path = conv_dir / f"{task_id}.jsonl"

    size = st.st_size
    if size < offset:  # 源被截断重建 → 从头再来
        offset = 0
    if size == offset:
        return {"file": src.name, "status": "unchanged", "new_lines": 0, "converted_lines": 0}

    new_lines = converted = 0
    out_records: list[str] = []
    with src.open("r", encoding="utf-8", errors="replace") as fh:
        fh.seek(offset)
        for raw in fh:
            new_lines += 1
            raw = raw.strip()
            if not raw:
                continue
            try:
                obj = json.loads(raw)
            except json.JSONDecodeError:
                continue
            for cur in _parts_to_cursor_lines(obj):
                converted += 1
                out_records.append(json.dumps(cur, ensure_ascii=False))
        new_offset = fh.tell()

    if not dry and out_records:
        conv_dir.mkdir(parents=True, exist_ok=True)
        with conv_path.open("a", encoding="utf-8") as fo:
            fo.write("\n".join(out_records) + "\n")

    state[key] = {"offset": new_offset, "size": size, "mtime": st.st_mtime, "bridged_at": _utc_now(),
                  "out": _rel(conv_path)}
    return {"file": src.name, "status": "bridged" if not dry else "dry", "new_lines": new_lines,
            "converted_lines": converted}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="eng-sharingan 台账线 · Qoder→agent-transcripts 物化")
    ap.add_argument("--all-projects", action="store_true", help="不只母仓窗，桥全部项目目录")
    ap.add_argument("--max-mb", type=int, default=60, help="单源文件超此大小则跳过（默认 60MB）")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    proot = _qoder_projects_root()
    if proot is None:
        print(json.dumps({"ok": False, "error": "qoder projects root not found"}))
        return 1

    sources: list[Path] = []
    for d in sorted(proot.iterdir()):
        if not d.is_dir():
            continue
        if not args.all_projects and not _is_self_project(d.name):
            continue
        sources += sorted(d.glob("*.session.execution.jsonl"))

    # IDE 面板会话面（同口径归属过滤）：不接这一半，与大王对话的经历永远不进经验台账
    sources += _iter_ide_sources(all_projects=args.all_projects)

    state = _load_state()
    results, errors = [], 0
    for src in sources:
        try:
            if src.stat().st_size > args.max_mb * 1024 * 1024:
                results.append({"file": src.name, "status": "skipped_too_big"})
                continue
            results.append(bridge_one(src, state, args.dry_run))
        except Exception as e:  # 单文件失败不吞全量（与日扫同纪律）
            errors += 1
            results.append({"file": src.name, "status": "error", "error": str(e)[:200]})

    purge_stats = None
    if not args.all_projects:
        # 默认口径（只本仓）同时自愈式收回历史跨仓账面——只改窄口径不清史账面等于没改。
        purge_stats = purge_foreign(state, dry=args.dry_run)
        state = {k: v for k, v in state.items() if not _is_foreign(k)}

    if not args.dry_run:
        _save_state(state)

    bridged = [r for r in results if r["status"] in ("bridged", "dry")]
    summary = {
        "ok": errors == 0 and bool(sources),
        "sources_found": len(sources),
        "bridged_files": len(bridged),
        "converted_lines": sum(r.get("converted_lines", 0) for r in bridged),
        "errors": errors,
        "out_dir": _rel(OUT_DIR),
        "dry_run": args.dry_run,
        "foreign_purge": purge_stats,
    }
    if not sources:
        # 断线症状不得与“无新料”同形：扫不到本仓会话源 = 宿主缓存被清/项目目录改名/口径错
        summary["error"] = (
            "no_sources_matched: 台账线扫不到任何会话源（本仓身份=%r）→ 经验脐带断线，不得计健康"
            % (_self_rid() or "unknown")
        )
    if args.json:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    else:
        line = (f"OK sources={summary['sources_found']} bridged={summary['bridged_files']} "
                f"lines={summary['converted_lines']} errors={errors} → {summary['out_dir']}/")
        if purge_stats:
            line += (f" | foreign_purge: state-{purge_stats['dropped_state_keys']} "
                     f"files-{purge_stats['dropped_materialized']} kept={purge_stats['kept_state_keys']}")
        if not sources:
            line = "FAIL " + summary["error"]
        print(line)
    return 0 if summary["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
