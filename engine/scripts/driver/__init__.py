# -*- D-SELF-DESC -*-
# module: scripts.driver
# purpose: Cursor IDE 驱动层 - 统一适配器
# modify_preconditions:
#   - 读 docs/platform/MASTER_EXECUTION_PLAN.md (SIQQIS_CORE-DRV 部分)
#   - 读 .cursor/rules/persona.mdc (路由协议)
# constraints:
#   - PowerShell 环境，无 bash
#   - 不直接 import king_console（避免循环）
