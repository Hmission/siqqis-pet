"""
SIQQIS_CORE 健康探针框架 v3.0

10 种探针类型，用于技能树 T2（健康度）评分。
"""

from __future__ import annotations

import json
import logging
import time
from pathlib import Path

logger = logging.getLogger(__name__)
BASE_DIR = Path(__file__).resolve().parent.parent.parent


def probe_file_exists(target: str, **_) -> bool:
    """T1 级探针：文件是否存在。"""
    return (BASE_DIR / target).exists()


def probe_file_fresh(target: str, threshold_hours: float = 24, **_) -> bool:
    """文件是否在 threshold_hours 内有更新。"""
    p = BASE_DIR / target
    if not p.exists():
        return False
    age_hours = (time.time() - p.stat().st_mtime) / 3600
    return age_hours < threshold_hours


def probe_file_nonempty(target: str, **_) -> bool:
    """文件是否非空。"""
    p = BASE_DIR / target
    return p.exists() and p.stat().st_size > 0


def probe_function_exists(target: str = "", file: str = "", **_) -> bool | None:
    """函数存在探针；缺定位文件或目标名时返回 UNKNOWN。"""
    if not file or not target:
        return None
    p = BASE_DIR / file
    if not p.exists():
        return None
    try:
        import ast as _ast

        tree = _ast.parse(p.read_text(encoding="utf-8-sig", errors="replace"))
    except (OSError, SyntaxError):
        return False
    for node in _ast.walk(tree):
        if isinstance(node, (_ast.FunctionDef, _ast.AsyncFunctionDef)) and node.name == target:
            return True
        if isinstance(node, _ast.Assign):
            for tgt in node.targets:
                if isinstance(tgt, _ast.Name) and tgt.id == target:
                    return True
    return False


def probe_sql_query(query: str, threshold: str = ">0", **_) -> bool:
    """SQL 查询结果是否满足阈值条件。需 PostgreSQL 后端。"""
    try:
        from utils.env_bootstrap import bootstrap

        bootstrap(verbose=False)
        from database.bridges.common import _get_conn, _is_db

        if not _is_db():
            return False
        conn = _get_conn()
        cur = conn.execute(query)
        result = cur.fetchone()
        conn.close()
        if result is None:
            return False
        value = result[0] if isinstance(result, (tuple, list)) else next(iter(result.values()), result)
        if threshold.startswith(">"):
            return value > int(threshold[1:])
        if threshold.startswith("<"):
            return value < int(threshold[1:])
        if threshold.startswith("="):
            return value == int(threshold[1:])
        return value > 0
    except Exception as e:
        logger.debug("SQL 探针失败: %s", e)
        return False


def probe_json_field(target: str, field: str, value: str | None = None, **_) -> bool | None:
    """JSON 文件中指定字段的证据三态（Task 6）。

    True  = 字段可读且为真：未给 ``value`` 时按 JSON 语义为 true（非布尔值=存在即真），
            给了 ``value`` 时与期望值相符。
    False = 字段可读但结论为否：显式 false，或与 ``value`` 不符。
    None  = 缺证据（UNKNOWN）：文件缺失/不可读、JSON 损坏、字段缺失、显式 null、
            或路径上的容器形状不符（不是 object）。

    ``value`` 只做期望值比对；布尔按 JSON 语义（``"true"``/``"false"``）比对，
    布尔字段配其他期望值一律视为不匹配（False），不得误报健康。
    缺证据永远返回 None，绝不推断为「已开启」——不引入默认 true 或 fallback。
    """
    path = BASE_DIR / target
    try:
        text = path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError):
        return None
    try:
        data = json.loads(text)
    except (ValueError, TypeError):
        return None
    for key in field.split("."):
        if not isinstance(data, dict) or key not in data:
            return None
        data = data[key]
    if data is None:
        return None
    if value is not None:
        if isinstance(data, bool):
            expected = str(value).strip().lower()
            if expected not in ("true", "false"):
                return False
            return data == (expected == "true")
        return str(data) == value
    if isinstance(data, bool):
        return data
    return True


def probe_glob_count(pattern: str, threshold: str = ">0", **_) -> bool:
    """glob 匹配文件数是否满足阈值。"""
    count = len(list(BASE_DIR.glob(pattern)))
    if threshold.startswith(">"):
        return count > int(threshold[1:])
    if threshold.startswith("<"):
        return count < int(threshold[1:])
    return count > 0


def probe_process_check(process_name: str, **_) -> bool:
    """检查指定进程是否在运行。"""
    try:
        import psutil

        for proc in psutil.process_iter(["name", "cmdline"]):
            info = proc.info or {}
            name = info.get("name", "")
            cmdline = " ".join(info.get("cmdline") or [])
            if process_name in name or process_name in cmdline:
                return True
        return False
    except Exception:
        return False


# ── ADR-0389 · 宿主沙箱健康探针（Codex Windows setup refresh）─────────────────


def probe_file_absent(target: str, **_):
    """文件「不存在即健康」（与 probe_file_exists 互补）。

    ADR-0389：用于「错误标记文件」类判据——宿主写入该类文件表示异常，
    其不存在即视为正常。target 支持 `~` 展开与绝对路径。
    """
    import os as _os

    p = Path(_os.path.expanduser(target))
    return not p.exists()


def probe_codex_sandbox_health(codex_home: str = "~/.codex", recency_seconds: int = 600, **_):
    """Codex(Windows) 沙箱 helper 健康判据（ADR-0389 · 权威 = Codex 日志库）。

    背景/证据见 docs/platform/POSTMORTEM_CODEX_SANDBOX_HELPER_SETUP_REFRESH_20260919.md。
    判据（**实证修正**：setup_error.json 不可靠——故障发生时该标记文件常缺失）：
      近 `recency_seconds` 秒内，Codex 日志库 `logs_2.sqlite` 的 `logs` 表存在
      `level=ERROR` 且 body 含 "setup refresh had errors" 的记录 → 判定降级(False)。
    非 Codex 宿主（home 不存在）→ 不适用，视为健康(True)，不误伤他宿主；
    home 存在但无日志库 / 读库失败 → 缺证据，返回 UNKNOWN(None)，不冒充健康。
    """
    import os as _os
    import sqlite3 as _sq
    import time as _t

    home = _os.environ.get("CODEX_HOME") or _os.path.expanduser(codex_home)
    if not Path(home).is_dir():
        return True  # 非 Codex 宿主：不适用
    db = Path(home) / "logs_2.sqlite"
    if not db.exists():
        return None
    try:
        con = _sq.connect(f"file:{db.as_posix()}?mode=ro", uri=True, timeout=2.0)
        try:
            row = con.execute(
                "select count(*) from logs where level='ERROR' "
                "and feedback_log_body like '%setup refresh had errors%' and ts > ?",
                (int(_t.time()) - int(recency_seconds),),
            ).fetchone()
        finally:
            con.close()
        return (row[0] if row else 0) == 0
    except Exception:
        return None


PROBE_REGISTRY = {
    "file_exists": probe_file_exists,
    "file_absent": probe_file_absent,
    "file_fresh": probe_file_fresh,
    "file_nonempty": probe_file_nonempty,
    "function_exists": probe_function_exists,
    "sql_query": probe_sql_query,
    "json_field": probe_json_field,
    "glob_count": probe_glob_count,
    "process_check": probe_process_check,
    "codex_sandbox_health": probe_codex_sandbox_health,
}



def run_probe(probe_def: dict) -> bool | None:
    """执行健康检查；True/False 为判定，None 为 UNKNOWN。"""
    method = probe_def.get("method", "file_exists")
    probe_fn = PROBE_REGISTRY.get(method)
    if not probe_fn:
        logger.warning("未知探针类型: %s", method)
        return None
    try:
        kwargs = {k: v for k, v in probe_def.items() if k != "method"}
        return probe_fn(**kwargs)
    except Exception as e:
        logger.debug("探针执行失败 [%s]: %s", method, e)
        return None
