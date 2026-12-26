/**
 * 单条聊天消息 / 数据卡片渲染
 */
import React from 'react';
import type {
  ChatMessage as ChatMessageType,
  DecisionOption,
  Governance,
  IntentAction,
  Status,
} from '../types';
import { SCRIPT_LABELS, STATUS_LABELS, TOOL_LABELS } from '../utils/constants';

/** 无头 CLI：PATH/认证需在终端或环境变量完成，8099 无内嵌登录 */
function HeadlessCliSetupHint({ err }: { err: string }) {
  const lower = err.toLowerCase();
  const isPath =
    lower.includes('path') ||
    lower.includes('未安装') ||
    lower.includes('not found') ||
    lower.includes('找不到');
  const isAuth =
    lower.includes('未登录') ||
    lower.includes('cursor_api_key') ||
    lower.includes('not logged in') ||
    (lower.includes('login') && (lower.includes('agent') || lower.includes('cursor')));
  if (!isPath && !isAuth) return null;
  return (
    <div className="exec-cli-setup-hint">
      <div className="exec-cli-setup-lead">
        Cursor Agent CLI 的安装与登录在<strong>本机终端或环境变量</strong>完成；8099 网页<strong>不会</strong>提供「登录 Cursor」入口。
      </div>
      {isPath ? (
        <ol className="exec-cli-setup-list">
          <li>
            当前报错多半表示<strong>运行 king_console 的进程找不到 agent</strong>，尚未走到账号认证；与「网页没登录」不是同一回事。
          </li>
          <li>
            在<strong>启动 8099 的同一 Windows 用户</strong>下打开 PowerShell，执行 <code>where.exe agent</code>；常见为{' '}
            <code>%LOCALAPPDATA%\cursor-agent\agent.cmd</code>。
          </li>
          <li>
            若解析不到：安装/更新 Cursor Agent CLI，或将 <code>…\cursor-agent</code> 加入该用户 PATH，然后<strong>重启 king_console</strong>。
          </li>
          <li>
            若 8099 以服务/计划任务等其他账户运行，该账户的目录下可能没有 Cursor 文件，需为该运行身份配置 agent 路径或改为你的用户启动服务。
          </li>
        </ol>
      ) : null}
      {isAuth ? (
        <ol className="exec-cli-setup-list">
          <li>
            确认 <code>where.exe agent</code> 正常后，在终端执行 <code>agent login</code>（按提示在浏览器完成授权）。
          </li>
          <li>
            或按 Cursor 官方文档配置用户/系统环境变量 <code>CURSOR_API_KEY</code>，再重启 king_console。
          </li>
        </ol>
      ) : null}
      <div className="exec-cli-setup-doc">
        文档：{' '}
        <a href="https://cursor.com/docs/cli/overview" target="_blank" rel="noreferrer">
          cursor.com/docs/cli/overview
        </a>
      </div>
    </div>
  );
}

interface Props {
  msg: ChatMessageType;
  index: number;
  renderMarkdown: (t: string) => string;
  intentLabel: (id: string) => string;
  agentDisplayLabel: (id: string) => string;
  routeAgentLabel: (m: { agent_name?: string; agent_id?: string; agent_self?: string }) => string;
  getIntentActions: (intent: string) => IntentAction[];
  extractDecisionOptions: (content?: string) => DecisionOption[];
  executeAction: (act: IntentAction) => Promise<void>;
  quickReplyOption: (label: string) => void;
  speakMessage: (text: string, idx: number, agentId?: string) => void;
  recallMessage: (idx: number) => void;
  chatLoading: boolean;
  speakingIdx: number;
  toggleCardDetailOpen: (idx: number) => void;
  toggleCardToolsOpen: (idx: number) => void;
  confirmThinking: () => void;
  continueThinking?: () => void;
  rejectThinking: () => void;
  // Data card props
  governance?: Governance;
  status?: Status;
  memoryBus?: {
    dimensions?: { name: string; tokens: number; status: string }[];
    utilization?: number;
    timestamp?: string | null;
    latency_ms?: number | null;
  } | null;
  daemonAlive?: boolean;
  mainAlive?: boolean;
  scoreClass?: string;
  miniRingDash?: string;
  checkLabel?: (k: string) => string;
  dimLabel?: (dim: string) => string;
  moduleLabel?: (name: string) => string;
  skillDimLabel?: (dim: string) => string;
  fetchAll?: () => void;
  setShowGovDetailModal?: (v: boolean) => void;
  execPanel?: unknown;
  toggleExecPanel?: () => void;
  execProgressBar?: string;
  truncateStep?: (d?: string) => string;
  cleanDiff?: (d?: string) => string;
  formatStepTime?: (iso?: string) => string;
  confirmExecution?: () => void;
  rejectExecution?: () => void;
  takeoverExecution?: () => void;
  redispatchLastAsIde?: () => void;
  startLiveLog?: () => void;
  stopLiveLog?: () => void;
}

export function ChatMessage({
  msg,
  index,
  renderMarkdown,
  intentLabel,
  agentDisplayLabel,
  routeAgentLabel,
  getIntentActions,
  extractDecisionOptions,
  executeAction,
  quickReplyOption,
  speakMessage,
  recallMessage,
  chatLoading,
  speakingIdx,
  toggleCardDetailOpen,
  toggleCardToolsOpen,
  confirmThinking,
  continueThinking,
  rejectThinking,
  governance,
  status,
  memoryBus,
  daemonAlive,
  mainAlive,
  scoreClass,
  miniRingDash,
  checkLabel,
  dimLabel,
  moduleLabel,
  skillDimLabel,
  fetchAll,
  setShowGovDetailModal,
  execPanel,
  toggleExecPanel,
  execProgressBar,
  truncateStep,
  cleanDiff,
  formatStepTime,
  confirmExecution,
  rejectExecution,
  takeoverExecution,
  redispatchLastAsIde,
  startLiveLog,
  stopLiveLog,
}: Props) {
  const g = governance;
  const s = status;
  const translateStatus = (value?: string) => {
    const key = String(value || '').trim().toLowerCase();
    return STATUS_LABELS[key] || value || '未知';
  };
  const translateTool = (value?: string) => {
    const key = String(value || '').trim();
    return TOOL_LABELS[key] || value || '治理工具';
  };
  const translateScript = (value?: string) => {
    const key = String(value || '').trim();
    return SCRIPT_LABELS[key] || value || '';
  };
  const ep = execPanel as {
    active?: boolean;
    collapsed?: boolean;
    task_id?: string;
    agent_name?: string;
    trace_id?: string;
    activation_id?: string;
    total_steps?: number;
    steps?: { status: string; desc?: string; diff?: string; error?: string; finished_at?: string }[];
    final_status?: string;
    summary?: string;
    awaiting_confirmation?: boolean;
  iterations?: number;
  artifacts?: string[];
    liveLog?: { type: string; ts: string; intent?: string; file?: string; stat?: string }[];
    liveActive?: boolean;
    fileChanges?: { file?: string; stat?: string }[];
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
    conversation_id?: string;
    headless_stream_tail?: string;
    headless_stream_events?: { t?: string; s?: string }[];
    headless_output_format?: string;
    headless_running?: boolean;
    entry_contract?: {
      source_entry?: string;
      execution_host?: string;
      gate_posture?: string;
      route_bound?: boolean;
      execution_guard?: { reason?: string };
      actor_identity?: { agent_id?: string; agent_name?: string; posture?: string };
    };
    context_packet?: {
      task_preview?: string;
      scope?: string[];
      execution_host_requested?: string;
      conversation_id?: string;
      headless_fallback_ide?: boolean;
      gate_hint?: string;
    };
    execution_timeline?: { stage: string; status: string; label: string; detail?: string }[];
    host_health?: {
      cursor_cli_available?: boolean;
      agent_cli_available?: boolean;
      agent_authenticated?: boolean;
      mcp_available?: boolean;
      vscode_available?: boolean;
      llm_candidate_count?: number;
      context_tokens?: number;
      cursor_sdk_local_available?: boolean;
      cursor_sdk_api_key_configured?: boolean;
    };
  } | undefined;
  const verificationMeta = [
    ep?.return_status ? `回归状态 ${ep.return_status}` : '',
    ep?.returned_from ? `专工 ${ep.returned_from}` : '',
    ep?.trace_id ? `trace ${ep.trace_id}` : '',
    ep?.activation_id ? `activation ${ep.activation_id}` : '',
  ].filter(Boolean).join(' · ');
  const gateLabel = (gate?: string) => {
    const key = String(gate || '').trim().toLowerCase();
    if (key === 'idle') return '待命放行';
    if (key === 'agent_active') return '专工续航';
    if (key === 'governance_blocked') return '治理拦截';
    return gate || '门禁';
  };
  const phaseLabel = (phase?: string) => {
    if (phase === 'gate') return '门禁';
    if (phase === 'exec') return '执行';
    return '侦察';
  };
  const hostLabel = (host?: string) => {
    const key = String(host || '').trim().toLowerCase();
    if (key === 'headless') return '无头 Agent';
    if (key === 'cursor-sdk-local') return 'Cursor SDK 本地';
    return 'Cursor IDE';
  };
  const hostClass = (host?: string) => {
    const key = String(host || '').trim().toLowerCase();
    if (key === 'headless') return 'host-headless';
    if (key === 'cursor-sdk-local') return 'host-sdk';
    return 'host-ide';
  };
  const stageOrder = (cardType?: string) => {
    if (cardType === 'thinking_gate') return '01';
    if (cardType === 'thinking_routing') return '02';
    if (cardType === 'thinking_tools') return '03';
    if (cardType === 'thinking_confirm') return '04';
  if (cardType === 'thinking_continue') return '04';
  if (cardType === 'thinking_action') return '03';
    if (cardType === 'thinking_done') return '05';
    return '--';
  };
  const visibleChanges = ep?.fileChanges || [];
  const visibleNewFiles = ep?.newFiles || [];
  const visibleDiff = cleanDiff?.(ep?.diff) || '';
  const visibleTargets = ep?.targetFiles || [];

  if (msg.role === 'card') {
    if (msg.cardType === 'thinking_gate') {
      const detailOpen = (msg as { _detailOpen?: boolean })._detailOpen;
      return (
        <div className="tl-stage-card tl-stage-gate">
          <div className="tl-stage-head">
            <span className="tl-stage-index">{stageOrder(msg.cardType)}</span>
            <span className="tl-stage-badge">门禁</span>
            <span className="tl-stage-title">程序化门禁</span>
            <span className="tl-stage-meta">{gateLabel(msg.gate)} · {msg.score || '?'} 分</span>
            <span className="tl-route-toggle" onClick={() => toggleCardDetailOpen(index)}>
              {detailOpen ? '▾' : '▸'}
            </span>
          </div>
          {detailOpen && <div className="tl-stage-detail is-open">{msg.detail || '已完成治理检查与会话态判断。'}</div>}
        </div>
      );
    }

    if (msg.cardType === 'governance' && g) {
      const checks = (g.checks as Record<string, { passed: boolean }>) || {};
      const checkEntries = Object.entries(checks).sort(([left], [right]) =>
        String(checkLabel?.(left) || left).localeCompare(String(checkLabel?.(right) || right), 'zh-CN')
      );
      const isQuickMode = g.mode === 'quick';
      const failedChecks = checkEntries.filter(([, ck]) => !ck.passed);
      return (
        <div className="data-card dc-governance">
          <div className="dc-head">
            <span className="dc-icon">🏥</span>
            <span className="dc-label">治理健康分</span>
            <span className="dc-live">● 实时</span>
            <button className="dc-btn" onClick={() => fetchAll?.()} title="刷新数据">🔄</button>
            <button className="dc-btn" onClick={() => setShowGovDetailModal?.(true)} title="展开详情">📋 详情</button>
          </div>
          <div className="dc-score-row">
            <div className="dc-ring">
              <svg viewBox="0 0 80 80">
                <circle cx="40" cy="40" r="34" className="ring-bg" strokeWidth={4} />
                <circle
                  cx="40"
                  cy="40"
                  r="34"
                  className={`ring-fg ${scoreClass || ''}`}
                  strokeDasharray={miniRingDash}
                  strokeWidth={4}
                  style={{ transform: 'rotate(-90deg)', transformOrigin: 'center' }}
                />
              </svg>
              <span className={`dc-ring-num ${scoreClass || ''}`}>{String(g.score ?? 0)}</span>
            </div>
            <div className="dc-score-meta">
              <div className={`dc-score-big ${scoreClass || ''}`}>
                {g.score}<small>/{g.max_score}</small>
              </div>
              <div className="dc-score-mode">
                {g.mode === 'full' ? '完整检查' : g.mode === 'quick' ? '快速检查' : String(g.mode || '未检查')}
              </div>
              <div className="dc-score-time">
                通过 {Number(g.passed) || 0}/{(Number(g.passed) || 0) + (Number(g.failed) || 0)}
              </div>
            </div>
          </div>
          {checkEntries.length > 0 && (
            <div className="dc-checks">
              {checkEntries.slice(0, 6).map(([k, ck]) => (
                <div key={k} className={`dc-ck ${ck.passed ? 'dc-ck-pass' : 'dc-ck-fail'}`}>
                  <span>{ck.passed ? '✅' : '⚠️'}</span>
                  <span className="dc-ck-name">{checkLabel?.(k) || k}</span>
                  <span className={`dc-ck-badge ${ck.passed ? 'badge-pass' : 'badge-fail'}`}>
                    {ck.passed ? '通过' : '未通过'}
                  </span>
                </div>
              ))}
            </div>
          )}
          {checkEntries.length > 0 && (
            <div className="dc-checks-note">
              {isQuickMode
                ? `首页只保留 ${Math.min(checkEntries.length, 6)} 项摘要；其余治理明细已收进弹窗。`
                : `当前展示 ${Math.min(checkEntries.length, 6)} 项摘要；完整巡检和图谱请看弹窗。`}
            </div>
          )}
          <div className="dc-governance-summary">
            <div className="dc-gov-summary-item">
              <span className="dc-gov-summary-label">重点风险</span>
              <strong>{failedChecks.length}</strong>
              <span>{failedChecks.length > 0 ? '建议在弹窗里优先处理失败项' : '当前没有显性失败项'}</span>
            </div>
            <div className="dc-gov-summary-item">
              <span className="dc-gov-summary-label">深度指标</span>
              <strong>{(g.connectivity as { total_capabilities?: number })?.total_capabilities ?? 0}</strong>
              <span>能力图谱、711成熟度、审计维度已收进弹窗</span>
            </div>
          </div>
        </div>
      );
    }

    if (msg.cardType === 'status' && s) {
      const daemon = s.daemon as { status?: string; uptime?: string } | undefined;
      const main = s.main_service as { status?: string; port?: number } | undefined;
      return (
        <div className="data-card dc-status">
          <div className="dc-head">
            <span className="dc-icon">📊</span>
            <span className="dc-label">系统状态</span>
            <span className="dc-live">● 实时</span>
            <button className="dc-btn" onClick={() => fetchAll?.()} title="刷新数据">🔄</button>
          </div>
          <div className="dc-status-grid">
            <div className="dc-si">
              <span className="dc-si-k">守护进程</span>
              <span className="dc-si-v" style={{ color: daemonAlive ? 'var(--green)' : 'var(--red)' }}>
                {translateStatus(daemon?.status)}
              </span>
            </div>
            <div className="dc-si">
              <span className="dc-si-k">运行时长</span>
              <span className="dc-si-v">{daemon?.uptime || '-'}</span>
            </div>
            <div className="dc-si">
              <span className="dc-si-k">测试服务器</span>
              <span className="dc-si-v" style={{ color: mainAlive ? 'var(--green)' : 'var(--red)' }}>
                {translateStatus(main?.status)} :{main?.port ?? '-'}
              </span>
            </div>
            <div className="dc-si">
              <span className="dc-si-k">治理分</span>
              <span className={`dc-si-v ${(s.governance_score as number) >= 80 ? 'score-good' : (s.governance_score as number) >= 60 ? 'score-warn' : 'score-bad'}`}>
                {s.governance_score ?? 0}
              </span>
            </div>
            <div className="dc-si">
              <span className="dc-si-k">711均分</span>
              <span className="dc-si-v">{s.maturity_711_avg ? `${(s.maturity_711_avg as number).toFixed(0)}%` : '-'}</span>
            </div>
            <div className="dc-si">
              <span className="dc-si-k">数据库</span>
              <span className="dc-si-v" style={{ color: s.db_healthy ? 'var(--green)' : 'var(--red)' }}>
                {s.db_healthy ? '正常' : '异常'}
              </span>
            </div>
            <div className="dc-si">
              <span className="dc-si-k">未提交</span>
              <span className="dc-si-v" style={{ color: (s.uncommitted_changes as number) > 50 ? 'var(--amber)' : 'var(--text)' }}>
                {s.uncommitted_changes ?? 0} 文件
              </span>
            </div>
            <div className="dc-si">
              <span className="dc-si-k">超标文件</span>
              <span className="dc-si-v">{s.files_over_limit_count ?? 0} 个</span>
            </div>
            <div className="dc-si">
              <span className="dc-si-k">日志告警</span>
              <span className="dc-si-v" style={{ color: (s.log_alerts_count as number) > 0 ? 'var(--red)' : 'var(--green)' }}>
                {s.log_alerts_count ?? 0}
              </span>
            </div>
          </div>
          {memoryBus && (memoryBus.dimensions?.length || memoryBus.utilization != null) && (
            <div className="dc-memory-bus">
              <div className="dc-mb-head">
                <span className="dc-mb-icon">🧠</span>
                <span className="dc-mb-label">记忆总线 · 九维记忆</span>
              </div>
              <div className="dc-mb-meta">
                <div className="dc-mb-item">
                  <span className="dc-mb-k">装填利用率</span>
                  <span className="dc-mb-v dc-mb-util">
                    {memoryBus.utilization != null ? (memoryBus.utilization * 100).toFixed(0) + '%' : '--'}
                  </span>
                </div>
                <div className="dc-mb-item">
                  <span className="dc-mb-k">最后装填</span>
                  <span className="dc-mb-v">
                    {memoryBus.timestamp ? new Date(memoryBus.timestamp).toLocaleString() : '--'}
                  </span>
                </div>
                <div className="dc-mb-item">
                  <span className="dc-mb-k">装填延迟</span>
                  <span className="dc-mb-v">
                    {memoryBus.latency_ms != null ? `${memoryBus.latency_ms} ms` : '--'}
                  </span>
                </div>
              </div>
              {memoryBus.dimensions && memoryBus.dimensions.length > 0 && (
                <div className="dc-mb-dims">
                  {memoryBus.dimensions.map((d) => {
                    const s = (d.status || '').toLowerCase();
                    const statusCls =
                      s === 'loaded' || s === 'loaded_from_registry'
                        ? 'loaded'
                        : s === 'cold_start' || s === 'empty' || s === 'skipped'
                          ? 'empty'
                          : 'timeout';
                    return (
                      <div key={d.name} className={`dc-mb-dim status-${statusCls}`} title={d.status}>
                        <span className="dc-mb-dim-name">{d.name}</span>
                        <span className="dc-mb-dim-tokens">{d.tokens ?? 0} tok</span>
                        <span className="dc-mb-dim-status">{translateStatus(d.status)}</span>
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
          )}
        </div>
      );
    }

    if (msg.cardType === 'gov_data') {
      const gd = msg.gov_data as { score?: number; passed?: number; total?: number; daemon_status?: string; timestamp?: string; checks?: { id: string; name: string; ok?: boolean; warn?: boolean; status?: string; message?: string; violations?: { path: string; lines: number }[] }[] } | undefined;
      return (
        <div className="data-card dc-gov-data">
          <div className="dc-head">
            <span className="dc-icon">🏛️</span>
            <span className="dc-label">治理实时数据</span>
            <span className={`dc-gov-score ${(gd?.score ?? 0) >= 90 ? 'gov-healthy' : (gd?.score ?? 0) >= 70 ? 'gov-warn' : 'gov-bad'}`}>
              {gd?.score ?? '?'}/100
            </span>
          </div>
          <div className="dc-gov-summary">
            <span>✅ {gd?.passed ?? 0}/{gd?.total ?? 0} 通过</span>
            <span className={`dc-gov-daemon ${gd?.daemon_status === 'running' ? 'gov-daemon-ok' : 'gov-daemon-bad'}`}>
              守护进程: {translateStatus(gd?.daemon_status)}
            </span>
            {gd?.timestamp && (
              <span className="dc-gov-time">{gd.timestamp.slice(0, 19).replace('T', ' ')}</span>
            )}
          </div>
          {gd?.checks?.length ? (
            <div className="dc-gov-checks">
              {gd.checks.map((ck) => (
                <div key={ck.id} className={`dc-gov-ck ${ck.ok ? 'ck-pass' : ck.warn ? 'ck-warn' : 'ck-fail'}`}>
                  <span className="ck-dot">{ck.ok ? '✅' : ck.warn ? '⚠️' : '❌'}</span>
                  <span className="ck-name">{checkLabel?.(ck.id || ck.name) || ck.name}</span>
                  <span className="ck-badge">{translateStatus(ck.status)}</span>
                  {ck.message && <span className="ck-msg">{ck.message}</span>}
                  {ck.violations?.length ? (
                    <div className="ck-vios">
                      {ck.violations.map((vi) => (
                        <span key={vi.path} className="ck-vio">{vi.path}({vi.lines}行)</span>
                      ))}
                    </div>
                  ) : null}
                </div>
              ))}
            </div>
          ) : null}
        </div>
      );
    }

    if (msg.cardType === 'execution') {
      const ex = msg.execution as { tool?: string; status?: string; script?: string; exit_code?: number; score?: number; passed?: number; total?: number; checks?: { name: string; passed: boolean; message?: string }[] } | undefined;
      return (
        <div className={`data-card dc-execution ${ex?.status === 'running' ? 'dc-exec-running' : ''}`}>
          <div className="dc-head">
            <span className="dc-icon">
              {ex?.status === 'running' ? '🔄' : ex?.status === 'success' ? '✅' : ex?.status === 'timeout' ? '⏰' : '❌'}
            </span>
            <span className="dc-label">{translateTool(ex?.tool)}</span>
            <span className={`dc-exec-status exec-st-${ex?.status || 'unknown'}`}>
              {ex?.status === 'running' ? '执行中...' : ex?.status === 'success' ? '执行成功' : ex?.status === 'timeout' ? '执行超时' : ex?.status === 'failed' ? '执行失败' : translateStatus(ex?.status)}
            </span>
          </div>
          {ex?.status === 'running' ? (
            <div className="dc-exec-running-body">
              <div className="dc-exec-pulse" />
              <span className="dc-exec-hint">{translateScript(ex?.script) || '正在识别并执行治理脚本...'}</span>
            </div>
          ) : (
            <div className="dc-exec-detail">
              <div className="dc-exec-row">
                <span className="dc-exec-k">脚本</span>
                <code className="dc-exec-v">{translateScript(ex?.script)}</code>
              </div>
              {ex?.exit_code !== undefined && (
                <div className="dc-exec-row">
                  <span className="dc-exec-k">退出码</span>
                  <span className="dc-exec-v">{ex.exit_code}</span>
                </div>
              )}
              {ex?.score !== undefined && (
                <div className="dc-exec-row">
                  <span className="dc-exec-k">治理分</span>
                  <span className="dc-exec-v dc-exec-score">{ex.score}/100</span>
                </div>
              )}
              {ex?.passed !== undefined && (
                <div className="dc-exec-row">
                  <span className="dc-exec-k">检查项</span>
                  <span className="dc-exec-v">通过 {ex.passed}/{ex.total || '?'}</span>
                </div>
              )}
              {ex?.checks?.length ? (
                <div className="dc-exec-checks">
                  {ex.checks.map((chk) => (
                    <div key={chk.name} className={`dc-check-item ${chk.passed ? 'dc-chk-pass' : 'dc-chk-fail'}`}>
                      <span>{chk.passed ? '✅' : '❌'}</span>
                      <span>{checkLabel?.(chk.name) || chk.name}</span>
                      {chk.message && <span className="dc-chk-msg">{chk.message}</span>}
                    </div>
                  ))}
                </div>
              ) : null}
            </div>
          )}
        </div>
      );
    }

    if (msg.cardType === 'thinking_routing') {
      const detailOpen = (msg as { _detailOpen?: boolean })._detailOpen;
      return (
        <div className="tl-stage-card tl-stage-route">
          <div className="tl-stage-head">
            <span className="tl-stage-index">{stageOrder(msg.cardType)}</span>
            <span className={`tl-stage-badge phase-${msg.phase === 'exec' ? 'exec' : 'recon'}`}>{phaseLabel(msg.phase)}</span>
            <span className="tl-stage-title">已路由专工</span>
            <span className="tl-stage-meta">{routeAgentLabel(msg)}</span>
            <span className="tl-route-toggle" onClick={() => toggleCardDetailOpen(index)}>
              {detailOpen ? '▾' : '▸'}
            </span>
          </div>
          {detailOpen && (
            <div className="tl-stage-detail is-open">
              {msg.task_type} · {msg.model_config}
            </div>
          )}
        </div>
      );
    }

    if (msg.cardType === 'thinking_tools') {
      const open = (msg as { _open?: boolean })._open;
      const tools = msg.tools || [];
      return (
        <div className="tl-stage-card tl-stage-tools">
          <div className="tl-process-header" onClick={() => toggleCardToolsOpen(index)}>
            <span className="tl-stage-index">{stageOrder(msg.cardType)}</span>
            <span className={`tl-process-arrow ${open ? 'is-open' : ''}`}>▸</span>
            <span className={`tl-stage-badge phase-${msg.phase === 'exec' ? 'exec' : 'recon'}`}>{phaseLabel(msg.phase)}</span>
            <span className="tl-process-label">{msg.phase === 'exec' ? '执行过程' : '侦察过程'}</span>
            <span className="tl-process-meta">{tools.length} 个工具 · {Math.round((msg.duration_ms || 0) / 1000)}秒</span>
            <span className="tl-process-ok">✓</span>
          </div>
          <div className={`tl-process-body ${open ? 'is-open' : ''}`}>
            {tools.map((tool, ti) => (
              <div key={ti} className="tl-process-tool">
                <span className="tl-process-tool-name">{translateTool(tool.tool)}</span>
                <span className="tl-process-tool-status" style={{ color: '#22c55e' }}>完成</span>
              </div>
            ))}
          </div>
        </div>
      );
    }

    if (msg.cardType === 'thinking_confirm') {
      return (
        <div className="tl-stage-card tl-stage-confirm">
          <div className="tl-confirm">
            <span className="tl-stage-index">{stageOrder(msg.cardType)}</span>
            <span className="tl-stage-badge phase-recon">侦察</span>
            <span className="tl-confirm-text">方案已就绪，等待你确认后进入执行</span>
            <button className="tl-confirm-btn btn-yes" onClick={confirmThinking}>执行</button>
            <button className="tl-confirm-btn btn-no" onClick={rejectThinking}>取消</button>
          </div>
        </div>
      );
    }

    if (msg.cardType === 'thinking_continue') {
      return (
        <div className="tl-stage-card tl-stage-confirm">
          <div className="tl-confirm">
            <span className="tl-stage-index">{stageOrder(msg.cardType)}</span>
            <span className="tl-stage-badge phase-recon">到限</span>
            <span className="tl-confirm-text">⏸ 本轮已达阶段上限，已完成的工作已保留</span>
            <button className="tl-confirm-btn btn-yes" onClick={continueThinking}>▶ 继续</button>
          </div>
        </div>
      );
    }

    if (msg.cardType === 'thinking_action') {
      return (
        <div className="tl-stage-card tl-stage-confirm">
          <div className="tl-confirm">
            <span className="tl-stage-index">{stageOrder(msg.cardType)}</span>
            <span className="tl-stage-badge phase-exec">动作</span>
            <span className="tl-confirm-text">🛠 {msg.content}{msg.args && msg.args !== '{}' ? ' · ' + msg.args : ''}</span>
          </div>
        </div>
      );
    }

    if (msg.cardType === 'thinking_done') {
      return (
        <div className="tl-stage-card tl-stage-done">
          <div className="tl-done">
            <span className="tl-stage-index">{stageOrder(msg.cardType)}</span>
            <span className="tl-done-icon">✓</span>
            <span className="tl-stage-badge phase-exec">执行</span>
            <span className="tl-done-text">执行完成 · {msg.iterations || msg.tool_calls}轮 · {msg.tool_calls}次工具 · {Math.round((msg.duration_ms || 0) / 1000)}秒{msg.artifacts && msg.artifacts.length ? ` · 📦 产物 ${msg.artifacts.length} 项` : ''}</span>
          </div>
        </div>
      );
    }

    return (
      <div className="data-card dc-card-fallback" role="note">
        <div className="dc-head">
          <span className="dc-icon">📎</span>
          <span className="dc-label">历史卡片 · {msg.cardType || '未知'}</span>
        </div>
        <p className="dc-card-fallback-hint">
          该条在当前视图下缺少可还原字段（常见于治理/状态类卡片未带快照）。可清空会话后重试，或重新触发对应能力。
        </p>
      </div>
    );
  }

  if (msg.role === 'execution' && ep && (ep.active || ep.final_status)) {
    return (
      <div className="exec-panel exec-panel-inline">
        <div className="exec-header" onClick={toggleExecPanel}>
          <span className={`exec-indicator ${ep.active ? 'is-running' : 'is-done'}`} />
          <span className="exec-title">
            {ep.awaiting_confirmation
              ? '⚠ 决策面板'
              : ep.active
                ? '⚡ 执行工作台'
                : (ep.final_status === 'success' ? '✅ 执行完成' : '❌ ' + ep.final_status)}
          </span>
          {ep.agent_name && <span className="exec-agent">{ep.agent_name}</span>}
          <span className="exec-progress">{execProgressBar}</span>
          <span className="exec-collapse">{ep.collapsed ? '▼' : '▲'}</span>
        </div>
        {!ep.collapsed && (
          <div className="exec-body">
            {(ep?.execution_host || ep?.fallback_from_headless || ep?.fallback_from_sdk || ep?.headless_stdout || ep?.sdk_error) && (
              <div className="exec-host-row">
                <span
                  className={`exec-host-badge ${ep?.fallback_from_headless || ep?.fallback_from_sdk ? 'host-fallback' : hostClass(ep?.execution_host)}`}
                  title="当前或最近一次执行宿主"
                >
                  {ep?.fallback_from_headless
                    ? '无头 → IDE'
                    : ep?.fallback_from_sdk
                      ? 'SDK → IDE'
                      : hostLabel(ep?.execution_host)}
                </span>
                {ep?.conversation_id ? (
                  <span className="exec-conv-id" title="conversation_id / 会话绑定">
                    会话 {String(ep.conversation_id).slice(0, 14)}
                    {String(ep.conversation_id).length > 14 ? '…' : ''}
                  </span>
                ) : null}
                {typeof ep?.headless_exit_code === 'number' ? (
                  <span className="exec-exit-code">退出 {ep.headless_exit_code}</span>
                ) : null}
                {ep?.headless_running ? (
                  <span className="exec-exit-code">流式采集中</span>
                ) : null}
                {ep?.sdk_agent_id ? (
                  <span className="exec-exit-code">SDK 专工 {ep.sdk_agent_id}</span>
                ) : null}
                {ep?.sdk_result_status ? (
                  <span className="exec-exit-code">SDK {ep.sdk_result_status}</span>
                ) : null}
              </div>
            )}
            {ep?.entry_contract && (
              <div className="exec-summary">
                <strong>入口契约</strong>
                <div className="exec-chip-row">
                  {ep.entry_contract.source_entry ? (
                    <span className="exec-scope-chip">入口 {ep.entry_contract.source_entry}</span>
                  ) : null}
                  {ep.entry_contract.gate_posture ? (
                    <span className="exec-scope-chip">门禁 {ep.entry_contract.gate_posture}</span>
                  ) : null}
                  <span className="exec-scope-chip">
                    {ep.entry_contract.route_bound ? '已 route 绑定' : '未 route 绑定'}
                  </span>
                  {ep.entry_contract.execution_host ? (
                    <span className="exec-scope-chip">宿主 {ep.entry_contract.execution_host}</span>
                  ) : null}
                </div>
                {ep.entry_contract.execution_guard?.reason ? (
                  <div>门禁原因：{ep.entry_contract.execution_guard.reason}</div>
                ) : null}
                {ep.entry_contract.actor_identity?.agent_name || ep.entry_contract.actor_identity?.agent_id ? (
                  <div>
                    当前专工：{ep.entry_contract.actor_identity?.agent_name || ep.entry_contract.actor_identity?.agent_id}
                    {ep.entry_contract.actor_identity?.posture ? ` · ${ep.entry_contract.actor_identity.posture}` : ''}
                  </div>
                ) : null}
              </div>
            )}
            {ep?.context_packet && (
              <div className="exec-summary">
                <strong>上下文包</strong>
                {ep.context_packet.task_preview ? <div>{ep.context_packet.task_preview}</div> : null}
                <div className="exec-chip-row">
                  {ep.context_packet.execution_host_requested ? (
                    <span className="exec-scope-chip">请求宿主 {ep.context_packet.execution_host_requested}</span>
                  ) : null}
                  {ep.context_packet.conversation_id ? (
                    <span className="exec-scope-chip">会话 {String(ep.context_packet.conversation_id).slice(0, 14)}{String(ep.context_packet.conversation_id).length > 14 ? '…' : ''}</span>
                  ) : null}
                  {typeof ep.context_packet.headless_fallback_ide === 'boolean' ? (
                    <span className="exec-scope-chip">{ep.context_packet.headless_fallback_ide ? '允许 IDE 回退' : '禁 IDE 回退'}</span>
                  ) : null}
                </div>
                {(ep.context_packet.scope?.length ?? 0) > 0 ? (
                  <div className="exec-chip-row">
                    {ep.context_packet.scope!.slice(0, 6).map((file: string) => (
                      <span key={file} className="exec-scope-chip">{file}</span>
                    ))}
                  </div>
                ) : null}
                {ep.context_packet.gate_hint ? <div>门禁提示：{ep.context_packet.gate_hint}</div> : null}
              </div>
            )}
            {(ep?.execution_timeline?.length ?? 0) > 0 && (
              <div className="exec-summary">
                <strong>执行时间线</strong>
                <div className="exec-file-list">
                  {ep.execution_timeline!.map((item: { stage: string; status: string; label: string; detail?: string }, idx: number) => (
                    <div key={`${item.stage}-${idx}`} className="exec-file-row">
                      <span className="exec-file-path">{item.label}</span>
                      <span className="exec-file-stat">{item.status}{item.detail ? ` · ${item.detail}` : ''}</span>
                    </div>
                  ))}
                </div>
              </div>
            )}
            {ep?.host_health && (
              <div className="exec-summary">
                <strong>宿主健康</strong>
                <div className="exec-chip-row">
                  <span className="exec-scope-chip">{ep.host_health.cursor_cli_available ? 'Cursor CLI 可用' : 'Cursor CLI 不可用'}</span>
                  <span className="exec-scope-chip">{ep.host_health.agent_cli_available ? 'Agent CLI 可用' : 'Agent CLI 不可用'}</span>
                  <span className="exec-scope-chip">{ep.host_health.agent_authenticated ? 'Agent 已登录' : 'Agent 未登录'}</span>
                  <span className="exec-scope-chip">{ep.host_health.mcp_available ? 'MCP 可用' : 'MCP 不可用'}</span>
                  <span className="exec-scope-chip">{ep.host_health.vscode_available ? 'VSCode 适配可用' : 'VSCode 适配不可用'}</span>
                </div>
                <div>
                  候选 LLM {ep.host_health.llm_candidate_count || 0} · 上下文预算 {ep.host_health.context_tokens || 0}
                </div>
              </div>
            )}
            {ep?.headless_error && (
              <div className="exec-headless-err">无头异常：{ep.headless_error.slice(0, 1200)}</div>
            )}
            {ep?.sdk_error && (
              <div className="exec-headless-err">SDK 异常：{ep.sdk_error.slice(0, 1200)}</div>
            )}
            <HeadlessCliSetupHint err={String(ep?.headless_error || '')} />
            <HeadlessCliSetupHint err={String(ep?.sdk_error || '')} />
            {(ep?.headless_stdout || ep?.headless_stderr || ep?.headless_stream_tail || (ep?.headless_stream_events?.length ?? 0) > 0 || (ep?.sdk_events_tail?.length ?? 0) > 0) && (
              <div className="exec-headless-out">
                <div className="exec-section-label">
                  {ep?.execution_host === 'cursor-sdk-local' ? 'SDK 输出' : '无头输出'}
                  {ep?.headless_output_format ? (
                    <span className="exec-out-format"> · {ep.headless_output_format}</span>
                  ) : null}
                </div>
                {(ep?.sdk_events_tail?.length ?? 0) > 0 && (
                  <pre className="exec-headless-pre exec-stream-tail">
                    {JSON.stringify(ep!.sdk_events_tail!.slice(-12), null, 2).slice(0, 6000)}
                  </pre>
                )}
                {(ep?.headless_stream_events?.length ?? 0) > 0 && (
                  <div className="exec-stream-events" aria-label="stream-json 事件摘要">
                    {ep!.headless_stream_events!.slice(0, 40).map((ev, ei) => (
                      <span key={ei} className="exec-stream-chip" title={ev.s || ev.t || ''}>
                        {ev.t || '?'}
                        {ev.s ? ` · ${ev.s.slice(0, 24)}` : ''}
                      </span>
                    ))}
                  </div>
                )}
                {ep?.headless_stream_tail ? (
                  <pre className="exec-headless-pre exec-stream-tail">{ep.headless_stream_tail.slice(0, 6000)}</pre>
                ) : null}
                {ep?.headless_stdout ? (
                  <pre className="exec-headless-pre">{ep.headless_stdout.slice(0, 4000)}</pre>
                ) : null}
                {ep?.headless_stderr ? (
                  <pre className="exec-headless-pre exec-headless-stderr">{ep.headless_stderr.slice(0, 2000)}</pre>
                ) : null}
              </div>
            )}
            {visibleTargets.length > 0 && (
              <div className="exec-top-scope">
                <span className="exec-top-label">{ep.awaiting_confirmation ? '准备改动范围' : '当前任务范围'}</span>
                <div className="exec-chip-row">
                  {visibleTargets.slice(0, 6).map((file) => (
                    <span key={file} className="exec-scope-chip">{file}</span>
                  ))}
                </div>
              </div>
            )}
            <div className="exec-steps">
              {(ep.steps || []).map((step, si) => (
                <div key={si} className={`exec-step step-${step.status}`}>
                  <div className="step-main">
                    <span className="step-icon">
                      {step.status === 'done' ? '✅' : step.status === 'running' ? '🔄' : step.status === 'failed' ? '❌' : step.status === 'delegated' ? '🔀' : step.status === 'awaiting_confirmation' ? '⚠️' : '⏳'}
                    </span>
                    <span className="step-desc" title={step.desc}>{truncateStep?.(step.desc)}</span>
                    {step.finished_at && <span className="step-time">{formatStepTime?.(step.finished_at)}</span>}
                  </div>
                  {step.diff && <pre className="step-diff">{cleanDiff?.(step.diff)}</pre>}
                  {step.error && <div className="step-error">{step.error}</div>}
                </div>
              ))}
            </div>
            <div className="exec-actions">
              {ep.awaiting_confirmation && (
                <>
                  <button className="exec-btn exec-confirm" onClick={confirmExecution}>✅ 确认执行</button>
                  <button className="exec-btn exec-reject" onClick={rejectExecution}>❌ 拒绝</button>
                </>
              )}
              {ep.active && <button className="exec-btn exec-takeover" onClick={takeoverExecution}>🖱 接管到 Cursor</button>}
              {ep.final_status &&
                (ep.execution_host === 'headless' || ep.execution_host === 'cursor-sdk-local' || !!ep.headless_stdout || !!ep.sdk_error) &&
                redispatchLastAsIde && (
                  <button type="button" className="exec-btn exec-redispatch-ide" onClick={redispatchLastAsIde}>
                    🖥 改用 IDE 再送上一问
                  </button>
                )}
            </div>
            {ep.summary && <div className="exec-summary">{ep.summary}</div>}
            {(ep.verification_scope || ep.returned_at || verificationMeta) && (
              <div className="exec-summary">
                <strong>{ep.verification_scope || '执行验收'}</strong>
                {verificationMeta ? <div>{verificationMeta}</div> : null}
                {ep.returned_at ? <div>回执时间 {ep.returned_at}</div> : null}
                {typeof ep.duration_seconds === 'number' && ep.duration_seconds > 0 ? (
                  <div>耗时 {ep.duration_seconds.toFixed(1)}s</div>
                ) : null}
                {ep.verification_status ? <div>验证状态 {ep.verification_status}</div> : null}
              </div>
            )}
            {(visibleChanges.length > 0 || visibleNewFiles.length > 0 || visibleDiff) && (
              <div className="exec-changes">
                <div className="exec-changes-header">
                  <span>变更摘要</span>
                  {ep.diffStat && (
                    <span className="exec-changes-meta">
                      {ep.verification_mode === 'router_return' ? '附带 Git 视图（非唯一验收依据）' : '已同步 Git 变更视图'}
                    </span>
                  )}
                </div>
                {visibleNewFiles.length > 0 && (
                  <div className="exec-new-files">
                    <span className="exec-section-label">新增文件</span>
                    <div className="exec-chip-row">
                      {visibleNewFiles.slice(0, 6).map((file) => (
                        <span key={file} className="exec-file-chip">{file}</span>
                      ))}
                    </div>
                  </div>
                )}
                {visibleChanges.length > 0 && (
                  <div className="exec-file-list">
                    {visibleChanges.slice(0, 8).map((change, ci) => (
                      <div key={`${change.file || 'change'}-${ci}`} className="exec-file-row">
                        <span className="exec-file-path">{change.file || '未命名变更'}</span>
                        <span className="exec-file-stat">{change.stat || ''}</span>
                      </div>
                    ))}
                  </div>
                )}
                {visibleDiff && (
                  <pre className="exec-diff-preview">{visibleDiff.slice(0, 1200)}</pre>
                )}
              </div>
            )}
            {(ep.liveLog?.length ?? 0) > 0 && (
              <div className="exec-live">
                <div className="exec-live-header">
                  <span>🖥 终端实况</span>
                  <span className={`exec-live-status ${ep.liveActive ? 'live-on' : 'live-off'}`}>
                    {ep.liveActive ? '● LIVE' : '○ 已停止'}
                  </span>
                  {ep.liveActive && <button className="exec-btn-sm" onClick={stopLiveLog}>停止</button>}
                </div>
                <div className="exec-live-scroll" style={{ maxHeight: 240, overflowY: 'auto', fontSize: 12, fontFamily: 'monospace' }}>
                  {ep.liveLog?.map((log, li) => (
                    <div key={li} className={`exec-live-line live-${log.type}`}>
                      <span className="live-ts">{log.ts}</span>
                      {log.type === 'intent' ? (
                        <>
                          <span className="live-icon">💭</span>
                          <span className="live-text">{log.intent}</span>
                          {log.file && <span className="live-file">{log.file}</span>}
                        </>
                      ) : (
                        <>
                          <span className="live-icon">📝</span>
                          <span className="live-text">{log.file}</span>
                          <span className="live-stat">{log.stat}</span>
                        </>
                      )}
                    </div>
                  ))}
                </div>
              </div>
            )}
          </div>
        )}
      </div>
    );
  }

  // 普通对话消息
  const assistantRoleLabel = (() => {
    if (msg.role !== 'assistant') return '';
    if (msg.route_bound === false && msg.designated_agent_name) {
      return `🎯 指派·${msg.designated_agent_name}`;
    }
    if (!msg.agent_id && msg.agent_name) {
      return `🎭 ${msg.agent_name}`;
    }
    return agentDisplayLabel(msg.agent_id || '');
  })();
  const roleLabel = msg.role === 'user' ? '大王 👑' : msg.role === 'assistant' ? assistantRoleLabel : '系统';
  const replyModelLabel = msg.role === 'assistant' ? (msg.model_label || msg.model_config || '').trim() : '';
  const intentActions = msg.role === 'assistant' ? getIntentActions(msg.intent || '') : [];
  const decisionOpts = msg.role === 'assistant' ? extractDecisionOptions(msg.content) : [];

  return (
    <>
      <div className="chat-role">
        {roleLabel}
        {msg.intent && intentLabel(msg.intent) && (
          <span className={`intent-tag intent-${msg.intent}`}>{intentLabel(msg.intent)}</span>
        )}
        {msg.role === 'assistant' && msg.route_bound === false && msg.designated_agent_name && (
          <span className="intent-tag">未 route</span>
        )}
      </div>
      {replyModelLabel && <div className="chat-model-line">当前模型：{replyModelLabel}</div>}
      {msg.role === 'assistant' && (
        <>
          <div className="chat-bubble" dangerouslySetInnerHTML={{ __html: renderMarkdown(msg.content || '') }} />
          <div className="msg-footer">
            <span className="aigc-tag">AI</span>
            <button
              className={`msg-speak-btn ${speakingIdx === index ? 'playing' : ''}`}
              onClick={() => speakMessage(msg.content || '', index, msg.agent_id)}
              title="朗读此回复"
            >
              <svg viewBox="0 0 24 24" width={14} height={14} fill="none" stroke="currentColor" strokeWidth={2}>
                <polygon points="11 5 6 9 2 9 2 15 6 15 11 19 11 5" />
                <path d="M15.54 8.46a5 5 0 0 1 0 7.07" />
              </svg>
            </button>
          </div>
        </>
      )}
      {msg.role !== 'assistant' && (
        <div className="chat-bubble-row">
          {msg.recallable && (
            <button className="recall-btn" onClick={() => recallMessage(index)} title="撤回此消息">↩ 撤回</button>
          )}
          <div className="chat-bubble">{msg.content}</div>
        </div>
      )}
      {msg.role === 'assistant' && (intentActions.length > 0 || decisionOpts.length > 0) && (
        <div className="chat-actions">
          {intentActions.map((act) => (
            <button
              key={act.id}
              className={`action-btn action-${act.type}`}
              onClick={() => executeAction(act)}
              disabled={chatLoading}
            >
              {act.icon} {act.label}
            </button>
          ))}
          {decisionOpts.map((opt) => (
            <button
              key={opt.id}
              className="action-btn action-reply"
              onClick={() => quickReplyOption(opt.label)}
              disabled={chatLoading}
            >
              {opt.label}
            </button>
          ))}
        </div>
      )}
    </>
  );
}
