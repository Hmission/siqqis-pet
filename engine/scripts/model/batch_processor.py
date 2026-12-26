"""
SIQQIS_CORE 异步批处理框架 — 副脑/QwenNext 小脑批量任务执行引擎

支持：
- 异步并发控制（semaphore）
- 进度追踪与实时报告
- 错误重试（指数退避）
- 断点续传（进度持久化）
- 模型选择（sub_brain / qwennext / parallel_qwennext）
- 结构化结果输出

用法：
  python scripts/model/batch_processor.py --task summarize --domain docs --model sub_brain
  python scripts/model/batch_processor.py --task audit --domain code --model qwennext --max-concurrent 10
  python scripts/model/batch_processor.py --task classify --input data/doc_index.json --model sub_brain
  python scripts/model/batch_processor.py --status  # 查看当前/历史批处理状态
"""

import argparse
import asyncio
import json
import logging
import os
import sys
import time
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

BASE_DIR = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(BASE_DIR))

logger = logging.getLogger(__name__)

__siqqis_core_manifest__ = {
    "dimension": "dual_brain",
    "capabilities": [
        {
            "id": "batch_processor",
            "type": "class",
            "tier": "auxiliary",
            "health_probe": {"method": "file_exists", "target": "scripts/model/batch_processor.py"},
            "upstream": ["services/local_llm_client.py"],
            "downstream": [],
        }
    ],
}

PROGRESS_FILE = BASE_DIR / "data" / "batch_progress.json"
RESULT_DIR = BASE_DIR / "data" / "batch_results"

MAX_RETRIES = 3
RETRY_BASE_DELAY = 2.0


@dataclass
class BatchItem:
    id: str
    input_data: Any
    status: str = "pending"  # pending | processing | success | failed | skipped
    result: Any = None
    error: str = ""
    retries: int = 0
    duration_ms: float = 0


@dataclass
class BatchJob:
    job_id: str
    task_type: str
    model: str
    total: int
    completed: int = 0
    failed: int = 0
    skipped: int = 0
    started_at: str = ""
    finished_at: str = ""
    status: str = "running"  # running | completed | failed | cancelled
    items: List[Dict] = field(default_factory=list)


class BatchProcessor:
    """异步批处理引擎，支持副脑/32B模型调用。"""

    def __init__(
        self,
        model: str = "sub_brain",
        max_concurrent: int = 5,
        timeout_per_item: int = 60,
        retry_count: int = MAX_RETRIES,
    ):
        self.model = model
        self.max_concurrent = max_concurrent
        self.timeout = timeout_per_item
        self.retry_count = retry_count
        self._semaphore: Optional[asyncio.Semaphore] = None
        self._progress: Dict[str, Any] = {}

    async def _call_model(self, prompt: str, system_prompt: str = "") -> str:
        """调用指定模型，返回文本结果。"""
        if self.model in ("235b", "sub_brain"):
            from services.local_llm_client import call_sub_brain

            result = await call_sub_brain(
                prompt=prompt,
                system_prompt=system_prompt,
                max_tokens=2048,
                temperature=0.2,
                timeout=self.timeout,
            )
            if result.ok:
                return result.content
            raise RuntimeError(f"副脑 call failed: {result.content}")

        elif self.model == "qwennext":
            from services.local_llm_client import call_vllm_general

            result = await call_vllm_general(
                prompt=prompt,
                system_prompt=system_prompt,
                max_tokens=2048,
                temperature=0.2,
            )
            if result.ok:
                return result.content
            raise RuntimeError(f"QwenNext call failed: {result.content}")

        elif self.model == "parallel_qwennext":
            from services.local_llm_client import call_parallel

            r_gen, r_code = await call_parallel(
                prompt=prompt,
                system_prompt=system_prompt,
                max_tokens=2048,
            )
            results = []
            if r_gen.ok:
                results.append(("general", r_gen.content))
            if r_code.ok:
                results.append(("coder", r_code.content))
            if not results:
                raise RuntimeError("Both QwenNext audit calls failed")
            return json.dumps(results, ensure_ascii=False)

        else:
            raise ValueError(f"Unknown model: {self.model}")

    async def _process_one(
        self,
        item: BatchItem,
        task_fn: Callable,
    ) -> BatchItem:
        """处理单个item，带重试和超时。"""
        async with self._semaphore:
            for attempt in range(self.retry_count + 1):
                try:
                    item.status = "processing"
                    t0 = time.time()
                    item.result = await asyncio.wait_for(
                        task_fn(item, self),
                        timeout=self.timeout,
                    )
                    item.duration_ms = (time.time() - t0) * 1000
                    item.status = "success"
                    return item
                except asyncio.TimeoutError:
                    item.retries = attempt + 1
                    item.error = f"Timeout after {self.timeout}s (attempt {attempt+1})"
                    if attempt < self.retry_count:
                        await asyncio.sleep(RETRY_BASE_DELAY * (2**attempt))
                except Exception as e:
                    item.retries = attempt + 1
                    item.error = str(e)[:300]
                    if attempt < self.retry_count:
                        await asyncio.sleep(RETRY_BASE_DELAY * (2**attempt))

            item.status = "failed"
            return item

    async def run(
        self,
        items: List[BatchItem],
        task_fn: Callable,
        job_id: str = "",
    ) -> BatchJob:
        """执行批处理任务。

        Args:
            items: 待处理项列表
            task_fn: async def task_fn(item: BatchItem, processor: BatchProcessor) -> Any
            job_id: 任务ID（空则自动生成）
        """
        if not job_id:
            job_id = f"batch_{int(time.time())}_{self.model}"

        self._semaphore = asyncio.Semaphore(self.max_concurrent)

        job = BatchJob(
            job_id=job_id,
            task_type=task_fn.__name__ if hasattr(task_fn, "__name__") else "custom",
            model=self.model,
            total=len(items),
            started_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        )

        # 跳过已完成的项（断点续传）
        pending = [it for it in items if it.status == "pending"]
        already_done = len(items) - len(pending)
        job.completed = already_done

        self._save_progress(job)

        tasks = [self._process_one(it, task_fn) for it in pending]
        results = await asyncio.gather(*tasks, return_exceptions=True)

        for r in results:
            if isinstance(r, Exception):
                job.failed += 1
            elif isinstance(r, BatchItem):
                if r.status == "success":
                    job.completed += 1
                elif r.status == "failed":
                    job.failed += 1
                elif r.status == "skipped":
                    job.skipped += 1

        job.finished_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        job.status = "completed" if job.failed == 0 else "completed_with_errors"
        job.items = [asdict(it) for it in items]

        self._save_result(job)
        self._save_progress(job)

        return job

    def _save_progress(self, job: BatchJob):
        """保存进度到文件（支持断点续传）。"""
        PROGRESS_FILE.parent.mkdir(parents=True, exist_ok=True)
        progress = {
            "job_id": job.job_id,
            "status": job.status,
            "total": job.total,
            "completed": job.completed,
            "failed": job.failed,
            "model": job.model,
            "started_at": job.started_at,
            "updated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        }
        try:
            PROGRESS_FILE.write_text(
                json.dumps(progress, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except Exception as e:
            logger.warning("Failed to save progress: %s", e)

    def _save_result(self, job: BatchJob):
        """保存完整结果。"""
        RESULT_DIR.mkdir(parents=True, exist_ok=True)
        result_path = RESULT_DIR / f"{job.job_id}.json"
        try:
            result_path.write_text(
                json.dumps(asdict(job), ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except Exception as e:
            logger.warning("Failed to save result: %s", e)


# ─── 预定义任务函数 ────────────────────────────────────────


async def task_summarize(item: BatchItem, proc: BatchProcessor) -> str:
    """文件摘要任务：读取文件内容，生成结构化摘要。"""
    file_path = Path(item.input_data)
    if not file_path.exists():
        item.status = "skipped"
        return "file_not_found"

    content = file_path.read_text(encoding="utf-8", errors="replace")[:8000]
    line_count = content.count("\n") + 1

    if line_count < 30:
        item.status = "skipped"
        return "too_short"

    prompt = f"""Analyze this file and provide a structured summary:
- File: {file_path.name}
- Lines: {line_count}

Content (truncated):
{content}

Return JSON: {{"purpose": "...", "key_functions": [...], "dependencies": [...], "complexity": "low|medium|high"}}"""

    return await proc._call_model(prompt, "You are a code analysis assistant. Return valid JSON only.")


async def task_dformat_check(item: BatchItem, proc: BatchProcessor) -> str:
    """D-FORMAT合规检查：检查文档头部是否有标准化元数据。"""
    file_path = Path(item.input_data)
    if not file_path.exists():
        item.status = "skipped"
        return "file_not_found"

    head = file_path.read_text(encoding="utf-8", errors="replace")[:500]
    has_dformat = "D-FORMAT" in head
    has_frontmatter = head.strip().startswith("---")

    return json.dumps(
        {
            "path": str(file_path),
            "has_dformat": has_dformat,
            "has_frontmatter": has_frontmatter,
            "compliant": has_dformat and has_frontmatter,
        }
    )


async def task_classify_doc(item: BatchItem, proc: BatchProcessor) -> str:
    """文档分类任务：分析文档内容，确定正确的类型。"""
    doc_info = item.input_data
    file_path = Path(doc_info.get("path", ""))
    if not file_path.exists():
        item.status = "skipped"
        return "file_not_found"

    content = file_path.read_text(encoding="utf-8", errors="replace")[:3000]

    prompt = f"""Classify this document:
Title: {doc_info.get('title', 'unknown')}
Current type: {doc_info.get('type', 'unknown')}
Current status: {doc_info.get('status', 'unknown')}
Module: {doc_info.get('module', 'unknown')}

Content (first 3000 chars):
{content}

Return JSON:
{{"recommended_type": "planning|design|spec|summary|howto|fix|rule|analysis|operations|guide|reference|evaluation",
  "recommended_status": "active|draft|superseded|archived|deprecated",
  "confidence": 0.0-1.0,
  "reason": "..."}}"""

    return await proc._call_model(prompt, "You are a document classification expert. Return valid JSON only.")


async def task_audit_rule(item: BatchItem, proc: BatchProcessor) -> str:
    """规则合规审计：检查代码/文档是否符合给定规则清单。"""
    checklist = item.input_data
    file_path = Path(checklist.get("file_path", ""))
    if not file_path.exists():
        item.status = "skipped"
        return "file_not_found"

    content = file_path.read_text(encoding="utf-8", errors="replace")[:5000]
    rules = checklist.get("rules", [])

    prompt = f"""Audit this file against the following rules:
File: {file_path.name}

Rules to check:
{json.dumps(rules, ensure_ascii=False)}

Content:
{content}

Return JSON: {{"file": "{file_path.name}", "checks": [{{"rule": "...", "pass": true/false, "detail": "..."}}], "overall_pass": true/false}}"""

    return await proc._call_model(prompt, "You are a compliance auditor. Return valid JSON only.")


# ─── CLI ─────────────────────────────────────────────────


def cmd_status():
    """显示当前/历史批处理状态。"""
    if PROGRESS_FILE.exists():
        progress = json.loads(PROGRESS_FILE.read_text(encoding="utf-8"))
        print(json.dumps(progress, ensure_ascii=False, indent=2))
    else:
        print('{"status": "no_active_jobs"}')

    if RESULT_DIR.exists():
        results = sorted(RESULT_DIR.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
        print(f"\nHistory: {len(results)} completed jobs")
        for r in results[:5]:
            data = json.loads(r.read_text(encoding="utf-8"))
            print(f"  {data['job_id']}: {data['status']} ({data['completed']}/{data['total']})")


def main():
    parser = argparse.ArgumentParser(description="SIQQIS_CORE Batch Processor")
    parser.add_argument(
        "--task", choices=["summarize", "dformat_check", "classify_doc", "audit_rule"], help="Predefined task type"
    )
    parser.add_argument("--domain", choices=["docs", "code", "logs", "rules"], help="Domain to process")
    parser.add_argument("--input", help="Input file (JSON list of items)")
    parser.add_argument("--model", default="sub_brain", choices=["235b", "sub_brain", "qwennext", "parallel_qwennext"])
    parser.add_argument("--max-concurrent", type=int, default=5)
    parser.add_argument("--timeout", type=int, default=60)
    parser.add_argument("--status", action="store_true", help="Show batch status")
    args = parser.parse_args()

    if args.status:
        cmd_status()
        return

    if not args.task:
        parser.error("--task is required (or use --status)")

    task_map = {
        "summarize": task_summarize,
        "dformat_check": task_dformat_check,
        "classify_doc": task_classify_doc,
        "audit_rule": task_audit_rule,
    }

    proc = BatchProcessor(
        model=args.model,
        max_concurrent=args.max_concurrent,
        timeout_per_item=args.timeout,
    )

    items = []
    if args.input and Path(args.input).exists():
        raw = json.loads(Path(args.input).read_text(encoding="utf-8"))
        items = [BatchItem(id=str(i), input_data=d) for i, d in enumerate(raw)]
    elif args.domain == "docs":
        docs_dir = BASE_DIR / "docs"
        for md in sorted(docs_dir.rglob("*.md")):
            if any(skip in str(md) for skip in ["node_modules", ".git", "__pycache__"]):
                continue
            items.append(BatchItem(id=str(md.relative_to(BASE_DIR)), input_data=str(md)))
    elif args.domain == "code":
        for ext in ["*.py", "*.ts", "*.tsx", "*.js"]:
            for f in sorted(BASE_DIR.rglob(ext)):
                if any(skip in str(f) for skip in ["node_modules", ".git", "__pycache__", "vendor", ".venv"]):
                    continue
                items.append(BatchItem(id=str(f.relative_to(BASE_DIR)), input_data=str(f)))
    elif args.domain == "rules":
        rules_dir = BASE_DIR / ".cursor" / "rules"
        if rules_dir.exists():
            for mdc in sorted(rules_dir.glob("*.mdc")):
                items.append(BatchItem(id=mdc.name, input_data=str(mdc)))

    if not items:
        print('{"error": "no items to process"}')
        return

    print(f"Starting batch: {len(items)} items, model={args.model}, concurrency={args.max_concurrent}")

    job = asyncio.run(proc.run(items, task_map[args.task]))
    print(
        json.dumps(
            {
                "job_id": job.job_id,
                "status": job.status,
                "total": job.total,
                "completed": job.completed,
                "failed": job.failed,
                "skipped": job.skipped,
            },
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
