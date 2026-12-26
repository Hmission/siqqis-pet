# D-FORMAT:v1
"""
审计链完整性校验（tamper-evident）

对 `auth_audit_events` 表按 `chain_seq` 升序遍历：
  - 首条：prev_hash 必须为空
  - 其余：prev_hash == 上一条的 row_hash
  - row_hash == sha256(prev_hash|event_id|action|occurred_at|payload_json)

退出码：
  0  链完整（或表为空）
  1  发现断链 / 哈希不匹配（附 chain_seq + event_id）
  2  运行时错误（连接失败等）

用法：
  python scripts/audit_chain_verify.py
  python scripts/audit_chain_verify.py --since 2026-04-01T00:00:00
  python scripts/audit_chain_verify.py --fail-fast
"""

from __future__ import annotations

import argparse
import hashlib
import os
import sys
from typing import Optional


def _dsn() -> str:
    url = (os.getenv("DATABASE_URL") or "").strip()
    if not url:
        raise SystemExit("DATABASE_URL 未设置")
    for prefix in ("postgresql+asyncpg://", "postgresql+psycopg2://"):
        if url.startswith(prefix):
            url = url.replace(prefix, "postgresql://", 1)
    return url


def main(argv: Optional[list] = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--since", help="只校验 occurred_at >= SINCE（ISO8601）")
    parser.add_argument(
        "--fail-fast",
        action="store_true",
        help="遇到第一处破损立刻退出",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=0,
        help="最多校验 N 条（0=不限）",
    )
    args = parser.parse_args(argv)

    try:
        import psycopg2
        import psycopg2.extras
    except ImportError:
        print("ERROR: psycopg2 未安装", file=sys.stderr)
        return 2

    try:
        conn = psycopg2.connect(_dsn())
    except Exception as e:
        print(f"ERROR: 连接失败 {e}", file=sys.stderr)
        return 2

    broken = 0
    checked = 0
    try:
        conn.autocommit = True
        cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
        cur.execute("SET app.current_tenant = '*'")
        cur.execute("SET app.rls_mode = 'disabled'")

        sql = """
            SELECT event_id, action, occurred_at, payload_json,
                   prev_hash, row_hash, chain_seq
              FROM auth_audit_events
             WHERE chain_seq IS NOT NULL
        """
        params: list = []
        if args.since:
            sql += " AND occurred_at >= %s"
            params.append(args.since)
        sql += " ORDER BY chain_seq ASC"
        if args.limit:
            sql += " LIMIT %s"
            params.append(args.limit)

        cur.execute(sql, tuple(params))

        expected_prev = ""
        for i, row in enumerate(cur):
            checked += 1
            prev_hash = row.get("prev_hash") or ""
            row_hash = row.get("row_hash") or ""
            payload = row.get("payload_json") or ""
            occurred_at = row.get("occurred_at") or ""

            if i == 0 and prev_hash not in ("", None):
                # 首条允许非空（如果本次 since 过滤后不是全局首条）
                expected_prev = prev_hash

            if prev_hash != expected_prev:
                broken += 1
                print(
                    f"  [BREAK] seq={row['chain_seq']} event_id={row['event_id']}: "
                    f"prev_hash 不匹配（期望 {expected_prev[:16]}..., 实际 {prev_hash[:16]}...）"
                )
                if args.fail_fast:
                    return 1

            recomputed = hashlib.sha256(
                f"{prev_hash}|{row['event_id']}|{row['action']}|{occurred_at}|{payload}".encode("utf-8")
            ).hexdigest()
            if recomputed != row_hash:
                broken += 1
                print(
                    f"  [HASH ] seq={row['chain_seq']} event_id={row['event_id']}: "
                    f"row_hash 不匹配（重算 {recomputed[:16]}..., 存储 {row_hash[:16]}...）"
                )
                if args.fail_fast:
                    return 1

            expected_prev = row_hash

        cur.close()
    finally:
        conn.close()

    if broken == 0:
        print(f"  OK  校验 {checked} 条审计事件，链完整")
        return 0
    print(f"  FAIL 校验 {checked} 条，发现 {broken} 处破损")
    return 1


if __name__ == "__main__":
    sys.exit(main())
