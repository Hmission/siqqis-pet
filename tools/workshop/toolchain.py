"""工坊工具链寻址：显式配置 > env > 报未就位。

为什么不靠目录几何推导：工坊从 <spike>/workshop/ 迁到 <repo>/tools/workshop/ 后，
ROOT/DEPLOY 的父级深度变了，PUBLIC/PACKS/SEE/PSD2LIVE/HF_HOME 五个派生路径同时
指向不存在的位置，而可用性判据只看「脚本在不在」→ 报可用但一跑就废。
仓内路径按布局固定；外部环境一律显式配置，未配置就是 None，不猜一个假路径。
"""

from __future__ import annotations

import json
import os
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
APP = REPO / "apps" / "pet"
CONFIG_PATH = REPO / "config" / "workshop.json"

CONTRACT = "docs/ai/TOOLCHAIN_CONTRACT.md"


def _merge_config(base: dict, local: dict) -> dict:
    out = dict(base or {})
    if not isinstance(local, dict):
        return out
    for key, value in local.items():
        if key in ("providers", "toolchain") and isinstance(value, dict):
            merged = dict(out.get(key) or {}) if isinstance(out.get(key), dict) else {}
            merged.update(value)
            out[key] = merged
        elif value is not None:
            out[key] = value
    return out


def _local_config_path() -> Path | None:
    env_path = os.environ.get("PET_WORKSHOP_LOCAL_CONFIG")
    if env_path is not None:
        return Path(env_path) if env_path else None
    return CONFIG_PATH.with_name("workshop.local.json")


def load_config() -> dict:
    try:
        base = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        base = {}
    local_path = _local_config_path()
    if local_path:
        try:
            local = json.loads(local_path.read_text(encoding="utf-8"))
            return _merge_config(base, local)
        except (OSError, ValueError):
            pass
    return base


def _pick(tc: dict, key: str, env_key: str) -> Path | None:
    raw = tc.get(key) or os.environ.get(env_key)
    return Path(raw) if raw else None


def resolve(cfg: dict | None = None, env: dict | None = None) -> dict:
    cfg = cfg if cfg is not None else load_config()
    env = env if env is not None else os.environ
    tc = cfg.get("toolchain") or {}

    def pick(key: str, env_key: str) -> Path | None:
        raw = tc.get(key) or env.get(env_key)
        return Path(raw) if raw else None

    see = pick("see_through_dir", "PET_SEE_THROUGH_DIR")
    see_py = pick("see_through_python", "PET_SEE_THROUGH_PY")
    if see and not see_py:
        # venv 位置是 See-through 自己的约定，属仓外布局的已知默认，允许推导；
        # 但 see 本身必须显式配置，不在这里猜。
        cand = see / ".venv3" / "Scripts" / "python.exe"
        see_py = cand if cand.is_file() else None

    return {
        "repo": REPO,
        "jobs_dir": HERE / "jobs",
        "public_dir": APP / "public",
        "packs_dir": APP / "public" / "petpacks",
        "see_dir": see,
        "see_python": see_py,
        "psd2live_exe": pick("psd2live_exe", "PET_PSD2LIVE_EXE"),
        "model_cache_dir": pick("model_cache_dir", "PET_MODEL_CACHE"),
        "workshop_python": cfg.get("python") or env.get("PET_WORKSHOP_PY"),
    }


def require(paths: dict, key: str, label: str, section: str) -> Path:
    """取一个必须就位的外部工具路径；未配置就明确报错并指向契约章节。"""
    value = paths.get(key)
    if not value:
        raise RuntimeError(
            f"{label}未配置。请在 config/workshop.json 的 toolchain.{key} 填写路径，"
            f"或设对应环境变量。部署方法见 {CONTRACT}#{section}"
        )
    if not Path(value).exists():
        raise RuntimeError(
            f"{label}配置了但路径不存在：{value}。请核对安装位置，"
            f"或按 {CONTRACT}#{section} 重新部署"
        )
    return Path(value)


def readiness(paths: dict, cfg: dict | None = None) -> list[dict]:
    """逐件真探测，供 /api/pet/capabilities 的 stages[] 消费。缺件给方法指针，不假绿。"""
    cfg = cfg if cfg is not None else load_config()
    prov_id = cfg.get("image_provider")
    prov_cfg = (cfg.get("providers") or {}).get(prov_id or "") or {}

    def stage(sid, label, ready, required, missing, section):
        return {
            "id": sid, "label": label, "ready": bool(ready), "required": required,
            "missing": None if ready else missing,
            "method_ref": None if ready else f"{CONTRACT}#{section}",
        }

    gen_ready = bool(prov_id) and bool(prov_cfg.get("base_url") or prov_cfg.get("monitor_base"))
    see_ok = bool(paths.get("see_dir") and paths["see_dir"].exists()
                  and paths.get("see_python") and paths["see_python"].exists())
    psd_ok = bool(paths.get("psd2live_exe") and paths["psd2live_exe"].exists())

    return [
        stage("generate", "生成原图", gen_ready, False,
              "未配置生图 provider（仅文字生成需要；可改用上传图片）", "051-生图"),
        stage("decompose", "拆层", see_ok, True,
              "See-through 未就位（需 GPU + 权重）", "052-拆层see-through"),
        stage("rig", "绑骨", psd_ok, True,
              "PSD2Live.exe 未就位", "053-绑骨psd2live"),
        stage("package", "打包入衣橱", True, True, None, "04-皮肤管理--衣橱"),
    ]