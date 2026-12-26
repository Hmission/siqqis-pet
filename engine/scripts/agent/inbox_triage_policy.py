"""Pure policy for king outbox triage.

This module deliberately has no outbox/Guardian imports. The outbox service and
the triage coordinator can both import it without creating an import cycle.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

BASE_DIR = Path(__file__).resolve().parent.parent.parent
CONFIG_PATH = BASE_DIR / "config" / "inbox_triage.json"

KNOWN_PRIORITIES = frozenset({"urgent", "important", "normal"})
KNOWN_SEVERITIES = frozenset(
    {"critical", "important", "high", "error", "normal", "warning", "info", "low", "medium"}
)
BASE_KEEP_PRIORITIES = frozenset({"urgent", "important"})
BASE_KEEP_SEVERITIES = frozenset({"critical", "important", "high", "error"})
BASE_KEEP_SOURCES = frozenset({"self_heal", "security", "secrets"})
BASE_KEEP_KEYWORDS = (
    "失败",
    "错误",
    "异常",
    "超时",
    "阻塞",
    "审批",
    "批准",
    "授权",
    "待确认",
    "确认",
    "决策",
    "待处理",
    "需要处理",
    "fail",
    "failed",
    "error",
    "timeout",
    "blocked",
    "approval",
    "approve",
    "permission",
    "authorization",
    "pending decision",
    "action required",
)

LIFECYCLE_FIELDS = frozenset({"triage", "read_at", "_file", "_inbox_triage_receipts", "_content_hash"})

DEFAULT_CONFIG: Dict[str, Any] = {
    "version": "0.2",
    "enabled": False,
    "mode": "shadow",
    "archive_rules": [],
    "extra_keep_sources": [],
    "extra_keep_keywords": [],
    "every_n_tick": 10,
    "min_interval_s": 600,
    "max_batch": 20,
    "max_archive_per_run": 5,
    "step_budget_ms": 200,
    "outbox_lock_timeout_ms": 100,
    "commit_budget_ms": 250,
    "max_inflight": 1,
    "batch_deadline_s": 30,
    "slow_path": {
        "enabled": False,
        "max_items": 12,
        "max_input_chars": 6000,
        "max_input_tokens": 3000,
        "max_output_tokens": 800,
        "max_provider_attempts_per_batch": 2,
    },
    "max_batches_per_24h": 10,
    "max_reserved_tokens_per_24h": 40000,
    "max_reserved_cost_usd_per_24h": 0.5,
    "retention_days": 30,
}

_SECRET_PATTERNS = (
    re.compile(
        r"(?i)((?:password|passwd|pwd|token|api[_-]?key|apikey|secret|"
        r"access[_-]?key|secret[_-]?key|authorization)\s*[:=]\s*)"
        r"(\"[^\"]{4,}\"|'[^']{4,}'|[^\s,;]{4,})"
    ),
    re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._\-]{10,}"),
    re.compile(
        r"(?i)\b(?:sk-[A-Za-z0-9]{8,}|ghp_[A-Za-z0-9]{20,}|"
        r"xox[baprs]-[A-Za-z0-9-]{10,}|AKIA[0-9A-Z]{16})\b"
    ),
    re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b"),
    re.compile(r"(?i)(https?://)[^/\s:@]+:[^/\s@]+@"),
    re.compile(r"\b[0-9a-fA-F]{32,}\b"),
)


def _canonical_json(data: Any) -> str:
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)


def _deep_merge(base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
    out = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _deep_merge(out[key], value)
        else:
            out[key] = value
    return out


def _as_int(value: Any, default: int, minimum: int = 0, maximum: Optional[int] = None) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return default
    if parsed < minimum:
        return default
    if maximum is not None and parsed > maximum:
        return default
    return parsed


def _as_float(value: Any, default: float, minimum: float = 0.0) -> float:
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return default
    return parsed if parsed >= minimum else default


def _validate_rules(rules: Any) -> str:
    if not isinstance(rules, list):
        return "archive_rules_not_list"
    seen: set[str] = set()
    for rule in rules:
        if not isinstance(rule, dict):
            return "archive_rule_not_object"
        rule_id = str(rule.get("rule_id") or "").strip()
        source = str(rule.get("source") or "").strip()
        if not rule_id:
            return "archive_rule_missing_rule_id"
        if rule_id in seen:
            return f"archive_rule_duplicate:{rule_id}"
        seen.add(rule_id)
        if not source:
            return f"archive_rule_missing_source:{rule_id}"
        if "enabled" in rule and not isinstance(rule["enabled"], bool):
            return f"archive_rule_bad_enabled:{rule_id}"
        if "priority" in rule and str(rule["priority"]) not in KNOWN_PRIORITIES:
            return f"archive_rule_bad_priority:{rule_id}"
        if "severity" in rule and str(rule["severity"]) not in KNOWN_SEVERITIES:
            return f"archive_rule_bad_severity:{rule_id}"
    return ""


def _normalize_config(data: Dict[str, Any]) -> Dict[str, Any]:
    cfg = _deep_merge(DEFAULT_CONFIG, data)
    errors: List[str] = []

    if not isinstance(cfg.get("enabled"), bool):
        errors.append("enabled_not_bool")
    if cfg.get("mode") not in ("shadow", "enforce"):
        errors.append("mode_invalid")
    rules_error = _validate_rules(cfg.get("archive_rules"))
    if rules_error:
        errors.append(rules_error)

    for key in ("extra_keep_sources", "extra_keep_keywords"):
        value = cfg.get(key)
        if not isinstance(value, list) or any(not isinstance(x, str) for x in value):
            errors.append(f"{key}_not_string_list")
        else:
            cfg[key] = [x.strip() for x in value if x.strip()]

    int_fields = {
        "every_n_tick": (1, 10000),
        "min_interval_s": (0, 86400),
        "max_batch": (1, 200),
        "max_archive_per_run": (0, 200),
        "step_budget_ms": (1, 5000),
        "outbox_lock_timeout_ms": (1, 5000),
        "commit_budget_ms": (1, 5000),
        "max_inflight": (1, 10),
        "batch_deadline_s": (1, 600),
        "max_batches_per_24h": (0, 1000),
        "max_reserved_tokens_per_24h": (0, 10_000_000),
        "retention_days": (0, 3650),
    }
    for key, (minimum, maximum) in int_fields.items():
        value = _as_int(cfg.get(key), int(DEFAULT_CONFIG[key]), minimum, maximum)
        if value != cfg.get(key):
            errors.append(f"{key}_invalid")
        cfg[key] = value

    slow = cfg.get("slow_path")
    if not isinstance(slow, dict):
        errors.append("slow_path_not_object")
        slow = dict(DEFAULT_CONFIG["slow_path"])
    slow = _deep_merge(DEFAULT_CONFIG["slow_path"], slow)
    if not isinstance(slow.get("enabled"), bool):
        errors.append("slow_path_enabled_not_bool")
    for key, (minimum, maximum) in {
        "max_items": (0, 200),
        "max_input_chars": (0, 1_000_000),
        "max_input_tokens": (0, 500_000),
        "max_output_tokens": (0, 100_000),
        "max_provider_attempts_per_batch": (0, 10),
    }.items():
        value = _as_int(slow.get(key), int(DEFAULT_CONFIG["slow_path"][key]), minimum, maximum)
        if value != slow.get(key):
            errors.append(f"slow_path_{key}_invalid")
        slow[key] = value
    cfg["slow_path"] = slow

    cfg["max_reserved_cost_usd_per_24h"] = _as_float(
        cfg.get("max_reserved_cost_usd_per_24h"),
        float(DEFAULT_CONFIG["max_reserved_cost_usd_per_24h"]),
        0.0,
    )
    if cfg["max_archive_per_run"] > cfg["max_batch"]:
        errors.append("max_archive_per_run_gt_max_batch")

    if errors:
        cfg["enabled"] = False
        cfg["config_error"] = ";".join(dict.fromkeys(errors))
    else:
        cfg.pop("config_error", None)
    return cfg


def load_config(path: Optional[Path] = None) -> Dict[str, Any]:
    """Load and validate the single triage policy file.

    Missing, unreadable, or invalid config returns a disabled config with an
    explicit config_error. It never silently invents an enabled policy.
    """
    config_path = Path(path) if path else CONFIG_PATH
    if not config_path.exists():
        cfg = _normalize_config({})
        cfg["enabled"] = False
        cfg["config_error"] = "config_missing"
        return cfg
    try:
        data = json.loads(config_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        cfg = _normalize_config({})
        cfg["enabled"] = False
        cfg["config_error"] = f"config_unreadable:{type(exc).__name__}"
        return cfg
    if not isinstance(data, dict):
        cfg = _normalize_config({})
        cfg["enabled"] = False
        cfg["config_error"] = "config_not_object"
        return cfg
    return _normalize_config(data)


def policy_version(config: Dict[str, Any]) -> str:
    payload = {k: v for k, v in (config or {}).items() if k not in ("config_error",)}
    digest = hashlib.sha256(_canonical_json(payload).encode("utf-8")).hexdigest()[:12]
    return f"{payload.get('version', '0.2')}:{digest}"


def redact_sensitive(text: str) -> str:
    """Mask common secret shapes in a bounded, deterministic way.

    This is deliberately best-effort: the caller must still keep messages visible
    when redaction confidence is low.
    """
    out = str(text or "")
    for pattern in _SECRET_PATTERNS:
        groups = pattern.groups
        if groups >= 2:
            out = pattern.sub(lambda m: m.group(1) + "[REDACTED]", out)
        elif groups == 1:
            if pattern.pattern.lower().startswith("(?i)(https?://)"):
                out = pattern.sub(lambda m: m.group(1) + "[REDACTED]@", out)
            else:
                out = pattern.sub(lambda m: m.group(1) + "[REDACTED]", out)
        else:
            out = pattern.sub("[REDACTED]", out)
    return out


def _message_text(message: Dict[str, Any]) -> str:
    return "\n".join(
        str(message.get(key) or "")
        for key in ("source", "title", "body", "action_url", "action_required")
    )


def _keep_sources(config: Dict[str, Any]) -> set[str]:
    return set(BASE_KEEP_SOURCES) | {
        str(x).strip() for x in config.get("extra_keep_sources", []) if str(x).strip()
    }


def _keep_keywords(config: Dict[str, Any]) -> tuple[str, ...]:
    return BASE_KEEP_KEYWORDS + tuple(
        str(x).strip() for x in config.get("extra_keep_keywords", []) if str(x).strip()
    )


def hard_keep(message: Dict[str, Any], config: Dict[str, Any]) -> Dict[str, Any]:
    """Return the non-configurable keep decision for one outbox message.

    The same function is used before classification, inside the outbox commit
    lock, and while computing effective archive state.
    """
    if not isinstance(message, dict):
        return {"keep": True, "reason_code": "unknown_structure"}

    for field in ("id", "source", "title", "body", "priority", "severity", "created_at", "read_at"):
        if field not in message:
            return {"keep": True, "reason_code": f"missing_{field}"}
    if not str(message.get("id") or "").strip():
        return {"keep": True, "reason_code": "empty_id"}
    if not str(message.get("source") or "").strip():
        return {"keep": True, "reason_code": "empty_source"}
    if not isinstance(message.get("title"), str) or not isinstance(message.get("body"), str):
        return {"keep": True, "reason_code": "bad_title_or_body"}
    if str(message.get("priority") or "") not in KNOWN_PRIORITIES:
        return {"keep": True, "reason_code": "unknown_priority"}
    if str(message.get("severity") or "") not in KNOWN_SEVERITIES:
        return {"keep": True, "reason_code": "unknown_severity"}
    if message.get("read_at") is not None:
        return {"keep": True, "reason_code": "already_read"}

    triage = message.get("triage")
    if triage is not None and not isinstance(triage, dict):
        return {"keep": True, "reason_code": "bad_triage"}
    if isinstance(triage, dict) and triage.get("restore_pin") is True:
        return {"keep": True, "reason_code": "restore_pin"}

    source = str(message.get("source") or "").strip()
    priority = str(message.get("priority") or "").strip()
    severity = str(message.get("severity") or "").strip()
    if priority in BASE_KEEP_PRIORITIES:
        return {"keep": True, "reason_code": "priority_keep"}
    if severity in BASE_KEEP_SEVERITIES:
        return {"keep": True, "reason_code": "severity_keep"}
    if source in _keep_sources(config):
        return {"keep": True, "reason_code": "source_keep"}
    if str(message.get("action_url") or "").strip():
        return {"keep": True, "reason_code": "action_url_present"}
    if str(message.get("action_required") or "").strip():
        return {"keep": True, "reason_code": "action_required_present"}

    text = _message_text(message).lower()
    for keyword in _keep_keywords(config):
        if keyword.lower() in text:
            return {"keep": True, "reason_code": f"keyword_keep:{keyword}"}
    return {"keep": False, "reason_code": ""}


def content_hash(message: Dict[str, Any]) -> str:
    payload = {
        key: value
        for key, value in (message or {}).items()
        if key not in LIFECYCLE_FIELDS
    }
    return hashlib.sha256(_canonical_json(payload).encode("utf-8")).hexdigest()


def match_archive_rule(message: Dict[str, Any], config: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Return the first enabled deterministic rule that safely matches, if any."""
    if hard_keep(message, config)["keep"]:
        return None
    title = str(message.get("title") or "")
    for rule in config.get("archive_rules", []):
        if not isinstance(rule, dict) or not rule.get("enabled", True):
            continue
        if str(rule.get("source") or "") != str(message.get("source") or ""):
            continue
        if rule.get("priority") and str(rule["priority"]) != str(message.get("priority") or ""):
            continue
        if rule.get("severity") and str(rule["severity"]) != str(message.get("severity") or ""):
            continue
        if rule.get("title_equals") and title != str(rule["title_equals"]):
            continue
        if rule.get("title_contains") and str(rule["title_contains"]) not in title:
            continue
        if rule.get("event_type") and str(rule["event_type"]) != str(message.get("event_type") or ""):
            continue
        if str(message.get("action_url") or "").strip():
            continue
        return rule
    return None


def effective_archive(message: Dict[str, Any], config: Dict[str, Any]) -> bool:
    """True only when the message is unread and its triage metadata is still valid."""
    if not config.get("enabled"):
        return False
    if not isinstance(message, dict) or message.get("read_at") is not None:
        return False
    triage = message.get("triage")
    if not isinstance(triage, dict):
        return False
    if triage.get("state") != "archived" or triage.get("restore_pin") is True:
        return False
    if triage.get("content_hash") != content_hash(message):
        return False
    if triage.get("policy_version") != policy_version(config):
        return False
    rule_id = str(triage.get("rule_id") or "")
    if not rule_id:
        return False
    rules = {
        str(rule.get("rule_id")): rule
        for rule in config.get("archive_rules", [])
        if isinstance(rule, dict) and rule.get("rule_id")
    }
    rule = rules.get(rule_id)
    if not rule or not rule.get("enabled", True):
        return False
    if hard_keep(message, config)["keep"]:
        return False
    return True


def is_candidate(message: Dict[str, Any], config: Dict[str, Any]) -> bool:
    """Visible unread message that may be classified; archived-valid messages are not."""
    if not isinstance(message, dict) or message.get("read_at") is not None:
        return False
    triage = message.get("triage")
    if isinstance(triage, dict) and triage.get("restore_pin") is True:
        return False
    return not effective_archive(message, config)


def summarize_counts(messages: Iterable[Dict[str, Any]], config: Dict[str, Any]) -> Dict[str, Any]:
    raw = visible = archived = 0
    for message in messages:
        if not isinstance(message, dict) or message.get("read_at") is not None:
            continue
        raw += 1
        if effective_archive(message, config):
            archived += 1
        else:
            visible += 1
    return {"raw_unread": raw, "visible_unread": visible, "archived_unread": archived}