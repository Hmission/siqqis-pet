"""防壁配置路径：出厂 seed 只读，运行期覆盖写 data/firewall/arsenal.runtime.yaml。"""
from __future__ import annotations

from pathlib import Path


def seed_arsenal_path(root: Path) -> Path:
    return Path(root) / "config" / "firewall" / "arsenal.yaml"


def runtime_arsenal_path(root: Path) -> Path:
    return Path(root) / "data" / "firewall" / "arsenal.runtime.yaml"


def effective_arsenal_path(root: Path) -> Path:
    runtime = runtime_arsenal_path(root)
    return runtime if runtime.is_file() else seed_arsenal_path(root)
