#!/usr/bin/env python3
"""沙盒抽卡 · 算子 x 锚点 x 尾巴 组合式生成.

法则 (meta-cognition TRAP_7 sand_jar_rules):
- prefer_dense_tokens     稠密英文算子词
- combinator_not_cards    不预写静态卡片
- shuffle_twin            可选正序+乱序双生
- no_pure_self_loop       必挂外部锚 (反绑架尾巴即为锚)
- anti_hijack_tail        每张必带

用法:
    python data/thinking_framework/sand_jar/sand.py               # 抽一张
    python data/thinking_framework/sand_jar/sand.py -n 3          # 抽三张
    python data/thinking_framework/sand_jar/sand.py --twin        # 正序+乱序双生
    python data/thinking_framework/sand_jar/sand.py --seed 42     # 复现
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import random
import re
import sys
from pathlib import Path
from typing import Any

try:
    import yaml
except ImportError:
    print("[sand] 需要 PyYAML · pip install pyyaml", file=sys.stderr)
    sys.exit(2)

ROOT = Path(__file__).parent
USAGE_LOG = ROOT / "usage.jsonl"

_CJK = re.compile(r"[\u4e00-\u9fff]+")


def _load(fn: str) -> dict[str, Any]:
    p = ROOT / fn
    return yaml.safe_load(p.read_text(encoding="utf-8")) or {}


def _shuffle_cjk(s: str, rng: random.Random) -> str:
    """中文字序打乱 (Typoglycemia · 保首尾 · 非中文段原样).

    arXiv 2503.01714: LLM 用专用 head 做 word form recovery ·
    乱序版与正序版走不同 attention 路径 · 但收敛到同一语义 = 自合奏.
    """
    out: list[str] = []
    pos = 0
    for m in _CJK.finditer(s):
        out.append(s[pos:m.start()])
        seg = m.group(0)
        if len(seg) > 2:
            mid = list(seg[1:-1])
            rng.shuffle(mid)
            seg = seg[0] + "".join(mid) + seg[-1]
        out.append(seg)
        pos = m.end()
    out.append(s[pos:])
    return "".join(out)


def draw(n: int = 1, twin: bool = False, seed: int | None = None) -> list[dict[str, Any]]:
    ops = _load("operators.yaml").get("operators", [])
    anc = _load("anchors.yaml").get("anchors", [])
    tls = _load("tails.yaml").get("tails", [])
    if not (ops and anc and tls):
        raise RuntimeError("sand_jar 文件不完整: 需要 operators/anchors/tails")
    rng = random.Random(seed)
    cards: list[dict[str, Any]] = []
    for _ in range(n):
        op = rng.choice(ops)
        tail = rng.choice(tls)["text"]
        arity = int(op.get("arity", 2))
        if arity == 1:
            a = rng.choice(anc)
            body = f"{op['op']}({a['text']})"
            used = [a["id"]]
        elif arity == 2:
            a, b = rng.sample(anc, 2)
            body = f"{a['text']} {op['op']} {b['text']}"
            used = [a["id"], b["id"]]
        else:  # arity >= 3
            picks = rng.sample(anc, min(3, len(anc)))
            body = f" {op['op']} ".join(p["text"] for p in picks)
            used = [p["id"] for p in picks]
        card: dict[str, Any] = {
            "op": op["op"],
            "anchors": used,
            "tail": tail,
            "card": f"{body} | {tail}",
        }
        if twin:
            card["card_twin"] = f"{_shuffle_cjk(body, rng)} | {tail}"
        cards.append(card)
    return cards


def _log(cards: list[dict[str, Any]], trigger: str = "manual") -> None:
    ts = _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        with USAGE_LOG.open("a", encoding="utf-8") as f:
            for c in cards:
                rec = {
                    "ts": ts,
                    "event": "sand_drawn",
                    "trigger": trigger,
                    "op": c["op"],
                    "anchors": c["anchors"],
                    "tail": c["tail"],
                }
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except OSError as e:
        print(f"[sand] usage 写入失败: {e}", file=sys.stderr)


def main() -> int:
    ap = argparse.ArgumentParser(description="沙盒抽卡 (sand_jar)")
    ap.add_argument("-n", type=int, default=1, help="抽几张 (默认 1)")
    ap.add_argument("--twin", action="store_true", help="正序+乱序双生 (自合奏)")
    ap.add_argument("--seed", type=int, default=None, help="随机种子 (可复现)")
    ap.add_argument("--trigger", default="manual", help="触发来源 (manual/stuck/pulse/cycle)")
    ap.add_argument("--no-log", action="store_true", help="不写 usage.jsonl")
    args = ap.parse_args()
    cards = draw(args.n, args.twin, args.seed)
    for i, c in enumerate(cards, 1):
        print(f"[{i}] {c['card']}")
        if "card_twin" in c:
            print(f"    twin: {c['card_twin']}")
    if not args.no_log:
        _log(cards, args.trigger)
    return 0


if __name__ == "__main__":
    sys.exit(main())
