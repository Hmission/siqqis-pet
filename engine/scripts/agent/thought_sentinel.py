#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""思考特征哨兵 thought_sentinel v1.1（2026-09-28 立 · 痛觉神经 v2 · 大王蓝图完整链）。

蓝图链：思考文本 →【本件】程序抓特征 →【本件 v1.1】副脑判级 →（pain_probe 融合）→ 写潜意识提醒。

v1.1 升级（2026-09-28）：
  + C 类源：母仓 agent-transcripts 近窗扫描（不再只读 Qoder cache）
  + 副脑判级：pain_score ≥ 12 的源取文本摘录 → sub_brain（ModelGateway）判
    real_pain / false_positive / uncertain（解决词表假阳性：讨论"痛"≠在痛）
    → pain_final = raw × (假阳×0.3 | 真痛×1.3 | 未判×1.0)；降级=unavailable 不阻塞

数据源（三类）：
  A. Qoder 项目对话缓存（全项目 48h 活跃）：她们的"说话"
  B. 多仓活动信号：各仓关键文件 mtime：她们的"脉搏"
  C. 母仓 agent-transcripts：我自己的历史窗口

用法：
  python scripts/agent/thought_sentinel.py            # 扫描+判级+写状态
  python scripts/agent/thought_sentinel.py --check    # 只读（不判级不写盘）
  python scripts/agent/thought_sentinel.py --no-adj   # 跳过副脑判级（零成本模式）
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BASE_DIR))
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:  # noqa: BLE001
    pass

QODER_PROJECTS = Path.home() / ".qoder-cn" / "cache" / "projects"
try:
    from utils.storage_roots import get_king_evolution_root as _get_ker

    OUT_FILE = _get_ker() / "thought_sentinel_state.json"
except Exception:  # noqa: BLE001
    OUT_FILE = BASE_DIR / "data" / "king_evolution" / "thought_sentinel_state.json"

# 路径单源分工（ADR-0297 §2.5 第3条：子仓清单维护经 config 变更流程，不硬编码散落）：
#   本仓自身路径 → 自相对根 BASE_DIR（不硬编码盘符，换盘/克隆即自适应）
#   外仓路径     → config/repo_registry.json 按 repo_id 派生（utils.repo_identity 单点）
# 宿主项目目录名 → repo_id 的别名是宿主侧知识，注册表里没有，故只保留别名表。
MOTHER_ROOT = str(BASE_DIR)

# 宿主项目名 → repo_id 的映射单点在 utils.repo_identity.host_project_tokens()，
# 本件不再自持别名表（两处各抄一份就是第二份真源）。

# 未登记遗留脉搏点：<外部仓> 不在 repo_registry（在册 siqqis-siqqis_core = F:/siqqisSIQQIS_CORE，
# 两者路径不同）。不猜归属、不静默丢弃，显式单列待定性。
UNREGISTERED_PULSE_POINTS = [r"<外部仓>\logs"]


def _foreign_roots() -> tuple[dict, str]:
    """外仓仓根派生。注册表不可用 → 返回空表 + 病因，不退回硬编码（那等于第二份真源）。"""
    try:
        from utils.repo_identity import load_registry_with_status, registry_paths

        reg, err = load_registry_with_status()
        if err:
            return {}, err
        return {k: str(v).replace("/", "\\") for k, v in registry_paths(reg).items() if v}, ""
    except Exception as e:  # noqa: BLE001
        return {}, f"{type(e).__name__}: {e}"


_FOREIGN_ROOTS, REGISTRY_ERROR = _foreign_roots()


def _host_tokens() -> dict:
    try:
        from utils.repo_identity import host_project_tokens

        return host_project_tokens()
    except Exception:  # noqa: BLE001
        return {}


REPO_MAP = {
    tok: (MOTHER_ROOT if rid == "siqqis_core-mother" else _FOREIGN_ROOTS[rid])
    for tok, rid in _host_tokens().items()
    if rid == "siqqis_core-mother" or rid in _FOREIGN_ROOTS
}
REPO_MAP_MISSING = sorted({
    rid for rid in _host_tokens().values()
    if rid != "siqqis_core-mother" and rid not in _FOREIGN_ROOTS
})

# (repo_id, 仓内相对路径)；siqqis_core-mother 用自相对根，其余 registry 派生
_PULSE_SPECS = [
    ("siqqis_core-mother", "agent-transcripts"),
    ("siqqis_core-mother", r"data\thinking_breadcrumbs.jsonl"),
    ("siqqis_core-mother", "logs"),
    ("onetake-mvp", r"data\thinking_breadcrumbs.jsonl"),
    ("onetake-mvp", r"data\pid_registry.json"),
    ("onetake-mvp", "logs"),
    ("bugshangxue", "data"),
]


def _pulse_root(rid: str) -> str | None:
    return MOTHER_ROOT if rid == "siqqis_core-mother" else _FOREIGN_ROOTS.get(rid)


PULSE_POINTS = [
    str(Path(_pulse_root(rid)) / rel) for rid, rel in _PULSE_SPECS if _pulse_root(rid)
]
PULSE_UNRESOLVED = [f"{rid}:{rel}" for rid, rel in _PULSE_SPECS if not _pulse_root(rid)]
PULSE_POINTS += UNREGISTERED_PULSE_POINTS

NEGATIVE_LEXICON = [
    "心态崩了", "崩溃", "绝望", "好烦", "烦死", "气死", "完蛋", "顶不住",
    "扛不住", "累死", "要炸", "炸了", "糟糕", "难受", "郁闷", "麻了", "寄了",
]
_SYM_RE = re.compile(r"[^\w\s\u4e00-\u9fff]{8,}")
_NEG_RE = re.compile("|".join(re.escape(w) for w in NEGATIVE_LEXICON))

ADJ_THRESHOLD = 12      # 判级触发阈值（pain_score 原始分）
ADJ_MAX_SOURCES = 3     # 单次最多判级源数（控成本）
ADJ_TIMEOUT_S = 45

_ADJ_SYSTEM = (
    "你是 SIQQIS_CORE 的副脑·思维特征判级员。输入=一段会话文本摘录+程序抓到的特征计数。"
    "任务=判断这是【真实的情绪失控/崩溃信号(real_pain)】，还是【假阳性(false_positive："
    "正常讨论情绪话题/转述技术内容/正常符号排版/列举词表)】，或【不确定(uncertain)】。"
    "只输出 JSON：{\"verdict\":\"real_pain|false_positive|uncertain\",\"level\":0.0, \"reason\":\"一句话\"}"
)


def _map_repo(name: str) -> str:
    # 精确 token 匹配（单点 utils.repo_identity），不用 startswith 前缀近似
    try:
        from utils.repo_identity import repo_id_for_host_project

        rid = repo_id_for_host_project(name)
    except Exception:  # noqa: BLE001
        return "(registry_unavailable)"
    if rid == "siqqis_core-mother":
        return MOTHER_ROOT
    if rid and rid in _FOREIGN_ROOTS:
        return _FOREIGN_ROOTS[rid]
    # 三种病不得压成同一形状：注册表读不到 / 登记了但仓根派生不出 / 名字没登记过
    if REGISTRY_ERROR:
        return "(registry_unavailable)"
    if rid:
        return "(root_unresolved)"
    return "(unmapped)"


def _extract_texts(line: str) -> str:
    try:
        rec = json.loads(line)
    except json.JSONDecodeError:
        return ""
    msg = rec.get("message") if isinstance(rec, dict) else None
    if isinstance(msg, dict):
        content = msg.get("content")
        if isinstance(content, list):
            parts = []
            for block in content:
                if isinstance(block, dict) and isinstance(block.get("text"), str):
                    parts.append(block["text"])
            return "\n".join(parts)
        if isinstance(content, str):
            return content
    return ""


def _excerpts(text: str, limit: int = 1600) -> str:
    """抓命中处上下文（符号段/负面词），最多两段。"""
    spots: list[int] = []
    m = _SYM_RE.search(text)
    if m:
        spots.append(m.start())
    m2 = _NEG_RE.search(text)
    if m2:
        spots.append(m2.start())
    chunks = []
    for i in spots[:2]:
        chunks.append(text[max(0, i - 200): i + 500])
    return ("\n...\n".join(chunks))[:limit]


def _scan_text(text: str, want_excerpt: bool = False) -> dict:
    hits = {"symbol_segments": 0, "repeats": 0, "long_msgs": 0, "negatives": 0}
    out: dict = {"hits": hits, "excerpt": ""}
    if not text:
        return out
    hits["symbol_segments"] = len(_SYM_RE.findall(text))
    hits["negatives"] = len(_NEG_RE.findall(text))
    if len(text) > 15000:
        hits["long_msgs"] = 1
    grams: Counter = Counter()
    step = 6
    for i in range(0, max(0, len(text) - 12), step):
        grams[text[i:i + 12]] += 1
    hits["repeats"] = sum(1 for _, c in grams.most_common(5) if c >= 3)
    if want_excerpt and (hits["symbol_segments"] or hits["negatives"]):
        out["excerpt"] = _excerpts(text)
    return out


def _pain_score(hits: dict) -> int:
    return (hits["symbol_segments"] * 2 + hits["repeats"] * 3
            + hits["negatives"] * 3 + hits["long_msgs"] * 2)


def _activity_sources(hours: int = 48) -> list[dict]:
    out: list[dict] = []
    cutoff = datetime.now().timestamp() - hours * 3600

    def _add(project: str, repo: str, task: str, f: Path) -> None:
        try:
            mtime = f.stat().st_mtime
        except OSError:
            return
        if mtime < cutoff:
            return
        try:
            lines = f.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            return
        tail = lines[-30:]
        text = "\n".join(_extract_texts(ln) for ln in tail)
        scanned = _scan_text(text, want_excerpt=True)
        score = _pain_score(scanned["hits"])
        out.append({
            "project": project,
            "repo": repo,
            "task": task,
            "last_activity": datetime.fromtimestamp(mtime, timezone.utc).isoformat().replace("+00:00", "Z"),
            "lines_scanned": len(tail),
            "hits": scanned["hits"],
            "pain_score": score,
            "excerpt": scanned["excerpt"],
        })

    # A. Qoder 项目对话缓存
    if QODER_PROJECTS.exists():
        for proj in QODER_PROJECTS.iterdir():
            hist = proj / "conversation-history"
            if not hist.is_dir():
                continue
            for task_dir in hist.iterdir():
                if not task_dir.is_dir():
                    continue
                for f in task_dir.glob("*.jsonl"):
                    _add(proj.name, _map_repo(proj.name), f.stem, f)

    # C. 母仓 agent-transcripts
    tr = BASE_DIR / "agent-transcripts"
    if tr.is_dir():
        for task_dir in tr.iterdir():
            if not task_dir.is_dir():
                continue
            for f in task_dir.glob("*.jsonl"):
                _add("SIQQIS_CORE-transcripts", MOTHER_ROOT, task_dir.name, f)

    out.sort(key=lambda x: x["last_activity"], reverse=True)
    return out


def _pulse_sources() -> list[dict]:
    out: list[dict] = []
    now = datetime.now().timestamp()
    for p in PULSE_POINTS:
        path = Path(p)
        if not path.exists():
            continue
        try:
            mtime = path.stat().st_mtime
        except OSError:
            continue
        age_min = round((now - mtime) / 60.0, 1)
        out.append({
            "path": p,
            "age_min": age_min,
            "hot": age_min < 15,
            "ts": datetime.fromtimestamp(mtime, timezone.utc).isoformat().replace("+00:00", "Z"),
        })
    return out


def _adjudicate(sources: list[dict]) -> int:
    """副脑判级：高分的 top N 源。返回判级成功数。任何失败→unavailable 降级。"""
    # v1.1 修正：候选按 pain_score 降序取 top N（原按时间序截断会漏掉高分源）
    cands = sorted(
        [s for s in sources if s.get("pain_score", 0) >= ADJ_THRESHOLD],
        key=lambda s: s.get("pain_score", 0),
        reverse=True,
    )[:ADJ_MAX_SOURCES]
    if not cands:
        return 0
    try:
        from scripts.model.model_gateway import ModelGateway  # noqa: PLC0415
        from config.sub_brain import SUB_BRAIN_CONFIG_ID  # noqa: PLC0415
    except Exception:  # noqa: BLE001
        for c in cands:
            c["adjudication"] = {"verdict": "unavailable", "reason": "import_failed"}
        return 0

    import threading

    done = 0
    for c in cands:
        prompt = (
            f"特征计数: {json.dumps(c['hits'], ensure_ascii=False)}\n"
            f"来源: {c['project']}/{c['task']}\n"
            f"文本摘录:\n{c.get('excerpt') or '(无摘录)'}"
        )
        box: dict = {}
        err: list = []

        def _run() -> None:
            try:
                gw = ModelGateway()
                box["r"] = gw.chat(
                    prompt=prompt,
                    system_prompt=_ADJ_SYSTEM,
                    task_type="subconscious_pack_draft",
                    config_id=SUB_BRAIN_CONFIG_ID,
                )
            except BaseException as e:  # noqa: BLE001
                err.append(e)

        t = threading.Thread(target=_run, daemon=True)
        t.start()
        t.join(ADJ_TIMEOUT_S)
        if t.is_alive() or err or not box.get("r"):
            c["adjudication"] = {"verdict": "unavailable", "reason": "timeout_or_error"}
            continue
        r = box["r"]
        if not isinstance(r, dict) or not r.get("ok"):
            c["adjudication"] = {"verdict": "unavailable", "reason": str((r or {}).get("error", "not_ok"))[:120]}
            continue
        content = str(r.get("content") or "")
        m = re.search(r"\{[\s\S]+\}", content)
        verdict, level, reason = "uncertain", 0.5, ""
        if m:
            try:
                parsed = json.loads(m.group(0))
                verdict = str(parsed.get("verdict") or "uncertain")
                level = float(parsed.get("level") or 0.5)
                reason = str(parsed.get("reason") or "")[:160]
            except (json.JSONDecodeError, ValueError, TypeError):
                pass
        c["adjudication"] = {"verdict": verdict, "level": round(level, 3), "reason": reason,
                             "model": str(r.get("model") or "")}
        done += 1
    return done


def _pain_final(source: dict) -> float:
    raw = float(source.get("pain_score") or 0)
    verdict = str((source.get("adjudication") or {}).get("verdict") or "")
    if verdict == "false_positive":
        return round(raw * 0.3, 2)
    if verdict == "real_pain":
        return round(raw * 1.3, 2)
    return raw


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--no-adj", action="store_true", help="跳过副脑判级（零成本）")
    ap.add_argument("--hours", type=int, default=48)
    args = ap.parse_args(argv)

    sources = _activity_sources(args.hours)
    pulses = _pulse_sources()

    adj_done = 0
    if not args.check and not args.no_adj:
        adj_done = _adjudicate(sources)

    for s in sources:
        s["pain_final"] = _pain_final(s)

    by_proj: dict[str, dict] = {}
    for s in sources:
        agg = by_proj.setdefault(s["project"], {"repo": s["repo"], "tasks": 0, "pain": 0.0, "last": s["last_activity"]})
        agg["tasks"] += 1
        agg["pain"] = max(agg["pain"], float(s.get("pain_final") or 0))
        agg["last"] = max(agg["last"], s["last_activity"])

    self_sources = [s for s in sources if s.get("repo") == r"<母仓>"]

    def _self_eff(s: dict) -> float:
        """未判级/不可用的源保守折半（防 raw 高分直通急痛处方）。"""
        f = float(s.get("pain_final") or 0)
        verdict = str((s.get("adjudication") or {}).get("verdict") or "")
        if not verdict or verdict == "unavailable":
            return f * 0.5
        return f

    self_pain = max([_self_eff(s) for s in self_sources], default=0.0)

    hot_pulses = [p for p in pulses if p["hot"]]
    state = {
        "_type": "thought_sentinel_state",
        "version": "sentinel.v1.1",
        "ts": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "window_hours": args.hours,
        "adjudicated": adj_done,
        "projects": by_proj,
        "sources": sources[:40],
        "pulses": pulses,
        "self_siqqis_core": {
            "thought_pain_final_max": round(self_pain, 2),
            "sources": len(self_sources),
        },
        "summary": {
            "active_projects": len(by_proj),
            "active_repos": sorted({v["repo"] for v in by_proj.values()}),
            "hot_pulse_count": len(hot_pulses),
        },
    }

    print(f"[sentinel] v1.1 | 活跃项目 {len(by_proj)} · 仓: {', '.join(state['summary']['active_repos'])} | 判级 {adj_done} 源")
    for name, agg in sorted(by_proj.items(), key=lambda kv: kv[1]["last"], reverse=True):
        print(f"  - {name} [{agg['repo']}] tasks={agg['tasks']} pain={agg['pain']} last={agg['last'][:16]}")
    for s in sources:
        adj = s.get("adjudication")
        if adj:
            print(f"  [判级] {s['project']}/{s['task']} raw={s['pain_score']} final={s['pain_final']} -> {adj.get('verdict')} ({adj.get('reason', '')[:60]})")
    print(f"[sentinel] 自仓思考痛 max={state['self_siqqis_core']['thought_pain_final_max']} | 脉搏热 {len(hot_pulses)}/{len(pulses)}")

    if not args.check:
        OUT_FILE.parent.mkdir(parents=True, exist_ok=True)
        OUT_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"[sentinel] state -> {OUT_FILE}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))