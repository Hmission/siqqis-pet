# <!-- D-FORMAT:v1 -->
"""
context_preprocessor.py — 上下文预处理器

Opus 读大文件前，先让便宜模型生成摘要。与 agent_router 生态一致，输出 JSON。

用法:
  python scripts/session/context_preprocessor.py --summarize <file>
  python scripts/session/context_preprocessor.py --extract <file> --query "xxx"
  python scripts/session/context_preprocessor.py --batch <dir>
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import io
import json
import logging
import os
import re
import sys
from pathlib import Path

logger = logging.getLogger(__name__)

__siqqis_core_manifest__ = {
    "dimension": "memory_bus",
    "capabilities": [
        {
            "id": "context_preprocessor",
            "type": "function",
            "tier": "auxiliary",
            "health_probe": {"method": "file_exists", "target": "scripts/session/context_preprocessor.py"},
            "upstream": ["scripts/model/model_gateway.py", "data/context_cache/"],
            "downstream": ["scripts/agent/agent_router.py", "data/context_cache/"],
        }
    ],
}

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

# Windows 终端 UTF-8 输出
if sys.stdout.encoding != "utf-8":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

# 预估 token：粗略 1 token ≈ 4 字符（中文偏多时更低）
CHARS_PER_TOKEN = 4
DEFAULT_GATEWAY_CHAIN = [
    "qwen235b_122b_gptq_int4",
    "gemini-enterprise-llm-pro",
    "gemini_enterprise_1773510200000",
    "doubao_1771347312056",
]


def _estimate_tokens(text: str) -> int:
    return max(0, len(text) // CHARS_PER_TOKEN)


def _try_model_gateway():
    """尝试导入 ModelGateway，不可用则返回 None。"""
    try:
        from scripts.model.model_gateway import ModelGateway

        return ModelGateway()
    except Exception:
        return None


class ContextPreprocessor:
    def __init__(self) -> None:
        self.cache_dir = PROJECT_ROOT / "data" / "context_cache"
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self._gateway = None

    def _get_gateway(self):
        if self._gateway is None:
            self._gateway = _try_model_gateway()
        return self._gateway

    def _file_hash(self, file_path: Path) -> str:
        content = file_path.read_bytes()
        return hashlib.sha256(content).hexdigest()[:16]

    def _get_cache_path(self, file_path: Path) -> Path:
        h = self._file_hash(file_path)
        safe_name = str(file_path.name).replace(":", "_")[:64]
        return self.cache_dir / f"{h}_{safe_name}.json"

    def _check_cache(self, file_path: Path) -> dict | None:
        cache_path = self._get_cache_path(file_path)
        if not cache_path.exists():
            return None
        try:
            with open(cache_path, "r", encoding="utf-8") as f:
                cached = json.load(f)
            if cached.get("file_hash") == self._file_hash(file_path):
                return cached
        except Exception:
            pass
        return None

    def _save_cache(self, file_path: Path, data: dict) -> None:
        cache_path = self._get_cache_path(file_path)
        data["file_hash"] = self._file_hash(file_path)
        with open(cache_path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)

    def _gateway_chain(self) -> list[str]:
        raw = (os.environ.get("CONTEXT_PREPROCESSOR_MODEL_CHAIN", "") or "").strip()
        if raw:
            return [s.strip() for s in raw.split(",") if s.strip()]
        return list(DEFAULT_GATEWAY_CHAIN)

    def _call_gateway(self, prompt: str, task_type: str = "summarization", timeout: int = 8) -> str | None:
        """通过 ModelGateway.chat() 按配置链降级调用，不可用或超时则返回 None。"""
        import concurrent.futures

        gw = self._get_gateway()
        if not gw:
            return None

        chain = self._gateway_chain()
        if not chain:
            chain = [""]

        for config_id in chain:
            try:
                with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
                    future = executor.submit(
                        gw.chat,
                        prompt=prompt,
                        task_type=task_type,
                        config_id=(config_id or None),
                    )
                    result = future.result(timeout=timeout)
                if result.get("ok") and result.get("content"):
                    return result["content"].strip()
                logger.warning(
                    "_call_gateway config %s failed: %s", config_id or "<default>", result.get("error", "unknown")
                )
            except concurrent.futures.TimeoutError:
                logger.warning("_call_gateway config %s timed out after %ds", config_id or "<default>", timeout)
            except Exception as e:
                logger.warning("_call_gateway config %s exception: %s", config_id or "<default>", str(e)[:120])
        return None

    def _fallback_summary(self, path: Path, content: str) -> dict:
        """降级摘要：纯 Python 提取 class/def、docstring、行数、token 估算。"""
        lines = content.split("\n")
        line_count = len(lines)
        total_tokens = _estimate_tokens(content)

        # 提取文件头 docstring
        docstring = ""
        in_doc = False
        quote_char = None
        for i, line in enumerate(lines[:30]):
            stripped = line.strip()
            if not in_doc:
                if stripped.startswith('"""') or stripped.startswith("'''"):
                    quote_char = stripped[:3]
                    docstring = stripped[3:].rstrip(quote_char)
                    if quote_char in docstring or (len(stripped) > 3 and stripped.endswith(quote_char)):
                        docstring = docstring.replace(quote_char, "").strip()
                    else:
                        in_doc = True
                    break
                if stripped and not stripped.startswith("#"):
                    break
            else:
                if quote_char in stripped:
                    docstring += "\n" + stripped.split(quote_char)[0]
                    break
                docstring += "\n" + line

        # 正则提取 class/def 签名
        def_pattern = re.compile(r"^\s*(async\s+)?(def|class)\s+(\w+)\s*([:(].*?)?$", re.MULTILINE)
        funcs_classes: list[dict[str, str | int]] = []
        for m in def_pattern.finditer(content):
            kind = "class" if "class" in m.group(0) else "def"
            name = m.group(3)
            line_num = content[: m.start()].count("\n") + 1
            sig = m.group(0).strip()[:100]
            funcs_classes.append(
                {
                    "kind": kind,
                    "name": name,
                    "line": line_num,
                    "signature": sig,
                }
            )

        # 提取常量/配置（全大写下划线）
        constants: list[str] = []
        const_pattern = re.compile(r"^\s*([A-Z_][A-Z0-9_]*)\s*=\s*")
        for m in const_pattern.finditer(content):
            constants.append(m.group(1))

        first_block = "\n".join(lines[:50])
        last_block = "\n".join(lines[-20:]) if line_count > 50 else ""
        preview = first_block
        if last_block and line_count > 50:
            preview += "\n\n# ... 中间省略 ...\n\n" + last_block

        summary_text = f"文件: {path.name}\n" f"路径: {path}\n" f"总行数: {line_count} | 预估 tokens: {total_tokens}\n"
        if docstring:
            summary_text += f"模块 docstring: {docstring[:300]}\n"
        if funcs_classes:
            summary_text += f"类/函数 ({len(funcs_classes)}):\n"
            for fc in funcs_classes[:25]:
                summary_text += f"  L{fc['line']}: {fc['kind']} {fc['name']}\n"
        if constants:
            summary_text += f"常量/配置: {', '.join(constants[:15])}\n"
        summary_text += f"\n预览（前50行+后20行）:\n```\n{preview}\n```"

        return {
            "file_path": str(path),
            "line_count": line_count,
            "estimated_tokens": total_tokens,
            "docstring": docstring[:500] if docstring else None,
            "functions_classes": funcs_classes,
            "constants": constants[:20],
            "summary_text": summary_text,
            "preview": preview,
        }

    def summarize(self, file_path: str) -> dict:
        """生成文件结构化摘要。含：路径、行数/token、类/函数列表、职责简述、重要常量。

        MoE 集成（设计规范 3.1 文件阅读链）：
        - 文件 > 200 行 → LocalReaderService 使用本地大模型链（122B 主，35B/Gemini/豆包备）
        - 文件 ≤ 200 行 → 直读/gateway（L3 兜底）+ 后台影子学习
        - LocalReaderService 失败 → 降级到 gateway → 降级到纯 Python fallback
        """
        path = Path(file_path).resolve()
        if not path.exists():
            return {"ok": False, "error": f"File not found: {file_path}"}

        cached = self._check_cache(path)
        if cached and "summary" in cached:
            return {
                "ok": True,
                "source": "cache",
                "file": str(path),
                "summary": cached["summary"],
                "meta": cached.get("meta", {}),
            }

        try:
            content = path.read_text(encoding="utf-8", errors="ignore")
        except Exception as e:
            return {"ok": False, "error": f"Failed to read file: {e}"}

        lines = content.split("\n")
        line_count = len(lines)
        total_tokens = _estimate_tokens(content)

        if line_count <= 50:
            summary = {
                "file_path": str(path),
                "line_count": line_count,
                "estimated_tokens": total_tokens,
                "duty": "小文件，直接可读",
                "functions_classes": [],
                "constants": [],
                "preview": content[:2000],
            }
            out = {"ok": True, "source": "direct", "file": str(path), "summary": summary}
            self._save_cache(path, {"summary": summary, "meta": summary})
            self._trigger_shadow_learning(str(path), content)
            return out

        # MoE L1: 大文件(>200行) → LocalReaderService 使用本地大模型链
        if line_count > 200:
            local_result = self._try_local_reader(str(path), content, line_count, total_tokens, timeout=8)
            if local_result:
                return local_result

        truncated = "\n".join(lines[:50]) + "\n\n# ... 中间省略 ...\n\n" + "\n".join(lines[-20:])
        prompt = (
            f"为以下代码文件生成结构化摘要。文件: {path.name} ({line_count} 行, 约 {total_tokens} tokens)\n"
            f"要求: 1) 文件职责简述 2) 主要类/函数列表(名称+用途) 3) 依赖关系 4) 重要常量/配置\n"
            f"控制在 300 token 以内，JSON 或可读文本皆可。\n\n```\n{truncated}\n```"
        )
        llm_summary = self._call_gateway(prompt, task_type="summarization")

        if llm_summary:
            summary = {
                "file_path": str(path),
                "line_count": line_count,
                "estimated_tokens": total_tokens,
                "duty": llm_summary,
                "functions_classes": [],
                "constants": [],
            }
            out = {"ok": True, "source": "model", "file": str(path), "summary": summary}
            self._save_cache(path, {"summary": summary, "meta": summary})
            self._trigger_shadow_learning(str(path), content, opus_decision=llm_summary)
            return out

        fallback = self._fallback_summary(path, content)
        summary = {
            "file_path": str(path),
            "line_count": fallback["line_count"],
            "estimated_tokens": fallback["estimated_tokens"],
            "duty": fallback.get("docstring") or "（无 docstring，见 functions_classes）",
            "functions_classes": fallback["functions_classes"],
            "constants": fallback["constants"],
            "summary_text": fallback["summary_text"],
            "preview": fallback["preview"],
        }
        out = {"ok": True, "source": "basic", "file": str(path), "summary": summary}
        self._save_cache(path, {"summary": summary, "meta": summary})
        return out

    def _try_local_reader(
        self, file_path: str, content: str, line_count: int, total_tokens: int, timeout: int = 30
    ) -> dict | None:
        """尝试用 LocalReaderService（MoE L1）处理大文件。失败或超时返回 None 触发降级。"""
        try:
            import asyncio
            from services.local_reader import get_local_reader

            reader = get_local_reader()
            lr_result = asyncio.run(
                asyncio.wait_for(reader.read_file(file_path, mode="summary", content=content), timeout=timeout)
            )
            if lr_result.get("ok") and lr_result.get("summary"):
                raw_summary = lr_result["summary"]
                duty = raw_summary if isinstance(raw_summary, str) else json.dumps(raw_summary, ensure_ascii=False)
                summary = {
                    "file_path": file_path,
                    "line_count": line_count,
                    "estimated_tokens": total_tokens,
                    "duty": duty,
                    "functions_classes": [],
                    "constants": [],
                    "moe_disputes": lr_result.get("disputes", []),
                }
                out = {"ok": True, "source": "moe_local", "file": file_path, "summary": summary}
                self._save_cache(Path(file_path).resolve(), {"summary": summary, "meta": summary})
                return out
        except asyncio.TimeoutError:
            logger.warning("_try_local_reader timed out after %ds for %s", timeout, file_path)
        except Exception:
            pass
        return None

    def _trigger_shadow_learning(self, file_path: str, content: str, opus_decision: str | None = None) -> None:
        """非阻塞触发影子学习（MoE v4）。回填 Opus 决策作为 ground truth。"""
        try:
            ext = Path(file_path).suffix.lower()
            if ext not in (".py", ".ts", ".tsx", ".js", ".jsx", ".md"):
                return
            from services.shadow_learner import get_shadow_learner

            shadow = get_shadow_learner()
            shadow.fire_and_forget(file_path, content, opus_decision=opus_decision)
        except Exception:
            pass

    # ── ADR-0232 Wave B3: AST 安全裁剪 ──

    def ast_safe_trim(self, file_path: str, max_lines: int = 200) -> dict:
        """AST 安全裁剪：保留函数/类签名 + docstring + KG热点标记的代码段。

        输入: 文件路径 + 最大行数
        输出: { trimmed: str, line_map: {original_line: trimmed_line}, total_original: int, total_trimmed: int }

        保留策略（优先级从高到低）:
          1. 类定义（class）: 保留签名 + docstring
          2. 函数定义（def）: 保留签名 + docstring
          3. KG 热点标记: 查询 Wenpu 获取文件内"热点符号"，保留热点函数完整体
          4. 导入语句: 全部保留
          5. 模块级常量: 保留

        裁剪标记: 被裁剪段落替换为 '# ... (N lines trimmed by AST-safe-compress) ...'
        非 Python 文件 → 降级到字符截断（保留首尾各 30%）
        """
        path = Path(file_path).resolve()
        if not path.exists():
            return {"ok": False, "error": f"File not found: {file_path}"}

        try:
            content = path.read_text(encoding="utf-8", errors="ignore")
        except Exception as e:
            return {"ok": False, "error": f"Failed to read file: {e}"}

        lines = content.split("\n")
        total_original = len(lines)

        # 非 Python 文件 → 降级到字符截断
        ext = path.suffix.lower()
        if ext not in (".py", ".pyw"):
            return self._fallback_trim(content, lines, max_lines, str(path))

        # 小文件直接返回
        if total_original <= max_lines:
            return {
                "ok": True,
                "file": str(path),
                "trimmed": content,
                "line_map": {i + 1: i + 1 for i in range(total_original)},
                "total_original": total_original,
                "total_trimmed": total_original,
                "trimmed_lines": 0,
                "source": "direct",
            }

        # AST 解析
        try:
            tree = ast.parse(content)
        except SyntaxError:
            return self._fallback_trim(content, lines, max_lines, str(path))

        # ── 收集要保留的行号范围 ──
        keep_ranges: list[tuple[int, int]] = []  # (start_line, end_line) 1-based inclusive

        for node in ast.walk(tree):
            if isinstance(node, ast.Import) or isinstance(node, ast.ImportFrom):
                # 导入语句: 全部保留
                start = node.lineno
                end = (node.end_lineno or start)
                keep_ranges.append((start, end))
            elif isinstance(node, ast.ClassDef):
                # 类定义: 保留签名 + docstring, body 裁剪
                start = node.lineno
                end = node.lineno
                # 包含 docstring
                if (node.body and isinstance(node.body[0], ast.Expr) and
                        isinstance(node.body[0].value, ast.Constant) and
                        isinstance(node.body[0].value.value, str)):
                    end = node.body[0].end_lineno or node.body[0].lineno
                keep_ranges.append((start, end))
            elif isinstance(node, ast.FunctionDef) or isinstance(node, ast.AsyncFunctionDef):
                # 函数定义: 保留签名 + docstring
                start = node.lineno
                end = node.lineno
                # 包含 docstring
                if (node.body and isinstance(node.body[0], ast.Expr) and
                        isinstance(node.body[0].value, ast.Constant) and
                        isinstance(node.body[0].value.value, str)):
                    end = node.body[0].end_lineno or node.body[0].lineno
                keep_ranges.append((start, end))
            elif isinstance(node, ast.Assign):
                # 模块级常量: 全大写变量名保留
                for target in node.targets:
                    if isinstance(target, ast.Name) and target.id.isupper():
                        keep_ranges.append((node.lineno, node.end_lineno or node.lineno))
                        break

        # ── KG 热点标记 ──
        hot_symbols = self._get_hot_symbols(str(path))
        if hot_symbols:
            for node in ast.walk(tree):
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    if node.name in hot_symbols:
                        # 热点符号: 保留完整函数体
                        keep_ranges.append((node.lineno, node.end_lineno or node.lineno))

        # ── 合并重叠范围 ──
        if not keep_ranges:
            return self._fallback_trim(content, lines, max_lines, str(path))

        keep_ranges.sort()
        merged: list[tuple[int, int]] = []
        for start, end in keep_ranges:
            if merged and start <= merged[-1][1] + 1:
                merged[-1] = (merged[-1][0], max(merged[-1][1], end))
            else:
                merged.append((start, end))

        # ── 生成裁剪后内容 ──
        trimmed_lines: list[str] = []
        line_map: dict[int, int] = {}
        trim_count = 0
        last_end = 0

        for start, end in merged:
            # 前面的间隔区域（1-based, last_end 是已处理的行号）
            gap_start = last_end + 1
            gap_end = start - 1
            if gap_start <= gap_end:
                gap_lines = gap_end - gap_start + 1
                trim_count += gap_lines
                trimmed_lines.append(f"# ... ({gap_lines} lines trimmed by AST-safe-compress) ...")

            # 保留区域
            for i in range(start, end + 1):
                if 1 <= i <= total_original:
                    trimmed_lines.append(lines[i - 1])
                    line_map[i] = len(trimmed_lines)

            last_end = end

        # 最后剩余的尾端
        if last_end < total_original:
            remaining = total_original - last_end
            trim_count += remaining
            trimmed_lines.append(f"# ... ({remaining} lines trimmed by AST-safe-compress) ...")

        trimmed = "\n".join(trimmed_lines)

        # 如果裁剪后仍然超过 max_lines，截断到 max_lines
        if len(trimmed_lines) > max_lines:
            trimmed = "\n".join(trimmed_lines[:max_lines])
            trimmed += f"\n# ... (truncated to {max_lines} lines, {total_original - max_lines} total trimmed) ..."

        return {
            "ok": True,
            "file": str(path),
            "trimmed": trimmed,
            "line_map": line_map,
            "total_original": total_original,
            "total_trimmed": len(trimmed.split("\n")),
            "trimmed_lines": trim_count,
            "source": "ast_safe_trim",
        }

    def _fallback_trim(self, content: str, lines: list[str], max_lines: int, file_path: str) -> dict:
        """非 Python 文件降级: 字符截断（保留首尾各 30%）。"""
        total = len(lines)
        if total <= max_lines:
            return {
                "ok": True,
                "file": file_path,
                "trimmed": content,
                "line_map": {i + 1: i + 1 for i in range(total)},
                "total_original": total,
                "total_trimmed": total,
                "trimmed_lines": 0,
                "source": "direct",
            }
        head = int(max_lines * 0.3)
        tail = int(max_lines * 0.3)
        mid_start = head
        mid_end = total - tail
        trimmed = (
            "\n".join(lines[:head]) +
            f"\n# ... ({mid_end - mid_start} lines trimmed, {total} total) ...\n" +
            "\n".join(lines[-tail:])
        )
        return {
            "ok": True,
            "file": file_path,
            "trimmed": trimmed,
            "line_map": {},
            "total_original": total,
            "total_trimmed": len(trimmed.split("\n")),
            "trimmed_lines": mid_end - mid_start,
            "source": "fallback_chars",
        }

    def _get_hot_symbols(self, file_path: str) -> set[str]:
        """查询 KG 获取文件内的热点符号。"""
        hot: set[str] = set()
        try:
            # 尝试通过 kg_query.py 查询热点
            import subprocess as _sp
            result = _sp.run(
                [sys.executable, str(PROJECT_ROOT / "scripts" / "search" / "kg_query.py"),
                 "--hotspots"],
                capture_output=True, text=True, timeout=10,
                cwd=str(PROJECT_ROOT),
                creationflags=0x08000000 if sys.platform == "win32" else 0,
            )
            if result.returncode == 0 and result.stdout.strip():
                data = json.loads(result.stdout)
                if isinstance(data, dict):
                    hotspots = data.get("hotspots") or []
                    for h in hotspots:
                        if isinstance(h, dict) and h.get("file") and file_path.endswith(h["file"]):
                            sym = h.get("symbol") or h.get("name")
                            if sym:
                                hot.add(str(sym))
        except Exception:
            pass
        return hot

    def extract(self, file_path: str, query: str) -> dict:
        """提取与 query 相关的代码段。"""
        path = Path(file_path).resolve()
        if not path.exists():
            return {"ok": False, "error": f"File not found: {file_path}"}

        content = path.read_text(encoding="utf-8", errors="ignore")
        lines = content.split("\n")
        truncated = content[:3000]

        prompt = (
            f"从以下代码中提取与 '{query}' 相关的代码段。\n"
            f"输出格式: 行号范围 + 代码片段 + 简要说明。控制 200 token。\n\n```\n{truncated}\n```"
        )
        result = self._call_gateway(prompt, task_type="summarization")

        if result:
            return {
                "ok": True,
                "file": str(path),
                "query": query,
                "extract": result,
                "source": "model",
            }

        query_words = query.lower().split()
        relevant: list[dict] = []
        for i, line in enumerate(lines, 1):
            if any(w in line.lower() for w in query_words):
                start = max(1, i - 2)
                end = min(len(lines), i + 5)
                snippet = "\n".join(lines[start - 1 : end])
                relevant.append({"line": i, "snippet": snippet})

        return {
            "ok": True,
            "file": str(path),
            "query": query,
            "extract": relevant[:5],
            "source": "keyword",
        }

    def batch(self, dir_path: str) -> dict:
        """批量处理目录内的代码文件。"""
        path = Path(dir_path).resolve()
        if not path.exists() or not path.is_dir():
            return {"ok": False, "error": f"Directory not found: {dir_path}"}

        results: list[dict] = []
        extensions = {".py", ".js", ".ts", ".tsx", ".jsx", ".go", ".java", ".rs"}
        skip_parts = {".git", "node_modules", "__pycache__", ".venv", "venv"}

        for file in path.rglob("*"):
            if file.suffix in extensions and file.is_file():
                if any(p in file.parts for p in skip_parts):
                    continue
                r = self.summarize(str(file))
                results.append(r)

        return {
            "ok": True,
            "action": "batch",
            "directory": str(path),
            "files_processed": len(results),
            "results": results,
        }


def main() -> int:
    parser = argparse.ArgumentParser(description="Context preprocessor")
    parser.add_argument("--summarize", type=str, help="File to summarize")
    parser.add_argument("--extract", type=str, help="File to extract from")
    parser.add_argument("--query", type=str, help="Query for extraction")
    parser.add_argument("--batch", type=str, help="Directory to batch process")
    parser.add_argument("--ast-trim", type=str, help="File to AST-safe trim (Wave B3)")
    parser.add_argument("--max-lines", type=int, default=200, help="Max lines for AST trim (default 200)")
    args = parser.parse_args()

    preprocessor = ContextPreprocessor()

    if args.ast_trim:
        result = preprocessor.ast_safe_trim(args.ast_trim, max_lines=args.max_lines)
    elif args.summarize:
        result = preprocessor.summarize(args.summarize)
    elif args.extract and args.query:
        result = preprocessor.extract(args.extract, args.query)
    elif args.batch:
        result = preprocessor.batch(args.batch)
    else:
        parser.print_help()
        return 1

    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result.get("ok", False) else 1


if __name__ == "__main__":
    sys.exit(main())
