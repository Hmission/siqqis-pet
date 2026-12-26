"""Pure ASGI composition for the six Eggshell defense forms."""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Any, Callable, Mapping

from siqqis_core.firewall.events import normalize_event, write_event
from siqqis_core.firewall.identity import client_ip

from .brute_force_guard import BruteForceGuard
from .csrf_guard import CSRFGuard
from .input_sanitizer import InputSanitizer
from .request_body_guard import RequestBodyGuard
from .security_headers import SecurityHeadersInjector
from .ssrf_guard import SSRFGuard

logger = logging.getLogger(__name__)

_FORM_NAMES = (
    "input_sanitizer",
    "security_headers",
    "csrf_guard",
    "brute_force_guard",
    "request_body_guard",
    "ssrf_guard",
)


def _validate_config(config: dict) -> None:
    if not isinstance(config, dict):
        raise EggshellConfigurationError("config_invalid: root must be a mapping")
    forms = config.get("forms")
    if not isinstance(forms, dict):
        raise EggshellConfigurationError("config_invalid: forms must be a mapping")
    for name in _FORM_NAMES:
        form = forms.get(name)
        if not isinstance(form, dict):
            raise EggshellConfigurationError(f"config_missing: forms.{name}")
        if not isinstance(form.get("enabled"), bool):
            raise EggshellConfigurationError(f"config_invalid: forms.{name}.enabled")
        if name == "security_headers":
            if form.get("mode") != "enforce":
                raise EggshellConfigurationError("config_invalid: security_headers.mode must be enforce")
        elif form.get("mode") not in {"shadow", "enforce"}:
            raise EggshellConfigurationError(f"config_invalid: forms.{name}.mode")
    global_config = config.get("global")
    if not isinstance(global_config, dict):
        raise EggshellConfigurationError("config_missing: global")
    for key in ("master_off_env", "master_off_value"):
        if not isinstance(global_config.get(key), str) or not global_config[key]:
            raise EggshellConfigurationError(f"config_invalid: global.{key}")


class EggshellConfigurationError(RuntimeError):
    """Eggshell cannot start with missing or invalid configuration."""


def _repository_root() -> Path:
    return Path(__file__).resolve().parents[3]


def _load_config(repo_root: Path) -> dict:
    path = repo_root / "config" / "firewall" / "eggshell.yaml"
    if not path.is_file():
        raise EggshellConfigurationError(f"config_missing: {path}")
    try:
        import yaml

        with open(path, "r", encoding="utf-8") as handle:
            return yaml.safe_load(handle)
    except Exception as exc:
        raise EggshellConfigurationError(f"config_invalid: {path}: {exc}") from exc


def _headers(scope: Mapping[str, Any]) -> dict[str, str]:
    parsed: dict[str, str] = {}
    for raw_name, raw_value in scope.get("headers", []):
        name = raw_name.decode("latin-1").lower()
        value = raw_value.decode("latin-1")
        parsed[name] = f"{parsed[name]}, {value}" if name in parsed else value
    return parsed


def _cookies(header: str) -> dict[str, str]:
    result = {}
    for part in header.split(";"):
        name, separator, value = part.strip().partition("=")
        if separator and name:
            result[name] = value
    return result


class EggshellMiddleware:
    """Combine Eggshell checks and response headers without framework coupling."""

    def __init__(
        self,
        app: Callable,
        *,
        config: dict | None = None,
        repo_root: str | Path | None = None,
        trusted_proxies: list[str] | None = None,
        event_sink: Callable[[dict], None] | None = None,
        input_sanitizer: InputSanitizer | None = None,
        security_headers: SecurityHeadersInjector | None = None,
        csrf_guard: CSRFGuard | None = None,
        brute_force_guard: BruteForceGuard | None = None,
        request_body_guard: RequestBodyGuard | None = None,
        ssrf_guard: SSRFGuard | None = None,
    ):
        self.app = app
        self.repo_root = Path(repo_root) if repo_root is not None else _repository_root()
        self.config = config if config is not None else _load_config(self.repo_root)
        _validate_config(self.config)
        global_config = self.config["global"]
        self._master_off_env = global_config["master_off_env"]
        self._master_off_value = global_config["master_off_value"]
        self._trusted_proxies = trusted_proxies
        self._external_event_sink = event_sink
        self._event_sink = self._emit_event
        self._log_path = self.repo_root / "data" / "firewall" / "attack_log.jsonl"
        forms = self.config["forms"]
        common = {"global_config": global_config, "repo_root": self.repo_root}

        try:
            self.input_sanitizer = input_sanitizer or InputSanitizer(
                forms["input_sanitizer"], event_sink=self._event_sink, **common
            )
            self.security_headers = security_headers or SecurityHeadersInjector(forms["security_headers"], **common)
            self.csrf_guard = csrf_guard or CSRFGuard(forms["csrf_guard"], **common)
            self.brute_force_guard = brute_force_guard or BruteForceGuard(
                forms["brute_force_guard"], event_sink=self._event_sink, **common
            )
            self.request_body_guard = request_body_guard or RequestBodyGuard(forms["request_body_guard"], **common)
            self.ssrf_guard = ssrf_guard or SSRFGuard(forms["ssrf_guard"], event_sink=self._event_sink, **common)
        except (KeyError, TypeError, ValueError, RuntimeError) as exc:
            raise EggshellConfigurationError(f"config_invalid: {exc}") from exc

    @property
    def disabled(self) -> bool:
        return os.environ.get(self._master_off_env, "").strip().lower() == self._master_off_value.lower()

    def _write_event(self, event: dict) -> None:
        try:
            write_event(event, self._log_path)
        except OSError as exc:
            logger.error("Failed to write Eggshell event: %s", exc)

    def _emit_event(self, event: dict) -> None:
        normalized = normalize_event({**event, "type": event.get("type") or event.get("event_type")})
        if self._external_event_sink is not None:
            self._external_event_sink(normalized)
        else:
            self._write_event(normalized)

    def _record(self, form: str, mode: str, reason: str, path: str, client_ip: str) -> None:
        self._event_sink(
            {
                "type": "eggshell_blocked",
                "form": form,
                "mode": mode,
                "reason": reason,
                "path": path,
                "client_ip": client_ip,
                "synthetic": False,
            }
        )

    def _secure_start(self, message: dict, path: str, scheme: str) -> dict:
        headers = list(message.get("headers", []))
        injected = self.security_headers.inject_headers(path)
        if scheme != "https":
            injected.pop("Strict-Transport-Security", None)
        names = {name.lower() for name in injected}
        names.add("strict-transport-security")
        headers = [(name, value) for name, value in headers if name.decode("latin-1").lower() not in names]
        headers.extend((name.encode("latin-1"), value.encode("latin-1")) for name, value in injected.items())
        return {**message, "headers": headers}

    async def _block(self, send: Callable, status: int, reason: str, path: str, scheme: str, extra: dict | None = None):
        body = json.dumps({"error": reason}, ensure_ascii=False).encode("utf-8")
        headers = [(b"content-type", b"application/json; charset=utf-8"), (b"content-length", str(len(body)).encode())]
        headers.extend((name.encode("latin-1"), value.encode("latin-1")) for name, value in (extra or {}).items())
        start = {"type": "http.response.start", "status": status, "headers": headers}
        await send(self._secure_start(start, path, scheme))
        await send({"type": "http.response.body", "body": body})

    @staticmethod
    def _body_error_status(reason: str) -> int:
        if "too large" in reason:
            return 413
        if "Content-Type" in reason:
            return 415
        return 400

    async def __call__(self, scope: dict, receive: Callable, send: Callable) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return
        if self.disabled:
            await self.app(scope, receive, send)
            return

        path = scope.get("path") or "unknown"
        method = (scope.get("method") or "unknown").upper()
        scheme = scope.get("scheme") or "unknown"
        query = scope.get("query_string", b"").decode("latin-1")
        headers = _headers(scope)
        peer = scope.get("client")
        client = client_ip(peer[0] if peer else None, headers, trusted_proxies=self._trusted_proxies)

        brute = self.brute_force_guard.check_request(path, client)
        if brute["blocked"]:
            self._record("brute_force_guard", brute["mode"], brute["reason"], path, client)
            retry_after = brute.get("backoff_seconds", 0)
            extra = {"Retry-After": str(max(1, int(retry_after)))} if retry_after else None
            await self._block(send, 429, brute["reason"], path, scheme, extra)
            return
        if brute["mode"] == "shadow":
            self._record("brute_force_guard", "shadow", brute["reason"], path, client)

        csrf_config = self.config["forms"]["csrf_guard"]
        csrf = self.csrf_guard.validate_request(
            method,
            path,
            headers.get(csrf_config["header_name"].lower(), ""),
            _cookies(headers.get("cookie", "")).get(csrf_config["cookie_name"], ""),
            client,
        )
        if csrf["mode"] == "block":
            self._record("csrf_guard", "block", csrf["reason"], path, client)
            await self._block(send, 403, csrf["reason"], path, scheme)
            return
        if csrf["mode"] == "shadow":
            self._record("csrf_guard", "shadow", csrf["reason"], path, client)

        body_config = self.config["forms"]["request_body_guard"]
        content_length = headers.get("content-length")
        if self.request_body_guard.enabled and not self.request_body_guard.is_shadow and content_length:
            try:
                declared_size = int(content_length)
            except ValueError:
                self._record("request_body_guard", "block", "invalid_content_length", path, client)
                await self._block(send, 400, "invalid_content_length", path, scheme)
                return
            if declared_size > body_config["max_body_bytes"]:
                reason = f"Request body too large: {declared_size} bytes (max {body_config['max_body_bytes']})"
                self._record("request_body_guard", "block", reason, path, client)
                await self._block(send, 413, reason, path, scheme)
                return

        chunks: list[bytes] = []
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            if message["type"] != "http.request":
                continue
            chunks.append(message.get("body", b""))
            if not message.get("more_body", False):
                break
        body_bytes = b"".join(chunks)
        body_text = body_bytes.decode("utf-8", errors="replace")

        body_result = self.request_body_guard.validate_request(
            headers.get("content-type", ""), body_bytes, client, path
        )
        if body_result["mode"] == "block":
            self._record("request_body_guard", "block", body_result["reason"], path, client)
            await self._block(send, self._body_error_status(body_result["reason"]), body_result["reason"], path, scheme)
            return
        if body_result["mode"] == "shadow":
            self._record("request_body_guard", "shadow", body_result["reason"], path, client)

        sanitizer_hits = self.input_sanitizer.scan_request(path, query, body_text, client)
        if sanitizer_hits and not self.input_sanitizer.is_shadow:
            reason = f"input_sanitizer:{sanitizer_hits[0].category}"
            await self._block(send, 400, reason, path, scheme)
            return

        ssrf = self.ssrf_guard.scan_request(path, body_text, query, client)
        if ssrf and not self.ssrf_guard.is_shadow:
            reason = f"ssrf:{ssrf[0].reason}"
            await self._block(send, 400, reason, path, scheme)
            return

        replayed = False

        async def replay_receive():
            nonlocal replayed
            if not replayed:
                replayed = True
                return {"type": "http.request", "body": body_bytes, "more_body": False}
            # After the buffered body, keep listening to the real channel. Faking
            # http.disconnect here makes every StreamingResponse abort at once.
            return await receive()

        login_path = self.config["forms"]["brute_force_guard"]["login_path"]

        async def secure_send(message: dict) -> None:
            if message["type"] == "http.response.start":
                if (
                    self.brute_force_guard.enabled
                    and path.startswith(login_path)
                    and message.get("status") in {401, 403}
                ):
                    _, reason, _ = self.brute_force_guard.record_failure(client, path)
                    if reason not in {"temp_blacklist", "long_blacklist"}:
                        mode = "shadow" if self.brute_force_guard.is_shadow else "enforce"
                        self._record("brute_force_guard", mode, reason, path, client)
                message = self._secure_start(message, path, scheme)
            await send(message)

        await self.app(scope, replay_receive, secure_send)
