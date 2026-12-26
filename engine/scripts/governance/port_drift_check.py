"""
端口漂移检查 — 以 port_service_map.json 为 SSOT，扫描所有 start_*.py 的 _DEFAULT_PORT 交叉比对。
用法: python scripts/governance/port_drift_check.py [--verbose]
"""
import json, re, sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
SSOT_PATH = REPO_ROOT / "data" / "port_service_map.json"

def load_ssot():
    if not SSOT_PATH.exists():
        print(f"[FATAL] SSOT not found: {SSOT_PATH}"); sys.exit(2)
    with open(SSOT_PATH, "r", encoding="utf-8") as f:
        raw = json.load(f)
    ssot = {}
    services = raw.get("services", raw)  # 兼容扁平/嵌套结构
    for port_str, info in services.items():
        try: int(port_str)
        except (ValueError, TypeError): continue
        ssot[port_str] = {
            "name": info.get("name",""),
            "startup_script": info.get("startup_script",""),
            "deprecated": info.get("deprecated", False)
        }
    return ssot

def scan():
    results = []
    for py_file in sorted(REPO_ROOT.glob("start_*.py")):
        content = py_file.read_text(encoding="utf-8")
        pm = re.search(r"_DEFAULT_PORT\s*=\s*(\d+)", content)
        port = int(pm.group(1)) if pm else None
        nm = re.search(r'_SERVICE_NAME\s*=\s*["\x27]([^"\x27]+)["\x27]', content)
        svc = nm.group(1) if nm else None
        results.append({"file": py_file.name, "path": str(py_file), "port": port, "service_name": svc})
    return results

def main():
    verbose = "--verbose" in sys.argv or "-v" in sys.argv
    print("=== 端口漂移检查 ===")
    ssot = load_ssot(); scripts = scan()
    print(f"  SSOT 服务数: {len(ssot)} | start_*.py: {len(scripts)}")
    drifts = []; missing = []
    for s in scripts:
        if s["port"] is None:
            missing.append(s); continue
        ps = str(s["port"])
        if ps in ssot:
            e = ssot[ps]
            if e["startup_script"] and e["startup_script"] != s["file"]:
                drifts.append(f"SCRIPT: {s['file']} port={s['port']} -> SSOT expects {e['startup_script']}")
            if s["service_name"] and e["name"] and s["service_name"] != e["name"]:
                drifts.append(f"NAME: {s['file']} _SERVICE_NAME='{s['service_name']}' -> SSOT expects '{e['name']}'")
        else:
            drifts.append(f"PORT: {s['file']} port={s['port']} not in SSOT")
    if missing:
        print(f"\n[WARN] 缺少 _DEFAULT_PORT ({len(missing)}):")
        for m in missing: print(f"  - {m['file']}")
    if drifts:
        print(f"\n[DRIFT] {len(drifts)} 处漂移:")
        for d in drifts: print(f"  {d}")
        print(f"\n[FAIL] 端口漂移检查未通过"); sys.exit(1)
    print("\n[PASS] 所有 start_*.py 与 SSOT 一致")
    if missing: print(f"  (提示: {len(missing)} 个 Worker 脚本无 _DEFAULT_PORT，预期行为)")
    if verbose:
        for s in scripts:
            st = "OK" if s["port"] else "??"
            print(f"  {st} {s['file']:40s} port={s['port'] or '?'}  svc={s['service_name'] or '?'}")

if __name__ == "__main__": main()
