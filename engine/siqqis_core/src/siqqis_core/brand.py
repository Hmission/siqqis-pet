"""Single brand manifest loader for 硅炁 siqqis (siqqis.brand.v1).

Brand layer is separate from engine layer. External product name comes from
config/siqqis_brand.json; internal engine codename SIQQIS_CORE stays in code/packages.
No fallback: a missing or invalid manifest raises.
"""

from __future__ import annotations

import json
from pathlib import Path

from utils.storage_roots import PROJECT_ROOT

BRAND_MANIFEST = PROJECT_ROOT / "config" / "siqqis_brand.json"
SCHEMA = "siqqis.brand.v1"
REQUIRED = ("schema", "product_zh", "product_en", "engine_codename", "sanskrit", "tagline_zh",
            "philosophy_zh", "growth_doctrine_zh")


def load_brand() -> dict:
    data = json.loads(BRAND_MANIFEST.read_text(encoding="utf-8"))
    if data.get("schema") != SCHEMA:
        raise ValueError(f"unsupported brand schema: {data.get('schema')!r}")
    for key in REQUIRED:
        if not data.get(key):
            raise ValueError(f"brand manifest missing required field: {key}")
    return data


def external_title() -> str:
    brand = load_brand()
    return f"{brand['product_zh']} {brand['product_en']}"


def philosophy_title() -> str:
    """ADR-0413：哲学 + 产品名，供观测面主标题投影（不引入第二套隐喻）。"""
    brand = load_brand()
    return f"{brand['philosophy_zh']}的{brand['product_zh']}"