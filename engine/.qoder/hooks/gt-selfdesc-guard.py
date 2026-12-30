#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
#GT gt-selfdesc-guard | 治理域自描述提醒（L3 规范覆盖）| ADR-0384 E7
  SSOT: docs/platform/GOVERNANCE_IRON_RULES_GT_SSOT.md（GT01-GT10 全文）
        docs/platform/COMPASS_711_TEMPLATE_SSOT.md（711 属引擎执行器域，本 guard 不外推 711）
  铁律: GT10 文档=实体 | GT09 自描述头须指向真实测试锚点 | GT01 提醒失败也要出声
  入口: PostToolUse(Edit/Write) → 出口: stderr 提醒 + logs/gt_selfdesc_hint.jsonl 留痕
  测试: tests/governance/test_discipline_enforcement.py::TestGtSelfDescGuard

设计要点（为什么是提醒式而非阻断）：
  ADR-0383 实测过：挂在不可阻断时机却 exit 2 的守卫＝制造假断言（search-depth-guard 旧病灶）。
  本 guard 挂 PostToolUse（文件已写完），**结构上无法阻断**，因此一律 exit 0，只做提醒与留痕；
  真正的强约束由 tests/hooks/test_guard_wiring_contract.py 与 pre-commit 承担。

适用域（治理仓主体，增量生效——只看本次被改的文件）：
  .qoder/hooks/ · scripts/hooks/ · scripts/governance/ · utils/
豁免：config/gt_selfdesc_exemptions.json（显式登记，不静默跳过）
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path
# Windows 管道/PowerShell 重定向下 stdout 回落 GBK，打印 ✅/❌/🔒/↔ 等字符即 UnicodeEncodeError；
# 本脚本判成败只信退出码 → 崩溃会把全绿伪装成失败（家规先例: safe_stage.py / hook_health.py /
# check_code_norms.py）。自含导入 + 异常不抛：补保护绝不反碎宿主脚本。
try:
    import sys as _siqqis_guard_sys
    for _siqqis_guard_s in (_siqqis_guard_sys.stdout, _siqqis_guard_sys.stderr):
        if hasattr(_siqqis_guard_s, "reconfigure"):
            _siqqis_guard_s.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

BASE_DIR = Path(__file__).resolve().parent.parent.parent
HINT_LOG = BASE_DIR / "logs" / "gt_selfdesc_hint.jsonl"
EXEMPT_FILE = BASE_DIR / "config" / "gt_selfdesc_exemptions.json"

# 治理域前缀（GT 自描述头适用范围）
GOVERNANCE_PREFIXES = (
    ".qoder/hooks/",
    "scripts/hooks/",
    "scripts/governance/",
    "utils/",
)

MARKER = "#GT"
HEAD_SCAN_CHARS = 1800


def _extract_file_path(payload: dict) -> str:
    for key in ("file_path", "filePath", "path", "filename"):
        v = payload.get(key)
        if isinstance(v, str) and v.strip():
            return v.strip()
    for field in ("tool_input", "toolInput", "input", "arguments"):
        nested = payload.get(field)
        if isinstance(nested, dict):
            for key in ("file_path", "filePath", "path", "filename"):
                v = nested.get(key)
                if isinstance(v, str) and v.strip():
                    return v.strip()
    return ""


def _to_repo_relative(raw: str) -> str:
    p = str(raw or "").replace("\\", "/")
    if not p:
        return ""
    try:
        ap = Path(p)
        if ap.is_absolute():
            rel = ap.resolve().relative_to(BASE_DIR.resolve())
            return str(rel).replace("\\", "/")
    except (ValueError, OSError):
        pass
    while p.startswith("./"):
        p = p[2:]
    return p


def _load_exemptions() -> list:
    """读豁免清单。支持两种形态（GT10 文档=实体，不得让格式差异静默失效）：
      {"exemptions": [{"path": ..., "reason": ...}]}  ← 当前 SSOT 形态（带 reason）
      {"exemptions": ["path/a.py", ...]}              ← 简形
    """
    if not EXEMPT_FILE.exists():
        return []
    try:
        data = json.loads(EXEMPT_FILE.read_text(encoding="utf-8"))
        items = data.get("exemptions") if isinstance(data, dict) else data
        out = []
        for x in (items or []):
            if isinstance(x, dict):
                p = x.get("path") or x.get("file")
                if isinstance(p, str) and p.strip():
                    out.append(p.strip())
            elif isinstance(x, str) and x.strip():
                out.append(x.strip())
        return out
    except (OSError, json.JSONDecodeError) as e:
        sys.stderr.write(f"[gt-selfdesc-guard] WARNING: 豁免清单读取失败 {e}（按空豁免处理）\n")
        return []


def _is_exempt(rel: str, exemptions: list) -> bool:
    return any(rel == e or rel.startswith(e.rstrip("/") + "/") for e in exemptions if e)


def _log_hint(record: dict) -> None:
    try:
        HINT_LOG.parent.mkdir(parents=True, exist_ok=True)
        with HINT_LOG.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
    except OSError as e:  # GT01：留痕失败要出声
        sys.stderr.write(f"[gt-selfdesc-guard] WARNING: 提醒留痕写入失败 {e}\n")


def _already_hinted(rel: str) -> bool:
    """存量宽限：同一文件只提醒一次（首次必提醒 + 留痕，之后不刷屏）。

    为什么不靠豁免清单：治理域存量 300+ 文件均无 `#GT` 头，逐次提醒会淹没真信号；
    而 blanket 豁免又等于静默跳过（违 GT07）。故采「首次提醒 + 日志去重」：
    存量文件被改时一定会被提醒一次并留痕，实质性改动时顺手补头即可渐进收敛。
    """
    if not HINT_LOG.exists():
        return False
    try:
        with HINT_LOG.open("r", encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if not line or rel not in line:
                    continue
                try:
                    if json.loads(line).get("file") == rel:
                        return True
                except json.JSONDecodeError:
                    continue
    except OSError:
        return False
    return False


def main() -> None:
    raw = ""
    payload: dict = {}
    try:
        raw = sys.stdin.read()
        if raw.strip():
            payload = json.loads(raw)
    except Exception:
        payload = {}

    rel = _to_repo_relative(_extract_file_path(payload))
    if not rel or not rel.endswith(".py"):
        sys.exit(0)
    if not rel.startswith(GOVERNANCE_PREFIXES):
        sys.exit(0)
    if _is_exempt(rel, _load_exemptions()):
        sys.exit(0)

    target = BASE_DIR / rel
    if not target.exists():
        sys.exit(0)  # 删除类操作，不适用

    try:
        head = target.read_text(encoding="utf-8", errors="replace")[:HEAD_SCAN_CHARS]
    except OSError as e:
        sys.stderr.write(f"[gt-selfdesc-guard] WARNING: 读取失败 {rel}: {e}\n")
        sys.exit(0)

    if MARKER in head:
        sys.exit(0)

    if _already_hinted(rel):
        sys.exit(0)  # 已提醒过且已留痕，不刷屏（非静默豁免：首次必出声）

    note = (
        f"📐 [GT 自描述提醒] {rel} 属治理域但缺 `{MARKER}` 自描述头（ADR-0384 E7 / GT10）。\n"
        f"   建议补精简版（仿 711 §3，但用 GT 铁律编号）：\n"
        f'     """\n'
        f"     #GT <模块名> | <职责一句话> | <ADR/SSOT 编号>\n"
        f"       SSOT: docs/platform/GOVERNANCE_IRON_RULES_GT_SSOT.md\n"
        f"       铁律: GT0x ...\n"
        f"       入口: <调用方> → 出口: <产物/消费者>\n"
        f"       测试: tests/<域>/test_<模块>.py\n"
        f'     """\n'
        f"   本提醒**不阻断**（PostToolUse 时文件已写完）；强约束见 tests/hooks/test_guard_wiring_contract.py。\n"
        f"   若该文件确不应纳入 GT 规范，请登记到 config/gt_selfdesc_exemptions.json（显式豁免，不静默跳过）。"
    )
    sys.stderr.write(note + "\n")
    _log_hint({
        "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "file": rel,
        "reason": "missing_gt_selfdesc_header",
        "action": "advisory_only",
        "session_id": os.environ.get("DWS_SESSION", "unknown"),
    })
    sys.exit(0)


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception as exc:
        sys.stderr.write(f"[gt-selfdesc-guard] internal error (fail-open): {exc}\n")
        sys.exit(0)
