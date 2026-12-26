# <!-- D-FORMAT:v1 -->
"""
模型发现工具 — 从 API Gateway 配置列出与检查可用模型

CLI:
  --list   列出所有可用模型配置
  --check  轻量健康检查（API key 存在性、endpoint 可达性）
  --json   JSON 格式输出（与 agent_router 生态一致）
"""

from __future__ import annotations

import argparse
import io
import json
import os
import sys
import urllib.request
from pathlib import Path

# Windows 终端 UTF-8 输出
if sys.stdout.encoding != "utf-8":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

# 确保项目根在 sys.path 且为 CWD（ConfigManager 使用相对路径）
_SCRIPT_DIR = Path(__file__).resolve().parent
# 本文件位于 scripts/agent/，仓根 = _SCRIPT_DIR 上溯 2 级。旧写 `.parent` 只到 scripts/，
# 而下面紧接 os.chdir(_ROOT) → 进程 CWD 被换到 scripts/，ConfigManager 的相对路径全部落进
# scripts/data/ 幻影面（与 subconscious_loader 同族的“根手数错一层”缺陷）。
_ROOT = _SCRIPT_DIR.parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))
os.chdir(_ROOT)


def _load_config_manager():
    """尝试加载 ConfigManager，失败时返回 None（用于降级到直接读 JSON）。"""
    try:
        from api_gateway.config import get_config_manager

        return get_config_manager()
    except Exception:
        return None


def _load_configs_json_fallback(root: Path) -> list[dict]:
    """降级：直接读取 data/gateway/configs.json。"""
    path = root / "data" / "gateway" / "configs.json"
    if not path.exists():
        return []
    try:
        with open(path, "r", encoding="utf-8") as f:
            raw = json.load(f)
    except (OSError, json.JSONDecodeError):
        return []
    configs = raw.get("configs", {})
    return list(configs.values()) if isinstance(configs, dict) else []


class ModelDiscovery:
    """
    模型发现：从 API Gateway 配置获取模型列表并做轻量健康检查。
    """

    def __init__(self) -> None:
        self.root = Path(__file__).resolve().parent.parent.parent
        self._manager = _load_config_manager()
        self._use_manager = self._manager is not None

    def list_models(self) -> list[dict]:
        """
        从 api_gateway 配置管理器获取所有模型配置。

        Returns:
            [{config_id, provider, model, endpoint, status}, ...]
        """
        if self._use_manager and self._manager:
            configs = self._manager.get_all_configs()
            return [
                {
                    "config_id": c.config_id,
                    "provider": c.provider_id,
                    "model": c.default_model or "",
                    "endpoint": c.endpoint or "",
                    "status": "enabled" if c.enabled else "disabled",
                }
                for c in configs
            ]
        # 降级：直接读 JSON
        raw_list = _load_configs_json_fallback(self.root)
        result = []
        for c in raw_list:
            if not isinstance(c, dict):
                continue
            cid = c.get("config_id", "")
            result.append(
                {
                    "config_id": cid,
                    "provider": c.get("provider_id", ""),
                    "model": c.get("default_model", "") or "",
                    "endpoint": c.get("endpoint", "") or "",
                    "status": "enabled" if c.get("enabled", True) else "disabled",
                }
            )
        return result

    def check_health(self, check_endpoint: bool = True) -> dict:
        """
        对每个配置做轻量健康检查：
        - API key 存在性
        - endpoint 可达性（HEAD 请求，不调用模型；可通过 check_endpoint=False 跳过）

        Returns:
            {ok, total, healthy, results: [{config_id, status, error?}, ...]}
        """
        models = self.list_models()
        results = []
        healthy = 0

        for m in models:
            cid = m["config_id"]
            status = "ok"
            error = None

            if self._use_manager and self._manager:
                v = self._manager.validate_config(cid)
                if not v.get("valid"):
                    status = "api_key_missing"
                    error = v.get("error", "validation failed")
                elif m.get("status") == "disabled":
                    status = "disabled"
                else:
                    # endpoint 可达性（可选、轻量）
                    if check_endpoint:
                        ep = m.get("endpoint") or ""
                        if ep:
                            reachable, err = _check_endpoint_reachable(ep)
                            if not reachable and err:
                                status = "endpoint_unreachable"
                                error = err
                    if status == "ok":
                        healthy += 1
            else:
                # 降级模式：仅检查配置完整性（无法解密凭证）
                if m.get("status") == "disabled":
                    status = "disabled"
                else:
                    # 无法验证 api_key，标记为 unknown
                    status = "unknown"
                    error = "fallback mode: credentials not verified"
                if status == "ok":
                    healthy += 1

            results.append({"config_id": cid, "status": status, "error": error})

        return {
            "ok": healthy == len(models) and len(models) > 0,
            "total": len(models),
            "healthy": healthy,
            "results": results,
        }


def _check_endpoint_reachable(url: str, timeout: float = 1.5) -> tuple[bool, str | None]:
    """
    轻量检查 endpoint 是否可达（HEAD 请求，不调用模型 API）。
    返回 (是否可达, 错误信息或 None)。任一 HTTP 响应（含 404/405）均视为可达。
    """
    if not url or not url.startswith(("http://", "https://")):
        return False, "invalid endpoint url"
    # 剥离模板占位符，避免请求含 {{xxx}} 的 URL
    if "{{" in url:
        url = url.split("{{")[0].rstrip("/")
    if not url:
        return False, "url has no base"
    try:
        req = urllib.request.Request(url, method="HEAD")
        with urllib.request.urlopen(req, timeout=timeout) as _:
            return True, None
    except urllib.error.HTTPError:
        # 任一 HTTP 响应表示 endpoint 可达（404/405 等常见）
        return True, None
    except urllib.error.URLError as e:
        return False, str(e.reason) if e.reason else str(e)
    except OSError as e:
        return False, str(e)
    except Exception as e:
        return False, str(e)


def _main() -> None:
    parser = argparse.ArgumentParser(description="模型发现工具")
    parser.add_argument("--list", action="store_true", help="列出所有可用模型配置")
    parser.add_argument("--check", action="store_true", help="轻量健康检查")
    parser.add_argument("--no-endpoint-check", action="store_true", help="跳过 endpoint 可达性检查（仅验证配置）")
    parser.add_argument("--json", action="store_true", help="JSON 格式输出")
    args = parser.parse_args()

    discovery = ModelDiscovery()

    if args.check:
        out = discovery.check_health(check_endpoint=not args.no_endpoint_check)
    else:
        # 默认或 --list
        models = discovery.list_models()
        out = {"ok": True, "count": len(models), "models": models}

    if args.json or args.check:
        print(json.dumps(out, ensure_ascii=False, indent=2))
    else:
        if args.list:
            for m in out.get("models", []):
                print(f"  {m['config_id']}\t{m['provider']}\t{m['model']}\t{m['endpoint']}\t{m['status']}")


if __name__ == "__main__":
    _main()
