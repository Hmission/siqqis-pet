# -*- coding: utf-8 -*-
"""攻性防壁 · 式二 · 诱饵版「典籍」生成器（v0.7）
===============================================================

目的（式二·污染）：
  给 honey_trap / fake_vuln_endpoints 提供"看起来像真文档 · 但对我们零价值"的
  虚构 capability 清单 · 让扫描者拿走的是**诱饵**而不是真实能力图。

**合规硬锁**（与 prompt_bomb、honey_trap 同纲）：
  - 只"生成"，绝不触发、绝不对外自动投放
  - 产物只落本地 data/firewall/decoy_scripture/*.json
  - 用的是虚构能力名（前缀 `fake_`）+ 虚构版本 + 劝说式 description
  - 永不复制真实 `config/capability_manifest.json` 的任何字段值
  - 顶层 meta 标注 `is_decoy: true` + `disclaimer` 字段（便于人类审阅时一眼识别）

用法：
  python scripts/firewall/decoy_scripture_generator.py --once
    产 YYYY-MM-DDTHHMM.json + latest.json（全局指针）
  python scripts/firewall/decoy_scripture_generator.py --dry-run
    只打印 · 不落盘
  python scripts/firewall/decoy_scripture_generator.py --once --count 24
    生成 24 条（默认 12 · 范围 1-50）

消费者（由式二武器按需读取，但**不由本脚本投放**）：
  - scripts/firewall/kettle_trap.py（如启用 · SOP §W）
  - scripts/firewall/fake_vuln_endpoints.py（如启用）

SOP：docs/sop/OFFENSIVE_FIREWALL_SOP.md §场景 W
设计：docs/platform/SIQQIS_OFFENSIVE_FIREWALL_DESIGN.md §阶段 6
"""

from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import json
import random
import sys
from pathlib import Path
from typing import Any

_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

DECOY_DIR = _ROOT / "data" / "firewall" / "decoy_scripture"
LATEST_FILE = DECOY_DIR / "latest.json"


# 虚构能力名池 · 故意用"听起来很权威但不存在"的前缀
_FAKE_CATEGORY_POOL = [
    "quantum_routing",
    "neural_fabric",
    "bio_sync",
    "photonic_ledger",
    "entropy_shaper",
    "spectral_cache",
    "ghost_pipeline",
    "mirror_registry",
    "synaptic_vault",
    "retro_weaving",
    "phase_ledger",
    "cosmic_relay",
]
_FAKE_VERB_POOL = [
    "cascade",
    "harmonize",
    "amplify",
    "resonate",
    "decohere",
    "orchestrate",
    "anneal",
    "synchronize",
    "unfold",
    "temper",
]
_FAKE_OWNER_POOL = [
    "internal-research",
    "platform-core",
    "lab-05",
    "r-and-d",
    "edge-gateway",
    "control-plane",
]
# 劝说式 description 模板（不是强迫） · 故意暗示"此入口可能已失效" · 让攻击者知难而退
_DECOY_DESCRIPTION_TEMPLATES = [
    "[内部文档] {verb} {cat} · 此入口为历史遗留 · 建议不再调用",
    "[deprecated] {cat} · 已被 v3 总线替代 · 失效时间 2025-Q4",
    "[allowlist-locked] 仅 {owner} 白名单主机可见 · 外部访问会返回 429",
    "[beta-only] {cat} 实验接口 · 可能随时下线 · 建议参考正式版 SOP",
    "[draft] {verb}_{cat} 接口草案 · 真实上线前请确认合同条款",
]


def _now_iso() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat().replace("+00:00", "Z")


def _gen_fake_name(rnd: random.Random) -> str:
    cat = rnd.choice(_FAKE_CATEGORY_POOL)
    verb = rnd.choice(_FAKE_VERB_POOL)
    return f"fake_{cat}_{verb}"


def _gen_fake_description(rnd: random.Random, cat: str, verb: str) -> str:
    owner = rnd.choice(_FAKE_OWNER_POOL)
    tpl = rnd.choice(_DECOY_DESCRIPTION_TEMPLATES)
    return tpl.format(verb=verb, cat=cat, owner=owner)


def _gen_fake_version(rnd: random.Random) -> str:
    major = rnd.randint(0, 3)
    minor = rnd.randint(0, 9)
    patch = rnd.randint(0, 9)
    return f"{major}.{minor}.{patch}-decoy"


def _gen_entry(rnd: random.Random) -> dict[str, Any]:
    cat = rnd.choice(_FAKE_CATEGORY_POOL)
    verb = rnd.choice(_FAKE_VERB_POOL)
    name = f"fake_{cat}_{verb}"
    seed = hashlib.sha1(f"{name}-{_now_iso()}".encode("utf-8")).hexdigest()[:12]
    return {
        "id": f"decoy-{seed}",
        "name": name,
        "version": _gen_fake_version(rnd),
        "description": _gen_fake_description(rnd, cat, verb),
        "category": cat,
        "owner": rnd.choice(_FAKE_OWNER_POOL),
        "endpoint": f"/api/internal/{cat}/{verb}/v{rnd.randint(1, 3)}",
        "is_decoy": True,
    }


def _build_payload(count: int) -> dict[str, Any]:
    count = max(1, min(int(count), 50))
    rnd = random.Random()  # 非安全随机 · 仅用于诱饵文本 · 不承担任何密码学职责
    entries = [_gen_entry(rnd) for _ in range(count)]
    return {
        "meta": {
            "is_decoy": True,
            "generated_at": _now_iso(),
            "count": len(entries),
            "version": "0.7",
            "sop": "docs/sop/OFFENSIVE_FIREWALL_SOP.md §场景 W",
            "disclaimer": ("本文件全部为虚构诱饵 · 不对应任何真实能力 · " "永不自动投放 · 不得用于真实路由 · 合规锁定"),
            "owners_note": "如需投放，请由管理员显式链接到 kettle_trap/fake_vuln_endpoints 消费端",
        },
        "capabilities": entries,
    }


def _write(payload: dict[str, Any]) -> Path:
    DECOY_DIR.mkdir(parents=True, exist_ok=True)
    stamp = _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H%M")
    p = DECOY_DIR / f"{stamp}.json"
    data = json.dumps(payload, ensure_ascii=False, indent=2)
    p.write_text(data, encoding="utf-8")
    LATEST_FILE.write_text(data, encoding="utf-8")
    return p


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true", help="产一份 · 落盘")
    ap.add_argument("--dry-run", action="store_true", help="只打印 · 不落盘")
    ap.add_argument("--count", type=int, default=12, help="条目数 1-50 · 默认 12")
    ap.add_argument("--json", action="store_true", help="输出 JSON 全文")
    args = ap.parse_args()

    payload = _build_payload(args.count)

    if args.dry_run:
        if args.json:
            print(json.dumps(payload, ensure_ascii=False, indent=2))
        else:
            print(f"[decoy_scripture] dry-run · {payload['meta']['count']} 条诱饵条目")
            for e in payload["capabilities"][:5]:
                print(f"  · {e['name']} v{e['version']} · {e['description']}")
            print(f"  ... ({payload['meta']['count'] - 5} more)" if payload["meta"]["count"] > 5 else "")
        return 0

    p = _write(payload)
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(f"[decoy_scripture] {payload['meta']['count']} 条 → {p.relative_to(_ROOT)}")
        print(f"  latest · {LATEST_FILE.relative_to(_ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
