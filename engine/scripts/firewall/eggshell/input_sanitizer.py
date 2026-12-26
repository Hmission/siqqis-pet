"""
Eggshell Form 1 — Input Sanitizer (式一 · 输入清洗)

对抗: SQL注入、XSS、命令注入、路径遍历
策略: shadow mode（只记录不阻断）→ v0.3 enforce mode（阻断+记录）

规则来源: config/firewall/eggshell.yaml forms.input_sanitizer
阻断日志: data/firewall/attack_log.jsonl (event_type=eggshell_blocked)

修改前置条件:
- 新增攻击模式必须同步更新 eggshell.yaml 的 pattern 列表
- 白名单路径变更须经大王确认（避免误放行高危路径）
"""

from __future__ import annotations

import json
import logging
import os
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, List, Optional

logger = logging.getLogger(__name__)


# ── 攻击类型枚举 ──────────────────────────────────────────────
class AttackCategory:
    SQL_INJECTION = "sqli"
    XSS = "xss"
    COMMAND_INJECTION = "cmdi"
    PATH_TRAVERSAL = "path_traversal"


# ── 命中结果 ──────────────────────────────────────────────────
@dataclass
class SanitizerHit:
    category: str
    pattern: str
    value_snippet: str  # 截断到 80 字符
    path: str
    client_ip: str


# ── 配置加载 ──────────────────────────────────────────────────
def _repository_root() -> Path:
    return Path(__file__).resolve().parents[3]


def _load_eggshell_config(repo_root: Path | None = None) -> dict:
    config_path = (repo_root or _repository_root()) / "config" / "firewall" / "eggshell.yaml"
    import yaml

    with open(config_path, "r", encoding="utf-8") as f:
        cfg = yaml.safe_load(f)
    if not isinstance(cfg, dict):
        raise ValueError("eggshell.yaml must contain a mapping")
    return cfg


def _load_sanitizer_config(repo_root: Path | None = None) -> dict:
    cfg = _load_eggshell_config(repo_root)
    return cfg["forms"]["input_sanitizer"]


def _load_global_config(repo_root: Path | None = None) -> dict:
    cfg = _load_eggshell_config(repo_root)
    return cfg["global"]


def _is_eggshell_enabled(global_cfg: dict) -> bool:
    """检查全局开关节省检查开销"""
    master_off_env = global_cfg["master_off_env"]
    master_off_val = global_cfg["master_off_value"]
    return os.environ.get(master_off_env, "").strip().lower() != master_off_val.lower()


# ── 模式判断 ──────────────────────────────────────────────────
def _is_shadow_mode(cfg: dict) -> bool:
    mode = cfg["mode"]
    if mode not in {"shadow", "enforce"}:
        raise ValueError(f"invalid input_sanitizer mode: {mode}")
    return mode == "shadow"


# ── 输入清洗核心 ──────────────────────────────────────────────
class InputSanitizer:
    """式一 · 输入清洗引擎。

    对请求的各层输入（query params / path params / body）做多模式匹配。
    shadow mode 下只记录不阻断，enforce mode 下阻断+记录。
    """

    def __init__(
        self,
        config: dict | None = None,
        *,
        global_config: dict | None = None,
        repo_root: Path | None = None,
        event_sink: Callable[[dict], None] | None = None,
    ):
        root = repo_root or _repository_root()
        loaded = _load_eggshell_config(root) if config is None or global_config is None else {}
        self._cfg = config if config is not None else loaded["forms"]["input_sanitizer"]
        self._global_cfg = global_config if global_config is not None else loaded["global"]
        self._enabled = self._cfg["enabled"]
        self._shadow = _is_shadow_mode(self._cfg)
        self._whitelist_paths: List[str] = self._cfg["whitelist_paths"]
        self._block_sqli = self._cfg["block_sqli"]
        self._block_xss = self._cfg["block_xss"]
        self._block_cmdi = self._cfg["block_cmdi"]
        self._block_path_traversal = self._cfg["block_path_traversal"]
        self._event_sink = event_sink
        self._log_path = root / "data" / "firewall" / "attack_log.jsonl"

        # 编译规则
        self._sqli_patterns = [re.compile(p) for p in self._cfg["sql_injection_patterns"]]
        self._xss_patterns = [re.compile(p) for p in self._cfg["xss_patterns"]]
        self._cmdi_patterns = [re.compile(p) for p in self._cfg["cmdi_patterns"]]
        self._path_traversal_patterns = [re.compile(p) for p in self._cfg["path_traversal_patterns"]]

        self._hits: List[SanitizerHit] = []

    @property
    def enabled(self) -> bool:
        return self._enabled and _is_eggshell_enabled(self._global_cfg)

    @property
    def is_shadow(self) -> bool:
        return self._shadow

    @property
    def hits(self) -> List[SanitizerHit]:
        return list(self._hits)

    # ── 路径白名单检查 ────────────────────────────────────────
    def _is_whitelisted(self, path: str) -> bool:
        for prefix in self._whitelist_paths:
            if path.startswith(prefix):
                return True
        return False

    # ── 值扫描 ────────────────────────────────────────────────
    def _scan_value(
        self,
        value: str,
        path: str,
        client_ip: str,
    ) -> Optional[SanitizerHit]:
        """对单个字符串值跑全部规则，返回第一个命中"""
        if not value:
            return None

        # SQL 注入
        if self._block_sqli:
            for pat in self._sqli_patterns:
                if pat.search(value):
                    snippet = value[:80] + ("..." if len(value) > 80 else "")
                    return SanitizerHit(
                        category=AttackCategory.SQL_INJECTION,
                        pattern=pat.pattern,
                        value_snippet=snippet,
                        path=path,
                        client_ip=client_ip,
                    )

        # XSS
        if self._block_xss:
            for pat in self._xss_patterns:
                if pat.search(value):
                    snippet = value[:80] + ("..." if len(value) > 80 else "")
                    return SanitizerHit(
                        category=AttackCategory.XSS,
                        pattern=pat.pattern,
                        value_snippet=snippet,
                        path=path,
                        client_ip=client_ip,
                    )

        # 命令注入
        if self._block_cmdi:
            for pat in self._cmdi_patterns:
                if pat.search(value):
                    snippet = value[:80] + ("..." if len(value) > 80 else "")
                    return SanitizerHit(
                        category=AttackCategory.COMMAND_INJECTION,
                        pattern=pat.pattern,
                        value_snippet=snippet,
                        path=path,
                        client_ip=client_ip,
                    )

        # 路径遍历
        if self._block_path_traversal:
            for pat in self._path_traversal_patterns:
                if pat.search(value):
                    snippet = value[:80] + ("..." if len(value) > 80 else "")
                    return SanitizerHit(
                        category=AttackCategory.PATH_TRAVERSAL,
                        pattern=pat.pattern,
                        value_snippet=snippet,
                        path=path,
                        client_ip=client_ip,
                    )

        return None

    # ── 对 query params 扫描 ─────────────────────────────────
    def _scan_query_params(
        self,
        query_string: str,
        path: str,
        client_ip: str,
    ) -> List[SanitizerHit]:
        hits: List[SanitizerHit] = []
        if not query_string:
            return hits

        # 对整个 query_string 扫描
        hit = self._scan_value(query_string, path, client_ip)
        if hit:
            hits.append(hit)

        # 对每个 param value 单独扫描
        from urllib.parse import parse_qs

        try:
            params = parse_qs(query_string)
            for key, values in params.items():
                for v in values:
                    hit = self._scan_value(v, path, client_ip)
                    if hit:
                        hits.append(hit)
        except Exception:
            pass

        return hits

    # ── 对 body 扫描 ─────────────────────────────────────────
    def _scan_body(
        self,
        body_str: str,
        path: str,
        client_ip: str,
    ) -> List[SanitizerHit]:
        hits: List[SanitizerHit] = []
        if not body_str:
            return hits

        # 整段扫描
        hit = self._scan_value(body_str, path, client_ip)
        if hit:
            hits.append(hit)

        # JSON body: 对每个 value 深入扫描
        try:
            import json as _json

            obj = _json.loads(body_str)
            hits.extend(self._scan_json_values(obj, path, client_ip))
        except Exception:
            pass

        return hits

    def _scan_json_values(
        self,
        obj,
        path: str,
        client_ip: str,
        depth: int = 0,
    ) -> List[SanitizerHit]:
        hits: List[SanitizerHit] = []
        if depth > 20:
            return hits
        if isinstance(obj, dict):
            for k, v in obj.items():
                # Scan keys too (keys can contain attacks)
                hit = self._scan_value(str(k), path, client_ip)
                if hit:
                    hits.append(hit)
                hits.extend(self._scan_json_values(v, path, client_ip, depth + 1))
        elif isinstance(obj, list):
            for item in obj:
                hits.extend(self._scan_json_values(item, path, client_ip, depth + 1))
        elif isinstance(obj, str):
            hit = self._scan_value(obj, path, client_ip)
            if hit:
                hits.append(hit)
        return hits

    # ── 主入口 ────────────────────────────────────────────────
    def scan_request(
        self,
        path: str,
        query_string: str,
        body_str: str,
        client_ip: str,
    ) -> List[SanitizerHit]:
        """主入口：扫描一个请求的全部输入。

        Returns:
            命中列表（空列表 = 干净）
        """
        if not self.enabled:
            return []

        if self._is_whitelisted(path):
            return []

        hits: List[SanitizerHit] = []

        # 扫描 query params
        hits.extend(self._scan_query_params(query_string, path, client_ip))

        # 扫描 body
        if body_str:
            hits.extend(self._scan_body(body_str, path, client_ip))

        if hits:
            self._hits.extend(hits)
            self._log_hits(hits)

        return hits

    # ── 日志写入 ──────────────────────────────────────────────
    def _log_hits(self, hits: List[SanitizerHit]) -> None:
        """写入 attack_log.jsonl（eggshell_blocked 事件）"""
        ts = time.time()
        for hit in hits:
            entry = {
                "event_type": "eggshell_blocked",
                "category": hit.category,
                "pattern": hit.pattern,
                "value_snippet": hit.value_snippet,
                "path": hit.path,
                "client_ip": hit.client_ip,
                "timestamp": ts,
                "form": "input_sanitizer",
                "mode": "shadow" if self._shadow else "enforce",
            }
            if self._event_sink is not None:
                self._event_sink(entry)
                continue
            try:
                self._log_path.parent.mkdir(parents=True, exist_ok=True)
                with open(self._log_path, "a", encoding="utf-8") as f:
                    f.write(json.dumps(entry, ensure_ascii=False) + "\n")
            except Exception as e:
                logger.error("Failed to write eggshell_blocked to attack_log: %s", e)


# ── 全局单例 ──────────────────────────────────────────────────
_sanitizer: Optional[InputSanitizer] = None


def get_input_sanitizer() -> InputSanitizer:
    global _sanitizer
    if _sanitizer is None:
        _sanitizer = InputSanitizer()
    return _sanitizer
