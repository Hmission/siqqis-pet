"""
环境变量引导工具 — 所有独立脚本 / 临时脚本的第一行 import

用法（必须在 import storage_bridge 之前）：
    from utils.env_bootstrap import bootstrap
    bootstrap()

优先级：.env.development > .env.production > .env
加载后 STORAGE_BACKEND / DATABASE_URL 等关键变量可用。

修改前置条件:
- 确认 .env.development 或 .env.production 存在且含 STORAGE_BACKEND
- 本模块禁止 import 任何业务模块（避免循环依赖）

修改约束:
- 不依赖第三方库（python-dotenv 可选增强）
- 只设置 os.environ，不做任何业务逻辑

2026-04-20 · V12-J-1b 修复(本地启动姿势对齐):
- PowerShell 启动 python 会把未显式 set 的 env 传成**空字符串**(而非 unset)。
- 旧实现 override=False 尊重空串 → 静默丢掉 .env 里的 SIQQIS_SYSTEM_ADMIN/AUTH_LOCAL_EXEMPT,
  导致 /api/admin/* 403(`本地免鉴权不再自动授予系统管理权限`),违反"发布准入=本地可全量预演"。
- 新策略: 只对"**.env 文件里声明过**的键",当 os.environ 里是**空串**时,用 .env 值填补。
  不影响显式非空值,不影响未在 .env 声明的变量,跨平台安全。
"""

import os
import sys
import re
from pathlib import Path
from typing import Iterable, Set

# ADR-0308: single path anchor — eliminate CWD dependency
from utils.path_anchor import PROJECT_ROOT as _ANCHOR_ROOT

_ENV_CANDIDATES = [".env.development", ".env.production", ".env"]
_bootstrapped = False


def _parse_env_keys(env_file: Path) -> Set[str]:
    """解析 .env 文件,只返回里面声明的 key 集合(不读 value)。"""
    keys: Set[str] = set()
    try:
        with open(env_file, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, _, _ = line.partition("=")
                k = k.strip()
                if k:
                    keys.add(k)
    except OSError:
        pass
    return keys


def _purge_empty_env_for_keys(keys: Iterable[str]) -> None:
    """把 os.environ 中"键存在但值为空串"的、**且**在给定 keys 集合内的变量删掉。

    目的: 让随后的 load_dotenv(override=False) / setdefault 能把 .env 的值填进来。
    原则: 只动 .env 声明过的键,不碰其它进程 env,避免副作用。
    """
    for k in list(keys):
        v = os.environ.get(k, None)
        if v is not None and v.strip() == "":
            del os.environ[k]


def _findproject_root() -> Path:
    """从当前工作目录或本文件位置向上查找含 .env.* 的项目根目录。"""
    candidates = [_ANCHOR_ROOT, Path.cwd(), Path(__file__).resolve().parent.parent]  # ADR-0308
    for base in candidates:
        for env_name in _ENV_CANDIDATES:
            if (base / env_name).exists():
                return base
    return _ANCHOR_ROOT  # ADR-0308: fallback to anchor instead of CWD


def _set_process_title() -> None:
    """设置进程名，便于 Task Manager / ps 辨识。静默失败。

    优先级: 环境变量 SIQQIS_PROC_NAME > 脚本入口派生名 > "onetake-python"。
    """
    try:
        from setproctitle import setproctitle as _spt
        # 从 sys.argv[0] 派生进程名（如 "onetake-review-server"），
        # 或使用环境变量 SIQQIS_PROC_NAME 显式指定。
        script = os.path.basename(sys.argv[0]) if sys.argv else "python"
        name = os.environ.get("SIQQIS_PROC_NAME", f"onetake-{script.replace('.py','')}")
        if len(name) > 64:
            name = name[:64]  # setproctitle 实现通常限制 16~256 字节，裁断保稳
        _spt(name)
    except ImportError:
        pass


def bootstrap(*, verbose: bool = True, force_production: bool = False) -> str:
    """加载环境变量，返回实际加载的文件名（空字符串表示未找到）。

    幂等：多次调用只加载一次。

    Args:
        verbose: 是否打印加载日志。
        force_production: 若为 True，跳过 .env.development，仅加载 .env.production / .env。
    """
    global _bootstrapped
    if _bootstrapped:
        return ""

    project_root = _findproject_root()
    loaded_file = ""

    candidates = [".env.production", ".env"] if force_production else _ENV_CANDIDATES

    # ADR-0233: 自动检测生产环境 — 当 ENVIRONMENT=production 时强制加载 .env.production 优先，
    # 防止 .env.development 的 SIQQIS_HOT_RELOAD=1 等变量通过 override=False 泄漏到所有 NSSM 服务。
    _runtime_env = os.environ.get("ENVIRONMENT", "").strip().lower()
    if not force_production and _runtime_env in ("production", "prod"):
        candidates = [".env.production", ".env"]  # 生产环境跳过 .env.development
        if os.path.isfile(".env.development"):
            print("  [env_bootstrap] ENVIRONMENT=production → 跳过 .env.development", file=sys.stderr)

    for env_name in candidates:
        env_file = project_root / env_name
        if not env_file.exists():
            continue
        declared_keys = _parse_env_keys(env_file)
        _purge_empty_env_for_keys(declared_keys)
        try:
            from dotenv import load_dotenv
            # ADR-0121 · NAS Only 数据主权恢复 · 2026-05-23
            # 历史：override=True 让 .env 永远覆盖 NSSM AppEnvironmentExtra，
            #       导致 NSSM 注入的 SIQQIS_STORAGE_ROOT=本地路径被 .env 的 UNC 覆盖
            #       → LocalSystem 无 NAS 凭证 → WinError 1312 → 服务沙漏态。
            # 修复：override=False 让 NSSM 环境变量主权，.env 仅做 dev 终端兜底。
            # 若 dev 终端 `python script.py` 裸跑需要 NAS 路径，应在 .env 声明
            # NAS_HOST/NAS_USER/NAS_PASS 让 env_bootstrap 挂载。
            load_dotenv(env_file, override=False)
        except ImportError:
            with open(env_file, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if line and not line.startswith("#") and "=" in line:
                        k, _, v = line.partition("=")
                        k, v = k.strip(), v.strip()
                        if k and not os.environ.get(k):
                            os.environ[k] = v
        loaded_file = env_name
        if verbose:
            backend = os.getenv("STORAGE_BACKEND", "(未设置)")
            print(f"  [env_bootstrap] 已加载 {env_name} | STORAGE_BACKEND={backend}", file=sys.stderr)
            # CR-MEIYU-29 P1.2 · 盲点 #5 契约加固：若 .env 里声明 postgres 而
            # 最终 os.environ 里仍是 json，表示显式非空 override 把真相踩了——
            # 这类"静默降级"历史上让 PG 镜像失联数小时，必须第一行就红屏。
            try:
                declared = {}
                with open(env_file, "r", encoding="utf-8") as _f:
                    for _line in _f:
                        _s = _line.strip()
                        if not _s or _s.startswith("#") or "=" not in _s:
                            continue
                        _k, _, _v = _s.partition("=")
                        declared[_k.strip()] = _v.strip()
                _want = declared.get("STORAGE_BACKEND", "").lower()
                _got = (os.getenv("STORAGE_BACKEND") or "").lower()
                if _want and _got and _want != _got:
                    print(
                        f"  [env_bootstrap] ❌ DRIFT · {env_name} 声明 STORAGE_BACKEND={_want} "
                        f"但父 shell 显式 override 成 {_got} · 本机 PG 镜像会失联！",
                        file=sys.stderr,
                    )
                _want_root = declared.get("SIQQIS_STORAGE_ROOT", "")
                _got_root = os.getenv("SIQQIS_STORAGE_ROOT") or ""
                if _want_root and _got_root and _want_root != _got_root:
                    print(
                        f"  [env_bootstrap] ⚠ SIQQIS_STORAGE_ROOT drift · want={_want_root} "
                        f"got={_got_root} · P0.1 class_overrides 脑裂可能回潮",
                        file=sys.stderr,
                    )
            except Exception:  # noqa: BLE001 — 自检不影响启动
                pass
        break

    if not loaded_file and verbose:
        print("  [env_bootstrap] ⚠ 未找到 .env 文件，STORAGE_BACKEND 可能未设置！", file=sys.stderr)

    if sys.platform == "win32":
        _stor_root = os.environ.get("SIQQIS_STORAGE_ROOT", "")
        if _stor_root.startswith("\\\\") or _stor_root.startswith("//"):
            # ── ADR-0299: 复用 storage_roots 降级体系，彻底移除 net use ──
            # 旧代码(ADR-0298) probe 失败后仍尝试 /delete + net use → 1326 崩溃循环
            # 新代码: 直接用 storage_roots.startup_nas_health_check() 探测
            #   - NAS 可达 → 跳过挂载（OS 已有 SMB 会话）
            #   - NAS 不可达 → 进入降级模式，所有路径自动路由到本地 PROJECT_ROOT
            #   - 永远不执行 net use /delete + net use，彻底杜绝 1326
            try:
                from utils.storage_roots import startup_nas_health_check, is_nas_degraded
                _nas_ok = startup_nas_health_check(timeout=3.0)
                if verbose:
                    if _nas_ok:
                        print(f"  [env_bootstrap] NAS reachable, skip mount ✓", file=sys.stderr)
                    else:
                        print(f"  [env_bootstrap] NAS unreachable, DEGRADED MODE (local fallback)", file=sys.stderr)
            except Exception as _e:
                if verbose:
                    print(f"  [env_bootstrap] NAS health check error: {_e}", file=sys.stderr)
    elif sys.platform == "linux":
        _stor_root = os.environ.get("SIQQIS_STORAGE_ROOT", "")
        if _stor_root.startswith("/mnt/"):
            _mnt_point = _stor_root
            try:
                import subprocess as _sp
                # Check if already mounted
                _r = _sp.run(["mountpoint", "-q", _mnt_point], capture_output=True, timeout=5)
                if _r.returncode == 0:
                    if verbose:
                        print(f"  [env_bootstrap] NAS mount point {_mnt_point} already mounted", file=sys.stderr)
                else:
                    # Need to mount
                    _nas_host = os.environ.get("NAS_HOST", "")
                    _nas_user = os.environ.get("NAS_USER", "")
                    _nas_pass = os.environ.get("NAS_PASS", "")
                    if _nas_host and _nas_user and _nas_pass:
                        # Ensure parent mount point exists
                        _sp.run(["mkdir", "-p", _mnt_point], capture_output=True, timeout=5)
                        _share = f"//{_nas_host}/zenShare"
                        _r = _sp.run(
                            ["mount", "-t", "cifs", _share, _mnt_point,
                             "-o", f"username={_nas_user},password={_nas_pass},uid=onetake,gid=onetake,iocharset=utf8,file_mode=0644,dir_mode=0755,nobrl"],
                            capture_output=True, text=True, timeout=15,
                        )
                        _msg = "OK" if _r.returncode == 0 else _r.stderr.strip()
                        print(f"  [env_bootstrap] NAS mount {_share} -> {_mnt_point}: {_msg}", file=sys.stderr)
                    else:
                        print(f"  [env_bootstrap] NAS credentials not set, cannot mount {_mnt_point}", file=sys.stderr)
            except Exception as _e:
                print(f"  [env_bootstrap] NAS mount 异常: {_e}", file=sys.stderr)

    # ADR-0121 · 启动自检：打印 SIQQIS_STORAGE_ROOT 终值 + NAS 凭证完整性
    if loaded_file:
        _final_root = os.environ.get("SIQQIS_STORAGE_ROOT", "(未设置)")
        _env_val = None
        try:
            with open(project_root / loaded_file, "r", encoding="utf-8") as _f:
                for _line in _f:
                    _s = _line.strip()
                    if re.match(r"^(#|;|$)", _s):
                        continue
                    if _s.startswith("SIQQIS_STORAGE_ROOT="):
                        _env_val = _s.split("=", 1)[1].strip()
        except Exception:
            pass
        if verbose:
            print(f"  [env_bootstrap] SIQQIS_STORAGE_ROOT={_final_root}", file=sys.stderr)
        if _env_val and _env_val != _final_root:
            print(
                f"  [env_bootstrap] ⚠ WARNING: .env({loaded_file}) declares "
                f"SIQQIS_STORAGE_ROOT={_env_val} but NSSM/env overrides to "
                f"{_final_root} — verify consistency",
                file=sys.stderr,
            )
        # NAS 凭证完整性自检（UNC 路径必备）
        # 2026-05-24 修复：增加注册表短路 — 如果当前进程是 dev 终端（os.environ
        # 缺凭证），但**任一 NSSM 服务的 AppEnvironmentExtra 已注 NAS_***，说明
        # 凭证已通过 ADMIN_fix_all_services_nas.bat 注入 LocalSystem 服务，dev
        # 终端不需要直连 NAS（用户视角 SMB 自动凭据）。此时警告是误报。
        if _final_root.startswith("\\\\") or _final_root.startswith("//"):
            _missing = []
            for _k in ("NAS_HOST", "NAS_USER", "NAS_PASS"):
                if not os.environ.get(_k, "").strip():
                    _missing.append(_k)
            if _missing:
                # 检查注册表 AppEnvironmentExtra（NSSM 服务的真凭证位）
                _services_have_creds = False
                if sys.platform == "win32":
                    try:
                        import winreg as _wr
                        for _svc in ("onetake-settings-server", "onetake-king-daemon"):
                            try:
                                _key = _wr.OpenKey(
                                    _wr.HKEY_LOCAL_MACHINE,
                                    rf"SYSTEM\CurrentControlSet\Services\{_svc}\Parameters",
                                )
                                try:
                                    _env, _ = _wr.QueryValueEx(_key, "AppEnvironmentExtra")
                                    if _env and any(
                                        isinstance(s, str) and s.startswith(("NAS_HOST=", "NAS_USER=", "NAS_PASS="))
                                        for s in _env
                                    ):
                                        _services_have_creds = True
                                        break
                                finally:
                                    _wr.CloseKey(_key)
                            except FileNotFoundError:
                                continue
                            except OSError:
                                continue
                    except ImportError:
                        pass
                if _services_have_creds:
                    print(
                        "  [env_bootstrap] dev 终端无 NAS_* env，但 NSSM 服务注册表已注凭证 ✓ "
                        "(LocalSystem 服务可正常访问 UNC，不影响)",
                        file=sys.stderr,
                    )
                    # ── ADR-0162 / GAP-25: 注册表凭证漂移检测 ──
                    _reg_nas_pass = ""
                    try:
                        import winreg as _wr2
                        _rk = _wr2.OpenKey(
                            _wr2.HKEY_LOCAL_MACHINE,
                            r"SYSTEM\CurrentControlSet\Services\onetake-settings-server\Parameters",
                        )
                        try:
                            _renv, _ = _wr2.QueryValueEx(_rk, "AppEnvironmentExtra")
                            for _rs in (_renv if _renv else []):
                                if isinstance(_rs, str) and _rs.startswith("NAS_PASS="):
                                    _reg_nas_pass = _rs.split("=", 1)[1]
                                    break
                        finally:
                            _wr2.CloseKey(_rk)
                    except (OSError, ImportError):
                        pass
                    if _reg_nas_pass:
                        _dotenv_prod2 = os.path.join(project_root, ".env.production")
                        if os.path.isfile(_dotenv_prod2):
                            _dp2_len = -1
                            try:
                                with open(_dotenv_prod2, encoding="utf-8") as _df2:
                                    for _dl2 in _df2:
                                        _dl2 = _dl2.strip()
                                        if _dl2.startswith("NAS_PASS="):
                                            _dp2_len = len(_dl2.split("=", 1)[1])
                                            break
                            except OSError:
                                pass
                            if _dp2_len > 0 and len(_reg_nas_pass) != _dp2_len:
                                print(
                                    f"  [env_bootstrap] ⚠⚠ NAS 凭证漂移！"
                                    f"注册表 NAS_PASS={len(_reg_nas_pass)}字符 vs "
                                    f".env.production={_dp2_len}字符 → "
                                    f"请立即运行 ADMIN_fix_all_services_nas.ps1",
                                    file=sys.stderr,
                                )
                else:
                    print(
                        f"  [env_bootstrap] ⚠ STORAGE_ROOT 是 UNC 但缺凭证: {','.join(_missing)} "
                        f"→ LocalSystem 服务必报 [WinError 1312]！跑 ADMIN_fix_all_services_nas.bat",
                        file=sys.stderr,
                    )
            else:
                if verbose:
                    print("  [env_bootstrap] NAS 凭证完整 (NAS_HOST/USER/PASS) ✓", file=sys.stderr)

                # ── ADR-0162 / GAP-25: 凭证漂移检测（纵深防御） ──
                # 对比运行时 env NAS_PASS 长度与 .env.production 声明值长度。
                # 若不一致 → 注册表 AppEnvironmentExtra 过期，需重跑注入脚本。
                _dotenv_prod = os.path.join(project_root, ".env.production")
                if os.path.isfile(_dotenv_prod):
                    _dp_pass_len = -1
                    try:
                        with open(_dotenv_prod, encoding="utf-8") as _df:
                            for _dline in _df:
                                _dline = _dline.strip()
                                if _dline.startswith("NAS_PASS="):
                                    _dp_pass_len = len(_dline.split("=", 1)[1])
                                    break
                    except OSError:
                        pass
                    if _dp_pass_len > 0 and len(_nas_pass) != _dp_pass_len:
                        print(
                            f"  [env_bootstrap] ⚠⚠ NAS 凭证漂移！"
                            f"注册表 NAS_PASS={len(_nas_pass)}字符 vs "
                            f".env.production={_dp_pass_len}字符 → "
                            f"请立即运行 ADMIN_fix_all_services_nas.ps1",
                            file=sys.stderr,
                        )

    # 进程名标识：为所有 Python 进程设置可辨识名称（Task Manager / ps 可见）
    _set_process_title()

    # ── ADR-0219 C5: auto-ensure data/logs directory ──
    # NSSM 服务 AppStdout/AppStderr 指向 data/logs/ 目录，
    # 若目录不存在 → NSSM 无法创建日志文件 → 服务输出丢失。
    # env_bootstrap 是所有 Python 进程的统一入口，在此自动确保目录存在。
    _logs_dir = project_root / "data" / "logs"
    try:
        _logs_dir.mkdir(parents=True, exist_ok=True)
    except OSError as _e:
        if verbose:
            print(f"  [env_bootstrap] WARNING: 无法创建 data/logs 目录: {_e}", file=sys.stderr)

    _bootstrapped = True
    return loaded_file
