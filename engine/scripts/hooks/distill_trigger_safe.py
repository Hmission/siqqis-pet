# D-FORMAT:v1
"""认知蒸馏安全触发：子进程 + 超时 + 失败不抛，供 PATROL / 手动调用。

不直接写 .cursor/rules/；草案仅落 data/cognitive_distill/drafts/。
"""

from __future__ import annotations

import json
import logging
import subprocess
import sys
from pathlib import Path

logger = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parents[2]


def run_distill_safe(
    *,
    hours: int = 168,
    min_freq: int = 5,
    max_drafts: int = 3,
    timeout_sec: int = 300,
) -> dict:
    """执行 ``cognitive_distill distill``；返回结构化结果。"""
    cmd = [
        sys.executable,
        "-m",
        "siqqis_core.src.siqqis_core.scripts.cognitive_distill",
        "distill",
        "--hours",
        str(hours),
        "--min-freq",
        str(min_freq),
        "--max-drafts",
        str(max_drafts),
    ]
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout_sec,
            cwd=str(ROOT), encoding="utf-8", errors="replace",
        )
        out = (proc.stdout or "").strip()
        err = (proc.stderr or "").strip()
        payload: dict = {"ok": proc.returncode == 0, "returncode": proc.returncode}
        if out:
            try:
                payload["result"] = json.loads(out)
            except json.JSONDecodeError:
                payload["stdout_tail"] = out[-800:]
        if err:
            payload["stderr_tail"] = err[-500:]
        return payload
    except subprocess.TimeoutExpired:
        logger.warning("distill_trigger_safe: 超时 %ss", timeout_sec)
        return {"ok": False, "error": "timeout", "timeout_sec": timeout_sec}
    except Exception as e:
        logger.warning("distill_trigger_safe: %s", e)
        return {"ok": False, "error": str(e)[:200]}


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    print(json.dumps(run_distill_safe(), ensure_ascii=False))


if __name__ == "__main__":
    main()
