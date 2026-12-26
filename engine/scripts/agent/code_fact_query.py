"""Code Fact Query — ADR-0007.2 M2 Wave 1（只读 DuckDB 查询面）。

- 位置：`scripts/agent/code_fact_query.py`（agent-facing 一等公民）
- 消费：`data/code_facts.duckdb`（ADR-0007.1 M1 产出，只读打开）
- 四条核心查询：
  · `whoami(anchor)`        —— 文件 / qname 自述（symbols / imports / decorators）
  · `impacted_by(qname)`    —— 反向影响面（caller + referrer，三档 match_kind）
  · `my_dependencies(qname)`—— 正向依赖（calls / refs / imports / decorators）
  · `orphan_anchors(...)`   —— 候选"孤岛" symbol（三档匹配全无命中才判孤岛）

**只读契约**（ADR-0007.2 §C）：`duckdb.connect(..., read_only=True)`；非 read 语句
由 duckdb 引擎直接拒（tests 里有 affirmative check）。

**近似契约**（ADR-0007.2 §D）：跨文件 symbol resolve 留 M3 `kg_code_drift.py`；
本工具按 `match_kind ∈ {exact_symbol_id, qname_suffix_guess, name_only_guess}` 三
档对外明示置信度。消费者按 match_kind 过滤（零兜底、零伪精度）。

CLI：
    python scripts/agent/code_fact_query.py whoami <anchor>
    python scripts/agent/code_fact_query.py impacted-by <qname> [--depth 2]
    python scripts/agent/code_fact_query.py my-deps <qname> [--depth 2]
    python scripts/agent/code_fact_query.py orphans [--lang python] [--kind function] [--limit 50]

Python API：
    from scripts.agent.code_fact_query import CodeFactQuery
    with CodeFactQuery() as cfq:
        print(cfq.whoami("scripts/agent/cognitive_map.py"))
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Literal, Optional

BASE = Path(__file__).resolve().parent.parent.parent

# ADR-0007.1 §F（duckdb 必须本地）+ build_all_indexes.py §code_facts 的落盘分布：
#   - code_facts.duckdb          → 本地盘  PROJECT_ROOT/data/            （NAS 随机写太慢）
#   - code_facts_manifest.json   → get_data_root()  （可能位于 NAS，与 cognitive_map 一致）
#   - code_facts.json            → get_data_root()
# 本工具默认路径必须和 extractor 的落盘对齐，否则 CLI 一启动就拿不到 duckdb。
_LOCAL_DATA_DIR = BASE / "data"

try:
    if str(BASE) not in sys.path:
        sys.path.insert(0, str(BASE))
    from utils.env_bootstrap import bootstrap as _bootstrap

    _bootstrap(verbose=False)
    from utils.storage_roots import get_data_root as _gdr

    _NAS_DATA_DIR = _gdr()
except Exception:
    _NAS_DATA_DIR = _LOCAL_DATA_DIR


# ---------------------------------------------------------------------------
# Constants & errors
# ---------------------------------------------------------------------------

DEFAULT_DUCKDB_NAME = "code_facts.duckdb"
DEFAULT_MANIFEST_NAME = "code_facts_manifest.json"
# ADR-0007.2 §A DoD-5：72h 与 cognitive_map 保持一致（ADR-0007.1 §G）
DEFAULT_STALE_HOURS = 72.0
# ADR-0007.2 §B impacted_by / my_dependencies 深度上限（性能保护）
MAX_DEPTH = 3
# ADR-0007.1 §B SCHEMA_VERSION；若本工具假设的版本与 duckdb 里 meta_schema 不一致
# 则拒绝打开（fail-fast，不静默返回错误结果）。
# M2 Wave 2（ADR-0007.2 §E）bump 0.1 → 0.2：@siqqis_core.binds(...) kwargs 规范化
# 另写 kv-serialized decorates 记录，语义变动要求消费者重建 duckdb。
# M3 Wave 1（ADR-0007.3）bump 0.2 → 0.3：跨文件 Python symbol resolve——
# imports 新增 target_symbol_id 列；calls.callee_symbol_id 大量回填为非 NULL。
EXPECTED_SCHEMA_VERSION = "0.17"

# ADR-0007.3 Wave 3：orphan 启发式常量 + basename 规则统一从共享模块导入，
# 与 builder 侧（``scripts/search/builders/code_facts.py``）共享同一份事实口径
# （消除 ADR-0007.2 §I.2 tech debt）。
from scripts.search._orphan_heuristics import (  # noqa: E402
    ORPHAN_ANCHOR_KINDS,
    basename_of,
    is_excluded_basename,
)


class CodeFactsUnavailableError(RuntimeError):
    """`code_facts.duckdb` 缺失或 duckdb 驱动不可用。"""


class CodeFactsStaleError(RuntimeError):
    """manifest.age_hours 超过 stale 阈值；消费者应先重建。"""


class CodeFactsSchemaMismatchError(RuntimeError):
    """duckdb 里的 schema_version 与本工具假设不符。"""


MatchKind = Literal["exact_symbol_id", "qname_suffix_guess", "name_only_guess"]


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _qname_basename(qname: str) -> str:
    """返回 qname 的 basename（最后一个点段）。对空串返回空串。

    ADR-0007.3 Wave 3：保留这个别名只为不打断本文件既有调用点；内部委托给
    共享模块的 ``basename_of``。
    """
    return basename_of(qname)


def _is_filelike_anchor(anchor: str) -> bool:
    """启发式：anchor 看起来像文件路径而非 qname。

    规则（ADR-0007.2 §B.1）：包含 `/` 或以受支持源文件后缀结尾。
    """
    if "/" in anchor or "\\" in anchor:
        return True
    lowered = anchor.lower()
    return lowered.endswith((".py", ".ts", ".tsx", ".js", ".jsx"))


def _normalize_anchor_as_path(anchor: str) -> str:
    """把 `anchor` 标准化成仓内相对路径（POSIX 分隔符）。"""
    return anchor.replace("\\", "/").lstrip("/")


def _parse_builtat(manifest: dict[str, Any]) -> Optional[float]:
    """把 manifest.built_at 解析成 age_hours（UTC），失败返回 None。"""
    built_at = manifest.get("built_at") or ""
    if not built_at:
        return None
    try:
        ts = datetime.fromisoformat(built_at.replace("Z", "+00:00"))
    except (ValueError, TypeError):
        return None
    return (datetime.now(timezone.utc) - ts).total_seconds() / 3600.0


# ---------------------------------------------------------------------------
# @siqqis_core.binds 解析（M2 Wave 2，ADR-0007.2 §E）
# ---------------------------------------------------------------------------

# extractor 写入 decorates 表的 kv-serialized 形如：``siqqis_core.binds[k=v,k2=v2,...]``
# 值内若含 ``, = [ ] \`` 则反斜杠转义（见 extractor 的 _escape_binds_value）。
# 这里做反向解析：对 SQL ``LIKE 'siqqis_core.binds[%]'`` 筛出的行，剥 prefix/suffix
# 后按未转义逗号分片、再按未转义等号分 k/v。

_BINDS_KV_PREFIX = "siqqis_core.binds["
_BINDS_KV_SUFFIX = "]"


def _split_unescaped(s: str, sep: str) -> list[str]:
    """按 ``sep`` 切分 ``s``，仅消费 ``\\<sep>`` 的转义（还原为字面 sep），
    其它转义序列（``\\[`` / ``\\]`` / ``\\\\`` 等）原样保留，供后续 pass 处理。
    """
    parts: list[str] = []
    buf: list[str] = []
    i = 0
    while i < len(s):
        ch = s[i]
        if ch == "\\" and i + 1 < len(s):
            nxt = s[i + 1]
            if nxt == sep:
                buf.append(nxt)
            else:
                buf.append(ch)
                buf.append(nxt)
            i += 2
            continue
        if ch == sep:
            parts.append("".join(buf))
            buf = []
            i += 1
            continue
        buf.append(ch)
        i += 1
    parts.append("".join(buf))
    return parts


def _unescape_residuals(s: str) -> str:
    """剩余的非 sep 转义（``\\[`` / ``\\]`` / ``\\\\``）最终反还原为字面量。"""
    out: list[str] = []
    i = 0
    while i < len(s):
        ch = s[i]
        if ch == "\\" and i + 1 < len(s):
            out.append(s[i + 1])
            i += 2
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def _decode_binds_literal(v: str) -> Any:
    if v == "null":
        return None
    if v == "true":
        return True
    if v == "false":
        return False
    if v.startswith("<var:") and v.endswith(">"):
        return v  # 原样保留 ``<var:foo>``，消费者自行识别
    if v == "<expr>":
        return v
    try:
        if "." in v:
            return float(v)
        return int(v)
    except ValueError:
        return v  # 字符串值（已由 extractor 反转义写入）


def _parse_binds_qname(qname: str) -> Optional[dict[str, Any]]:
    """把 ``siqqis_core.binds[k=v,...]`` 解析成 kv dict；格式错误返回 None。"""
    if not (qname.startswith(_BINDS_KV_PREFIX) and qname.endswith(_BINDS_KV_SUFFIX)):
        return None
    inner = qname[len(_BINDS_KV_PREFIX) : -len(_BINDS_KV_SUFFIX)]
    if not inner:
        return {}
    out: dict[str, Any] = {}
    for item in _split_unescaped(inner, ","):
        kv = _split_unescaped(item, "=")
        if len(kv) != 2:
            continue
        k_raw, v_raw = kv
        key = _unescape_residuals(k_raw)
        decoded = _decode_binds_literal(v_raw)
        if isinstance(decoded, str):
            decoded = _unescape_residuals(decoded)
        out[key] = decoded
    return out


# ---------------------------------------------------------------------------
# Main API
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _FileRow:
    file_id: int
    path: str
    lang: str
    sha: str
    loc: int
    mtime: float


@dataclass(frozen=True)
class _SymbolRow:
    symbol_id: int
    file_id: int
    qname: str
    kind: str
    line_start: int
    line_end: int
    visibility: str


class CodeFactQuery:
    """只读 DuckDB 查询面（ADR-0007.2 §A/§B）。

    典型用法：

        with CodeFactQuery() as cfq:
            info = cfq.whoami("scripts/agent/cognitive_map.py")
    """

    def __init__(
        self,
        duckdb_path: Optional[Path] = None,
        manifest_path: Optional[Path] = None,
        *,
        stale_hours: float = DEFAULT_STALE_HOURS,
        skip_freshness: bool = False,
        skip_schema_check: bool = False,
    ) -> None:
        # 默认路径分布：duckdb 本地盘、manifest 跟 NAS DATA_DIR（与 extractor 落盘对齐）。
        self._duckdb_path = Path(duckdb_path) if duckdb_path else _LOCAL_DATA_DIR / DEFAULT_DUCKDB_NAME
        self._manifest_path = Path(manifest_path) if manifest_path else _NAS_DATA_DIR / DEFAULT_MANIFEST_NAME
        self._stale_hours = float(stale_hours)
        self._conn = None  # type: ignore[assignment]
        self._manifest: dict[str, Any] = {}

        self._require_duckdb_file()
        if not skip_freshness:
            self._require_fresh_manifest()
        self._open_readonly()
        if not skip_schema_check:
            self._require_schema_version(EXPECTED_SCHEMA_VERSION)

    # ------------------------------------------------------------------
    # Context manager
    # ------------------------------------------------------------------

    def __enter__(self) -> "CodeFactQuery":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:  # noqa: D401
        self.close()

    def close(self) -> None:
        if self._conn is not None:
            try:
                self._conn.close()
            finally:
                self._conn = None

    # ------------------------------------------------------------------
    # Lifecycle helpers
    # ------------------------------------------------------------------

    def _require_duckdb_file(self) -> None:
        if not self._duckdb_path.exists():
            raise CodeFactsUnavailableError(
                f"code_facts.duckdb 不存在：{self._duckdb_path}。"
                " 先运行 `python scripts/search/build_all_indexes.py --code-facts-duckdb`。"
            )

    def _require_fresh_manifest(self) -> None:
        if not self._manifest_path.exists():
            raise CodeFactsStaleError(
                f"code_facts_manifest.json 不存在：{self._manifest_path}。"
                " 先运行 `build_all_indexes --code-facts-duckdb` 产出 manifest。"
            )
        try:
            self._manifest = json.loads(self._manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise CodeFactsStaleError(f"manifest 解析失败：{self._manifest_path} ({exc})") from exc
        age = _parse_builtat(self._manifest)
        if age is None:
            return  # 无时间戳的 manifest 视为兼容通过，由 DoD-5 宽松边界（§A）
        if age > self._stale_hours:
            raise CodeFactsStaleError(
                f"code_facts 已陈旧 ({age:.1f}h > {self._stale_hours}h)。"
                " 先运行 `build_all_indexes --code-facts-duckdb` 重建。"
            )

    def _open_readonly(self) -> None:
        try:
            import duckdb  # 惰性 import：纯 import 本模块不要求 duckdb
        except ImportError as exc:
            raise CodeFactsUnavailableError(
                "duckdb 未安装；运行 `pip install -r requirements-code-facts.txt`。"
            ) from exc
        # ADR-0007.2 §C：只读连接；任何 DDL/DML 由 duckdb 引擎直接拒。
        self._conn = duckdb.connect(str(self._duckdb_path), read_only=True)

    def _require_schema_version(self, expected: str) -> None:
        row = self._conn.execute("SELECT value FROM meta_schema WHERE key='schema_version' LIMIT 1").fetchone()
        got = row[0] if row else None
        if got != expected:
            raise CodeFactsSchemaMismatchError(
                f"schema_version 不匹配：duckdb={got!r}, 期望={expected!r}。" " 先重建 code_facts.duckdb。"
            )

    # ------------------------------------------------------------------
    # Low-level lookups
    # ------------------------------------------------------------------

    def _fetch_file_by_path(self, rel_path: str) -> Optional[_FileRow]:
        row = self._conn.execute(
            "SELECT file_id, path, lang, sha, loc, mtime FROM files WHERE path = ? LIMIT 1",
            [rel_path],
        ).fetchone()
        return _FileRow(*row) if row else None

    def _fetch_file_by_id(self, file_id: int) -> Optional[_FileRow]:
        row = self._conn.execute(
            "SELECT file_id, path, lang, sha, loc, mtime FROM files WHERE file_id = ? LIMIT 1",
            [file_id],
        ).fetchone()
        return _FileRow(*row) if row else None

    def _fetch_symbol_by_qname(self, qname: str) -> Optional[_SymbolRow]:
        row = self._conn.execute(
            "SELECT symbol_id, file_id, qname, kind, line_start, line_end, visibility "
            "FROM symbols WHERE qname = ? LIMIT 1",
            [qname],
        ).fetchone()
        return _SymbolRow(*row) if row else None

    def _fetch_symbols_by_file(self, file_id: int) -> list[_SymbolRow]:
        rows = self._conn.execute(
            "SELECT symbol_id, file_id, qname, kind, line_start, line_end, visibility "
            "FROM symbols WHERE file_id = ? ORDER BY line_start",
            [file_id],
        ).fetchall()
        return [_SymbolRow(*r) for r in rows]

    def _children_count(self, symbol_id: int) -> int:
        row = self._conn.execute("SELECT COUNT(*) FROM defines WHERE parent_symbol_id = ?", [symbol_id]).fetchone()
        return int(row[0]) if row else 0

    def _imports_of_file(self, file_id: int) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            "SELECT module_name, imported_name, alias, line FROM imports " "WHERE file_id = ? ORDER BY line",
            [file_id],
        ).fetchall()
        return [{"module": m, "imported": i, "alias": a, "line": int(ln)} for (m, i, a, ln) in rows]

    def _decorators_on_symbol(self, symbol_id: int) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            "SELECT decorator_qname, decorator_line FROM decorates "
            "WHERE target_symbol_id = ? ORDER BY decorator_line",
            [symbol_id],
        ).fetchall()
        return [{"decorator_qname": q, "line": int(ln)} for (q, ln) in rows]

    # ------------------------------------------------------------------
    # Public queries (ADR-0007.2 §B)
    # ------------------------------------------------------------------

    def whoami(self, anchor: str) -> dict[str, Any]:
        """ADR-0007.2 §B.1：文件 / qname 自述。"""
        if not anchor:
            raise ValueError("anchor 不能为空")

        if _is_filelike_anchor(anchor):
            rel = _normalize_anchor_as_path(anchor)
            file_row = self._fetch_file_by_path(rel)
            if file_row is None:
                return {"kind": "unknown", "anchor": anchor}
            symbols = self._fetch_symbols_by_file(file_row.file_id)
            decorated: dict[int, list[dict[str, Any]]] = {}
            for s in symbols:
                decos = self._decorators_on_symbol(s.symbol_id)
                if decos:
                    decorated[s.symbol_id] = decos
            return {
                "kind": "file",
                "anchor": anchor,
                "file": {
                    "path": file_row.path,
                    "lang": file_row.lang,
                    "loc": file_row.loc,
                    "mtime": file_row.mtime,
                    "sha": file_row.sha,
                },
                "symbols": [
                    {
                        "qname": s.qname,
                        "kind": s.kind,
                        "line_start": s.line_start,
                        "line_end": s.line_end,
                        "visibility": s.visibility,
                        "children_count": self._children_count(s.symbol_id),
                    }
                    for s in symbols
                ],
                "imports": self._imports_of_file(file_row.file_id),
                "decorated_by": [
                    {"on_qname": s.qname, **d}
                    for s in symbols
                    for d in decorated.get(s.symbol_id, [])
                    if not d["decorator_qname"].startswith(_BINDS_KV_PREFIX)
                ],
                "bindings": self._bindings_for_symbol_ids([s.symbol_id for s in symbols]),
            }

        sym = self._fetch_symbol_by_qname(anchor)
        if sym is None:
            return {"kind": "unknown", "anchor": anchor}
        file_row = self._fetch_file_by_id(sym.file_id)
        return {
            "kind": "symbol",
            "anchor": anchor,
            "file": (
                {
                    "path": file_row.path,
                    "lang": file_row.lang,
                    "loc": file_row.loc,
                    "mtime": file_row.mtime,
                    "sha": file_row.sha,
                }
                if file_row
                else None
            ),
            "symbols": [
                {
                    "qname": sym.qname,
                    "kind": sym.kind,
                    "line_start": sym.line_start,
                    "line_end": sym.line_end,
                    "visibility": sym.visibility,
                    "children_count": self._children_count(sym.symbol_id),
                }
            ],
            "imports": self._imports_of_file(sym.file_id) if file_row else [],
            "decorated_by": [
                {"on_qname": sym.qname, **d}
                for d in self._decorators_on_symbol(sym.symbol_id)
                if not d["decorator_qname"].startswith(_BINDS_KV_PREFIX)
            ],
            "bindings": self._bindings_for_symbol_ids([sym.symbol_id]),
        }

    # ------------------------------------------------------------------

    def impacted_by(self, qname: str, depth: int = 1) -> dict[str, Any]:
        """ADR-0007.2 §B.2：反向影响面（谁 call/ref 了 qname）。"""
        if not qname:
            raise ValueError("qname 不能为空")
        if depth < 1 or depth > MAX_DEPTH:
            raise ValueError(f"depth 必须在 [1, {MAX_DEPTH}] 区间（收到 {depth}）")

        target = self._fetch_symbol_by_qname(qname)
        target_id = target.symbol_id if target else None

        all_callers: list[dict[str, Any]] = []
        all_referrers: list[dict[str, Any]] = []

        frontier: list[tuple[str, Optional[int], int]] = [(qname, target_id, 0)]
        seen_callers: set[tuple[str, int]] = set()  # (caller_qname, call_line)
        seen_refs: set[tuple[str, int]] = set()

        while frontier:
            cur_qname, cur_sid, dist = frontier.pop(0)
            if dist >= depth:
                continue
            callers = self._collect_callers(cur_qname, cur_sid)
            for c in callers:
                key = (c["caller_qname"], c["call_line"])
                if key in seen_callers:
                    continue
                seen_callers.add(key)
                c["distance"] = dist + 1
                all_callers.append(c)
                if dist + 1 < depth:
                    # 用 caller 的 qname 递推一层；caller 的 symbol_id 已知
                    frontier.append((c["caller_qname"], c["caller_symbol_id"], dist + 1))

            referrers = self._collect_referrers(cur_qname, cur_sid)
            for r in referrers:
                key = (r["ref_owner_qname"], r["ref_line"])
                if key in seen_refs:
                    continue
                seen_refs.add(key)
                r["distance"] = dist + 1
                all_referrers.append(r)

        return {
            "target": qname,
            "target_symbol_id": target_id,
            "depth": depth,
            "callers": all_callers,
            "referrers": all_referrers,
            "caveats": [
                "cross_file_resolve_partial",
                "dynamic_dispatch_not_visible",
            ],
        }

    def _collect_callers(self, qname: str, target_symbol_id: Optional[int]) -> list[dict[str, Any]]:
        """汇集 qname 的 callers，三档 match_kind 合并、去重、按 match_kind 优先级排序。

        三档：
          - exact_symbol_id:   calls.callee_symbol_id = target_symbol_id
          - qname_suffix_guess: calls.callee_qname_guess 在 [qname, '.<basename>' 结尾] 等
          - name_only_guess:   calls.callee_qname_guess = basename
        """
        basename = _qname_basename(qname)
        results: dict[tuple[int, int], dict[str, Any]] = {}  # (caller_sid, call_line) -> row

        def _add(row, match_kind: MatchKind) -> None:
            caller_sid, call_line, caller_qname, caller_file, callee_guess = row
            key = (int(caller_sid), int(call_line))
            if key in results:
                # 已有更高优先级者，不覆盖（exact > suffix > name_only）
                return
            results[key] = {
                "caller_qname": caller_qname,
                "caller_symbol_id": int(caller_sid),
                "caller_file": caller_file,
                "call_line": int(call_line),
                "callee_qname_guess": callee_guess,
                "match_kind": match_kind,
            }

        # 档 1：exact_symbol_id
        if target_symbol_id is not None:
            rows = self._conn.execute(
                "SELECT s.symbol_id, c.call_line, s.qname, f.path, c.callee_qname_guess "
                "FROM calls c "
                "JOIN symbols s ON c.caller_symbol_id = s.symbol_id "
                "JOIN files f ON s.file_id = f.file_id "
                "WHERE c.callee_symbol_id = ?",
                [target_symbol_id],
            ).fetchall()
            for r in rows:
                _add(r, "exact_symbol_id")

        # 档 2：qname_suffix_guess —— callee_qname_guess 完全等于 qname，
        # 或者 LIKE '%.' + basename（带点前缀的后缀匹配）
        if qname:
            rows = self._conn.execute(
                "SELECT s.symbol_id, c.call_line, s.qname, f.path, c.callee_qname_guess "
                "FROM calls c "
                "JOIN symbols s ON c.caller_symbol_id = s.symbol_id "
                "JOIN files f ON s.file_id = f.file_id "
                "WHERE c.callee_qname_guess = ? OR c.callee_qname_guess LIKE ?",
                [qname, f"%.{basename}"],
            ).fetchall()
            for r in rows:
                _add(r, "qname_suffix_guess")

        # 档 3：name_only_guess —— callee_qname_guess 的 basename = target basename
        if basename:
            rows = self._conn.execute(
                "SELECT s.symbol_id, c.call_line, s.qname, f.path, c.callee_qname_guess "
                "FROM calls c "
                "JOIN symbols s ON c.caller_symbol_id = s.symbol_id "
                "JOIN files f ON s.file_id = f.file_id "
                "WHERE c.callee_qname_guess = ?",
                [basename],
            ).fetchall()
            for r in rows:
                _add(r, "name_only_guess")

        # 稳定排序：按 file / line
        return sorted(
            results.values(),
            key=lambda x: (x["caller_file"] or "", x["call_line"], x["caller_qname"]),
        )

    def _collect_referrers(self, qname: str, target_symbol_id: Optional[int]) -> list[dict[str, Any]]:
        """汇集 qname 的 referrers（ref 边反向）。

        两档：
          - exact_symbol_id:  refs.target_symbol_id = target_symbol_id
          - name_only_guess:  refs.ref_name = basename or = qname
        """
        basename = _qname_basename(qname)
        results: dict[tuple[int, int], dict[str, Any]] = {}

        def _add(row, match_kind: MatchKind) -> None:
            owner_sid, ref_line, owner_qname, owner_file, ref_kind, ref_name = row
            key = (int(owner_sid), int(ref_line))
            if key in results:
                return
            results[key] = {
                "ref_owner_qname": owner_qname,
                "ref_owner_symbol_id": int(owner_sid),
                "ref_owner_file": owner_file,
                "ref_line": int(ref_line),
                "ref_kind": ref_kind,
                "ref_name": ref_name,
                "match_kind": match_kind,
            }

        if target_symbol_id is not None:
            rows = self._conn.execute(
                "SELECT s.symbol_id, r.ref_line, s.qname, f.path, r.ref_kind, r.ref_name "
                "FROM refs r "
                "JOIN symbols s ON r.symbol_id = s.symbol_id "
                "JOIN files f ON s.file_id = f.file_id "
                "WHERE r.target_symbol_id = ?",
                [target_symbol_id],
            ).fetchall()
            for r in rows:
                _add(r, "exact_symbol_id")

        name_candidates: list[str] = []
        if qname and qname != basename:
            name_candidates.append(qname)
        if basename:
            name_candidates.append(basename)
        if name_candidates:
            placeholders = ",".join("?" * len(name_candidates))
            rows = self._conn.execute(
                f"SELECT s.symbol_id, r.ref_line, s.qname, f.path, r.ref_kind, r.ref_name "
                f"FROM refs r "
                f"JOIN symbols s ON r.symbol_id = s.symbol_id "
                f"JOIN files f ON s.file_id = f.file_id "
                f"WHERE r.ref_name IN ({placeholders})",
                name_candidates,
            ).fetchall()
            for r in rows:
                _add(r, "name_only_guess")

        return sorted(
            results.values(),
            key=lambda x: (x["ref_owner_file"] or "", x["ref_line"], x["ref_owner_qname"]),
        )

    # ------------------------------------------------------------------

    def my_dependencies(self, qname: str, depth: int = 1) -> dict[str, Any]:
        """ADR-0007.2 §B.3：qname 正向依赖。"""
        if not qname:
            raise ValueError("qname 不能为空")
        if depth < 1 or depth > MAX_DEPTH:
            raise ValueError(f"depth 必须在 [1, {MAX_DEPTH}] 区间（收到 {depth}）")

        target = self._fetch_symbol_by_qname(qname)
        if target is None:
            return {
                "symbol": qname,
                "symbol_id": None,
                "file": None,
                "depth": depth,
                "calls": [],
                "refs": [],
                "imports_of_owner_file": [],
                "decorators_applied_on_self": [],
                "caveats": ["symbol_not_found"],
            }

        file_row = self._fetch_file_by_id(target.file_id)
        all_calls = self._collect_direct_calls(target.symbol_id)
        # depth>=2：对已 resolved 的 callee 再递推一次（只跟 calls，不再拉 refs）
        if depth >= 2:
            extra: list[dict[str, Any]] = []
            seen_ids: set[int] = {c["callee_symbol_id"] for c in all_calls if c.get("callee_symbol_id")}
            for c in list(all_calls):
                callee_sid = c.get("callee_symbol_id")
                if not callee_sid:
                    continue
                nested = self._collect_direct_calls(callee_sid)
                for n in nested:
                    if n.get("callee_symbol_id") in seen_ids:
                        continue
                    n = {**n, "distance": 2, "from": c["callee_qname_guess"]}
                    extra.append(n)
                    if n.get("callee_symbol_id"):
                        seen_ids.add(n["callee_symbol_id"])
            all_calls.extend(extra)

        refs = self._collect_self_refs(target.symbol_id)
        return {
            "symbol": qname,
            "symbol_id": target.symbol_id,
            "file": file_row.path if file_row else None,
            "depth": depth,
            "calls": all_calls,
            "refs": refs,
            "imports_of_owner_file": self._imports_of_file(target.file_id),
            "decorators_applied_on_self": self._decorators_on_symbol(target.symbol_id),
        }

    def _collect_direct_calls(self, caller_symbol_id: int) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            "SELECT callee_qname_guess, callee_symbol_id, call_line, resolved "
            "FROM calls WHERE caller_symbol_id = ? ORDER BY call_line",
            [caller_symbol_id],
        ).fetchall()
        out: list[dict[str, Any]] = []
        for guess, callee_sid, line, resolved in rows:
            out.append(
                {
                    "callee_qname_guess": guess,
                    "callee_symbol_id": int(callee_sid) if callee_sid is not None else None,
                    "call_line": int(line),
                    "resolved": bool(resolved),
                    "distance": 1,
                }
            )
        return out

    def _collect_self_refs(self, owner_symbol_id: int) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            "SELECT ref_name, ref_line, ref_kind, target_symbol_id " "FROM refs WHERE symbol_id = ? ORDER BY ref_line",
            [owner_symbol_id],
        ).fetchall()
        return [
            {
                "ref_name": n,
                "ref_line": int(ln),
                "ref_kind": k,
                "target_symbol_id": int(tsid) if tsid is not None else None,
            }
            for (n, ln, k, tsid) in rows
        ]

    # ------------------------------------------------------------------

    def orphan_anchors(
        self,
        lang: Optional[str] = None,
        kind: Optional[str] = None,
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        """ADR-0007.2 §B.4：候选孤岛。三档匹配全无命中才判。

        返回结构里 `evidence` 字段给消费者解释"为什么判孤岛"。
        """
        if limit <= 0:
            raise ValueError(f"limit 必须为正整数（收到 {limit}）")

        # 第一步：捞全部候选 symbols（应用硬编码排除 + 可选 lang/kind 过滤）。
        # ORPHAN_ANCHOR_KINDS 统一来自 _orphan_heuristics（ADR-0007.3 Wave 3）。
        kinds_sql = ", ".join(f"'{k}'" for k in ORPHAN_ANCHOR_KINDS)
        params: list[Any] = []
        where: list[str] = [f"s.kind IN ({kinds_sql})"]
        if lang:
            where.append("f.lang = ?")
            params.append(lang)
        if kind:
            where.append("s.kind = ?")
            params.append(kind)

        sql = (
            "SELECT s.symbol_id, s.qname, s.kind, s.line_start, s.visibility, "
            "       f.path, f.lang "
            "FROM symbols s JOIN files f ON s.file_id = f.file_id "
            f"WHERE {' AND '.join(where)} ORDER BY f.path, s.line_start"
        )
        rows = self._conn.execute(sql, params).fetchall()

        results: list[dict[str, Any]] = []
        for sid, qname, s_kind, line_start, visibility, path, s_lang in rows:
            basename = _qname_basename(qname)
            # ADR-0007.3 Wave 3：排除集合 + dunder 前缀保护合并成共享模块一次判定
            if is_excluded_basename(basename):
                continue

            # 三档匹配证据计数
            inbound_calls_by_sid = self._conn.execute(
                "SELECT COUNT(*) FROM calls WHERE callee_symbol_id = ?", [sid]
            ).fetchone()[0]
            inbound_calls_by_guess = self._conn.execute(
                "SELECT COUNT(*) FROM calls "
                "WHERE callee_qname_guess = ? OR callee_qname_guess = ? "
                "OR callee_qname_guess LIKE ?",
                [qname, basename, f"%.{basename}"],
            ).fetchone()[0]
            inbound_refs = self._conn.execute(
                "SELECT COUNT(*) FROM refs WHERE ref_name IN (?, ?) OR target_symbol_id = ?",
                [qname, basename, sid],
            ).fetchone()[0]
            inbound_decorates = self._conn.execute(
                "SELECT COUNT(*) FROM decorates WHERE target_symbol_id = ?", [sid]
            ).fetchone()[0]

            if inbound_calls_by_sid or inbound_calls_by_guess or inbound_refs or inbound_decorates:
                continue
            results.append(
                {
                    "qname": qname,
                    "file": path,
                    "lang": s_lang,
                    "kind": s_kind,
                    "line_start": int(line_start),
                    "visibility": visibility,
                    "evidence": {
                        "inbound_calls_by_symbol_id": int(inbound_calls_by_sid),
                        "inbound_calls_by_name_guess": int(inbound_calls_by_guess),
                        "inbound_refs_by_name": int(inbound_refs),
                        "inbound_decorates": int(inbound_decorates),
                    },
                }
            )
            if len(results) >= limit:
                break
        return results

    # ------------------------------------------------------------------
    # bindings（ADR-0007.2 §E Wave 2）
    # ------------------------------------------------------------------

    def bindings(self, anchor: str) -> list[dict[str, Any]]:
        """ADR-0007.2 §E Wave 2：返回 anchor 的 L1 绑定（``@siqqis_core.binds(**kwargs)``）。

        anchor 支持 file path / qname（同 ``whoami``）。返回结构：
            [{"kind": "agent", "value": "hong-yan",
              "symbol_qname": "...", "file": "...", "line": 12}, ...]

        每条 ``@siqqis_core.binds(**kwargs)`` 装饰被拆成**多条**结果记录——每个 kwarg
        一行，消费者可直接按 ``kind`` 分组。未识别的值（``<expr>`` /
        ``<var:name>``）原样保留，由消费者决定如何处理。
        """
        if not anchor:
            raise ValueError("anchor 不能为空")

        if _is_filelike_anchor(anchor):
            rel = _normalize_anchor_as_path(anchor)
            file_row = self._fetch_file_by_path(rel)
            if file_row is None:
                return []
            symbols = self._fetch_symbols_by_file(file_row.file_id)
            return self._bindings_for_symbol_ids([s.symbol_id for s in symbols])

        sym = self._fetch_symbol_by_qname(anchor)
        if sym is None:
            return []
        return self._bindings_for_symbol_ids([sym.symbol_id])

    def _bindings_for_symbol_ids(self, symbol_ids: list[int]) -> list[dict[str, Any]]:
        """批量查 symbol_ids 的 @siqqis_core.binds kv-serialized decorates 并解析。"""
        if not symbol_ids:
            return []
        placeholders = ",".join("?" * len(symbol_ids))
        rows = self._conn.execute(
            f"SELECT decorator_qname, target_symbol_id, decorator_line "
            f"FROM decorates "
            f"WHERE target_symbol_id IN ({placeholders}) "
            f"  AND decorator_qname LIKE 'siqqis_core.binds[%]' "
            f"ORDER BY target_symbol_id, decorator_line",
            symbol_ids,
        ).fetchall()
        if not rows:
            return []
        # 对每条 kv-serialized 记录拆 kwarg 成多条返回项
        out: list[dict[str, Any]] = []
        sym_cache: dict[int, Optional[_SymbolRow]] = {}
        file_cache: dict[int, Optional[_FileRow]] = {}
        for q, sid, line in rows:
            parsed = _parse_binds_qname(q) or {}
            sym = sym_cache.get(sid)
            if sym is None and sid not in sym_cache:
                sym = self._fetch_symbol_by_id(sid)
                sym_cache[sid] = sym
            file_row = None
            if sym is not None:
                file_row = file_cache.get(sym.file_id)
                if file_row is None and sym.file_id not in file_cache:
                    file_row = self._fetch_file_by_id(sym.file_id)
                    file_cache[sym.file_id] = file_row
            for k, v in parsed.items():
                out.append(
                    {
                        "kind": k,
                        "value": v,
                        "symbol_qname": sym.qname if sym else None,
                        "symbol_id": int(sid),
                        "file": file_row.path if file_row else None,
                        "line": int(line),
                    }
                )
        return out

    def _fetch_symbol_by_id(self, symbol_id: int) -> Optional[_SymbolRow]:
        row = self._conn.execute(
            "SELECT symbol_id, file_id, qname, kind, line_start, line_end, visibility "
            "FROM symbols WHERE symbol_id = ? LIMIT 1",
            [symbol_id],
        ).fetchone()
        return _SymbolRow(*row) if row else None


# ---------------------------------------------------------------------------
# CLI (ADR-0007.2 §F)
# ---------------------------------------------------------------------------


def _build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="code_fact_query",
        description="Code Fact Query CLI (ADR-0007.2 M2 Wave 1)",
    )
    parser.add_argument(
        "--duckdb", type=Path, default=None, help="code_facts.duckdb 路径（默认 data/code_facts.duckdb）"
    )
    parser.add_argument("--manifest", type=Path, default=None, help="code_facts_manifest.json 路径")
    parser.add_argument("--stale-hours", type=float, default=DEFAULT_STALE_HOURS)
    parser.add_argument("--skip-freshness", action="store_true", help="绕过 manifest 新鲜度检查（debug only）")
    parser.add_argument("--skip-schema-check", action="store_true", help="绕过 schema_version 校验（debug only）")
    parser.add_argument("--pretty", action="store_true", help="人读 JSON（indent=2）")

    sub = parser.add_subparsers(dest="command", required=True)

    p_who = sub.add_parser("whoami", help="文件 / qname 自述")
    p_who.add_argument("anchor", type=str)

    p_imp = sub.add_parser("impacted-by", help="反向影响面")
    p_imp.add_argument("qname", type=str)
    p_imp.add_argument("--depth", type=int, default=1)

    p_dep = sub.add_parser("my-deps", help="正向依赖")
    p_dep.add_argument("qname", type=str)
    p_dep.add_argument("--depth", type=int, default=1)

    p_orph = sub.add_parser("orphans", help="候选孤岛 symbol")
    p_orph.add_argument(
        "--lang",
        type=str,
        default=None,
        help="python / typescript / javascript；短写 py/ts/js 自动归一",
    )
    p_orph.add_argument("--kind", type=str, default=None)
    p_orph.add_argument("--limit", type=int, default=200)

    p_bind = sub.add_parser("bindings", help="L1 @siqqis_core.binds(...) 绑定（ADR-0007.2 §E Wave 2）")
    p_bind.add_argument("anchor", type=str)

    return parser


def _run_command(args: argparse.Namespace) -> Any:
    with CodeFactQuery(
        duckdb_path=args.duckdb,
        manifest_path=args.manifest,
        stale_hours=args.stale_hours,
        skip_freshness=args.skip_freshness,
        skip_schema_check=args.skip_schema_check,
    ) as cfq:
        if args.command == "whoami":
            return cfq.whoami(args.anchor)
        if args.command == "impacted-by":
            return cfq.impacted_by(args.qname, depth=args.depth)
        if args.command == "my-deps":
            return cfq.my_dependencies(args.qname, depth=args.depth)
        if args.command == "orphans":
            lang = args.lang
            if lang:
                lang = {"py": "python", "ts": "typescript", "js": "javascript"}.get(lang.lower(), lang)
            return cfq.orphan_anchors(lang=lang, kind=args.kind, limit=args.limit)
        if args.command == "bindings":
            return cfq.bindings(args.anchor)
        raise ValueError(f"未知子命令：{args.command}")


def main(argv: Optional[Iterable[str]] = None) -> int:
    parser = _build_arg_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    try:
        payload = _run_command(args)
    except CodeFactsUnavailableError as exc:
        print(f"[code_fact_query] 不可用: {exc}", file=sys.stderr)
        return 2
    except CodeFactsStaleError as exc:
        print(f"[code_fact_query] 陈旧: {exc}", file=sys.stderr)
        return 2
    except CodeFactsSchemaMismatchError as exc:
        print(f"[code_fact_query] schema 不匹配: {exc}", file=sys.stderr)
        return 2
    except ValueError as exc:
        print(f"[code_fact_query] 入参错误: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130

    indent = 2 if args.pretty else None
    print(json.dumps(payload, ensure_ascii=False, indent=indent, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
