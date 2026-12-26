from __future__ import annotations

import ipaddress
import os
from typing import Mapping


def _trusted_proxies(explicit: list[str] | None) -> list[ipaddress._BaseNetwork]:
    values = explicit
    if values is None:
        values = [v.strip() for v in os.getenv("SIQQIS_FIREWALL_TRUSTED_PROXIES", "").split(",") if v.strip()]
    networks = []
    for value in values:
        try:
            networks.append(ipaddress.ip_network(value, strict=False))
        except ValueError as exc:
            raise ValueError(f"invalid trusted proxy: {value}") from exc
    return networks


def client_ip(
    peer: str | None,
    headers: Mapping[str, str],
    *,
    trusted_proxies: list[str] | None = None,
) -> str:
    if not peer:
        return "unknown"
    networks = _trusted_proxies(trusted_proxies)
    try:
        peer_ip = ipaddress.ip_address(peer)
    except ValueError:
        return peer
    if not any(peer_ip in network for network in networks):
        return peer
    forwarded = headers.get("x-forwarded-for", "")
    chain = [part.strip() for part in forwarded.split(",") if part.strip()]
    for candidate in reversed(chain):
        try:
            address = ipaddress.ip_address(candidate)
        except ValueError:
            return "unknown"
        if not any(address in network for network in networks):
            return str(address)
    return "unknown"
