"""Product fallback: local_llm_client uses user model config when api_gateway config center is absent."""

from __future__ import annotations

import asyncio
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

from services import local_llm_client as llm  # noqa: E402


def _write_model_config(tmp: Path, **over) -> Path:
    mf = tmp / "model_config.json"
    data = {
        "schema": "siqqis.model_config.v1",
        "provider": "dashscope",
        "endpoint": "https://user.example/compatible-mode/v1",
        "model": "user-model",
        "api_key": "sk-user",
    }
    data.update(over)
    mf.write_text(json.dumps(data), encoding="utf-8")
    return mf


class LocalLlmUserFallbackTests(unittest.TestCase):
    def test_product_has_no_config_center_backend(self):
        self.assertFalse(llm._config_center_available())

    def test_user_config_resolves_key_and_credentials(self):
        with tempfile.TemporaryDirectory() as tmp:
            mf = _write_model_config(Path(tmp))
            env = {
                "SIQQIS_MODEL_CONFIG_FILE": str(mf),
                "SIQQIS_MODEL_CONFIGS_PATH": str(Path(tmp) / "no_center.json"),
            }
            with mock.patch.dict(os.environ, env, clear=False):
                for k in ("SIQQIS_MODEL_ENDPOINT", "SIQQIS_MODEL_NAME", "SIQQIS_MODEL_API_KEY", "SIQQIS_MODEL_PROVIDER"):
                    os.environ.pop(k, None)
                uc = llm._user_model_config()
                self.assertIsNotNone(uc)
                self.assertEqual(uc["source"], "local_file")
                self.assertEqual(uc["endpoint"], "https://user.example/compatible-mode/v1/chat/completions")
                self.assertEqual(uc["model"], "user-model")
                self.assertEqual(llm._get_sub_brain_api_key(), "sk-user")
                self.assertEqual(llm._get_cerebellum_credentials(), {"api_key": "sk-user"})

    def test_missing_user_config_returns_empty(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = {
                "SIQQIS_MODEL_CONFIG_FILE": str(Path(tmp) / "missing.json"),
                "SIQQIS_MODEL_CONFIGS_PATH": str(Path(tmp) / "no_center.json"),
            }
            with mock.patch.dict(os.environ, env, clear=False):
                self.assertIsNone(llm._user_model_config())
                self.assertEqual(llm._get_sub_brain_api_key(), "")

    def test_sub_brain_once_posts_to_user_endpoint_and_model(self):
        calls = {}

        class FakeResp:
            status_code = 200
            text = ""

            def json(self):
                return {"choices": [{"message": {"content": "pong"}}], "usage": {"prompt_tokens": 1, "completion_tokens": 1}}

        class FakeClient:
            async def post(self, url, json=None, headers=None, timeout=None):
                calls["url"] = url
                calls["json"] = json
                calls["headers"] = headers
                return FakeResp()

        with tempfile.TemporaryDirectory() as tmp:
            mf = _write_model_config(Path(tmp))
            env = {"SIQQIS_MODEL_CONFIG_FILE": str(mf), "SIQQIS_MODEL_CONFIGS_PATH": str(Path(tmp) / "no_center.json")}
            with mock.patch.dict(os.environ, env, clear=False), \
                    mock.patch.object(llm, "_get_sub_brain_client", lambda: FakeClient()):
                for k in ("SIQQIS_MODEL_ENDPOINT", "SIQQIS_MODEL_NAME", "SIQQIS_MODEL_API_KEY", "SIQQIS_MODEL_PROVIDER"):
                    os.environ.pop(k, None)
                res = asyncio.run(llm._call_sub_brain_once("hello"))
        self.assertTrue(res.ok, res.error)
        self.assertEqual(res.content, "pong")
        self.assertEqual(calls["url"], "https://user.example/compatible-mode/v1/chat/completions")
        self.assertEqual(calls["json"]["model"], "user-model")
        self.assertEqual(calls["headers"]["Authorization"], "Bearer sk-user")


if __name__ == "__main__":
    unittest.main()
