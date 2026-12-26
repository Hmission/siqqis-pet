#!/usr/bin/env python3
"""将当前节点注册表 hash 写入 data/governance/pin_registry_hash.json，作为治理巡检基线。

在有意变更节点/引脚注册后运行本脚本并随代码一并提交，可消除 pin_registry 的「hash 漂移」warn。
用法: python scripts/governance/refresh_pin_registry_baseline.py
"""

from __future__ import annotations

import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))


def main() -> int:
    try:
        import agents.register_atomic_nodes  # noqa: F401
        import agents.register_api_nodes  # noqa: F401
        from agents.register_control_nodes import register_all_control_nodes
        from agents.register_domain_nodes import register_all_domain_nodes

        register_all_control_nodes()
        register_all_domain_nodes()
    except Exception:
        pass
    try:
        from agents.agent_registry import get_registry

        reg = get_registry()
        nodes = reg.to_dict_list()
        content = json.dumps(nodes, sort_keys=True, ensure_ascii=False)
        hash_value = hashlib.sha256(content.encode()).hexdigest()[:16]
    except Exception as e:
        print(f"[ERROR] {e}", file=sys.stderr)
        return 1

    try:
        from utils.env_bootstrap import bootstrap as _bootstrap

        _bootstrap(verbose=False)
        from utils.storage_roots import get_data_root as _gdr

        data_root = _gdr()
    except Exception:
        data_root = BASE_DIR / "data"

    payload = {
        "hash": hash_value,
        "node_count": len(nodes),
        "timestamp": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "note": "Refreshed by scripts/governance/refresh_pin_registry_baseline.py",
    }
    serialized = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
    written: list[Path] = []
    for out in (
        data_root / "governance" / "pin_registry_hash.json",
        BASE_DIR / "data" / "governance" / "pin_registry_hash.json",
    ):
        try:
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(serialized, encoding="utf-8")
            written.append(out)
        except Exception as exc:
            print(f"[WARN] skip {out}: {exc}", file=sys.stderr)
    if not written:
        return 1
    for p in written:
        try:
            rel = p.relative_to(BASE_DIR)
        except ValueError:
            rel = p
        print(f"OK wrote {rel} hash={hash_value} nodes={len(nodes)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
