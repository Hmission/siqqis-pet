/**
 * useConsole 纯函数与副作用小块，减轻 useConsole.ts 体积。
 */
import type { ChatMessage, GatewayLlmConfig, LlmPickerOption } from '../types';

declare global {
  interface Window {
    Chart?: new (ctx: CanvasRenderingContext2D, config: unknown) => { destroy: () => void };
    _skillRadarChart?: { destroy: () => void };
  }
}

export const PERSISTED_CARD_TYPES = new Set([
  'thinking_gate',
  'governance',
  'status',
  'gov_data',
  'execution',
  'thinking_routing',
  'thinking_tools',
  'thinking_confirm',
  'thinking_done',
]);

export const RENDERABLE_ROLES = new Set<ChatMessage['role']>(['user', 'assistant', 'error', 'card', 'execution']);

/** 去掉零宽字符等「有字符串但屏幕上像空」的内容，避免假消息挡住欢迎页 */
export function normalizeVisibleChatText(s: string): string {
  return String(s || '')
    .replace(/[\u200B-\u200D\uFEFF]/g, '')
    .replace(/\u00A0/g, ' ')
    .trim();
}

export function hasRenderableContent(msg: Pick<ChatMessage, 'role' | 'content' | 'cardType'>): boolean {
  if (msg.role === 'execution') return true;
  if (msg.role === 'card') return PERSISTED_CARD_TYPES.has(msg.cardType || '');
  return Boolean(normalizeVisibleChatText(String(msg.content || '')));
}

/**
 * 与主对话流列表一致：决定「是否算有一条消息」——用于欢迎态与滚顶；须与 sanitize 规则对齐（含 _placeholder）。
 * execution 由独立 dock 处理，不计入对话流条。
 */
export function messageAppearsInChatFeed(msg: ChatMessage): boolean {
  if (!RENDERABLE_ROLES.has(msg.role)) return false;
  if (msg.role === 'execution') return false;
  if (msg._placeholder) return false;
  if (msg.role === 'card') return PERSISTED_CARD_TYPES.has(msg.cardType || '');
  return hasRenderableContent(msg);
}

/**
 * 是否存在「应隐藏欢迎 hero」的对话事实。
 * status/governance 卡片在 ChatMessage 里主要绑定全局实时 props，历史里孤立一条常渲染成空壳，不应单独挡欢迎页。
 */
export function messageBlocksWelcomePanel(msg: ChatMessage): boolean {
  if (!messageAppearsInChatFeed(msg)) return false;
  if (msg.role === 'card') {
    const t = msg.cardType || '';
    if (t === 'status' || t === 'governance') return false;
  }
  return true;
}

function describeWelcomeBlocker(msg: ChatMessage, index: number): string {
  if (msg.role === 'card') return `${index}:card:${msg.cardType || 'unknown'}`;
  if (msg.role === 'assistant') return `${index}:assistant:${msg.intent || 'reply'}`;
  if (msg.role === 'user') return `${index}:user`;
  if (msg.role === 'error') return `${index}:error`;
  return `${index}:${msg.role}`;
}

export function deriveWelcomeDisplayState(params: {
  chatHistory: ChatMessage[];
  chatExpanded: boolean;
  chatLoading: boolean;
  currentSessionId?: string;
  hydrated: boolean;
  execActive?: boolean;
}) {
  const history = Array.isArray(params.chatHistory) ? params.chatHistory : [];
  const feedMessages = history.filter(messageAppearsInChatFeed);
  const blockerMessages = history.filter(messageBlocksWelcomePanel);
  const blockerLabels = blockerMessages.map(describeWelcomeBlocker);
  const hasWelcomeState = params.hydrated && blockerMessages.length === 0 && !params.chatLoading && !params.execActive;
  const showWelcomeDock = hasWelcomeState && !params.chatExpanded;
  const showWelcomeInline = hasWelcomeState && params.chatExpanded;
  const mode = !params.hydrated
    ? 'loading'
    : showWelcomeDock
      ? 'dock'
      : showWelcomeInline
        ? 'inline'
        : 'hidden';
  const reason = !params.hydrated
    ? 'hydrating'
    : params.chatLoading
      ? 'chat_loading'
      : params.execActive
        ? 'exec_active'
        : blockerLabels[0] || 'welcome_ready';

  return {
    mode,
    reason,
    hasWelcomeState,
    showWelcomeDock,
    showWelcomeInline,
    feedMessages,
    blockerMessages,
    blockerLabels,
    sessionBound: Boolean(String(params.currentSessionId || '').trim()),
  };
}

export function resolveConfigModel(config: GatewayLlmConfig): string {
  return String(config.resolved_model || config.declared_model || config.default_model || '').trim();
}

export function scoreCodingStrength(config: GatewayLlmConfig): number {
  if (typeof config.coding_rank === 'number') return config.coding_rank;
  const model = resolveConfigModel(config).toLowerCase();
  if (model.includes('gemini-2.5-pro')) return 1000;
  if (model.includes('gemini-2.5-flash')) return 950;
  if (model.includes('122b')) return 920;
  if (model.includes('coder')) return 900;
  return 600;
}

export function getCapabilityHint(config: GatewayLlmConfig): string {
  return String(config.coding_hint || '通用模型').trim();
}

export function toLlmPickerOption(config: GatewayLlmConfig): LlmPickerOption {
  const name = config.name || config.config_id;
  const resolvedModel = resolveConfigModel(config);
  return {
    config_id: config.config_id,
    name,
    provider_id: config.provider_id || '',
    default_model: resolvedModel || '自动识别',
    resolved_model: resolvedModel,
    displayLabel: resolvedModel ? `${name} · ${resolvedModel}` : name,
    capabilityHint: getCapabilityHint(config),
    rank: scoreCodingStrength(config),
    codingRuleId: config.coding_rule_id || 'frontend-fallback',
  };
}

export function resolveReplyModelLabel(source: Record<string, unknown>, fallback = ''): string {
  const direct = String(source.model_label || source.model || source.response_model || '').trim();
  if (direct) return direct;
  const config = String(source.model_config || '').trim();
  if (config) return config;
  return String(fallback || '').trim();
}

export function normalizeCheckKey(key: string): string {
  return String(key || '')
    .trim()
    .toLowerCase()
    .replace(/[\s-]+/g, '_');
}

export function sanitizeChatHistoryForStorage(history: ChatMessage[]): ChatMessage[] {
  return history
    .filter((msg) => {
      if (!RENDERABLE_ROLES.has(msg.role)) return false;
      if (msg.role === 'execution') return false;
      if (msg._placeholder) return false;
      if (msg.role === 'assistant' && msg.intent === '_stream_think') return false;
      if (msg.role === 'card' && !PERSISTED_CARD_TYPES.has(msg.cardType || '')) return false;
      if (!hasRenderableContent(msg)) return false;
      return true;
    })
    .slice(-100);
}

export function persistChatHistorySnapshot(history: ChatMessage[]): void {
  try {
    localStorage.setItem('king_chat_history', JSON.stringify(sanitizeChatHistoryForStorage(history)));
  } catch {
    /* ignore */
  }
}

export function renderSkillRadar(skillTree: { dimensions?: Record<string, { score?: number }> } | undefined): void {
  const canvas = document.getElementById('skillRadarChart') as HTMLCanvasElement | null;
  if (!canvas || !skillTree?.dimensions) return;
  const Chart = (window as unknown as { Chart?: new (ctx: CanvasRenderingContext2D, config: unknown) => { destroy: () => void } }).Chart;
  if (!Chart) return;
  if ((window as unknown as { _skillRadarChart?: { destroy: () => void } })._skillRadarChart) {
    (window as unknown as { _skillRadarChart: { destroy: () => void } })._skillRadarChart.destroy();
  }
  const dims = skillTree.dimensions;
  const labels = Object.keys(dims);
  const scores = labels.map((k) => dims[k].score || 0);
  const maxScore = 4.0;
  const ctx = canvas.getContext('2d');
  if (!ctx) return;
  (window as unknown as { _skillRadarChart: unknown })._skillRadarChart = new Chart(ctx, {
    type: 'radar',
    data: {
      labels,
      datasets: [
        {
          label: '技能树 v3.0',
          data: scores,
          fill: true,
          backgroundColor: 'rgba(99, 179, 237, 0.2)',
          borderColor: 'rgba(99, 179, 237, 0.8)',
          pointBackgroundColor: scores.map((s) => (s >= 3 ? '#48c78e' : s >= 2 ? '#ffdd57' : '#ff6384')),
          pointBorderColor: '#fff',
          pointRadius: 5,
          borderWidth: 2,
        },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: true,
      scales: {
        r: {
          beginAtZero: true,
          max: maxScore,
          ticks: { stepSize: 1, color: '#888', backdropColor: 'transparent' },
          grid: { color: 'rgba(255,255,255,0.08)' },
          angleLines: { color: 'rgba(255,255,255,0.08)' },
          pointLabels: { color: '#aaa', font: { size: 11 } },
        },
      },
      plugins: {
        legend: { display: false },
        tooltip: {
          callbacks: {
            label: (ctx: { label: string; raw: number }) => ctx.label + ': ' + ctx.raw.toFixed(1) + '/4.0',
          },
        },
      },
    },
  });
}
