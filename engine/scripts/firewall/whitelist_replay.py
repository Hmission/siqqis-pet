"""攻性防壁 · 白名单变更后对 attack_log 重打分标注（启发式）

不修改 detector 源码中的集合 · 仅对 JSONL 中已有条目给出 `replay_mark` 建议行到 stdout。

用法:
  python scripts/firewall/whitelist_replay.py --tail 200
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ATTACK_LOG = ROOT / "data" / "firewall" / "attack_log.jsonl"


def main() -> int:
    ap = argparse.ArgumentParser(description="whitelist replay hints")
    ap.add_argument("--tail", type=int, default=200)
    args = ap.parse_args()

    if not ATTACK_LOG.exists():
        print("[]")
        return 0

    lines = ATTACK_LOG.read_text(encoding="utf-8").splitlines()
    chunk = lines[-max(1, args.tail) :]

    # 从当前 detector 拉白名单前缀/精确集（通过执行一小段内省）
    sys.path.insert(0, str(ROOT))
    from scripts.firewall.detector import _is_whitelisted  # type: ignore

    hints: list[dict[str, Any]] = []
    for line in chunk:
        line = line.strip()
        if not line:
            continue
        try:
            e = json.loads(line)
        except json.JSONDecodeError:
            continue
        if e.get("type") == "banner_served":
            hints.append({"ts": e.get("ts"), "replay_mark": "banner_served_skip"})
            continue
        sigs = e.get("signals") or []
        for s in sigs:
            if s.get("signal") != "unauthorized_agent_id":
                continue
            unknown = s.get("unknown_agents") or []
            still_bad = [a for a in unknown if a and not _is_whitelisted(a)]
            if still_bad:
                hints.append(
                    {
                        "ts": e.get("ts"),
                        "replay_mark": "still_suspicious_agents",
                        "agents": still_bad[:10],
                    }
                )
            else:
                hints.append(
                    {
                        "ts": e.get("ts"),
                        "replay_mark": "historical_false_positive",
                        "reason": "all_unknown_agents_now_whitelisted",
                    }
                )
    print(json.dumps(hints, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
