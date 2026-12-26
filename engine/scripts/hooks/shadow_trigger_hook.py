"""Return hook: 影子学习触发器（MoE v4 双脑影子学习）。

每次 return 时检查 files_touched，对代码文件触发 ShadowLearner.fire_and_forget()。
实现 "Opus 读文件后 → 后台副脑影子执行" 闭环。

触发条件（精确控制，不浪费资源）：
- 仅对代码文件（.py/.ts/.tsx/.js/.jsx）触发
- 仅对存在且非空的文件触发（ShadowLearner 内部截断到 12000 字符）
- 跳过 .tmp_ 临时文件和 data/ 运行时数据
- 10 分钟内同文件不重复触发（时间窗口去重）
- 非阻塞：fire_and_forget 在后台线程执行

Token 开销: 0（不注入 Opus 上下文，仅后台副脑调用）。
"""

import time
from pathlib import Path

SHADOW_EXTENSIONS = {".py", ".ts", ".tsx", ".js", ".jsx"}
SKIP_PREFIXES = (".tmp_", "data/", "data\\")
MAX_CONTENT_CHARS = 12000
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
DEDUP_WINDOW_SEC = 600

_SHADOW_ENABLED = True  # MoE v4: 副脑单模型影子学习已启用
_recent_triggers: dict[str, float] = {}


def _dedup_clean() -> None:
    """清理过期去重记录。"""
    now = time.time()
    expired = [k for k, t in _recent_triggers.items() if now - t > DEDUP_WINDOW_SEC]
    for k in expired:
        del _recent_triggers[k]


def shadow_trigger_hook(ctx: dict) -> dict | None:
    """对 return 时的 files_touched 触发影子学习。"""
    if not _SHADOW_ENABLED:
        return None

    files_touched = ctx.get("changed_files") or ctx.get("files_touched") or []
    if not files_touched:
        return None

    _dedup_clean()
    now = time.time()

    candidates = []
    for f in files_touched:
        p = Path(f)
        if p.suffix.lower() not in SHADOW_EXTENSIONS:
            continue
        if any(f.startswith(prefix) or f.replace("\\", "/").startswith(prefix) for prefix in SKIP_PREFIXES):
            continue
        fp_check = Path(f) if Path(f).is_absolute() else PROJECT_ROOT / f
        norm = str(fp_check.resolve())
        if norm in _recent_triggers:
            continue
        candidates.append(f)

    if not candidates:
        return None

    triggered = 0
    skipped_dedup = len(files_touched) - len(candidates)
    try:
        from services.shadow_learner import get_shadow_learner

        shadow = get_shadow_learner()
        max_shadow = min(len(candidates), 10)
        for f in candidates[:max_shadow]:
            try:
                fp = Path(f)
                if not fp.is_absolute():
                    fp = PROJECT_ROOT / f
                if not fp.exists():
                    continue
                content = fp.read_text(encoding="utf-8", errors="replace")
                if len(content) < 10:
                    continue
                shadow.fire_and_forget(str(fp), content)
                _recent_triggers[str(fp.resolve())] = now
                triggered += 1
            except Exception:
                continue
    except Exception:
        return None

    if triggered > 0:
        return {
            "shadow_triggered": triggered,
            "candidates": len(candidates),
            "skipped_dedup": skipped_dedup,
        }
    return None
