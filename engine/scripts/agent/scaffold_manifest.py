#!/usr/bin/env python3
"""
scaffold_manifest.py — 711 模块 manifest 脚手架生成器

用法：
  python scripts/agent/scaffold_manifest.py --module <模块目录> [--lang py|ts] [--owner <agent-id>]

示例：
  python scripts/agent/scaffold_manifest.py --module agents --owner hei-xiong-jing
  python scripts/agent/scaffold_manifest.py --module editing_center/src/features/canvas --lang ts

生成内容：
  在目标目录下创建 manifest.py（或 manifest.ts），包含 711 标准结构。
  若文件已存在则不覆盖，仅输出提示。
"""

import argparse
import os
import sys
import json
from datetime import date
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

# ── 模板 ──────────────────────────────────────────────

MANIFEST_PY_TEMPLATE = '''"""
{module_id} 模块 manifest — 711 自描述

7自+1人+1党 能力声明，供 agent_router 和治理工具自动读取。
"""

MANIFEST = {{
    "id": "{module_id}",
    "purpose": "TODO: 一句话描述本模块职责",
    "layer": "{layer}",
    "owner": "{owner}",

    "exports": [
        # TODO: 列出本模块对外暴露的核心接口
    ],
    "imports": [
        # TODO: 列出本模块依赖的外部模块
    ],

    "governance": {{
        "last_audit": "{today}",
        "max_lines_per_file": 500,
        "current_lines": {{}},
        "test_dir": "tests/{module_id}/",
        "test_coverage": 0.0,
        "known_pitfalls": [],
        "health_endpoint": "",
    }},

    "capabilities_711": {{
        "self_describe":   True,     # 本文件
        "self_verify":     False,    # TODO: 补充测试
        "self_diagnose":   False,    # TODO: 健康检查
        "self_heal":       False,    # TODO: 异常恢复
        "self_evolve":     False,    # TODO: pitfall 自动注册
        "self_organize":   False,    # TODO: 模块可独立加载/卸载
        "self_program":    False,    # TODO: aiHints 填充
        "human_in_loop":   True,     # 关键变更需大王审批
        "party_guidance":  False,    # TODO: 偏差检测
    }},

    "ai_hints": {{
        "when_to_modify": "TODO: 什么场景需要改这个模块",
        "danger_zones": [
            # TODO: 改此模块时容易踩的坑
        ],
        "quick_start": "TODO: 专工上手三步走",
        "related_modules": [],
    }},
}}
'''

MANIFEST_TS_TEMPLATE = """/**
 * {module_id} 模块 manifest — 711 自描述
 *
 * 7自+1人+1党 能力声明，供 agent_router 和治理工具自动读取。
 */

export const manifest = {{
  id: '{module_id}',
  purpose: 'TODO: 一句话描述本模块职责',
  layer: '{layer}',
  owner: '{owner}',

  exports: [
    // TODO: 列出本模块对外暴露的核心接口
  ],
  imports: [
    // TODO: 列出本模块依赖的外部模块
  ],

  governance: {{
    lastAudit: '{today}',
    maxLines: 500,
    currentLines: 0,
    testFile: '',
    testCoverage: 0,
    knownPitfalls: [],
  }},

  capabilities_711: {{
    self_describe:   true,     // 本文件
    self_verify:     false,    // TODO: 补充测试
    self_diagnose:   false,    // TODO: 健康检查
    self_heal:       false,    // TODO: 异常恢复
    self_evolve:     false,    // TODO: pitfall 自动注册
    self_organize:   false,    // TODO: 模块可独立加载/卸载
    self_program:    false,    // TODO: aiHints 填充
    human_in_loop:   true,     // 关键变更需大王审批
    party_guidance:  false,    // TODO: 偏差检测
  }},

  aiHints: {{
    whenToModify: 'TODO: 什么场景需要改这个模块',
    dangerZones: [
      // TODO: 改此模块时容易踩的坑
    ],
    quickStart: 'TODO: 专工上手三步走',
    relatedModules: [],
  }},
}} as const;
"""

# ── 层级推断 ──────────────────────────────────────────

LAYER_MAP = {
    "agents": "business",
    "pipeline": "business",
    "quality_control": "business",
    "api": "interface",
    "human_review": "interface",
    "core": "foundation",
    "database": "infrastructure",
    "utils": "infrastructure",
    "integrations": "integration",
    "services": "service",
    "scripts": "tooling",
}


def infer_layer(module_path: str) -> str:
    """根据模块路径推断层级归属"""
    top = module_path.replace("\\", "/").split("/")[0]
    return LAYER_MAP.get(top, "business")


def main():
    parser = argparse.ArgumentParser(description="711 模块 manifest 脚手架生成器")
    parser.add_argument("--module", required=True, help="目标模块目录（相对于项目根）")
    parser.add_argument("--lang", choices=["py", "ts"], default="py", help="生成 Python 或 TypeScript manifest")
    parser.add_argument("--owner", default="TODO", help="归属智能体 agent_id")
    parser.add_argument("--dry-run", action="store_true", help="仅预览，不写文件")
    args = parser.parse_args()

    # 推断模块 ID
    module_id = args.module.replace("\\", "/").replace("/", "_").strip("_")
    if "/" in args.module:
        # 取最后一段作为简短 ID
        module_id = args.module.replace("\\", "/").split("/")[-1]

    layer = infer_layer(args.module)
    today = date.today().isoformat()

    # 选模板
    if args.lang == "ts":
        template = MANIFEST_TS_TEMPLATE
        filename = "manifest.ts"
    else:
        template = MANIFEST_PY_TEMPLATE
        filename = "manifest.py"

    content = template.format(
        module_id=module_id,
        layer=layer,
        owner=args.owner,
        today=today,
    )

    target_path = os.path.join(args.module, filename)

    if args.dry_run:
        print(f"[dry-run] 将写入: {target_path}")
        print(content)
        return

    if os.path.exists(target_path):
        print(f"⚠️  {target_path} 已存在，不覆盖。使用 --dry-run 预览新模板。")
        sys.exit(0)

    # 确保目录存在
    os.makedirs(args.module, exist_ok=True)

    with open(target_path, "w", encoding="utf-8") as f:
        f.write(content)

    print(f"✅ 已生成: {target_path}")
    print(f"   模块 ID: {module_id}")
    print(f"   层级: {layer}")
    print(f"   归属: {args.owner}")
    print(f"   语言: {args.lang}")
    print(f"   ⚠️  请填充 TODO 项，使 manifest 反映真实模块状态。")


if __name__ == "__main__":
    main()
