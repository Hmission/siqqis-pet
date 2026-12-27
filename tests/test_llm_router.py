"""Core LLM router: env override, API config-center cards (+credential decrypt), honest errors."""

from __future__ import annotations

import base64
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
ENGINE = ROOT / "engine"
for _p in (str(ENGINE), str(ENGINE / "siqqis_core" / "src")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from fastapi.testclient import TestClient  # noqa: E402

from siqqis_core.api import llm_router  # noqa: E402
from siqqis_core.api.serve import create_standalone_app  # noqa: E402

TEST_FERNET_KEY = base64.urlsafe_b64encode(b"0" * 32).decode()


def _enc(api_key: str, key_b64: str = TEST_FERNET_KEY) -> dict:
    from cryptography.fernet import Fernet

    token = Fernet(key_b64.encode()).encrypt(json.dumps({"api_key": api_key}).encode()).decode()
    return {"encrypted_data": token, "encryption_version": "v1"}


def _write_configs(tmp: Path, configs: dict) -> Path:
    p = tmp / "gateway" / "configs.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"version": "1.0", "configs": configs}), encoding="utf-8")
    return p


class LlmRouterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = create_standalone_app(profile="siqqis-core")
        cls.client = TestClient(cls.app)

    def test_normalize_endpoint(self):
        self.assertEqual(llm_router._normalize_endpoint("http://127.0.0.1:11434"), ("http://127.0.0.1:11434/v1/chat/completions", "chat_completions"))
        self.assertEqual(llm_router._normalize_endpoint("https://x/v1"), ("https://x/v1/chat/completions", "chat_completions"))
        self.assertEqual(llm_router._normalize_endpoint("https://x/compatible-mode/v1"), ("https://x/compatible-mode/v1/chat/completions", "chat_completions"))
        self.assertEqual(llm_router._normalize_endpoint("https://x/v1/chat/completions"), ("https://x/v1/chat/completions", "chat_completions"))
        self.assertEqual(llm_router._normalize_endpoint("https://ark/api/v3/responses"), ("https://ark/api/v3/responses", "responses"))

    def test_env_override_has_priority(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = _write_configs(Path(tmp), {
                "card_llm": {"provider_id": "dashscope", "service_type": "llm", "enabled": True, "is_active": True,
                             "endpoint": "https://center/v1", "default_model": "center-model", "credentials": _enc("sk-center")},
            })
            env = {
                "SIQQIS_MODEL_CONFIGS_PATH": str(p),
                "SIQQIS_MODEL_CONFIG_FILE": str(Path(tmp) / "no_model_config.json"),
                "SIQQIS_GATEWAY_ENCRYPTION_KEY": TEST_FERNET_KEY,
                "SIQQIS_MODEL_ENDPOINT": "http://127.0.0.1:11434",
                "SIQQIS_MODEL_NAME": "local-m",
                "SIQQIS_MODEL_PROVIDER": "ollama",
            }
            cfg = llm_router.resolve_model_config(env)
        self.assertEqual(cfg["source"], "env_override")
        self.assertEqual(cfg["endpoint"], "http://127.0.0.1:11434/v1/chat/completions")
        self.assertEqual(cfg["model"], "local-m")
        self.assertTrue(cfg["is_local"])

    def test_config_center_card_and_credential_decrypt(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = _write_configs(Path(tmp), {
                "card_other": {"provider_id": "x", "service_type": "image", "enabled": True, "endpoint": "http://img",
                               "default_model": "img-m", "credentials": _enc("sk-img")},
                "card_llm": {"provider_id": "dashscope", "service_type": "llm", "enabled": True, "is_active": True,
                             "endpoint": "https://dashscope.aliyuncs.com/compatible-mode/v1",
                             "default_model": "deepseek-v4.1-flash", "credentials": _enc("sk-real-like")},
            })
            env = {
                "SIQQIS_MODEL_CONFIGS_PATH": str(p),
                "SIQQIS_MODEL_CONFIG_FILE": str(Path(tmp) / "no_model_config.json"),
                "SIQQIS_GATEWAY_ENCRYPTION_KEY": TEST_FERNET_KEY,
                "SIQQIS_MODEL_CONFIG_ID": "card_llm",
            }
            cfg = llm_router.resolve_model_config(env)
        self.assertEqual(cfg["source"], "config_center:card_llm")
        self.assertEqual(cfg["config_id"], "card_llm")
        self.assertEqual(cfg["endpoint"], "https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions")
        self.assertEqual(cfg["model"], "deepseek-v4.1-flash")
        self.assertEqual(cfg["api_key"], "sk-real-like")
        self.assertFalse(cfg["is_local"])

    def test_config_center_auto_select_skips_disabled_and_non_llm(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = _write_configs(Path(tmp), {
                "a_img": {"provider_id": "x", "service_type": "image", "enabled": True, "endpoint": "http://img",
                          "default_model": "img", "credentials": _enc("k")},
                "b_disabled": {"provider_id": "x", "service_type": "llm", "enabled": False, "is_active": True,
                               "endpoint": "http://off", "default_model": "m", "credentials": _enc("k")},
                "c_llm": {"provider_id": "vllm", "service_type": "llm", "enabled": True, "is_active": True,
                          "endpoint": "http://127.0.0.1:8081/v1", "default_model": "qwen-local",
                          "credentials": _enc("sk-local")},
            })
            env = {"SIQQIS_MODEL_CONFIGS_PATH": str(p), "SIQQIS_MODEL_CONFIG_FILE": str(Path(tmp) / "no_model_config.json"), "SIQQIS_GATEWAY_ENCRYPTION_KEY": TEST_FERNET_KEY}
            with mock.patch("config.sub_brain.SUB_BRAIN_CONFIG_ID", "not_in_file"):
                cfg = llm_router.resolve_model_config(env)
        self.assertEqual(cfg["config_id"], "c_llm")
        self.assertEqual(cfg["endpoint"], "http://127.0.0.1:8081/v1/chat/completions")

    def test_config_center_wrong_key_is_honest_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = _write_configs(Path(tmp), {
                "card_llm": {"provider_id": "dashscope", "service_type": "llm", "enabled": True,
                             "endpoint": "https://x/v1", "default_model": "m", "credentials": _enc("k", TEST_FERNET_KEY)},
            })
            other_key = base64.urlsafe_b64encode(b"9" * 32).decode()
            env = {"SIQQIS_MODEL_CONFIGS_PATH": str(p), "SIQQIS_MODEL_CONFIG_FILE": str(Path(tmp) / "no_model_config.json"), "SIQQIS_GATEWAY_ENCRYPTION_KEY": other_key,
                   "SIQQIS_MODEL_CONFIG_ID": "card_llm"}
            cfg = llm_router.resolve_model_config(env)
            self.assertIn("credential_error", cfg.get("error", ""))
            with mock.patch.dict(os.environ, env, clear=True):
                r = self.client.post("/api/llm/ask", json={"question": "hi"})
            self.assertEqual(r.status_code, 503)
            self.assertEqual(r.json()["error"], "model_config_error")

    def test_config_center_responses_card_explicit_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = _write_configs(Path(tmp), {
                "resp_card": {"provider_id": "doubao", "service_type": "llm", "enabled": True,
                              "endpoint": "https://ark.cn-beijing.volces.com/api/v3/responses",
                              "default_model": "doubao-seed-1-8", "credentials": _enc("k")},
                "chat_card": {"provider_id": "dashscope", "service_type": "llm", "enabled": True,
                              "endpoint": "https://x/v1", "default_model": "m", "credentials": _enc("k")},
            })
            env = {"SIQQIS_MODEL_CONFIGS_PATH": str(p), "SIQQIS_MODEL_CONFIG_FILE": str(Path(tmp) / "no_model_config.json"), "SIQQIS_GATEWAY_ENCRYPTION_KEY": TEST_FERNET_KEY,
                   "SIQQIS_MODEL_CONFIG_ID": "resp_card"}
            cfg = llm_router.resolve_model_config(env)
        self.assertEqual(cfg.get("error"), "unsupported_api_style:responses")
        # 自动选择时跳过 responses 卡，选 chat 卡
        with tempfile.TemporaryDirectory() as tmp:
            p = _write_configs(Path(tmp), {
                "a_resp": {"provider_id": "doubao", "service_type": "llm", "enabled": True,
                           "endpoint": "https://ark/api/v3/responses", "default_model": "m", "credentials": _enc("k")},
                "b_chat": {"provider_id": "dashscope", "service_type": "llm", "enabled": True,
                           "endpoint": "https://x/v1", "default_model": "m2", "credentials": _enc("k")},
            })
            env2 = {"SIQQIS_MODEL_CONFIGS_PATH": str(p), "SIQQIS_MODEL_CONFIG_FILE": str(Path(tmp) / "no_model_config.json"), "SIQQIS_GATEWAY_ENCRYPTION_KEY": TEST_FERNET_KEY}
            with mock.patch("config.sub_brain.SUB_BRAIN_CONFIG_ID", "missing_card"):
                cfg2 = llm_router.resolve_model_config(env2)
        self.assertEqual(cfg2.get("config_id"), "b_chat")

    def test_no_env_no_center_is_none_and_ask_503(self):
        with tempfile.TemporaryDirectory() as tmp:
            empty = _write_configs(Path(tmp), {})
            with mock.patch.dict(os.environ, {"SIQQIS_MODEL_CONFIGS_PATH": str(empty), "SIQQIS_MODEL_CONFIG_FILE": str(Path(tmp) / "no_model_config.json")}, clear=True):
                self.assertIsNone(llm_router.resolve_model_config())
                r = self.client.post("/api/llm/ask", json={"question": "hi"})
                s = self.client.post("/api/llm/think-stream", json={"question": "hi"})
        self.assertEqual(r.status_code, 503)
        self.assertEqual(r.json()["error"], "model_not_configured")
        self.assertIn("model_not_configured", s.text)

    def test_build_messages_keeps_history_and_truncates(self):
        msgs = llm_router.build_messages("hi", [
            {"role": "user", "content": "a"},
            {"role": "assistant", "content": "b"},
            {"role": "tool", "content": "ignored"},
            "bad",
        ])
        self.assertEqual(msgs[0]["role"], "system")
        self.assertEqual([m["role"] for m in msgs[1:]], ["user", "assistant", "user"])
        self.assertEqual(msgs[-1]["content"], "hi")

    def test_ask_and_stream_with_center_card_and_stubbed_model(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = _write_configs(Path(tmp), {
                "card_llm": {"provider_id": "dashscope", "service_type": "llm", "enabled": True, "is_active": True,
                             "endpoint": "https://x/compatible-mode/v1", "default_model": "deepseek-v4.1-flash",
                             "credentials": _enc("sk-xyz")},
            })
            env = {"SIQQIS_MODEL_CONFIGS_PATH": str(p), "SIQQIS_MODEL_CONFIG_FILE": str(Path(tmp) / "no_model_config.json"), "SIQQIS_GATEWAY_ENCRYPTION_KEY": TEST_FERNET_KEY,
                   "SIQQIS_MODEL_CONFIG_ID": "card_llm"}
            seen = {}

            async def fake_chat_once(cfg, messages):
                seen["model"] = cfg["model"]
                seen["api_key"] = cfg["api_key"]
                seen["endpoint"] = cfg["endpoint"]
                seen["q"] = messages[-1]["content"]
                return "你好"

            with mock.patch.dict(os.environ, env, clear=True), \
                    mock.patch.object(llm_router, "_chat_once", fake_chat_once):
                r = self.client.post("/api/llm/ask", json={"question": "hi", "session_id": "s9"})
                s = self.client.post("/api/llm/think-stream", json={"question": "hi", "session_id": "s9"})
            self.assertEqual(r.status_code, 200)
            body = r.json()
            self.assertTrue(body["ok"])
            self.assertEqual(body["answer"], "你好")
            self.assertEqual(body["model"], "deepseek-v4.1-flash")
            self.assertEqual(body["model_source"], "config_center:card_llm")
            self.assertEqual(seen["api_key"], "sk-xyz")
            self.assertEqual(seen["endpoint"], "https://x/compatible-mode/v1/chat/completions")
            self.assertIn('"type": "meta"', s.text)
            self.assertIn('"type": "response"', s.text)
            self.assertIn("你好", s.text)
            self.assertIn('"type": "done"', s.text)
            self.assertIn("data: [DONE]", s.text)

    def test_local_model_config_file_and_precedence(self):
        from siqqis_core.model_config import public_model_status

        with tempfile.TemporaryDirectory() as tmp:
            mf = Path(tmp) / "model_config.json"
            mf.write_text(json.dumps({
                "schema": "siqqis.model_config.v1", "provider": "dashscope",
                "endpoint": "https://local/v1", "model": "local-model", "api_key": "sk-local",
            }), encoding="utf-8")
            p = _write_configs(Path(tmp), {
                "card_llm": {"provider_id": "dashscope", "service_type": "llm", "enabled": True,
                             "endpoint": "https://center/v1", "default_model": "center-m",
                             "credentials": _enc("sk-center")},
            })
            env = {"SIQQIS_MODEL_CONFIG_FILE": str(mf), "SIQQIS_MODEL_CONFIGS_PATH": str(p),
                   "SIQQIS_GATEWAY_ENCRYPTION_KEY": TEST_FERNET_KEY, "SIQQIS_MODEL_CONFIG_ID": "card_llm"}
            cfg = llm_router.resolve_model_config(env)
            self.assertEqual(cfg["source"], "local_file")
            self.assertEqual(cfg["endpoint"], "https://local/v1/chat/completions")
            self.assertEqual(cfg["model"], "local-model")
            self.assertEqual(cfg["api_key"], "sk-local")
            # env override > local file
            env2 = dict(env, SIQQIS_MODEL_ENDPOINT="http://127.0.0.1:11434", SIQQIS_MODEL_NAME="env-m",
                        SIQQIS_MODEL_PROVIDER="ollama")
            self.assertEqual(llm_router.resolve_model_config(env2)["source"], "env_override")
            # missing local file -> config center
            env3 = dict(env, SIQQIS_MODEL_CONFIG_FILE=str(Path(tmp) / "missing.json"))
            self.assertEqual(llm_router.resolve_model_config(env3)["source"], "config_center:card_llm")
            # public status never leaks api_key
            st = public_model_status(env)
            self.assertTrue(st["configured"])
            self.assertEqual(st["source"], "local_file")
            self.assertTrue(st["has_api_key"])
            self.assertNotIn("api_key", st)
            self.assertNotIn("sk-local", json.dumps(st))

    def test_core_routes_include_llm(self):
        paths = {str(getattr(rt, "path", "")) for rt in self.app.routes}
        self.assertIn("/api/llm/ask", paths)
        self.assertIn("/api/llm/think-stream", paths)
        self.assertEqual(len(paths), 37)


if __name__ == "__main__":
    unittest.main()
