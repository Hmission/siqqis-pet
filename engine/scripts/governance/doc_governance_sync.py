# -*- coding: utf-8 -*-
"""
文档治理同步：顺序执行文档关联补全、模块 README 同步、索引重建、知识图谱构建。
在完成 docs/ 下文档或相关功能修改后运行，可由 Cursor 在会话中执行，或由 Git pre-commit 触发。

用法：python scripts/governance/doc_governance_sync.py
"""

import subprocess
import sys
import logging
from pathlib import Path

from utils.storage_roots import get_log_root

try:
    from siqqis_core import binds
except Exception:  # siqqis_core 包不可用时提供零开销 no-op，避免治理脚本对业务包形成硬依赖

    def binds(**_kw):
        def _identity(obj):
            return obj

        return _identity


ROOT = Path(__file__).resolve().parent.parent.parent
_NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
SCRIPTS = ROOT / "scripts"

# 配置日志
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
    handlers=[logging.FileHandler(str(get_log_root() / "governance_sync.log"), encoding="utf-8"), logging.StreamHandler(sys.stdout)],
)
logger = logging.getLogger(__name__)


@binds(agent="lao-gui", pipeline="doc_governance", kg_node="doc_governance_sync")
def main():
    # 确保日志目录存在
    get_log_root().mkdir(parents=True, exist_ok=True)

    # 注意：add_relates_and_section.py 已归档到 scripts/_archive/one_time_fixes/，
    # 属一次性修复脚本，不再纳入常规治理步骤；若需重跑请显式从归档目录调用。
    steps = [
        ("sync_module_readmes.py", [], "各 docs/<module>/README.md 的 type/status/简介"),
        ("search/build_all_indexes.py", ["--only", "doc"], "重建 docs/INDEX 与 doc_index"),
        ("governance/build_knowledge_governance_graph.py", [], "构建文档知识治理图谱"),
    ]

    failed_steps = []

    for name, extra_args, desc in steps:
        p = SCRIPTS / name
        if not p.exists():
            error_msg = f"脚本不存在: {name}"
            logger.error(error_msg)
            print(f"[doc_governance_sync] 跳过（不存在）: {name}", file=sys.stderr)
            failed_steps.append((name, error_msg))
            continue

        logger.info(f"开始执行: {name} ({desc})")
        print(f"[doc_governance_sync] 运行 {name} ({desc}) ...")

        try:
            r = subprocess.run(
                [sys.executable, str(p), *extra_args],
                cwd=str(ROOT),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",  # 编码错误时用替换字符，避免崩溃
                creationflags=_NO_WINDOW,
            )

            # 输出脚本的标准输出（处理编码问题）
            if r.stdout:
                # 只记录到日志文件（日志文件支持 UTF-8），不输出到控制台（避免 Windows 编码问题）
                # 日志文件在 logs/governance_sync.log，可以查看完整输出
                logger.debug(f"脚本输出:\n{r.stdout}")

            if r.returncode != 0:
                error_msg = f"脚本执行失败: {name}，退出码 {r.returncode}"
                logger.error(error_msg)
                if r.stderr:
                    logger.error(f"错误输出: {r.stderr}")
                    print(f"[doc_governance_sync] 错误: {r.stderr}", file=sys.stderr)
                failed_steps.append((name, error_msg))
                print(f"[doc_governance_sync] {name} 退出码 {r.returncode}", file=sys.stderr)
                sys.exit(r.returncode)
            else:
                logger.info(f"成功完成: {name}")

        except Exception as e:
            error_msg = f"执行异常: {name} - {str(e)}"
            logger.exception(error_msg)
            print(f"[doc_governance_sync] {error_msg}", file=sys.stderr)
            failed_steps.append((name, error_msg))
            sys.exit(1)

    if failed_steps:
        print("\n" + "=" * 60)
        print("执行失败:")
        for step_name, error in failed_steps:
            print(f"  - {step_name}: {error}")
        print("=" * 60)
        sys.exit(1)

    logger.info("文档治理同步完成")
    print("[doc_governance_sync] 完成。")


if __name__ == "__main__":
    main()
