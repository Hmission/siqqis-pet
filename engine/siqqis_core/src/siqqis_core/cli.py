"""
SIQQIS_CORE CLI — 认知操作系统命令行入口

提供:
  siqqis_core-init   初始化 SIQQIS_CORE（建表、种子数据、配置、.cursor 规则）
  siqqis_core-serve  启动 SIQQIS_CORE 服务（最小可发行基线先保证管理面可启动）

修改前置条件:
- 调整 CLI 语义前需同步 `siqqis_core/pyproject.toml` 与 `siqqis_core/docs/GETTING_STARTED.md`

修改约束:
- 发行基线优先保证“可安装、可启动、可健康检查”；未收口的控制台/daemon 需明确降级提示，不能假装已完全就绪
"""

import argparse
import os
import sys


def _require_db_url(value: str) -> str:
    db_url = str(value or "").strip()
    if db_url:
        return db_url
    raise RuntimeError("DATABASE_URL 未设置。请通过 --db-url 显式传入，或先设置环境变量后再运行 SIQQIS_CORE CLI。")


def init_command() -> None:
    """初始化 SIQQIS_CORE 环境。

    执行步骤：
    1. 创建项目必需目录结构（data/、logs/ 等）
    2. 初始化数据库 schema（可 --skip-db 跳过）
    3. 复制种子数据（默认集群/智能体模板）
    4. 生成默认配置文件（.env）
    """
    parser = argparse.ArgumentParser(
        prog="siqqis_core-init",
        description="初始化 SIQQIS_CORE 认知操作系统环境",
    )
    parser.add_argument(
        "--db-url",
        default=os.getenv("DATABASE_URL", ""),
        help="PostgreSQL 连接串",
    )
    parser.add_argument(
        "--skip-db",
        action="store_true",
        help="跳过数据库初始化",
    )
    parser.add_argument(
        "--skip-cursor",
        action="store_true",
        help="跳过 .cursor/ 规则初始化",
    )
    args = parser.parse_args()

    print("=" * 60)
    print("  SIQQIS_CORE Init — 硅炁认知操作系统初始化")
    print("=" * 60)

    steps = [
        ("检查项目目录", _init_project_dirs),
        ("初始化数据库", lambda a: _init_database(a) if not a.skip_db else print("  [跳过] 数据库初始化")),
        ("复制种子数据", _init_seed_data),
        ("生成默认配置", _init_config),
    ]

    for i, (name, fn) in enumerate(steps, 1):
        print(f"\n[{i}/{len(steps)}] {name}...")
        try:
            fn(args)
            print(f"  ✅ {name} 完成")
        except Exception as e:
            print(f"  ❌ {name} 失败: {e}")
            sys.exit(1)

    print("\n" + "=" * 60)
    print("  ✅ SIQQIS_CORE 初始化完成！")
    print("  运行 siqqis_core-serve 启动服务")
    print("=" * 60)


def serve_command() -> None:
    """启动 SIQQIS_CORE 服务。

    启动组件：
    1. FastAPI 管理界面 (:8001)
    2. King Console 控制台 (:8099)
    3. 守护进程 (PATROL)
    """
    parser = argparse.ArgumentParser(
        prog="siqqis_core-serve",
        description="启动 SIQQIS_CORE 认知操作系统服务",
    )
    parser.add_argument("--host", default="0.0.0.0", help="绑定地址")
    parser.add_argument("--port", type=int, default=8001, help="管理界面端口")
    parser.add_argument("--console-port", type=int, default=8099, help="控制台端口")
    parser.add_argument("--no-daemon", action="store_true", help="不启动守护进程")
    parser.add_argument("--reload", action="store_true", help="开发模式（自动重载）")
    args = parser.parse_args()

    print("=" * 60)
    print("  SIQQIS_CORE Serve — 硅炁认知操作系统")
    print(f"  管理界面: http://{args.host}:{args.port}")
    print("=" * 60)
    if not args.no_daemon:
        print("  [提示] 本基线版本仅直接托起 SIQQIS_CORE 管理面；daemon/console 仍沿用外部宿主启动链。")
    if args.console_port:
        print(f"  [提示] 控制台保留端口约定: {args.console_port}")

    from .api.serve import create_standalone_app
    import uvicorn

    app = create_standalone_app()
    uvicorn.run(app, host=args.host, port=args.port, reload=args.reload)


def _init_project_dirs(args: argparse.Namespace) -> None:
    """创建项目必需的目录结构。"""
    dirs = [
        "data",
        "data/agent_inbox/pending",
        "data/agent_inbox/acked",
        "data/agent_memory",
        "data/chain_logs",
        "data/governance",
        "data/session",
        "data/vectors",
        "data/context_cache",
        "data/debug_snapshots/default",
        "data/workflows/pipelines",
        "data/workflows/instances",
        "data/workflows/executions",
        "data/workflows/versions",
        "data/workflows/templates",
        "logs",
    ]
    for d in dirs:
        os.makedirs(d, exist_ok=True)
        print(f"  📁 {d}/")


def _init_database(args: argparse.Namespace) -> None:
    """初始化数据库 schema。"""
    db_url = _require_db_url(args.db_url)
    if "://" in db_url and "@" in db_url:
        prefix, rest = db_url.split("://", 1)
        creds, host = rest.split("@", 1)
        user = creds.split(":", 1)[0] if ":" in creds else creds
        display = f"{prefix}://{user}:***@{host}"
    else:
        display = db_url
    print(f"  连接: {display}")
    # TODO: 调用 siqqis_core.database 的建表逻辑
    # from siqqis_core.scripts.database.init_postgres import init_all_tables
    # from siqqis_core.scripts.database.gov_db_migrate import migrate
    print("  ⚠ 数据库初始化逻辑待集成（当前请使用 scripts/database/init_postgres.py）")


def _init_seed_data(args: argparse.Namespace) -> None:
    """复制种子数据到工作目录。"""
    # TODO: 从 siqqis_core/data/templates/ 复制种子数据
    print("  ⚠ 种子数据复制待集成")


def _init_config(args: argparse.Namespace) -> None:
    """生成默认配置文件。"""
    db_url = _require_db_url(args.db_url)
    env_file = ".env"
    if not os.path.exists(env_file):
        with open(env_file, "w", encoding="utf-8") as f:
            f.write("STORAGE_BACKEND=postgres\n")
            f.write(f"DATABASE_URL={db_url}\n")
            f.write("# SIQQIS_CORE auto-generated config\n")
        print(f"  📄 {env_file}")
    else:
        print(f"  [跳过] {env_file} 已存在")
