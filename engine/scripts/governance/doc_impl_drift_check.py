#!/usr/bin/env python3
"""doc_impl_drift_check.py — 文案与实现漂移专项机检。

为什么需要：本仓已实撞三次同族病灶，且都靠人肉撞见而非机检发现——
  ①漏斗守卫 docstring 称 L3 搜索限 2 次，代码实为 `>= 4`；
  ②投影器拒绝文案明写「或显式使用 --force」，而该分支无条件 raise 根本不读 force；
  ③apply 与 check 对同一目标口径分裂（apply 说未变、check 说漂移）。
共同形状：**文案承诺的与代码做的不一致**。文案是模型与人读的第一手依据，
它错了比代码错了更贵——因为读者会照文案行动。

设计取向：**显式契约表锁恒式，不做通用猜测**。
通用「从 docstring 抽数字再找代码阈值」会大量假阳性（同一文件多个阈值、
文案讲的是别的工具、数字是版本号而非阈值），假阳性会让人把机检关掉，
那比没有机检更糟。故每条契约由人显式登记 claim/code 两侧正则，机检只负责恒式比对。

三态与防伪绿：
  · 契约表缺失/空表/形状错 → INPUT_BAD 退 2（空表会令判据全过＝假绿）
  · 文件缺失或正则失配 → INPUT_BAD 退 2（**量具看不见对象时不得报绿**）
  · active 契约不符 → 退 1
  · open_pending_adjudication 契约不符 → 如实报 OPEN，不阻断
    （已知待裁项不为凑绿判绿，也不拿它挡住开发；裁决后改 active）

用法：
  python scripts/governance/doc_impl_drift_check.py
  python scripts/governance/doc_impl_drift_check.py --json
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

for _s in (sys.stdout, sys.stderr):
    if hasattr(_s, "reconfigure"):
        _s.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parents[2]
CONTRACTS_PATH = ROOT / "config" / "doc_impl_drift_contracts.json"
SCHEMA = "siqqis_core.doc_impl_drift_contracts.v1"
INPUT_BAD = 2
OPEN_STATUS = "open_pending_adjudication"


def load_contracts() -> tuple[list[dict], str]:
    if not CONTRACTS_PATH.is_file():
        return [], f"契约表不存在: {CONTRACTS_PATH}"
    try:
        data = json.loads(CONTRACTS_PATH.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as e:
        return [], f"契约表解析失败: {type(e).__name__}"
    if str(data.get("schema") or "") != SCHEMA:
        return [], f"契约表 schema={data.get('schema')!r} ≠ {SCHEMA}"
    cs = data.get("contracts")
    if not isinstance(cs, list) or not cs:
        return [], "契约表为空 → 判据会全过＝假绿，拒用"
    return [c for c in cs if isinstance(c, dict)], ""


def _first_group(pattern: str, text: str) -> str | None:
    m = re.search(pattern, text)
    if not m:
        return None
    return m.group(1) if m.groups() else m.group(0)


def evaluate(c: dict) -> dict:
    """返回 {id, state, detail}。state ∈ pass / fail / open / input_bad。"""
    cid = str(c.get("id") or "?")
    rel = str(c.get("file") or "")
    p = ROOT / rel
    if not rel or not p.is_file():
        return {"id": cid, "state": "input_bad", "detail": f"被测文件不在盘: {rel}（量具看不见对象）"}
    text = p.read_text(encoding="utf-8", errors="replace")
    kind = c.get("kind")
    status = c.get("status") or "active"

    if kind == "numeric_claim":
        claim = _first_group(str(c.get("claim_pattern") or ""), text)
        code = _first_group(str(c.get("code_pattern") or ""), text)
        if claim is None:
            return {"id": cid, "state": "input_bad",
                    "detail": f"文案侧正则失配（{c.get('claim_label')}）→ 不得报绿"}
        if code is None:
            return {"id": cid, "state": "input_bad",
                    "detail": f"代码侧正则失配（{c.get('code_label')}）→ 不得报绿"}
        if claim == code:
            return {"id": cid, "state": "pass", "detail": f"{c.get('claim_label')}={claim} ≡ {c.get('code_label')}={code}"}
        detail = f"{c.get('claim_label')}={claim} ≠ {c.get('code_label')}={code}"
        return {"id": cid, "state": "open" if status == OPEN_STATUS else "fail", "detail": detail}

    if kind == "code_pattern":
        pat = str(c.get("code_pattern") or "")
        if not pat:
            return {"id": cid, "state": "input_bad", "detail": "契约缺 code_pattern"}
        if re.search(pat, text):
            return {"id": cid, "state": "pass", "detail": f"{c.get('code_label')} 在位"}
        return {"id": cid, "state": "open" if status == OPEN_STATUS else "fail",
                "detail": f"{c.get('code_label')} 缺失（实现回退或文案承诺未兑现）"}

    if kind == "code_absent_pattern":
        pat = str(c.get("code_pattern") or "")
        if not pat:
            return {"id": cid, "state": "input_bad", "detail": "契约缺 code_pattern"}
        hit = re.search(pat, text)
        if hit is None:
            return {"id": cid, "state": "pass", "detail": f"{c.get('code_label')} 干净（未出现禁止模式）"}
        return {"id": cid, "state": "open" if status == OPEN_STATUS else "fail",
                "detail": f"{c.get('code_label')} 出现禁止模式: {hit.group(0)[:60]!r}"}

    return {"id": cid, "state": "input_bad", "detail": f"未知契约 kind={kind!r}"}


def run() -> tuple[int, list[dict]]:
    cs, err = load_contracts()
    if err:
        return INPUT_BAD, [{"id": "(table)", "state": "input_bad", "detail": err}]
    results = [evaluate(c) for c in cs]
    for c, r in zip(cs, results):
        r["file"] = c.get("file")
        r["note"] = c.get("note", "")
    if any(r["state"] == "input_bad" for r in results):
        return INPUT_BAD, results
    if any(r["state"] == "fail" for r in results):
        return 1, results
    return 0, results


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="文案与实现漂移专项机检（显式契约表锁恒式）")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    rc, results = run()
    if args.json:
        print(json.dumps({"rc": rc, "results": results}, ensure_ascii=False, indent=2))
        return rc
    counts = {s: sum(1 for r in results if r["state"] == s) for s in ("pass", "fail", "open", "input_bad")}
    print(f"[drift] 契约 {len(results)} 条｜pass={counts['pass']} fail={counts['fail']} "
          f"open={counts['open']} input_bad={counts['input_bad']}")
    for r in results:
        tag = {"pass": "PASS", "fail": "FAIL", "open": "OPEN", "input_bad": "INPUT_BAD"}[r["state"]]
        print(f"  [{tag}] {r['id']} {r.get('file', '')}: {r['detail']}")
        if r["state"] in ("fail", "open") and r.get("note"):
            print(f"         处置: {r['note']}")
    print(f"[drift] 结果: {'通过' if rc == 0 else ('INPUT_BAD' if rc == INPUT_BAD else '有 active 契约不符')}")
    return rc


if __name__ == "__main__":
    sys.exit(main())