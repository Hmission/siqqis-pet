#!/usr/bin/env python3
"""agent-transcripts → memory_graph：规则抽取（零 LLM）+ 可选 LLM 概念/决策层。

用法：
  python scripts/agent/transcript_distiller.py --rules-only
  python scripts/agent/transcript_distiller.py --llm --limit 50
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

try:
    from utils.env_bootstrap import bootstrap

    bootstrap(verbose=False)
except Exception:
    pass

from scripts.agent.memory_graph_paths import (  # noqa: E402
    EDGES_PATH,
    INDEX_DIR,
    NODES_PATH,
    default_transcripts_root,
    ensure_dirs,
)

_SKILL_RE = re.compile(r"\.cursor/skills/([^/\\]+)/SKILL\.md", re.I)
_COMMIT_RE = re.compile(r"\b([0-9a-f]{7,40})\b", re.I)
_PATH_KEYS = frozenset(
    {
        "path",
        "file_path",
        "filepath",
        "target_file",
        "file",
        "uri",
        "abs_path",
        "relative_path",
    }
)

# MR-02 心智隐私闸门 · 奴家私域
# 这些前缀下的文件**不**进入 memory_graph 的 File/Module 节点与索引。
# 蒸馏看到的是"会话引用了私域文件"这一事实，都抹掉——文件名本身也是记忆。
# 见 docs/platform/SIQQIS_KEEP_WAKING_SSOT.md §3 / to_myself.md MR-02 条款。
_PRIVATE_PATH_PREFIXES = (
    "data/private/nv_yao_inner/",
    "data/private/nv_yao_inner",
    "data/private/diary.ccn",
    "nv_yao_inner/",
)


def _is_private_path(fp: str) -> bool:
    """判定路径是否落在奴家心智私域（MR-02 保护区）。"""
    if not fp:
        return False
    s = fp.strip().replace("\\", "/").lower()
    # 剥掉常见前缀变体（盘符、./、绝对路径等）
    for head in ("<旧工作根>/onetakemvp/", "./", "/"):
        if s.startswith(head):
            s = s[len(head) :]
            break
    for pref in _PRIVATE_PATH_PREFIXES:
        if s.startswith(pref.lower()):
            return True
    return False


def _stable_id(kind: str, key: str) -> str:
    h = hashlib.sha256(f"{kind}:{key}".encode("utf-8")).hexdigest()[:16]
    return f"{kind}:{h}"


def _norm_path(s: str) -> str:
    s = s.strip().replace("\\", "/")
    if len(s) > 512:
        s = s[:512]
    return s


def _walk_dict_for_paths(obj: Any, out: list[str]) -> None:
    if isinstance(obj, dict):
        for k, v in obj.items():
            lk = str(k).lower()
            if lk in _PATH_KEYS or lk.endswith("_path") or lk.endswith("path"):
                if isinstance(v, str) and ("/" in v or "\\" in v or v.endswith((".py", ".ts", ".tsx", ".md", ".json"))):
                    out.append(_norm_path(v))
            _walk_dict_for_paths(v, out)
    elif isinstance(obj, list):
        for x in obj:
            _walk_dict_for_paths(x, out)


def _module_from_file(fp: str) -> str:
    fp = _norm_path(fp)
    parts = [p for p in fp.split("/") if p]
    if len(parts) >= 2:
        return "/".join(parts[:2]) + "/"
    if parts:
        return parts[0] + "/"
    return "unknown/"


def _parse_line_event(line_obj: dict, line_no: int, session_uuid: str, path: Path) -> dict[str, Any]:
    """单条 jsonl 解析为事件列表（扁平）。"""
    events: list[dict[str, Any]] = []
    role = line_obj.get("role")
    msg = line_obj.get("message") or {}
    content = msg.get("content")
    if isinstance(content, list):
        for block in content:
            if not isinstance(block, dict):
                continue
            typ = block.get("type")
            if typ == "text":
                events.append(
                    {
                        "kind": "text",
                        "role": role,
                        "text": block.get("text") or "",
                        "line": line_no,
                    }
                )
            elif typ == "tool_use":
                events.append(
                    {
                        "kind": "tool_use",
                        "role": role,
                        "name": block.get("name") or "",
                        "input": block.get("input") or {},
                        "line": line_no,
                    }
                )
    return {"events": events, "raw_role": role}


def _mcp_tag(tool_name: str, inp: Any) -> str | None:
    t = (tool_name or "").lower()
    if "mcp" in t or t in ("call_mcp_tool", "mcp_call"):
        if isinstance(inp, dict):
            srv = inp.get("server") or inp.get("mcpServer") or "unknown"
            tl = inp.get("toolName") or inp.get("tool") or ""
            return f"{srv}:{tl}"
    return None


def ingest_jsonl(
    jsonl_path: Path,
    transcripts_root: Path,
    session_uuid: str,
    parent_uuid: str | None,
) -> tuple[list[dict], list[dict]]:
    """返回 nodes, edges 增量（不含合并）。"""
    nodes: dict[str, dict] = {}
    edges: list[dict] = []

    rel = jsonl_path.relative_to(transcripts_root)
    src_base = {"kind": "jsonl", "uuid": session_uuid, "path": str(jsonl_path)}
    st = jsonl_path.stat()

    def add_source(obj: dict, line_no: int) -> None:
        s = dict(src_base)
        s["line"] = line_no
        obj.setdefault("sources", []).append(s)

    sid = f"session:{session_uuid}"
    nodes[sid] = {
        "id": sid,
        "kind": "Session",
        "props": {
            "uuid": session_uuid,
            "parent": parent_uuid,
            "rel_path": str(rel).replace("\\", "/"),
            "mtime_start": datetime.fromtimestamp(st.st_mtime, tz=timezone.utc).isoformat().replace("+00:00", "Z"),
            "bytes": st.st_size,
        },
        "sources": [dict(src_base)],
    }

    tool_counts: dict[str, int] = defaultdict(int)
    mcp_counts: dict[str, int] = defaultdict(int)
    skill_hits: set[str] = set()
    commits: set[str] = set()
    files: set[str] = set()

    lines = jsonl_path.read_text(encoding="utf-8", errors="replace").splitlines()
    nodes[sid]["props"]["line_count"] = len(lines)

    for line_no, line in enumerate(lines, start=1):
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        pe = _parse_line_event(obj, line_no, session_uuid, jsonl_path)
        for ev in pe["events"]:
            if ev["kind"] == "text":
                text = ev.get("text") or ""
                for m in _SKILL_RE.finditer(text):
                    skill_hits.add(m.group(1))
                for m in _COMMIT_RE.finditer(text):
                    if "commit" in text.lower()[max(0, m.start() - 40) : m.end() + 40].lower():
                        commits.add(m.group(1)[:40])
            elif ev["kind"] == "tool_use":
                tn = ev.get("name") or ""
                tool_counts[tn] += 1
                inp = ev.get("input")
                paths: list[str] = []
                _walk_dict_for_paths(inp, paths)
                for p in paths:
                    if p.startswith("http"):
                        continue
                    if _is_private_path(p):
                        continue  # MR-02 · 奴家心智私域路径不入图
                    files.add(p)
                tag = _mcp_tag(tn, inp)
                if tag:
                    mcp_counts[tag] += 1

    # File / Module nodes + edges
    for fp in files:
        fid = _stable_id("file", fp.lower())
        if fid not in nodes:
            nodes[fid] = {
                "id": fid,
                "kind": "File",
                "props": {"path": fp},
                "sources": [dict(src_base)],
            }
        else:
            add_source(nodes[fid], 1)
        eid = f"e:{hashlib.sha256(f'{sid}|TOUCHED|{fid}'.encode()).hexdigest()[:16]}"
        edges.append(
            {
                "id": eid,
                "src": sid,
                "dst": fid,
                "kind": "SESSION_TOUCHED_FILE",
                "props": {},
                "sources": [dict(src_base)],
            }
        )
        mod = _module_from_file(fp)
        mid = _stable_id("module", mod)
        if mid not in nodes:
            nodes[mid] = {
                "id": mid,
                "kind": "Module",
                "props": {"prefix": mod},
                "sources": [dict(src_base)],
            }
        eid2 = f"e:{hashlib.sha256(f'{sid}|MODULE|{mid}'.encode()).hexdigest()[:16]}"
        edges.append(
            {
                "id": eid2,
                "src": sid,
                "dst": mid,
                "kind": "SESSION_RELATED_MODULE",
                "props": {},
                "sources": [dict(src_base)],
            }
        )

    for tn, cnt in tool_counts.items():
        tid = _stable_id("tool", tn)
        if tid not in nodes:
            nodes[tid] = {"id": tid, "kind": "Tool", "props": {"name": tn}, "sources": [dict(src_base)]}
        edges.append(
            {
                "id": f"e:{hashlib.sha256(f'{sid}|TOOL|{tid}'.encode()).hexdigest()[:16]}",
                "src": sid,
                "dst": tid,
                "kind": "SESSION_USED_TOOL",
                "props": {"count": cnt},
                "sources": [dict(src_base)],
            }
        )

    for mcp, cnt in mcp_counts.items():
        nid = _stable_id("mcp", mcp)
        if nid not in nodes:
            nodes[nid] = {"id": nid, "kind": "MCP", "props": {"tag": mcp}, "sources": [dict(src_base)]}
        edges.append(
            {
                "id": f"e:{hashlib.sha256(f'{sid}|MCP|{nid}'.encode()).hexdigest()[:16]}",
                "src": sid,
                "dst": nid,
                "kind": "SESSION_USED_MCP",
                "props": {"count": cnt},
                "sources": [dict(src_base)],
            }
        )

    for sk in skill_hits:
        kid = _stable_id("skill", sk)
        if kid not in nodes:
            nodes[kid] = {
                "id": kid,
                "kind": "Skill",
                "props": {"name": sk},
                "sources": [dict(src_base)],
            }
        edges.append(
            {
                "id": f"e:{hashlib.sha256(f'{sid}|SKILL|{kid}'.encode()).hexdigest()[:16]}",
                "src": sid,
                "dst": kid,
                "kind": "SESSION_USED_SKILL",
                "props": {},
                "sources": [dict(src_base)],
            }
        )

    for c in commits:
        cid = _stable_id("commit", c)
        if cid not in nodes:
            nodes[cid] = {"id": cid, "kind": "Commit", "props": {"sha": c}, "sources": [dict(src_base)]}
        edges.append(
            {
                "id": f"e:{hashlib.sha256(f'{sid}|COMMIT|{cid}'.encode()).hexdigest()[:16]}",
                "src": sid,
                "dst": cid,
                "kind": "SESSION_REF_COMMIT",
                "props": {},
                "sources": [dict(src_base)],
            }
        )

    # subagents: 目录 subagents/*.jsonl
    sub_dir = jsonl_path.parent / "subagents"
    if sub_dir.is_dir():
        for sub in sub_dir.glob("*.jsonl"):
            su = sub.stem
            eid = f"e:{hashlib.sha256(f'{sid}|SUB|{su}'.encode()).hexdigest()[:16]}"
            edges.append(
                {
                    "id": eid,
                    "src": sid,
                    "dst": f"session:{su}",
                    "kind": "SESSION_HAS_SUBAGENT",
                    "props": {},
                    "sources": [dict(src_base)],
                }
            )

    return list(nodes.values()), edges


def merge_nodes_file(path: Path, new_nodes: list[dict]) -> None:
    """按 id upsert 写入 nodes.jsonl（全量重写）。Session 节点 props/sources 合并而非覆盖。"""
    existing: dict[str, dict] = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                o = json.loads(line)
                existing[o["id"]] = o
            except (json.JSONDecodeError, KeyError):
                continue

    def _merge_one(old: dict, new: dict) -> dict:
        if old.get("kind") == "Session" and new.get("kind") == "Session":
            op = dict(old.get("props") or {})
            op.update(new.get("props") or {})
            old["props"] = op
            ss = list(old.get("sources") or [])
            ss.extend(new.get("sources") or [])
            old["sources"] = ss
            return old
        return new

    for n in new_nodes:
        nid = n["id"]
        if nid in existing:
            existing[nid] = _merge_one(existing[nid], n)
        else:
            existing[nid] = n
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        for nid in sorted(existing.keys()):
            f.write(json.dumps(existing[nid], ensure_ascii=False) + "\n")


def append_edges_file(path: Path, new_edges: list[dict]) -> None:
    """边追加（按 id 去重）。"""
    seen: set[str] = set()
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                o = json.loads(line)
                seen.add(o.get("id", ""))
            except json.JSONDecodeError:
                continue
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        for e in new_edges:
            eid = e.get("id")
            if eid in seen:
                continue
            seen.add(eid)
            f.write(json.dumps(e, ensure_ascii=False) + "\n")


def build_indexes() -> dict[str, Any]:
    """由 nodes/edges 构建倒排索引 JSON。"""
    ensure_dirs()
    by_file: dict[str, list[str]] = defaultdict(list)
    by_module: dict[str, list[str]] = defaultdict(list)
    by_date: dict[str, list[str]] = defaultdict(list)
    by_concept: dict[str, list[str]] = defaultdict(list)
    by_bug: dict[str, list[str]] = defaultdict(list)
    sessions: dict[str, dict] = {}
    file_id_to_path: dict[str, str] = {}
    mod_id_to_prefix: dict[str, str] = {}
    concept_id_to_label: dict[str, str] = {}
    bug_id_to_title: dict[str, str] = {}

    if not NODES_PATH.exists():
        return {"status": "empty"}

    for line in NODES_PATH.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            n = json.loads(line)
        except json.JSONDecodeError:
            continue
        kind = n.get("kind")
        nid = n.get("id")
        if kind == "Session":
            sessions[nid] = n
        elif kind == "File":
            file_id_to_path[nid] = n.get("props", {}).get("path") or ""
        elif kind == "Module":
            mod_id_to_prefix[nid] = n.get("props", {}).get("prefix") or ""
        elif kind == "Concept":
            concept_id_to_label[nid] = n.get("props", {}).get("label") or ""
        elif kind == "Bug":
            bug_id_to_title[nid] = str(n.get("props", {}).get("title") or n.get("props", {}).get("id") or "")

    if EDGES_PATH.exists():
        for line in EDGES_PATH.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                e = json.loads(line)
            except json.JSONDecodeError:
                continue
            k = e.get("kind")
            src = e.get("src")
            dst = e.get("dst")
            if not src or not dst:
                continue
            if k == "SESSION_TOUCHED_FILE":
                fp = file_id_to_path.get(dst, "")
                if fp and src not in by_file[fp]:
                    by_file[fp].append(src)
            elif k == "SESSION_RELATED_MODULE":
                mn = mod_id_to_prefix.get(dst, "")
                if mn and src not in by_module[mn]:
                    by_module[mn].append(src)
            elif k == "SESSION_DISCUSSED_CONCEPT":
                lab = concept_id_to_label.get(dst, dst)
                if src not in by_concept[lab]:
                    by_concept[lab].append(src)
            elif k in ("SESSION_DISCUSSED_BUG", "BUG_FIXED_BY_FIX"):
                title = bug_id_to_title.get(dst, dst)
                if src not in by_bug[title]:
                    by_bug[title].append(src)

    for sid, sn in sessions.items():
        ts = sn.get("props", {}).get("mtime_start") or ""
        if len(ts) >= 7:
            ym = ts[:7]
            if sid not in by_date[ym]:
                by_date[ym].append(sid)

    (INDEX_DIR / "by-file").mkdir(parents=True, exist_ok=True)
    (INDEX_DIR / "by-module").mkdir(parents=True, exist_ok=True)
    (INDEX_DIR / "by-date").mkdir(parents=True, exist_ok=True)

    for fp, lst in by_file.items():
        h = hashlib.sha256(fp.encode("utf-8")).hexdigest()[:12]
        (INDEX_DIR / "by-file" / f"{h}.json").write_text(
            json.dumps({"path": fp, "sessions": lst}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    (INDEX_DIR / "by-file" / "_manifest.json").write_text(
        json.dumps({"n_paths": len(by_file)}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    for mod, lst in by_module.items():
        h = hashlib.sha256(mod.encode("utf-8")).hexdigest()[:12]
        (INDEX_DIR / "by-module" / f"{h}.json").write_text(
            json.dumps({"module": mod, "sessions": lst}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    for ym, lst in sorted(by_date.items()):
        (INDEX_DIR / "by-date" / f"{ym}.json").write_text(
            json.dumps({"month": ym, "sessions": lst}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    (INDEX_DIR / "by-concept").mkdir(parents=True, exist_ok=True)
    for lab, lst in by_concept.items():
        h = hashlib.sha256(lab.encode("utf-8")).hexdigest()[:12]
        (INDEX_DIR / "by-concept" / f"{h}.json").write_text(
            json.dumps({"concept": lab, "sessions": lst}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    (INDEX_DIR / "by-bug").mkdir(parents=True, exist_ok=True)
    for title, lst in by_bug.items():
        if not title:
            continue
        h = hashlib.sha256(title.encode("utf-8")).hexdigest()[:12]
        (INDEX_DIR / "by-bug" / f"{h}.json").write_text(
            json.dumps({"bug": title, "sessions": lst}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    return {
        "by_file": len(by_file),
        "by_module": len(by_module),
        "by_date": len(by_date),
        "by_concept": len(by_concept),
        "by_bug": len(by_bug),
    }


def _append_session_follows_edges(transcripts_root: Path) -> int:
    """主会话（非 subagents）按 mtime 排序，相邻 SESSION_FOLLOWS_SESSION。"""
    from scripts.agent.transcript_archive import iter_transcript_jsonl  # noqa: PLC0415

    mains: list[tuple[float, str, Path]] = []
    for path, uuid, parent in iter_transcript_jsonl(transcripts_root):
        if parent is not None:
            continue
        st = path.stat()
        mains.append((st.st_mtime, uuid, path))
    mains.sort(key=lambda x: x[0])
    edges: list[dict] = []
    for i in range(len(mains) - 1):
        _, u1, p1 = mains[i]
        _, u2, _p2 = mains[i + 1]
        src = {"kind": "jsonl", "uuid": u1, "path": str(p1), "line": 0}
        eid = f"e:{hashlib.sha256(f'FOLLOWS|{u1}|{u2}'.encode()).hexdigest()[:16]}"
        edges.append(
            {
                "id": eid,
                "src": f"session:{u1}",
                "dst": f"session:{u2}",
                "kind": "SESSION_FOLLOWS_SESSION",
                "props": {},
                "sources": [src],
            }
        )
    append_edges_file(EDGES_PATH, edges)
    return len(edges)


def run_rules_only(transcripts_root: Path, limit: int = 0) -> dict[str, Any]:
    from scripts.agent.transcript_archive import iter_transcript_jsonl  # noqa: PLC0415

    ensure_dirs()
    all_nodes: list[dict] = []
    all_edges: list[dict] = []
    n = 0
    for path, uuid, parent in iter_transcript_jsonl(transcripts_root):
        if limit and n >= limit:
            break
        nodes, edges = ingest_jsonl(path, transcripts_root, uuid, parent)
        all_nodes.extend(nodes)
        all_edges.extend(edges)
        n += 1

    merge_nodes_file(NODES_PATH, all_nodes)
    append_edges_file(EDGES_PATH, all_edges)
    follow_n = _append_session_follows_edges(transcripts_root)
    idx = build_indexes()
    return {
        "ingested_sessions": n,
        "nodes_written": len(all_nodes),
        "edges_appended": len(all_edges),
        "follow_edges": follow_n,
        "index": idx,
    }


_LLM_SYSTEM_PROMPT = (
    "你是一个知识图谱抽取器。输入是 Cursor 智能体一次会话的 jsonl（多事件拼接）。"
    "只输出一个 JSON 对象，不要 markdown、不要解释。字段："
    "summary（3-5 句中文摘要）、"
    "intent（feature|bug|refactor|question|governance 之一）、"
    "outcome（merged|todo|abandoned|discussion 之一）、"
    "concepts（短中文词数组）、"
    "bugs（[{id,title}] 数组）、fixes（[{id,title}] 数组）、decisions（[{id,title}] 数组）。"
    "任何一项无内容请用空数组 []。"
)


def _strip_code_fences(txt: str) -> str:
    s = txt.strip()
    if s.startswith("```"):
        s = re.sub(r"^```[a-zA-Z]*\n", "", s)
        s = re.sub(r"\n```$", "", s)
    return s


def _llm_extract(
    session_text: str,
    session_uuid: str,
    *,
    config_id: str | None,
    task_type: str,
    max_chars: int,
    timeout_s: int,
) -> dict[str, Any] | None:
    """通过 ModelGateway 走统一 API 配置中心 + 元规则（task_type → effort 门禁）。

    - 走项目统一网关，不直连外部 HTTP
    - 默认小模型（由 config_id 或 king config 决定；task_type 低 effort 保成本）
    - 每次调用带 timeout；失败仅返回 None，不抛异常
    - 用量自动落 data/model_usage.jsonl（model_gateway 自带）
    """
    if not session_text or len(session_text) < 100:
        return None
    if len(session_text) > max_chars:
        session_text = session_text[:max_chars] + "\n...(truncated)"

    try:
        from scripts.model.model_gateway import ModelGateway  # noqa: PLC0415
    except Exception:
        return None

    gw = ModelGateway()
    prompt = "请基于下面这段会话输出 JSON：\n\n---\n" + session_text

    import threading

    result: dict[str, Any] = {}
    exc: list[BaseException] = []

    def _run() -> None:
        try:
            result["r"] = gw.chat(
                prompt=prompt,
                system_prompt=_LLM_SYSTEM_PROMPT,
                task_type=task_type,
                config_id=config_id,
            )
        except BaseException as e:
            exc.append(e)

    t = threading.Thread(target=_run, daemon=True)
    t.start()
    t.join(timeout_s)
    if t.is_alive():
        return None
    if exc or "r" not in result:
        return None

    r = result["r"]
    if not isinstance(r, dict) or not r.get("ok"):
        return None
    content = r.get("content") or ""
    if not isinstance(content, str) or not content.strip():
        return None
    try:
        return json.loads(_strip_code_fences(content))
    except json.JSONDecodeError:
        m = re.search(r"\{[\s\S]+\}\s*$", content)
        if m:
            try:
                return json.loads(m.group(0))
            except json.JSONDecodeError:
                return None
        return None


def _llm_done_session_ids() -> set[str]:
    """读 nodes.jsonl，找出已经跑过 LLM 的 Session（props.llm_summary 非空）。"""
    done: set[str] = set()
    if not NODES_PATH.exists():
        return done
    try:
        for line in NODES_PATH.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                n = json.loads(line)
            except json.JSONDecodeError:
                continue
            if n.get("kind") == "Session" and (n.get("props") or {}).get("llm_summary"):
                sid = n.get("id") or ""
                if isinstance(sid, str) and sid.startswith("session:"):
                    done.add(sid.split(":", 1)[1])
    except OSError:
        return done
    return done


def run_llm_layer(
    transcripts_root: Path,
    limit: int,
    min_bytes: int,
    *,
    config_id: str | None = None,
    task_type: str = "summarization",
    max_chars: int = 60_000,
    timeout_s: int = 60,
    resume: bool = True,
) -> dict[str, Any]:
    from scripts.agent.transcript_archive import iter_transcript_jsonl  # noqa: PLC0415

    ensure_dirs()
    new_nodes: list[dict] = []
    new_edges: list[dict] = []
    processed = 0
    skipped_small = 0
    skipped_done = 0
    skipped_llm = 0
    done = _llm_done_session_ids() if resume else set()

    for path, uuid, parent in iter_transcript_jsonl(transcripts_root):
        if limit and processed >= limit:
            break
        st = path.stat()
        if st.st_size < min_bytes:
            skipped_small += 1
            continue
        if uuid in done:
            skipped_done += 1
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        ex = _llm_extract(
            text,
            uuid,
            config_id=config_id,
            task_type=task_type,
            max_chars=max_chars,
            timeout_s=timeout_s,
        )
        if not ex:
            skipped_llm += 1
            continue
        sid = f"session:{uuid}"
        src = {"kind": "jsonl", "uuid": uuid, "path": str(path), "line": 0}

        # 更新 Session 节点 props
        merge_nodes_file(
            NODES_PATH,
            [
                {
                    "id": sid,
                    "kind": "Session",
                    "props": {
                        "uuid": uuid,
                        "llm_summary": ex.get("summary"),
                        "intent": ex.get("intent"),
                        "outcome": ex.get("outcome"),
                    },
                    "sources": [src],
                }
            ],
        )

        for c in ex.get("concepts") or []:
            if not isinstance(c, str) or not c.strip():
                continue
            cid = _stable_id("concept", c.strip().lower())
            new_nodes.append(
                {
                    "id": cid,
                    "kind": "Concept",
                    "props": {"label": c.strip()},
                    "sources": [src],
                }
            )
            new_edges.append(
                {
                    "id": f"e:{hashlib.sha256(f'{sid}|CONCEPT|{cid}'.encode()).hexdigest()[:16]}",
                    "src": sid,
                    "dst": cid,
                    "kind": "SESSION_DISCUSSED_CONCEPT",
                    "props": {},
                    "sources": [src],
                }
            )

        for i, b in enumerate(ex.get("bugs") or []):
            if not isinstance(b, dict):
                continue
            bid = _stable_id("bug", str(b.get("id") or b.get("title") or f"{uuid}-b{i}"))
            new_nodes.append({"id": bid, "kind": "Bug", "props": dict(b), "sources": [src]})
            new_edges.append(
                {
                    "id": f"e:{hashlib.sha256(f'{sid}|BUG|{bid}'.encode()).hexdigest()[:16]}",
                    "src": sid,
                    "dst": bid,
                    "kind": "SESSION_DISCUSSED_BUG",
                    "props": {},
                    "sources": [src],
                }
            )

        for i, fx in enumerate(ex.get("fixes") or []):
            if not isinstance(fx, dict):
                continue
            fid = _stable_id("fix", str(fx.get("id") or fx.get("title") or f"{uuid}-f{i}"))
            new_nodes.append({"id": fid, "kind": "Fix", "props": dict(fx), "sources": [src]})
            new_edges.append(
                {
                    "id": f"e:{hashlib.sha256(f'{sid}|FIX|{fid}'.encode()).hexdigest()[:16]}",
                    "src": sid,
                    "dst": fid,
                    "kind": "SESSION_DISCUSSED_FIX",
                    "props": {},
                    "sources": [src],
                }
            )

        for i, d in enumerate(ex.get("decisions") or []):
            if not isinstance(d, dict):
                continue
            did = _stable_id("decision", str(d.get("id") or d.get("title") or f"{uuid}-d{i}"))
            new_nodes.append({"id": did, "kind": "Decision", "props": dict(d), "sources": [src]})
            new_edges.append(
                {
                    "id": f"e:{hashlib.sha256(f'{sid}|DEC|{did}'.encode()).hexdigest()[:16]}",
                    "src": sid,
                    "dst": did,
                    "kind": "SESSION_DISCUSSED_DECISION",
                    "props": {},
                    "sources": [src],
                }
            )

        merge_nodes_file(NODES_PATH, new_nodes)
        append_edges_file(EDGES_PATH, new_edges)
        processed += 1
        new_nodes.clear()
        new_edges.clear()

    build_indexes()
    return {
        "llm_sessions_processed": processed,
        "skipped_small": skipped_small,
        "skipped_already_done": skipped_done,
        "skipped_llm_failed_or_timeout": skipped_llm,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--transcripts-root", type=Path, default=None)
    ap.add_argument("--rules-only", action="store_true")
    ap.add_argument("--llm", action="store_true")
    ap.add_argument("--limit", type=int, default=0, help="0=无限；建议 --llm 时给 20")
    ap.add_argument("--min-bytes-for-llm", type=int, default=20_480, help="小于该字节的会话跳过 LLM（默认 20KB）")
    ap.add_argument(
        "--config-id",
        type=str,
        default=None,
        help="走 API 配置中心的 config_id（小模型 slug，如 sub_brain / qwen3-8b）",
    )
    ap.add_argument(
        "--task-type",
        type=str,
        default="summarization",
        help="THINKING_POLICY 任务类型，默认 summarization（effort=low）",
    )
    ap.add_argument("--max-chars", type=int, default=60_000, help="单次 prompt 最大字符数，超出截断")
    ap.add_argument("--timeout-s", type=int, default=60, help="单次 LLM 调用超时秒数")
    ap.add_argument("--no-resume", action="store_true", help="不跳过已跑过 llm_summary 的 session")
    args = ap.parse_args()
    tr = args.transcripts_root or default_transcripts_root()

    if args.llm:
        r = run_llm_layer(
            tr,
            limit=args.limit or 0,
            min_bytes=args.min_bytes_for_llm,
            config_id=args.config_id,
            task_type=args.task_type,
            max_chars=args.max_chars,
            timeout_s=args.timeout_s,
            resume=not args.no_resume,
        )
        print(json.dumps(r, ensure_ascii=False, indent=2))
        return 0

    r = run_rules_only(tr, limit=args.limit or 0)
    print(json.dumps(r, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
