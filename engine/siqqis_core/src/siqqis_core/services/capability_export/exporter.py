"""
Capability exporter and signer.

修改前置条件:
- 必读 `docs/platform/SIQQIS_SIQQIS_CAPABILITY_PACK_AND_SYNC_SPEC.md`

修改约束:
- 只导出签名后的能力产物
- 不负责网络传输，只负责文件导出与 manifest 生成
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import hmac
import json
from pathlib import Path
from typing import Any

from siqqis_core.services.capability_compiler.pack_schema import CapabilityPack, canonical_json, utc_now_iso

__siqqis_core_manifest__ = {
    "dimension": "self_programming",
    "domain": "capability_enablement",
    "capabilities": [
        {
            "id": "capability_exporter",
            "type": "service",
            "tier": "core",
            "health_probe": "CapabilityExporter.export_pack",
            "observability_surface": {
                "siqqis_panel": None,
                "api_endpoint": None,
                "rationale_if_none": (
                    "离线签名 + 落盘 · CapabilityExporter.export_pack / write_manifest 文件导出链 · "
                    "无运行时 API · 不适合 file_exists 目录探针。"
                    "治理侧以 manifest 条目 + starmap 对齐报告 + 导出 manifest 签名为准。"
                    "SOP §八 C8 元元治理铁律已覆盖。"
                ),
            },
            "upstream": ["capability_pack_schema", "capability_pack_compiler"],
            "downstream": ["data/capability_packs/", "data/manifests/export_manifest.json"],
        }
    ],
}


@dataclass(slots=True)
class CapabilitySigner:
    secret: str
    key_id: str = "siqqis_core-capability-signer-v1"
    algo: str = "hmac-sha256-v1"

    def _digest(self, payload: dict[str, Any]) -> str:
        return "sha256:" + hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()

    def sign(self, pack: CapabilityPack) -> dict[str, Any]:
        unsigned = pack.unsigned_dict()
        digest = self._digest(unsigned)
        signature = hmac.new(
            self.secret.encode("utf-8"),
            canonical_json(unsigned).encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()
        return {
            "algo": self.algo,
            "key_id": self.key_id,
            "digest": digest,
            "signed_at": utc_now_iso(),
            "signature": signature,
        }

    def verify(self, payload: dict[str, Any]) -> bool:
        signature_block = payload.get("signature") or {}
        unsigned = dict(payload)
        unsigned.pop("signature", None)
        expected = self.sign(CapabilityPack(unsigned))
        return (
            signature_block.get("algo") == expected["algo"]
            and signature_block.get("key_id") == expected["key_id"]
            and signature_block.get("digest") == expected["digest"]
            and signature_block.get("signature") == expected["signature"]
        )


class CapabilityExporter:
    """Export capability packs to a signed file tree plus manifest."""

    def __init__(self, export_root: str | Path, signer: CapabilitySigner):
        self.export_root = Path(export_root)
        self.signer = signer
        self.pack_root = self.export_root / "capability_packs"
        self.manifest_root = self.export_root / "manifests"

    def export_pack(self, pack: CapabilityPack) -> dict[str, Any]:
        signed_pack = pack.with_signature(self.signer.sign(pack))
        capability_id = signed_pack.metadata["capability_id"]
        pack_dir = self.pack_root / capability_id
        pack_dir.mkdir(parents=True, exist_ok=True)
        pack_path = pack_dir / "capability_pack.json"
        pack_path.write_text(
            json.dumps(signed_pack.to_dict(), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return {
            "capability_id": capability_id,
            "version": signed_pack.metadata["version"],
            "digest": signed_pack.signature["digest"],
            "path": str(pack_path),
        }

    def write_manifest(self, entries: list[dict[str, Any]]) -> Path:
        self.manifest_root.mkdir(parents=True, exist_ok=True)
        manifest_path = self.manifest_root / "export_manifest.json"
        manifest_payload = {
            "export_version": utc_now_iso(),
            "packs": [
                {
                    "capability_id": entry["capability_id"],
                    "version": entry["version"],
                    "digest": entry["digest"],
                    "path": entry["path"],
                }
                for entry in entries
            ],
        }
        manifest_path.write_text(
            json.dumps(manifest_payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return manifest_path
