"""
siqqis_core_experience_init.py — 安装后引导体验层（桌宠单发行包版）

由 install.py 安装完成后调用，向目标目录根写入：
  START_HERE.md / ONBOARDING_PROMPTS.md / ONBOARDING_PROFILE.template.json
  init_session.ps1 / init_session.sh

约定：
- 既有 ONBOARDING_PROFILE.json（用户档案）永不覆盖；其余引导文件幂等刷新。
- 不生成旧控制台（8888/8099）指引；桌宠是唯一界面。
- 目标目录根 = --target-root（默认：脚本上两级，即 <repo>/engine/scripts → <repo>）。
"""

from __future__ import annotations

import argparse
import json
import sys
for _s in (sys.stdout, sys.stderr):
    try:
        if hasattr(_s, "reconfigure"):
            _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

from pathlib import Path

DEFAULT_ROOT = Path(__file__).resolve().parents[2]


def _profile_template() -> dict:
    return {
        "_comment": "初始化档案模板：与助手完成问答后另存为 ONBOARDING_PROFILE.json（本文件仅为模板，不会被覆盖）",
        "call_user_as": "",
        "assistant_self_style": "硅炁",
        "preferred_specialist_mode": "auto_route",
        "preferred_specialists": [],
        "collaboration_style": "先问少量关键问题，再执行",
        "health_check_on_first_open": True,
        "first_focus": "",
        "notes": "",
    }


def _onboarding_prompts() -> list[str]:
    return [
        "# 硅炁初始化问答模板",
        "",
        "建议助手先问 4 层关键问题，再进入执行：",
        "",
        "1. 身份称谓层",
        "- 以后怎么称呼你？例如：老板 / 你。",
        "- 助手默认用什么口吻和你协作？例如：简洁助手 / 硅炁。",
        "",
        "2. 专工协作层",
        "- 默认路由方式：自动路由 / 先解释再路由 / 点名再路由。",
        "- 希望默认偏向哪些专工：前端、后端、引擎、治理、文档、综合。",
        "",
        "3. 启动策略层",
        "- 开局是否先做门禁与健康检查（`python scripts/siqqis_ops.py verify`）？",
        "- 是否接入 IDE 活动 hook（`python scripts/hooks/install_hook.py --host qoder --guards`）？",
        "",
        "4. 当前目标层",
        "- 你现在最想让硅炁帮你做的第一件事是什么？",
        "",
        "设定完成后：把答案写入工作区根的 `ONBOARDING_PROFILE.json` 留档（参考同名 `.template.json`）。",
    ]


def _start_here(workspace_name: str) -> list[str]:
    title = workspace_name.strip() or "硅炁工作区"
    return [
        f"# {title}",
        "",
        "> 欢迎使用硅炁（单发行包）。本文件由安装器自动生成 —— 按顺序做完 6 步即可开始使用。",
        "",
        "## 必跑 6 步",
        "",
        "### 0. 安装依赖",
        "",
        "```powershell",
        "npm install",
        "python -m pip install -r engine/requirements.txt",
        "```",
        "",
        "要求：Node.js ≥ 20，Python ≥ 3.10。",
        "",
        "### 1. 启动桌宠",
        "",
        "```powershell",
        "npm start          # 或双击 硅炁桌宠.exe",
        "```",
        "",
        "桌宠会自动拉起内嵌核心（`siqqis-core` 127.0.0.1:8899），左栏所有面板都从该核心取数。",
        "",
        "### 2. 填写模型 Key",
        "",
        "左栏「模型」→ 填 API Key、模型名、Base URL、Provider → 保存（写入本机 `engine/data/model_config.json`，不入库不回显）。",
        "",
        "### 3. 接 IDE 活动 / 门禁守卫（可选）",
        "",
        "```powershell",
        "python scripts/hooks/install_hook.py --host qoder --json",
        "python scripts/hooks/install_hook.py --host qoder --guards --json   # 含门禁硬阻断",
        "```",
        "",
        "工作区根已生成 `.qoder/`（专工 / 技能 / 规则 / 守卫接线）与 `.mcp.json`；",
        "如需把 `.githooks/pre-commit` 装上：`python scripts/install_git_hooks.py --json`。",
        "",
        "### 4. 自检 / 修复 / 重置运行态",
        "",
        "```powershell",
        "python scripts/siqqis_ops.py verify --json",
        "python scripts/siqqis_ops.py smoke-test --json",
        "python scripts/siqqis_ops.py repair --json          # 只补缺失，不删用户数据",
        "python scripts/siqqis_ops.py reset-state --dry-run  # 先看；确认后加 --yes",
        "```",
        "",
        "### 5. 连仓与形象包",
        "",
        "- 登记既有项目为肢体：`python engine/scripts/governance/repo_link.py add --path <项目目录> --id <id>`（或桌宠「项目」面板）。",
        "- 官方 19 个形象包：从本仓 GitHub Release `v0.6.5`（或最新版本）下载 `siqqis-petpacks-<版本>.tar.gz`，解压到 `apps/pet/public/petpacks/`。",
        "",
        "### 6. 开始对话",
        "",
        "左栏「对话」→ 直接提需求；复杂任务可在「对话」工作台里看计划、审批与工具活动。",
        "",
        "## 附加文件",
        "",
        "- `ONBOARDING_PROMPTS.md`：4 层初始化问答模板",
        "- `ONBOARDING_PROFILE.template.json`：档案模板（你的 `ONBOARDING_PROFILE.json` 不会被覆盖）",
        "- `init_session.ps1` / `init_session.sh`：当前窗口绑会话并跑一次门禁验收",
        "- `.qoder/`：工作区级宿主包（agents / skills / rules / commands / settings）",
        "- `.mcp.json`：从 `engine/config/mcp_ssot.json` 生成的 MCP 配置",
    ]


_INIT_SESSION_PS1 = """# init_session.ps1 — bind a window session and verify the gate
# Run once per new shell: powershell -ExecutionPolicy Bypass -File .\\init_session.ps1
$ErrorActionPreference = "Stop"
if (-not $env:SIQQIS_HOST_SESSION) {
    $env:SIQQIS_HOST_SESSION = [guid]::NewGuid().ToString()
}
if (-not $env:DWS_SESSION) { $env:DWS_SESSION = $env:SIQQIS_HOST_SESSION }
Write-Host "[init_session] SIQQIS_HOST_SESSION = $($env:SIQQIS_HOST_SESSION)" -ForegroundColor Cyan
$repoRoot = Split-Path -Parent $PSCommandPath
Push-Location $repoRoot
try {
    $pyCmd = Get-Command python -ErrorAction SilentlyContinue
    if ($pyCmd) { $py = $pyCmd.Source } else { $py = "python" }
    & $py "engine/scripts/agent/agent_router.py" gate --verbose 2>&1 | Out-Host
} finally {
    Pop-Location
}
"""

_INIT_SESSION_SH = """#!/usr/bin/env bash
# init_session.sh — bind a window session and verify the gate
# Run once per new shell: source ./init_session.sh
set -u
if [ -z "${SIQQIS_HOST_SESSION:-}" ]; then
    if command -v openssl >/dev/null 2>&1; then
        SIQQIS_HOST_SESSION="$(openssl rand -hex 16)"
    elif [ -r /dev/urandom ]; then
        SIQQIS_HOST_SESSION="$(head -c 16 /dev/urandom | od -An -tx1 | tr -d ' \\n')"
    else
        SIQQIS_HOST_SESSION="$(printf '%08x%08x' "$$" "$(date +%s)")"
    fi
    export SIQQIS_HOST_SESSION
fi
export DWS_SESSION="${DWS_SESSION:-$SIQQIS_HOST_SESSION}"
echo "[init_session] SIQQIS_HOST_SESSION=${SIQQIS_HOST_SESSION}"
script_dir="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")" && pwd)"
(
    cd "$script_dir" || exit 1
    python engine/scripts/agent/agent_router.py gate --verbose
)
"""


def write_guided(root: Path, *, workspace_name: str = "") -> dict:
    """Idempotently write guided-init files to root; never overwrite user ONBOARDING_PROFILE.json."""
    root = root.resolve()
    root.mkdir(parents=True, exist_ok=True)
    files: list[str] = []

    (root / "START_HERE.md").write_text("\n".join(_start_here(workspace_name)) + "\n", encoding="utf-8", newline="\n")
    files.append("START_HERE.md")
    (root / "ONBOARDING_PROMPTS.md").write_text("\n".join(_onboarding_prompts()) + "\n", encoding="utf-8", newline="\n")
    files.append("ONBOARDING_PROMPTS.md")
    (root / "ONBOARDING_PROFILE.template.json").write_text(
        json.dumps(_profile_template(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    files.append("ONBOARDING_PROFILE.template.json")
    (root / "init_session.ps1").write_text(_INIT_SESSION_PS1, encoding="utf-8", newline="\r\n")
    files.append("init_session.ps1")
    (root / "init_session.sh").write_text(_INIT_SESSION_SH, encoding="utf-8", newline="\n")
    files.append("init_session.sh")
    try:
        import stat

        sh = root / "init_session.sh"
        sh.chmod(sh.stat().st_mode | stat.S_IEXEC | stat.S_IXGRP | stat.S_IXOTH)
    except OSError:
        pass
    preserved = (root / "ONBOARDING_PROFILE.json").is_file()
    return {"ok": True, "root": str(root), "files": files, "preserved_user_profile": preserved}


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Guided init experience files for the single release package")
    p.add_argument("--target-root", default=str(DEFAULT_ROOT), help="workspace root to write START_HERE etc.")
    p.add_argument("--workspace-name", default="")
    p.add_argument("--json", action="store_true")
    args = p.parse_args(argv)
    result = write_guided(Path(args.target_root), workspace_name=args.workspace_name)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(f"[guided-init] wrote {', '.join(result['files'])} -> {result['root']}" +
              (" (user ONBOARDING_PROFILE.json preserved)" if result["preserved_user_profile"] else ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
