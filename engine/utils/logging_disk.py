"""
运行时日志落盘策略：消费 config/log_rotation.json（SSOT），与 governance log_health 互补。

修改前置条件: 调整轮转语义或配置字段前阅读 config/log_rotation.json 与 scripts/governance/rotate_logs.py。
修改约束: 长驻进程禁止对高流量日志使用无上限的 logging.FileHandler；容量数字只来自 SSOT 或本模块默认值。
"""

from __future__ import annotations

import json
import logging
import threading
from datetime import date, datetime, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any, Dict, Optional, TextIO

# ---------------------------------------------------------------------------
# 配置加载
# ---------------------------------------------------------------------------

_DEFAULT_ROTATION: Dict[str, Any] = {
    "max_size_mb": 10,
    "max_files": 5,
    "compress_after_days": 3,
    "targets": ["logs/*.log", "logs/*.jsonl"],
}


def project_root_from_here() -> Path:
    return Path(__file__).resolve().parent.parent


def load_log_rotation_config(project_root: Optional[Path] = None) -> Dict[str, Any]:
    root = project_root or project_root_from_here()
    path = root / "config" / "log_rotation.json"
    if not path.is_file():
        return dict(_DEFAULT_ROTATION)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return dict(_DEFAULT_ROTATION)
        out = dict(_DEFAULT_ROTATION)
        out.update(data)
        return out
    except Exception:
        return dict(_DEFAULT_ROTATION)


def max_bytes_and_backup_count(cfg: Optional[Dict[str, Any]] = None) -> tuple[int, int]:
    c = cfg or load_log_rotation_config()
    mb = float(c.get("max_size_mb", 10))
    max_bytes = max(1, int(mb * 1024 * 1024))
    backup = int(c.get("max_files", 5))
    backup_count = max(1, backup)
    return max_bytes, backup_count


# ---------------------------------------------------------------------------
# 按日基名 + 同日内按大小轮转（server_YYYY-MM-DD.jsonl / .1 / .2 …）
# ---------------------------------------------------------------------------


class DailySizeRotatingJsonlHandler(logging.Handler):
    """写入 logs/{prefix}_{UTC日期}.jsonl，单文件超限时轮转为同 stem 的 .1、.2 …。"""

    def __init__(
        self,
        logs_dir: Path,
        basename_prefix: str,
        max_bytes: int,
        backup_count: int,
        formatter: Optional[logging.Formatter] = None,
        *,
        utc_dates: bool = False,
    ) -> None:
        super().__init__()
        self.logs_dir = Path(logs_dir)
        self.basename_prefix = basename_prefix
        self.max_bytes = max_bytes
        self.backup_count = backup_count
        self.utc_dates = utc_dates
        self._lock = threading.Lock()
        self._stream: Optional[TextIO] = None
        self._current_date: str = ""
        self._current_path: Optional[Path] = None
        if formatter is not None:
            self.setFormatter(formatter)

    def _today_str(self) -> str:
        if self.utc_dates:
            return datetime.now(timezone.utc).date().isoformat()
        return date.today().isoformat()

    def _base_path_for_date(self, day: str) -> Path:
        return self.logs_dir / f"{self.basename_prefix}_{day}.jsonl"

    def _close_stream(self) -> None:
        if self._stream is not None:
            try:
                self._stream.close()
            except OSError:
                pass
            self._stream = None
        self._current_path = None

    def _open_base(self, path: Path) -> None:
        self.logs_dir.mkdir(parents=True, exist_ok=True)
        self._close_stream()
        self._stream = open(path, "a", encoding="utf-8")  # noqa: SIM115
        self._current_path = path

    def _ensure_stream_for_today(self) -> None:
        day = self._today_str()
        if day != self._current_date:
            self._current_date = day
            self._close_stream()
        path = self._base_path_for_date(day)
        if self._stream is None or self._current_path != path:
            self._open_base(path)

    def _rollover_same_day(self) -> None:
        """对齐 logging.handlers.RotatingFileHandler 的编号语义：base → base.1，原 .i → .i+1。"""
        if self._current_path is None:
            return
        base = self._current_path
        self._close_stream()
        if not base.exists():
            return
        highest = base.with_name(base.name + f".{self.backup_count}")
        if highest.exists():
            try:
                highest.unlink()
            except OSError:
                pass
        for i in range(self.backup_count - 1, 0, -1):
            src = base.with_name(base.name + f".{i}")
            dst = base.with_name(base.name + f".{i + 1}")
            if not src.exists():
                continue
            try:
                if dst.exists():
                    dst.unlink()
                src.replace(dst)
            except OSError:
                pass
        dst1 = base.with_name(base.name + ".1")
        try:
            if dst1.exists():
                dst1.unlink()
            base.replace(dst1)
        except OSError:
            pass

    def emit(self, record: logging.LogRecord) -> None:
        try:
            msg = self.format(record)
            line = msg + "\n"
            data = line.encode("utf-8", errors="replace")
            with self._lock:
                self._ensure_stream_for_today()
                assert self._stream is not None and self._current_path is not None
                if self._current_path.exists():
                    if self._current_path.stat().st_size + len(data) > self.max_bytes:
                        self._rollover_same_day()
                        self._ensure_stream_for_today()
                        assert self._stream is not None
                self._stream.write(line)
                self._stream.flush()
        except Exception:
            self.handleError(record)

    def close(self) -> None:
        with self._lock:
            self._close_stream()
        super().close()


def setup_server_jsonl_logging(
    root_logger: logging.Logger,
    logs_dir: Path,
    formatter: logging.Formatter,
    *,
    basename_prefix: str = "server",
    project_root: Optional[Path] = None,
) -> DailySizeRotatingJsonlHandler:
    """为 review server 等挂载按 SSOT 轮转的 JSONL 文件 handler。"""
    cfg = load_log_rotation_config(project_root)
    max_bytes, backup_count = max_bytes_and_backup_count(cfg)
    handler = DailySizeRotatingJsonlHandler(
        logs_dir,
        basename_prefix,
        max_bytes,
        backup_count,
        formatter,
    )
    handler.setLevel(logging.INFO)
    root_logger.addHandler(handler)
    return handler


def create_rotating_file_handler(
    log_path: Path,
    *,
    encoding: str = "utf-8",
    formatter: Optional[logging.Formatter] = None,
    project_root: Optional[Path] = None,
) -> RotatingFileHandler:
    """单文件 RotatingFileHandler（如 daemon.log），参数来自 log_rotation.json。"""
    cfg = load_log_rotation_config(project_root)
    max_bytes, backup_count = max_bytes_and_backup_count(cfg)
    path = Path(log_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    h = RotatingFileHandler(
        str(path),
        maxBytes=max_bytes,
        backupCount=backup_count,
        encoding=encoding,
        delay=False,
    )
    if formatter is not None:
        h.setFormatter(formatter)
    return h
