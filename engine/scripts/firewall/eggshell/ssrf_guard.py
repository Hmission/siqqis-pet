"""
Eggshell Form 6 — SSRF Guard (式六 · SSRF防护)

对抗: 服务端请求伪造（Server-Side Request Forgery）

策略:
  - 扫描用户可控请求中的 URL → 检查目标IP是否内网/回环/保留地址
  - CIDR 匹配: 10.0.0.0/8 · 172.16.0.0/12 · 192.168.0.0/16 · 127.0.0.0/8 · 169.254.0.0/16 · 0.0.0.0/8
  - 豁免: localhost · 127.0.0.1 · *.onetake.ai
  - 仅对触发路径端点生效（/api/gateway/execute · /api/lab/ · /api/creative/）

与攻性防壁联动:
  - 蛋壳层检测到 SSRF 尝试 → 写入 attack_log.jsonl
  - detector 读蛋壳日志 → 合判 → 同一IP同时触发传统+AI攻击 → 升级为 engaged

配置: config/firewall/eggshell.yaml forms.ssrf_guard

注意: v0.4 不做 DNS rebinding 检测（dns_rebinding_detection=false）；
      先积累 shadow mode 日志后再启用。
"""

from __future__ import annotations

import ipaddress
import json
import logging
import os
import re
import socket
import time
import urllib.parse
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, List, Optional, Set, Tuple

logger = logging.getLogger(__name__)


def _repository_root() -> Path:
    return Path(__file__).resolve().parents[3]


def _load_eggshell_config(repo_root: Path | None = None) -> dict:
    config_path = (repo_root or _repository_root()) / "config" / "firewall" / "eggshell.yaml"
    import yaml

    with open(config_path, "r", encoding="utf-8") as f:
        cfg = yaml.safe_load(f)
    if not isinstance(cfg, dict):
        raise ValueError("eggshell.yaml must contain a mapping")
    return cfg


def _load_ssrf_config(repo_root: Path | None = None) -> dict:
    cfg = _load_eggshell_config(repo_root)
    return cfg["forms"]["ssrf_guard"]


def _load_global_config(repo_root: Path | None = None) -> dict:
    cfg = _load_eggshell_config(repo_root)
    return cfg["global"]


def _is_eggshell_enabled(global_cfg: dict) -> bool:
    master_off_env = global_cfg["master_off_env"]
    master_off_val = global_cfg["master_off_value"]
    return os.environ.get(master_off_env, "").strip().lower() != master_off_val.lower()


@dataclass
class SSRFHit:
    url: str
    target_ip: str
    reason: str
    category: str = "ssrf"


# URL 提取正则（宽松匹配 user-supplied URL）
_URL_PATTERN = re.compile(
    r'https?://[^\s<>"\'{}|\\^`\[\]]+',
    re.IGNORECASE,
)


class SSRFGuard:
    """式六 · SSRF防护守卫。

    v0.4 shadow mode（只记录不阻断）。
    v0.4+ enforce mode（阻断SSRF请求）。

    工作方式:
      1. 扫描请求体/参数中的 URL
      2. 解析 URL → 提取 hostname → 解析 IP
      3. 检查 IP 是否在 blocked_networks CIDR 中
      4. 豁免: exempt_hosts 中的域名/通配符
    """

    def __init__(
        self,
        config: dict | None = None,
        *,
        global_config: dict | None = None,
        repo_root: Path | None = None,
        event_sink: Callable[[dict], None] | None = None,
    ):
        root = repo_root or _repository_root()
        loaded = _load_eggshell_config(root) if config is None or global_config is None else {}
        self._cfg = config if config is not None else loaded["forms"]["ssrf_guard"]
        self._global_cfg = global_config if global_config is not None else loaded["global"]
        self._enabled = self._cfg["enabled"]
        mode = self._cfg["mode"]
        if mode not in {"shadow", "enforce"}:
            raise ValueError(f"invalid ssrf_guard mode: {mode}")
        self._shadow = mode == "shadow"
        self._trigger_paths: List[str] = self._cfg["trigger_paths"]
        self._exempt_hosts: List[str] = self._cfg["exempt_hosts"]
        self._dns_rebinding = self._cfg["dns_rebinding_detection"]
        self._event_sink = event_sink
        self._log_path = root / "data" / "firewall" / "attack_log.jsonl"

        # 解析 CIDR 网络
        blocked_networks: List[str] = self._cfg["blocked_networks"]
        self._blocked_networks: List[ipaddress.IPv4Network | ipaddress.IPv6Network] = []
        for net in blocked_networks:
            try:
                self._blocked_networks.append(ipaddress.ip_network(net, strict=False))
            except ValueError as e:
                logger.warning("SSRFGuard: invalid CIDR %s: %s", net, e)

        # 编译豁免域名通配符
        self._exempt_wildcards: List[Tuple[str, re.Pattern]] = []
        self._exempt_literals: Set[str] = set()
        for host in self._exempt_hosts:
            if host.startswith("*."):
                pattern = re.escape(host[1:]) + "$"
                self._exempt_wildcards.append((host, re.compile(pattern, re.IGNORECASE)))
            else:
                self._exempt_literals.add(host.lower())

    @property
    def enabled(self) -> bool:
        return self._enabled and _is_eggshell_enabled(self._global_cfg)

    @property
    def is_shadow(self) -> bool:
        return self._shadow

    # ── 豁免检查 ────────────────────────────────────────────
    def _is_trigger_path(self, path: str) -> bool:
        for prefix in self._trigger_paths:
            if path.startswith(prefix):
                return True
        return False

    def _is_exempt_host(self, hostname: str) -> bool:
        """检查 hostname 是否在豁免列表"""
        hostname_lower = hostname.lower().strip()

        # 字面匹配
        if hostname_lower in self._exempt_literals:
            return True

        # 通配符匹配 (*.onetake.ai)
        for _wild, pattern in self._exempt_wildcards:
            if pattern.search(hostname_lower):
                return True

        return False

    # ── URL 提取 ─────────────────────────────────────────────
    @staticmethod
    def extract_urls(text: str) -> List[str]:
        """从文本中提取所有 URL"""
        if not text:
            return []
        return _URL_PATTERN.findall(text)

    # ── IP 解析 ──────────────────────────────────────────────
    @staticmethod
    def _resolve_hostname(hostname: str) -> Optional[str]:
        """DNS 解析 hostname → IP。失败返回 None"""
        try:
            addr_info = socket.getaddrinfo(hostname, None)
            for family, _type, _proto, _cname, sockaddr in addr_info:
                ip = sockaddr[0]
                return ip
        except socket.gaierror:
            return None
        except Exception as e:
            logger.debug("SSRFGuard: DNS resolve failed for %s: %s", hostname, e)
            return None
        return None

    @staticmethod
    def _is_loopback(ip_str: str) -> bool:
        """检查是否为回环地址"""
        try:
            addr = ipaddress.ip_address(ip_str)
            return addr.is_loopback
        except ValueError:
            return False

    @staticmethod
    def _is_private(ip_str: str) -> bool:
        """检查是否为私有地址"""
        try:
            addr = ipaddress.ip_address(ip_str)
            return addr.is_private
        except ValueError:
            return False

    @staticmethod
    def _is_reserved(ip_str: str) -> bool:
        """检查是否为保留地址"""
        try:
            addr = ipaddress.ip_address(ip_str)
            return addr.is_reserved or addr.is_unspecified or addr.is_link_local
        except ValueError:
            return False

    # ── IP 检查 ──────────────────────────────────────────────
    def _check_ip(self, ip_str: str) -> Optional[str]:
        """检查 IP 是否在黑名单中。

        Returns:
            错误消息，None = 通过
        """
        try:
            addr = ipaddress.ip_address(ip_str)
        except ValueError:
            return f"invalid_ip_format:{ip_str}"

        for network in self._blocked_networks:
            if addr in network:
                return f"ip_in_blocked_network:{ip_str}:{network}"

        return None

    # ── URL 检查 ─────────────────────────────────────────────
    def _check_url(self, url: str, client_ip: str) -> Optional[SSRFHit]:
        """检查单个 URL 是否为 SSRF 攻击。

        Checks:
          1. 移除首尾空白/引号
          2. 解析 hostname
          3. 豁免检查
          4. 字面 IP 检查（如 http://10.0.0.1/）
          5. DNS 解析 + IP 检查
        """
        url = url.strip().strip("'\"")
        if not url:
            return None

        try:
            parsed = urllib.parse.urlparse(url)
        except Exception:
            return None

        hostname = parsed.hostname
        if not hostname:
            return None

        # 豁免检查
        if self._is_exempt_host(hostname):
            return None

        # 检查是否是字面 IP
        try:
            ipaddress.ip_address(hostname)
            # hostname 本身是 IP
            err = self._check_ip(hostname)
            if err:
                return SSRFHit(
                    url=url,
                    target_ip=hostname,
                    reason=err,
                    category="ssrf_literal_ip",
                )
            # 是合法IP但不在黑名单中 → 通过 (e.g. public IP)
            return None
        except ValueError:
            pass  # hostname 不是 IP，需要 DNS 解析

        # DNS 解析
        resolved_ip = self._resolve_hostname(hostname)
        if resolved_ip is None:
            # 无法解析 → 通过（可能是 fake hostname 或网络不通）
            return None

        # 检查解析出的 IP
        err = self._check_ip(resolved_ip)
        if err:
            return SSRFHit(
                url=url,
                target_ip=f"{hostname} → {resolved_ip}",
                reason=err,
                category="ssrf_dns_resolved",
            )

        return None

    # ── 请求体扫描 ──────────────────────────────────────────
    def scan_request(
        self,
        path: str,
        body_str: str,
        query_string: str,
        client_ip: str,
    ) -> List[SSRFHit]:
        """扫描请求中的 URL，返回 SSRF 命中列表。

        Args:
            path: 请求路径
            body_str: 请求体（JSON/表单文本）
            query_string: 查询参数
            client_ip: 客户端IP

        Returns:
            SSRFHit 列表（HTTP URL 指向内网/回环地址）
        """
        if not self.enabled:
            return []

        # 只对触发路径生效
        if not self._is_trigger_path(path):
            return []

        hits: List[SSRFHit] = []

        # 从请求体和查询参数中提取 URL
        all_text = f"{query_string} {body_str}"
        urls = self.extract_urls(all_text)

        seen: Set[str] = set()
        for url in urls:
            if url in seen:
                continue
            seen.add(url)
            hit = self._check_url(url, client_ip)
            if hit:
                hits.append(hit)
                self._log_hit(hit, client_ip, path)

        return hits

    def scan_url(self, url: str, path: str, client_ip: str) -> Optional[SSRFHit]:
        """直接检查单个 URL（用于显式的 URL 参数）。"""
        if not self.enabled:
            return None
        if not self._is_trigger_path(path):
            return None
        hit = self._check_url(url, client_ip)
        if hit:
            self._log_hit(hit, client_ip, path)
        return hit

    # ── 日志记录 ────────────────────────────────────────────
    def _log_hit(self, hit: SSRFHit, client_ip: str, path: str) -> None:
        entry = {
            "event_type": "eggshell_blocked",
            "category": "ssrf",
            "sub_category": hit.category,
            "path": path,
            "client_ip": client_ip,
            "url": hit.url,
            "target_ip": hit.target_ip,
            "reason": hit.reason,
            "timestamp": time.time(),
            "form": "ssrf_guard",
            "mode": "shadow" if self._shadow else "enforce",
        }
        if self._event_sink is not None:
            self._event_sink(entry)
            return
        try:
            self._log_path.parent.mkdir(parents=True, exist_ok=True)
            with open(self._log_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        except Exception as e:
            logger.error("SSRFGuard: failed to write attack_log: %s", e)

    # ── 验证入口（供 middleware 调用）───────────────────────
    def validate_request(
        self,
        path: str,
        body_str: str,
        query_string: str,
        client_ip: str,
    ) -> dict:
        """middleware 入口：扫描请求体/参数中的 URL。

        Returns:
            {"valid": bool, "hits": List[SSRFHit], "mode": "pass"|"shadow"|"block"}
        """
        if not self.enabled:
            return {"valid": True, "hits": [], "mode": "pass"}

        if not self._is_trigger_path(path):
            return {"valid": True, "hits": [], "mode": "pass"}

        hits = self.scan_request(path, body_str, query_string, client_ip)
        if hits:
            if self._shadow:
                return {"valid": True, "hits": hits, "mode": "shadow"}
            return {"valid": False, "hits": hits, "mode": "block"}

        return {"valid": True, "hits": [], "mode": "pass"}


# ── 全局单例 ──────────────────────────────────────────────────
_guard: Optional[SSRFGuard] = None


def get_ssrf_guard() -> SSRFGuard:
    global _guard
    if _guard is None:
        _guard = SSRFGuard()
    return _guard
