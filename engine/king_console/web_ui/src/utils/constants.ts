/**
 * 硅炁控制台 — 常量与标签映射
 */

export const DIM_LABELS: Record<string, string> = {
  D1_recon_compliance: '侦察',
  D2_chain_integrity: '链路',
  D3_change_quality: '变更',
  D4_error_closure: '闭环',
  D5_governance: '治理',
  D6_efficiency: '效率',
};

export const CHECK_LABELS: Record<string, string> = {
  file_lines: '文件行数',
  session_memory: '会话记忆',
  uncommitted_changes: '未提交变更',
  test_server_health: '测试服务器',
  log_health: '日志健康',
  db_health: '数据库',
  disk_health: '磁盘健康',
  agent_sovereignty: '智能体主权',
  chain_completeness: '链路完备性',
  pipeline_monitor_health: '流水线监控链',
  chain_continuity: '链路连续性',
  chain_health: '链路健康',
  feedback_health: '反馈健康',
  index_staleness: '索引时效',
  doc_registration: '文档注册',
  dformat_coverage: 'D格式覆盖',
  console_log_hygiene: '日志卫生',
  manifest_711: '711清单',
  '711_maturity_score': '711成熟度',
  pitfall_coverage: '陷阱覆盖',
  decoupling_metrics: '解耦度量',
  feedback_system: '反馈系统',
  rule_versions: '规则版本',
  rule_conflicts: '规则冲突',
  pin_registry: '引脚注册表',
  node_doc_coverage: '节点文档覆盖',
  memory_bus_health: '记忆总线健康',
  monitoring_blind_spots: '监控盲点',
  nine_chain_scores: '九链评分',
  cross_chain_bridge: '跨链桥接',
  kg_freshness: '知识图谱新鲜度',
  kg_staleness: '图谱SSOT失效',
  kg_duplicates: '重复组件',
  log_rotation: '日志轮转',
  longrun_cleanup: '长跑残留清理',
  vitals_health: '体征健康',
};

export const MODULE_LABELS: Record<string, string> = {
  database: '数据库',
  pipeline: '流水线',
  api_gateway: '网关',
  agents: '智能体',
  quality_control: '质检',
  api: '接口层',
  core: '核心',
  services: '服务层',
  utils: '工具层',
  contracts: '契约层',
};

export const SKILL_DIM_LABELS: Record<string, string> = {
  感知: '感知',
  决策: '决策',
  规划: '规划',
  执行: '执行',
  验证: '验证',
  恢复: '恢复',
  积累: '积累',
  治理: '治理',
  效率: '效率',
};

export const STATUS_LABELS: Record<string, string> = {
  pass: '通过',
  passed: '通过',
  success: '成功',
  ok: '正常',
  running: '运行中',
  paused: '暂停中',
  fail: '失败',
  failed: '失败',
  error: '错误',
  warn: '告警',
  warning: '告警',
  timeout: '超时',
  unknown: '未知',
  done: '完成',
  delegated: '已委派',
  awaiting_confirmation: '等待确认',
  disabled: '已禁用',
  enabled: '已启用',
  loaded: '已装填',
  loaded_from_registry: '已从注册表装填',
  cold_start: '冷启动',
  empty: '空',
  skipped: '跳过',
  未运行: '离线',
  未检测到: '未检测到',
};

export const TOOL_LABELS: Record<string, string> = {
  governance_health_check: '治理健康检查',
  read_status: '状态读取',
};

export const SCRIPT_LABELS: Record<string, string> = {
  'governance_health_check.py': '治理健康检查脚本',
  'scripts/governance/governance_health_check.py': '治理健康检查脚本',
};

export const INTENT_LABELS: Record<string, string> = {
  thinking_loop: '',
  _stream_think: '',
  governance_analysis: '治理分析',
  evolution_suggest: '演进建议',
  code_health: '代码健康',
  system_status: '状态速报',
  task_planning: '任务规划',
  risk_alert: '风险预警',
  general_chat: '通用对话',
};

/** 欢迎页专工展示顺序（与 agent_router list 15 专工对齐） */
export const WELCOME_AGENT_IDS = [
  'nv-yao',
  'liu-yi-fei',
  'hu-mei-ren',
  'hei-xiong-jing',
  'qing-she-ya-tou',
  'hong-yan',
  'zhuo-mu-niao',
  'lao-gui',
  'ye-xiao',
  'chuan-shan-jia',
  'di-ting',
  'xie-zhi',
  'test-falcon',
  'self-heal-medic',
  'kg-governor',
] as const;

export const AGENT_DISPLAY_LABELS: Record<string, string> = {
  'nv-yao': '女妖',
  'liu-yi-fei': '[闲置]蛛四妹',
  'hu-mei-ren': '狐美人',
  'hei-xiong-jing': '黑熊精',
  'qing-she-ya-tou': '青蛇丫头',
  'hong-yan': '鸿雁',
  'zhuo-mu-niao': '啄木鸟',
  'lao-gui': '老龟',
  'ye-xiao': '夜枭',
  'chuan-shan-jia': '[闲置]穿山甲',
  'di-ting': '谛听',
  'xie-zhi': '獬豸',
  'test-falcon': '猎隼',
  'self-heal-medic': '灵芝',
  'kg-governor': '晶核',
};

export const AGENT_DISPLAY_EMOJI: Record<string, string> = {
  'nv-yao': '🧿',
  'liu-yi-fei': '🕷',
  'hu-mei-ren': '🦊',
  'hei-xiong-jing': '🐻',
  'qing-she-ya-tou': '🐍',
  'hong-yan': '🦅',
  'zhuo-mu-niao': '🐦',
  'lao-gui': '🐢',
  'ye-xiao': '🦉',
  'chuan-shan-jia': '🦔',
  'di-ting': '👁️',
  'xie-zhi': '⚖️',
  'test-falcon': '🎯',
  'self-heal-medic': '🍄',
  'kg-governor': '💎',
};

export function formatWelcomeAgentChip(agentId: string): string {
  const emoji = AGENT_DISPLAY_EMOJI[agentId] || '👤';
  const label = AGENT_DISPLAY_LABELS[agentId] || agentId;
  return `${emoji}${label}`;
}

export const DANGER_KEYWORDS = [
  '执行',
  '删除',
  '重启',
  '部署',
  '停止',
  '暂停',
  '回滚',
  '清空',
  '初始化',
  'rm ',
  'drop',
  'reset',
];

export const SLASH_COMMANDS = [
  { id: 'status', label: '/status', desc: '查看系统状态', fill: '查看当前系统状态和治理分数' },
  { id: 'governance', label: '/governance', desc: '治理健康检查', fill: '执行治理健康检查并报告结果' },
  { id: 'retro', label: '/retro', desc: '战后复盘', fill: '进行战后复盘：收集日志、分析风险、清理积压' },
  { id: 'inbox', label: '/inbox', desc: '读收件箱', fill: '读取并处理 AI 收件箱中的待处理消息' },
  { id: 'stats', label: '/stats', desc: '对话统计', fill: '展示最近7天的对话统计数据' },
  { id: 'help', label: '/help', desc: '显示帮助', fill: '列出所有可用的斜杠指令和功能说明' },
  { id: 'clear', label: '/clear', desc: '清空对话', fill: '' },
  { id: 'history', label: '/history', desc: '对话历史', fill: '列出最近的对话会话记录' },
];

export const INTENT_ACTIONS_MAP: Record<string, { id: string; icon: string; label: string; type: string; action?: string; question?: string; task_type?: string }[]> = {
  governance_analysis: [
    { id: 'gov_check', icon: '🔍', label: '立即检查治理', type: 'api', action: 'trigger_governance' },
    { id: 'gov_fix', icon: '🛠️', label: '生成修复命令', type: 'ask', question: '针对未通过的检查项，给出每一项的具体修复命令' },
  ],
  governance_action: [
    { id: 'gov_recheck', icon: '🔄', label: '再次检查', type: 'api', action: 'trigger_governance' },
    { id: 'gov_detail', icon: '📋', label: '查看详细报告', type: 'ask', question: '详细分析刚才治理执行的结果，哪些项通过了，哪些需要修复？' },
  ],
  code_health: [
    { id: 'code_detail', icon: '📄', label: '列出所有超标文件', type: 'ask', question: '列出所有超标文件的完整路径和行数' },
    { id: 'code_refactor', icon: '✂️', label: '生成拆分方案', type: 'ask', question: '给出超标文件的具体拆分方案和步骤' },
  ],
  risk_alert: [
    { id: 'risk_check', icon: '🔍', label: '立即检查治理', type: 'api', action: 'trigger_governance' },
    { id: 'risk_plan', icon: '📋', label: '生成应急方案', type: 'ask', question: '针对当前最大风险，生成详细的应急处理方案' },
  ],
  task_planning: [
    { id: 'task_go', icon: '🚀', label: '开始核心任务', type: 'ask', question: '细化核心任务的执行步骤，给出可直接操作的命令' },
    { id: 'task_submit', icon: '📥', label: '提交进化任务', type: 'submit_task', task_type: 'evolution_suggest' },
  ],
  evolution_suggest: [
    { id: 'evo_submit', icon: '📥', label: '提交进化任务', type: 'submit_task', task_type: 'evolution_suggest' },
    { id: 'evo_detail', icon: '🔎', label: '展开详细分析', type: 'ask', question: '针对优先级最高的建议，展开详细的实施步骤和预期效果' },
  ],
  system_status: [{ id: 'status_refresh', icon: '🔄', label: '刷新状态', type: 'refresh' }],
};

export const QUICK_ACTIONS = [
  { id: 'governance', icon: '📊', name: '治理分析', desc: '检查项、评分趋势、修复建议', question: '分析当前治理状态，哪些检查项需要修复？' },
  { id: 'status', icon: '💓', name: '系统状态', desc: '进程心跳、服务健康、运行时长', question: '报告当前系统运行状态' },
  { id: 'code', icon: '🔬', name: '代码健康', desc: '超标文件、重构优先级、耦合分析', question: '诊断代码健康状况，哪些文件需要拆分？' },
  { id: 'risk', icon: '⚠️', name: '风险预警', desc: '当前最大风险、后果评估、预防措施', question: '识别当前系统最大风险' },
  { id: 'plan', icon: '📋', name: '任务规划', desc: '下一步做什么、并行任务、本周风险', question: '建议下一步该做什么任务？' },
  { id: 'evolve', icon: '🧬', name: '演进建议', desc: '深度分析、可执行改进、工时估算', question: '生成系统演进建议' },
];
