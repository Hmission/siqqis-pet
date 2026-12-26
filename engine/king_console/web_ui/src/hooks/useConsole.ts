/**
 * 硅炁控制台 — 主逻辑 Hook
 */
import { useState, useCallback, useMemo, useEffect, useRef } from 'react';
import type {
  Status,
  Governance,
  InboxMessage,
  PendingInboxMessage,
  Task,
  Config,
  ConfigForm,
  ExecPanel,
  ChatMessage,
  ChainOverview,
  ChainAlert,
  GitBar,
  CostInfo,
  TodoSummary,
  AgentRouterRuntime,
  AgentRouterListItem,
  AgentRouterStatsRow,
  AgentRouterDisplayContract,
  IntentAction,
  DecisionOption,
  GatewayLlmConfig,
  LlmPickerOption,
  LlmProbeResult,
  ChatSessionSummary,
  ExecEntryContract,
  ExecContextPacket,
  ExecTimelineItem,
  ExecHostHealth,
} from '../types';
import {
  DIM_LABELS,
  CHECK_LABELS,
  MODULE_LABELS,
  SKILL_DIM_LABELS,
  AGENT_DISPLAY_LABELS,
  AGENT_DISPLAY_EMOJI,
  INTENT_LABELS,
  INTENT_ACTIONS_MAP,
  QUICK_ACTIONS,
  SLASH_COMMANDS,
  DANGER_KEYWORDS,
} from '../utils/constants';
import { renderMarkdown } from '../utils/markdown';
import {
  deriveWelcomeDisplayState,
  RENDERABLE_ROLES,
  hasRenderableContent,
  messageAppearsInChatFeed,
  messageBlocksWelcomePanel,
  toLlmPickerOption,
  resolveReplyModelLabel,
  normalizeCheckKey,
  sanitizeChatHistoryForStorage,
  persistChatHistorySnapshot,
  renderSkillRadar,
} from './useConsoleHelpers';

const REFRESH_INTERVAL = 10;
const EXEC_POLL_IDLE_INTERVAL_MS = 12000;
const EXEC_POLL_ACTIVE_INTERVAL_MS = 3000;
const EXEC_POLL_STREAM_INTERVAL_MS = 15000;
const CHAT_SYNC_DISCOVERY_INTERVAL_MS = 12000;
const CHAT_SYNC_ACTIVE_INTERVAL_MS = 6000;

function findLastIndexCompat<T>(items: T[], predicate: (item: T, index: number) => boolean) {
  for (let i = items.length - 1; i >= 0; i -= 1) {
    if (predicate(items[i], i)) return i;
  }
  return -1;
}

/**
 * think-stream 中 SSE 先 `response` 再 `done`，消息顺序可能错乱：
 * - 常见 A：assistant 在 thinking_tools 上方（先替换流式 think）
 * - 常见 B：无流式 think 时先 push 了 tools，再 push assistant，再 done 追加 confirm → tools / assistant / confirm
 * 统一收拢为：… → 03 thinking_tools → 04 thinking_confirm（若有）→ 最终 assistant。
 */
function reorderThinkingTimelineAssistant(next: ChatMessage[]) {
  const toolsIdx = findLastIndexCompat(next, (m) => m.role === 'card' && m.cardType === 'thinking_tools');
  if (toolsIdx < 0) return;

  const confirmIdx = findLastIndexCompat(
    next,
    (m, i) => m.role === 'card' && m.cardType === 'thinking_confirm' && i > toolsIdx
  );
  const anchorIdx = confirmIdx > toolsIdx ? confirmIdx : toolsIdx;

  const asstIdx = findLastIndexCompat(
    next,
    (m) => m.role === 'assistant' && (m as { intent?: string }).intent !== '_stream_think'
  );
  if (asstIdx < 0) return;

  if (asstIdx > anchorIdx && asstIdx === anchorIdx + 1) {
    return;
  }

  const [asst] = next.splice(asstIdx, 1);

  const t2 = findLastIndexCompat(next, (m) => m.role === 'card' && m.cardType === 'thinking_tools');
  const c2 = findLastIndexCompat(
    next,
    (m, i) => m.role === 'card' && m.cardType === 'thinking_confirm' && i > t2
  );
  const anchor2 = c2 > t2 ? c2 : t2;
  next.splice(anchor2 + 1, 0, asst);
}

declare global {
  interface Window {
    VoiceIO?: {
      startRecording: () => Promise<unknown>;
      stopRecording: () => Promise<Blob | null>;
      recognizeSpeech: (blob: Blob, enc?: string, rate?: number) => Promise<{ ok: boolean; text?: string }>;
      speakReply: (text: string, agentId?: string) => Promise<void>;
      isPlaying: () => boolean;
      stopPlayback: () => void;
    };
  }
}

const defaultGovernance: Governance = {
  score: 0,
  max_score: 100,
  checks: {},
  last_check_time: '-',
  mode: '-',
};

const defaultConfigForm: ConfigForm = {
  llm_api_key: '',
  llm_model: 'doubao-seed-1-8-251228',
  llm_endpoint: 'https://ark.cn-beijing.volces.com/api/v3/chat/completions',
  llm_params: {
    temperature: 0.7,
    max_tokens: 2048,
    top_p: 0.9,
    reasoning_effort: '',
    stream: false,
    enable_tool_calling: false,
  },
  evolution_interval_minutes: 30,
  auto_apply_level: 'L1',
};

function createDefaultExecPanel(): ExecPanel {
  return {
    active: false,
    collapsed: false,
    task_id: '',
    agent_id: '',
    agent_name: '',
    trace_id: '',
    activation_id: '',
    total_steps: 0,
    current_step: 0,
    steps: [],
    final_status: '',
    summary: '',
    awaiting_confirmation: false,
    liveLog: [],
    liveActive: false,
    fileChanges: [],
    diffStat: '',
    diff: '',
    newFiles: [],
    targetFiles: [],
    verification_mode: '',
    verification_scope: '',
    verification_status: '',
    returned_from: '',
    returned_at: '',
    return_status: '',
    duration_seconds: 0,
    cognitive_packet: {},
    hook_results: {},
    execution_host: '',
    headless_exit_code: null,
    headless_stdout: '',
    headless_stderr: '',
    fallback_from_headless: false,
    headless_error: '',
    conversation_id: '',
    headless_stream_tail: '',
    headless_stream_events: [],
    headless_output_format: '',
    headless_running: false,
    fallback_from_sdk: false,
    sdk_error: '',
    sdk_result_status: '',
    sdk_agent_id: '',
    sdk_events_tail: [],
    entry_contract: undefined,
    context_packet: undefined,
    execution_timeline: [],
    host_health: undefined,
  };
}

const CHAT_HISTORY_SOURCE = 'king_console';
const CHAT_SESSION_STORAGE_KEY = 'king_current_session_id';
const EXECUTION_HOST_STORAGE_KEY = 'king_execution_host';
const CURSOR_SDK_MODEL_STORAGE_KEY = 'king_cursor_sdk_model';
const DEFAULT_CURSOR_SDK_MODEL = 'gpt-5.5';
const THINK_STREAM_FIRST_EVENT_TIMEOUT_MS = 45000;
const CURSOR_SDK_MODEL_OPTIONS = [
  { id: 'gpt-5.5', label: 'GPT 5.5' },
  { id: 'claude-opus-4-7', label: 'Claude Opus 4.7' },
  { id: 'claude-sonnet-4-6', label: 'Claude Sonnet 4.6' },
  { id: 'gpt-5.4', label: 'GPT 5.4' },
  { id: 'gpt-5.3-codex', label: 'GPT 5.3 Codex' },
  { id: 'gemini-3.1-pro', label: 'Gemini 3.1 Pro' },
  { id: 'composer-2', label: 'Composer 2' },
  { id: 'default', label: 'Cursor Default' },
];

type ExecutionHostPreference = 'ide' | 'headless' | 'cursor-sdk-local';

function normalizeExecutionHostPreference(value: string | null | undefined): ExecutionHostPreference {
  const host = String(value || '').trim().toLowerCase();
  if (host === 'headless' || host === 'cursor-sdk-local') return host;
  return 'ide';
}

function loadExecutionHostPreference(): ExecutionHostPreference {
  const stored = normalizeExecutionHostPreference(localStorage.getItem(EXECUTION_HOST_STORAGE_KEY));
  if (stored !== 'ide') return stored;
  return localStorage.getItem('king_prefer_headless') === '1' ? 'headless' : 'ide';
}

function normalizeCursorSdkModel(value: string | null | undefined): string {
  const model = String(value || '').trim();
  return model || DEFAULT_CURSOR_SDK_MODEL;
}

type ServerChatRow = { role: string; content: string; agent_id?: string; ts?: string; id?: number };
type BootstrapPayload = {
  ok?: boolean;
  error?: unknown;
  load_trace?: unknown;
  status?: Status;
  governance?: Governance;
  config?: Config;
  pending_inbox?: { count?: number; messages?: PendingInboxMessage[] };
  memory_bus?: {
    data?: {
      dimensions?: { name: string; tokens: number; status: string }[];
      utilization?: number;
      timestamp?: string | null;
      latency_ms?: number | null;
    };
    dimensions?: { name: string; tokens: number; status: string }[];
    utilization?: number;
    timestamp?: string | null;
    latency_ms?: number | null;
  } | null;
  agent_router?: {
    status?: AgentRouterRuntime | null;
    runtime?: AgentRouterRuntime | null;
    list?: { agents?: AgentRouterListItem[] };
    stats?: { agents?: AgentRouterStatsRow[]; display_contract?: AgentRouterDisplayContract | null };
  };
  inbox?: InboxMessage[];
  tasks?: Task[];
};

function maxServerMessageId(messages: ServerChatRow[]): number {
  return messages.reduce((acc, m) => Math.max(acc, m.id || 0), 0);
}

function mapServerMessagesToChat(messages: ServerChatRow[]): ChatMessage[] {
  return messages
    .map((m) => ({
      role: m.role as ChatMessage['role'],
      content: m.content,
      agent_id: m.agent_id || '',
      time: m.ts ? new Date(m.ts).toLocaleTimeString('zh-CN') : '',
      _dbId: m.id || 0,
      _synced: true,
    }))
    .filter((msg) => RENDERABLE_ROLES.has(msg.role) && hasRenderableContent(msg));
}

function generateClientSessionId(): string {
  const ts = new Date();
  const pad = (n: number) => String(n).padStart(2, '0');
  const y = ts.getUTCFullYear();
  const mo = pad(ts.getUTCMonth() + 1);
  const da = pad(ts.getUTCDate());
  const h = pad(ts.getUTCHours());
  const mi = pad(ts.getUTCMinutes());
  const se = pad(ts.getUTCSeconds());
  let hex = '';
  try {
    hex =
      typeof crypto !== 'undefined' && crypto.randomUUID
        ? crypto.randomUUID().replace(/-/g, '').slice(0, 6)
        : Math.random().toString(16).slice(2, 8);
  } catch {
    hex = Math.random().toString(16).slice(2, 8);
  }
  return `chat_${y}${mo}${da}_${h}${mi}${se}_${hex}`;
}

/** agent_router gate/route/return JSON：优先展示可观测性 announcement，与 governance-core §GATE 一致 */
function toastMessageFromAgentRouterPayload(data: Record<string, unknown>): string {
  const ann = typeof data.announcement === 'string' ? data.announcement.trim() : '';
  if (ann) return ann;
  const disp = typeof data._display === 'string' ? data._display.trim() : '';
  if (disp) return disp;
  const msg = typeof data.message === 'string' ? String(data.message).trim() : '';
  if (msg) return msg;
  return '完成';
}

export function useConsole() {
  const [clock, setClock] = useState('');
  const [status, setStatus] = useState<Status>({});
  const [governance, setGovernance] = useState<Governance>(defaultGovernance);
  const [memoryBus, setMemoryBus] = useState<{
    dimensions?: { name: string; tokens: number; status: string }[];
    utilization?: number;
    timestamp?: string | null;
    latency_ms?: number | null;
  } | null>(null);
  const [inbox, setInbox] = useState<InboxMessage[]>([]);
  const [tasks, setTasks] = useState<Task[]>([]);
  const [config, setConfig] = useState<Config>({});
  const [configForm, setConfigForm] = useState<ConfigForm>(defaultConfigForm);
  /** 供 fetchAll 稳定 useCallback：避免因 llm_api_key 变化触发大 effect 清理并 abort 进行中的 bootstrap */
  const configFormLlmApiKeyRef = useRef(configForm.llm_api_key);
  const [newTaskType, setNewTaskType] = useState('read_status');
  const [actionMsg, setActionMsg] = useState('');
  const [actionOk, setActionOk] = useState(true);
  const [configMsg, setConfigMsg] = useState('');
  const [configOk, setConfigOk] = useState(true);
  /** 首屏 /api/console/bootstrap 是否已完成一次尝试；失败时 bootstrapError 非空 */
  const [bootstrapHydrated, setBootstrapHydrated] = useState(false);
  const [bootstrapError, setBootstrapError] = useState<string | null>(null);
  const [pendingInboxCount, setPendingInboxCount] = useState(0);
  const [pendingInboxMessages, setPendingInboxMessages] = useState<PendingInboxMessage[]>([]);
  const [chainOverview, setChainOverview] = useState<ChainOverview | null>(null);
  const [chainAlerts, setChainAlerts] = useState<ChainAlert[]>([]);
  const [showChainOverview, setShowChainOverview] = useState(false);
  const [testMsg, setTestMsg] = useState('');
  const [testOk, setTestOk] = useState(true);
  const [showInboxModal, setShowInboxModal] = useState(false);
  const [showSettingsModal, setShowSettingsModal] = useState(false);
  const [showGovDetailModal, setShowGovDetailModal] = useState(false);
  const [tbHover, setTbHover] = useState('');
  const [showQuickMenu, setShowQuickMenu] = useState(false);
  const [chatInput, setChatInput] = useState('');
  const [chatHistory, setChatHistory] = useState<ChatMessage[]>([]);
  const [chatHistoryHydrated, setChatHistoryHydrated] = useState(false);
  const [chatLoading, setChatLoading] = useState(false);
  const [showModelMenu, setShowModelMenu] = useState(false);
  const [llmPickerOptions, setLlmPickerOptions] = useState<LlmPickerOption[]>([]);
  const [selectedLlmConfigId, setSelectedLlmConfigId] = useState(() => localStorage.getItem('king_selected_llm_config_id') || '');
  const [llmProbeLoading, setLlmProbeLoading] = useState(false);
  const [llmProbeResult, setLlmProbeResult] = useState<LlmProbeResult | null>(null);
  const [currentSessionId, setCurrentSessionId] = useState(() => localStorage.getItem(CHAT_SESSION_STORAGE_KEY) || '');
  const [chatSessionsList, setChatSessionsList] = useState<ChatSessionSummary[]>([]);
  const [chatExpanded, setChatExpanded] = useState(() => localStorage.getItem('kc_chat_expanded') === '1');
  const [chatDragPos, setChatDragPos] = useState<{ x: number; y: number } | null>(null);
  const [mentionedAgents, setMentionedAgents] = useState<string[]>([]);
  const [showMentionMenu, setShowMentionMenu] = useState(false);
  const [showSlashMenu, setShowSlashMenu] = useState(false);
  const [slashFilter, setSlashFilter] = useState('');
  const [voiceRecording, setVoiceRecording] = useState(false);
  const [speakingIdx, setSpeakingIdx] = useState(-1);
  const [autoSpeak, setAutoSpeak] = useState(() => localStorage.getItem('king_auto_speak') === 'true');
  const [speakLevel, setSpeakLevel] = useState(() => localStorage.getItem('king_speak_level') || 'off');
  const [gitBar, setGitBar] = useState<GitBar | null>(null);
  const [costInfo, setCostInfo] = useState<CostInfo | null>(null);
  const [todoSummary, setTodoSummary] = useState<TodoSummary | null>(null);
  const [agentRouterStatus, setAgentRouterStatus] = useState<AgentRouterRuntime | null>(null);
  const [agentRouterRuntime, setAgentRouterRuntime] = useState<AgentRouterRuntime | null>(null);
  const [agentRouterList, setAgentRouterList] = useState<AgentRouterListItem[]>([]);
  const [agentRouterStats, setAgentRouterStats] = useState<AgentRouterStatsRow[]>([]);
  const [agentRouterDisplayContract, setAgentRouterDisplayContract] = useState<AgentRouterDisplayContract | null>(null);
  const [confirmDialog, setConfirmDialog] = useState<{ show: boolean; command: string; risk: string; onOk: (() => void) | null }>({
    show: false,
    command: '',
    risk: '',
    onOk: null,
  });

  const [execPanel, setExecPanel] = useState<ExecPanel>(() => createDefaultExecPanel());

  const [executionHostPreference, setExecutionHostPreference] = useState<ExecutionHostPreference>(loadExecutionHostPreference);
  const [cursorSdkModel, setCursorSdkModel] = useState(() =>
    normalizeCursorSdkModel(localStorage.getItem(CURSOR_SDK_MODEL_STORAGE_KEY))
  );
  const preferHeadlessExecution = executionHostPreference === 'headless';
  configFormLlmApiKeyRef.current = configForm.llm_api_key;
  const lastUserPromptForDispatchRef = useRef<string>('');

  const chatScreenRef = useRef<HTMLDivElement>(null);
  const chatHistoryHydratedRef = useRef(false);
  const lastSyncMsgIdRef = useRef(0);
  const syncTimerRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const chatSyncACRef = useRef<AbortController | null>(null);
  const chatSyncInFlightRef = useRef(false);
  const lastChatStateCheckAtRef = useRef(0);
  const currentSessionIdRef = useRef(currentSessionId);
  const govPlaceholderIdxRef = useRef(-1);
  const execPollTimerRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const execPollACRef = useRef<AbortController | null>(null);
  const execPollInFlightRef = useRef(false);
  const lastExecPollAtRef = useRef(0);
  const fetchAllACRef = useRef<AbortController | null>(null);
  const fetchAllInFlightRef = useRef(false);
  /** effect 清理 / StrictMode 重挂载时 abort，勿当作超时或刷 console */
  const allowBootstrapErrorOnAbortRef = useRef(true);
  const statusBarACRef = useRef<AbortController | null>(null);
  const statusBarInFlightRef = useRef(false);
  const execEventSourceRef = useRef<EventSource | null>(null);
  const liveEventSourceRef = useRef<EventSource | null>(null);
  const chainOverviewACRef = useRef<AbortController | null>(null);
  const chainOverviewTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const chainAlertSSERef = useRef<EventSource | null>(null);
  const nextMsgRecallableRef = useRef(false);
  const startChatSyncRef = useRef<() => void>(() => {});

  const daemonAlive = useMemo(() => {
    const s = status.daemon?.status;
    return s === 'running' || s === 'paused';
  }, [status.daemon?.status]);

  const mainAlive = useMemo(() => status.main_service?.status === 'running', [status.main_service?.status]);

  const prodAlive = useMemo(() => {
    const ps = status.production_service;
    if (!ps?.enabled) return null;
    return ps.status === 'running';
  }, [status.production_service?.enabled, status.production_service?.status]);

  const welcomeDisplayState = useMemo(
    () =>
      deriveWelcomeDisplayState({
        chatHistory,
        chatExpanded,
        chatLoading,
        currentSessionId,
        hydrated: chatHistoryHydrated,
        execActive: Boolean(execPanel.active || execPanel.final_status),
      }),
    [chatHistory, chatExpanded, chatLoading, currentSessionId, chatHistoryHydrated, execPanel.active, execPanel.final_status]
  );

  const scoreClass = useMemo(() => {
    const s = governance.score;
    if (s >= 80) return 'score-good';
    if (s >= 50) return 'score-warn';
    return 'score-bad';
  }, [governance.score]);

  const ringDash = useMemo(() => {
    const pct = Math.min(governance.score / (governance.max_score || 100), 1);
    const circ = 2 * Math.PI * 52;
    return `${circ * pct} ${circ}`;
  }, [governance.score, governance.max_score]);

  const miniRingDash = useMemo(() => {
    const pct = Math.min(governance.score / (governance.max_score || 100), 1);
    const circ = 2 * Math.PI * 34;
    return `${circ * pct} ${circ}`;
  }, [governance.score, governance.max_score]);

  const inboxPending = useMemo(() => inbox.filter((m) => m.status === 'pending').length, [inbox]);

  const filteredSlashCommands = useMemo(() => {
    if (!slashFilter) return SLASH_COMMANDS;
    const f = slashFilter.toLowerCase();
    return SLASH_COMMANDS.filter((c) => c.label.includes(f) || c.desc.includes(f));
  }, [slashFilter]);

  const mentionableAgents = useMemo(() => {
    return Object.keys(AGENT_DISPLAY_LABELS)
      .map((id) => ({
        id,
        name: AGENT_DISPLAY_LABELS[id],
        emoji: AGENT_DISPLAY_EMOJI[id] || '👤',
      }))
      .filter((a) => !mentionedAgents.includes(a.id));
  }, [mentionedAgents]);

  const currentLlmOption = useMemo(
    () => llmPickerOptions.find((item) => item.config_id === selectedLlmConfigId) || null,
    [llmPickerOptions, selectedLlmConfigId]
  );

  const currentLlmLabel = useMemo(
    () => currentLlmOption?.displayLabel || '自动模型路由',
    [currentLlmOption]
  );

  const loadLlmPickerConfigs = useCallback(async () => {
    try {
      const response = await fetch('/api/gateway/config/list');
      if (!response.ok) throw new Error('load llm configs failed');
      const data = await response.json();
      const allConfigs = Array.isArray(data.configs) ? (data.configs as GatewayLlmConfig[]) : [];
      const llmConfigs = allConfigs.filter((item) => item.service_type === 'llm');
      const activeConfigs = llmConfigs.filter((item) => item.is_active !== false && item.enabled !== false);
      const source = activeConfigs.length > 0 ? activeConfigs : llmConfigs;
      const options = source
        .map(toLlmPickerOption)
        .sort(
          (left, right) =>
            right.rank - left.rank ||
            left.resolved_model.localeCompare(right.resolved_model, 'zh-CN') ||
            left.name.localeCompare(right.name, 'zh-CN')
        );
      setLlmPickerOptions(options);
      setSelectedLlmConfigId((prev) => {
        if (prev && options.some((item) => item.config_id === prev)) return prev;
        return options.find((item) => item.resolved_model === 'gemini-2.5-pro')?.config_id || options[0]?.config_id || '';
      });
    } catch {
      setLlmPickerOptions([]);
    }
  }, []);

  const selectLlmConfig = useCallback((configId: string) => {
    setSelectedLlmConfigId(configId);
    setLlmProbeResult(null);
    setShowModelMenu(false);
  }, []);

  const probeCurrentModel = useCallback(async () => {
    if (!selectedLlmConfigId || llmProbeLoading) return;
    setLlmProbeLoading(true);
    setLlmProbeResult(null);
    try {
      const response = await fetch('/api/llm/probe', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ config_id: selectedLlmConfigId }),
      });
      const data = (await response.json()) as LlmProbeResult;
      setLlmProbeResult(data);
    } catch (error) {
      setLlmProbeResult({
        ok: false,
        status: 'failed',
        config_id: selectedLlmConfigId,
        error: error instanceof Error ? error.message : '模型探针请求失败',
      });
    } finally {
      setLlmProbeLoading(false);
    }
  }, [llmProbeLoading, selectedLlmConfigId]);

  const execProgress = useMemo(() => {
    if (!execPanel.total_steps) return 0;
    const done = execPanel.steps.filter((s) => s.status === 'done').length;
    return Math.round((done / execPanel.total_steps) * 100);
  }, [execPanel.total_steps, execPanel.steps]);

  const execProgressBar = useMemo(() => {
    const total = execPanel.total_steps || 5;
    const done = execPanel.steps.filter((s) => s.status === 'done').length;
    const running = execPanel.steps.filter((s) => s.status === 'running').length;
    let bar = '';
    for (let i = 0; i < total; i++) {
      if (i < done) bar += '■';
      else if (i < done + running) bar += '▶';
      else bar += '□';
    }
    return `[${bar}] ${done}/${total}`;
  }, [execPanel.total_steps, execPanel.steps]);

  const updateClock = useCallback(() => setClock(new Date().toLocaleTimeString('zh-CN')), []);

  const scrollChatToBottom = useCallback(() => {
    requestAnimationFrame(() => {
      const box = document.querySelector('.main-chat');
      if (box) box.scrollTop = box.scrollHeight;
    });
  }, []);

  /** 空白态欢迎页在视口上方：清空会话或新建会话后需把 .main-chat 与展开态内层 .chat-box 滚回顶部 */
  const scrollChatToTop = useCallback(() => {
    requestAnimationFrame(() => {
      const main = document.querySelector('.main-chat');
      if (main) main.scrollTop = 0;
      const screen = chatScreenRef.current;
      if (screen) {
        const inner = screen.querySelector('.chat-box');
        if (inner instanceof HTMLElement) inner.scrollTop = 0;
      }
    });
  }, []);

  const saveChatHistory = useCallback(() => {
    persistChatHistorySnapshot(chatHistory);
  }, [chatHistory]);

  const saveChatHistoryRef = useRef(saveChatHistory);
  saveChatHistoryRef.current = saveChatHistory;

  const resetExecPanelState = useCallback(() => {
    if (execEventSourceRef.current) {
      execEventSourceRef.current.close();
      execEventSourceRef.current = null;
    }
    if (liveEventSourceRef.current) {
      liveEventSourceRef.current.close();
      liveEventSourceRef.current = null;
    }
    setExecPanel(createDefaultExecPanel());
  }, []);

  useEffect(() => {
    if (!chatHistoryHydratedRef.current) return;
    saveChatHistory();
  }, [chatHistory, saveChatHistory]);

  /** 空白态欢迎页：对话流无可见条时滚回顶部（history 里可能有占位/已过滤项，length 非 0 也会误判） */
  useEffect(() => {
    if (!chatHistoryHydratedRef.current) return;
    if (welcomeDisplayState.hasWelcomeState || !chatHistory.some(messageAppearsInChatFeed)) {
      scrollChatToTop();
    }
  }, [chatHistory, scrollChatToTop, welcomeDisplayState.hasWelcomeState]);

  const bindCurrentSession = useCallback((sessionId: string) => {
    currentSessionIdRef.current = sessionId;
    setCurrentSessionId(sessionId);
    if (sessionId) {
      localStorage.setItem(CHAT_SESSION_STORAGE_KEY, sessionId);
    } else {
      localStorage.removeItem(CHAT_SESSION_STORAGE_KEY);
    }
  }, []);

  const refreshChatSessions = useCallback(async () => {
    try {
      const r = await fetch('/api/chat/sessions?limit=40');
      const d = await r.json();
      if (!d.ok || !Array.isArray(d.sessions)) return;
      const filtered = (d.sessions as ChatSessionSummary[]).filter(
        (s) => !s.source || s.source === CHAT_HISTORY_SOURCE
      );
      setChatSessionsList(filtered);
    } catch {
      /* ignore */
    }
  }, []);

  const switchToChatSession = useCallback(
    async (sid: string) => {
      const t = String(sid || '').trim();
      if (!t) return;
      if (t === currentSessionIdRef.current) return;
      if (chatSyncACRef.current) {
        chatSyncACRef.current.abort();
        chatSyncACRef.current = null;
      }
      chatSyncInFlightRef.current = false;
      resetExecPanelState();
      bindCurrentSession(t);
      lastSyncMsgIdRef.current = 0;
      try {
        const msgRes = await fetch(`/api/chat/history?session_id=${encodeURIComponent(t)}&limit=100`);
        const msgData = await msgRes.json();
        if (msgData.ok && Array.isArray(msgData.messages)) {
          const rows = msgData.messages as ServerChatRow[];
          const mapped = mapServerMessagesToChat(rows);
          setChatHistory(mapped);
          lastSyncMsgIdRef.current = maxServerMessageId(rows);
          if (mapped.length > 0) {
            scrollChatToBottom();
          } else {
            scrollChatToTop();
          }
        } else {
          setChatHistory([]);
          lastSyncMsgIdRef.current = 0;
          scrollChatToTop();
        }
      } catch {
        setChatHistory([]);
        lastSyncMsgIdRef.current = 0;
        scrollChatToTop();
      }
      void refreshChatSessions();
    },
    [bindCurrentSession, scrollChatToBottom, scrollChatToTop, refreshChatSessions, resetExecPanelState]
  );

  const createNewChatSession = useCallback(() => {
    if (chatSyncACRef.current) {
      chatSyncACRef.current.abort();
      chatSyncACRef.current = null;
    }
    chatSyncInFlightRef.current = false;
    resetExecPanelState();
    const sid = generateClientSessionId();
    bindCurrentSession(sid);
    lastSyncMsgIdRef.current = 0;
    setChatHistory([]);
    try {
      localStorage.removeItem('king_chat_history');
    } catch {
      /* ignore */
    }
    scrollChatToTop();
    void refreshChatSessions();
  }, [bindCurrentSession, scrollChatToTop, refreshChatSessions, resetExecPanelState]);

  /** bootstrap 不可用时仍尝试拉取待处理（8000 历史缺口已补路由，此作双保险） */
  const fetchPendingInboxFallback = useCallback(async (signal: AbortSignal) => {
    try {
      const pr = await fetch('/api/inbox/pending', { signal });
      if (!pr.ok) return;
      const pj = (await pr.json()) as { ok?: boolean; messages?: PendingInboxMessage[]; count?: number };
      const arr = Array.isArray(pj.messages) ? pj.messages : [];
      setPendingInboxCount(typeof pj.count === 'number' ? pj.count : arr.length);
      setPendingInboxMessages(arr);
    } catch {
      /* ignore */
    }
  }, []);

  const fetchAll = useCallback(async () => {
    // 去重：已有请求在跑则跳过本轮，不等旧 abort（避免旧 catch 误设 bootstrapError）
    if (fetchAllInFlightRef.current) return;
    const abortController = new AbortController();
    fetchAllACRef.current = abortController;
    fetchAllInFlightRef.current = true;
    // 120s 兜底超时，主要防止网络死亡时永不释放
    const timeoutId = window.setTimeout(() => abortController.abort(), 120000);
    try {
      const t0 = typeof performance !== 'undefined' ? performance.now() : 0;
      const bootstrapRes = await fetch('/api/console/bootstrap', { signal: abortController.signal });
      const t1 = typeof performance !== 'undefined' ? performance.now() : 0;
      if (!bootstrapRes.ok) {
        setBootstrapError(`HTTP ${bootstrapRes.status}`);
        await fetchPendingInboxFallback(abortController.signal);
        return;
      }
      let bootstrapData: BootstrapPayload;
      try {
        bootstrapData = (await bootstrapRes.json()) as BootstrapPayload;
      } catch {
        setBootstrapError('响应解析失败');
        await fetchPendingInboxFallback(abortController.signal);
        return;
      }
      if (bootstrapData.ok === false) {
        setBootstrapError(String(bootstrapData.error || 'bootstrap 拒绝'));
        await fetchPendingInboxFallback(abortController.signal);
        return;
      }
      setBootstrapError(null);
      const t2 = typeof performance !== 'undefined' ? performance.now() : 0;
      const nav =
        typeof performance !== 'undefined'
          ? (performance.getEntriesByType('navigation')[0] as PerformanceNavigationTiming | undefined)
          : undefined;
      const loadTrace = {
        at: new Date().toISOString(),
        route: '/api/console/bootstrap',
        http_status: bootstrapRes.status,
        client_ms: {
          network_ms: Math.round(t1 - t0),
          json_parse_ms: Math.round(t2 - t1),
          round_trip_ms: Math.round(t2 - t0),
        },
        server: bootstrapData.load_trace ?? null,
        navigation_timing:
          nav && typeof nav.fetchStart === 'number'
            ? {
                dom_content_loaded_ms: Math.round(nav.domContentLoadedEventEnd - nav.fetchStart),
                load_event_ms: Math.round(nav.loadEventEnd - nav.fetchStart),
              }
            : null,
      };
      try {
        (window as unknown as { __kingConsoleLastLoadTrace?: unknown }).__kingConsoleLastLoadTrace = loadTrace;
      } catch {
        /* ignore */
      }
      const debugLoad =
        typeof window !== 'undefined' &&
        (new URLSearchParams(window.location.search).get('debug_load') === '1' ||
          (() => {
            try {
              return localStorage.getItem('king_debug_load') === '1';
            } catch {
              return false;
            }
          })());
      if (debugLoad) {
        console.info('[KingConsole][load_trace]', loadTrace);
      }
      const sData: Status = bootstrapData.status || {};
      const gData: Governance = bootstrapData.governance || ({ score: 0, max_score: 100, checks: {}, last_check_time: '', mode: 'unknown' } as Governance);
      const cData: Config = bootstrapData.config || {};
      const pData = bootstrapData.pending_inbox || {};
      const mData = bootstrapData.memory_bus;
      const agentRouter = bootstrapData.agent_router || {};
      setStatus(sData);
      setGovernance(gData);
      requestAnimationFrame(() => renderSkillRadar(gData.skill_tree));
      setInbox(Array.isArray(bootstrapData.inbox) ? bootstrapData.inbox : []);
      setTasks(Array.isArray(bootstrapData.tasks) ? bootstrapData.tasks : []);
      setPendingInboxCount(pData.count || 0);
      setPendingInboxMessages(pData.messages || []);
      try {
        const mb = mData?.data ?? mData;
        setMemoryBus(
          mb && (mb.dimensions || mb.utilization != null)
            ? {
                dimensions: mb.dimensions || [],
                utilization: mb.utilization,
                timestamp: mb.timestamp ?? null,
                latency_ms: mb.latency_ms ?? null,
              }
            : null
        );
      } catch {
        setMemoryBus(null);
      }
      setConfig(cData);
      try {
        setAgentRouterStatus(agentRouter.status || null);
      } catch {
        setAgentRouterStatus(null);
      }
      try {
        setAgentRouterRuntime(agentRouter.runtime || null);
      } catch {
        setAgentRouterRuntime(null);
      }
      try {
        const arListData = agentRouter.list || {};
        setAgentRouterList(Array.isArray(arListData.agents) ? arListData.agents : []);
      } catch {
        setAgentRouterList([]);
      }
      try {
        const arStatsData = agentRouter.stats || {};
        setAgentRouterStats(Array.isArray(arStatsData.agents) ? arStatsData.agents : []);
        setAgentRouterDisplayContract(
          arStatsData.display_contract && typeof arStatsData.display_contract === 'object'
            ? (arStatsData.display_contract as AgentRouterDisplayContract)
            : null
        );
      } catch {
        setAgentRouterStats([]);
        setAgentRouterDisplayContract(null);
      }
      if (!configForm.llm_api_key) {
        setConfigForm((prev) => ({
          ...prev,
          llm_model: cData.llm_model || 'doubao-seed-1-8-251228',
          llm_endpoint: cData.llm_endpoint || 'https://ark.cn-beijing.volces.com/api/v3/chat/completions',
          llm_params: {
            ...prev.llm_params,
            temperature: (cData.llm_params?.temperature ?? 0.7) as number,
            max_tokens: (cData.llm_params?.max_tokens ?? 2048) as number,
            top_p: (cData.llm_params?.top_p ?? 0.9) as number,
            reasoning_effort: (cData.llm_params?.reasoning_effort ?? '') as string,
            stream: (cData.llm_params?.stream ?? false) as boolean,
            enable_tool_calling: (cData.llm_params?.enable_tool_calling ?? false) as boolean,
          },
          evolution_interval_minutes: cData.evolution_interval_minutes || 30,
          auto_apply_level: cData.auto_apply_level || 'L1',
        }));
      }
    } catch (e) {
      const err = e as Error & { name?: string };
      if (err?.name === 'AbortError') {
        // 如果 fetchAll 已被新一轮替换，旧 controller 的 abort 是预期清理，不设错误
        if (fetchAllACRef.current !== abortController) return;
        if (!allowBootstrapErrorOnAbortRef.current) {
          return;
        }
        setBootstrapError('聚合请求超时(120s)');
        return;
      }
      console.error('fetch error:', e);
      setBootstrapError(err?.message ? String(err.message) : '网络错误');
      try {
        await fetchPendingInboxFallback(abortController.signal);
      } catch {
        /* ignore */
      }
    } finally {
      setBootstrapHydrated(true);
      window.clearTimeout(timeoutId);
      if (fetchAllACRef.current === abortController) {
        fetchAllACRef.current = null;
      }
      fetchAllInFlightRef.current = false;
    }
  }, [fetchPendingInboxFallback]);

  useEffect(() => {
    if (showInboxModal) {
      void fetchAll();
    }
  }, [showInboxModal, fetchAll]);

  const doAction = useCallback(async (action: string) => {
    try {
      const res = await fetch('/api/action', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ action }),
      });
      const data = await res.json();
      setActionMsg(data.message || (data.ok ? '操作成功' : '操作失败'));
      setActionOk(data.ok !== false);
      setTimeout(() => setActionMsg(''), 3000);
      fetchAll();
      return data;
    } catch (e) {
      setActionMsg('请求失败');
      setActionOk(false);
      return { ok: false, message: '请求失败: ' + (e as Error).message };
    }
  }, [fetchAll]);

  const updateExecPanel = useCallback((data: Record<string, unknown>) => {
    setExecPanel((prev) => {
      const next: ExecPanel = {
        ...prev,
        active: !!data.active,
        task_id: (data.task_id as string) || '',
        agent_id: (data.agent_id as string) || '',
        agent_name: (data.agent_name as string) || '',
        trace_id: (data.trace_id as string) || prev.trace_id,
        activation_id: (data.activation_id as string) || prev.activation_id,
        total_steps: (data.total_steps as number) || 0,
        current_step: (data.current_step as number) || 0,
        steps: (data.steps as ExecPanel['steps']) || [],
        final_status: (data.final_status as string) || '',
        summary: (data.summary as string) || '',
        awaiting_confirmation:
          ((data.steps as ExecPanel['steps'])?.some((s) => s.status === 'awaiting_confirmation') as boolean) ||
          false,
      };
      if ('execution_host' in data && typeof data.execution_host === 'string')
        next.execution_host = data.execution_host;
      if ('headless_exit_code' in data)
        next.headless_exit_code =
          typeof data.headless_exit_code === 'number' || data.headless_exit_code === null
            ? (data.headless_exit_code as number | null)
            : null;
      if ('headless_stdout' in data && typeof data.headless_stdout === 'string') next.headless_stdout = data.headless_stdout;
      if ('headless_stderr' in data && typeof data.headless_stderr === 'string') next.headless_stderr = data.headless_stderr;
      if ('fallback_from_headless' in data && typeof data.fallback_from_headless === 'boolean')
        next.fallback_from_headless = data.fallback_from_headless;
      if ('headless_error' in data && typeof data.headless_error === 'string') next.headless_error = data.headless_error;
      if ('fallback_from_sdk' in data && typeof data.fallback_from_sdk === 'boolean')
        next.fallback_from_sdk = data.fallback_from_sdk;
      if ('sdk_error' in data && typeof data.sdk_error === 'string') next.sdk_error = data.sdk_error;
      if ('sdk_result_status' in data && typeof data.sdk_result_status === 'string')
        next.sdk_result_status = data.sdk_result_status;
      if ('sdk_agent_id' in data && typeof data.sdk_agent_id === 'string') next.sdk_agent_id = data.sdk_agent_id;
      if ('sdk_events_tail' in data && Array.isArray(data.sdk_events_tail))
        next.sdk_events_tail = data.sdk_events_tail as ExecPanel['sdk_events_tail'];
      if ('conversation_id' in data && typeof data.conversation_id === 'string')
        next.conversation_id = data.conversation_id;
      if ('headless_stream_tail' in data && typeof data.headless_stream_tail === 'string')
        next.headless_stream_tail = data.headless_stream_tail;
      if ('headless_stream_events' in data && Array.isArray(data.headless_stream_events))
        next.headless_stream_events = data.headless_stream_events as ExecPanel['headless_stream_events'];
      if ('headless_output_format' in data && typeof data.headless_output_format === 'string')
        next.headless_output_format = data.headless_output_format;
      if ('headless_running' in data && typeof data.headless_running === 'boolean')
        next.headless_running = data.headless_running;
      if ('entry_contract' in data && data.entry_contract && typeof data.entry_contract === 'object')
        next.entry_contract = data.entry_contract as ExecEntryContract;
      if ('context_packet' in data && data.context_packet && typeof data.context_packet === 'object')
        next.context_packet = data.context_packet as ExecContextPacket;
      if ('execution_timeline' in data && Array.isArray(data.execution_timeline))
        next.execution_timeline = data.execution_timeline as ExecTimelineItem[];
      if ('host_health' in data && data.host_health && typeof data.host_health === 'object')
        next.host_health = data.host_health as ExecHostHealth;
      return next;
    });
  }, []);

  const refreshAgentRouterGate = useCallback(async () => {
    try {
      const res = await fetch('/api/agent-router/gate');
      const data = await res.json();
      setAgentRouterRuntime(data);
      setActionMsg(toastMessageFromAgentRouterPayload(data as Record<string, unknown>));
      setActionOk(data.ok !== false);
      setTimeout(() => setActionMsg(''), 3000);
      await fetchAll();
      return data;
    } catch (e) {
      const message = '刷新 gate 失败: ' + (e as Error).message;
      setActionMsg(message);
      setActionOk(false);
      setTimeout(() => setActionMsg(''), 3000);
      return { ok: false, message };
    }
  }, [fetchAll]);

  const routeAgentViaWeb = useCallback(
    async (agentId: string) => {
      try {
        const res = await fetch('/api/agent-router/route', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            agent: agentId,
            source: 'web',
            host_id: 'host_8099',
          }),
        });
        const data = await res.json();
        setAgentRouterRuntime(data);
        setActionMsg(toastMessageFromAgentRouterPayload(data as Record<string, unknown>));
        setActionOk(data.ok !== false);
        setTimeout(() => setActionMsg(''), 3000);
        await fetchAll();
        return data;
      } catch (e) {
        const message = 'Web 路由失败: ' + (e as Error).message;
        setActionMsg(message);
        setActionOk(false);
        setTimeout(() => setActionMsg(''), 3000);
        return { ok: false, message };
      }
    },
    [fetchAll]
  );

  const returnAgentViaWeb = useCallback(
    async (statusValue = 'success') => {
      try {
        const res = await fetch('/api/agent-router/return', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            status: statusValue,
            source: 'web',
            host_id: 'host_8099',
          }),
        });
        const data = await res.json();
        setAgentRouterRuntime(data);
        setActionMsg(toastMessageFromAgentRouterPayload(data as Record<string, unknown>));
        setActionOk(data.ok !== false);
        setTimeout(() => setActionMsg(''), 3000);
        await fetchAll();
        return data;
      } catch (e) {
        const message = 'Web 回归失败: ' + (e as Error).message;
        setActionMsg(message);
        setActionOk(false);
        setTimeout(() => setActionMsg(''), 3000);
        return { ok: false, message };
      }
    },
    [fetchAll]
  );

  const cancelAgentViaWeb = useCallback(
    async () => {
      try {
        const res = await fetch('/api/agent-router/cancel', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({}),
        });
        const data = await res.json();
        setActionMsg(String(data._display || data.message || '已取消当前专工'));
        setActionOk(data.ok !== false);
        setTimeout(() => setActionMsg(''), 3000);
        await fetchAll();
        return data;
      } catch (e) {
        const message = 'Web 取消失败: ' + (e as Error).message;
        setActionMsg(message);
        setActionOk(false);
        setTimeout(() => setActionMsg(''), 3000);
        return { ok: false, message };
      }
    },
    [fetchAll]
  );

  const nextAgentViaWeb = useCallback(
    async () => {
      try {
        const res = await fetch('/api/agent-router/next', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({}),
        });
        const data = await res.json();
        setActionMsg(String(data._display || data.message || '已请求下一位专工'));
        setActionOk(data.ok !== false);
        setTimeout(() => setActionMsg(''), 3000);
        await fetchAll();
        return data;
      } catch (e) {
        const message = 'Web next 失败: ' + (e as Error).message;
        setActionMsg(message);
        setActionOk(false);
        setTimeout(() => setActionMsg(''), 3000);
        return { ok: false, message };
      }
    },
    [fetchAll]
  );

  const fetchExecutionResult = useCallback(async (routing?: { trace_id?: string; activation_id?: string }) => {
    try {
      const traceId = String(routing?.trace_id || execPanel.trace_id || '').trim();
      const activationId = String(routing?.activation_id || execPanel.activation_id || '').trim();
      const params = new URLSearchParams();
      if (traceId) params.set('trace_id', traceId);
      if (activationId) params.set('activation_id', activationId);
      const url = params.toString() ? `/api/execution/result?${params.toString()}` : '/api/execution/result';
      const r = await fetch(url);
      const data = await r.json();
      if (data.ok === false) return;
      setExecPanel((prev) => ({
        ...prev,
        trace_id: typeof data.trace_id === 'string' ? data.trace_id : prev.trace_id,
        activation_id: typeof data.activation_id === 'string' ? data.activation_id : prev.activation_id,
        diffStat: typeof data.diff_stat === 'string' ? data.diff_stat : prev.diffStat,
        diff: typeof data.diff === 'string' ? data.diff : prev.diff,
        newFiles: Array.isArray(data.new_files) ? (data.new_files as string[]) : prev.newFiles,
        targetFiles: Array.isArray(data.target_files) ? (data.target_files as string[]) : prev.targetFiles,
        verification_mode: typeof data.verification_mode === 'string' ? data.verification_mode : prev.verification_mode,
        verification_scope: typeof data.verification_scope === 'string' ? data.verification_scope : prev.verification_scope,
        verification_status: typeof data.verification_status === 'string' ? data.verification_status : prev.verification_status,
        returned_from: typeof data.returned_from === 'string' ? data.returned_from : prev.returned_from,
        returned_at: typeof data.returned_at === 'string' ? data.returned_at : prev.returned_at,
        return_status: typeof data.return_status === 'string' ? data.return_status : prev.return_status,
        duration_seconds: typeof data.duration_seconds === 'number' ? data.duration_seconds : prev.duration_seconds,
        cognitive_packet:
          data.cognitive_packet && typeof data.cognitive_packet === 'object'
            ? (data.cognitive_packet as Record<string, unknown>)
            : prev.cognitive_packet,
        hook_results:
          data.hook_results && typeof data.hook_results === 'object'
            ? (data.hook_results as Record<string, unknown>)
            : prev.hook_results,
        entry_contract:
          data.entry_contract && typeof data.entry_contract === 'object'
            ? (data.entry_contract as ExecEntryContract)
            : prev.entry_contract,
        context_packet:
          data.context_packet && typeof data.context_packet === 'object'
            ? (data.context_packet as ExecContextPacket)
            : prev.context_packet,
        execution_timeline:
          Array.isArray(data.execution_timeline)
            ? (data.execution_timeline as ExecTimelineItem[])
            : prev.execution_timeline,
        host_health:
          data.host_health && typeof data.host_health === 'object'
            ? (data.host_health as ExecHostHealth)
            : prev.host_health,
      }));
    } catch {
      /* ignore */
    }
  }, [execPanel.trace_id, execPanel.activation_id]);

  const startExecSSE = useCallback(() => {
    if (execEventSourceRef.current) {
      execEventSourceRef.current.close();
      execEventSourceRef.current = null;
    }
    const es = new EventSource('/api/execution/stream');
    execEventSourceRef.current = es;
    es.onmessage = (e) => {
      try {
        updateExecPanel(JSON.parse(e.data));
      } catch {
        /* ignore */
      }
    };
    es.onerror = () => {
      if (execEventSourceRef.current) {
        execEventSourceRef.current.close();
        execEventSourceRef.current = null;
      }
      setTimeout(startExecSSE, 3000);
    };
  }, [updateExecPanel]);

  const pollExecution = useCallback(async () => {
    const now = Date.now();
    const hasExecStream = Boolean(execEventSourceRef.current);
    const needsFastPoll = execPanel.active || execPanel.awaiting_confirmation || (!!execPanel.task_id && !execPanel.final_status);
    const minInterval = hasExecStream
      ? EXEC_POLL_STREAM_INTERVAL_MS
      : needsFastPoll
        ? EXEC_POLL_ACTIVE_INTERVAL_MS
        : EXEC_POLL_IDLE_INTERVAL_MS;
    if (now - lastExecPollAtRef.current < minInterval) return;
    lastExecPollAtRef.current = now;
    if (execPollInFlightRef.current) return;
    const abortController = new AbortController();
    execPollACRef.current = abortController;
    execPollInFlightRef.current = true;
    const timeoutId = window.setTimeout(() => abortController.abort(), 5000);
    try {
      const r = await fetch('/api/execution/status', { signal: abortController.signal });
      const data = await r.json();
      if (data.ok !== false) {
        updateExecPanel(data);
        if (data.active && !execEventSourceRef.current) startExecSSE();
        if (!data.active && data.final_status && execEventSourceRef.current) {
          execEventSourceRef.current.close();
          execEventSourceRef.current = null;
        }
        if (data.task_id || data.active || data.final_status) fetchExecutionResult();
      }
    } catch {
      /* ignore */
    } finally {
      window.clearTimeout(timeoutId);
      if (execPollACRef.current === abortController) {
        execPollACRef.current = null;
      }
      execPollInFlightRef.current = false;
    }
  }, [
    execPanel.active,
    execPanel.awaiting_confirmation,
    execPanel.task_id,
    execPanel.final_status,
    updateExecPanel,
    startExecSSE,
    fetchExecutionResult,
  ]);

  const startLiveLog = useCallback(() => {
    if (liveEventSourceRef.current) {
      liveEventSourceRef.current.close();
      liveEventSourceRef.current = null;
    }
    setExecPanel((prev) => ({ ...prev, liveLog: [], fileChanges: [], liveActive: true }));
    const es = new EventSource('/api/execution/live');
    liveEventSourceRef.current = es;
    es.onmessage = (e) => {
      try {
        const data = JSON.parse(e.data);
        if (data.type === 'intent') {
          const ts = data.ts || new Date().toLocaleTimeString('zh-CN', { hour12: false });
          setExecPanel((prev) => {
            const log = [...prev.liveLog, { type: 'intent' as const, ts, step: data.step, intent: data.intent || data.raw || '', file: data.file || '' }];
            if (log.length > 200) log.shift();
            return { ...prev, liveLog: log };
          });
        } else if (data.type === 'file_change') {
          const files = data.files || [];
          setExecPanel((prev) => {
            const ts = new Date().toLocaleTimeString('zh-CN', { hour12: false });
            const log = [...prev.liveLog];
            for (const f of files) {
              log.push({ type: 'change' as const, ts, file: f.file, stat: f.stat });
            }
            if (log.length > 200) log.splice(0, log.length - 200);
            return { ...prev, fileChanges: files, liveLog: log };
          });
        }
      } catch (err) {
        console.warn('live parse error', err);
      }
    };
    es.onerror = () => {
      setExecPanel((prev) => ({ ...prev, liveActive: false }));
      if (liveEventSourceRef.current) {
        liveEventSourceRef.current.close();
        liveEventSourceRef.current = null;
      }
    };
  }, []);

  const stopLiveLog = useCallback(() => {
    setExecPanel((prev) => ({ ...prev, liveActive: false }));
    if (liveEventSourceRef.current) {
      liveEventSourceRef.current.close();
      liveEventSourceRef.current = null;
    }
  }, []);

  const toggleExecPanel = useCallback(() => {
    setExecPanel((prev) => ({ ...prev, collapsed: !prev.collapsed }));
  }, []);

  const truncateStep = useCallback((desc: string | undefined) => {
    if (!desc) return '';
    const clean = desc
      .replace(/【执行日志要求】[\s\S]*/g, '')
      .replace(/\s*---[\s.…]*$/g, '')
      .replace(/\.{2,}$/g, '')
      .trim();
    return clean.length > 80 ? clean.slice(0, 77) + '…' : clean;
  }, []);

  const cleanDiff = useCallback((diff: string | undefined) => {
    if (!diff) return '';
    return diff
      .replace(/\n---\n【执行日志要求】[\s\S]*/g, '')
      .replace(/【执行日志要求】[\s\S]*/g, '')
      .replace(/\s*---\s*$/, '')
      .trim();
  }, []);

  const formatStepTime = useCallback((iso: string | undefined) => {
    if (!iso) return '';
    try {
      const d = new Date(iso);
      return d.toLocaleTimeString('zh-CN', { hour12: false, hour: '2-digit', minute: '2-digit', second: '2-digit' });
    } catch {
      return '';
    }
  }, []);

  const confirmExecution = useCallback(async () => {
    if (!execPanel.task_id) return;
    try {
      await fetch('/api/execution/confirm', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ task_id: execPanel.task_id }),
      });
    } catch (e) {
      console.error('confirm failed', e);
    }
  }, [execPanel.task_id]);

  const rejectExecution = useCallback(async () => {
    if (!execPanel.task_id) return;
    try {
      await fetch('/api/execution/reject', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ task_id: execPanel.task_id }),
      });
    } catch (e) {
      console.error('reject failed', e);
    }
  }, [execPanel.task_id]);

  const takeoverExecution = useCallback(async () => {
    try {
      const step = execPanel.steps.find((s) => s.status === 'running') || execPanel.steps[execPanel.steps.length - 1];
      const filepath = step?.desc?.match(/文件[:：]\s*(\S+)/)?.[1] || '';
      await fetch('/api/execution/takeover', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ filepath }),
      });
    } catch {
      /* ignore */
    }
  }, [execPanel.steps]);

  const redispatchLastAsIde = useCallback(async () => {
    const prompt = lastUserPromptForDispatchRef.current.trim();
    if (!prompt) return;
    try {
      await fetch('/api/execution/dispatch', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          action: 'agent_execute',
          prompt,
          scope: [],
          execution_host: 'ide',
          headless_fallback_ide: false,
        }),
      });
    } catch (e) {
      console.error('redispatch ide failed', e);
    }
  }, []);

  const togglePreferHeadless = useCallback(() => {
    setExecutionHostPreference((p) => {
      const n: ExecutionHostPreference = p === 'headless' ? 'ide' : 'headless';
      localStorage.setItem(EXECUTION_HOST_STORAGE_KEY, n);
      localStorage.setItem('king_prefer_headless', n === 'headless' ? '1' : '0');
      return n;
    });
  }, []);

  const selectExecutionHostPreference = useCallback((host: string) => {
    const n = normalizeExecutionHostPreference(host);
    setExecutionHostPreference(n);
    localStorage.setItem(EXECUTION_HOST_STORAGE_KEY, n);
    localStorage.setItem('king_prefer_headless', n === 'headless' ? '1' : '0');
  }, []);

  const selectCursorSdkModel = useCallback((model: string) => {
    const n = normalizeCursorSdkModel(model);
    setCursorSdkModel(n);
    localStorage.setItem(CURSOR_SDK_MODEL_STORAGE_KEY, n);
  }, []);

  const toggleChatExpand = useCallback(() => {
    setChatExpanded((exp) => {
      const next = !exp;
      localStorage.setItem('kc_chat_expanded', next ? '1' : '0');
      if (!next) setChatDragPos(null);
      return next;
    });
  }, []);

  const startChatDrag = useCallback((e: React.MouseEvent) => {
    if (!chatExpanded || !chatScreenRef.current) return;
    const el = chatScreenRef.current;
    const rect = el.getBoundingClientRect();
    const sx = e.clientX - rect.left;
    const sy = e.clientY - rect.top;
    const onMove = (ev: MouseEvent) => {
      setChatDragPos({ x: ev.clientX - sx, y: ev.clientY - sy });
    };
    const onUp = () => {
      document.removeEventListener('mousemove', onMove);
      document.removeEventListener('mouseup', onUp);
    };
    document.addEventListener('mousemove', onMove);
    document.addEventListener('mouseup', onUp);
  }, [chatExpanded]);

  const addMention = useCallback((agentId: string) => {
    setMentionedAgents((prev) => (prev.includes(agentId) ? prev : [...prev, agentId]));
    setShowMentionMenu(false);
    setChatInput((val) => val.replace(/@[^@\s]*$/, ''));
  }, []);

  const removeMention = useCallback((agentId: string) => {
    setMentionedAgents((prev) => prev.filter((id) => id !== agentId));
  }, []);

  const getIntentActions = useCallback((intent: string) => (INTENT_ACTIONS_MAP[intent] || []) as IntentAction[], []);

  const extractDecisionOptions = useCallback((content: string | undefined): DecisionOption[] => {
    if (!content) return [];
    const triggerPatterns = [
      /请.*?定夺/,
      /请.*?选择/,
      /请.*?决定/,
      /请.*?批准/,
      /以下.*?选项/,
      /可选方案/,
      /供.*?参考/,
    ];
    if (!triggerPatterns.some((p) => p.test(content))) return [];
    const options: DecisionOption[] = [];
    const lines = content.split('\n');
    let capturing = false;
    let afterTriggerText = '';
    for (const line of lines) {
      const trimmed = line.trim();
      if (triggerPatterns.some((p) => p.test(trimmed))) {
        capturing = true;
        const afterMatch = trimmed.replace(/.*?(请.*?定夺|请.*?选择|请.*?决定|请.*?批准|以下.*?选项|可选方案|供.*?参考)/, '').trim();
        if (afterMatch) afterTriggerText += afterMatch + ' ';
        continue;
      }
      if (!capturing) continue;
      const m = trimmed.match(/^(?:\d+[.、)）]\s*|[-*]\s+)(.+)/);
      if (m) {
        const label = m[1].replace(/\*\*/g, '').trim();
        if (label.length > 1 && label.length < 100) options.push({ id: `opt_${options.length}`, label });
      } else if (trimmed === '' && options.length > 0) break;
      else if (options.length > 0 && !trimmed.match(/^(?:\d|[-*])/)) break;
      else if (trimmed) afterTriggerText += trimmed + ' ';
    }
    if (options.length > 0) return options;
    if (/是否|要不要|需不需要|可否|能否/.test(afterTriggerText)) {
      const actionMatch = afterTriggerText.match(/是否[按让]?(?:权属下)?(.{2,20}?)[，,。？?]/);
      const actionLabel = actionMatch ? actionMatch[1].trim() : '执行';
      return [
        { id: 'opt_yes', label: `同意，${actionLabel}` },
        { id: 'opt_no', label: '暂缓，先不动' },
      ];
    }
    return [];
  }, []);

  const checkClass = useCallback((check: { passed: boolean; severity?: string }) => {
    if (check.passed) return 'check-pass';
    if (check.severity === 'block') return 'check-block';
    return 'check-warn';
  }, []);

  const shortTime = useCallback((ts: string | undefined) => {
    if (!ts || ts === '-') return '-';
    try {
      const d = new Date(ts);
      return d.toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit', second: '2-digit' });
    } catch {
      return ts;
    }
  }, []);

  const formatTime = useCallback((ts: string | undefined) => {
    if (!ts || ts === '-') return '-';
    try {
      const d = new Date(ts);
      return d.toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit', second: '2-digit' });
    } catch {
      return ts;
    }
  }, []);

  const dimLabel = (dim: string) => DIM_LABELS[dim] || dim;
  const checkLabel = (key: string) => CHECK_LABELS[normalizeCheckKey(key)] || key;
  const moduleLabel = (name: string) => MODULE_LABELS[name] || name;
  const skillDimLabel = (dim: string) => SKILL_DIM_LABELS[dim] || dim;
  const intentLabel = (id: string) => (id in INTENT_LABELS ? INTENT_LABELS[id] : id || '');
  const agentDisplayLabel = (agentId: string) => {
    if (!agentId || !AGENT_DISPLAY_LABELS[agentId]) return '🤖 助手';
    return (AGENT_DISPLAY_EMOJI[agentId] || '👤') + ' ' + AGENT_DISPLAY_LABELS[agentId];
  };
  const routeAgentLabel = (msg: { agent_name?: string; agent_id?: string; agent_self?: string }) => {
    const name = msg.agent_name || AGENT_DISPLAY_LABELS[msg.agent_id || ''] || msg.agent_id || '未知';
    const emoji = AGENT_DISPLAY_EMOJI[msg.agent_id || ''] || '🎭';
    const selfName = String(msg.agent_self || '').trim();
    return selfName ? `${emoji} ${name}（${selfName}）在岗` : `${emoji} ${name}在岗`;
  };

  const autoResize = useCallback((e: React.FormEvent<HTMLTextAreaElement>) => {
    const el = e.target as HTMLTextAreaElement;
    el.style.height = 'auto';
    el.style.height = Math.min(el.scrollHeight, 220) + 'px';
  }, []);

  const onChatInput = useCallback(
    (e: React.FormEvent<HTMLTextAreaElement>) => {
      autoResize(e);
      const val = (e.target as HTMLTextAreaElement).value;
      const cursor = (e.target as HTMLTextAreaElement).selectionStart || 0;
      const before = val.substring(0, cursor);
      if (val.startsWith('/')) {
        setShowSlashMenu(true);
        setSlashFilter(val);
        setShowMentionMenu(false);
      } else {
        setShowSlashMenu(false);
      }
      const atMatch = before.match(/@([^@\s]*)$/);
      if (atMatch) setShowMentionMenu(true);
      else if (!val.includes('@')) setShowMentionMenu(false);
    },
    [autoResize]
  );

  const applySlashCommand = useCallback(
    (cmd: { id: string; fill?: string }) => {
      setShowSlashMenu(false);
      if (cmd.id === 'clear') {
        setChatHistory([]);
        saveChatHistoryRef.current();
        setChatInput('');
        return;
      }
      if (cmd.fill) setChatInput(cmd.fill);
    },
    []
  );

  const insertCard = useCallback(
    (cardType: string) => {
      setChatHistory((prev) => [
        ...prev,
        { role: 'card', cardType, content: '', timestamp: new Date().toISOString() },
      ]);
      saveChatHistoryRef.current();
      scrollChatToBottom();
    },
    [scrollChatToBottom]
  );

  const doActionWithFeedback = useCallback(
    async (action: string, label: string) => {
      const placeholderIdx = chatHistory.length;
      if (action === 'trigger_governance') {
        setChatHistory((prev) => [
          ...prev,
          {
            role: 'card',
            cardType: 'execution',
            execution: { tool: '治理检查', status: 'running', script: 'governance_health_check.py' },
            _placeholder: true,
          },
        ]);
      } else {
        setChatHistory((prev) => [...prev, { role: 'assistant', content: `⏳ 正在执行：${label}...`, intent: '' }]);
      }
      saveChatHistoryRef.current();
      scrollChatToBottom();
      const data = await doAction(action);
      setChatHistory((prev) => {
        const next = [...prev];
        if (action === 'trigger_governance' && next[placeholderIdx]?._placeholder) {
          next[placeholderIdx] = {
            role: 'card',
            cardType: 'execution',
            execution: {
              tool: 'governance_health_check',
              status: data.ok !== false ? 'success' : 'failed',
              script: 'scripts/governance/governance_health_check.py',
              score: data.score,
              passed: data.passed,
              total: data.total,
            },
          };
        } else {
          const last = next[next.length - 1];
          if (last && last.content?.startsWith('⏳')) {
            last.content = data.ok !== false ? `✅ ${label}：${data.message || '操作成功'}` : `❌ ${label}：${data.message || '操作失败'}`;
          }
        }
        return next;
      });
      saveChatHistoryRef.current();
      scrollChatToBottom();
    },
    [chatHistory.length, doAction, scrollChatToBottom]
  );

  const executeAction = useCallback(
    async (act: IntentAction) => {
      if (act.type === 'api') {
        await doActionWithFeedback(act.action!, act.label);
      } else if (act.type === 'ask') {
        askLlmRef.current(act.question!);
      } else if (act.type === 'submit_task') {
        try {
          const res = await fetch('/api/tasks', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ task_type: act.task_type }),
          });
          const data = await res.json();
          setChatHistory((prev) => [
            ...prev,
            {
              role: 'assistant',
              content: data.ok ? `✅ 任务已提交：${act.task_type}` : `❌ 提交失败：${data.message || '未知错误'}`,
              intent: '',
            },
          ]);
          saveChatHistoryRef.current();
          fetchAll();
        } catch (e) {
          setChatHistory((prev) => [...prev, { role: 'error', content: '任务提交失败: ' + (e as Error).message }]);
        }
      } else if (act.type === 'refresh') {
        fetchAll();
        setChatHistory((prev) => [...prev, { role: 'assistant', content: '✅ 数据已刷新', intent: '' }]);
        saveChatHistoryRef.current();
      }
      scrollChatToBottom();
    },
    [doActionWithFeedback, fetchAll, scrollChatToBottom]
  );

  const quickAsk = useCallback((question: string) => askLlmRef.current(question), []);
  const quickReplyOption = useCallback((optionLabel: string) => askLlmRef.current(optionLabel), []);

  const submitTask = useCallback(async () => {
    try {
      const res = await fetch('/api/tasks', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ task_type: newTaskType }),
      });
      const data = await res.json();
      if (data.ok) fetchAll();
    } catch {
      /* ignore */
    }
  }, [newTaskType, fetchAll]);

  const ackInboxMsg = useCallback(async (msgId: string) => {
    try {
      await fetch('/api/inbox/ack', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ id: msgId }),
      });
      fetchAll();
    } catch (e) {
      console.error('ack failed:', e);
    }
  }, [fetchAll]);

  const ackAllPending = useCallback(async () => {
    const ids = pendingInboxMessages.map((m) => m.id);
    if (!ids.length) return;
    try {
      await fetch('/api/inbox/ack-batch', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ ids, reason: 'batch_ack_from_console' }),
      });
      fetchAll();
    } catch (e) {
      console.error('batch ack failed:', e);
    }
  }, [pendingInboxMessages, fetchAll]);

  const sendTestMessage = useCallback(async () => {
    try {
      const res = await fetch('/api/inbox/test', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          title: '链路测试 — ' + new Date().toLocaleTimeString('zh-CN'),
          body: '从大王控制台发送的链路测试消息。请在 Cursor 中对硅炁说「读收件箱」验证链路。',
        }),
      });
      const data = await res.json();
      setTestMsg(data.message || '已发送');
      setTestOk(data.ok !== false);
      setTimeout(() => setTestMsg(''), 4000);
      fetchAll();
    } catch (e) {
      setTestMsg('发送失败: ' + (e as Error).message);
      setTestOk(false);
      setTimeout(() => setTestMsg(''), 4000);
    }
  }, [fetchAll]);

  const saveConfig = useCallback(async () => {
    try {
      const res = await fetch('/api/config', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(configForm),
      });
      const data = await res.json();
      setConfigMsg(data.message || '已保存');
      setConfigOk(data.ok !== false);
      setTimeout(() => setConfigMsg(''), 3000);
      if (data.ok) fetchAll();
    } catch {
      setConfigMsg('保存失败');
      setConfigOk(false);
    }
  }, [configForm, fetchAll]);

  const confirmThinking = useCallback(() => askLlmRef.current('确认执行'), []);
  const continueThinking = useCallback(() => askLlmRef.current('继续'), []);
  const rejectThinking = useCallback(() => {
    setChatHistory((prev) => [...prev, { role: 'assistant', content: '已取消，方案不执行。' }]);
    saveChatHistoryRef.current();
  }, []);

  const clearChat = useCallback(() => {
    if (chatSyncACRef.current) {
      chatSyncACRef.current.abort();
      chatSyncACRef.current = null;
    }
    chatSyncInFlightRef.current = false;
    setShowModelMenu(false);
    setShowMentionMenu(false);
    setShowSlashMenu(false);
    setShowQuickMenu(false);
    setShowChainOverview(false);
    resetExecPanelState();
    setChatHistory([]);
    bindCurrentSession('');
    lastSyncMsgIdRef.current = 0;
    localStorage.removeItem('king_chat_history');
    scrollChatToTop();
  }, [bindCurrentSession, scrollChatToTop, resetExecPanelState]);

  const toggleCardDetailOpen = useCallback((index: number) => {
    setChatHistory((prev) => {
      const next = [...prev];
      if (next[index]?.role === 'card') {
        next[index] = { ...next[index], _detailOpen: !(next[index] as { _detailOpen?: boolean })._detailOpen };
      }
      return next;
    });
  }, []);

  const toggleCardToolsOpen = useCallback((index: number) => {
    setChatHistory((prev) => {
      const next = [...prev];
      if (next[index]?.role === 'card') {
        next[index] = { ...next[index], _open: !(next[index] as { _open?: boolean })._open };
      }
      return next;
    });
  }, []);

  const recallMessage = useCallback((index: number) => {
    setChatHistory((prev) => {
      if (index < 0 || index >= prev.length) return prev;
      const msg = prev[index];
      if (msg.role !== 'user') return prev;
      let removeCount = 1;
      if (index + 1 < prev.length && prev[index + 1].role === 'assistant') removeCount = 2;
      const next = [...prev];
      next.splice(index, removeCount);
      try {
        localStorage.setItem('king_chat_history', JSON.stringify(next));
      } catch {
        /* ignore */
      }
      return next;
    });
  }, []);

  const speakMessage = useCallback((text: string, idx: number, agentId?: string) => {
    try {
      const VoiceIO = (window as unknown as { VoiceIO?: { isPlaying: () => boolean; stopPlayback: () => void; speakReply: (t: string, a?: string) => Promise<void> } }).VoiceIO;
      if (typeof VoiceIO === 'undefined') return;
      if (VoiceIO.isPlaying()) {
        VoiceIO.stopPlayback();
        setSpeakingIdx(-1);
        return;
      }
      setSpeakingIdx(idx);
      VoiceIO.speakReply(text, agentId || 'nv-yao').finally(() => setSpeakingIdx(-1));
    } catch {
      setSpeakingIdx(-1);
    }
  }, []);

  const autoSpeakLast = useCallback(() => {
    if (!autoSpeak) return;
    const VoiceIO = (window as unknown as { VoiceIO?: { speakReply: (t: string, a?: string) => Promise<void> } }).VoiceIO;
    if (typeof VoiceIO === 'undefined') return;
    const msgs = chatHistory;
    for (let i = msgs.length - 1; i >= 0; i--) {
      if (msgs[i].role === 'assistant') {
        speakMessage(msgs[i].content || '', i, msgs[i].agent_id);
        break;
      }
    }
  }, [autoSpeak, chatHistory, speakMessage]);

  const toggleVoice = useCallback(async () => {
    const VoiceIO = (window as unknown as { VoiceIO?: { startRecording: () => Promise<unknown>; stopRecording: () => Promise<Blob | null>; recognizeSpeech: (b: Blob, enc?: string, rate?: number) => Promise<{ ok: boolean; text?: string }> } }).VoiceIO;
    if (typeof VoiceIO === 'undefined') return;
    if (voiceRecording) {
      setVoiceRecording(false);
      const blob = await VoiceIO.stopRecording();
      if (blob && blob.size > 0) {
        try {
          const result = await VoiceIO.recognizeSpeech(blob, 'ogg_opus', 16000);
          if (result.ok && result.text) {
            setChatInput((prev) => (prev ? prev + ' ' : '') + result.text);
          }
        } catch (e) {
          console.warn('[Voice] ASR:', (e as Error).message);
        }
      }
    } else {
      try {
        await VoiceIO.startRecording();
        setVoiceRecording(true);
      } catch (e) {
        console.warn('[Voice] Mic:', (e as Error).message);
      }
    }
  }, [voiceRecording]);

  const fetchChainOverview = useCallback(async () => {
    if (chainOverviewACRef.current) chainOverviewACRef.current.abort();
    chainOverviewACRef.current = new AbortController();
    try {
      const r = await fetch('/api/chain/overview', { signal: chainOverviewACRef.current.signal });
      const d = await r.json();
      if (d && (d.m_chains || d.health)) setChainOverview(d);
    } catch {
      /* ignore */
    } finally {
      chainOverviewACRef.current = null;
    }
  }, []);

  const debouncedChainOverview = useCallback(() => {
    if (chainOverviewTimerRef.current) clearTimeout(chainOverviewTimerRef.current);
    chainOverviewTimerRef.current = setTimeout(() => {
      chainOverviewTimerRef.current = null;
      fetchChainOverview();
    }, 2000);
  }, [fetchChainOverview]);

  const connectChainAlertSSE = useCallback(() => {
    if (chainAlertSSERef.current) chainAlertSSERef.current.close();
    const es = new EventSource('/api/chain/alerts-stream');
    chainAlertSSERef.current = es;
    es.onmessage = (e) => {
      try {
        const alert = JSON.parse(e.data);
        setChainAlerts((prev) => {
          const next = [alert, ...prev];
          if (next.length > 50) next.length = 50;
          return next;
        });
        debouncedChainOverview();
      } catch {
        /* ignore */
      }
    };
    es.onerror = () => {
      if (chainAlertSSERef.current) {
        chainAlertSSERef.current.close();
        chainAlertSSERef.current = null;
      }
      setTimeout(connectChainAlertSSE, 5000);
    };
  }, [debouncedChainOverview]);

  const fetchStatusBarBundle = useCallback(async () => {
    if (statusBarInFlightRef.current) return;
    const abortController = new AbortController();
    statusBarACRef.current = abortController;
    statusBarInFlightRef.current = true;
    const timeoutId = window.setTimeout(() => abortController.abort(), 5000);
    try {
      const r = await fetch('/api/console/status-bar', { signal: abortController.signal });
      const d = await r.json();
      if (d.ok) {
        if (d.git_bar?.ok) setGitBar(d.git_bar);
        if (d.cost_info?.ok) setCostInfo(d.cost_info);
        if (d.todo_list?.ok) setTodoSummary(d.todo_list.counts || null);
      }
    } catch {
      /* ignore */
    } finally {
      window.clearTimeout(timeoutId);
      if (statusBarACRef.current === abortController) {
        statusBarACRef.current = null;
      }
      statusBarInFlightRef.current = false;
    }
  }, []);

  const loadChatHistory = useCallback(async () => {
    const persistedSessionId = currentSessionIdRef.current || localStorage.getItem(CHAT_SESSION_STORAGE_KEY) || '';
    try {
      if (persistedSessionId) {
        const res = await fetch(
          `/api/chat/sync-state?source=${encodeURIComponent(CHAT_HISTORY_SOURCE)}&session_id=${encodeURIComponent(persistedSessionId)}`
        );
        if (!res.ok) throw new Error('api fail');
        const data = await res.json();
        if (data.ok && data.has_session && data.session_id) {
          const sid = data.session_id;
          bindCurrentSession(sid);
          const msgRes = await fetch(`/api/chat/history?session_id=${encodeURIComponent(sid)}&limit=50`);
          const msgData = await msgRes.json();
          if (msgData.ok && msgData.messages?.length > 0) {
            const rows = msgData.messages as ServerChatRow[];
            const msgs = mapServerMessagesToChat(rows);
            setChatHistory(msgs);
            chatHistoryHydratedRef.current = true;
            setChatHistoryHydrated(true);
            lastSyncMsgIdRef.current = maxServerMessageId(rows);
            startChatSyncRef.current();
            requestAnimationFrame(() => {
              if (msgs.some(messageBlocksWelcomePanel)) scrollChatToBottom();
              else scrollChatToTop();
            });
            return;
          }
        } else {
          bindCurrentSession('');
        }
      }
    } catch {
      /* ignore */
    }
    resetExecPanelState();
    let diskHasVisibleFeed = false;
    try {
      const raw = localStorage.getItem('king_chat_history');
      if (raw) {
        const arr = JSON.parse(raw);
        if (Array.isArray(arr)) {
          const sanitized = sanitizeChatHistoryForStorage(arr as ChatMessage[]);
          setChatHistory(sanitized);
          diskHasVisibleFeed = sanitized.some(messageBlocksWelcomePanel);
        }
      }
    } catch {
      /* ignore */
    }
    chatHistoryHydratedRef.current = true;
    setChatHistoryHydrated(true);
    startChatSyncRef.current();
    requestAnimationFrame(() => {
      if (diskHasVisibleFeed) scrollChatToBottom();
      else scrollChatToTop();
    });
  }, [bindCurrentSession, scrollChatToBottom, scrollChatToTop, resetExecPanelState]);

  const startChatSync = useCallback(() => {
    if (syncTimerRef.current) return;
    syncTimerRef.current = setInterval(async () => {
      const now = Date.now();
      const hasKnownSession = Boolean(currentSessionIdRef.current);
      const minInterval = hasKnownSession ? CHAT_SYNC_ACTIVE_INTERVAL_MS : CHAT_SYNC_DISCOVERY_INTERVAL_MS;
      if (now - lastChatStateCheckAtRef.current < minInterval) return;
      lastChatStateCheckAtRef.current = now;
      if (chatSyncInFlightRef.current) return;
      if (chatSyncACRef.current) chatSyncACRef.current.abort();
      const abortController = new AbortController();
      chatSyncACRef.current = abortController;
      chatSyncInFlightRef.current = true;
      const timeoutId = window.setTimeout(() => abortController.abort(), 8000);
      try {
        const fetchOptions = { signal: abortController.signal };
        const sid = currentSessionIdRef.current;
        if (!sid) return;
        const stateRes = await fetch(
          `/api/chat/sync-state?source=${encodeURIComponent(CHAT_HISTORY_SOURCE)}&session_id=${encodeURIComponent(sid)}`,
          fetchOptions
        );
        const stateData = await stateRes.json();
        if (!stateData.ok || !stateData.has_session || !stateData.session_id) return;
        if (stateData.session_id !== sid || sid !== currentSessionIdRef.current) return;
        if ((stateData.latest_message_id || 0) <= lastSyncMsgIdRef.current) return;
        const r = await fetch(
          `/api/chat/poll?session_id=${encodeURIComponent(sid)}&after_id=${lastSyncMsgIdRef.current}`,
          fetchOptions
        );
        const d = await r.json();
        if (d.ok && d.messages?.length) {
          setChatHistory((prev) => {
            const next = [...prev];
            for (const m of d.messages) {
              const isDuplicate = next.some((h) => h._dbId === m.id);
              const normalized = {
                role: m.role as ChatMessage['role'],
                content: m.content,
                agent_id: m.agent_id || '',
                time: m.ts ? new Date(m.ts).toLocaleTimeString('zh-CN') : '',
                _dbId: m.id,
                _synced: true,
              };
              if (!isDuplicate && RENDERABLE_ROLES.has(normalized.role) && hasRenderableContent(normalized)) {
                next.push(normalized);
              }
              lastSyncMsgIdRef.current = Math.max(lastSyncMsgIdRef.current, m.id || 0);
            }
            return next;
          });
          scrollChatToBottom();
        }
      } catch {
        /* ignore */
      } finally {
        window.clearTimeout(timeoutId);
        if (chatSyncACRef.current === abortController) {
          chatSyncACRef.current = null;
        }
        chatSyncInFlightRef.current = false;
      }
    }, 3000);
  }, [scrollChatToBottom]);
  startChatSyncRef.current = startChatSync;

  const consumeThinkStream = useCallback(
    async (reqBody: Record<string, unknown>) => {
      const abortController = new AbortController();
      let firstEventSeen = false;
      const firstEventTimer = window.setTimeout(
        () => abortController.abort('think_stream_first_event_timeout'),
        THINK_STREAM_FIRST_EVENT_TIMEOUT_MS
      );
      const res = await fetch('/api/llm/think-stream', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(reqBody),
        signal: abortController.signal,
      });
      if (!res.ok || !res.body) throw new Error('Stream not available');
      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buf = '';
      const _tools: { tool: string }[] = [];
      let _toolsIdx = -1;
      let _thinkIdx = -1;
      let _evtCount = 0;
      let _phase = 'recon';
      let _agentId = '';
      let _agentName = '';
      let _agentSelf = '';
      let _modelConfig = '';
      let _routingCardShown = false;
      const _scroll = () => scrollChatToBottom();
      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buf += decoder.decode(value, { stream: true });
        const blocks = buf.split('\n\n');
        buf = blocks.pop() || '';
        for (const block of blocks) {
          const line = block.split('\n').find((l) => l.startsWith('data: '));
          if (!line) continue;
          const raw = line.slice(6).trim();
          if (raw === '[DONE]') {
            if (_evtCount === 0) {
              window.clearTimeout(firstEventTimer);
              throw new Error('Empty stream');
            }
            saveChatHistoryRef.current();
            return;
          }
          let ev: Record<string, unknown>;
          try {
            ev = JSON.parse(raw);
          } catch {
            continue;
          }
          if (typeof ev.session_id === 'string' && ev.session_id) bindCurrentSession(ev.session_id);
          _evtCount++;
          if (!firstEventSeen) {
            firstEventSeen = true;
            window.clearTimeout(firstEventTimer);
          }
          if (ev.type === 'governance' && ev.event === 'gate') {
            setChatHistory((prev) => [
              ...prev,
              {
                role: 'card',
                cardType: 'thinking_gate',
                phase: 'gate',
                score: typeof ev.score === 'number' ? (ev.score as number) : Number(ev.score || 0),
                gate: (ev.gate as string) || 'unknown',
                detail: `已完成程序化门禁，当前治理分 ${ev.score || '?'}。`,
                _detailOpen: false,
              },
            ]);
          } else if (ev.type === 'governance' && ev.event === 'route') {
            const govAgentId = typeof ev.agent_id === 'string' ? (ev.agent_id as string) : _agentId;
            const govAgentName = typeof ev.agent_name === 'string' ? (ev.agent_name as string) : _agentName;
            const govAgentSelf = typeof ev.agent_self === 'string' ? (ev.agent_self as string) : _agentSelf;
            if (govAgentId) {
              setChatHistory((prev) => {
                const next = [...prev];
                const last = next[next.length - 1];
                const duplicatedRouteCard =
                  last?.role === 'card' &&
                  last.cardType === 'thinking_routing' &&
                  last.agent_id === govAgentId &&
                  last.phase === _phase;
                if (!duplicatedRouteCard) {
                  next.push({
                    role: 'card',
                    cardType: 'thinking_routing',
                    agent_id: govAgentId,
                    agent_name: govAgentName,
                    agent_self: govAgentSelf,
                    task_type: '',
                    model_config: _modelConfig,
                    phase: _phase,
                    _detailOpen: false,
                  });
                }
                return next;
              });
              _routingCardShown = true;
            }
          } else if (ev.type === 'routing') {
            _phase = (ev.phase as string) || 'recon';
            _agentId = (ev.agent_id as string) || '';
            _agentName = (ev.agent_name as string) || '';
            _agentSelf = (ev.agent_self as string) || '';
            _modelConfig = (ev.model_config as string) || '';
            if (!_routingCardShown) {
              setChatHistory((prev) => [
                ...prev,
                {
                  role: 'card',
                  cardType: 'thinking_routing',
                  agent_id: _agentId,
                  agent_name: _agentName,
                  agent_self: _agentSelf,
                  task_type: (ev.task_type as string) || '',
                  model_config: _modelConfig,
                  phase: _phase,
                  _detailOpen: false,
                },
              ]);
              _routingCardShown = true;
            }
          } else if (ev.type === 'thinking') {
            setChatHistory((prev) => {
              const next = [...prev];
              const thinkAgentId = typeof ev.agent_id === 'string' && ev.agent_id ? (ev.agent_id as string) : _agentId;
              const thinkAgentName = typeof ev.agent_name === 'string' && ev.agent_name ? (ev.agent_name as string) : _agentName;
              const thinkAgentSelf = typeof ev.agent_self === 'string' && ev.agent_self ? (ev.agent_self as string) : _agentSelf;
              if (_thinkIdx >= 0 && next[_thinkIdx]?.intent === '_stream_think') {
                next[_thinkIdx] = {
                  ...next[_thinkIdx],
                  content: ((ev.kind === 'reasoning' && (ev.duration_ms as number) > 0)
                    ? `💭 深度思考 · ${Math.round((ev.duration_ms as number) / 1000)}s\n`
                    : '') + ((ev.message as string) || '思考中...'),
                  agent_id: thinkAgentId,
                  agent_name: thinkAgentName,
                  agent_self: thinkAgentSelf,
                };
              } else {
                _thinkIdx = next.length;
                next.push({
                  role: 'assistant',
                  content: ((ev.kind === 'reasoning' && (ev.duration_ms as number) > 0)
                    ? `💭 深度思考 · ${Math.round((ev.duration_ms as number) / 1000)}s\n`
                    : '') + ((ev.message as string) || '思考中...'),
                  intent: '_stream_think',
                  agent_id: thinkAgentId,
                  agent_name: thinkAgentName,
                  agent_self: thinkAgentSelf,
                });
              }
              return next;
            });
          } else if (ev.type === 'tool_call') {
            _tools.push({ tool: ev.tool as string });
            // W27：动作卡按序追加（与深度思考卡交替——“思考→行动”配对视）
            const _actionArgs = (() => { try { return JSON.stringify(ev.args || {}).slice(0, 120); } catch { return ''; } })();
            setChatHistory((prev) => [...prev, {
              role: 'card', cardType: 'thinking_action', phase: _phase,
              content: String(ev.tool || 'tool'), args: _actionArgs,
            }]);
            setChatHistory((prev) => {
              const next = [...prev];
              if (_toolsIdx >= 0 && next[_toolsIdx]) {
                next[_toolsIdx] = { ...next[_toolsIdx], tools: [..._tools] };
              } else {
                _toolsIdx = next.length;
                next.push({
                  role: 'card',
                  cardType: 'thinking_tools',
                  phase: _phase,
                  tools: [..._tools],
                  duration_ms: 0,
                  iterations: 0,
                  _open: false,
                });
              }
              return next;
            });
          } else if (ev.type === 'response') {
            setChatHistory((prev) => {
              const next = [...prev];
              const intent = typeof ev.intent === 'string' && ev.intent ? ev.intent : 'thinking_loop';
              const agentId = typeof ev.agent_id === 'string' && ev.agent_id ? (ev.agent_id as string) : _agentId;
              const agentName = typeof ev.agent_name === 'string' && ev.agent_name ? (ev.agent_name as string) : _agentName;
              const agentSelf = typeof ev.agent_self === 'string' && ev.agent_self ? (ev.agent_self as string) : _agentSelf;
              const modelConfig =
                typeof ev.model_config === 'string' && ev.model_config ? (ev.model_config as string) : _modelConfig;
              const modelLabel = resolveReplyModelLabel(ev, modelConfig);
              const assistantMessage: ChatMessage = {
                role: 'assistant',
                content: (ev.content as string) || '',
                intent,
                agent_id: agentId,
                agent_name: agentName,
                agent_self: agentSelf,
                model_config: modelConfig,
                model_label: modelLabel,
              };
              if (_thinkIdx >= 0 && next[_thinkIdx]?.intent === '_stream_think') {
                next[_thinkIdx] = assistantMessage;
              } else {
                next.push(assistantMessage);
              }
              persistChatHistorySnapshot(next);
              return next;
            });
          } else if (ev.type === 'done') {
            setChatHistory((prev) => {
              const next = [...prev];
              if (ev.intent === 'governance_action' && ev.execution) {
                const execCard = {
                  role: 'card' as const,
                  cardType: 'execution' as const,
                  execution: ev.execution as Record<string, unknown>,
                };
                const idx = govPlaceholderIdxRef.current;
                if (idx >= 0 && next[idx]?._placeholder) {
                  next[idx] = execCard;
                } else {
                  next.push(execCard);
                }
                persistChatHistorySnapshot(next);
                return next;
              }
              if (_toolsIdx >= 0 && next[_toolsIdx]) {
                next[_toolsIdx] = {
                  ...next[_toolsIdx],
                  duration_ms: (ev.duration_ms as number) || 0,
                  iterations: (ev.iterations as number) || (ev.tool_calls as number) || 0,
                  artifacts: (ev.artifacts as string[]) || [],
                };
              }
              if (ev.needs_continue) {
                next.push({ role: 'card', cardType: 'thinking_continue', phase: (ev.phase as string) || 'recon' });
              }
              if (ev.phase === 'recon' && ev.needs_confirmation) {
                next.push({ role: 'card', cardType: 'thinking_confirm', phase: 'recon' });
              }
              if (ev.phase === 'exec') {
                const routing = (ev.routing as Record<string, unknown>) || {};
                const traceId = typeof routing.trace_id === 'string' ? routing.trace_id : '';
                const activationId = typeof routing.activation_id === 'string' ? routing.activation_id : '';
                setExecPanel((prev) => ({
                  ...prev,
                  trace_id: traceId || prev.trace_id,
                  activation_id: activationId || prev.activation_id,
                  agent_id: typeof routing.agent_id === 'string' ? routing.agent_id : prev.agent_id,
                  agent_name: typeof routing.agent_name === 'string' ? routing.agent_name : prev.agent_name,
                }));
                next.push({
                  role: 'card',
                  cardType: 'thinking_done',
                  phase: 'exec',
                  tool_calls: (ev.tool_calls as number) || 0,
                  duration_ms: (ev.duration_ms as number) || 0,
                  usage: (ev.usage as Record<string, unknown>) || {},
                });
                next.push({ role: 'execution' });
                fetchExecutionResult({ trace_id: traceId, activation_id: activationId });
              } else {
                reorderThinkingTimelineAssistant(next);
              }
              persistChatHistorySnapshot(next);
              return next;
            });
          } else if (ev.type === 'error') {
            throw new Error((ev.error as string) || 'AI思考错误');
          }
          _scroll();
        }
      }
      window.clearTimeout(firstEventTimer);
      if (_evtCount === 0) throw new Error('Empty stream');
      saveChatHistoryRef.current();
    },
    [scrollChatToBottom, fetchExecutionResult]
  );

  const askLlm = useCallback(
    async (questionOverride?: string) => {
      const q =
        questionOverride != null && String(questionOverride).trim() !== ''
          ? String(questionOverride).trim()
          : chatInput.trim();
      if (!q || chatLoading) return;
      const isRecallable = nextMsgRecallableRef.current;
      nextMsgRecallableRef.current = false;
      setChatHistory((prev) => {
        const next = [...prev, { role: 'user' as const, content: q, recallable: isRecallable }];
        persistChatHistorySnapshot(next);
        return next;
      });
      setChatInput('');
      scrollChatToBottom();
      setChatLoading(true);
      const _govKws = ['治理', '711', '成熟度', 'governance', '健康检查'];
      const _isGovLikely = _govKws.some((kw) => q.includes(kw));
      govPlaceholderIdxRef.current = -1;
      if (_isGovLikely) {
        setChatHistory((prev) => {
          govPlaceholderIdxRef.current = prev.length;
          return [
            ...prev,
            {
              role: 'card',
              cardType: 'execution',
              execution: { tool: '治理检查', status: 'running', script: '识别中...' },
              _placeholder: true,
            },
          ];
        });
        saveChatHistoryRef.current();
        scrollChatToBottom();
      }
      const history = [...chatHistory, { role: 'user' as const, content: q }]
        .filter((m) => m.role === 'user' || m.role === 'assistant')
        .map((m) => ({ role: m.role, content: m.content }));
      lastUserPromptForDispatchRef.current = q;
      const reqBody: Record<string, unknown> = { question: q, history, session_id: currentSessionId };
      if (selectedLlmConfigId) reqBody.config_id = selectedLlmConfigId;
      if (executionHostPreference !== 'ide') {
        reqBody.execution_host = executionHostPreference;
        const sid = String(currentSessionId || '').trim();
        if (sid) reqBody.conversation_id = sid;
        if (executionHostPreference === 'cursor-sdk-local') {
          reqBody.headless_options = {
            model: normalizeCursorSdkModel(cursorSdkModel),
          };
        }
      }
      const curMentioned = [...mentionedAgents];
      if (curMentioned.length > 0) reqBody.mentioned_agents = curMentioned;
      setMentionedAgents([]);
      let _streamOk = false;
      try {
        await consumeThinkStream(reqBody);
        _streamOk = true;
      } catch (_se) {
        console.warn('[askLlm] 流式降级:', (_se as Error).message);
      }
      if (!_streamOk) {
        try {
          const res = await fetch('/api/llm/ask', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(reqBody),
          });
          const data = await res.json();
          if (data.session_id) bindCurrentSession(data.session_id);
          if (data.ok) {
            if (data.mode === 'group' && Array.isArray(data.answers)) {
              for (const ans of data.answers) {
                setChatHistory((prev) => [
                  ...prev,
                  {
                    role: 'assistant',
                    content: ans.answer,
                    intent: data.intent || '',
                    agent_id: ans.agent_id || '',
                  },
                ]);
              }
            } else {
              const respondedAgentId = data.responded_agent_id || '';
              const respondedAgentName = data.responded_agent_name || '';
              const designatedAgentId = data.designated_agent_id || '';
              const designatedAgentName = data.designated_agent_name || '';
              const agentSource = data.responded_agent_source || (respondedAgentId ? 'router_bound' : '');
              const routeBound = typeof data.route_bound === 'boolean'
                ? data.route_bound
                : Boolean(respondedAgentId);
              if (data.intent === 'governance_analysis' && data.gov_data) {
                setChatHistory((prev) => [
                  ...prev,
                  { role: 'card', cardType: 'gov_data', gov_data: data.gov_data },
                ]);
              }
              setChatHistory((prev) => [
                ...prev,
                {
                  role: 'assistant',
                  content: data.answer,
                  intent: data.intent || '',
                  agent_id: respondedAgentId,
                  agent_name: respondedAgentName || designatedAgentName || '',
                  agent_source: agentSource,
                  route_bound: routeBound,
                  designated_agent_id: designatedAgentId,
                  designated_agent_name: designatedAgentName,
                  model_config: selectedLlmConfigId || '',
                  model_label: resolveReplyModelLabel(data, currentLlmOption?.resolved_model || ''),
                },
              ]);
              if (data.intent === 'system_status') {
                setChatHistory((prev) => [...prev, { role: 'card', cardType: 'status' }]);
              }
              if (data.intent === 'governance_action' && data.execution) {
                const execCard = { role: 'card' as const, cardType: 'execution' as const, execution: data.execution };
                const idx = govPlaceholderIdxRef.current;
                setChatHistory((prev) => {
                  const next = [...prev];
                  if (idx >= 0 && next[idx]?._placeholder) {
                    next[idx] = execCard;
                  } else {
                    next.push(execCard);
                  }
                  return next;
                });
              }
              if (data.intent === 'thinking_loop') {
                const gateEvent = Array.isArray(data.thinking_events)
                  ? data.thinking_events.find((e: { type?: string; event?: string }) => e.type === 'governance' && e.event === 'gate')
                  : null;
                if (gateEvent) {
                  setChatHistory((prev) => [
                    ...prev,
                    {
                      role: 'card',
                      cardType: 'thinking_gate',
                      phase: 'gate',
                      score: typeof gateEvent.score === 'number' ? gateEvent.score : Number(gateEvent.score || 0),
                      gate: gateEvent.gate || 'unknown',
                      detail: `已完成程序化门禁，当前治理分 ${gateEvent.score || '?'}。`,
                      _detailOpen: false,
                    },
                  ]);
                }
                const routing = data.routing || {};
                if (routing.agent_id || routing.model_config) {
                  setChatHistory((prev) => [
                    ...prev,
                    {
                      role: 'card',
                      cardType: 'thinking_routing',
                      agent_id: routing.agent_id || '',
                      agent_name: routing.agent_name || '',
                      agent_self: routing.agent_self || '',
                      task_type: routing.task_type || '',
                      model_config: routing.model_config || '',
                      phase: data.phase || 'recon',
                      _detailOpen: false,
                    },
                  ]);
                }
                if (data.thinking_events?.length > 0) {
                  const toolEvents = data.thinking_events.filter((e: { type: string }) => e.type === 'tool_call');
                  if (toolEvents.length > 0) {
                    setChatHistory((prev) => [
                      ...prev,
                      {
                        role: 'card',
                        cardType: 'thinking_tools',
                      phase: data.phase || 'recon',
                        tools: toolEvents,
                        duration_ms: data.duration_ms || 0,
                        iterations: data.iterations || 0,
                        _open: false,
                      },
                    ]);
                  }
                }
                if (data.needs_confirmation) {
                  setChatHistory((prev) => [...prev, { role: 'card', cardType: 'thinking_confirm', phase: 'recon' }]);
                }
                if (data.phase === 'exec') {
                  const routing = (data.routing as Record<string, unknown>) || {};
                  const traceId = typeof routing.trace_id === 'string' ? routing.trace_id : '';
                  const activationId = typeof routing.activation_id === 'string' ? routing.activation_id : '';
                  setExecPanel((prev) => ({
                    ...prev,
                    trace_id: traceId || prev.trace_id,
                    activation_id: activationId || prev.activation_id,
                    agent_id: typeof routing.agent_id === 'string' ? routing.agent_id : prev.agent_id,
                    agent_name: typeof routing.agent_name === 'string' ? routing.agent_name : prev.agent_name,
                  }));
                  setChatHistory((prev) => [
                    ...prev,
                    {
                      role: 'card',
                      cardType: 'thinking_done',
                      phase: 'exec',
                      tool_calls: data.tool_calls || 0,
                      duration_ms: data.duration_ms || 0,
                    },
                  ]);
                  fetchExecutionResult({ trace_id: traceId, activation_id: activationId });
                }
              }
              if (data.intent === 'code_change' || data.intent === 'pipeline_task') {
                const cr = data.cursor_result || {};
                const crRec = cr as Record<string, unknown>;
                const showExecDock =
                  cr.mode === 'forwarded_auto' ||
                  cr.mode === 'forwarded_manual' ||
                  cr.mode === 'headless' ||
                  cr.mode === 'cursor_sdk_local' ||
                  cr.mode === 'awaiting_confirmation' ||
                  !!cr.fallback_from_headless ||
                  !!cr.fallback_from_sdk;
                if (showExecDock) {
                  if (cr.mode === 'forwarded_auto' || cr.mode === 'forwarded_manual') {
                    startLiveLog();
                  }
                  setExecPanel((prev) => ({
                    ...prev,
                    active: true,
                    collapsed: false,
                    task_id: (cr.task_id as string) || prev.task_id,
                    awaiting_confirmation: cr.mode === 'awaiting_confirmation',
                    execution_host:
                      typeof crRec.execution_host === 'string'
                        ? (crRec.execution_host as string)
                        : prev.execution_host,
                    headless_stdout:
                      typeof crRec.stdout === 'string'
                        ? (crRec.stdout as string).slice(0, 8000)
                        : prev.headless_stdout,
                    headless_stderr:
                      typeof crRec.stderr === 'string'
                        ? (crRec.stderr as string).slice(0, 4000)
                        : prev.headless_stderr,
                    fallback_from_headless: !!cr.fallback_from_headless,
                    fallback_from_sdk: !!cr.fallback_from_sdk,
                    headless_error:
                      typeof crRec.headless_error === 'string'
                        ? (crRec.headless_error as string)
                        : prev.headless_error,
                    sdk_error:
                      typeof crRec.sdk_error === 'string'
                        ? (crRec.sdk_error as string)
                        : prev.sdk_error,
                    sdk_result_status:
                      typeof crRec.sdk_result_status === 'string'
                        ? (crRec.sdk_result_status as string)
                        : prev.sdk_result_status,
                    sdk_agent_id:
                      typeof crRec.sdk_agent_id === 'string'
                        ? (crRec.sdk_agent_id as string)
                        : prev.sdk_agent_id,
                    sdk_events_tail:
                      Array.isArray(crRec.sdk_events_tail)
                        ? (crRec.sdk_events_tail as ExecPanel['sdk_events_tail'])
                        : prev.sdk_events_tail,
                    headless_exit_code:
                      typeof crRec.headless_exit_code === 'number' || crRec.headless_exit_code === null
                        ? (crRec.headless_exit_code as number | null)
                        : prev.headless_exit_code,
                  }));
                  setChatHistory((prev) => [...prev, { role: 'execution' }]);
                  fetchExecutionResult();
                }
              }
            }
          } else {
            setChatHistory((prev) => [...prev, { role: 'error', content: data.message || 'LLM 调用失败' }]);
          }
        } catch (e) {
          setChatHistory((prev) => [...prev, { role: 'error', content: '请求失败: ' + (e as Error).message }]);
        }
      }
      const idx = govPlaceholderIdxRef.current;
      setChatHistory((prev) => {
        const next = [...prev];
        if (idx >= 0 && next[idx]?._placeholder) {
          next.splice(idx, 1);
        }
        return next;
      });
      setChatLoading(false);
      saveChatHistoryRef.current();
      autoSpeakLast();
      scrollChatToBottom();
    },
    [
      chatInput,
      chatLoading,
      chatHistory,
      currentSessionId,
      currentLlmOption,
      mentionedAgents,
      selectedLlmConfigId,
      consumeThinkStream,
      startLiveLog,
      fetchExecutionResult,
      scrollChatToBottom,
      autoSpeakLast,
      executionHostPreference,
      cursorSdkModel,
    ]
  );

  const askLlmRef = useRef(askLlm);
  askLlmRef.current = askLlm;

  const _extractCommand = (li: HTMLElement) => {
    const bold = li.querySelector('strong, b');
    if (bold) return bold.textContent?.trim() || '';
    let text = li.textContent?.trim().replace(/^\d+[\.\、]\s*/, '') || '';
    text = text.replace(/\s*[—\-–]\s*.+$/, '');
    text = text.replace(/[（(][^)）]*[)）]/g, '').trim();
    return text;
  };

  const _isDangerous = (cmd: string) => DANGER_KEYWORDS.some((k) => cmd.toLowerCase().includes(k));

  const _sendClickCommand = (command: string) => {
    nextMsgRecallableRef.current = true;
    askLlmRef.current(command);
  };

  const onBubbleClick = useCallback((e: MouseEvent) => {
    if ((e.target as HTMLElement).closest('.recall-btn')) return;
    const li = (e.target as HTMLElement).closest('.chat-assistant .chat-bubble li');
    if (!li) return;
    const command = _extractCommand(li as HTMLElement);
    if (!command) return;
    if (_isDangerous(command)) {
      setConfirmDialog({
        show: true,
        command,
        risk: `即将发送指令「${command}」，该操作可能涉及系统变更。`,
        onOk: () => {
          setConfirmDialog((prev) => ({ ...prev, show: false }));
          _sendClickCommand(command);
        },
      });
    } else {
      _sendClickCommand(command);
    }
  }, []);

  const closeQuickMenu = useCallback((e: MouseEvent) => {
    if (showQuickMenu && !(e.target as HTMLElement).closest('.qb-menu-wrap')) setShowQuickMenu(false);
    if (showSlashMenu && !(e.target as HTMLElement).closest('.slash-menu') && !(e.target as HTMLElement).closest('.chat-input')) {
      setShowSlashMenu(false);
    }
    if (showModelMenu && !(e.target as HTMLElement).closest('.model-picker-wrap')) setShowModelMenu(false);
  }, [showQuickMenu, showSlashMenu, showModelMenu]);

  useEffect(() => {
    const s = speakLevel;
    setAutoSpeak(s !== 'off');
  }, [speakLevel]);

  useEffect(() => {
    localStorage.setItem('king_auto_speak', autoSpeak ? 'true' : 'false');
  }, [autoSpeak]);

  useEffect(() => {
    loadLlmPickerConfigs();
  }, [loadLlmPickerConfigs]);

  useEffect(() => {
    localStorage.setItem('king_selected_llm_config_id', selectedLlmConfigId || '');
  }, [selectedLlmConfigId]);

  useEffect(() => {
    localStorage.setItem('king_speak_level', speakLevel);
  }, [speakLevel]);

  useEffect(() => {
    void refreshChatSessions();
  }, [refreshChatSessions]);

  useEffect(() => {
    allowBootstrapErrorOnAbortRef.current = true;
    updateClock();
    loadChatHistory();
    fetchAll();
    fetchChainOverview();
    connectChainAlertSSE();
    const timer = setInterval(fetchAll, REFRESH_INTERVAL * 1000);
    const clockTimer = setInterval(updateClock, 1000);
    const chainOverviewTimer = setInterval(fetchChainOverview, 60000);
    document.addEventListener('click', closeQuickMenu as EventListener);
    document.addEventListener('click', onBubbleClick as EventListener);
    pollExecution();
    execPollTimerRef.current = setInterval(pollExecution, 3000);
    fetchStatusBarBundle();
    const statusBarTimer = setInterval(() => {
      fetchStatusBarBundle();
    }, 15000);
    return () => {
      allowBootstrapErrorOnAbortRef.current = false;
      clearInterval(timer);
      clearInterval(clockTimer);
      clearInterval(chainOverviewTimer);
      if (execPollTimerRef.current) clearInterval(execPollTimerRef.current);
      if (execPollACRef.current) execPollACRef.current.abort();
      if (fetchAllACRef.current) fetchAllACRef.current.abort();
      if (statusBarACRef.current) statusBarACRef.current.abort();
      clearInterval(statusBarTimer);
      if (chainAlertSSERef.current) chainAlertSSERef.current.close();
      if (syncTimerRef.current) clearInterval(syncTimerRef.current);
      if (chatSyncACRef.current) chatSyncACRef.current.abort();
      document.removeEventListener('click', closeQuickMenu as EventListener);
      document.removeEventListener('click', onBubbleClick as EventListener);
    };
  }, [fetchAll, fetchChainOverview, connectChainAlertSSE, closeQuickMenu, onBubbleClick, pollExecution, fetchStatusBarBundle, updateClock, loadChatHistory]);

  return {
    clock,
    status,
    bootstrapHydrated,
    bootstrapError,
    governance,
    memoryBus,
    inbox,
    tasks,
    config,
    configForm,
    setConfigForm,
    newTaskType,
    setNewTaskType,
    actionMsg,
    actionOk,
    configMsg,
    configOk,
    daemonAlive,
    mainAlive,
    prodAlive,
    scoreClass,
    ringDash,
    miniRingDash,
    inboxPending,
    chatInput,
    setChatInput,
    chatHistory,
    chatHistoryHydrated,
    chatLoading,
    welcomeDisplayState,
    showModelMenu,
    setShowModelMenu,
    llmPickerOptions,
    selectedLlmConfigId,
    selectLlmConfig,
    currentLlmLabel,
    llmProbeLoading,
    llmProbeResult,
    probeCurrentModel,
    askLlm,
    clearChat,
    confirmThinking,
  continueThinking,
    rejectThinking,
    currentSessionId,
    chatSessionsList,
    refreshChatSessions,
    switchToChatSession,
    createNewChatSession,
    chatExpanded,
    chatDragPos,
    chatScreenRef,
    toggleChatExpand,
    startChatDrag,
    mentionedAgents,
    showMentionMenu,
    mentionableAgents,
    addMention,
    removeMention,
    voiceRecording,
    toggleVoice,
    speakingIdx,
    autoSpeak,
    speakLevel,
    setSpeakLevel,
    speakMessage,
    renderMarkdown,
    intentLabel,
    agentDisplayLabel,
    routeAgentLabel,
    quickActions: QUICK_ACTIONS,
    quickAsk,
    getIntentActions,
    executeAction,
    extractDecisionOptions,
    quickReplyOption,
    dimLabel,
    checkLabel,
    moduleLabel,
    skillDimLabel,
    doActionWithFeedback,
    pendingInboxCount,
    pendingInboxMessages,
    testMsg,
    testOk,
    sendTestMessage,
    ackInboxMsg,
    ackAllPending,
    tbHover,
    setTbHover,
    insertCard,
    autoResize,
    showQuickMenu,
    setShowQuickMenu,
    confirmDialog,
    setConfirmDialog,
    recallMessage,
    showInboxModal,
    setShowInboxModal,
    showSettingsModal,
    setShowSettingsModal,
    showGovDetailModal,
    setShowGovDetailModal,
    shortTime,
    checkClass,
    doAction,
    submitTask,
    saveConfig,
    fetchAll,
    refreshAgentRouterGate,
    routeAgentViaWeb,
    returnAgentViaWeb,
    cancelAgentViaWeb,
    nextAgentViaWeb,
    agentRouterList,
    agentRouterStats,
    agentRouterDisplayContract,
    showSlashMenu,
    setShowSlashMenu,
    setShowMentionMenu,
    filteredSlashCommands,
    applySlashCommand,
    onChatInput,
    execPanel,
    toggleExecPanel,
    execProgress,
    execProgressBar,
    truncateStep,
    cleanDiff,
    formatStepTime,
    confirmExecution,
    rejectExecution,
    takeoverExecution,
    redispatchLastAsIde,
    executionHostPreference,
    selectExecutionHostPreference,
    cursorSdkModel,
    cursorSdkModelOptions: CURSOR_SDK_MODEL_OPTIONS,
    selectCursorSdkModel,
    preferHeadlessExecution,
    togglePreferHeadless,
    startLiveLog,
    stopLiveLog,
    gitBar,
    costInfo,
    todoSummary,
    agentRouterStatus,
    agentRouterRuntime,
    chainOverview,
    chainAlerts,
    showChainOverview,
    setShowChainOverview,
    fetchChainOverview,
    formatTime,
    toggleCardDetailOpen,
    toggleCardToolsOpen,
  };
}
