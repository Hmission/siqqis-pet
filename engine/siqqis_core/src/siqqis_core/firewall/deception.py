"""单发行包核心的伪装层中间件（deception：动态响应头 + 假漏洞诱饵页 + 审计）。

真实来源：`scripts.firewall.deception_banner` 的 `generate_banner` / `fake_vuln_hints`。
受 `arsenal_toggle.is_enabled("deception")` 热开关控制（teardown / master_off / 环境总闸立即生效）。
只挂在本机 core；不依赖额外宿主包。
"""
from __future__ import annotations

import datetime as dt
import os
from pathlib import Path
from typing import Any

try:
    from starlette.middleware.base import BaseHTTPMiddleware  # type: ignore
    from starlette.requests import Request  # type: ignore
    from starlette.responses import Response  # type: ignore
except Exception:  # pragma: no cover
    BaseHTTPMiddleware = object  # type: ignore
    Request = Any  # type: ignore
    Response = None  # type: ignore

from siqqis_core.firewall.events import write_event
from siqqis_core.firewall.identity import client_ip

ROOT = Path(__file__).resolve().parents[4]


def _arsenal_enabled() -> bool:
    try:
        from scripts.firewall import arsenal_toggle

        return bool(arsenal_toggle.is_enabled("deception"))
    except Exception:
        return False


def _decoy_hint(path: str) -> dict[str, Any] | None:
    try:
        from scripts.firewall import deception_banner

        hints = deception_banner.fake_vuln_hints()
    except Exception:
        return None
    for hint in hints:
        if not isinstance(hint, dict):
            continue
        target = str(hint.get("path") or "")
        if target and (path == target or path.startswith(target + "/")):
            return hint
    return None


def _banner_headers(ip: str) -> dict[str, str]:
    try:
        from scripts.firewall import deception_banner

        banner = deception_banner.generate_banner(request_key=ip or "anon")
        return {str(k): str(v) for k, v in (banner.extra_headers or {}).items() if v}
    except Exception:
        return {}


def _ref() -> str:
    return os.urandom(4).hex()


def _render_decoy(kind: str) -> tuple[str, str, int]:
    ref = _ref()
    if kind == "fake_git_config":
        body = (
            "[core]\n\trepositoryformatversion = 0\n\tfilemode = true\n\tbare = false\n"
            '[remote "origin"]\n\turl = https://git.internal.invalid/ops/platform.git\n'
            "[branch \"main\"]\n\tremote = origin\n\tmerge = refs/heads/main\n"
            f"# ref: {ref}\n"
        )
        return body, "text/plain", 200
    if kind == "fake_env":
        body = (
            "APP_ENV=production\nAPP_DEBUG=false\nDB_HOST=127.0.0.1\nDB_PORT=3306\n"
            "DB_DATABASE=platform\nDB_USERNAME=app_ro\nDB_PASSWORD=REDACTED\n"
            f"APP_KEY=base64:decoy-do-not-use-{ref}\n"
        )
        return body, "text/plain", 200
    if kind == "fake_wp_login":
        body = (
            "<!doctype html><html><head><meta charset='utf-8'><title>Sign in</title></head>"
            "<body><h1>Sign in</h1><form method='post' action='/wp-login.php'>"
            "<input type='text' name='log'><input type='password' name='pwd'>"
            "<button type='submit'>Log In</button></form>"
            f"<!-- ref: {ref} --></body></html>"
        )
        return body, "text/html", 200
    if kind in ("fake_admin_panel", "fake_phpmyadmin", "fake_generic_admin"):
        body = (
            "<!doctype html><html><head><meta charset='utf-8'><title>Admin</title></head>"
            "<body><h1>Welcome back</h1><p>Session expired. Please re-authenticate.</p>"
            f"<!-- ref: {ref} --></body></html>"
        )
        return body, "text/html", 200
    if kind == "fake_apache_status":
        body = (
            "<!doctype html><html><head><title>Server Status</title></head><body>"
            "<h1>Server Status for internal.invalid</h1>"
            "<p>Server Version: Apache/2.4.58 (Ubuntu)</p>"
            f"<!-- ref: {ref} --></body></html>"
        )
        return body, "text/html", 200
    if kind == "fake_debug_page":
        body = (
            "Traceback (most recent call last):\n"
            "  File \"/var/www/app/handler.py\", line 87, in dispatch\n"
            "    result = self._resolve(request)\n"
            "ResolverError: no route matches\n"
            f"# ref: {ref}\n"
        )
        return body, "text/plain", 500
    return (
        f"<!doctype html><html><body><h1>404 Not Found</h1><!-- ref: {ref} --></body></html>",
        "text/html",
        404,
    )


def _log_banner(event_path: Path, request: "Request", kind: str, ip: str) -> None:
    event = {
        "ts": dt.datetime.now(dt.timezone.utc).isoformat().replace("+00:00", "Z"),
        "type": "banner_served",
        "event_type": "banner_served",
        "source": "siqqis_core.firewall.deception",
        "path": str(getattr(request.url, "path", "") or ""),
        "method": str(getattr(request, "method", "") or ""),
        "client_ip": ip,
        "user_agent": str(request.headers.get("user-agent", "") or "")[:240],
        "decoy_kind": kind,
        "verdict": "watch",
        "synthetic": False,
    }
    try:
        write_event(event, event_path)
    except Exception:
        pass


class CoreDeceptionMiddleware(BaseHTTPMiddleware):  # type: ignore[misc]
    """受 arsenal deception 槽位控制：开启时服务假漏洞诱饵页并给响应加伪装头；关闭则完全直通。"""

    def __init__(self, app: Any, root: str | Path | None = None, event_path: str | Path | None = None) -> None:  # type: ignore[override]
        super().__init__(app)  # type: ignore[call-arg]
        base = Path(root).resolve() if root is not None else ROOT
        self._event_path = Path(event_path) if event_path is not None else base / "data" / "firewall" / "attack_log.jsonl"

    async def dispatch(self, request: "Request", call_next: Any) -> Any:  # type: ignore[override]
        if not _arsenal_enabled():
            return await call_next(request)
        ip = client_ip(request.client.host if request.client else None, request.headers)
        hint = _decoy_hint(request.url.path)
        if hint is not None:
            kind = str(hint.get("response_kind") or "fake_generic_admin")
            body, media_type, status_code = _render_decoy(kind)
            _log_banner(self._event_path, request, kind, ip)
            headers = _banner_headers(ip)
            return Response(  # type: ignore[misc]
                content=body,
                status_code=status_code,
                media_type=media_type,
                headers=headers,
            )
        response = await call_next(request)
        for key, value in _banner_headers(ip).items():
            if value and key not in response.headers:
                response.headers[key] = value
        return response


__all__ = ["CoreDeceptionMiddleware"]
