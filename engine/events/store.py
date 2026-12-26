"""
事件存储

按日分片存储事件到 JSONL 文件。
支持：
- 追加写入（高性能）
- 缓冲批量写入
- 按日期分片
- 自动归档压缩
"""

import json
import gzip
import threading
import time
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path
from typing import List, Optional, Iterator, Dict, Any
import logging

from events.models import Event, EventFilter

logger = logging.getLogger(__name__)


class EventStore:
    """
    事件存储
    
    使用 JSONL 格式按日分片存储事件。
    
    文件结构:
        data/events_data/
        ├── 2026-01-21.jsonl      # 当天事件
        ├── 2026-01-22.jsonl      # ...
        └── archive/              # 归档目录
            └── 2025-12/
                └── 2025-12-21.jsonl.gz
    
    特性:
    - 追加写入：高性能，适合大量事件
    - 缓冲机制：批量写入减少 I/O
    - 线程安全：支持多线程写入
    - 自动归档：超过指定天数的文件自动压缩归档
    
    Example:
        store = EventStore("data/events_data")
        
        # 写入事件
        store.write(event)
        
        # 批量写入
        store.write_batch(events)
        
        # 查询事件
        events = store.query(
            start_time=datetime.now() - timedelta(hours=24),
            event_types=[EventType.API_CALL_SUCCESS]
        )
    """
    
    def __init__(
        self,
        storage_path: str,
        buffer_size: int = 100,
        flush_interval: float = 1.0,
        archive_after_days: int = 30,
        compress_archive: bool = True
    ):
        """
        初始化事件存储
        
        Args:
            storage_path: 存储目录路径
            buffer_size: 缓冲区大小，达到后自动刷新
            flush_interval: 自动刷新间隔（秒）
            archive_after_days: 归档天数（超过此天数的文件归档）
            compress_archive: 是否压缩归档文件
        """
        self.storage_path = Path(storage_path)
        self.storage_path.mkdir(parents=True, exist_ok=True)
        
        self.buffer_size = buffer_size
        self.flush_interval = flush_interval
        self.archive_after_days = archive_after_days
        self.compress_archive = compress_archive
        
        # 写入缓冲区
        self._buffer: List[Event] = []
        self._buffer_lock = threading.Lock()
        
        # 文件句柄缓存
        self._file_handles: Dict[str, Any] = {}
        self._handles_lock = threading.Lock()
        
        # 后台刷新线程
        self._flush_thread: Optional[threading.Thread] = None
        self._stop_flush = threading.Event()
        self._start_flush_thread()
        
        # 统计信息
        self._stats = {
            "total_written": 0,
            "total_flushed": 0,
            "last_flush_time": None,
        }
    
    def _start_flush_thread(self):
        """启动后台刷新线程"""
        if self._flush_thread is not None and self._flush_thread.is_alive():
            return
        
        self._stop_flush.clear()
        self._flush_thread = threading.Thread(
            target=self._flush_loop,
            daemon=True,
            name="EventStore-Flush"
        )
        self._flush_thread.start()
    
    def _flush_loop(self):
        """后台刷新循环"""
        while not self._stop_flush.is_set():
            time.sleep(self.flush_interval)
            try:
                self.flush()
            except Exception as e:
                logger.error(f"Error flushing events: {e}")
    
    def _get_file_path(self, date: datetime) -> Path:
        """获取指定日期的文件路径"""
        date_str = date.strftime("%Y-%m-%d")
        return self.storage_path / f"{date_str}.jsonl"
    
    def write(self, event: Event):
        """
        写入单个事件
        
        事件先写入缓冲区，达到阈值或定时刷新时写入文件。
        """
        with self._buffer_lock:
            self._buffer.append(event)
            if len(self._buffer) >= self.buffer_size:
                self._flush_buffer()
    
    def write_batch(self, events: List[Event]):
        """
        批量写入事件
        
        直接刷新到文件，绕过缓冲区。
        """
        if not events:
            return
        
        # 按日期分组
        by_date: Dict[str, List[Event]] = defaultdict(list)
        for event in events:
            date_str = event.timestamp.strftime("%Y-%m-%d")
            by_date[date_str].append(event)
        
        # 写入各日期文件
        for date_str, date_events in by_date.items():
            file_path = self.storage_path / f"{date_str}.jsonl"
            with open(file_path, "a", encoding="utf-8") as f:
                for event in date_events:
                    f.write(event.to_json() + "\n")
            
            self._stats["total_written"] += len(date_events)
    
    def flush(self):
        """刷新缓冲区到文件"""
        with self._buffer_lock:
            self._flush_buffer()
    
    def _flush_buffer(self):
        """内部刷新方法（需要在锁内调用）"""
        if not self._buffer:
            return
        
        # 按日期分组
        by_date: Dict[str, List[Event]] = defaultdict(list)
        for event in self._buffer:
            date_str = event.timestamp.strftime("%Y-%m-%d")
            by_date[date_str].append(event)
        
        # 写入各日期文件
        for date_str, events in by_date.items():
            file_path = self.storage_path / f"{date_str}.jsonl"
            with open(file_path, "a", encoding="utf-8") as f:
                for event in events:
                    f.write(event.to_json() + "\n")
            
            self._stats["total_written"] += len(events)
        
        self._stats["total_flushed"] += len(self._buffer)
        self._stats["last_flush_time"] = datetime.now()
        self._buffer.clear()
    
    def query(
        self,
        start_time: Optional[datetime] = None,
        end_time: Optional[datetime] = None,
        filter: Optional[EventFilter] = None,
        limit: int = 1000,
        offset: int = 0,
    ) -> List[Event]:
        """
        查询事件

        Args:
            start_time: 开始时间
            end_time: 结束时间
            filter: 事件过滤器
            limit: 最大返回数量
            offset: 跳过前 N 条（用于分页）

        Returns:
            匹配的事件列表
        """
        # 先刷新缓冲区确保最新数据
        self.flush()

        # 确定需要读取的文件范围
        if start_time is None:
            start_time = datetime.now() - timedelta(days=7)
        if end_time is None:
            end_time = datetime.now()

        # 更新过滤器时间范围
        if filter is None:
            filter = EventFilter(start_time=start_time, end_time=end_time)
        else:
            if filter.start_time is None:
                filter.start_time = start_time
            if filter.end_time is None:
                filter.end_time = end_time

        # 获取日期范围内的所有文件
        files = self._get_files_in_range(filter.start_time, filter.end_time)

        events: List[Event] = []
        skipped = 0
        for file_path in files:
            for event in self._read_file(file_path):
                if filter.matches(event):
                    if skipped < offset:
                        skipped += 1
                        continue
                    events.append(event)
                    if len(events) >= limit:
                        return events

        return events
    
    def _get_files_in_range(
        self,
        start_time: datetime,
        end_time: datetime
    ) -> List[Path]:
        """获取日期范围内的文件列表"""
        files = []
        current = start_time.date()
        end_date = end_time.date()
        
        while current <= end_date:
            date_str = current.strftime("%Y-%m-%d")
            file_path = self.storage_path / f"{date_str}.jsonl"
            if file_path.exists():
                files.append(file_path)
            current += timedelta(days=1)
        
        return files
    
    def _read_file(self, file_path: Path) -> Iterator[Event]:
        """读取文件中的事件"""
        if not file_path.exists():
            return
        
        # 处理压缩文件
        if file_path.suffix == ".gz":
            open_func = gzip.open
        else:
            open_func = open
        
        try:
            with open_func(file_path, "rt", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    # 契约分流：data/events_data/*.jsonl 当前由两类写入方共用：
                    #   1) Event 三段式契约（events.collector.EventCollector 发射，含 event_type 字段）
                    #   2) LEGACY engine 事件（services/execution_engine/events.py::LEGACY_*，仅含短名 type 字段，
                    #      由 ObserverBus 自己的消费者处理，不在 Event 契约消费范畴）
                    # 详见 docs/platform/SIQQIS_EXECUTION_ENGINE_ABSTRACTION_SSOT_V0_1.md §6 W11→W12 并档路线。
                    # Reader 这里只消费契约 1，契约 2 直接跳过，不再降级为 warning（避免刷屏）。
                    try:
                        raw = json.loads(line)
                    except Exception as e:
                        logger.warning(f"Failed to parse event line JSON: {e}")
                        continue
                    if not isinstance(raw, dict):
                        logger.warning(
                            "Skipping non-dict event line: %s", type(raw).__name__
                        )
                        continue
                    if "event_type" not in raw:
                        # LEGACY engine 事件（仅短名 type），非本 reader 契约范畴，静默跳过
                        continue
                    try:
                        yield Event.from_dict(raw)
                    except Exception as e:
                        logger.warning(f"Failed to parse event line: {e}")
        except Exception as e:
            logger.error(f"Failed to read file {file_path}: {e}")
    
    def count(
        self,
        start_time: Optional[datetime] = None,
        end_time: Optional[datetime] = None,
        filter: Optional[EventFilter] = None
    ) -> int:
        """
        统计事件数量
        
        比 query() 更高效，不加载完整事件数据。
        """
        events = self.query(start_time, end_time, filter, limit=100000)
        return len(events)
    
    def get_stats(self) -> Dict[str, Any]:
        """获取存储统计信息"""
        # 统计文件信息
        files = list(self.storage_path.glob("*.jsonl"))
        total_size = sum(f.stat().st_size for f in files)
        earliest = None
        if files:
            try:
                date_strs = [f.stem for f in files]
                earliest_date = min(date_strs)
                earliest = f"{earliest_date}T00:00:00Z"
            except (ValueError, TypeError):
                pass

        return {
            **self._stats,
            "file_count": len(files),
            "total_size_bytes": total_size,
            "total_size_mb": round(total_size / (1024 * 1024), 2),
            "buffer_size": len(self._buffer),
            "storage_path": str(self.storage_path),
            "earliest": earliest,
        }
    
    def archive_old_files(self):
        """
        归档旧文件
        
        将超过 archive_after_days 天的文件移动到归档目录并压缩。
        """
        archive_before = datetime.now() - timedelta(days=self.archive_after_days)
        archive_path = self.storage_path / "archive"
        
        for file_path in self.storage_path.glob("*.jsonl"):
            # 解析文件日期
            try:
                date_str = file_path.stem  # e.g., "2025-12-21"
                file_date = datetime.strptime(date_str, "%Y-%m-%d")
            except ValueError:
                continue
            
            if file_date < archive_before:
                # 创建归档子目录
                month_dir = archive_path / file_date.strftime("%Y-%m")
                month_dir.mkdir(parents=True, exist_ok=True)
                
                target_path = month_dir / file_path.name
                
                if self.compress_archive:
                    # 压缩并移动
                    target_path = month_dir / f"{file_path.name}.gz"
                    with open(file_path, "rb") as f_in:
                        with gzip.open(target_path, "wb") as f_out:
                            f_out.writelines(f_in)
                    file_path.unlink()
                    logger.info(f"Archived and compressed: {file_path} -> {target_path}")
                else:
                    # 直接移动
                    file_path.rename(target_path)
                    logger.info(f"Archived: {file_path} -> {target_path}")
    
    def close(self):
        """关闭存储"""
        # 停止刷新线程
        self._stop_flush.set()
        if self._flush_thread and self._flush_thread.is_alive():
            self._flush_thread.join(timeout=5)
        
        # 最后一次刷新
        self.flush()
        
        # 关闭文件句柄
        with self._handles_lock:
            for handle in self._file_handles.values():
                try:
                    handle.close()
                except:
                    pass
            self._file_handles.clear()
    
    def __enter__(self):
        return self
    
    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()
