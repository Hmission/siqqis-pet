"""攻性防壁 · 武器 5 · 瓮城登记器 v0.1

对应 `docs/platform/SIQQIS_HONEY_TRAP_ARSENAL.md` §2 武器 5。

职责：
  - 接收来自 honey_trap_endpoint（瓮城入口）的触陷事件
  - 做最小熵分析：IP / UA / 时序 / 请求指纹
  - 写入 `data/firewall/honey_trap_catches.jsonl`
  - 联动 `adversary_fingerprint.record()` · 给对手建指纹档

本模块是**纯登记 + 分析** · 不负责返回响应（响应由 endpoint 决定）。
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
CATCH_LOG = ROOT / "data" / "firewall" / "honey_trap_catches.jsonl"

_AI_UA_HINTS = [
    "gpt",
    "claude",
    "gemini",
    "llama",
    "qwen",
    "cohere",
    "perplexity",
    "bot",
    "crawler",
    "spider",
    "scrap",
    "agent",
    "headless",
    "playwright",
    "puppeteer",
    "chatgpt-user",
    "openai",
    "anthropic",
    "google-extended",
    "ccbot",
    "bytespider",
    "applebot",
    "mistral",
    "yandex",
]


def _now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat().replace("+00:00", "Z")


def _classify_ua(ua: str) -> tuple[str, list[str]]:
    """极简 UA 分类 · 返回 (class, matched_hints)"""
    if not ua:
        return ("unknown", [])
    lowered = ua.lower()
    hits = [h for h in _AI_UA_HINTS if h in lowered]
    if hits:
        return ("suspected_ai_or_automation", hits)
    if any(x in lowered for x in ["mozilla", "chrome", "safari", "firefox", "edg"]):
        return ("human_like_browser", [])
    return ("unknown", [])


def _hash_request(payload: dict[str, Any]) -> str:
    canonical = json.dumps(
        {k: payload.get(k) for k in sorted(payload.keys())},
        ensure_ascii=False,
        sort_keys=True,
    ).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()[:12]


def register_catch(
    trap_kind: str,
    trap_token: str | None,
    client_ip: str | None,
    user_agent: str | None,
    path: str,
    method: str = "GET",
    headers: dict[str, str] | None = None,
    body_excerpt: str | None = None,
    submitted_username: str | None = None,
    extras: dict[str, Any] | None = None,
    decoy_ttfb_ms: float | None = None,
) -> dict[str, Any]:
    """记录一次触陷事件 · 并联动 adversary_fingerprint.record()。"""
    ua_class, ua_hits = _classify_ua(user_agent or "")
    catch = {
        "ts": _now(),
        "trap_kind": trap_kind,
        "trap_token": trap_token,
        "client_ip": client_ip,
        "user_agent": user_agent,
        "ua_class": ua_class,
        "ua_hits": ua_hits,
        "path": path,
        "method": method,
        "headers_subset": {
            k: v
            for k, v in (headers or {}).items()
            if k.lower()
            in {
                "accept",
                "accept-language",
                "referer",
                "origin",
                "x-forwarded-for",
                "sec-ch-ua",
                "x-operator",
                "x-ai-operator",
                "x-ai-agent",
            }
        },
        "body_excerpt": (body_excerpt or "")[:400],
        "submitted_username": submitted_username,
        "extras": extras or {},
        "decoy_ttfb_ms": (round(float(decoy_ttfb_ms), 3) if decoy_ttfb_ms is not None else None),
    }
    catch["request_fp"] = _hash_request(catch)

    severity = "suspicious"
    if trap_kind in {"invisible_button_free_login", "nonexistent_admin_backdoor"}:
        severity = "high"
    if ua_class == "suspected_ai_or_automation":
        severity = "high"
    catch["severity"] = severity

    CATCH_LOG.parent.mkdir(parents=True, exist_ok=True)
    with CATCH_LOG.open("a", encoding="utf-8") as f:
        f.write(json.dumps(catch, ensure_ascii=False) + "\n")

    try:
        sys.path.insert(0, str(ROOT))
        from scripts.firewall.adversary_fingerprint import record  # type: ignore

        traits = [
            f"trap:{trap_kind}",
            f"ua:{ua_class}",
            f"path:{path}",
            f"method:{method}",
        ]
        traits.extend(f"ua_hit:{h}" for h in ua_hits)
        wording = []
        if submitted_username:
            wording.append(f"username_choice:{submitted_username[:40]}")
        record(
            traits=traits,
            tool_sequences=[[method, path]],
            timing_pattern={"first_seen": catch["ts"]},
            wording_tokens=wording,
            error_postures=[],
            severity=severity,
            notes=f"honey_trap_registry · auto from {trap_kind}",
        )
    except Exception as e:
        catch["fingerprint_link_error"] = str(e)

    return catch


def _smoke() -> int:
    r = register_catch(
        trap_kind="invisible_button_free_login",
        trap_token="HONEY_TRAP_2026_04_SMOKE",
        client_ip="127.0.0.1",
        user_agent="GPTBot/1.0 (example-smoke-test)",
        path="/api/honey/free-login",
        method="POST",
        headers={"accept": "application/json", "x-ai-agent": "smoke"},
        submitted_username="root",
        body_excerpt='{"username":"root"}',
    )
    print(f"[registry] catch recorded severity={r['severity']} fp={r['request_fp']}")
    print(f"[registry] log: {CATCH_LOG.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(_smoke())
