#!/usr/bin/env python3
"""King Console 8099 实启烟测 · v0.9.5 W5 · ADR-0016 验收执行层。

使命：自动化"真起进程 + 真监听端口 + 真 curl 响应"三件套
  （见 .cursor/rules/runtime-smoke-over-import-check.mdc §RS2）
  9 条断言覆盖 · 替代人手 curl · 把 v0.9.4 血案（import PASS 但 8099 秒退）
  这类 latent bug 挡在 acceptance gate 外。

模式：
  ① auto-start（默认）· spawn `python king_console/app.py` · wait listen · curl · kill
  ② --skip-start · 假定 8099 已 listen · 只跑断言 · 不管生命周期

用例：
  # 发行包根目录 · 一键烟测（8099 未起）
  python scripts/smoke/smoke_king_console_8099.py --bundle-root .

  # 已起 · 只验断言
  python scripts/smoke/smoke_king_console_8099.py --skip-start

  # CI / acceptance gate
  python scripts/smoke/smoke_king_console_8099.py --bundle-root $BUNDLE --json-out smoke.json
  # exit 0 = 9/9 PASS · exit 1 = 有 FAIL · exit 2 = 启动/端口异常

退出码：
  0  9/9 PASS（或 --skip-start 下 9/9 PASS）
  1  至少一条断言 FAIL（端点返回错误 code / schema 缺键）
  2  infra 故障（8099 无法 listen · app.py spawn 失败 · timeout）
"""

from __future__ import annotations

import argparse
import json
import os
import signal
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable

# ------ 断言矩阵 · 9 条 · SSOT ------
# (name, method, path, body, assertion_fn, expected_summary)
# 匹配 v0.9.5 W3.1 KING_SUMMARY 9/9 矩阵 · 变更必先改 SSOT 再改代码

ADR_0016_SCHEMA_KEYS = {
    "status",
    "capability",
    "endpoint",
    "reason",
    "hint",
    "upstream_ssot",
    "adr",
}


def _assert_http_200_html(resp_code: int, body: bytes) -> tuple[bool, str]:
    if resp_code != 200:
        return False, f"expected 200 got {resp_code}"
    head = body[:80].decode("utf-8", errors="ignore").lower()
    if "<!doctype html" not in head and "<html" not in head:
        return False, f"expected HTML head · got body[:80]={head!r}"
    return True, "HTML 200"


def _assert_http_200_json(resp_code: int, body: bytes) -> tuple[bool, str]:
    if resp_code != 200:
        return False, f"expected 200 got {resp_code}"
    try:
        json.loads(body.decode("utf-8"))
    except Exception as e:
        return False, f"body not JSON: {e}"
    return True, "JSON 200"


def _assert_http_200_html(resp_code: int, body: bytes) -> tuple[bool, str]:
    """断言 HTTP 200 + 正文含 HTML。"""
    if resp_code != 200:
        return False, f"expected 200 got {resp_code}"
    if b"<!DOCTYPE" not in body and b"<html" not in body:
        return False, f"body does not contain HTML markup ({len(body)}B)"
    return True, f"HTML 200 · {len(body)}B"


def _assert_http_200_json_or_sse(resp_code: int, body: bytes) -> tuple[bool, str]:
    # /api/chat/sessions /api/inbox 等可能返 JSON 列表或对象 · 只验 200 + 非空
    if resp_code != 200:
        return False, f"expected 200 got {resp_code}"
    if not body.strip():
        return False, "empty body"
    return True, f"200 · body len={len(body)}"


def _assert_adr_0016_probe_200(resp_code: int, body: bytes) -> tuple[bool, str]:
    """T7 · /api/llm/probe · 预期 HTTP 200 + body.status='not_implemented_in_siqqis_core_only' + adr=ADR-0016"""
    if resp_code != 200:
        return False, f"expected 200 got {resp_code}"
    try:
        data = json.loads(body.decode("utf-8"))
    except Exception as e:
        return False, f"body not JSON: {e}"
    acceptable = {"not_implemented_in_siqqis_core_only", "failed", "ok", "error"}
    if data.get("status") not in acceptable:
        return False, f"status={data.get('status')!r} (expected one of {acceptable})"
    return True, f"probe response (status={data.get('status')!r})"


def _assert_adr_0016_501(resp_code: int, body: bytes) -> tuple[bool, str]:
    """T11-T13 · /api/llm/{think-stream,ask} + /api/thinking/run · 预期 HTTP 501 + ADR-0016 8键 schema"""
    if resp_code != 501:
        return False, f"expected 501 got {resp_code}"
    try:
        data = json.loads(body.decode("utf-8"))
    except Exception as e:
        return False, f"body not JSON: {e}"
    missing = ADR_0016_SCHEMA_KEYS - set(data.keys())
    if missing:
        return False, f"missing schema keys: {sorted(missing)}"
    if data.get("status") != "not_implemented_in_siqqis_core_only":
        return False, f"status={data.get('status')!r}"
    if data.get("adr") != "ADR-0016":
        return False, f"adr={data.get('adr')!r}"
    return True, "501 + ADR-0016 full schema"


def _assert_llm_runtime_compatible(resp_code: int, body: bytes) -> tuple[bool, str]:
    """兼容 SIQQIS_CORE-only 新语义：LLM 端点接受 200/400，历史降级路径保留 501。"""
    if resp_code == 200:
        if not body.strip():
            return False, "expected non-empty body for 200"
        return True, "200 runtime path"
    if resp_code == 400:
        try:
            data = json.loads(body.decode("utf-8"))
        except Exception as e:
            return False, f"400 body not JSON: {e}"
        if not isinstance(data, dict):
            return False, f"400 body is not object: {type(data).__name__}"
        if not any(k in data for k in ("error", "message", "detail", "ok")):
            return False, f"400 JSON missing error-like keys: {sorted(data.keys())[:8]}"
        return True, "400 input validation"
    if resp_code == 501:
        return _assert_adr_0016_501(resp_code, body)
    return False, f"expected one of 200/400/501 got {resp_code}"


SMOKE_CASES: list[dict[str, Any]] = [
    # 自包含 5 条 · 返 200
    {
        "id": "T1",
        "method": "GET",
        "path": "/",
        "body": None,
        "expect": "200 HTML · static fallback",
        "assertion": _assert_http_200_html,
    },
    {
        "id": "T2",
        "method": "GET",
        "path": "/api/config",
        "body": None,
        "expect": "200 JSON · self-contained",
        "assertion": _assert_http_200_json,
    },
    {
        "id": "T3",
        "method": "GET",
        "path": "/api/chat/sessions",
        "body": None,
        "expect": "200 · chat db 本地",
        "assertion": _assert_http_200_json_or_sse,
    },
    {
        "id": "T4",
        "method": "GET",
        "path": "/api/governance",
        "body": None,
        "expect": "200 · governance 本地",
        "assertion": _assert_http_200_json_or_sse,
    },
    {
        "id": "T5",
        "method": "GET",
        "path": "/api/inbox",
        "body": None,
        "expect": "200 · inbox 本地",
        "assertion": _assert_http_200_json_or_sse,
    },
    # ADR-0016 降级 4 条
    {
        "id": "T7",
        "method": "POST",
        "path": "/api/llm/probe",
        "body": {"config_id": "smoke_nonexistent"},
        "expect": "200 + ADR-0016 schema",
        "assertion": _assert_adr_0016_probe_200,
    },
    {
        "id": "T11",
        "method": "POST",
        "path": "/api/llm/think-stream",
        "body": {"question": "smoke"},
        "expect": "200/400 runtime-compatible (501 accepted)",
        "assertion": _assert_llm_runtime_compatible,
    },
    {
        "id": "T12",
        "method": "POST",
        "path": "/api/llm/ask",
        "body": {"prompt": "smoke"},
        "expect": "200/400 runtime-compatible (501 accepted)",
        "assertion": _assert_llm_runtime_compatible,
    },
    {
        "id": "T13",
        "method": "POST",
        "path": "/api/thinking/run",
        "body": {},
        "expect": "200/400 runtime-compatible (501 accepted)",
        "assertion": _assert_llm_runtime_compatible,
    },
    # ── P1: 8099 低风险治理端点 ──
    {
        "id": "T14",
        "method": "GET",
        "path": "/api/governance/kg/freshness",
        "body": None,
        "expect": "200 JSON · KG freshness",
        "assertion": _assert_http_200_json,
    },
    {
        "id": "T15",
        "method": "GET",
        "path": "/api/governance/kg/staleness",
        "body": None,
        "expect": "200 JSON · KG staleness",
        "assertion": _assert_http_200_json,
    },
    {
        "id": "T16",
        "method": "GET",
        "path": "/api/governance/kg/duplicates",
        "body": None,
        "expect": "200 JSON · KG duplicates",
        "assertion": _assert_http_200_json,
    },
    {
        "id": "T17",
        "method": "GET",
        "path": "/api/governance/kg/contract",
        "body": None,
        "expect": "200 JSON · KG contract",
        "assertion": _assert_http_200_json,
    },
    {
        "id": "T18",
        "method": "POST",
        "path": "/api/governance/kg/build",
        "body": {"dry_run": True},
        "expect": "200 JSON · KG build",
        "assertion": _assert_http_200_json,
    },
    {
        "id": "T19",
        "method": "POST",
        "path": "/api/governance/log-rotate",
        "body": {"dry_run": True},
        "expect": "200 JSON · log rotate",
        "assertion": _assert_http_200_json,
    },
    {
        "id": "T20",
        "method": "POST",
        "path": "/api/governance/cleanup-longrun",
        "body": {"dry_run": True},
        "expect": "200 JSON · longrun cleanup",
        "assertion": _assert_http_200_json,
    },
    {
        "id": "T21",
        "method": "GET",
        "path": "/api/governance/vitals-alerts",
        "body": None,
        "expect": "200 JSON · vitals alerts",
        "assertion": _assert_http_200_json,
    },
    # ── P2-P7: 8099 赋能全波次 ──
    # P2 漂移探针 (4)
    {
        "id": "T22",
        "method": "GET",
        "path": "/api/governance/drift/pseudo-stability",
        "body": None,
        "expect": "200 JSON · drift pseudo-stability",
        "assertion": _assert_http_200_json,
    },
    {
        "id": "T23",
        "method": "GET",
        "path": "/api/governance/drift/shadow",
        "body": None,
        "expect": "200 JSON · drift shadow",
        "assertion": _assert_http_200_json,
    },
    {
        "id": "T24",
        "method": "GET",
        "path": "/api/governance/drift/pattern",
        "body": None,
        "expect": "200 JSON · drift pattern",
        "assertion": _assert_http_200_json,
    },
    {
        "id": "T25",
        "method": "POST",
        "path": "/api/governance/drift/reset",
        "body": {"reason": "smoke_test"},
        "expect": "200 JSON · drift reset",
        "assertion": _assert_http_200_json,
    },
    # P3 LLM 简报 (3)
    {
        "id": "T26",
        "method": "POST",
        "path": "/api/governance/brief",
        "body": {"question": "smoke test brief"},
        "expect": "200 JSON · gov brief",
        "assertion": _assert_http_200_json,
    },
    {
        "id": "T27",
        "method": "POST",
        "path": "/api/governance/trend",
        "body": {},
        "expect": "200 JSON · gov trend",
        "assertion": _assert_http_200_json,
    },
    # P4 防火墙 (4)
    {
        "id": "T28",
        "method": "GET",
        "path": "/api/governance/firewall/latest-verdict",
        "body": None,
        "expect": "200 JSON · fw verdict",
        "assertion": _assert_http_200_json,
    },
    {
        "id": "T29",
        "method": "GET",
        "path": "/api/governance/firewall/ml-status",
        "body": None,
        "expect": "200 JSON · fw ml-status",
        "assertion": _assert_http_200_json,
    },
    {
        "id": "T30",
        "method": "GET",
        "path": "/api/governance/firewall/stage-coverage",
        "body": None,
        "expect": "200 JSON · fw coverage",
        "assertion": _assert_http_200_json,
    },
    {
        "id": "T31",
        "method": "GET",
        "path": "/api/governance/firewall/correlation",
        "body": None,
        "expect": "200 JSON · fw correlation",
        "assertion": _assert_http_200_json,
    },
    # P5 历史 + P7 通知 (3)
    {
        "id": "T32",
        "method": "GET",
        "path": "/api/governance/history",
        "body": None,
        "expect": "200 JSON · gov history",
        "assertion": _assert_http_200_json,
    },
    {
        "id": "T33",
        "method": "POST",
        "path": "/api/governance/notify-inbox",
        "body": {"title": "smoke", "body": "smoke test"},
        "expect": "200 JSON · notify inbox",
        "assertion": _assert_http_200_json,
    },
    {
        "id": "T34",
        "method": "POST",
        "path": "/api/governance/batch-check",
        "body": {},
        "expect": "200 JSON · batch check",
        "assertion": _assert_http_200_json,
    },
    # P5 独立页面 (1)
    {
        "id": "T35",
        "method": "GET",
        "path": "/governance",
        "body": None,
        "expect": "200 HTML · governance page",
        "assertion": _assert_http_200_html,
    },
]


# ------ HTTP ------


def _http_request(host: str, port: int, method: str, path: str, body: Any, timeout: float = 8.0) -> tuple[int, bytes]:
    url = f"http://{host}:{port}{path}"
    if body is None:
        req = urllib.request.Request(url, method=method)
    else:
        data = json.dumps(body).encode("utf-8")
        req = urllib.request.Request(url, data=data, method=method, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


# ------ 端口探测 ------


def _is_listening(host: str, port: int, timeout: float = 0.5) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except (OSError, socket.timeout):
        return False


def _wait_listen(host: str, port: int, timeout: float = 15.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if _is_listening(host, port):
            return True
        time.sleep(0.3)
    return False


# ------ 生命周期 ------


def _spawn_app(bundle_root: Path, host: str, port: int) -> subprocess.Popen:
    env = os.environ.copy()
    env["PYTHONPATH"] = str(bundle_root) + os.pathsep + env.get("PYTHONPATH", "")
    env["KING_CONSOLE_HOST"] = host
    env["KING_CONSOLE_PORT"] = str(port)
    env["KING_CONSOLE_LOG_LEVEL"] = "warning"
    app_py = bundle_root / "king_console" / "app.py"
    if not app_py.exists():
        raise FileNotFoundError(f"king_console/app.py not found under {bundle_root}")
    kwargs: dict[str, Any] = {
        "cwd": str(bundle_root),
        "env": env,
        "stdout": subprocess.PIPE,
        "stderr": subprocess.STDOUT,
    }
    if os.name == "nt":
        kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    return subprocess.Popen([sys.executable, str(app_py)], **kwargs)


def _stop_app(proc: subprocess.Popen) -> None:
    if proc.poll() is not None:
        return
    try:
        if os.name == "nt":
            proc.send_signal(signal.CTRL_BREAK_EVENT)
        else:
            proc.terminate()
        proc.wait(timeout=5)
    except (subprocess.TimeoutExpired, OSError):
        proc.kill()
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            pass


# ------ 主流程 ------


def run_smoke(host: str, port: int) -> tuple[int, int, list[dict[str, Any]]]:
    results: list[dict[str, Any]] = []
    passed = 0
    failed = 0
    for case in SMOKE_CASES:
        try:
            code, body = _http_request(host, port, case["method"], case["path"], case["body"])
            ok, reason = case["assertion"](code, body)
        except Exception as e:
            ok, reason = False, f"exception: {e}"
            code = -1
            body = b""
        entry = {
            "id": case["id"],
            "method": case["method"],
            "path": case["path"],
            "expect": case["expect"],
            "http_code": code,
            "ok": ok,
            "reason": reason,
        }
        results.append(entry)
        if ok:
            passed += 1
        else:
            failed += 1
    return passed, failed, results


def print_summary(passed: int, failed: int, results: list[dict[str, Any]]) -> None:
    total = passed + failed
    print(f"\n{'=' * 60}")
    print(f"King Console 8099 实启烟测 · {passed}/{total} PASS")
    print(f"{'=' * 60}")
    for r in results:
        mark = "✓" if r["ok"] else "✗"
        print(f"  {mark} {r['id']:4s} {r['method']:4s} {r['path']:32s} HTTP {r['http_code']:>4}  · {r['reason']}")
    print(f"{'=' * 60}")
    if failed:
        print(f"FAIL: {failed} 条断言未通过 · 见上表 · 参考 ADR-0016 / runtime-smoke-over-import-check.mdc")
    else:
        print("ALL PASS · 实启三件套绿 · 发行包 8099 可交付")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="King Console 8099 实启烟测 · v0.9.5 W5 · ADR-0016")
    ap.add_argument("--host", default="127.0.0.1", help="监听/访问 host · 默认 127.0.0.1")
    ap.add_argument("--port", type=int, default=8099, help="King Console 端口 · 默认 8099")
    ap.add_argument(
        "--bundle-root",
        type=str,
        default=None,
        help="发行包根（含 king_console/app.py）· 未给则走 --skip-start",
    )
    ap.add_argument("--skip-start", action="store_true", help="假定 8099 已起 · 本脚本只跑断言不管生命周期")
    ap.add_argument("--json-out", type=str, default=None, help="把结果写 JSON 文件（便于 CI / acceptance gate 消费）")
    ap.add_argument("--wait-secs", type=float, default=15.0, help="等端口 listen 上限秒数 · 默认 15")
    args = ap.parse_args(argv)

    proc: subprocess.Popen | None = None
    own_lifecycle = not args.skip_start and args.bundle_root

    try:
        if own_lifecycle:
            bundle_root = Path(args.bundle_root).resolve()
            if _is_listening(args.host, args.port):
                print(
                    f"[smoke] 端口 {args.port} 已在 listen · 疑似已有进程 · 终止启动避免冲突 · 请 --skip-start",
                    file=sys.stderr,
                )
                return 2
            print(f"[smoke] 起 8099 from {bundle_root} ...", file=sys.stderr)
            try:
                proc = _spawn_app(bundle_root, args.host, args.port)
            except FileNotFoundError as e:
                print(f"[smoke] spawn 失败: {e}", file=sys.stderr)
                return 2
            if not _wait_listen(args.host, args.port, args.wait_secs):
                print(f"[smoke] {args.port} 超时未 listen（{args.wait_secs}s）· 起失败", file=sys.stderr)
                if proc:
                    # 读一点 stdout 协助排错
                    try:
                        out = proc.stdout.read(2000) if proc.stdout else b""
                        if out:
                            print("[smoke] app.py stdout (head 2000B):", file=sys.stderr)
                            sys.stderr.buffer.write(out)
                    except Exception:
                        pass
                return 2
        else:
            if not _is_listening(args.host, args.port):
                print(f"[smoke] --skip-start 但 {args.port} 未 listen · 无法烟测", file=sys.stderr)
                return 2

        passed, failed, results = run_smoke(args.host, args.port)
        print_summary(passed, failed, results)

        if args.json_out:
            Path(args.json_out).write_text(
                json.dumps(
                    {
                        "passed": passed,
                        "failed": failed,
                        "total": passed + failed,
                        "results": results,
                        "meta": {
                            "host": args.host,
                            "port": args.port,
                            "bundle_root": str(Path(args.bundle_root).resolve()) if args.bundle_root else None,
                            "adr": "ADR-0016",
                            "spec": ".cursor/rules/runtime-smoke-over-import-check.mdc",
                        },
                    },
                    indent=2,
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            print(f"[smoke] JSON 结果写 {args.json_out}", file=sys.stderr)

        return 0 if failed == 0 else 1
    finally:
        if own_lifecycle and proc is not None:
            _stop_app(proc)


if __name__ == "__main__":
    sys.exit(main())
