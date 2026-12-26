"""
siqqis_core_experience_init.py — guided-init 体验层：生成 START_HERE.md 并委托 workspace_init

由 siqqis-siqqis_core guided-init 调用；与业务预设相关的文案保持最小可用。
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_SUBPROC_KW = {"stdin": subprocess.DEVNULL}


def _write_onboarding_template() -> None:
    profile = {
        "_comment": "初始化草稿：与助手完成问答后填写；设定将写回 subconscious.mdc §KING/guardrail 与 AGENTS.md §1",
        "call_user_as": "",
        "assistant_self_style": "奴家",
        "preferred_specialist_mode": "auto_route",
        "preferred_specialists": [],
        "collaboration_style": "先问少量关键问题，再执行",
        "health_check_on_first_open": True,
        "control_plane_preference": "auto",
        "first_focus": "",
        "notes": "",
    }
    (ROOT / "ONBOARDING_PROFILE.template.json").write_text(
        json.dumps(profile, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def _write_onboarding_prompts() -> None:
    lines = [
        "# SIQQIS_CORE 初始化问答模板",
        "",
        "建议助手先问 4 层关键问题，再进入执行：",
        "",
        "1. 身份称谓层",
        "- 以后怎么称呼你？例如：大王 / 老板 / 你。",
        "- 我默认以什么口吻自称？例如：奴家 / 我 / 助手。",
        "",
        "2. 专工协作层",
        "- 默认专工路由方式：自动路由 / 先解释再路由 / 你点名我再路由。",
        "- 你希望默认偏哪些专工：前端、后端、引擎、治理、综合。",
        "",
        "3. 启动策略层",
        "- 开局是否先做门禁与健康检查？",
        "- 是否优先启控制面（8000/8099），还是先只做命令行/治理链。",
        "",
        "4. 当前目标层",
        "- 你现在最想让 SIQQIS_CORE 帮你做什么？",
        "- 是偏内容创作、工作流自动化，还是通用助手陪跑。",
        "",
        "你可以直接把下面这段发给助手：",
        "",
        "```text",
        "先帮我做一轮 SIQQIS_CORE 初始化设定：",
        "1. 以后叫我什么；",
        "2. 你默认用什么口吻和我协作；",
        "3. 默认专工怎么路由，优先偏哪些专工；",
        "4. 要不要先做门禁/健康检查；",
        "5. 我当前最想做的第一件事是什么。",
        "```",
        "",
        "## 设定完成后 · 助手必做（应用闭环）",
        "- 把「称呼 / 口吻」写回：`.cursor/rules/subconscious.mdc` 的 `§KING` 行与 `## guardrail_capsule` 的 `[persona]` 行；`AGENTS.md` 的 §1 身份锁行。",
        "- 生成 `ONBOARDING_PROFILE.json`（以 template 为底填入答案）留档在工作区根。",
        "- 此后对用户的称呼与自称以写入后的身份文件为准。",
    ]
    (ROOT / "ONBOARDING_PROMPTS.md").write_text("\n".join(lines), encoding="utf-8")


_INIT_SESSION_PS1 = """# init_session.ps1 — PowerShell session binder (v0.8.1)
# 每次新开 PowerShell 都跑一次: powershell -ExecutionPolicy Bypass -File .\\init_session.ps1
# 生成 8 字符 hex session_id → 写入 $env:DWS_SESSION → 调一次 agent_router gate 验收
$ErrorActionPreference = "Stop"

function New-DwsSessionId {
    $bytes = New-Object byte[] 4
    (New-Object System.Security.Cryptography.RNGCryptoServiceProvider).GetBytes($bytes)
    return -join ($bytes | ForEach-Object { $_.ToString('x2') })
}

if (-not $env:DWS_SESSION) {
    $env:DWS_SESSION = New-DwsSessionId
}
Write-Host "[init_session] DWS_SESSION = $($env:DWS_SESSION)" -ForegroundColor Cyan

$repoRoot = Split-Path -Parent $PSCommandPath
Push-Location $repoRoot
try {
    $pyCmd = Get-Command python -ErrorAction SilentlyContinue
    if ($pyCmd) { $py = $pyCmd.Source } else { $py = "python" }
    # gate 通过 $env:DWS_SESSION 隐式读取 · --verbose 便于首次绑定时输出完整观测
    & $py "scripts/agent/agent_router.py" gate --verbose 2>&1 | Out-Host
} finally {
    Pop-Location
}
"""

_INIT_SESSION_SH = """#!/usr/bin/env bash
# init_session.sh — POSIX session binder (v0.8.1)
# 在 bash/zsh 下跑: source ./init_session.sh
# 生成 8 字符 hex session_id → 导出 DWS_SESSION → 调一次 agent_router gate 验收
set -u

if [ -z "${DWS_SESSION:-}" ]; then
    if command -v openssl >/dev/null 2>&1; then
        DWS_SESSION="$(openssl rand -hex 4)"
    elif [ -r /dev/urandom ]; then
        DWS_SESSION="$(head -c 4 /dev/urandom | od -An -tx1 | tr -d ' \\n')"
    else
        DWS_SESSION="$(printf '%08x' "$$")"
    fi
    export DWS_SESSION
fi
echo "[init_session] DWS_SESSION=${DWS_SESSION}"

script_dir="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")" && pwd)"
(
    cd "$script_dir" || exit 1
    # gate 通过 DWS_SESSION 环境变量隐式读取
    python scripts/agent/agent_router.py gate --verbose
)
"""


_SIQQIS_ENV_DEFAULT_FALLBACK = """# SIQQIS_CORE env default · fallback when siqqis_core_manifest/siqqis_core_env_default.example missing
ENVIRONMENT=development
PORT=8001
HOST=127.0.0.1
STORAGE_BACKEND=json
AUTH_BACKEND=json
SIQQIS_DATA_PATH=data
AUTH_DATA_PATH=auth_data
SIQQIS_STORAGE_ROOT=./data
SIQQIS_RUNTIME_DATA_PATH=./data/runtime_health
SIQQIS_LOG_ROOT=./logs
LOG_LEVEL=INFO
JWT_SECRET=dev-insecure-jwt-secret-0123456789-abcdef-0123456789
AUTH_LOCAL_EXEMPT=true
"""


def _read_siqqis_core_env_default() -> str:
    """v0.9.1 · SSOT 从 siqqis_core_manifest/siqqis_core_env_default.example 读（惰性 + fallback）。

    主仓与发行包 target 两侧都有 siqqis_core_manifest/ 目录（shared 层成员），
    所以 ROOT / "siqqis_core_manifest" / "siqqis_core_env_default.example" 在两侧都成立。
    """
    candidate = ROOT / "siqqis_core_manifest" / "siqqis_core_env_default.example"
    if candidate.exists():
        return candidate.read_text(encoding="utf-8")
    return _SIQQIS_ENV_DEFAULT_FALLBACK


def _write_siqqis_core_env_default() -> None:
    """v0.8.1 · 为 init / guided-init 覆盖 .env.development 为 SIQQIS_CORE 单包默认（JSON 后端，无 PG）"""
    (ROOT / ".env.development").write_text(_read_siqqis_core_env_default(), encoding="utf-8")


def _write_init_session_scripts() -> None:
    """v0.8.1 · 生成 PowerShell / Bash 两个 session binder · 为 DWS_SESSION 自举提供断点"""
    ps1 = ROOT / "init_session.ps1"
    sh = ROOT / "init_session.sh"
    ps1.write_text(_INIT_SESSION_PS1, encoding="utf-8", newline="\r\n")
    sh.write_text(_INIT_SESSION_SH, encoding="utf-8", newline="\n")
    try:
        import stat

        sh.chmod(sh.stat().st_mode | stat.S_IEXEC | stat.S_IXGRP | stat.S_IXOTH)
    except OSError:
        pass


def _write_start_here(
    preset: str,
    intent: str,
    bundle_profile: str,
    bundle_label: str,
    bundle_description: str,
    workspace_name: str,
) -> None:
    title = workspace_name.strip() or "SIQQIS_CORE 工作区"
    is_full_plane = (bundle_profile or "").lower() == "full-control-plane"
    next_step_8099 = (
        "- **要 8099 king_console 控制面** → 首次需 `cd king_console/web_ui; npm install`（若未装 Node.js 先装），然后 `python king_agent_daemon.py`。"
        if is_full_plane
        else "- **要 8099 king_console 控制面** → 需改用 `full-control-plane` 档重新初始化（lite 档不带 king_console 源码）。"
    )
    lines = [
        f"# {title}",
        "",
        "> 欢迎使用硅炁 SIQQIS_CORE 初始化结果。本文件由 `siqqis-siqqis_core` 自动生成 —— 请按顺序跑完 6 步再进入任何业务动作。",
        "",
        f"- **发行档**：`{bundle_profile}`（{bundle_label}）",
        f"- **说明**：{bundle_description or '（无）'}",
        f"- **预设**：`{preset or 'auto'}`",
        f"- **你的原话**：{intent or '（空）'}",
        "",
        "---",
        "",
        "## 必跑 6 步 · 一次到位",
        "",
        "### 第 0 步 · 安装 Python 依赖（首次初始化必做一次）",
        "",
        "本目录 `requirements.txt` 包含 `fastapi` / `pydantic` / `PyJWT` / `PyYAML` / `jsonschema` 等 SIQQIS_CORE 运行依赖。**未装依赖前 gate / smoke-test 会报 ModuleNotFoundError**。",
        "",
        "**PowerShell（Windows）**：",
        "",
        "```powershell",
        "python -m venv .venv",
        ".venv\\Scripts\\Activate.ps1",
        "pip install -r requirements.txt",
        "```",
        "",
        "**Bash / zsh**：",
        "",
        "```bash",
        "python -m venv .venv && source .venv/bin/activate",
        "pip install -r requirements.txt",
        "```",
        "",
        "> 若选了 `lite` 档，`moviepy` / `pyautogen` / `psycopg2-binary` 这几个大包可暂缓装（只是业务可选能力，不阻塞 SIQQIS_CORE 主循环）。",
        "",
        "### 第 1 步 · 让 SIQQIS_CORE 认识你（初始化设定 · 最重要）",
        "",
        "刚装好的 SIQQIS_CORE 还不知道你是谁——称呼与口吻处于**待设定**状态（等你来设定，而不是预设某个名字）。",
        "",
        "对助手（SIQQIS_CORE 本体）直接说：",
        "",
        "```text",
        "开始 SIQQIS_CORE 初始化设定",
        "```",
        "",
        "它会问你 4 件事：**怎么称呼你、它用什么口吻、专工怎么路由、第一件想做的事**——设完后它会把你的设定写进自己的身份文件。",
        "",
        "### 第 2 步 · 绑定当前窗口会话（每个新窗口都要做一次）",
        "",
        "硅炁门禁要求每个 shell 窗口固定一个 `DWS_SESSION` 环境变量。否则所有 route/execute 都会被 `session_unbound` 拦住。",
        "",
        "**PowerShell**：",
        "",
        "```powershell",
        "powershell -ExecutionPolicy Bypass -File .\\init_session.ps1",
        "```",
        "",
        "**Bash / zsh**：",
        "",
        "```bash",
        "source ./init_session.sh",
        "```",
        "",
        "这两个脚本会：随机生成 `DWS_SESSION` → 写入当前 shell 环境 → 跑一次 `scripts/agent/agent_router.py gate` 验收。",
        "",
        "### 第 3 步 · 确认门禁 posture",
        "",
        "上一步 gate 输出里，请确认：",
        "",
        '- `"gate": "clear"` / `"idle"` / `"agent_active"` ——不再是 `session_unbound`',
        '- `"session_contract.dws_session_env_set": true`',
        '- `"pending_proposals.rules_engine_count": 0` —— 发行包默认走 JSON 后端应为 0；若是 >0，说明 `.env.development` 已切到共享 PG',
        "",
        "### 第 4 步 · 最小烟测",
        "",
        "```bash",
        "siqqis-siqqis_core smoke-test --target .",
        "```",
        "",
        "或在本目录里：",
        "",
        "```bash",
        "python scripts/workspace_init.py --smoke-test",
        "```",
        "",
        "返回 code 0 + gate 含 `session_id` 即门禁通过。",
        "",
        "### 第 5 步 · 选择下一步",
        "",
        "- **只想走命令行 / 治理链** → 不用启任何服务，继续向助手下达业务指令即可。",
        next_step_8099,
        "- **要切到独立 PostgreSQL** → 编辑 `.env.development`，解除底部「PostgreSQL 升级块」注释；**强烈建议新建独立库 `siqqis_<工作区名>`，不要复用上游业务库**。",
        "- **注**：8000 Review 台（human_review / Settings 后台）是 OneTake **业务层入口**，v0.9.0 起不随 SIQQIS_CORE 发行包发行；如需请在业务工作区启动 `start_review_server.py`。",
        "",
        "---",
        "",
        "## 你可以直接对助手说",
        "",
        "- **「开始 SIQQIS_CORE 初始化设定」→ 必做第一步**：助手会按 `ONBOARDING_PROMPTS.md` 的 4 层问你并写回身份。",
        "- 「我想确认硅炁门禁是否正常」→ 助手会跑 gate / smoke 并解读结果。",
        "- 「我想启动 8099 控制面」→ 助手会先帮你 `npm install` 再启 daemon。",
        "",
        "## 附加文件",
        "",
        "- `init_session.ps1` / `init_session.sh`：会话自举脚本（每个新窗口跑一次）",
        "- `ONBOARDING_PROMPTS.md`：分层提问模板",
        "- `ONBOARDING_PROFILE.template.json`：初始化配置草稿",
        "- `.env.development`：SIQQIS_CORE 默认走 JSON 本地后端，干净起步；切 PG 见文件内注释。",
        "- `requirements.txt`：Python 运行依赖清单（第 0 步用）",
        "",
    ]
    (ROOT / "START_HERE.md").write_text("\n".join(lines), encoding="utf-8")
    _write_onboarding_prompts()
    _write_onboarding_template()
    _write_init_session_scripts()
    _write_siqqis_core_env_default()
    print(
        "[siqqis_core_experience_init] wrote START_HERE.md (6-step checklist) / ONBOARDING_PROMPTS.md / "
        "ONBOARDING_PROFILE.template.json / init_session.ps1 / init_session.sh / "
        ".env.development (SIQQIS_CORE json-default · SSOT=siqqis_core_manifest/siqqis_core_env_default.example)",
        flush=True,
    )


def main() -> int:
    p = argparse.ArgumentParser(description="SIQQIS_CORE guided experience init")
    p.add_argument("--preset", default="auto")
    p.add_argument("--intent", default="")
    p.add_argument("--bundle-profile", default="full-control-plane")
    p.add_argument("--bundle-label", default="")
    p.add_argument("--bundle-description", default="")
    p.add_argument("--bundle-inference-json", default="{}")
    p.add_argument("--workspace-name", default="")
    p.add_argument("--reset-state", action="store_true")
    p.add_argument("--smoke-test", action="store_true")
    args = p.parse_args()

    try:
        json.loads(args.bundle_inference_json or "{}")
    except json.JSONDecodeError:
        pass

    _write_start_here(
        args.preset,
        args.intent,
        args.bundle_profile,
        args.bundle_label,
        args.bundle_description,
        args.workspace_name,
    )

    wi = ROOT / "scripts" / "workspace_init.py"
    if not wi.exists():
        print("[siqqis_core_experience_init] workspace_init.py missing", file=sys.stderr)
        return 2

    if args.reset_state:
        r = subprocess.run(
            [sys.executable, str(wi), "--reset-state"],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            timeout=120,
            **_SUBPROC_KW, encoding="utf-8", errors="replace",
        )
        if r.stdout:
            print(r.stdout, end="")
        if r.stderr:
            print(r.stderr, end="", file=sys.stderr)
        if r.returncode != 0:
            return int(r.returncode)

    if args.smoke_test:
        r = subprocess.run(
            [sys.executable, str(wi), "--smoke-test"],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            timeout=120,
            **_SUBPROC_KW, encoding="utf-8", errors="replace",
        )
        if r.stdout:
            print(r.stdout, end="")
        if r.stderr:
            print(r.stderr, end="", file=sys.stderr)
        return int(r.returncode)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
