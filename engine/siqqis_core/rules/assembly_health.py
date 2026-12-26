"""装配健康度留痕 — 把提示词装配链上的每一次降级写成可巡检的事实。

SSOT: docs/platform/SIQQIS_SPECIALIST_PROMPT_ASSEMBLY_SSOT.md §五-3 / §八 I5（断裂点 B6-7）

为什么需要它：装配链此前所有降级（缺身份条目、SKILL 方言不命中、超预算丢弃）
都"静默返回空"，症状与正常同形，巡检读不出，导致 94% 的领域知识蒸发却无人知晓。
本模块只干一件事：**让降级变成有痕迹、可被守卫判红的事实**。

铁律：留痕本身绝不得阻断提示词装配。任何写盘失败只 logger.warning。
"""

from __future__ import annotations

import json
import logging
import os
import sys
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger("siqqis_core.rules.assembly_health")

# 同一 (agent_id, code) 在该时间窗内只落一条，防止每轮装配刷爆日志
_DEDUPE_WINDOW_S = float(os.getenv("SIQQIS_ASSEMBLY_HEALTH_DEDUPE_S", "60"))

_LOCK = threading.Lock()
_LAST_SEEN: Dict[str, float] = {}
_PROC_IDENTITY: Optional[Dict[str, Any]] = None
_LOADED_RECORDED = False
_UNSET = object()
_GIT_HEAD: Any = _UNSET
_GIT_DIRTY: Any = _UNSET


def git_dirty() -> Optional[bool]:
    """仓工作树是否脏（进一次算一次）。None = 查不到。

    为何必须有这一列：`git_head` 只说“最后一次 commit 是谁”，不说“进程加载的是不是这份树”。
    缺了 dirty 标记，“commit 相同”会被当成“代码相同”，而未提交的改动恰恰能改变行为。
    """
    global _GIT_DIRTY
    if _GIT_DIRTY is not _UNSET:
        return _GIT_DIRTY
    out: Optional[bool] = None
    try:
        import subprocess

        root = Path(__file__).resolve().parents[2]
        r = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=str(root), capture_output=True, timeout=8, text=True, encoding="utf-8",
        )
        if r.returncode == 0:
            out = bool(r.stdout.strip())
    except Exception as e:  # noqa: BLE001 - 查不到就 None，不得猜 False
        logger.debug("git_dirty 不可用: %s: %s", type(e).__name__, e)
    _GIT_DIRTY = out
    return out


def git_head() -> Optional[str]:
    """本进程看到的仓 HEAD commit（进一次算一次）。

    诚实约束：拿不到就返回 **None**，不得返 `"unknown"` 字符串冒充——
    否则“不是 git 仓”与“commit 就叫 unknown”会变成同一个值。
    """
    global _GIT_HEAD
    if _GIT_HEAD is not _UNSET:
        return _GIT_HEAD
    sha: Optional[str] = None
    try:
        import subprocess

        root = Path(__file__).resolve().parents[2]
        out = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=str(root), capture_output=True, timeout=5, text=True, encoding="utf-8",
        )
        if out.returncode == 0 and out.stdout.strip():
            sha = out.stdout.strip()
    except Exception as e:  # noqa: BLE001 - 指纹缺失不得影响装配本体
        logger.debug("git_head 不可用: %s: %s", type(e).__name__, e)
    _GIT_HEAD = sha
    return sha


def loaded_once(agent_id: str = "*") -> bool:
    """装载留痕：每进程只记一次（C3-② 修订，SSOT §十）。

    为何需要正向留痕：旧留痕只在真发生降级时写行，导致“装配链健不健康”
    与“产品有没有跑新码”在观测面上同形（健康 = 零行 = 无法区分旧码未上岗与新码无降级）。
    一个进程一生一行，不刷屏。
    """
    global _LOADED_RECORDED
    if _LOADED_RECORDED:
        return False
    role = str(proc_identity().get("role") or "")
    if role not in ("daemon", "serve"):
        # 只让产品角色开口：守卫/pytest/CLI 也会调装配，若都写，产品面每跑一次测试就多一行，
        # 真上岗证据会被噪声淹没（本窗已拆过同类污染）。
        # 关键：此处**不得**置已记录标记 —— 否则同进程后续以产品角色装配时就再无机会留痕。
        return False
    _LOADED_RECORDED = True
    return record(
        agent_id or "unknown",
        "B6-0_assembly_loaded",
        detail="装配链已在本进程完成首次装载（非降级，上岗证据）",
        extra={"git_head": git_head(), "git_dirty": git_dirty()},
        force=True,
    )


def proc_identity() -> Dict[str, Any]:
    """本进程身份（进一次算一次）。上岗契约 C2：无身份则产品证据与探针证据同形。

    旧代码不会写 `role` 字段 → 文件里出现 role 本身就等于新码已在这个进程里跑，
    这是用字段存在性做上岗证据，不靠人记时间、不靠口头保证。

    诚实约束：拿不到进程启动时刻时写 None，不得拿当前时间冒充。
    """
    global _PROC_IDENTITY
    if _PROC_IDENTITY is not None:
        return _PROC_IDENTITY

    argv = " ".join(sys.argv)[:200]
    low = argv.lower()
    if "king_agent_daemon" in low:
        role = "daemon"
    elif "siqqis_core.api" in low:
        role = "serve"
    elif "pytest" in low:
        role = "pytest"
    elif "prompt_assembly_consistency" in low or "governance" in low:
        role = "guard"
    else:
        role = "cli"

    start_iso: Optional[str] = None
    try:
        import psutil  # type: ignore

        ct = psutil.Process(os.getpid()).create_time()
        start_iso = time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(ct))
    except Exception:  # noqa: BLE001 - 无 psutil 时只缺这个字段，不影响留痕本体
        pass

    _PROC_IDENTITY = {"pid": os.getpid(), "role": role, "proc_start_iso": start_iso, "argv": argv}
    return _PROC_IDENTITY


def health_path() -> Path:
    """装配健康度事实文件路径（统一 data 根，禁自拼项目根）。"""
    try:
        from utils.storage_roots import get_data_root

        root = Path(get_data_root())
    except Exception as e:  # pragma: no cover - 降级路径
        logger.warning("get_data_root 不可用，装配健康度回落仓内 data/: %s", e)
        root = Path(__file__).resolve().parents[2] / "data"
    return root / "prompt_assembly" / "assembly_health.jsonl"


def record(
    agent_id: str,
    code: str,
    *,
    detail: str = "",
    metrics: Optional[Dict[str, Any]] = None,
    force: bool = False,
    extra: Optional[Dict[str, Any]] = None,
) -> bool:
    """记录一次装配降级。返回是否真的落盘（被去重吞掉时返回 False）。

    Args:
        agent_id: 专工 ID。
        code: 断裂点码，如 ``B6-1_missing_agent_rules`` / ``B6-2_skill_core_empty``。
        detail: 人可读说明。
        metrics: 数值证据（字符数、保留率等），供守卫/巡检量化判定。
        force: 跳过时间窗去重（守卫自检与正向留痕用）。
        extra: 需平铺进载荷的额外列（如 ``git_head``）；与固定列同名时不覆盖固定列。
    """
    key = f"{agent_id}|{code}"
    now = time.time()
    with _LOCK:
        last = _LAST_SEEN.get(key, 0.0)
        if not force and (now - last) < _DEDUPE_WINDOW_S:
            return False
        _LAST_SEEN[key] = now

    payload: Dict[str, Any] = {
        "ts": time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime()),
        "agent_id": agent_id,
        "code": code,
        "detail": detail,
        **proc_identity(),
    }
    if metrics:
        payload["metrics"] = metrics
    if extra:
        for k, v in extra.items():
            if k not in payload:
                payload[k] = v

    path = health_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        line = json.dumps(payload, ensure_ascii=False)
        with open(path, "a", encoding="utf-8", newline="\n") as f:
            f.write(line + "\n")
    except OSError as e:
        # 留痕失败不能拖垮装配；但必须大声
        logger.warning("装配健康度落盘失败 %s: %s", path, e)
        return False
    return True


def marker(code: str, agent_id: str = "", **fields: Any) -> str:
    """生成要嵌进 system prompt 的降级标记文本（I5：prompt 内可见）。"""
    extra = "".join(f",{k}={v}" for k, v in fields.items() if v is not None)
    return f"[装配降级:{code} agent={agent_id or 'unknown'}{extra}]"


def read_recent(limit: int = 200) -> List[Dict[str, Any]]:
    """倒序读取最近 N 条事实（守卫/巡检用）。文件不存在返回空表。"""
    path = health_path()
    if not path.exists():
        return []
    rows: List[Dict[str, Any]] = []
    try:
        for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
            raw = raw.strip()
            if not raw:
                continue
            try:
                rows.append(json.loads(raw))
            except json.JSONDecodeError:
                logger.warning("装配健康度脏行跳过: %s", raw[:120])
    except OSError as e:
        logger.warning("装配健康度读取失败 %s: %s", path, e)
        return []
    return rows[-limit:][::-1]


def aggregate() -> Dict[str, Any]:
    """按 (agent_id, code) 汇总，供守卫判红。"""
    rows = read_recent(2000)
    buckets: Dict[str, Dict[str, Any]] = {}
    for r in rows:
        key = f"{r.get('agent_id')}|{r.get('code')}"
        b = buckets.setdefault(
            key,
            {"agent_id": r.get("agent_id"), "code": r.get("code"), "count": 0, "last_ts": None, "last_detail": None},
        )
        b["count"] += 1
        b["last_ts"] = r.get("ts")
        b["last_detail"] = r.get("detail")
    return {
        "path": str(health_path()),
        "total_rows": len(rows),
        "codes": sorted({str(r.get("code")) for r in rows}),
        "agents_with_degradation": sorted({str(r.get("agent_id")) for r in rows}),
        "buckets": list(buckets.values()),
    }
