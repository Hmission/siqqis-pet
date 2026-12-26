"""
check_nginx_sse_buffering.py
============================
Wave 5 一致性检查：验证 nginx.conf 中所有 SSE/流式端点都已配置 proxy_buffering off。

检查规则：
- 以下 location 块必须包含 proxy_buffering off：
    /api/tasks/         (SSE stream/events endpoint)
    /api/video-tasks/   (流式/下载 endpoint)
- proxy_read_timeout 应 ≥ 600s（SSE 长连接需要）

用法：
    cd <业务仓>
    python scripts/governance/check_nginx_sse_buffering.py

退出码：0 = 通过，1 = 有违规
"""
import re
import sys
from pathlib import Path

NGINX_CONF = Path(__file__).resolve().parents[2] / "nginx" / "nginx.conf"

# (location_prefix, required_directives, min_timeout_seconds)
REQUIRED_RULES = [
    ("/api/tasks/", ["proxy_buffering off", "proxy_cache off"], 3600),
    ("/api/video-tasks/", ["proxy_buffering off", "proxy_cache off"], 600),
]


def parse_location_blocks(conf_text: str) -> dict[str, str]:
    """提取 location 块内容，返回 {prefix: block_body}"""
    blocks: dict[str, str] = {}
    pattern = re.compile(r"location\s+([\S]+)\s*\{([^{}]*)\}", re.MULTILINE)
    for m in pattern.finditer(conf_text):
        prefix = m.group(1).strip()
        body = m.group(2)
        blocks[prefix] = body
    return blocks


def parse_timeout_seconds(value: str) -> int:
    """把 '3600s' / '60m' / '1h' 转成秒数"""
    value = value.strip().lower().rstrip(";")
    if value.endswith("h"):
        return int(value[:-1]) * 3600
    if value.endswith("m"):
        return int(value[:-1]) * 60
    if value.endswith("s"):
        return int(value[:-1])
    return int(value)


def check() -> list[str]:
    if not NGINX_CONF.exists():
        return [f"NGINX conf 不存在: {NGINX_CONF}"]

    conf_text = NGINX_CONF.read_text(encoding="utf-8")
    blocks = parse_location_blocks(conf_text)
    violations: list[str] = []

    for prefix, required_directives, min_timeout in REQUIRED_RULES:
        body = blocks.get(prefix)
        if body is None:
            violations.append(f"[MISSING] location '{prefix}' 块未找到")
            continue

        for directive in required_directives:
            if directive not in body:
                violations.append(f"[MISSING_DIRECTIVE] location '{prefix}' 缺少: {directive}")

        timeout_match = re.search(r"proxy_read_timeout\s+(\S+)", body)
        if timeout_match:
            try:
                actual_secs = parse_timeout_seconds(timeout_match.group(1))
                if actual_secs < min_timeout:
                    violations.append(
                        f"[TIMEOUT_TOO_SHORT] location '{prefix}' proxy_read_timeout={actual_secs}s < {min_timeout}s"
                    )
            except ValueError:
                violations.append(
                    f"[TIMEOUT_PARSE_ERROR] location '{prefix}' proxy_read_timeout 值无法解析: {timeout_match.group(1)}"
                )
        else:
            violations.append(f"[MISSING_DIRECTIVE] location '{prefix}' 缺少: proxy_read_timeout")

    return violations


def main() -> int:
    violations = check()
    if not violations:
        print("[OK] nginx SSE buffering 检查通过：所有关键 location 块配置正确。")
        return 0
    print("[FAIL] nginx SSE buffering 检查发现违规：")
    for v in violations:
        print(f"  {v}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
