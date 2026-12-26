"""
SIQQIS_CORE-IND-11: 分层配置加载器

加载顺序：SIQQIS_CORE defaults → 业务 overrides → 环境变量
支持 CLI: siqqis_core config show / siqqis_core config validate
"""

from __future__ import annotations

import os
import logging
from pathlib import Path
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)

_ROOT = Path(__file__).resolve().parent.parent.parent.parent.parent
_DEFAULTS_DIR = _ROOT / "siqqis_core" / "src" / "siqqis_core" / "config" / "defaults"
_OVERRIDE_DIR_ENV = "SIQQIS_CONFIG_OVERRIDE_DIR"
_DEFAULT_OVERRIDE_DIR = _ROOT / "apps" / "onetake" / "config" / "overrides"


def _load_yaml(path: Path) -> Dict:
    if not path.exists():
        return {}
    try:
        import yaml

        with open(path, "r", encoding="utf-8") as f:
            return yaml.safe_load(f) or {}
    except Exception as e:
        logger.warning("Failed to load %s: %s", path, e)
        return {}


def _deep_merge(base: Dict, override: Dict) -> Dict:
    """递归合并字典，override 覆盖 base"""
    result = base.copy()
    for key, value in override.items():
        if key in result and isinstance(result[key], dict) and isinstance(value, dict):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = value
    return result


def _apply_env_vars(config: Dict, prefix: str = "SIQQIS_") -> Dict:
    """从环境变量覆盖配置（SIQQIS_SECTION__KEY=value）"""
    for env_key, env_val in os.environ.items():
        if not env_key.startswith(prefix):
            continue
        parts = env_key[len(prefix) :].lower().split("__")
        d = config
        for p in parts[:-1]:
            if p not in d:
                d[p] = {}
            d = d[p]
        d[parts[-1]] = env_val
    return config


class LayeredConfigLoader:
    """三层配置加载器"""

    def __init__(self, override_dir: Optional[Path] = None):
        self._override_dir = override_dir or Path(os.environ.get(_OVERRIDE_DIR_ENV, str(_DEFAULT_OVERRIDE_DIR)))
        self._cache: Dict[str, Dict] = {}

    def load(self, config_name: str) -> Dict:
        """加载指定配置文件（不含 .yaml 后缀）"""
        if config_name in self._cache:
            return self._cache[config_name]

        defaults = _load_yaml(_DEFAULTS_DIR / f"{config_name}.yaml")
        overrides = _load_yaml(self._override_dir / f"{config_name}.yaml")

        merged = _deep_merge(defaults, overrides)
        merged = _apply_env_vars(merged)

        self._cache[config_name] = merged
        return merged

    def load_with_source(self, config_name: str) -> Dict[str, Any]:
        """加载配置并标注来源"""
        defaults = _load_yaml(_DEFAULTS_DIR / f"{config_name}.yaml")
        overrides = _load_yaml(self._override_dir / f"{config_name}.yaml")
        merged = _deep_merge(defaults, overrides)
        merged = _apply_env_vars(merged)

        sources = {}
        for key in merged:
            if key in overrides:
                sources[key] = "override"
            elif key in defaults:
                sources[key] = "default"
            else:
                sources[key] = "env"

        return {"config": merged, "sources": sources}

    def reload(self, config_name: Optional[str] = None) -> None:
        """重载配置"""
        if config_name:
            self._cache.pop(config_name, None)
        else:
            self._cache.clear()

    def validate(self, config_name: str) -> Dict[str, Any]:
        """校验配置合法性"""
        config = self.load(config_name)
        errors = []
        warnings = []

        if not config:
            errors.append(f"配置 '{config_name}' 为空")

        default_path = _DEFAULTS_DIR / f"{config_name}.yaml"
        if not default_path.exists():
            warnings.append(f"SIQQIS_CORE 默认配置不存在: {default_path}")

        return {
            "valid": len(errors) == 0,
            "errors": errors,
            "warnings": warnings,
            "keys": len(config),
        }


_loader: Optional[LayeredConfigLoader] = None


def get_config_loader() -> LayeredConfigLoader:
    global _loader
    if _loader is None:
        _loader = LayeredConfigLoader()
    return _loader


def main():
    """CLI: siqqis_core config show/validate"""
    import argparse, json

    parser = argparse.ArgumentParser(description="SIQQIS_CORE Config CLI")
    parser.add_argument("action", choices=["show", "validate"])
    parser.add_argument("config_name", nargs="?", default="gateway_config")
    args = parser.parse_args()

    loader = LayeredConfigLoader()
    if args.action == "show":
        result = loader.load_with_source(args.config_name)
        print(json.dumps(result, indent=2, ensure_ascii=False, default=str))
    elif args.action == "validate":
        result = loader.validate(args.config_name)
        print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
