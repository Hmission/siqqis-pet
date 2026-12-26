/**
 * 硅炁控制台 — 类型定义
 */

export interface Status {
  daemon?: { status?: string; uptime?: string };
  main_service?: { status?: string; port?: number };
  production_service?: { status?: string; enabled?: boolean; url?: string; healthy?: boolean };
  governance_score?: number;
  maturity_711_avg?: number;
  db_healthy?: boolean;
  uncommitted_changes?: number;
  files_over_limit_count?: number;
  log_alerts_count?: number;
  [key: string]: unknown;
}

export interface HostDescriptor {
  host_id: string;
  host_name: string;
}

export interface HostTransition {
  at?: string;
  from_host?: string | null;
  to_host?: string | null;
  reason?: string;
  source?: string;
  control_mode?: string;
  control_owner?: string;
  fallback_level?: string;
  fallback_pending?: boolean;
}

export interface ControlPlaneSnapshot {
  current_host?: HostDescriptor;
  previous_host?: HostDescriptor | null;
  control_mode?: string;
  control_owner?: string;
  fallback_level?: string;
  fallback_pending?: boolean;
  last_transition?: HostTransition | null;
  recent_transitions?: HostTransition[];
}

export interface HostAdapterSnapshot {
  host_id: string;
  host_name: string;
  available?: boolean;
  status?: string;
  capabilities?: string[];
}

export interface AgentRouterListItem {
  agent_id: string;
  name: string;
  description?: string;
  keywords?: string[];
  skill_path?: string;
  status?: string;
}

export interface AgentRouterStatsRow {
  agent_id: string;
  name: string;
  count?: number;
  avg_duration?: number;
}

export interface AgentRouterDisplayContract {
  ok?: boolean;
  required_fields?: string[];
  registry_self_coverage_pct?: number;
  recent_route_events?: number;
  native_route_events?: number;
  route_self_coverage_pct?: number;
  route_display_coverage_pct?: number;
  native_route_self_coverage_pct?: number;
  native_route_display_coverage_pct?: number;
  current_packet_has_self?: boolean;
  alerts?: string[];
}

export interface AgentRouterRuntime {
  ok?: boolean;
  gate?: string;
  status?: string;
  agent?: string;
  name?: string;
  current_agent?: string;
  current_agent_name?: string;
  current_agent_self?: string;
  current_activation_id?: string | null;
  current_phase?: string | null;
  session_id?: string;
  trace_id?: string;
  actor_identity?: {
    posture?: string;
    agent_id?: string | null;
    agent_name?: string | null;
    agent_self?: string | null;
    activation_id?: string | null;
    source?: string;
    is_fallback_projection?: boolean;
    fallback_agent_id?: string | null;
  };
  execution_guard?: {
    allow_execute?: boolean;
    allow_route?: boolean;
    required_posture?: string;
    reason?: string;
    governance_stage?: string;
  };
  governance_stage?: string;
  governance_pending?: { required?: string[] };
  detail_file?: string;
  hook_results_file?: string;
  has_full_hook_results?: boolean;
  recon_evidence?: {
    required?: boolean;
    status?: string;
    tools?: string[];
    commands_hint?: string[];
  };
  route_chain?: {
    owner?: string;
    collaborators?: string[];
    audit_only?: string[];
    mode?: string;
  };
  next_governance_agent?: string;
  control_plane?: ControlPlaneSnapshot;
  host_transition?: HostTransition;
  host_adapters?: Record<string, HostAdapterSnapshot>;
  [key: string]: unknown;
}

export interface GovernanceCheck {
  passed: boolean;
  severity?: 'block' | 'warn';
  message?: string;
}

export interface Governance {
  score: number;
  max_score: number;
  checks: Record<string, GovernanceCheck>;
  last_check_time: string;
  mode: string;
  passed?: number;
  failed?: number;
  thinking_quality?: {
    total_audits: number;
    dimension_avgs: Record<string, number>;
  };
  maturity_711?: {
    avg_pct: number;
    modules: Record<string, { score_pct: number; rating: string }>;
  };
  skill_tree?: {
    health_pct?: number;
    total_score?: number;
    max_score?: number;
    dimensions?: Record<string, { score: number; stars?: string }>;
  };
  connectivity?: {
    total_capabilities: number;
    edges: number;
    by_dimension: Record<string, { count: number; ids: string[] }>;
  };
  kg?: KgGovernance;
  vitals_alerts?: VitalsAlerts;
  drift?: DriftGovernance;
  firewall_verdict?: FirewallVerdict;
  [key: string]: unknown;
}

export interface ExecEntryContract {
  _type?: string;
  source_entry?: string;
  execution_host?: string;
  gate_posture?: string;
  route_bound?: boolean;
  fallback_from_headless?: boolean;
  execution_guard?: {
    allow_execute?: boolean | null;
    allow_route?: boolean | null;
    required_posture?: string;
    reason?: string;
    governance_stage?: string;
  };
  actor_identity?: {
    agent_id?: string;
    agent_name?: string;
    agent_self?: string;
    activation_id?: string;
    trace_id?: string;
    session_id?: string;
    posture?: string;
    source?: string;
  };
}

export interface ExecContextPacket {
  _type?: string;
  source_entry?: string;
  task_preview?: string;
  scope?: string[];
  scope_count?: number;
  conversation_id?: string;
  execution_host_requested?: string;
  headless_fallback_ide?: boolean;
  gate_posture?: string;
  gate_hint?: string;
  execution_guard?: ExecEntryContract['execution_guard'];
  actor_identity?: ExecEntryContract['actor_identity'];
}

export interface ExecTimelineItem {
  stage: string;
  status: string;
  label: string;
  detail?: string;
}

export interface ExecHostHealth {
  _type?: string;
  cursor_cli_available?: boolean;
  cursor_cli_path?: string;
  agent_cli_available?: boolean;
  agent_cli_path?: string;
  agent_authenticated?: boolean;
  mcp_available?: boolean;
  vscode_available?: boolean;
  ops_llm_available?: boolean;
  llm_candidate_count?: number;
  context_tokens?: number;
  cursor_sdk_local_available?: boolean;
  cursor_sdk_api_key_configured?: boolean;
}

export interface InboxMessage {
  _filename?: string;
  type?: string;
  status?: string;
  timestamp?: string;
  body?: string;
  summary?: string;
  payload?: Record<string, unknown>;
}

export interface PendingInboxMessage {
  id: string;
  source?: string;
  priority?: string;
  created_at?: string;
  title?: string;
  message?: string;
  body?: string;
  /** 一行摘要（治理通知等） */
  summary?: string;
  /** 结构化详情（与 body 并存，UI 优先） */
  payload?: Record<string, unknown>;
}

export interface Task {
  task_id: string;
  task_type: string;
  submitted_at?: string;
  source?: string;
}

export interface ConfigForm {
  llm_api_key: string;
  llm_model: string;
  llm_endpoint: string;
  llm_params: {
    temperature: number;
    max_tokens: number;
    top_p: number;
    reasoning_effort: string;
    stream: boolean;
    enable_tool_calling: boolean;
  };
  evolution_interval_minutes: number;
  auto_apply_level: string;
}

export interface Config {
  has_api_key?: boolean;
  llm_model?: string;
  llm_endpoint?: string;
  llm_params?: Record<string, unknown>;
  evolution_interval_minutes?: number;
  auto_apply_level?: string;
  policy_rules_summary?: Record<string, string>;
  [key: string]: unknown;
}

export interface GatewayLlmConfig {
  config_id: string;
  name?: string;
  provider_id?: string;
  service_type?: string;
  is_active?: boolean;
  enabled?: boolean;
  default_model?: string;
  declared_model?: string;
  resolved_model?: string;
  coding_rank?: number;
  coding_hint?: string;
  coding_rule_id?: string;
}

export interface LlmPickerOption {
  config_id: string;
  name: string;
  provider_id: string;
  default_model: string;
  resolved_model: string;
  displayLabel: string;
  capabilityHint: string;
  rank: number;
  codingRuleId: string;
}

export interface LlmProbeResult {
  ok: boolean;
  status?: string;
  config_id: string;
  config_name?: string;
  provider_id?: string;
  declared_model?: string;
  actual_model?: string;
  actual_model_source?: string;
  latency_ms?: number;
  message?: string;
  error?: string;
}

export interface ExecStep {
  idx?: number;
  status: string;
  desc?: string;
  diff?: string;
  error?: string;
  finished_at?: string;
}

export interface ExecPanel {
  active: boolean;
  collapsed: boolean;
  task_id: string;
  agent_id: string;
  agent_name: string;
  trace_id?: string;
  activation_id?: string;
  total_steps: number;
  current_step: number;
  steps: ExecStep[];
  final_status: string;
  summary: string;
  awaiting_confirmation: boolean;
  liveLog: LiveLogEntry[];
  liveActive: boolean;
  fileChanges: { file?: string; stat?: string }[];
  diffStat?: string;
  diff?: string;
  newFiles?: string[];
  targetFiles?: string[];
  verification_mode?: string;
  verification_scope?: string;
  verification_status?: string;
  returned_from?: string;
  returned_at?: string;
  return_status?: string;
  duration_seconds?: number;
  cognitive_packet?: Record<string, unknown>;
  hook_results?: Record<string, unknown>;
  /** ide | headless | cursor-sdk-local — Cursor 执行宿主 */
  execution_host?: string;
  headless_exit_code?: number | null;
  headless_stdout?: string;
  headless_stderr?: string;
  fallback_from_headless?: boolean;
  headless_error?: string;
  fallback_from_sdk?: boolean;
  sdk_error?: string;
  sdk_result_status?: string;
  sdk_agent_id?: string;
  sdk_events_tail?: Record<string, unknown>[];
  /** 与 agent --resume 对齐的可选会话 id */
  conversation_id?: string;
  /** stream-json：原始尾部行（限长） */
  headless_stream_tail?: string;
  /** stream-json：解析后事件摘要 {t,s?}[] */
  headless_stream_events?: { t?: string; s?: string }[];
  headless_output_format?: string;
  headless_running?: boolean;
  entry_contract?: ExecEntryContract;
  context_packet?: ExecContextPacket;
  execution_timeline?: ExecTimelineItem[];
  host_health?: ExecHostHealth;
}

export interface LiveLogEntry {
  type: 'intent' | 'change';
  ts: string;
  step?: string;
  intent?: string;
  file?: string;
  stat?: string;
}

/** GET /api/chat/sessions 单条摘要（与 chat_store.list_sessions 对齐） */
export interface ChatSessionSummary {
  id: string;
  title?: string;
  template_id?: string;
  model?: string;
  message_count?: number;
  updated_at?: string;
  created_at?: string;
  source?: string;
}

export interface ChatMessage {
  role: 'user' | 'assistant' | 'error' | 'card' | 'execution';
  content?: string;
  intent?: string;
  agent_id?: string;
  agent_name?: string;
  agent_self?: string;
  agent_source?: string;
  route_bound?: boolean;
  designated_agent_id?: string;
  designated_agent_name?: string;
  model_label?: string;
  time?: string;
  recallable?: boolean;
  _dbId?: number;
  _synced?: boolean;
  _placeholder?: boolean;
  cardType?: string;
  gov_data?: GovData;
  execution?: ExecutionCard;
  phase?: string;
  task_type?: string;
  model_config?: string;
  _detailOpen?: boolean;
  tools?: { tool: string }[];
  duration_ms?: number;
  iterations?: number;
  _open?: boolean;
  tool_calls?: number;
  usage?: Record<string, unknown>;
  timestamp?: string;
  score?: number;
  gate?: string;
  detail?: string;
}

export interface GovData {
  score?: number;
  passed?: number;
  total?: number;
  daemon_status?: string;
  timestamp?: string;
  checks?: GovCheck[];
}

export interface GovCheck {
  id: string;
  name: string;
  ok?: boolean;
  warn?: boolean;
  status?: string;
  message?: string;
  violations?: { path: string; lines: number }[];
}

export interface ExecutionCard {
  tool?: string;
  status?: string;
  script?: string;
  exit_code?: number;
  score?: number;
  passed?: number;
  total?: number;
  checks?: { name: string; passed: boolean; message?: string }[];
}

export interface QuickAction {
  id: string;
  icon: string;
  name: string;
  desc: string;
  question: string;
}

export interface IntentAction {
  id: string;
  icon: string;
  label: string;
  type: 'api' | 'ask' | 'submit_task' | 'refresh';
  action?: string;
  question?: string;
  task_type?: string;
}

export interface SlashCommand {
  id: string;
  label: string;
  desc: string;
  fill: string;
}

export interface ChainOverview {
  m_chains?: { chain: string; name: string; alert_count: number; severity_max?: string; last_alert?: string }[];
  health?: { overall?: string };
  alert_trend?: { date: string; count: number }[];
  cross_chain?: { chains: string[]; type?: string; hypothesis?: string }[];
}

export interface ChainAlert {
  chain?: string;
  message?: string;
  detail?: string;
  ts?: string;
  severity?: string;
}

export interface GitBar {
  branch?: string;
  is_dirty?: boolean;
  ahead?: number;
  behind?: number;
  uncommitted_count?: number;
  last_commit_time?: string;
}

export interface CostInfo {
  total_tokens?: number;
  estimated_cost_usd?: string;
}

export interface TodoSummary {
  in_progress?: number;
  pending?: number;
  completed?: number;
}

export interface MentionableAgent {
  id: string;
  name: string;
  emoji: string;
}

export interface DecisionOption {
  id: string;
  label: string;
}

// ── P1: 8099 治理链路赋能 — 新接口 ─────────────────────────

export interface KgGovernance {
  freshness: { status: string; hours_since_update: number; healthy: boolean };
  staleness: { total_issues: number; issues: string[] };
  duplicates: { total_conflicts: number; conflicts: string[] };
  contract: { ok: boolean; errors: string[] };
  last_build: string | null;
}

export interface VitalsAlerts {
  total_alerts: number;
  alerts: Array<{ kind: string; severity: string; title: string; body?: string; ts: string }>;
  ecg: { bpm: number; pulse_strength: number };
  eeg: { alpha: number; beta: number; theta: number; delta: number };
  hotspots: Array<{ severity: string; module: string }>;
}

// ── P2-P7: 8099 治理全波次赋能 — 新接口 ───────────────────

export interface DriftGovernance {
  total_drifts: number;
  by_category: Record<string, number>;
  by_severity: Record<string, number>;
  high_severity_count: number;
  generated_at: string;
  samples: DriftItem[];
}

export interface DriftItem {
  drift_id: string;
  category: string;
  severity: string;
  declaration: Record<string, unknown>;
  reality: Record<string, unknown>;
  gap: Record<string, unknown>;
  remediation_hint: string;
}

export interface FirewallVerdict {
  ts: string;
  verdict: string;
  scan_type: string;
  suspicious_signal_count: number;
  signals: FirewallSignal[];
}

export interface FirewallSignal {
  signal: string;
  suspicious: boolean;
  [key: string]: unknown;
}

export interface GovHistoryEntry {
  id: string;
  ts: string;
  type: string;
  summary: string;
}
