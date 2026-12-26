"""
端口配置一致性检测 — 以 data/port_service_map.json 为 SSOT，对账重定向表与启动脚本。

SSOT: data/port_service_map.json (JSON, key=port string, value=name+nssm+product_group+startup_script)
对账面:
  A. _phase1_redirect_middleware.py PHASE1_REDIRECT_TABLE 的 port 字段与 SSOT 一致
  B. _phase1_redirect_middleware.py PHASE2_REDIRECT_TABLE 的 port 字段与 SSOT 一致
  C. 各 start_*.py 的 _DEFAULT_PORT 与 SSOT 一致 (advisory)

检测规则:
  - A/B 不一致 → exit 1 (硬拦 — 会直接导致请求 404/转发失效)
  - C 不一致 → exit 0 with warning (软告 — 可能是有意环境覆盖)

用法:
  python scripts/governance/check_port_consistency.py         # 全量对账
  python scripts/governance/check_port_consistency.py --quiet  # 仅出错时打印

返回:
  exit 0: 全部一致 / 仅有 advisory
  exit 1: 硬不一致 (redirect table port mismatch)
"""

import json
import re
import sys
from pathlib import Path
# Windows 管道/PowerShell 重定向下 stdout 回落 GBK，打印 ✅/❌/🔒/↔ 等字符即 UnicodeEncodeError；
# 本脚本判成败只信退出码 → 崩溃会把全绿伪装成失败（家规先例: safe_stage.py / hook_health.py /
# check_code_norms.py）。自含导入 + 异常不抛：补保护绝不反碎宿主脚本。
try:
    import sys as _siqqis_core_guard_sys
    for _siqqis_core_guard_s in (_siqqis_core_guard_sys.stdout, _siqqis_core_guard_sys.stderr):
        if hasattr(_siqqis_core_guard_s, "reconfigure"):
            _siqqis_core_guard_s.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

BASE_DIR = Path(__file__).resolve().parent.parent.parent

PORT_MAP_PATH = BASE_DIR / "data" / "port_service_map.json"
REDIRECT_MW_PATH = BASE_DIR / "human_review" / "api" / "_phase1_redirect_middleware.py"


def load_port_map() -> dict[str, dict] | None:
    """加载 SSOT 端口映射。返回 {port_str: {name, nssm, startup_script, ...}} 或 None。"""
    if not PORT_MAP_PATH.exists():
        print(f"[端口对账] SSOT 缺失: {PORT_MAP_PATH}")
        return None
    try:
        data = json.loads(PORT_MAP_PATH.read_text(encoding="utf-8"))
        return data.get("services", {})
    except Exception as e:
        print(f"[端口对账] SSOT 解析失败: {e}")
        return None


def extract_redirect_table_ports() -> dict[str, dict] | None:
    """解析 _phase1_redirect_middleware.py 中的重定向表，返回 {prefix: {port, successor, desc}}。"""
    if not REDIRECT_MW_PATH.exists():
        print(f"[端口对账] 重定向中间件缺失: {REDIRECT_MW_PATH}")
        return None
    try:
        src = REDIRECT_MW_PATH.read_text(encoding="utf-8")
    except Exception as e:
        print(f"[端口对账] 读取重定向中间件失败: {e}")
        return None

    # 解析 PHASE1_REDIRECT_TABLE 和 PHASE2_REDIRECT_TABLE
    # 格式: "/api/creative/": {"port": 8040, "successor": "creative-server", "desc": "编创中心"},
    pattern = re.compile(
        r'"(/[^"]+)":\s*\{\s*"port":\s*(\d+),\s*"successor":\s*"([^"]+)",\s*"desc":\s*"([^"]+)"\s*\}',
    )
    result: dict[str, dict] = {}
    for m in pattern.finditer(src):
        prefix = m.group(1)
        port = int(m.group(2))
        successor = m.group(3)
        desc = m.group(4)
        result[prefix] = {"port": port, "successor": successor, "desc": desc}
    return result


def extract_startup_default_ports() -> dict[str, dict]:
    """扫描 start_*.py 中的 _DEFAULT_PORT，返回 {script_name: {port, filename}}。"""
    result: dict[str, dict] = {}
    pattern = re.compile(r"_DEFAULT_PORT\s*=\s*(\d+)")
    for p in BASE_DIR.glob("start_*.py"):
        try:
            text = p.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        m = pattern.search(text)
        if m:
            port = int(m.group(1))
            result[p.name] = {"port": port, "filename": p.name}
    return result


def check_redirect_table_vs_ssot(
    ssot: dict[str, dict],
    redirect_table: dict[str, dict],
    table_name: str,
) -> list[str]:
    """对账重定向表与 SSOT。返回错误列表（空=全部一致）。"""
    errors: list[str] = []
    for prefix, entry in redirect_table.items():
        port = entry["port"]
        port_str = str(port)
        successor = entry["successor"]
        desc = entry.get("desc", "")

        if port_str not in ssot:
            errors.append(
                f"[{table_name}] {prefix} → port {port} ({desc}) 在 SSOT 中不存在"
            )
            continue

        ssot_entry = ssot[port_str]
        ssot_name = ssot_entry.get("name", "")

        # 校验 successor name 匹配 SSOT name
        if ssot_name and ssot_name != successor:
            errors.append(
                f"[{table_name}] {prefix} → port {port} successor={successor} "
                f"但 SSOT 中 port {port} 是 {ssot_name}"
            )
    return errors


def check_startup_vs_ssot(
    ssot: dict[str, dict],
    startups: dict[str, dict],
) -> list[str]:
    """对账 start_*.py 端口与 SSOT。返回 advisory 列表（不一致不硬拦）。"""
    advisories: list[str] = []
    # 建 script_name → expected port 反向索引
    script_to_port: dict[str, int] = {}
    for port_str, entry in ssot.items():
        script = entry.get("startup_script", "")
        if script:
            script_to_port[script] = int(port_str)

    for script_name, info in startups.items():
        actual_port = info["port"]
        expected = script_to_port.get(script_name)
        if expected is not None and actual_port != expected:
            advisories.append(
                f"[advisory] {script_name} _DEFAULT_PORT={actual_port} "
                f"但 SSOT 期望 port {expected}"
            )
    return advisories


def main() -> int:
    quiet = "--quiet" in sys.argv

    ssot = load_port_map()
    if ssot is None:
        return 1

    redirect_table = extract_redirect_table_ports()
    if redirect_table is None:
        return 1

    # A. Phase1 重定向表对账
    errors_phase1 = check_redirect_table_vs_ssot(ssot, redirect_table, "PHASE1")

    # B. Phase2 重定向表对账 (同文件，prefix 以 /api/courses/ /api/school/ etc 开头)
    # 已经在 extract_redirect_table_ports 中一起提取了，但语义上 phase2 以不同前缀开头
    # 这里全部统一对账即可
    # 实际上当前实现已覆盖 phase1+phase2 所有条目

    # C. startup 脚本对账
    startups = extract_startup_default_ports()
    advisories_startup = check_startup_vs_ssot(ssot, startups)

    # D. 输出
    total_errors = len(errors_phase1)
    if not quiet:
        if errors_phase1:
            print(f"\n[端口对账] ❌ 检测到 {len(errors_phase1)} 处重定向表端口不一致：")
            for e in errors_phase1:
                print(f"  {e}")
        else:
            print("[端口对账] ✅ 重定向表端口与 SSOT 一致")

        if advisories_startup:
            print(f"\n[端口对账] ⚠️ {len(advisories_startup)} 处 start_*.py 端口与 SSOT 不一致 (advisory)：")
            for a in advisories_startup:
                print(f"  {a}")
        elif not quiet:
            print("[端口对账] ✅ start_*.py 端口与 SSOT 一致")

        if total_errors == 0:
            print(f"[端口对账] 总结: 对账 {len(redirect_table)} 个重定向前缀，0 硬不一致")
    else:
        if total_errors > 0:
            for e in errors_phase1:
                print(f"PORT_CONSISTENCY_ERROR: {e}")

    return 1 if total_errors > 0 else 0


if __name__ == "__main__":
    sys.exit(main())
