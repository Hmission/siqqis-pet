/**
 * AI 收件箱：技术标识 → 大王可读中文（可观测性/可操作性）
 */

const MESSAGE_TYPE_ZH: Record<string, string> = {
  trigger_governance_check: '治理巡检（手动触发）',
  governance_check: '治理检查',
  health_ping: '健康探活',
  memory_warn: '记忆总线告警',
  evolution_suggest: '演化建议',
  read_status: '读取系统状态',
  generate_report: '生成统计报告',
  test: '测试消息',
  console_test: '控制台链路测试',
  git_governance: 'Git 治理通知',
  patrol: '夜巡 / 巡检',
  patrol_git: '夜巡 · Git',
  patrol_model_usage: '夜巡 · 模型用量',
  retrospective_scheduler: '复盘调度',
};

/** 消息类型 slug → 中文标题（用于 AI 收件箱列表头） */
export function inboxMessageTypeLabel(type: string | undefined): { label: string; slug: string } {
  const slug = (type || '').trim();
  if (!slug) return { label: '系统消息', slug: '' };
  const hit = MESSAGE_TYPE_ZH[slug];
  if (hit) return { label: hit, slug };
  return { label: `未登记类型：${slug}`, slug };
}

/** JSON 键 → 中文表头（KV 表） */
export function inboxKvKeyZh(key: string): string {
  const map: Record<string, string> = {
    type: '类型',
    message: '说明',
    body: '正文',
    summary: '摘要',
    timestamp: '时间',
    source: '来源',
    status: '状态',
    trigger: '触发',
    action: '动作',
    priority: '优先级',
    id: '编号',
    title: '标题',
    error: '错误',
    ok: '是否成功',
    session_id: '会话 ID',
    mode: '模式',
    payload: '载荷',
  };
  return map[key] ?? key;
}

/** 部分枚举值 → 中文（值列） */
/** 待处理卡片上的 source 标签 */
export function inboxSourceLabel(source: string | undefined): string {
  const s = (source || '').trim();
  if (!s) return '—';
  const map: Record<string, string> = {
    git_governance: 'Git 治理',
    governance_check: '治理检查',
    console_test: '控制台测试',
    health_ping: '健康探活',
  };
  return map[s] || s;
}

export function inboxKvValueHint(key: string, value: unknown): string {
  if (value === null || value === undefined) return '—';
  if (typeof value === 'boolean') return value ? '是' : '否';
  if (typeof value !== 'string') return String(value);
  const v = value.trim();
  if (key === 'type' && MESSAGE_TYPE_ZH[v]) return `${MESSAGE_TYPE_ZH[v]}（${v}）`;
  return v;
}
