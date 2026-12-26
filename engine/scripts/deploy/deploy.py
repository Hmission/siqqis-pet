"""
本地轻量 CI/CD 部署脚本

用法:
    python scripts/deploy/deploy.py test     — 重启测试环境 (端口 8000)
    python scripts/deploy/deploy.py prod     — 合并 develop→main，重启生产环境 (端口 8001)
    python scripts/deploy/deploy.py status   — 查看两个环境当前运行状态
    python scripts/deploy/deploy.py rollback — 回滚生产环境到上一个 commit

设计原则:
    - 零外部依赖（只用标准库 + 项目已有依赖）
    - Windows 兼容（本地服务器是 Windows）
    - 失败即停，不做半吊子操作
    - 人话输出，大王看得懂
"""

import argparse
import json
import os
import re
import signal
import socket
import subprocess
import sys
import time
import urllib.request
from datetime import datetime
from pathlib import Path

# ──────────────────────────── 常量 ────────────────────────────

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
_NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
LOG_DIR = PROJECT_ROOT / "logs"
LOG_DIR.mkdir(exist_ok=True)
VIDEO_CENTER_MEDIA_ENV_KEY = "VIDEO_CENTER_MEDIA_PUBLIC_BASE_URL"
VIDEO_CENTER_TICKETS_BATCH_LIMIT = 100

from scripts.testing.check_video_center_media_direct_readiness import run_preflight

ENV_CONFIG = {
    "test": {
        "port": 8000,
        "script": "start_review_server.py",
        "env_file": ".env.development",
        "branch": "develop",
        "label": "测试环境",
        "log_file": LOG_DIR / "test_server.log",
    },
    "prod": {
        "port": 8001,
        "script": "start_production_server.py",
        "env_file": ".env.production",
        "branch": "main",
        "label": "生产环境",
        "log_file": LOG_DIR / "prod_server.log",
    },
}

HEALTH_CHECK_TIMEOUT = 60  # 秒
HEALTH_CHECK_INTERVAL = 2  # 秒
READINESS_PATH = "/health/ready"
STARTUP_GRACE_EXTENSION_SECONDS = 45
VIDEO_CENTER_FEED_QUERY = "limit=120&status=success,completed&eligibility=video_center&include_detail=true"


# ──────────────────────────── 工具函数 ────────────────────────────


def _print(msg: str, level: str = "info"):
    """统一输出格式"""
    icons = {"info": "[*]", "ok": "[OK]", "warn": "[!]", "err": "[ERR]", "step": "[>>]"}
    icon = icons.get(level, "[*]")
    print(f"  {icon} {msg}")


def _run_git(args: list, check: bool = True) -> subprocess.CompletedProcess:
    """执行 git 命令"""
    cmd = ["git"] + args
    result = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        cwd=str(PROJECT_ROOT),
        encoding="utf-8",
        creationflags=_NO_WINDOW,
    )
    if check and result.returncode != 0:
        _print(f"git {' '.join(args)} 失败: {result.stderr.strip()}", "err")
        sys.exit(1)
    return result


def _env_file_path(env_name: str) -> Path:
    cfg = ENV_CONFIG[env_name]
    return PROJECT_ROOT / str(cfg["env_file"])


def _read_env_var(env_name: str, key: str) -> str:
    path = _env_file_path(env_name)
    if not path.exists():
        return ""
    try:
        for raw_line in path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in raw_line:
                continue
            current_key, current_value = raw_line.split("=", 1)
            if current_key.strip() == key:
                return current_value.strip()
    except Exception:
        return ""
    return ""


def _write_env_var(env_name: str, key: str, value: str | None) -> tuple[str, str]:
    path = _env_file_path(env_name)
    old_raw = path.read_text(encoding="utf-8") if path.exists() else ""
    had_trailing_newline = old_raw.endswith("\n")
    lines = old_raw.splitlines()
    next_lines: list[str] = []
    old_value = ""
    found = False
    for raw_line in lines:
        if "=" not in raw_line:
            next_lines.append(raw_line)
            continue
        current_key, current_value = raw_line.split("=", 1)
        if current_key.strip() != key:
            next_lines.append(raw_line)
            continue
        found = True
        old_value = current_value.strip()
        if value is not None:
            next_lines.append(f"{key}={value}")
    if value is not None and not found:
        if next_lines and next_lines[-1].strip():
            next_lines.append("")
        next_lines.append(f"{key}={value}")
    new_raw = "\n".join(next_lines)
    if next_lines and (had_trailing_newline or value is not None):
        new_raw += "\n"
    path.write_text(new_raw, encoding="utf-8")
    return old_value, "" if value is None else value


def _restart_test_env() -> None:
    cfg = ENV_CONFIG["test"]
    if _check_port(cfg["port"]):
        if not _kill_port(cfg["port"], cfg["label"]):
            sys.exit(1)
    if not _start_server("test"):
        sys.exit(1)
    if _health_check(cfg["port"], cfg["label"], "test"):
        _ensure_companion_modules()
        _print("测试环境已按新配置重启完成", "ok")
        return
    _print("测试环境重启后健康检查失败，请检查 logs/test_server.log", "err")
    sys.exit(1)


def _print_preflight_result(result: dict) -> None:
    order = [
        ("DNS", "dns"),
        ("Tickets", "tickets"),
        ("Decision", "decision"),
        ("Playback Host", "playback_host"),
        ("Stream", "stream"),
    ]
    for label, key in order:
        payload = result.get(key)
        if not payload:
            continue
        ok = payload.get("ok")
        level = "ok" if ok else "warn"
        detail = json.dumps(payload, ensure_ascii=False)
        _print(f"{label}: {detail}", level)


def _resolve_test_media_base_url(media_base_url: str) -> tuple[str, str]:
    explicit = str(media_base_url or "").strip()
    if explicit:
        return explicit, "arg"
    configured = _read_env_var("test", VIDEO_CENTER_MEDIA_ENV_KEY)
    if configured:
        return configured, "env"
    return "https://media.onetake.world", "default"


def _http_get_json(url: str, timeout: int = 15) -> dict:
    req = urllib.request.Request(url, method="GET")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8") or "{}")


def _http_get_text(url: str, timeout: int = 15) -> str:
    req = urllib.request.Request(url, method="GET")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="ignore")


def _http_post_json(url: str, payload: dict, timeout: int = 15) -> dict:
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8") or "{}")


def _extract_execution_ids_from_videos_html(page_html: str) -> list[str]:
    results: list[str] = []
    seen: set[str] = set()
    normalized = str(page_html or "").replace('\\"', '"')
    pattern = re.compile(r'"executionId":"([^"]+)"')
    for execution_id in pattern.findall(normalized):
        eid = str(execution_id or "").strip()
        if not eid or eid in seen:
            continue
        seen.add(eid)
        results.append(eid)
    return results


def _discover_test_media_execution_id(server_base_url: str) -> tuple[str, str]:
    base = server_base_url.rstrip("/")
    candidates: list[tuple[str, str]] = []
    seen: set[str] = set()

    def add_candidate(source: str, execution_id: str) -> None:
        eid = str(execution_id or "").strip()
        if not eid or eid in seen:
            return
        seen.add(eid)
        candidates.append((source, eid))

    try:
        page_html = _http_get_text(f"{base}/videos", timeout=20)
        for execution_id in _extract_execution_ids_from_videos_html(page_html):
            add_candidate("videos_page", execution_id)
    except Exception:
        pass

    try:
        feed_payload = _http_get_json(f"{base}/api/lab/workflows/executions?{VIDEO_CENTER_FEED_QUERY}", timeout=30)
        for item in feed_payload.get("items") or []:
            if isinstance(item, dict):
                add_candidate("video_center_feed", item.get("id") or item.get("execution_id") or "")
    except Exception:
        pass

    try:
        fixture_payload = _http_get_json(f"{base}/api/video-center/test-fixtures")
        for item in fixture_payload.get("items") or []:
            if isinstance(item, dict):
                add_candidate("fixture", item.get("execution_id") or item.get("id") or "")
    except Exception:
        pass

    try:
        lab_payload = _http_get_json(f"{base}/api/lab/workflows/executions?limit=20&include_detail=true", timeout=20)
        for item in lab_payload.get("items") or []:
            if isinstance(item, dict):
                add_candidate("lab", item.get("id") or item.get("execution_id") or "")
    except Exception:
        pass

    if not candidates:
        raise RuntimeError("未找到可用于预检的 execution 样本")

    candidate_ids = [eid for _, eid in candidates][:VIDEO_CENTER_TICKETS_BATCH_LIMIT]
    tickets_payload = _http_post_json(
        f"{base}/api/video-center/media/tickets",
        {"execution_ids": candidate_ids},
        timeout=20,
    )
    tickets = (tickets_payload or {}).get("tickets") or {}
    candidate_sources = {eid: source for source, eid in candidates}
    for source, eid in candidates:
        entry = tickets.get(eid) or {}
        if not isinstance(entry, dict) or not entry.get("playback_url"):
            continue
        return eid, source
    for eid, entry in tickets.items():
        if not isinstance(entry, dict) or not entry.get("playback_url"):
            continue
        return str(eid), candidate_sources.get(str(eid), "ticket_result")
    raise RuntimeError("未找到可换票的 execution 样本")


def _run_test_media_preflight(
    *,
    media_base_url: str,
    execution_id: str,
    server_base_url: str,
) -> tuple[str, str, dict]:
    resolved_media_base_url, media_source = _resolve_test_media_base_url(media_base_url)
    resolved_execution_id = str(execution_id or "").strip()
    if not resolved_execution_id:
        _print("未提供 --execution-id，开始自动发现可换票样本...", "step")
        resolved_execution_id, source = _discover_test_media_execution_id(server_base_url)
        _print(f"已自动选中 execution_id={resolved_execution_id} (source={source})", "ok")
    _print(f"本次媒体域名目标: {resolved_media_base_url} (source={media_source})", "info")
    _print("开始执行切换前预检...", "step")
    result = run_preflight(
        server_base_url=server_base_url,
        media_base_url=resolved_media_base_url,
        execution_id=resolved_execution_id,
    )
    _print_preflight_result(result)
    return resolved_media_base_url, resolved_execution_id, result


def check_test_media_domain(
    *,
    media_base_url: str = "",
    execution_id: str = "",
    server_base_url: str = "",
) -> None:
    cfg = ENV_CONFIG["test"]
    env_path = _env_file_path("test")
    current_value = _read_env_var("test", VIDEO_CENTER_MEDIA_ENV_KEY)
    target_server_base = server_base_url.strip() or f"http://127.0.0.1:{cfg['port']}"
    print()
    print("=" * 60)
    print("  测试环境媒体域名预检")
    print("=" * 60)
    _print(f"配置文件: {env_path}", "info")
    _print(f"当前 {VIDEO_CENTER_MEDIA_ENV_KEY}: {current_value or '<空>'}", "info")
    try:
        _, _, result = _run_test_media_preflight(
            media_base_url=media_base_url,
            execution_id=execution_id,
            server_base_url=target_server_base,
        )
    except ValueError as exc:
        _print(str(exc), "err")
        sys.exit(1)
    except Exception as exc:
        _print(f"预检失败: {exc}", "err")
        sys.exit(1)
    if result.get("ok"):
        _print("预检通过：可以继续执行 test-media-set 写入配置", "ok")
        return
    _print(
        f"预检失败，阻塞阶段: {result.get('failed_stage') or 'unknown'}；本命令不会写入 {VIDEO_CENTER_MEDIA_ENV_KEY}",
        "err",
    )
    sys.exit(1)


def configure_test_media_domain(
    *,
    action: str,
    media_base_url: str = "",
    execution_id: str = "",
    server_base_url: str = "",
    restart: bool = False,
    dry_run: bool = False,
) -> None:
    cfg = ENV_CONFIG["test"]
    env_path = _env_file_path("test")
    current_value = _read_env_var("test", VIDEO_CENTER_MEDIA_ENV_KEY)
    print()
    print("=" * 60)
    print("  测试环境媒体域名切换")
    print("=" * 60)
    _print(f"配置文件: {env_path}", "info")
    _print(f"当前 {VIDEO_CENTER_MEDIA_ENV_KEY}: {current_value or '<空>'}", "info")

    if action == "clear":
        if dry_run:
            _print("dry-run: 将清空测试环境媒体域名配置，不写盘、不重启", "warn")
            return
        old_value, _ = _write_env_var("test", VIDEO_CENTER_MEDIA_ENV_KEY, None)
        _print(f"已清空 {VIDEO_CENTER_MEDIA_ENV_KEY}（旧值: {old_value or '<空>'}）", "ok")
        if restart:
            _restart_test_env()
        else:
            _print("未重启测试环境；配置将在下次重启后生效", "warn")
        return

    target_server_base = server_base_url.strip() or f"http://127.0.0.1:{cfg['port']}"
    try:
        resolved_media_base_url, _, result = _run_test_media_preflight(
            media_base_url=media_base_url,
            execution_id=execution_id,
            server_base_url=target_server_base,
        )
    except ValueError as exc:
        _print(str(exc), "err")
        sys.exit(1)
    except Exception as exc:
        _print(f"预检失败: {exc}", "err")
        sys.exit(1)
    if not result.get("ok"):
        _print(
            f"预检失败，阻塞阶段: {result.get('failed_stage') or 'unknown'}；不写入 {VIDEO_CENTER_MEDIA_ENV_KEY}",
            "err",
        )
        sys.exit(1)

    if dry_run:
        _print(
            f"dry-run: 预检已通过，将把 {VIDEO_CENTER_MEDIA_ENV_KEY} 设置为 {resolved_media_base_url}，但本次不写盘、不重启",
            "warn",
        )
        return

    old_value, new_value = _write_env_var("test", VIDEO_CENTER_MEDIA_ENV_KEY, resolved_media_base_url)
    _print(
        f"已写入 {VIDEO_CENTER_MEDIA_ENV_KEY}: {old_value or '<空>'} -> {new_value}",
        "ok",
    )
    if restart:
        _restart_test_env()
    else:
        _print("未重启测试环境；配置将在下次重启后生效", "warn")


def _check_port(port: int) -> bool:
    """检查端口是否有进程在监听（True = 有进程在跑）"""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(1)
    result = sock.connect_ex(("127.0.0.1", port))
    sock.close()
    return result == 0


def _find_pid_on_port(port: int) -> int | None:
    """找到占用指定端口的进程 PID（Windows）"""
    try:
        result = subprocess.run(
            ["netstat", "-ano"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            creationflags=_NO_WINDOW,
        )
        for line in result.stdout.splitlines():
            if f":{port}" in line and "LISTENING" in line:
                parts = line.split()
                if parts:
                    return int(parts[-1])
    except Exception:
        pass
    return None


def _kill_port(port: int, label: str) -> bool:
    """杀掉占用指定端口的进程"""
    pid = _find_pid_on_port(port)
    if pid is None:
        _print(f"端口 {port} 没有进程在监听", "info")
        return True

    _print(f"发现 {label} 进程 PID={pid} 占用端口 {port}，正在停止...", "step")
    try:
        # Windows: taskkill
        subprocess.run(
            ["taskkill", "/PID", str(pid), "/F"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            creationflags=_NO_WINDOW,
        )
        time.sleep(1)
        if not _check_port(port):
            _print(f"进程已停止", "ok")
            return True
        else:
            _print(f"进程停止失败，端口 {port} 仍被占用", "err")
            return False
    except Exception as e:
        _print(f"停止进程失败: {e}", "err")
        return False


def _start_server(env_name: str) -> bool:
    """启动服务器（后台）"""
    cfg = ENV_CONFIG[env_name]
    script_path = PROJECT_ROOT / cfg["script"]
    log_file = cfg["log_file"]

    if not script_path.exists():
        _print(f"启动脚本不存在: {script_path}", "err")
        return False

    _print(f"正在启动 {cfg['label']} (端口 {cfg['port']})...", "step")
    try:
        phase_file = _startup_phase_file(env_name)
        if phase_file.exists():
            phase_file.unlink()
    except OSError:
        pass

    # 用 pythonw（如果有）或 python 后台启动
    python_exe = sys.executable

    with open(log_file, "w", encoding="utf-8") as f:
        f.write(f"--- {cfg['label']} 启动于 {datetime.now().isoformat()} ---\n")

    # Windows: 用 subprocess.Popen + CREATE_NEW_PROCESS_GROUP 实现后台
    with open(log_file, "a", encoding="utf-8") as log_f:
        proc = subprocess.Popen(
            [python_exe, str(script_path)],
            cwd=str(PROJECT_ROOT),
            stdout=log_f,
            stderr=subprocess.STDOUT,
            creationflags=(subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP) if os.name == "nt" else 0,
        )

    _print(f"服务器进程已启动 (PID={proc.pid})，日志: {log_file.name}", "ok")
    return True


def _startup_phase_file(env_name: str) -> Path:
    profile = "main_api_8000" if env_name == "test" else "main_api_8001"
    return PROJECT_ROOT / "data" / "runtime_health" / f"startup_phase_{profile}.json"


def _load_startup_progress(env_name: str) -> dict:
    path = _startup_phase_file(env_name)
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _startup_is_advancing(progress: dict) -> bool:
    if not isinstance(progress, dict):
        return False
    phase_rank = int(progress.get("phase_rank") or 0)
    if phase_rank <= 0:
        return False
    updated_at = str(progress.get("updated_at") or "")
    if not updated_at:
        return phase_rank > 0
    try:
        updated = datetime.fromisoformat(updated_at.replace("Z", "+00:00"))
        age_seconds = abs((datetime.now(updated.tzinfo) - updated).total_seconds())
    except Exception:
        return phase_rank > 0
    return age_seconds <= 90


def _health_check(port: int, label: str, env_name: str) -> bool:
    """对服务器做健康检查"""
    _print(f"正在等待 {label} 响应 (最多 {HEALTH_CHECK_TIMEOUT} 秒)...", "step")
    extended_once = False
    last_phase = None
    start = time.time()
    deadline = start + HEALTH_CHECK_TIMEOUT
    while True:
        now = time.time()
        if now >= deadline:
            progress = _load_startup_progress(env_name)
            if not extended_once and _startup_is_advancing(progress):
                deadline += STARTUP_GRACE_EXTENSION_SECONDS
                extended_once = True
                _print(
                    f"{label} 启动仍在推进，自动追加 {STARTUP_GRACE_EXTENSION_SECONDS}s 宽限",
                    "warn",
                )
            else:
                break
        try:
            import urllib.request
            import json as _json

            url = f"http://127.0.0.1:{port}{READINESS_PATH}"
            req = urllib.request.Request(url, method="GET")
            with urllib.request.urlopen(req, timeout=8) as resp:
                payload = {}
                try:
                    payload = _json.loads(resp.read().decode("utf-8"))
                except Exception:
                    payload = {}
                if resp.status < 500 and payload.get("ready", payload.get("status") == "healthy"):
                    elapsed = time.time() - start
                    _print(f"{label} 健康检查通过 (HTTP {resp.status}, 耗时 {elapsed:.1f}s)", "ok")
                    return True
        except Exception:
            pass
        progress = _load_startup_progress(env_name)
        current_phase = str(progress.get("current_phase") or "")
        if current_phase and current_phase != last_phase:
            last_phase = current_phase
            _print(f"{label} 启动推进到阶段: {current_phase}", "info")
        time.sleep(HEALTH_CHECK_INTERVAL)

    total_timeout = HEALTH_CHECK_TIMEOUT + (STARTUP_GRACE_EXTENSION_SECONDS if extended_once else 0)
    _print(f"{label} 健康检查超时 ({total_timeout}s)", "err")
    return False


def _ensure_companion_modules() -> None:
    """best-effort 拉起独立 companion 模块。"""
    try:
        subprocess.run(
            [
                sys.executable,
                "-c",
                "from services.video_task_worker_manager import ensure_video_task_worker_running; "
                "from services.background_scheduler_manager import ensure_background_scheduler_running; "
                "from services.health_monitor_manager import ensure_health_monitor_running; "
                "from services.startup_recovery_manager import ensure_startup_recovery_running; "
                "ensure_video_task_worker_running(source='deploy'); "
                "ensure_background_scheduler_running(source='deploy'); "
                "ensure_health_monitor_running(source='deploy'); "
                "ensure_startup_recovery_running(source='deploy')",
            ],
            cwd=str(PROJECT_ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
            creationflags=_NO_WINDOW,
            timeout=20,
            check=False,
        )
        _print("video worker / scheduler / health monitor / startup recovery 已检查/拉起", "ok")
    except Exception as e:
        _print(f"companion 模块拉起失败: {e}", "warn")


# ──────────────────────────── 命令: test ────────────────────────────


def deploy_test():
    """重启测试环境"""
    cfg = ENV_CONFIG["test"]
    print()
    print("=" * 60)
    print(f"  部署测试环境 (端口 {cfg['port']})")
    print("=" * 60)

    # 1. 确认当前在 develop 分支
    result = _run_git(["rev-parse", "--abbrev-ref", "HEAD"])
    branch = result.stdout.strip()
    if branch != "develop":
        _print(f"当前在 {branch} 分支，测试环境应从 develop 部署", "warn")

    # 2. 检查是否有未提交的修改
    result = _run_git(["status", "--porcelain"])
    if result.stdout.strip():
        dirty_count = len([l for l in result.stdout.strip().splitlines() if l.strip()])
        _print(f"有 {dirty_count} 个未提交的文件变更，建议先执行 git 治理", "warn")

    # 3. 停掉旧进程
    if _check_port(cfg["port"]):
        if not _kill_port(cfg["port"], cfg["label"]):
            _print("无法停止旧进程，部署中止", "err")
            sys.exit(1)
    else:
        _print(f"端口 {cfg['port']} 空闲，无需停止旧进程", "info")

    # 4. 启动新进程
    if not _start_server("test"):
        sys.exit(1)

    # 5. 健康检查
    if _health_check(cfg["port"], cfg["label"], "test"):
        _ensure_companion_modules()
        print()
        _print("测试环境部署成功!", "ok")
        _print(f"访问地址: http://localhost:{cfg['port']}", "info")
    else:
        _print("测试环境启动异常，请检查日志: logs/test_server.log", "err")
        sys.exit(1)


# ──────────────────────────── 命令: prod ────────────────────────────


def deploy_prod():
    """部署生产环境（含 develop→main 合并）"""
    cfg = ENV_CONFIG["prod"]
    print()
    print("=" * 60)
    print(f"  部署生产环境 (端口 {cfg['port']})")
    print("=" * 60)

    # 0. 安全检查：确认 develop 上没有未提交的修改
    result = _run_git(["status", "--porcelain"])
    if result.stdout.strip():
        _print("develop 分支有未提交的修改，请先执行 git 治理再部署生产", "err")
        sys.exit(1)

    # 1. 记录 main 当前 commit（用于回滚）
    _run_git(["checkout", "main"])
    result = _run_git(["rev-parse", "HEAD"])
    rollback_commit = result.stdout.strip()
    _print(f"回滚点: {rollback_commit[:8]}", "info")

    # 保存回滚信息
    rollback_file = PROJECT_ROOT / ".deploy_rollback"
    rollback_file.write_text(
        json.dumps(
            {
                "commit": rollback_commit,
                "timestamp": datetime.now().isoformat(),
                "branch": "main",
            }
        ),
        encoding="utf-8",
    )

    # 2. 合并 develop → main
    _print("正在合并 develop → main...", "step")
    merge_result = _run_git(
        ["merge", "develop", "-m", f"deploy: merge develop to main ({datetime.now().strftime('%Y-%m-%d %H:%M')})"],
        check=False,
    )
    if merge_result.returncode != 0:
        _print("合并冲突！请手动解决后重试", "err")
        _print(f"详情: {merge_result.stderr.strip()}", "err")
        _run_git(["merge", "--abort"], check=False)
        _run_git(["checkout", "develop"])
        sys.exit(1)

    result = _run_git(["rev-parse", "HEAD"])
    new_commit = result.stdout.strip()
    _print(f"合并成功: {new_commit[:8]}", "ok")

    # 3. 切回 develop（不影响日常开发）
    _run_git(["checkout", "develop"])

    # 4. 停掉旧生产进程
    if _check_port(cfg["port"]):
        if not _kill_port(cfg["port"], cfg["label"]):
            _print("无法停止旧进程", "err")
            # 不退出，尝试继续

    # 5. 启动新生产进程
    if not _start_server("prod"):
        _print("启动失败，执行回滚...", "err")
        _do_rollback()
        sys.exit(1)

    # 6. 健康检查
    if _health_check(cfg["port"], cfg["label"], "prod"):
        _ensure_companion_modules()
        print()
        _print("生产环境部署成功!", "ok")
        _print(f"访问地址: http://localhost:{cfg['port']}", "info")
        _print(f"main 分支已更新到: {new_commit[:8]}", "info")
    else:
        _print("健康检查失败，正在自动回滚...", "err")
        _do_rollback()
        # 回滚后重启
        _kill_port(cfg["port"], cfg["label"])
        _start_server("prod")
        _print("已回滚到上一个版本", "warn")
        sys.exit(1)


# ──────────────────────────── 命令: rollback ────────────────────────────


def _do_rollback():
    """执行生产回滚"""
    rollback_file = PROJECT_ROOT / ".deploy_rollback"
    if not rollback_file.exists():
        _print("没有找到回滚信息 (.deploy_rollback)，无法自动回滚", "err")
        return False

    data = json.loads(rollback_file.read_text(encoding="utf-8"))
    commit = data["commit"]

    _print(f"正在回滚 main 到 {commit[:8]}...", "step")
    current_branch = _run_git(["rev-parse", "--abbrev-ref", "HEAD"]).stdout.strip()

    _run_git(["checkout", "main"])
    _run_git(["reset", "--hard", commit])

    if current_branch != "main":
        _run_git(["checkout", current_branch])

    _print(f"main 已回滚到 {commit[:8]}", "ok")
    return True


def rollback():
    """手动回滚生产环境"""
    cfg = ENV_CONFIG["prod"]
    print()
    print("=" * 60)
    print("  回滚生产环境")
    print("=" * 60)

    if not _do_rollback():
        sys.exit(1)

    # 重启生产环境
    if _check_port(cfg["port"]):
        _kill_port(cfg["port"], cfg["label"])

    _start_server("prod")

    if _health_check(cfg["port"], cfg["label"], "prod"):
        _ensure_companion_modules()
        _print("回滚成功，生产环境已恢复!", "ok")
    else:
        _print("回滚后健康检查仍失败，请手动检查", "err")
        sys.exit(1)


# ──────────────────────────── 命令: status ────────────────────────────


def show_status():
    """显示两个环境的运行状态"""
    print()
    print("=" * 60)
    print("  环境运行状态")
    print("=" * 60)

    for env_name, cfg in ENV_CONFIG.items():
        port = cfg["port"]
        is_running = _check_port(port)
        pid = _find_pid_on_port(port) if is_running else None
        status_str = f"运行中 (PID={pid})" if is_running else "未运行"
        status_level = "ok" if is_running else "warn"

        print()
        _print(f"{cfg['label']} (端口 {port}): {status_str}", status_level)
        media_base = _read_env_var(env_name, VIDEO_CENTER_MEDIA_ENV_KEY)
        _print(f"  {VIDEO_CENTER_MEDIA_ENV_KEY}: {media_base or '<空>'}", "info")

    try:
        from services.runtime_supervisor import get_startup_phase_status
        from services.video_task_worker_manager import get_video_task_worker_status
        from services.background_scheduler_manager import get_background_scheduler_status
        from services.health_monitor_manager import get_health_monitor_status
        from services.startup_recovery_manager import get_startup_recovery_status
        from utils.business_domain import load_business_symbol

        get_king_status = load_business_symbol("api.king_heartbeat", "get_king_status")
        if get_king_status is None:
            raise ImportError("业务域未部署（声明表 legacy_api_domain.deployed=false）")

        print()
        _print("模块状态:", "info")
        startup_test = get_startup_phase_status("main_api_8000")
        startup_prod = get_startup_phase_status("main_api_8001")
        _print(f"  test 启动阶段: {startup_test.get('current_phase') or 'unknown'}", "info")
        _print(f"  prod 启动阶段: {startup_prod.get('current_phase') or 'unknown'}", "info")
        worker = get_video_task_worker_status()
        scheduler = get_background_scheduler_status()
        health_monitor = get_health_monitor_status()
        startup_recovery = get_startup_recovery_status()
        daemon = get_king_status()
        _print(f"  video_worker: {worker.get('state', 'unknown')}", "info")
        _print(f"  background_scheduler: {scheduler.get('state', 'unknown')}", "info")
        _print(f"  health_monitor: {health_monitor.get('state', 'unknown')}", "info")
        _print(f"  startup_recovery: {startup_recovery.get('state', 'unknown')}", "info")
        _print(f"  daemon_8099: {daemon.get('status', 'unknown')}", "info")
    except Exception as exc:
        _print(f"读取模块状态失败: {exc}", "warn")

    # Git 信息
    print()
    _print("Git 分支状态:", "info")

    result = _run_git(["rev-parse", "--abbrev-ref", "HEAD"])
    current = result.stdout.strip()

    for branch in ["develop", "main"]:
        result = _run_git(["log", branch, "--oneline", "-1"], check=False)
        if result.returncode == 0:
            commit_info = result.stdout.strip()
            marker = " ← 当前" if branch == current else ""
            _print(f"  {branch}: {commit_info}{marker}", "info")

    # develop 领先 main 多少
    result = _run_git(["rev-list", "--count", "main..develop"], check=False)
    if result.returncode == 0:
        ahead = result.stdout.strip()
        if int(ahead) > 0:
            _print(f"  develop 领先 main {ahead} 个提交", "warn")
        else:
            _print(f"  develop 与 main 同步", "ok")

    # 回滚信息
    rollback_file = PROJECT_ROOT / ".deploy_rollback"
    if rollback_file.exists():
        data = json.loads(rollback_file.read_text(encoding="utf-8"))
        _print(f"上次部署回滚点: {data['commit'][:8]} ({data['timestamp']})", "info")

    print()


# ──────────────────────────── 入口 ────────────────────────────


def main():
    parser = argparse.ArgumentParser(
        description="OneTake 本地部署工具",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
    python scripts/deploy/deploy.py test       重启测试环境
    python scripts/deploy/deploy.py prod       部署到生产
    python scripts/deploy/deploy.py status     查看状态
    python scripts/deploy/deploy.py rollback   回滚生产
    python scripts/deploy/deploy.py test-media-check
    python scripts/deploy/deploy.py test-media-set --media-base-url https://media.onetake.world --dry-run
    python scripts/deploy/deploy.py test-media-clear --dry-run
        """,
    )
    parser.add_argument(
        "action",
        choices=["test", "prod", "status", "rollback", "test-media-check", "test-media-set", "test-media-clear"],
        help="test=重启测试环境 | prod=部署生产 | status=查看状态 | rollback=回滚生产 | test-media-check=只读预检媒体域名 | test-media-set=设置测试环境媒体域名 | test-media-clear=清空测试环境媒体域名",
    )
    parser.add_argument("--media-base-url", default="", help="测试环境媒体域名，如 https://media.onetake.world")
    parser.add_argument("--execution-id", default="", help="用于预检的真实 execution_id；不传则自动发现")
    parser.add_argument("--server-base-url", default="", help="预检使用的主站/API 基址，默认 http://127.0.0.1:8001")
    parser.add_argument("--restart", action="store_true", help="写入配置后顺带重启测试环境")
    parser.add_argument("--dry-run", action="store_true", help="只预检/预览，不写盘、不重启")

    args = parser.parse_args()

    if args.action == "test":
        deploy_test()
    elif args.action == "prod":
        deploy_prod()
    elif args.action == "status":
        show_status()
    elif args.action == "rollback":
        rollback()
    elif args.action == "test-media-check":
        check_test_media_domain(
            media_base_url=args.media_base_url,
            execution_id=args.execution_id,
            server_base_url=args.server_base_url,
        )
    elif args.action == "test-media-set":
        configure_test_media_domain(
            action="set",
            media_base_url=args.media_base_url,
            execution_id=args.execution_id,
            server_base_url=args.server_base_url,
            restart=args.restart,
            dry_run=args.dry_run,
        )
    elif args.action == "test-media-clear":
        configure_test_media_domain(
            action="clear",
            restart=args.restart,
            dry_run=args.dry_run,
        )


if __name__ == "__main__":
    main()
