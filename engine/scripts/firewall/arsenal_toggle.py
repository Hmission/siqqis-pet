"""SIQQIS_CORE 攻性防壁军械库 · 一键部署/拆除 v0.2

对应 `docs/platform/SIQQIS_FRPC_ATTACK_SURFACE_AND_DECOY.md` §4 工程化 · 一键开关。

CLI:
  python scripts/firewall/arsenal_toggle.py status
  python scripts/firewall/arsenal_toggle.py enable  <weapon>
  python scripts/firewall/arsenal_toggle.py disable <weapon>
  python scripts/firewall/arsenal_toggle.py deploy    --i-am-king
  python scripts/firewall/arsenal_toggle.py teardown                     # 拆除不需要授权
  python scripts/firewall/arsenal_toggle.py clear-master-signal        # 清除服务端核级信号文件

API（给各武器使用）:
  from scripts.firewall.arsenal_toggle import is_enabled
  if is_enabled("kettle_trap"):
      app.include_router(build_router())

HTTP/UI（见 api/siqqis_firewall_control_endpoints.py）:
  apply_set_weapon / apply_deploy / apply_teardown / apply_master_off

设计原则：
  1. 部署需大王双保险（--i-am-king）· 拆除只需一行
  2. SIQQIS_HONEY_TRAPS=off 环境变量立即全局关闭 · 优先级最高
  3. data/firewall/master_off.signal 存在 → 全局视为灭灯（次优先于 env）
  4. 所有 enable/disable 动作入 lineage + logs/firewall/toggle.log
  5. status 支持 --json 机读
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import sys
from pathlib import Path
from typing import Any

try:
    import yaml  # type: ignore
except Exception:  # pragma: no cover
    yaml = None  # type: ignore

ROOT = Path(__file__).resolve().parents[2]
for _path in (ROOT, ROOT / "siqqis_core" / "src"):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

from siqqis_core.firewall.capabilities import (  # noqa: E402
    CAPABILITIES,
    LEGACY_SLOTS,
    RETIRED_SLOTS,
    implementation_exists,
    resolve_slot,
)
from siqqis_core.firewall.events import write_lineage  # noqa: E402
from siqqis_core.firewall.paths import effective_arsenal_path, runtime_arsenal_path, seed_arsenal_path  # noqa: E402
from siqqis_core.firewall.runtime import assess_capabilities  # noqa: E402

SEED_CONFIG_PATH = seed_arsenal_path(ROOT)
RUNTIME_CONFIG_PATH = runtime_arsenal_path(ROOT)
CONFIG_PATH = RUNTIME_CONFIG_PATH
TOGGLE_LOG = ROOT / "logs" / "firewall" / "toggle.log"
MASTER_OFF_SIGNAL = ROOT / "data" / "firewall" / "master_off.signal"

MASTER_OFF_ENV = "SIQQIS_HONEY_TRAPS"
MASTER_OFF_VALUES = {"off", "0", "false", "no", "disabled"}

WEAPON_CATEGORIES = ("weapons", "deception")

# 挂载类武器：宿主需重启后路由/中间件才稳定生效
RESTART_HINT_WEAPONS = frozenset({"detector", "honeytrap", "semantic_guard"})
RESTART_HINT_DECEPTION = frozenset({"deception"})


def _now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat().replace("+00:00", "Z")


def _read_config() -> dict[str, Any]:
    if yaml is None:
        raise RuntimeError("pyyaml not installed · pip install pyyaml")
    path = Path(CONFIG_PATH)
    if not path.exists():
        # 出厂 seed 只读；未写入运行期覆盖时以 seed 为有效配置（测试可 patch CONFIG_PATH 指向临时文件）
        if path == RUNTIME_CONFIG_PATH and SEED_CONFIG_PATH.exists():
            path = SEED_CONFIG_PATH
        else:
            raise FileNotFoundError(f"missing {path}")
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


def _write_config(cfg: dict[str, Any]) -> None:
    if yaml is None:
        raise RuntimeError("pyyaml not installed")
    path = Path(CONFIG_PATH)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(
        yaml.safe_dump(cfg, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )
    os.replace(tmp, path)


def _log(line: str) -> None:
    TOGGLE_LOG.parent.mkdir(parents=True, exist_ok=True)
    with TOGGLE_LOG.open("a", encoding="utf-8") as f:
        f.write(f"{_now()}  {line}\n")


def _master_off() -> bool:
    val = os.environ.get(MASTER_OFF_ENV, "").strip().lower()
    return val in MASTER_OFF_VALUES


def master_signal_active() -> bool:
    """服务端核级灭灯信号（HTTP master_off 会写入）· 与 env 等效。"""
    try:
        return MASTER_OFF_SIGNAL.exists()
    except Exception:
        return False


def set_master_signal(active: bool) -> None:
    MASTER_OFF_SIGNAL.parent.mkdir(parents=True, exist_ok=True)
    if active:
        MASTER_OFF_SIGNAL.write_text(f"set_at={_now()}\nreason=http_or_cli_master_off\n", encoding="utf-8")
        _log("MASTER_OFF_SIGNAL_SET  data/firewall/master_off.signal")
    else:
        try:
            if MASTER_OFF_SIGNAL.exists():
                MASTER_OFF_SIGNAL.unlink()
            _log("MASTER_OFF_SIGNAL_CLEARED")
        except Exception as e:
            _log(f"[master-signal-clear-error] {e}")


def _global_kill_switch() -> bool:
    return _master_off() or master_signal_active()


def _find_weapon(cfg: dict[str, Any], name: str) -> tuple[str, dict[str, Any]] | None:
    canonical = resolve_slot(name)
    if canonical is None or canonical not in CAPABILITIES:
        return None
    for category in WEAPON_CATEGORIES:
        group = cfg.get(category) or {}
        if isinstance(group, dict) and isinstance(group.get(canonical), dict):
            return category, group[canonical]
    return None


def _validate_config_slots(cfg: dict[str, Any]) -> str | None:
    for category in WEAPON_CATEGORIES:
        group = cfg.get(category) or {}
        if not isinstance(group, dict):
            return f"invalid config: {category} must be a mapping"
        for name, weapon in group.items():
            if name in RETIRED_SLOTS:
                return f"retired slot: {name}"
            canonical = resolve_slot(name)
            if canonical is None:
                return f"unknown slot: {name}"
            if canonical != name:
                return f"legacy slot: {name}; use {canonical}"
            if not isinstance(weapon, dict):
                return f"invalid config: {category}.{name} must be a mapping"
    return None


def is_enabled(weapon: str) -> bool:
    """安全关闭语义：未知、退休、未实现、缺配置或全局灭灯均为 False。"""
    if _global_kill_switch():
        return False
    try:
        cfg = _read_config()
        if _validate_config_slots(cfg):
            return False
        found = _find_weapon(cfg, weapon)
        if not found:
            return False
        canonical = resolve_slot(weapon)
        if canonical is None or not implementation_exists(canonical):
            return False
        return bool(found[1].get("enabled", False))
    except Exception:
        return False


def weapon_needs_restart_hint(weapon: str) -> bool:
    canonical = resolve_slot(weapon)
    if canonical is None:
        return False
    try:
        cfg = _read_config()
        found = _find_weapon(cfg, canonical)
    except Exception:
        return False
    if not found:
        return False
    category, _ = found
    if category == "weapons":
        return canonical in RESTART_HINT_WEAPONS
    return canonical in RESTART_HINT_DECEPTION


def _try_lineage(
    action: str,
    target: str,
    detail: dict[str, Any],
    *,
    lineage_type: str = "firewall_toggle",
    actor: str = "cli",
) -> None:
    try:
        write_lineage(
            {
                "type": lineage_type,
                "ts": _now(),
                "trace_id": f"arsenal-toggle-{_dt.datetime.now().strftime('%Y%m%d')}",
                "agent_id": actor,
                "phase": "operational",
                "status": "active",
                "action": action,
                "target": target,
                "detail": detail,
                "master_off_env_set": _master_off(),
                "master_signal_active": master_signal_active(),
            }
        )
    except Exception as exc:
        _log(f"[lineage-error] {type(exc).__name__}: {exc}")


# ----------------------------------------------------------------------------
# Callable API for HTTP / tests
# ----------------------------------------------------------------------------


def apply_set_weapon(
    name: str,
    enabled: bool,
    *,
    i_am_king: bool = False,
    source: str = "api",
) -> tuple[int, str]:
    """返回 (exit_code, message)。"""
    try:
        cfg = _read_config()
    except Exception as exc:
        return 1, str(exc)
    invalid = _validate_config_slots(cfg)
    if invalid:
        return 2, invalid
    if name in RETIRED_SLOTS:
        return 2, f"retired slot: {name}"
    canonical = resolve_slot(name)
    if canonical is None:
        return 2, f"unknown slot: {name}"
    found = _find_weapon(cfg, canonical)
    if not found:
        return 2, f"unknown weapon: {name}"
    cat, weapon = found
    if enabled and not implementation_exists(canonical):
        return 2, f"not implemented: {canonical}"
    if enabled and weapon.get("require_king_live_auth") and not i_am_king:
        return 3, f"'{name}' requires king phrase for enable"
    before = bool(weapon.get("enabled", False))
    weapon["enabled"] = bool(enabled)
    try:
        _write_config(cfg)
    except Exception as e:
        return 1, str(e)
    _log(f"{'ENABLE' if enabled else 'DISABLE'}  {cat}.{canonical}  (before={before})  source={source}")
    _try_lineage(
        action="enable" if enabled else "disable",
        target=f"{cat}.{canonical}",
        detail={"before": before, "after": enabled, "source": source},
        lineage_type="firewall_http_toggle" if source != "cli" else "firewall_toggle",
        actor=source,
    )
    return 0, f"{cat}.{canonical} : {before} → {enabled}"


def _deploy_slots(
    *,
    include_live_required: bool,
    source: str,
    action: str,
    lineage_type: str,
    lineage_action: str | None = None,
) -> tuple[int, str, int]:
    try:
        cfg = _read_config()
    except Exception as exc:
        return 1, str(exc), 0
    invalid = _validate_config_slots(cfg)
    if invalid:
        return 2, invalid, 0

    targets: list[tuple[str, str, dict[str, Any]]] = []
    for category in WEAPON_CATEGORIES:
        for name, weapon in (cfg.get(category) or {}).items():
            try:
                implemented = implementation_exists(name)
            except Exception as exc:
                return 1, f"implementation status unknown for {name}: {type(exc).__name__}", 0
            if not implemented:
                return 2, f"not implemented: {name}", 0
            if weapon.get("require_king_live_auth") and not include_live_required:
                continue
            if weapon.get("enabled"):
                continue
            targets.append((category, name, weapon))

    for _, name, weapon in targets:
        weapon["enabled"] = True
    try:
        _write_config(cfg)
    except Exception as exc:
        return 1, str(exc), 0
    for category, name, _ in targets:
        _log(f"{action.upper()} {category}.{name}  source={source}")
    _try_lineage(
        action=lineage_action or action,
        target="*",
        detail={"changed_count": len(targets), "include_live_required": include_live_required, "source": source},
        lineage_type=lineage_type,
        actor=source,
    )
    return 0, f"{action} enabled {len(targets)} slots", len(targets)


def apply_deploy(
    *,
    i_am_king: bool,
    include_live_required: bool = False,
    source: str = "api",
) -> tuple[int, str, int]:
    if not i_am_king:
        return 2, "refused: king phrase required", 0
    return _deploy_slots(
        include_live_required=include_live_required,
        source=source,
        action="deploy",
        lineage_type="firewall_http_toggle" if source != "cli" else "firewall_toggle",
        lineage_action="deploy_all",
    )


def apply_teardown(*, source: str = "api") -> tuple[int, str, int]:
    try:
        cfg = _read_config()
    except Exception as e:
        return 1, str(e), 0
    changed = 0
    changed_targets: list[tuple[str, str]] = []
    for cat in WEAPON_CATEGORIES:
        group = cfg.get(cat) or {}
        for name, weapon in group.items():
            if not isinstance(weapon, dict):
                return 1, f"invalid config: {cat}.{name} must be a mapping", 0
            if weapon.get("enabled"):
                weapon["enabled"] = False
                changed += 1
                changed_targets.append((cat, name))
    try:
        _write_config(cfg)
    except Exception as e:
        return 1, str(e), 0
    for cat, name in changed_targets:
        _log(f"TEARDOWN {cat}.{name}  source={source}")
    _try_lineage(
        action="teardown_all",
        target="*",
        detail={"changed_count": changed, "source": source},
        lineage_type="firewall_http_toggle" if source != "cli" else "firewall_toggle",
        actor=source,
    )
    return 0, f"disabled {changed} weapons", changed


def apply_master_off(*, source: str = "api") -> tuple[int, str]:
    """teardown + master_off.signal（不改变进程外 env）。"""
    rc, msg, n = apply_teardown(source=source)
    if rc != 0:
        return rc, msg
    set_master_signal(True)
    _try_lineage(
        action="master_off",
        target="*",
        detail={"teardown_weapons": n, "source": source},
        lineage_type="firewall_http_toggle" if source != "cli" else "firewall_toggle",
        actor=source,
    )
    return 0, f"master off: {msg}; signal file set"


def apply_deploy_full(
    *,
    i_am_king: bool,
    i_am_king_full: bool,
    include_live_required: bool = True,
    source: str = "api",
) -> tuple[int, str, int]:
    """主动反制升档：需双短语后启用全部已实现槽位。"""
    if not i_am_king:
        return 2, "refused: --i-am-king", 0
    if not i_am_king_full:
        return 2, "refused: --i-am-king-full required for deploy_full", 0
    return _deploy_slots(
        include_live_required=include_live_required,
        source=source,
        action="deploy_full",
        lineage_type="firewall_http_toggle",
    )


def apply_reset_defaults(*, source: str = "api") -> tuple[int, str]:
    """恢复出厂姿态：删除运行期覆盖（回 seed：边界盾影子开 + 攻性武器全关），并清除 master_off 信号。"""
    path = Path(CONFIG_PATH)
    try:
        if path.exists() and path != SEED_CONFIG_PATH:
            path.unlink()
        elif path == SEED_CONFIG_PATH and path.exists():
            pass
        else:
            # 测试/自定义 CONFIG_PATH：把 seed 内容写回自定义路径，保持可读一致
            if SEED_CONFIG_PATH.exists() and path != SEED_CONFIG_PATH:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(SEED_CONFIG_PATH.read_text(encoding="utf-8"), encoding="utf-8")
        set_master_signal(False)
        _log(f"RESET_DEFAULTS  source={source}")
        _try_lineage(
            action="reset_defaults",
            target="*",
            detail={"source": source},
            lineage_type="firewall_http_toggle" if source != "cli" else "firewall_toggle",
            actor=source,
        )
    except Exception as exc:  # noqa: BLE001
        return 1, f"reset_defaults failed: {type(exc).__name__}: {exc}"
    return 0, "factory defaults restored (boundary shadow on; offensive weapons off)"


# ----------------------------------------------------------------------------
# CLI
# ----------------------------------------------------------------------------


def _slot_issue(name: str) -> tuple[str | None, str | None, str | None]:
    if name in RETIRED_SLOTS:
        return "retired", None, "retired_slot"
    canonical = resolve_slot(name)
    if canonical is None:
        return "unknown", None, "unknown_slot"
    if name in LEGACY_SLOTS:
        return "legacy", canonical, "use_canonical_slot"
    return None, canonical, None


def status() -> dict[str, Any]:
    """返回八域五态真相；未挂载/未运行的证据缺失保持 unknown。"""
    cfg = _read_config()
    configured: dict[str, tuple[str, dict[str, Any]]] = {}
    invalid_slots: list[dict[str, Any]] = []
    categories: dict[str, Any] = {}
    for category in WEAPON_CATEGORIES:
        group = cfg.get(category) or {}
        categories[category] = {}
        if not isinstance(group, dict):
            invalid_slots.append({"name": category, "status": "error", "reason": "category_not_mapping"})
            continue
        for name, weapon in group.items():
            issue, canonical, reason = _slot_issue(name)
            if issue or canonical is None:
                invalid_slots.append({"name": name, "status": issue, "canonical": canonical, "reason": reason})
                categories[category][name] = {
                    "enabled": False,
                    "effective_enabled": False,
                    "data_quality": "error",
                    "status": issue,
                    "reason": reason,
                }
                continue
            if not isinstance(weapon, dict):
                invalid_slots.append({"name": name, "status": "error", "reason": "slot_not_mapping"})
                categories[category][name] = {
                    "enabled": False,
                    "effective_enabled": False,
                    "data_quality": "error",
                    "status": "error",
                    "reason": "slot_not_mapping",
                }
                continue
            configured[canonical] = (category, weapon)
            categories[category][name] = weapon

    states: dict[str, dict[str, bool]] = {}
    source_status: dict[str, str] = {}
    capability_errors: list[dict[str, str]] = []
    for capability in CAPABILITIES:
        weapon = configured.get(capability, (None, {}))[1]
        try:
            implemented = implementation_exists(capability)
            source_status[capability] = "unknown"
        except Exception as exc:
            implemented = False
            source_status[capability] = "error"
            capability_errors.append(
                {"name": capability, "reason": f"implementation_probe_error:{type(exc).__name__}"}
            )
        states[capability] = {
            "configured": bool(weapon.get("enabled", False)),
            "implemented": implemented,
            "mounted": False,
            "running": False,
        }
    assessment = assess_capabilities(states, source_status=source_status)
    for capability, info in assessment["capabilities"].items():
        info["mounted"] = None
        info["running"] = None
        info["observed"] = None
        if source_status[capability] == "error":
            info["implementation_status"] = "unknown"
    for name, (_, weapon) in configured.items():
        info = assessment["capabilities"][name]
        info["enabled"] = bool(weapon.get("enabled", False))
        info["require_king_live_auth"] = bool(weapon.get("require_king_live_auth", False))
        info["note"] = weapon.get("note", "")
        category = configured[name][0]
        categories[category][name] = info

    return {
        "ts": _now(),
        "master_off_env": MASTER_OFF_ENV,
        "master_off_active": _master_off(),
        "master_signal_active": master_signal_active(),
        "global_kill_switch": _global_kill_switch(),
        "capabilities": assessment["capabilities"],
        "effective_on": assessment["effective_on"],
        "observed_fresh_on": None,
        "total": assessment["total"],
        "posture": assessment["posture"],
        "security_verdict": assessment["security_verdict"],
        "data_quality": "error" if invalid_slots or capability_errors else "unknown",
        "data_quality_reason": (
            "invalid_slots"
            if invalid_slots
            else "implementation_probe_error"
            if capability_errors
            else "runtime_state_unobserved"
        ),
        "invalid_slots": invalid_slots,
        "capability_errors": capability_errors,
        "categories": categories,
    }


def cmd_status(args: argparse.Namespace) -> int:
    snapshot = status()
    if args.json:
        print(json.dumps(snapshot, ensure_ascii=False, indent=2))
        return 0
    print(f"SIQQIS_CORE Arsenal Status   {snapshot['ts']}")
    print(f"master off env       {MASTER_OFF_ENV} = " + ("ACTIVE(off)" if _master_off() else "unset/on"))
    print(f"master signal file   {MASTER_OFF_SIGNAL.name} = " + ("ACTIVE" if master_signal_active() else "absent"))
    print(f"posture={snapshot['posture']}  data_quality={snapshot['data_quality']}")
    print("=" * 72)
    for name, info in snapshot["capabilities"].items():
        raw = "ON" if info["configured"] else "off"
        effective = "yes" if info["effective_enabled"] else "no"
        print(
            f"  {name:<24} state={info['state']:<11} raw={raw:<3} "
            f"effective={effective:<3} quality={info['data_quality']}"
        )
    for invalid in snapshot["invalid_slots"]:
        print(f"  INVALID {invalid['name']}: {invalid['status']} ({invalid['reason']})")
    return 0


def _set(name: str, enabled: bool, allow_missing_king: bool = False) -> int:
    rc, msg = apply_set_weapon(name, enabled, i_am_king=allow_missing_king, source="cli")
    if rc == 2:
        print(f"[toggle] {msg}", file=sys.stderr)
        return 2
    if rc == 3:
        print(f"[toggle] '{name}' requires --i-am-king (king live auth)", file=sys.stderr)
        return 3
    if rc != 0:
        print(f"[toggle] {msg}", file=sys.stderr)
        return rc
    print(f"[toggle] {msg}")
    return 0


def cmd_enable(args: argparse.Namespace) -> int:
    return _set(args.name, True, allow_missing_king=args.i_am_king)


def cmd_disable(args: argparse.Namespace) -> int:
    return _set(args.name, False, allow_missing_king=True)


def cmd_deploy(args: argparse.Namespace) -> int:
    rc, msg, _ = apply_deploy(
        i_am_king=args.i_am_king,
        include_live_required=args.include_live_required,
        source="cli",
    )
    if rc == 2:
        print("[deploy] refused: --i-am-king required", file=sys.stderr)
        return 2
    if rc != 0:
        print(f"[deploy] {msg}", file=sys.stderr)
        return rc
    print(f"[deploy] {msg} · remember to restart 8099 to apply route/banner changes")
    return 0


def cmd_teardown(args: argparse.Namespace) -> int:
    rc, msg, _ = apply_teardown(source="cli")
    if rc != 0:
        print(f"[teardown] {msg}", file=sys.stderr)
        return rc
    print(f"[teardown] {msg}")
    print(f"[teardown] note: 如需立即阻断生效中的请求 · 还应设置 {MASTER_OFF_ENV}=off 并重启相关服务")
    return 0


def cmd_clear_master_signal(args: argparse.Namespace) -> int:
    set_master_signal(False)
    print("[clear-master-signal] ok · master_off.signal removed if present")
    return 0


def main() -> int:
    p = argparse.ArgumentParser(description="SIQQIS_CORE Arsenal Toggle · 一键部署/拆除")
    sub = p.add_subparsers(dest="cmd", required=True)

    ps = sub.add_parser("status")
    ps.add_argument("--json", action="store_true")
    ps.set_defaults(func=cmd_status)

    pe = sub.add_parser("enable")
    pe.add_argument("name")
    pe.add_argument("--i-am-king", action="store_true")
    pe.set_defaults(func=cmd_enable)

    pd = sub.add_parser("disable")
    pd.add_argument("name")
    pd.set_defaults(func=cmd_disable)

    pdep = sub.add_parser("deploy")
    pdep.add_argument("--i-am-king", action="store_true")
    pdep.add_argument(
        "--include-live-required",
        action="store_true",
        help="also enable weapons requiring king live presence",
    )
    pdep.set_defaults(func=cmd_deploy)

    pt = sub.add_parser("teardown")
    pt.set_defaults(func=cmd_teardown)

    pc = sub.add_parser("clear-master-signal")
    pc.set_defaults(func=cmd_clear_master_signal)

    args = p.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
