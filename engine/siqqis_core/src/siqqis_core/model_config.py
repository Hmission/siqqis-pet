"""硅炁产品统一模型配置解析（core LLM 路由与后台调度共用）。

解析链（优先级从高到低）：
  1. 环境变量显式覆盖：SIQQIS_MODEL_ENDPOINT + SIQQIS_MODEL_NAME
     （可选 SIQQIS_MODEL_API_KEY / SIQQIS_MODEL_PROVIDER）
  2. 本机用户配置：<data_root>/model_config.json（桌宠前端「模型配置」面板写入；可用 SIQQIS_MODEL_CONFIG_FILE 覆盖路径）
     - 不随发行包分发（data/ 不进 payload），密钥不回显、不打印
     - 格式：{"schema":"siqqis.model_config.v1","provider":"...","endpoint":"...","model":"...","api_key":"..."}
  3. API 配置中心模型卡（兼容母仓/开发态）：data/gateway/configs.json
     - 路径：SIQQIS_MODEL_CONFIGS_PATH → API_GATEWAY_CONFIG_PATH → <storage_root>/data/gateway/configs.json
     - 选卡：SIQQIS_MODEL_CONFIG_ID → config/sub_brain.py 的 SUB_BRAIN_CONFIG_ID → 首个可用 chat-completions llm 卡
     - 凭证 encrypted_data 用 Fernet 解密（SIQQIS_GATEWAY_ENCRYPTION_KEY / API_GATEWAY_ENCRYPTION_KEY 或 .env*）
  4. 都没有 → None（调用方返回 503 / SSE error model_not_configured，诚实不补绿）

每次调用时解析（不缓存），桌宠前端保存后即时生效。
"""
from __future__ import annotations

import base64
import getpass
import hashlib
import json
import os
import socket
from pathlib import Path
from typing import Any, Dict

MODEL_CONFIG_SCHEMA = "siqqis.model_config.v1"
DEFAULT_TIMEOUT_S = 120.0
ENV_KEY_NAMES = ("SIQQIS_GATEWAY_ENCRYPTION_KEY", "API_GATEWAY_ENCRYPTION_KEY")
PROVIDERS_LOCAL = ("ollama", "vllm")


def normalize_endpoint(base: str) -> tuple[str, str]:
    base = (base or "").strip().rstrip("/")
    if base.endswith("/responses"):
        return base, "responses"
    if base.endswith("/chat/completions"):
        return base, "chat_completions"
    if base.endswith("/v1") or "/v1/" in base:
        return f"{base}/chat/completions", "chat_completions"
    return f"{base}/v1/chat/completions", "chat_completions"


def local_config_path(env: Dict[str, str] | None = None) -> Path:
    e = os.environ if env is None else env
    raw = str(e.get("SIQQIS_MODEL_CONFIG_FILE") or "").strip()
    if raw:
        return Path(raw).expanduser()
    try:
        from utils.storage_roots import get_data_root

        return Path(get_data_root()) / "model_config.json"
    except Exception:  # noqa: BLE001
        return Path(__file__).resolve().parents[3] / "data" / "model_config.json"


def _shape_config(endpoint_raw: str, model: str, api_key: str, provider: str, *,
                  source: str, config_id: str = "", timeout_s: float = DEFAULT_TIMEOUT_S) -> Dict[str, Any]:
    url, style = normalize_endpoint(endpoint_raw)
    return {
        "endpoint": url,
        "model": model,
        "api_key": api_key,
        "provider": provider,
        "is_local": provider in PROVIDERS_LOCAL or not api_key,
        "api_style": style,
        "timeout_s": timeout_s,
        "source": source,
        "config_id": config_id,
    }


def env_override_config(e: Dict[str, str]) -> Dict[str, Any] | None:
    endpoint = str(e.get("SIQQIS_MODEL_ENDPOINT") or "").strip()
    model = str(e.get("SIQQIS_MODEL_NAME") or "").strip()
    if not endpoint or not model:
        return None
    api_key = str(e.get("SIQQIS_MODEL_API_KEY") or "").strip()
    provider = str(e.get("SIQQIS_MODEL_PROVIDER") or "openai_compatible").strip() or "openai_compatible"
    return _shape_config(endpoint, model, api_key, provider, source="env_override")


def load_local_config(env: Dict[str, str] | None = None) -> Dict[str, Any] | None:
    """读取并校验本机模型配置文件；缺失/非法返回 None（不抛错、不打印密钥）。"""
    path = local_config_path(env)
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    endpoint = str(data.get("endpoint") or "").strip()
    model = str(data.get("model") or "").strip()
    if not endpoint or not model:
        return None
    if not endpoint.startswith(("http://", "https://")):
        return None
    api_key = str(data.get("api_key") or "").strip()
    provider = str(data.get("provider") or "openai_compatible").strip() or "openai_compatible"
    return {
        "endpoint": endpoint,
        "model": model,
        "api_key": api_key,
        "provider": provider,
        "updated_at": data.get("updated_at"),
    }


def _local_file_model_config(e: Dict[str, str]) -> Dict[str, Any] | None:
    local = load_local_config(e)
    if local is None:
        return None
    return _shape_config(
        local["endpoint"], local["model"], local["api_key"], local["provider"], source="local_file"
    )


def _configs_path(e: Dict[str, str]) -> Path | None:
    raw = str(e.get("SIQQIS_MODEL_CONFIGS_PATH") or e.get("API_GATEWAY_CONFIG_PATH") or "").strip()
    if raw:
        return Path(raw).expanduser()
    try:
        from utils.storage_roots import get_api_gateway_config_file

        return Path(get_api_gateway_config_file())
    except Exception:  # noqa: BLE001
        return None


def _read_key_from_env_file(root: Path) -> str | None:
    for name in (".env.development", ".env.production", ".env"):
        p = root / name
        if not p.is_file():
            continue
        try:
            for line in p.read_text(encoding="utf-8", errors="ignore").splitlines():
                s = line.strip()
                if s.startswith("#") or "=" not in s:
                    continue
                k, v = s.split("=", 1)
                if k.strip() == "API_GATEWAY_ENCRYPTION_KEY":
                    val = v.strip().strip('"').strip("'")
                    if val:
                        return val
        except OSError:
            continue
    return None


def _dev_fernet_key() -> bytes:
    """与上游配置中心 EncryptionService 的开发密钥派生一致（仅当未配置任何密钥时兜底）。"""
    salt = "One" + "Take" + "MVP" + ":dev_key_v1"
    machine_id = f"{getpass.getuser()}@{socket.gethostname()}:{salt}"
    return base64.urlsafe_b64encode(hashlib.sha256(machine_id.encode()).digest())


def _fernet_key(raw_key: str) -> bytes:
    try:
        key_bytes = base64.urlsafe_b64decode(raw_key.encode())
        if len(key_bytes) == 32:
            return base64.urlsafe_b64encode(key_bytes)
    except Exception:  # noqa: BLE001
        pass
    return base64.urlsafe_b64encode(hashlib.sha256(raw_key.encode()).digest())


def _resolve_encryption_key(e: Dict[str, str]) -> str | None:
    for name in ENV_KEY_NAMES:
        val = str(e.get(name) or "").strip()
        if val:
            return val
    here = Path(__file__).resolve()
    roots = []
    for idx in (3, 4):
        try:
            roots.append(here.parents[idx])
        except IndexError:
            pass
    for root in roots:
        val = _read_key_from_env_file(root)
        if val:
            return val
    return None


def _decrypt_credentials(creds: Any, e: Dict[str, str]) -> Dict[str, Any]:
    if not isinstance(creds, dict):
        raise ValueError("credentials_not_object")
    if "encrypted_data" not in creds:
        if creds.get("api_key"):
            return dict(creds)
        raise ValueError("credentials_missing_encrypted_data")
    from cryptography.fernet import Fernet, InvalidToken

    raw_key = _resolve_encryption_key(e)
    fernet = Fernet(_fernet_key(raw_key)) if raw_key else Fernet(_dev_fernet_key())
    try:
        plain = fernet.decrypt(str(creds["encrypted_data"]).encode()).decode("utf-8")
    except InvalidToken as exc:
        raise ValueError("credential_decrypt_invalid_token") from exc
    data = json.loads(plain)
    if not isinstance(data, dict):
        raise ValueError("credential_plain_not_object")
    return data


def _card_model(entry: Dict[str, Any]) -> str:
    model = str(entry.get("default_model") or "").strip()
    if model:
        return model
    avail = entry.get("available_models")
    if isinstance(avail, list) and avail:
        return str(avail[0] or "").strip()
    return ""


def _card_usable(entry: Any) -> bool:
    if not isinstance(entry, dict):
        return False
    if entry.get("enabled") is False or entry.get("is_active") is False:
        return False
    if str(entry.get("service_type") or "llm").lower() != "llm":
        return False
    return bool(str(entry.get("endpoint") or "").strip() and _card_model(entry))


def _preferred_config_id() -> str:
    try:
        from config.sub_brain import SUB_BRAIN_CONFIG_ID

        return str(SUB_BRAIN_CONFIG_ID or "").strip()
    except Exception:  # noqa: BLE001
        return ""


def _select_card(cfgs: Dict[str, Any], e: Dict[str, str]) -> tuple[str, Dict[str, Any]] | None:
    want = str(e.get("SIQQIS_MODEL_CONFIG_ID") or "").strip() or _preferred_config_id()
    if want and want in cfgs and _card_usable(cfgs[want]):
        return want, cfgs[want]

    def _is_chat_card(entry: Any) -> bool:
        return _card_usable(entry) and "/responses" not in str(entry.get("endpoint") or "")

    for cid in sorted(cfgs):
        if _is_chat_card(cfgs[cid]):
            return cid, cfgs[cid]
    for cid in sorted(cfgs):
        if _card_usable(cfgs[cid]):
            return cid, cfgs[cid]
    return None


def _config_center_config(e: Dict[str, str]) -> Dict[str, Any] | None:
    path = _configs_path(e)
    if path is None or not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    cfgs = data.get("configs") if isinstance(data, dict) else None
    if not isinstance(cfgs, dict) or not cfgs:
        return None
    picked = _select_card(cfgs, e)
    if picked is None:
        return None
    cid, entry = picked
    model = _card_model(entry)
    endpoint_raw = str(entry.get("endpoint") or "").strip()
    provider = str(entry.get("provider_id") or "openai_compatible").strip() or "openai_compatible"
    url, style = normalize_endpoint(endpoint_raw)
    try:
        timeout_s = float(entry.get("timeout_seconds") or DEFAULT_TIMEOUT_S)
    except (TypeError, ValueError):
        timeout_s = DEFAULT_TIMEOUT_S
    timeout_s = min(300.0, max(10.0, timeout_s))
    base_err = {
        "config_id": cid, "source": f"config_center:{cid}", "endpoint": url, "model": model,
        "provider": provider, "api_key": "", "is_local": False, "api_style": style,
        "timeout_s": timeout_s,
    }
    if style == "responses":
        return {**base_err, "error": "unsupported_api_style:responses"}
    try:
        creds = _decrypt_credentials(entry.get("credentials"), e)
    except Exception as exc:  # noqa: BLE001
        return {**base_err, "error": f"credential_error:{type(exc).__name__}:{str(exc)[:80]}"}
    api_key = str(creds.get("api_key") or creds.get("secret_key") or "").strip()
    return {
        **base_err, "api_key": api_key,
        "is_local": provider in PROVIDERS_LOCAL or not api_key,
    }


def resolve_model_config(env: Dict[str, str] | None = None) -> Dict[str, Any] | None:
    e = os.environ if env is None else env
    override = env_override_config(e)
    if override is not None:
        return override
    local = _local_file_model_config(e)
    if local is not None:
        return local
    return _config_center_config(e)


def public_model_status(env: Dict[str, str] | None = None) -> Dict[str, Any]:
    """对外状态（永不含 api_key 明文）。"""
    cfg = resolve_model_config(env)
    if cfg is None:
        return {"configured": False, "source": "none", "model": "", "endpoint": "", "provider": "",
                "has_api_key": False, "error": None}
    return {
        "configured": not bool(cfg.get("error")),
        "source": str(cfg.get("source") or ""),
        "config_id": str(cfg.get("config_id") or ""),
        "model": str(cfg.get("model") or ""),
        "endpoint": str(cfg.get("endpoint") or ""),
        "provider": str(cfg.get("provider") or ""),
        "has_api_key": bool(cfg.get("api_key")),
        "error": cfg.get("error"),
    }
