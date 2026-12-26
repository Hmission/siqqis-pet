"""
豆包 Function Calling 工具定义 — OpenAI 兼容格式。

每个工具定义包含 name / description / parameters，
供 server.py 在构建 llm_body 时注入 "tools" 字段。
"""
from __future__ import annotations

TOOL_DEFS = [
    # ── 写入工具 ──────────────────────────────────────────
    {
        "type": "function",
        "function": {
            "name": "write_file",
            "description": "创建或覆盖文件。受沙箱权限限制，只能写入白名单目录。",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "相对于项目根的文件路径",
                    },
                    "content": {
                        "type": "string",
                        "description": "要写入的文件内容",
                    },
                    "create_dirs": {
                        "type": "boolean",
                        "description": "是否自动创建父目录。默认 false",
                    },
                },
                "required": ["path", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "edit_file",
            "description": "精确字符串替换。old_string 必须在文件中唯一匹配，替换为 new_string。",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "相对于项目根的文件路径",
                    },
                    "old_string": {
                        "type": "string",
                        "description": "要被替换的原始字符串（必须唯一匹配）",
                    },
                    "new_string": {
                        "type": "string",
                        "description": "替换后的新字符串",
                    },
                },
                "required": ["path", "old_string", "new_string"],
            },
        },
    },
    # ── 搜索工具 ──────────────────────────────────────────
    {
        "type": "function",
        "function": {
            "name": "grep_search",
            "description": "全文 ripgrep 搜索代码/文档。问「系统定义、SSOT、文档入口」时优先用 search_doc_index 定位 doc_id/path，再用 read_file 打开核对；复杂模式再用本工具。",
            "parameters": {
                "type": "object",
                "properties": {
                    "pattern": {
                        "type": "string",
                        "description": "搜索模式（支持正则），如 'def thinking_loop' 或 'TODO.*fix'",
                    },
                    "glob_filter": {
                        "type": "string",
                        "description": "文件名过滤，如 '*.py'、'*.ts'、'*.md'",
                    },
                },
                "required": ["pattern"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_doc_index",
            "description": "在 data/doc_index.json 台账中按关键词检索文档（doc_id、标题、路径摘要）。适合「某规范在哪」「8099/门禁/硅炁」等知识问答的第一步；未更新索引时请先 build_all_indexes.py --only doc。",
            "parameters": {
                "type": "object",
                "properties": {
                    "pattern": {
                        "type": "string",
                        "description": "关键词或短语，如 'SIQQIS'、'8099'、'gate'",
                    },
                    "max_lines": {
                        "type": "integer",
                        "description": "最多返回多少行摘要，默认 40，最大 80",
                    },
                },
                "required": ["pattern"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "agent_router_gate_snapshot",
            "description": "只读调用本仓库 agent_router gate，返回 announcement、session_contract、专工摘要等 JSON。用于回答「当前门禁状态」「会话绑没绑」；不执行 session_init，不替代 Cursor 内真 gate。",
            "parameters": {
                "type": "object",
                "properties": {},
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "glob_find",
            "description": "按文件名模式查找文件。",
            "parameters": {
                "type": "object",
                "properties": {
                    "pattern": {
                        "type": "string",
                        "description": "glob 模式，如 '*.py'、'*config*'、'**/test_*.ts'",
                    },
                },
                "required": ["pattern"],
            },
        },
    },
    # ── 执行工具 ──────────────────────────────────────────
    {
        "type": "function",
        "function": {
            "name": "shell_exec",
            "description": "执行受控的 Shell 命令。仅允许白名单命令（python/pip/npm/git/rg 等）。",
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {
                        "type": "string",
                        "description": "要执行的命令，如 'python scripts/governance_health_check.py --quick'",
                    },
                    "working_dir": {
                        "type": "string",
                        "description": "工作目录（相对于项目根）。为空则使用项目根",
                    },
                },
                "required": ["command"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "git_ops",
            "description": "执行 Git 操作。支持: status/diff/diff_detail/log/branch/stash_list/add_file/commit。(add_all 已下线 · 2026-04 漏洞修复)",
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": ["status", "diff", "diff_detail", "log", "branch", "stash_list", "add_file", "commit"],
                        "description": "Git 操作类型",
                    },
                    "message": {
                        "type": "string",
                        "description": "commit 时的提交信息",
                    },
                    "file_path": {
                        "type": "string",
                        "description": "add_file 时的文件路径",
                    },
                },
                "required": ["action"],
            },
        },
    },
    # ── 读取工具（已有）──────────────────────────────────
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "读取项目中指定文件的内容。受权限限制，禁止读取 .git/、.cursor/rules/ 等目录。",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "相对于项目根目录的文件路径，例如 'scripts/governance.py' 或 'config/governance_policy.json'",
                    }
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_dir",
            "description": "列出指定目录下的文件和子目录名称。",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "相对于项目根目录的目录路径，空字符串表示根目录。例如 'scripts/' 或 'config/'",
                    }
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_governance_check",
            "description": "执行治理检查脚本，获取代码健康度、治理评分、规范检查等实时结果。",
            "parameters": {
                "type": "object",
                "properties": {
                    "script": {
                        "type": "string",
                        "enum": [
                            "governance_health_check",
                            "check_code_norms",
                            "check_doc_code_consistency",
                            "run_governance_pipeline",
                            "collect_governance_metrics",
                        ],
                        "description": "要执行的治理脚本名称",
                    },
                    "mode": {
                        "type": "string",
                        "enum": ["quick", "full"],
                        "description": "执行模式：quick(快速，<10s) 或 full(完整，<60s)。默认 quick。",
                    },
                },
                "required": ["script"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_agent_skill",
            "description": "读取指定智能体的 SKILL 文件，获取该智能体的领域知识、关键代码路径、常见坑和检查清单。调用后你应切换到该智能体的身份和语气进行分析。",
            "parameters": {
                "type": "object",
                "properties": {
                    "agent_id": {
                        "type": "string",
                        "enum": [
                            "nv-yao", "liu-yi-fei", "hu-mei-ren",
                            "hei-xiong-jing", "hong-yan",
                            "zhuo-mu-niao", "lao-gui", "ye-xiao", "chuan-shan-jia",
                            "qing-she-ya-tou", "di-ting", "xie-zhi",
                        ],
                        "description": "智能体 ID。女妖(nv-yao)=分析/兜底, 蛛四妹(liu-yi-fei)=[闲置]画布全链路已由青蛇丫头接管, 狐美人(hu-mei-ren)=UI/前端, 黑熊精(hei-xiong-jing)=全栈后端, 青蛇丫头(qing-she-ya-tou)=画布全链路(前端+引擎+注册+Debug), 鸿雁(hong-yan)=规划/调度, 啄木鸟(zhuo-mu-niao)=debug/测试, 老龟(lao-gui)=文档, 夜枭(ye-xiao)=规则/治理, 穿山甲(chuan-shan-jia)=[闲置]配置需求低频, 獬豸(xie-zhi)=四引领督查/七域巡检, 谛听(di-ting)=四引领审计/思维链质检",
                    },
                },
                "required": ["agent_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "submit_to_inbox",
            "description": "仅当大王明确要求「提交方案」「写进收件箱」「生成规划给 Cursor 执行」时调用。日常问答、状态查询、谁值班等不要调用。",
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {
                        "type": "string",
                        "description": "方案标题，简明扼要概括核心内容",
                    },
                    "body": {
                        "type": "string",
                        "description": "方案正文，Markdown 格式。应包含：问题描述、分析结果、建议操作步骤、风险评估",
                    },
                    "priority": {
                        "type": "string",
                        "enum": ["normal", "important"],
                        "description": "优先级：normal(常规) 或 important(紧急)",
                    },
                    "agent_id": {
                        "type": "string",
                        "description": "建议由哪个智能体在 Cursor 中执行此方案（如 liu-yi-fei）",
                    },
                },
                "required": ["title", "body"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "query_knowledge_base",
            "description": "查询硅炁街道委员会知识库。当大王问到党建、治理、网格、服务、安全、共建共治等街道办相关话题时调用。返回相关知识条目供回答参考。",
            "parameters": {
                "type": "object",
                "properties": {
                    "topic": {
                        "type": "string",
                        "description": "查询主题关键词，如'党建引领'、'网格治理'、'核心职能'、'安全兜底'、'共建共治'",
                    }
                },
                "required": ["topic"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "query_knowledge_graph",
            "description": "查询项目知识图谱。可分析文件影响范围、热度排名、依赖路径、孤岛检测、跨模块耦合、图谱统计等。当大王问到'改了这个文件影响哪些'、'哪些文件最重要'、'模块之间耦合度'、'有没有孤立文档'时调用。",
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": ["impact", "hotspots", "path", "orphans", "coupling", "stats"],
                        "description": "查询类型：impact(影响分析)、hotspots(热度排名)、path(依赖路径)、orphans(孤岛检测)、coupling(跨模块耦合)、stats(图谱统计)",
                    },
                    "target": {
                        "type": "string",
                        "description": "查询目标。impact: 文件路径(如'agent_router.py')；path: '起点->终点'格式(如'server.py->config.json')；其他action不需要",
                    },
                },
                "required": ["action"],
            },
        },
    },
    # ── Graph4LLM 工具 ──────────────────────────────────
    {
        "type": "function",
        "function": {
            "name": "graph_retrieve",
            "description": "问谱双级检索：图谱关键词 + legacy 向量 → RRF 融合。"
                           "查代码/文档知识内容。默认 fusion 模式同时走图谱和向量通道。",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "检索关键词（必填）",
                    },
                    "top_k": {
                        "type": "integer",
                        "description": "返回 top-k 条，默认 5",
                    },
                    "mode": {
                        "type": "string",
                        "enum": ["fusion", "entity_only", "chunk_only"],
                        "description": "fusion=RRF 融合（默认）, entity_only=仅实体匹配, chunk_only=仅向量相似度",
                    },
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "workflow_graph_query",
            "description": "WorkflowGraph 图记忆路由查询。查历史路由记录（lookup）、"
                           "各专工统计（stats）、全量结构摘要（raw）。",
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": ["lookup", "stats", "raw"],
                        "description": "lookup=查历史路由, stats=专工统计, raw=全量结构摘要",
                    },
                    "query": {
                        "type": "string",
                        "description": "仅 lookup 时使用，检索关键词",
                    },
                    "min_similarity": {
                        "type": "number",
                        "description": "lookup 时最小文本重叠度，默认 0.3",
                    },
                    "top_k": {
                        "type": "integer",
                        "description": "lookup 返回条数，默认 5",
                    },
                },
                "required": ["action"],
            },
        },
    },
    # ── 画布工具面（SIQQIS_CORE 移植 v0.2）──────────────────────
    {
        "type": "function",
        "function": {
            "name": "canvas_get_state",
            "description": "读取 Infinite Canvas 当前画布（节点/连线/数量摘要）。操作画布前先调用它了解现状。",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "canvas_apply_ops",
            "description": "批量修改 Infinite Canvas 画布。ops 为操作数组，支持：add_node（nodeType: text/image/video/audio/config，可带 id/title/position/metadata.content）、connect_nodes（fromNodeId/toNodeId）、update_node（id/metadata）、delete_node（ids）等。一次可提交多个操作，适合搭建/调整画布结构。",
            "parameters": {
                "type": "object",
                "properties": {
                    "ops": {
                        "type": "array",
                        "description": "操作数组，例如 [{\"type\":\"add_node\",\"nodeType\":\"text\",\"id\":\"n1\",\"title\":\"标题\",\"position\":{\"x\":0,\"y\":0},\"metadata\":{\"content\":\"内容\"}}]",
                        "items": {"type": "object"},
                    }
                },
                "required": ["ops"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "canvas_create_flow",
            "description": "在 Infinite Canvas 画布上创建一条生成流程（提示词节点+生成配置节点+自动连线），用于为内容生产搭建图片/视频/文本/音频生成流。",
            "parameters": {
                "type": "object",
                "properties": {
                    "prompt": {"type": "string", "description": "生成用提示词（必填）"},
                    "title": {"type": "string", "description": "流程标题"},
                    "mode": {"type": "string", "enum": ["text", "image", "video", "audio"], "description": "生成模态，默认 image"},
                    "x": {"type": "number", "description": "画布横坐标，默认 0"},
                    "y": {"type": "number", "description": "画布纵坐标，默认 0"},
                },
                "required": ["prompt"],
            },
        },
    },
]
