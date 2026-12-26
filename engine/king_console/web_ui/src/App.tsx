/**
 * 硅炁控制台 — React 主应用
 * 从 Vue 3 app.js 迁移，功能等价
 */
import React from 'react';
import { useConsole } from './hooks/useConsole';
import { Routes, Route, Link, useLocation } from 'react-router-dom';
import { ChatMessage } from './components/ChatMessage';
import { DistillReviewPanel } from './components/DistillReviewPanel';
import { InboxStructuredBody } from './components/InboxStructuredBody';
import { SkyeyePanel } from './components/SkyeyePanel';
import { ObservabilityAuxCards } from './components/ObservabilityAuxCards';
import { NorthStarIndicator } from './components/NorthStarIndicator';
import { BigDipperChart } from './components/BigDipperChart';
import { EvolutionApprovalPanel } from './components/EvolutionApprovalPanel';
import PartyMeetingView from './components/PartyMeetingView';
import { VitalsDashboardPanel } from './components/VitalsDashboardPanel';
import { DriftProbePanel } from './components/DriftProbePanel';
import { FirewallPanel } from './components/FirewallPanel';
import { GovernanceHistoryPanel } from './components/GovernanceHistoryPanel';
import { GovernanceCenterPage } from './components/GovernanceCenterPage';
import { RoadDiseasePage } from './pages/RoadDiseasePage';
import type { KgGovernance, VitalsAlerts, DriftGovernance, FirewallVerdict } from './types';
import { inboxMessageTypeLabel, inboxSourceLabel } from './utils/inboxLabels';
import { initMarked, setupCopyCodeHandler } from './utils/markdown';
import { STATUS_LABELS, WELCOME_AGENT_IDS, formatWelcomeAgentChip } from './utils/constants';
import './styles/governance-modal.css';
import './styles/situational-awareness.css';

const GOVERNANCE_CHECK_GROUPS: { id: string; title: string; keys: string[] }[] = [
  {
    id: 'foundation',
    title: '基础巡检',
    keys: ['file_lines', 'session_memory', 'uncommitted_changes', 'test_server_health', 'log_health', 'db_health', 'disk_health'],
  },
  {
    id: 'sovereignty',
    title: '主权与链路',
    keys: ['agent_sovereignty', 'chain_completeness', 'pipeline_monitor_health', 'chain_continuity'],
  },
  {
    id: 'feedback',
    title: '反馈与扩展',
    keys: ['feedback_health', 'rule_conflicts', 'index_staleness', 'doc_registration', 'dformat_coverage'],
  },
];

type ChainAlertView = {
  groupKey: string;
  title: string;
  summary: string;
  rawHint: string;
  severity: string;
  chain: string;
  ts?: string;
};

function chainSeverityRank(severity?: string): number {
  if (severity === 'error') return 3;
  if (severity === 'warning') return 2;
  return 1;
}

function normalizeNodeType(nodeType?: string): string {
  const map: Record<string, string> = {
    event_start_node: '开始节点',
    event_end_node: '结束节点',
    text_input_node: '文本输入节点',
    image_input_node: '图片输入节点',
  };
  return map[nodeType || ''] || nodeType || '节点';
}

function pickMessageField(message: string, field: string): string {
  const match = new RegExp(`"${field}"\\s*:\\s*"([^"]+)"`).exec(message);
  return match?.[1] || '';
}

function pickNumberField(message: string, field: string): string {
  const match = new RegExp(`"${field}"\\s*:\\s*(\\d+)`).exec(message);
  return match?.[1] || '';
}

function describeChainAlert(alert: { chain?: string; message?: string; detail?: string; severity?: string; ts?: string }): ChainAlertView {
  const message = String(alert.message || alert.detail || '');
  const chain = alert.chain || '?';
  const severity = alert.severity || 'info';
  const compactRaw = message.length > 96 ? `${message.slice(0, 96)}...` : message;

  if (message.includes('node_io_snapshot')) {
    const nodeType = normalizeNodeType(pickMessageField(message, 'node_type'));
    return {
      groupKey: `node_io_snapshot:${chain}`,
      title: '节点输入快照',
      summary: `${chain} 正在记录 ${nodeType} 的输入数据，说明链路处于执行观测阶段。`,
      rawHint: compactRaw,
      severity,
      chain,
      ts: alert.ts,
    };
  }

  if (message.includes('canvas_engine_aligned')) {
    const edgeCount = pickNumberField(message, 'edge_count');
    const ruleCount = pickNumberField(message, 'rule_count');
    return {
      groupKey: `canvas_engine_aligned:${chain}`,
      title: '画布规则对齐',
      summary: `${chain} 已完成画布边和执行规则对齐${edgeCount || ruleCount ? `（边 ${edgeCount || '0'} / 规则 ${ruleCount || '0'}）` : ''}。`,
      rawHint: compactRaw,
      severity,
      chain,
      ts: alert.ts,
    };
  }

  if (message.includes('cross_chain')) {
    return {
      groupKey: `cross_chain:${chain}`,
      title: '跨链联动',
      summary: `${chain} 检测到跨链协同事件，表示多条链路之间存在关联影响。`,
      rawHint: compactRaw,
      severity,
      chain,
      ts: alert.ts,
    };
  }

  if (/timeout|超时/i.test(message)) {
    return {
      groupKey: `timeout:${chain}`,
      title: '执行超时',
      summary: `${chain} 出现处理超时，通常意味着当前步骤耗时过长或卡住。`,
      rawHint: compactRaw,
      severity,
      chain,
      ts: alert.ts,
    };
  }

  if (/retry|重试/i.test(message)) {
    return {
      groupKey: `retry:${chain}`,
      title: '自动重试',
      summary: `${chain} 触发了自动重试，说明前一轮执行未一次成功。`,
      rawHint: compactRaw,
      severity,
      chain,
      ts: alert.ts,
    };
  }

  if (/queue|积压|堆积/i.test(message)) {
    return {
      groupKey: `queue:${chain}`,
      title: '队列积压',
      summary: `${chain} 出现队列堆积迹象，后续处理可能会变慢。`,
      rawHint: compactRaw,
      severity,
      chain,
      ts: alert.ts,
    };
  }

  if (severity === 'error') {
    return {
      groupKey: `error:${chain}`,
      title: '执行错误',
      summary: `${chain} 出现明确错误，需要关注该链路最近一次执行。`,
      rawHint: compactRaw,
      severity,
      chain,
      ts: alert.ts,
    };
  }

  if (severity === 'warning') {
    return {
      groupKey: `warning:${chain}`,
      title: '风险提示',
      summary: `${chain} 出现预警信号，建议查看该链路最近运行情况。`,
      rawHint: compactRaw,
      severity,
      chain,
      ts: alert.ts,
    };
  }

  return {
    groupKey: `info:${chain}`,
    title: '运行事件',
    summary: `${chain} 记录了一条运行中的观测事件，目前更像状态播报，不一定代表异常。`,
    rawHint: compactRaw,
    severity,
    chain,
    ts: alert.ts,
  };
}

export function App() {
  const location = useLocation();
  const ctx = useConsole();
  const [webRouteTarget, setWebRouteTarget] = React.useState('hei-xiong-jing');
  const [settingsTab, setSettingsTab] = React.useState<'overview' | 'distill' | 'control' | 'runtime' | 'situational'>('overview');
  const [inboxTab, setInboxTab] = React.useState<'pending' | 'ai_inbox' | 'tasks' | 'party'>('pending');
  const [showGovDropdown, setShowGovDropdown] = React.useState(false);
  const translateStatus = React.useCallback((value?: string) => {
    const key = String(value || '').trim().toLowerCase();
    return STATUS_LABELS[key] || value || '未知';
  }, []);
  const governanceCheckEntries = React.useMemo(
    () =>
      Object.entries(ctx.governance.checks || {}).sort(([left], [right]) =>
        String(ctx.checkLabel(left)).localeCompare(String(ctx.checkLabel(right)), 'zh-CN')
      ),
    [ctx.governance.checks, ctx.checkLabel]
  );
  const governanceCheckGroups = React.useMemo(() => {
    const grouped = GOVERNANCE_CHECK_GROUPS.map((group) => ({
      ...group,
      entries: governanceCheckEntries.filter(([key]) => group.keys.includes(key)),
    })).filter((group) => group.entries.length > 0);

    const knownKeys = new Set(grouped.flatMap((group) => group.entries.map(([key]) => key)));
    const otherEntries = governanceCheckEntries.filter(([key]) => !knownKeys.has(key));
    if (otherEntries.length > 0) {
      grouped.push({ id: 'other', title: '其他检查', keys: [], entries: otherEntries });
    }
    return grouped;
  }, [governanceCheckEntries]);
  const chainAlertGroups = React.useMemo(() => {
    const groups = new Map<
      string,
      {
        title: string;
        summary: string;
        rawHint: string;
        severity: string;
        count: number;
        latestTs?: string;
        chains: Set<string>;
      }
    >();

    ctx.chainAlerts.slice(0, 20).forEach((alert) => {
      const view = describeChainAlert(alert);
      const existing = groups.get(view.groupKey);
      if (existing) {
        existing.count += 1;
        existing.chains.add(view.chain);
        if ((view.ts || '') > (existing.latestTs || '')) existing.latestTs = view.ts;
        if (chainSeverityRank(view.severity) > chainSeverityRank(existing.severity)) existing.severity = view.severity;
        return;
      }
      groups.set(view.groupKey, {
        title: view.title,
        summary: view.summary,
        rawHint: view.rawHint,
        severity: view.severity,
        count: 1,
        latestTs: view.ts,
        chains: new Set([view.chain]),
      });
    });

    return Array.from(groups.values()).sort((left, right) => {
      const severityDiff = chainSeverityRank(right.severity) - chainSeverityRank(left.severity);
      if (severityDiff !== 0) return severityDiff;
      return String(right.latestTs || '').localeCompare(String(left.latestTs || ''));
    });
  }, [ctx.chainAlerts]);
  const routerControlPlane = ctx.agentRouterRuntime?.control_plane || ctx.agentRouterStatus?.control_plane;
  const routerPacket = ctx.agentRouterRuntime || ctx.agentRouterStatus;
  const routerGate = String(ctx.agentRouterRuntime?.gate || ctx.agentRouterStatus?.gate || 'idle');
  const routerActorIdentity = (routerPacket?.actor_identity || {}) as {
    posture?: string;
    agent_name?: string | null;
    agent_self?: string | null;
    activation_id?: string | null;
    is_fallback_projection?: boolean;
    source?: string;
  };
  const routerExecutionGuard = (routerPacket?.execution_guard || {}) as {
    allow_execute?: boolean;
    reason?: string;
    governance_stage?: string;
  };
  const routerGovernancePending = ((routerPacket?.governance_pending || {}) as { required?: string[] }).required || [];
  const routerReconEvidence = (routerPacket?.recon_evidence || {}) as {
    status?: string;
    tools?: string[];
    commands_hint?: string[];
  };
  const routerRouteChain = (routerPacket?.route_chain || {}) as {
    owner?: string;
    collaborators?: string[];
    audit_only?: string[];
    mode?: string;
  };
  const routerAgentName =
    String(
      routerActorIdentity.agent_name ||
        ctx.agentRouterRuntime?.name ||
        ctx.agentRouterRuntime?.current_agent_name ||
        ctx.agentRouterStatus?.current_agent_name ||
        ''
    ) || '待命';
  const routerAgentSelf =
    String(
      routerActorIdentity.agent_self ||
        ctx.agentRouterRuntime?.current_agent_self ||
        ctx.agentRouterStatus?.current_agent_self ||
        ''
    ).trim();
  const routerAgentLabel = routerAgentSelf ? `${routerAgentName}（${routerAgentSelf}）` : routerAgentName;
  const routerActorPosture = String(routerActorIdentity.posture || routerGate || 'idle');
  const routerActivationLabel =
    String(routerActorIdentity.activation_id || routerPacket?.current_activation_id || '').trim() || '无';
  const routerExecutionLabel = routerExecutionGuard.allow_execute ? '允许执行' : '禁止执行';
  const routerExecutionReason = String(routerExecutionGuard.reason || '').trim() || 'route_required';
  const routerGovernanceStage = String(routerPacket?.governance_stage || routerExecutionGuard.governance_stage || 'clear');
  const routerDetailFile = String(routerPacket?.detail_file || '').trim();
  const routerHookFile = String(routerPacket?.hook_results_file || '').trim();
  const routerHostLabel = routerControlPlane?.current_host?.host_name || 'Cursor';
  const routerTransitionReason = String(routerControlPlane?.last_transition?.reason || '').trim();
  const routerHostAdapters = React.useMemo(
    () =>
      Object.values(
        (ctx.agentRouterRuntime?.host_adapters ||
          ctx.agentRouterStatus?.host_adapters ||
          {}) as Record<string, { host_id: string; host_name: string; available?: boolean; status?: string; capabilities?: string[] }>
      ),
    [ctx.agentRouterRuntime, ctx.agentRouterStatus]
  );
  const routerRecentTransitions = routerControlPlane?.recent_transitions || [];
  const routerStatsMap = React.useMemo(
    () =>
      new Map(
        (ctx.agentRouterStats || []).map((item: { agent_id: string; count?: number; avg_duration?: number }) => [
          item.agent_id,
          item,
        ])
      ),
    [ctx.agentRouterStats]
  );
  const routerAgents =
    ctx.agentRouterList && ctx.agentRouterList.length > 0
      ? ctx.agentRouterList
      : WELCOME_AGENT_IDS.map((agent_id) => ({
          agent_id,
          name: formatWelcomeAgentChip(agent_id),
          status: 'ready',
        }));
  const routerFallbackLevel = String(routerControlPlane?.fallback_level || 'none');
  const routerFallbackPending = !!routerControlPlane?.fallback_pending;
  const routerMemoryLabel =
    ctx.memoryBus?.utilization != null ? `${Math.round(ctx.memoryBus.utilization * 100)}%` : '未采集';
  const routerValidationLabel =
    ctx.execPanel.return_status || ctx.execPanel.verification_status || ctx.execPanel.final_status || '待执行';
  const displayContract = ctx.agentRouterDisplayContract;
  const displayContractOk = displayContract?.ok !== false;
  const displayContractSummary = displayContract
    ? (() => {
        const nativeEvents = Number(displayContract.native_route_events || 0);
        if (nativeEvents < 3) {
          return `预热中（native样本 ${nativeEvents}/3）`;
        }
        return `self覆盖 ${displayContract.native_route_self_coverage_pct ?? '?'}% · display覆盖 ${displayContract.native_route_display_coverage_pct ?? '?'}%`;
      })()
    : '未采集';
  const welcomeDisplay = ctx.welcomeDisplayState;
  const renderableChatHistory = welcomeDisplay.feedMessages;
  const hasWelcomeState = welcomeDisplay.hasWelcomeState;
  const settingsSystemLabel = [
    ctx.daemonAlive ? '守护在线' : '守护离线',
    ctx.mainAlive ? '测试在线' : '测试离线',
    ctx.prodAlive === null ? null : ctx.prodAlive ? '生产在线' : '生产离线',
  ]
    .filter(Boolean)
    .join(' / ');
  const settingsPolicyCount = Object.keys(ctx.config.policy_rules_summary || {}).length;
  const settingsReadyLabel = ctx.configOk ? '已保存' : '运行中';
  const settingsConsoleReady = ctx.daemonAlive && ctx.mainAlive;
  const showWelcomeDebug = React.useMemo(() => {
    if (typeof window === 'undefined') return false;
    try {
      const search = new URLSearchParams(window.location.search);
      return search.get('debugWelcome') === '1' || localStorage.getItem('kc_debug_welcome') === '1';
    } catch {
      return false;
    }
  }, []);
  /** 空会话欢迎改挂到底部输入栈的稳定绘制层，避免真实 Chrome 窗口上方空白区出现“算出来但没画出来” */
  const showWelcomeDock = welcomeDisplay.showWelcomeDock;
  const kingWelcomeInner = (
    <>
      <div className="welcome-hero">
        <div className="welcome-icon" aria-hidden>
          <svg className="welcome-emblem" width="72" height="72" viewBox="0 0 100 100" role="img" aria-label="硅炁">
            <circle cx="50" cy="50" r="50" fill="var(--party-red, #C41E3A)" />
            <circle cx="50" cy="50" r="43" fill="none" stroke="var(--party-gold, #D4A017)" strokeWidth="3" />
            <text x="50" y="68" textAnchor="middle" fontSize="50" fill="var(--party-gold, #D4A017)">
              ★
            </text>
          </svg>
        </div>
        <div className="welcome-title">你好，大王</div>
        <div className="welcome-sub">硅炁街道委员会 · 15位小妖怪智能体为您服务</div>
      </div>
      <div className="welcome-agents">
        {WELCOME_AGENT_IDS.map((id) => (
          <span
            key={id}
            className={`wa-chip ${id === 'liu-yi-fei' || id === 'chuan-shan-jia' ? 'wa-chip-idle' : ''}`}
          >
            {formatWelcomeAgentChip(id)}
          </span>
        ))}
      </div>
      <div className="welcome-epev" title="与 CLI gate→route→return 一致；Plan 仅心智层，不替代 gate">
        <strong>开始方式（EPEV）</strong>：Explore → Plan → Execute → Verify；凡进工具链须先 <code>gate</code>，再{' '}
        <code>route</code>。
      </div>
      {ctx.governance.score > 0 && (
        <div className="welcome-status">
          <span className="ws-item">
            <span className={`ws-dot ${ctx.scoreClass}`} />
            治理 <strong>{ctx.governance.score}/100</strong>
          </span>
          <span className="ws-sep">·</span>
          <span className="ws-item">
            <span className={`ws-dot ${ctx.daemonAlive ? 'score-good' : 'score-bad'}`} />
            守护进程 <strong>{ctx.daemonAlive ? '运行中' : '离线'}</strong>
          </span>
          <span className="ws-sep">·</span>
          <span className="ws-item">
            <span className={`ws-dot ${ctx.mainAlive ? 'score-good' : 'score-bad'}`} />
            测试服务器 <strong>{ctx.mainAlive ? '在线' : '离线'}</strong>
          </span>
          {ctx.prodAlive !== null && (
            <>
              <span className="ws-sep">·</span>
              <span className="ws-item">
                <span className={`ws-dot ${ctx.prodAlive ? 'score-good' : 'score-bad'}`} />
                生产服务器 <strong>{ctx.prodAlive ? '在线' : '离线'}</strong>
              </span>
            </>
          )}
        </div>
      )}
    </>
  );

  React.useEffect(() => {
    initMarked();
    setupCopyCodeHandler();
  }, []);

  // 治理中心独立页面路由
  if (location.pathname === '/governance' || location.pathname.startsWith('/governance')) {
    return <GovernanceCenterPage />;
  }

  // 道路病害治理页面（治理中心下 /archive/road）
  if (location.pathname.startsWith('/archive/road')) {
    return <RoadDiseasePage />;
  }

  return (
    <>
      <header className="topbar">
        <div className="topbar-left">
          <span className="crown party-emblem-topbar">
            <svg width="24" height="24" viewBox="0 0 100 100">
              <circle cx="50" cy="50" r="50" fill="var(--party-red)"/>
              <circle cx="50" cy="50" r="43" fill="none" stroke="var(--party-gold)" strokeWidth="3"/>
              <text x="50" y="68" textAnchor="middle" fontSize="50" fill="var(--party-gold)">★</text>
            </svg>
          </span>
          <h1>硅炁街道委员会</h1>
        </div>
        <div className="topbar-right">
          {!ctx.bootstrapHydrated && !ctx.bootstrapError ? (
            <span className="status-pill dead" title="正在请求 /api/console/bootstrap">
              状态载入中…
            </span>
          ) : ctx.bootstrapError ? (
            <span
              className="status-pill dead"
              title={`/api/console/bootstrap 失败：${ctx.bootstrapError}。请确认 8099 进程已启动且本页同源访问。`}
            >
              控制台未连接
            </span>
          ) : (
            <>
              <span className={`status-pill ${ctx.daemonAlive ? 'alive' : 'dead'}`}>
                守护进程 {translateStatus(ctx.status.daemon?.status)}
              </span>
              <span className={`status-pill ${ctx.mainAlive ? 'alive' : 'dead'}`}>
                测试服务器 {translateStatus(ctx.status.main_service?.status)}
              </span>
              {ctx.prodAlive !== null && (
                <span className={`status-pill ${ctx.prodAlive ? 'alive' : 'dead'}`}>
                  生产服务器 {translateStatus(ctx.status.production_service?.status)}
                </span>
              )}
            </>
          )}
          <button className="topbar-btn" onClick={() => ctx.setShowInboxModal(true)} title="收件箱 & 任务">
            📬
            {ctx.pendingInboxCount > 0 && (
              <span className="topbar-badge">{ctx.pendingInboxCount}</span>
            )}
          </button>
          <select
            className="topbar-select"
            value={ctx.speakLevel}
            onChange={(e) => ctx.setSpeakLevel(e.target.value)}
            title="朗读详细度"
          >
            <option value="off">🔇 关闭朗读</option>
            <option value="briefing">🔊 仅简报</option>
            <option value="briefing_steps">📢 简报+步骤</option>
          </select>
          <button className="topbar-btn" onClick={() => ctx.setShowSettingsModal(true)} title="设置">
            ⚙️
          </button>
          <span className="time-label">{ctx.clock}</span>
        </div>
      </header>

      <main className={`main-chat ${showWelcomeDock ? 'main-chat--welcome' : ''}`}>
        <div className="ai-notice">本对话由 AI 智能体提供服务，内容仅供参考</div>
        {showWelcomeDock ? (
          <section className="welcome-stage" aria-label="欢迎">
            <div className="welcome-feed-wrap">
              <div className="data-card welcome-feed-card">{kingWelcomeInner}</div>
            </div>
          </section>
        ) : null}
        <div
          className={`chat-screen ${ctx.chatExpanded ? 'chat-expanded' : ''} ${showWelcomeDock ? 'chat-screen-after-welcome' : ''}`}
          ref={ctx.chatScreenRef}
          style={
            ctx.chatExpanded && ctx.chatDragPos
              ? { left: ctx.chatDragPos.x + 'px', top: ctx.chatDragPos.y + 'px' }
              : undefined
          }
        >
          {ctx.chatExpanded && (
            <div className="chat-toolbar" onMouseDown={ctx.startChatDrag}>
              <button className="chat-toolbar-btn" onClick={ctx.toggleChatExpand} title="收起">
                ⬇️ 收起
              </button>
            </div>
          )}
          <div className={`chat-box ${hasWelcomeState ? 'is-welcome' : 'has-chat'}`}>
            {!hasWelcomeState ? (
              <div className="chat-messages">
                {!(ctx.chatHistory.some((msg) => msg.role === 'execution')) && (ctx.execPanel.active || ctx.execPanel.final_status) && (
                  <div className="chat-msg chat-card chat-execution-dock">
                    <ChatMessage
                      msg={{ role: 'execution' }}
                      index={-1}
                      renderMarkdown={ctx.renderMarkdown}
                      intentLabel={ctx.intentLabel}
                      agentDisplayLabel={ctx.agentDisplayLabel}
                      routeAgentLabel={ctx.routeAgentLabel}
                      getIntentActions={ctx.getIntentActions}
                      extractDecisionOptions={ctx.extractDecisionOptions}
                      executeAction={ctx.executeAction}
                      quickReplyOption={ctx.quickReplyOption}
                      speakMessage={ctx.speakMessage}
                      recallMessage={ctx.recallMessage}
                      chatLoading={ctx.chatLoading}
                      speakingIdx={ctx.speakingIdx}
                      toggleCardDetailOpen={ctx.toggleCardDetailOpen}
                      toggleCardToolsOpen={ctx.toggleCardToolsOpen}
                      confirmThinking={ctx.confirmThinking}
                      rejectThinking={ctx.rejectThinking}
                      governance={ctx.governance}
                      status={ctx.status}
                      memoryBus={ctx.memoryBus}
                      daemonAlive={ctx.daemonAlive}
                      mainAlive={ctx.mainAlive}
                      scoreClass={ctx.scoreClass}
                      miniRingDash={ctx.miniRingDash}
                      checkLabel={ctx.checkLabel}
                      dimLabel={ctx.dimLabel}
                      moduleLabel={ctx.moduleLabel}
                      skillDimLabel={ctx.skillDimLabel}
                      fetchAll={ctx.fetchAll}
                      setShowGovDetailModal={ctx.setShowGovDetailModal}
                      execPanel={ctx.execPanel}
                      toggleExecPanel={ctx.toggleExecPanel}
                      execProgressBar={ctx.execProgressBar}
                      truncateStep={ctx.truncateStep}
                      cleanDiff={ctx.cleanDiff}
                      formatStepTime={ctx.formatStepTime}
                      confirmExecution={ctx.confirmExecution}
                      rejectExecution={ctx.rejectExecution}
                      takeoverExecution={ctx.takeoverExecution}
                      redispatchLastAsIde={ctx.redispatchLastAsIde}
                      startLiveLog={ctx.startLiveLog}
                      stopLiveLog={ctx.stopLiveLog}
                    />
                  </div>
                )}
                {renderableChatHistory.map((msg, i) => (
                  <div
                    key={i}
                    className={`chat-msg ${msg.role === 'card' ? 'chat-card' : 'chat-' + msg.role}`}
                  >
                    <ChatMessage
                      msg={msg}
                      index={i}
                      renderMarkdown={ctx.renderMarkdown}
                      intentLabel={ctx.intentLabel}
                      agentDisplayLabel={ctx.agentDisplayLabel}
                      routeAgentLabel={ctx.routeAgentLabel}
                      getIntentActions={ctx.getIntentActions}
                      extractDecisionOptions={ctx.extractDecisionOptions}
                      executeAction={ctx.executeAction}
                      quickReplyOption={ctx.quickReplyOption}
                      speakMessage={ctx.speakMessage}
                      recallMessage={ctx.recallMessage}
                      chatLoading={ctx.chatLoading}
                      speakingIdx={ctx.speakingIdx}
                      toggleCardDetailOpen={ctx.toggleCardDetailOpen}
                      toggleCardToolsOpen={ctx.toggleCardToolsOpen}
                      confirmThinking={ctx.confirmThinking}
                      rejectThinking={ctx.rejectThinking}
                      governance={ctx.governance}
                      status={ctx.status}
                      memoryBus={ctx.memoryBus}
                      daemonAlive={ctx.daemonAlive}
                      mainAlive={ctx.mainAlive}
                      scoreClass={ctx.scoreClass}
                      miniRingDash={ctx.miniRingDash}
                      checkLabel={ctx.checkLabel}
                      dimLabel={ctx.dimLabel}
                      moduleLabel={ctx.moduleLabel}
                      skillDimLabel={ctx.skillDimLabel}
                      fetchAll={ctx.fetchAll}
                      setShowGovDetailModal={ctx.setShowGovDetailModal}
                      execPanel={ctx.execPanel}
                      toggleExecPanel={ctx.toggleExecPanel}
                      execProgressBar={ctx.execProgressBar}
                      truncateStep={ctx.truncateStep}
                      cleanDiff={ctx.cleanDiff}
                      formatStepTime={ctx.formatStepTime}
                      confirmExecution={ctx.confirmExecution}
                      rejectExecution={ctx.rejectExecution}
                      takeoverExecution={ctx.takeoverExecution}
                      redispatchLastAsIde={ctx.redispatchLastAsIde}
                      startLiveLog={ctx.startLiveLog}
                      stopLiveLog={ctx.stopLiveLog}
                    />
                  </div>
                ))}
              </div>
            ) : welcomeDisplay.showWelcomeInline ? (
              <div className="chat-messages is-welcome-feed">
                <div className="chat-msg chat-card welcome-feed-wrap">
                  <div className="data-card welcome-feed-card">{kingWelcomeInner}</div>
                </div>
              </div>
            ) : null}

            {ctx.showChainOverview && ctx.chainOverview && (
              <div className="modal-overlay" onClick={() => ctx.setShowChainOverview(false)}>
                <div className="modal modal-chain-overview" style={{ maxWidth: 600 }} onClick={(e) => e.stopPropagation()}>
                  <div className="dc-head" style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                    <span className="dc-section-title">🔗 链路总览</span>
                    <span className={`dc-health-badge ${ctx.chainOverview.health?.overall}`}>
                      {ctx.chainOverview.health?.overall === 'healthy' ? '✅ 健康' : '⚠️ 异常'}
                    </span>
                    <button className="dc-btn" onClick={() => ctx.fetchChainOverview()} title="刷新" style={{ marginLeft: 'auto' }}>🔄</button>
                    <button className="dc-btn" onClick={() => ctx.setShowChainOverview(false)}>✕</button>
                  </div>
                  <div className="chain-grid">
                    {(ctx.chainOverview.m_chains || []).map((m: any) => (
                      <div key={m.chain} className={`chain-card ${m.alert_count > 0 ? 'chain-alert' : ''}`}>
                        <div className="chain-id">{m.chain}</div>
                        <div className="chain-name">{m.name}</div>
                        <div className={`chain-count ${m.severity_max || ''}`}>{m.alert_count}</div>
                        {m.last_alert && <div className="chain-time">{ctx.formatTime(m.last_alert)}</div>}
                      </div>
                    ))}
                  </div>
                  {ctx.chainOverview.alert_trend?.length ? (
                    <div className="chain-trend">
                      <div className="dc-section-title">📊 告警趋势（近7天）</div>
                      <div className="trend-bars">
                        {ctx.chainOverview.alert_trend.map((t: any) => (
                          <div key={t.date} className="trend-bar-wrap">
                            <div className="trend-bar" style={{ height: Math.max(4, Math.min(60, t.count * 3)) + 'px' }} />
                            <div className="trend-label">{t.date.slice(5)}</div>
                            <div className="trend-count">{t.count}</div>
                          </div>
                        ))}
                      </div>
                    </div>
                  ) : null}
                  {ctx.chainAlerts.length > 0 ? (
                    <div className="chain-alerts-live">
                      <div className="dc-section-title">📡 实时告警</div>
                      <div className="alert-help-text">已转成中文摘要展示；其中“运行事件”更多是链路观测，不一定代表故障。</div>
                      {chainAlertGroups.slice(0, 8).map((group, i: number) => (
                        <div key={`${group.title}-${i}`} className={`alert-group-card ${group.severity || ''}`}>
                          <div className="alert-group-head">
                            <span className="alert-group-title">{group.title}</span>
                            <span className="alert-group-meta">
                              {Array.from(group.chains).join('、')} · {group.count} 条
                            </span>
                            {group.latestTs && <span className="alert-time">{ctx.formatTime(group.latestTs)}</span>}
                          </div>
                          <div className="alert-group-summary">{group.summary}</div>
                          <div className="alert-group-raw">示例: {group.rawHint}</div>
                        </div>
                      ))}
                    </div>
                  ) : null}
                </div>
              </div>
            )}

            <div className="chat-input-sticky">
              {showWelcomeDebug ? (
                <div className="welcome-debug-bar welcome-debug-bar--dock" role="note">
                  <span>mode={welcomeDisplay.mode}</span>
                  <span>reason={welcomeDisplay.reason}</span>
                  <span>hydrated={String(ctx.chatHistoryHydrated)}</span>
                  <span>expanded={String(ctx.chatExpanded)}</span>
                  <span>loading={String(ctx.chatLoading)}</span>
                  <span>exec={String(Boolean(ctx.execPanel.active || ctx.execPanel.final_status))}</span>
                  <span>session={ctx.currentSessionId ? 'bound' : 'empty'}</span>
                  <span>history={ctx.chatHistory.length}</span>
                  <span>feed={welcomeDisplay.feedMessages.length}</span>
                  <span>blockers={welcomeDisplay.blockerLabels.join(', ') || 'none'}</span>
                </div>
              ) : null}
              <div className="chat-session-bar">
                <span className="chat-session-label">会话</span>
                <select
                  className="chat-session-select"
                  title="切换已保存会话"
                  value={ctx.currentSessionId || ''}
                  onChange={(e) => {
                    const v = e.target.value;
                    if (!v) {
                      ctx.clearChat();
                      void ctx.refreshChatSessions();
                      return;
                    }
                    void ctx.switchToChatSession(v);
                  }}
                >
                  <option value="">（无绑定 · 清空后首条消息落库）</option>
                  {ctx.currentSessionId &&
                    !ctx.chatSessionsList.some((s) => s.id === ctx.currentSessionId) && (
                      <option value={ctx.currentSessionId}>
                        当前 ·{' '}
                        {ctx.currentSessionId.length > 36
                          ? `${ctx.currentSessionId.slice(0, 36)}…`
                          : ctx.currentSessionId}
                      </option>
                    )}
                  {ctx.chatSessionsList.map((s) => (
                    <option key={s.id} value={s.id}>
                      {(s.title || s.id).length > 42
                        ? `${(s.title || s.id).slice(0, 42)}…`
                        : s.title || s.id}
                      {typeof s.message_count === 'number' ? ` · ${s.message_count}条` : ''}
                    </option>
                  ))}
                </select>
                <button
                  type="button"
                  className="chat-session-btn"
                  onClick={() => ctx.createNewChatSession()}
                  title="新建会话（首条消息写入新 session）"
                >
                  ＋新对话
                </button>
                <button
                  type="button"
                  className="chat-session-btn chat-session-btn-icon"
                  onClick={() => void ctx.refreshChatSessions()}
                  title="刷新会话列表"
                >
                  🔄
                </button>
              </div>
              <div className="quickbar">
                <div className="qb-menu-wrap">
                  <button
                    className="qb-pill qb-trigger"
                    onClick={() => ctx.setShowQuickMenu(!ctx.showQuickMenu)}
                  >
                    <span className="qb-icon">💬</span>快捷提问
                    <span className={`qb-arrow ${ctx.showQuickMenu ? 'open' : ''}`}>▲</span>
                  </button>
                  {ctx.showQuickMenu && (
                    <div className="qb-dropdown">
                      {ctx.quickActions.map((qa) => (
                        <button
                          key={qa.id}
                          className="qbd-item"
                          onClick={() => {
                            ctx.quickAsk(qa.question);
                            ctx.setShowQuickMenu(false);
                          }}
                        >
                          <span className="qbd-icon">{qa.icon}</span>
                          <span className="qbd-text">
                            <span className="qbd-name">{qa.name}</span>
                            <span className="qbd-desc">{qa.desc}</span>
                          </span>
                        </button>
                      ))}
                    </div>
                  )}
                </div>
                <span className="qb-sep" />
                {ctx.chainOverview && (
                  <div
                    className={`qb-pill qb-data qb-chain ${ctx.chainOverview.health?.overall === 'healthy' ? '' : 'qb-chain-warn'}`}
                    onClick={() => ctx.setShowChainOverview(!ctx.showChainOverview)}
                    title="链路总览"
                  >
                    <span className="qb-icon">🔗</span>链路
                    <span className={`qb-chain-dot ${ctx.chainOverview.health?.overall || ''}`} />
                  </div>
                )}
                <div
                  className="qb-pill qb-data"
                  onMouseEnter={() => ctx.setTbHover('governance')}
                  onMouseLeave={() => ctx.setTbHover('')}
                  onClick={() => ctx.setShowGovDetailModal(true)}
                  title="查看治理健康详情"
                >
                  <span className="qb-icon">🏥</span>健康分
                  {ctx.tbHover === 'governance' && (
                    <div className="qb-popup">
                      <div className="qbp-title">治理健康分</div>
                      <div className={`qbp-score ${ctx.scoreClass}`}>
                        {ctx.governance.score}<small>/{ctx.governance.max_score}</small>
                      </div>
                      <div className="qbp-hint">点击打开治理弹窗</div>
                    </div>
                  )}
                </div>
                <div
                  className="qb-pill qb-data"
                  onMouseEnter={() => ctx.setTbHover('govnav')}
                  onMouseLeave={() => ctx.setTbHover('')}
                  onClick={() => setShowGovDropdown(!showGovDropdown)}
                  title="治理中心导航"
                  style={{ position: 'relative' }}
                >
                  <span className="qb-icon">🏛️</span>治理中心
                  {(ctx.tbHover === 'govnav' || showGovDropdown) && (
                    <div
                      className="qb-popup"
                      onClick={(e) => e.stopPropagation()}
                      style={{ minWidth: 160 }}
                    >
                      <div className="qbp-title">治理中心</div>
                      <Link
                        to="/archive/disease"
                        style={{ display: 'block', padding: '6px 10px', color: 'inherit', textDecoration: 'none', fontSize: 13 }}
                        onClick={() => setShowGovDropdown(false)}
                      >
                        🦠 病害档案
                      </Link>
                      <Link
                        to="/archive/road"
                        style={{ display: 'block', padding: '6px 10px', color: 'inherit', textDecoration: 'none', fontSize: 13 }}
                        onClick={() => setShowGovDropdown(false)}
                      >
                        道路病害治理
                      </Link>
                    </div>
                  )}
                </div>
                <div
                  className="qb-pill qb-data"
                  onMouseEnter={() => ctx.setTbHover('status')}
                  onMouseLeave={() => ctx.setTbHover('')}
                  onClick={() => ctx.insertCard('status')}
                  title="插入系统状态卡片"
                >
                  <span className="qb-icon">📊</span>状态
                  {ctx.tbHover === 'status' && (
                    <div className="qb-popup">
                      <div className="qbp-title">系统状态</div>
                      <div className="qbp-row">
                        <span>守护进程</span>
                        <strong
                          style={{
                            color: ctx.daemonAlive ? 'var(--green)' : 'var(--red)',
                          }}
                        >
                          {translateStatus(ctx.status.daemon?.status)}
                        </strong>
                      </div>
                      <div className="qbp-hint">点击插入数据卡片</div>
                    </div>
                  )}
                </div>
                {ctx.chatHistory.length > 0 && (
                  <button
                    className="qb-pill qb-danger"
                    onClick={ctx.clearChat}
                    title="清空对话"
                  >
                    <span className="qb-icon">🗑</span>清空
                  </button>
                )}
              </div>

              {ctx.mentionedAgents.length > 0 && (
                <div className="mention-tags">
                  {ctx.mentionedAgents.map((mid) => (
                    <span key={mid} className="mention-tag">
                      {ctx.agentDisplayLabel(mid)}
                      <button className="mention-tag-x" onClick={() => ctx.removeMention(mid)}>
                        &times;
                      </button>
                    </span>
                  ))}
                </div>
              )}

              {ctx.showSlashMenu && (
                <div className="slash-menu">
                  {ctx.filteredSlashCommands.map((cmd) => (
                    <div
                      key={cmd.id}
                      className="slash-item"
                      onClick={() => ctx.applySlashCommand(cmd)}
                    >
                      <span className="slash-cmd">{cmd.label}</span>
                      <span className="slash-desc">{cmd.desc}</span>
                    </div>
                  ))}
                  {ctx.filteredSlashCommands.length === 0 && (
                    <div className="slash-item slash-empty">无匹配指令</div>
                  )}
                </div>
              )}

              {ctx.showMentionMenu && (
                <div className="mention-menu">
                  <div className="mention-menu-title">@ 选择智能体</div>
                  {ctx.mentionableAgents.map((ag) => (
                    <div
                      key={ag.id}
                      className="mention-menu-item"
                      onClick={() => ctx.addMention(ag.id)}
                    >
                      <span className="mm-emoji">{ag.emoji}</span>
                      <span className="mm-name">{ag.name}</span>
                    </div>
                  ))}
                  {ctx.mentionableAgents.length === 0 && (
                    <div className="mention-menu-empty">已全部圈选</div>
                  )}
                </div>
              )}

              <div className="chat-input-wrap">
                <div className="chat-input-toolbar">
                  <div className="chat-input-toolbar-left">
                    <div className="model-picker-wrap">
                      <button
                        className={`model-picker-trigger ${ctx.showModelMenu ? 'open' : ''}`}
                        onClick={() => ctx.setShowModelMenu(!ctx.showModelMenu)}
                        type="button"
                        title={ctx.currentLlmLabel || '选择模型'}
                      >
                        <span className="model-picker-prefix">模型</span>
                        <span className="model-picker-value">{ctx.currentLlmLabel}</span>
                        <span className={`qb-arrow ${ctx.showModelMenu ? 'open' : ''}`}>▲</span>
                      </button>
                      {ctx.showModelMenu && (
                        <div className="model-picker-dropdown">
                          <div className="model-picker-title">按编程能力排序</div>
                          <div className="model-picker-subtitle">选择 API 配置中心中的 LLM 卡片</div>
                          <div className="model-picker-list">
                            {ctx.llmPickerOptions.map((item, index) => (
                              <button
                                key={item.config_id}
                                type="button"
                                className={`model-picker-item ${ctx.selectedLlmConfigId === item.config_id ? 'selected' : ''}`}
                                onClick={() => ctx.selectLlmConfig(item.config_id)}
                              >
                                <span className="model-picker-rank">#{index + 1}</span>
                                <span className="model-picker-main">
                                  <span className="model-picker-name">{item.name}</span>
                                  <span className="model-picker-meta">{item.default_model}</span>
                                </span>
                                <span className="model-picker-hint">{item.capabilityHint}</span>
                              </button>
                            ))}
                          </div>
                        </div>
                      )}
                    </div>
                    <button
                      className={`model-probe-trigger ${ctx.llmProbeLoading ? 'loading' : ''}`}
                      onClick={() => ctx.probeCurrentModel()}
                      type="button"
                      disabled={!ctx.selectedLlmConfigId || ctx.llmProbeLoading || ctx.chatLoading}
                      title="只读探针，不走门禁"
                    >
                      {ctx.llmProbeLoading ? '验模型中…' : '验当前模型'}
                    </button>
                    <span className={`composer-status-pill ${ctx.chatLoading ? 'is-busy' : ''}`}>
                      {ctx.chatLoading ? '大模型回复中' : '硅炁待命'}
                    </span>
                  </div>
                  <div className="chat-input-toolbar-right">
                    <span className="composer-shortcut">Enter 发送 / Shift+Enter 换行</span>
                  </div>
                </div>
                {ctx.llmProbeResult && (
                  <div className={`llm-probe-strip ${ctx.llmProbeResult.ok ? 'is-success' : 'is-error'}`}>
                    <span className="llm-probe-status">{ctx.llmProbeResult.ok ? '探针通过' : '探针失败'}</span>
                    <span className="llm-probe-path">
                      {(ctx.llmProbeResult.declared_model || ctx.llmProbeResult.config_name || '待探测')} → {ctx.llmProbeResult.actual_model || '未返回模型'}
                    </span>
                    {typeof ctx.llmProbeResult.latency_ms === 'number' && (
                      <span className="llm-probe-latency">{ctx.llmProbeResult.latency_ms} ms</span>
                    )}
                    <span className="llm-probe-message">
                      {ctx.llmProbeResult.ok
                        ? `${ctx.llmProbeResult.provider_id || 'llm'} · ${ctx.llmProbeResult.actual_model_source === 'provider_response' ? '厂商实报' : '声明回退'}`
                        : ctx.llmProbeResult.message || ctx.llmProbeResult.error || '连接失败'}
                    </span>
                  </div>
                )}
                <div className="chat-input-main">
                  <textarea
                    className="chat-input"
                    value={ctx.chatInput}
                    onChange={(e) => ctx.setChatInput(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter' && !e.shiftKey) {
                        e.preventDefault();
                        ctx.askLlm();
                      }
                      if (e.key === 'Escape') {
                        ctx.setShowSlashMenu(false);
                        ctx.setShowMentionMenu(false);
                        ctx.setShowModelMenu(false);
                      }
                    }}
                    onInput={ctx.onChatInput}
                    rows={1}
                    placeholder={
                      ctx.mentionedAgents.length
                        ? `已圈 ${ctx.mentionedAgents.length} 位，输入问题…`
                        : '输入消息… @ 圈人，/ 指令'
                    }
                    disabled={ctx.chatLoading}
                  />
                  {(ctx.chatInput.trim() || ctx.chatLoading) ? (
                    <button
                      className="btn-send"
                      onClick={() => ctx.askLlm()}
                      disabled={ctx.chatLoading || !ctx.chatInput.trim()}
                    >
                      {ctx.chatLoading ? (
                        <span className="send-spin">⏳</span>
                      ) : (
                        <svg viewBox="0 0 24 24" width={20} height={20} fill="none" stroke="currentColor" strokeWidth={2}>
                          <line x1={22} y1={2} x2={11} y2={13} />
                          <polygon points="22 2 15 22 11 13 2 9 22 2" />
                        </svg>
                      )}
                    </button>
                  ) : (
                    <button
                      className={`btn-voice ${ctx.voiceRecording ? 'recording' : ''}`}
                      onClick={ctx.toggleVoice}
                      disabled={ctx.chatLoading}
                      title="语音输入"
                    >
                      <svg viewBox="0 0 24 24" width={20} height={20} fill="none" stroke="currentColor" strokeWidth={2}>
                        <path d="M12 1a3 3 0 0 0-3 3v8a3 3 0 0 0 6 0V4a3 3 0 0 0-3-3z" />
                        <path d="M19 10v2a7 7 0 0 1-14 0v-2" />
                        <line x1={12} y1={19} x2={12} y2={23} />
                        <line x1={8} y1={23} x2={16} y2={23} />
                      </svg>
                    </button>
                  )}
                </div>
              </div>
            </div>
          </div>
        </div>
      </main>

      <footer className="kc-status-bar">
        <div className="kc-sb-left">
          <span className="kc-sb-branch" title={`当前分支: ${ctx.gitBar?.branch || '加载中'}`}>
            🔀 {ctx.gitBar?.branch || '加载分支…'}
            {ctx.gitBar?.is_dirty && <span style={{ color: '#f59e0b' }}>*</span>}
          </span>
          {(ctx.gitBar?.ahead || ctx.gitBar?.behind) && (
            <span className="kc-sb-sync">
              ↑{ctx.gitBar?.ahead || 0} ↓{ctx.gitBar?.behind || 0}
            </span>
          )}
          {typeof ctx.gitBar?.uncommitted_count === 'number' ? (
            <span className="kc-sb-files">📝 {ctx.gitBar.uncommitted_count} 文件未提交</span>
          ) : null}
        </div>
        <div className="kc-sb-center">
          {ctx.todoSummary && (
            <span className="kc-sb-todo">
              📋 {ctx.todoSummary.in_progress || 0}进行 / {ctx.todoSummary.pending || 0}待办 / {ctx.todoSummary.completed || 0}完成
            </span>
          )}
        </div>
        <div className="kc-sb-right">
          {ctx.costInfo && (
            <span className="kc-sb-cost" title="今日用量">
              📊 {ctx.costInfo.total_tokens || 0} tok · ${ctx.costInfo.estimated_cost_usd || '0.00'}
            </span>
          )}
          <span className="kc-sb-time">{ctx.gitBar?.last_commit_time || '同步中…'}</span>
        </div>
      </footer>

      {ctx.showInboxModal && (
        <div className="modal-overlay" onClick={(e) => e.target === e.currentTarget && ctx.setShowInboxModal(false)}>
          <div className="modal modal-console">
            <div className="modal-head">
              <span>📬 收件箱 & 任务</span>
              <button className="modal-close" onClick={() => ctx.setShowInboxModal(false)}>✕</button>
            </div>
            <div className="modal-body">
              <div className="console-shell">
                <nav className="console-nav" aria-label="收件箱分区">
                  <button
                    type="button"
                    className={`console-nav-item ${inboxTab === 'pending' ? 'is-active' : ''}`}
                    onClick={() => setInboxTab('pending')}
                  >
                    <span>硅炁待处理</span>
                    {ctx.pendingInboxMessages.length > 0 ? (
                      <span className="console-nav-badge">{ctx.pendingInboxMessages.length}</span>
                    ) : null}
                  </button>
                  <button
                    type="button"
                    className={`console-nav-item ${inboxTab === 'ai_inbox' ? 'is-active' : ''}`}
                    onClick={() => setInboxTab('ai_inbox')}
                  >
                    AI 收件箱
                  </button>
                  <button
                    type="button"
                    className={`console-nav-item ${inboxTab === 'tasks' ? 'is-active' : ''}`}
                    onClick={() => setInboxTab('tasks')}
                  >
                    任务队列
                  </button>
                  <button
                    type="button"
                    className={`console-nav-item ${inboxTab === 'party' ? 'is-active' : ''}`}
                    onClick={() => setInboxTab('party')}
                  >
                    🏴 党会
                  </button>
                </nav>
                <div className="console-pane">
                  {inboxTab === 'pending' && (
                    <div className="inbox-pane">
                      {ctx.pendingInboxMessages.length > 0 ? (
                        <div className="pending-panel-list">
                          <div className="modal-section-title" style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                            硅炁待处理消息
                            <button className="btn btn-sm btn-ack-all" onClick={ctx.ackAllPending} title="全部确认" style={{ marginLeft: 'auto', fontSize: 12 }}>
                              ✅ 全部确认
                            </button>
                          </div>
                          {ctx.pendingInboxMessages.map((m) => (
                            <div key={m.id} className="pending-item">
                              <div className="pending-item-head">
                                <span className="pending-item-src" title={m.source || undefined}>
                                  {inboxSourceLabel(m.source)}
                                </span>
                                <span className={`pending-item-pri pri-${m.priority}`}>{m.priority}</span>
                                <span className="pending-item-time">{ctx.shortTime(m.created_at)}</span>
                                <button className="btn-icon-ack" onClick={() => ctx.ackInboxMsg(m.id)} title="确认处理">✓</button>
                              </div>
                              <div className="pending-item-title">{m.title || m.message}</div>
                              {(m.body || m.summary || m.payload) && (
                                <InboxStructuredBody
                                  body={m.body}
                                  summary={m.summary}
                                  payload={m.payload}
                                  source={m.source}
                                />
                              )}
                            </div>
                          ))}
                        </div>
                      ) : (
                        <div className="empty inbox-empty-pending">
                          <div>暂无待处理消息</div>
                          {ctx.bootstrapError ? (
                            <div className="inbox-empty-hint" role="status">
                              注意：首屏聚合曾失败（{ctx.bootstrapError}）。若磁盘上应有 pending，请点刷新或确认通过 8099/8000 同源访问。
                            </div>
                          ) : null}
                          <button type="button" className="dc-btn dc-btn-xs inbox-refresh-btn" onClick={() => void ctx.fetchAll()}>
                            🔄 重新拉取
                          </button>
                        </div>
                      )}
                    </div>
                  )}
                  {inboxTab === 'ai_inbox' && (
                    <div className="inbox-pane">
                      <div className="modal-section-title" style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                        AI 收件箱
                        <button className="btn btn-sm btn-test" onClick={ctx.sendTestMessage} title="链路测试" style={{ marginLeft: 'auto' }}>
                          📡 链路测试
                        </button>
                      </div>
                      {ctx.testMsg && (
                        <div className={`toast ${ctx.testOk ? 'toast-ok' : 'toast-err'}`} style={{ marginBottom: 8 }}>
                          {ctx.testMsg}
                        </div>
                      )}
                      {ctx.inbox.length > 0 ? (
                        <div className="msg-list msg-list-inbox">
                          {ctx.inbox.map((m) => {
                            const typeZh = inboxMessageTypeLabel(m.type);
                            return (
                            <div
                              key={m._filename || m.timestamp}
                              className={`msg-item ${m.status === 'pending' ? 'msg-pending' : 'msg-acked'}`}
                            >
                              <div className="msg-head">
                                <span className="msg-type" title={typeZh.slug ? `技术标识：${typeZh.slug}` : undefined}>
                                  {typeZh.label}
                                </span>
                                <span className="msg-time">{ctx.shortTime(m.timestamp)}</span>
                              </div>
                              <InboxStructuredBody body={m.body} summary={m.summary} payload={m.payload} />
                            </div>
                            );
                          })}
                        </div>
                      ) : (
                        <div className="empty">收件箱为空</div>
                      )}
                    </div>
                  )}
                  {inboxTab === 'tasks' && (
                    <div className="inbox-pane">
                      <div className="modal-section-title">任务队列</div>
                      {ctx.tasks.length > 0 ? (
                        <div className="msg-list">
                          {ctx.tasks.map((t) => (
                            <div key={t.task_id} className="msg-item">
                              <div className="msg-head">
                                <span className="msg-type">{t.task_type}</span>
                                <span className="msg-time">{ctx.shortTime(t.submitted_at)}</span>
                              </div>
                              <div className="msg-body msg-body-readable">来源: {t.source || '-'}</div>
                            </div>
                          ))}
                        </div>
                      ) : (
                        <div className="empty">暂无待处理任务</div>
                      )}
                      <div className="task-submit">
                        <select
                          className="select"
                          value={ctx.newTaskType}
                          onChange={(e) => ctx.setNewTaskType(e.target.value)}
                        >
                          <option value="read_status">读取系统状态</option>
                          <option value="generate_report">生成统计报告</option>
                          <option value="evolution_suggest">进化建议</option>
                        </select>
                        <button className="btn btn-blue btn-sm" onClick={ctx.submitTask}>提交</button>
                      </div>
                    </div>
                  )}
                  {inboxTab === 'party' && (
                    <PartyMeetingView />
                  )}
                </div>
              </div>
            </div>
          </div>
        </div>
      )}

      {ctx.showSettingsModal && (
        <div className="modal-overlay" onClick={(e) => e.target === e.currentTarget && ctx.setShowSettingsModal(false)}>
          <div className="modal modal-console settings-modal">
            <div className="modal-head">
              <span>⚙️ 设置</span>
              <button className="modal-close" onClick={() => ctx.setShowSettingsModal(false)}>✕</button>
            </div>
            <div className="modal-body">
              <div className="console-shell">
                <nav className="console-nav" aria-label="设置分区">
                  <button
                    type="button"
                    className={`console-nav-item ${settingsTab === 'overview' ? 'is-active' : ''}`}
                    onClick={() => setSettingsTab('overview')}
                  >
                    概览
                  </button>
                  <button
                    type="button"
                    className={`console-nav-item ${settingsTab === 'distill' ? 'is-active' : ''}`}
                    onClick={() => setSettingsTab('distill')}
                  >
                    认知蒸馏
                  </button>
                  <button
                    type="button"
                    className={`console-nav-item ${settingsTab === 'control' ? 'is-active' : ''}`}
                    onClick={() => setSettingsTab('control')}
                  >
                    高级主控
                  </button>
                  <button
                    type="button"
                    className={`console-nav-item ${settingsTab === 'runtime' ? 'is-active' : ''}`}
                    onClick={() => setSettingsTab('runtime')}
                  >
                    运行与策略
                  </button>
                  <button
                    type="button"
                    className={`console-nav-item ${settingsTab === 'situational' ? 'is-active' : ''}`}
                    onClick={() => setSettingsTab('situational')}
                  >
                    态势感知
                  </button>
                </nav>
                <div className="console-pane">
                  {settingsTab === 'overview' && (
                    <div className="settings-overview-page">
                      <p className="settings-table-lead">
                        <strong>8099 控制台设置</strong>
                        ：本页为只读快照（运行控制、自动化边界、低频主控）；模型参数等已迁出至网关/宿主配置。
                      </p>

                      <h4 className="settings-table-section-title">服务与在线状态</h4>
                      <div className="settings-table-wrap">
                        <table className="settings-data-table">
                          <thead>
                            <tr>
                              <th scope="col">检查项</th>
                              <th scope="col">状态</th>
                              <th scope="col">说明</th>
                            </tr>
                          </thead>
                          <tbody>
                            <tr>
                              <td>守护进程</td>
                              <td>
                                <span className={ctx.daemonAlive ? 'settings-pill settings-pill-ok' : 'settings-pill settings-pill-warn'}>
                                  {ctx.daemonAlive ? '在线' : '离线'}
                                </span>
                              </td>
                              <td className="settings-td-muted">后台治理/夜枭等心跳</td>
                            </tr>
                            <tr>
                              <td>主 API（8000）</td>
                              <td>
                                <span className={ctx.mainAlive ? 'settings-pill settings-pill-ok' : 'settings-pill settings-pill-warn'}>
                                  {ctx.mainAlive ? '在线' : '离线'}
                                </span>
                              </td>
                              <td className="settings-td-muted">硅炁对话与工具所依赖的主服务</td>
                            </tr>
                            {ctx.prodAlive !== null && (
                              <tr>
                                <td>生产检查</td>
                                <td>
                                  <span className={ctx.prodAlive ? 'settings-pill settings-pill-ok' : 'settings-pill settings-pill-warn'}>
                                    {ctx.prodAlive ? '在线' : '离线'}
                                  </span>
                                </td>
                                <td className="settings-td-muted">可选探活；未配置时可能无此项</td>
                              </tr>
                            )}
                            <tr>
                              <td>综合结论</td>
                              <td>
                                <span className={`key-status ${settingsConsoleReady ? 'key-ok' : 'key-missing'}`}>
                                  {settingsConsoleReady ? '已就绪' : '需巡检'}
                                </span>
                              </td>
                              <td>{settingsSystemLabel}</td>
                            </tr>
                          </tbody>
                        </table>
                      </div>

                      <h4 className="settings-table-section-title">路由 · 治理 · 自动化（摘要）</h4>
                      <div className="settings-table-wrap">
                        <table className="settings-data-table">
                          <thead>
                            <tr>
                              <th scope="col">维度</th>
                              <th scope="col">主指标</th>
                              <th scope="col">明细</th>
                            </tr>
                          </thead>
                          <tbody>
                            <tr>
                              <td>路由与主控</td>
                              <td>
                                <code className="settings-mono">{routerGate}</code>
                              </td>
                              <td>
                                专工 <span className="settings-mono">{routerAgentLabel}</span>
                                <br />
                                宿主 <span className="settings-mono">{routerHostLabel}</span>
                              </td>
                            </tr>
                            <tr>
                              <td>治理与记忆</td>
                              <td>
                                <strong>{ctx.governance.score ?? 0}</strong>
                                <span className="settings-td-muted"> / {ctx.governance.max_score ?? 100}</span>
                              </td>
                              <td>
                                巡检模式 {String(ctx.governance.mode || '—')} · 最近 {ctx.governance.last_check_time || '—'}
                                <br />
                                记忆总线 {routerMemoryLabel}
                              </td>
                            </tr>
                            <tr>
                              <td>自动化边界</td>
                              <td>
                                <code className="settings-mono">{ctx.configForm.auto_apply_level}</code>
                              </td>
                              <td>
                                进化间隔 {ctx.configForm.evolution_interval_minutes} 分钟 · 策略摘要 {settingsPolicyCount} 条
                              </td>
                            </tr>
                            <tr>
                              <td>系统态势</td>
                              <td>{settingsConsoleReady ? '控制台就绪' : '需要关注'}</td>
                              <td>{settingsSystemLabel}</td>
                            </tr>
                          </tbody>
                        </table>
                      </div>

                      <h4 className="settings-table-section-title">Git 工作区（本机）</h4>
                      <div className="settings-table-wrap">
                        <table className="settings-data-table settings-data-table-compact">
                          <thead>
                            <tr>
                              <th scope="col">项</th>
                              <th scope="col">值</th>
                            </tr>
                          </thead>
                          <tbody>
                            <tr>
                              <td>当前分支</td>
                              <td>
                                <code className="settings-mono">{ctx.gitBar?.branch || '—'}</code>
                              </td>
                            </tr>
                            <tr>
                              <td>未提交（治理口径）</td>
                              <td>{ctx.gitBar?.uncommitted_count ?? '—'} 个文件</td>
                            </tr>
                            <tr>
                              <td>与远端</td>
                              <td>
                                ahead {ctx.gitBar?.ahead ?? '—'} · behind {ctx.gitBar?.behind ?? '—'}
                              </td>
                            </tr>
                            <tr>
                              <td>工作区脏标记</td>
                              <td>{ctx.gitBar?.is_dirty ? '是（有未提交变更）' : '否'}</td>
                            </tr>
                            <tr>
                              <td>最后提交时间</td>
                              <td>{ctx.gitBar?.last_commit_time || '—'}</td>
                            </tr>
                          </tbody>
                        </table>
                      </div>
                    </div>
                  )}
                  {settingsTab === 'distill' && (
                    <DistillReviewPanel visible={ctx.showSettingsModal && settingsTab === 'distill'} />
                  )}
                  {settingsTab === 'control' &&
                    ((ctx.agentRouterStatus || ctx.agentRouterRuntime) ? (
                <div className="modal-section settings-card settings-card-full settings-control-card">
                  <div className="modal-section-title">高级主控</div>
                  <div className="settings-card-sub">路由、宿主、Fallback 和 12 专工总控属于低频高密度信息，收纳到设置中，避免首页主画布过载。</div>
                  <section className="control-surface control-surface-settings settings-console-root">
                    <div className="settings-console-card settings-console-card-ops">
                      <div className="settings-console-card-title">主控操作</div>
                    <div className="control-surface-head">
                      <div>
                        <div className="control-surface-title">8099 主控操作面</div>
                        <div className="control-surface-sub">Gate / Route / Return / Memory / Validation / Host Adapter / Fallback</div>
                      </div>
                      <div className="control-surface-actions">
                        <button className="dc-btn" onClick={() => ctx.refreshAgentRouterGate()}>
                          刷新 Gate
                        </button>
                        <select
                          className="topbar-select"
                          value={webRouteTarget}
                          onChange={(e) => setWebRouteTarget(e.target.value)}
                          title="选择要路由的专工"
                        >
                          {routerAgents.map((agent: { agent_id: string; name: string }) => (
                            <option key={agent.agent_id} value={agent.agent_id}>
                              {agent.name}
                            </option>
                          ))}
                        </select>
                        <button
                          className="dc-btn"
                          onClick={() => ctx.routeAgentViaWeb(webRouteTarget)}
                          disabled={routerPacket?.execution_guard?.allow_route === false}
                          title={routerPacket?.execution_guard?.allow_route === false ? '当前存在在岗专工或阻塞态，请先处理当前链路' : '路由到所选专工'}
                        >
                          Web 路由
                        </button>
                        <button
                          className="dc-btn"
                          onClick={() => ctx.returnAgentViaWeb()}
                          disabled={!routerExecutionGuard.allow_execute}
                          title={!routerExecutionGuard.allow_execute ? '当前无在岗专工，禁止直接执行回归动作' : '让当前专工回归硅炁'}
                        >
                          Web 回归
                        </button>
                        <button
                          className="dc-btn"
                          onClick={() => ctx.nextAgentViaWeb()}
                          disabled={!routerExecutionGuard.allow_execute}
                          title={!routerExecutionGuard.allow_execute ? '当前无在岗专工，先 route 再执行 next' : '按当前链路推荐下一位专工'}
                        >
                          下一位
                        </button>
                        <button
                          className="dc-btn"
                          onClick={() => ctx.cancelAgentViaWeb()}
                          disabled={!routerExecutionGuard.allow_execute}
                          title={!routerExecutionGuard.allow_execute ? '当前无在岗专工，无需取消' : '取消当前在岗专工'}
                        >
                          取消
                        </button>
                      </div>
                    </div>
                    </div>

                    <div className="settings-console-card settings-console-card-snap">
                      <div className="settings-console-card-title">路由与执行快照</div>
                    <div className="control-surface-grid">
                      <div className="control-stat-card">
                        <span className="control-stat-label">Gate</span>
                        <strong>{routerGate}</strong>
                      </div>
                      <div className="control-stat-card">
                        <span className="control-stat-label">当前专工</span>
                        <strong>{routerAgentLabel}</strong>
                        <span>{routerActorPosture}</span>
                      </div>
                      <div className="control-stat-card">
                        <span className="control-stat-label">当前 Activation</span>
                        <strong>{routerActivationLabel}</strong>
                      </div>
                      <div className="control-stat-card">
                        <span className="control-stat-label">控制宿主</span>
                        <strong>{routerHostLabel}</strong>
                      </div>
                      <div className="control-stat-card">
                        <span className="control-stat-label">控制模式</span>
                        <strong>{routerControlPlane?.control_mode || 'unknown'}</strong>
                      </div>
                      <div className="control-stat-card">
                        <span className="control-stat-label">控制权属</span>
                        <strong>{routerControlPlane?.control_owner || '未声明'}</strong>
                      </div>
                      <div className="control-stat-card">
                        <span className="control-stat-label">执行硬门</span>
                        <strong>{routerExecutionLabel}</strong>
                        <span>{routerExecutionReason}</span>
                      </div>
                      <div className="control-stat-card">
                        <span className="control-stat-label">治理阶段</span>
                        <strong>{routerGovernanceStage}</strong>
                        <span>{routerGovernancePending.length ? `待收尾 ${routerGovernancePending.join(' / ')}` : '已清空'}</span>
                      </div>
                      <div className="control-stat-card">
                        <span className="control-stat-label">Fallback</span>
                        <strong>{routerFallbackPending ? `${routerFallbackLevel} · pending` : routerFallbackLevel}</strong>
                      </div>
                      <div className="control-stat-card">
                        <span className="control-stat-label">侦查证据</span>
                        <strong>{routerReconEvidence.status || 'unknown'}</strong>
                        <span>{(routerReconEvidence.tools || routerReconEvidence.commands_hint || []).slice(0, 2).join(' · ') || '暂无'}</span>
                      </div>
                      <div className="control-stat-card">
                        <span className="control-stat-label">治理分</span>
                        <strong>{ctx.governance.score || 0}/100</strong>
                      </div>
                      <div className="control-stat-card">
                        <span className="control-stat-label">记忆总线</span>
                        <strong>{routerMemoryLabel}</strong>
                      </div>
                      <div className="control-stat-card">
                        <span className="control-stat-label">验证 / 回归</span>
                        <strong>{routerValidationLabel}</strong>
                      </div>
                      <div className="control-stat-card">
                        <span className="control-stat-label">显示契约</span>
                        <strong>{displayContractOk ? 'OK' : '告警'}</strong>
                        <span>{displayContractSummary}</span>
                      </div>
                    </div>
                    </div>
                    {displayContract && Array.isArray(displayContract.alerts) && displayContract.alerts.length > 0 && (
                      <div className="control-guardrail-warnings">
                        {displayContract.alerts.map((alert) => (
                          <div key={alert} className="control-guardrail-warning">
                            ⚠ {alert}
                          </div>
                        ))}
                      </div>
                    )}

                    <div className="settings-console-card settings-console-card-panels">
                      <div className="settings-console-card-title">宿主、专工与链路</div>
                    <div className="control-surface-panels">
                      <section className="control-panel">
                        <div className="control-panel-title">宿主与控制权</div>
                        <div className="control-host-grid">
                          {routerHostAdapters.map((host) => (
                            <div key={host.host_id} className={`control-host-card status-${host.status || 'unknown'}`}>
                              <div className="control-host-head">
                                <strong>{host.host_name}</strong>
                                <span>{host.status || 'unknown'}</span>
                              </div>
                              <div className="control-host-meta">
                                可用性 {host.available === false ? '离线' : '在线'}
                              </div>
                              <div className="control-host-capabilities">
                                {(host.capabilities || []).map((cap) => (
                                  <span key={cap} className="control-chip">
                                    {cap}
                                  </span>
                                ))}
                              </div>
                            </div>
                          ))}
                        </div>
                      </section>

                      <section className="control-panel">
                        <div className="control-panel-title">12 专工总控</div>
                        <div className="control-agent-grid">
                          {routerAgents.map((agent: { agent_id: string; name: string; description?: string; status?: string }) => {
                            const stats = routerStatsMap.get(agent.agent_id);
                            const active =
                              agent.agent_id === ctx.agentRouterRuntime?.current_agent ||
                              agent.agent_id === ctx.agentRouterStatus?.current_agent;
                            return (
                              <div key={agent.agent_id} className={`control-agent-card ${active ? 'is-active' : ''}`}>
                                <div className="control-agent-head">
                                  <strong>{agent.name}</strong>
                                  <span>{active ? '执行中' : agent.status || 'ready'}</span>
                                </div>
                                <div className="control-agent-desc">{agent.description || '等待调度'}</div>
                                <div className="control-agent-metrics">
                                  <span>调用 {stats?.count ?? 0}</span>
                                  <span>均时 {stats?.avg_duration ?? 0}s</span>
                                </div>
                              </div>
                            );
                          })}
                        </div>
                      </section>

                      <section className="control-panel">
                        <div className="control-panel-title">最近切换链</div>
                        <div className="control-transition-list">
                          {routerRecentTransitions.length > 0 ? (
                            routerRecentTransitions.slice(0, 6).map((transition, idx) => (
                              <div key={`${transition.at || 'transition'}-${idx}`} className="control-transition-item">
                                <div className="control-transition-title">
                                  {transition.from_host || 'unknown'} → {transition.to_host || 'unknown'}
                                </div>
                                <div className="control-transition-meta">
                                  {transition.reason || 'route'} · {transition.control_mode || 'exclusive'} ·{' '}
                                  {transition.at ? ctx.formatTime(transition.at) : '--'}
                                </div>
                              </div>
                            ))
                          ) : (
                            <div className="control-transition-empty">暂无最近切换记录</div>
                          )}
                        </div>
                      </section>

                      <section className="control-panel">
                        <div className="control-panel-title">执行链与收尾</div>
                        <div className="control-transition-list">
                          <div className="control-transition-item">
                            <div className="control-transition-title">身份真相源</div>
                            <div className="control-transition-meta">
                              {routerAgentLabel} · posture {routerActorPosture}
                              {routerActorIdentity.is_fallback_projection ? ' · fallback-projection' : ' · router-state'}
                            </div>
                          </div>
                          <div className="control-transition-item">
                            <div className="control-transition-title">执行硬门</div>
                            <div className="control-transition-meta">
                              {routerExecutionLabel} · {routerExecutionReason}
                            </div>
                          </div>
                          <div className="control-transition-item">
                            <div className="control-transition-title">侦查与接力</div>
                            <div className="control-transition-meta">
                              recon {routerReconEvidence.status || 'unknown'} · owner {routerRouteChain.owner || '未声明'}
                              {routerRouteChain.collaborators && routerRouteChain.collaborators.length > 0
                                ? ` · 协作 ${routerRouteChain.collaborators.join(' / ')}`
                                : ''}
                              {routerRouteChain.audit_only && routerRouteChain.audit_only.length > 0
                                ? ` · 审计 ${routerRouteChain.audit_only.join(' / ')}`
                                : ''}
                            </div>
                          </div>
                          <div className="control-transition-item">
                            <div className="control-transition-title">治理收尾</div>
                            <div className="control-transition-meta">
                              {routerGovernanceStage}
                              {routerGovernancePending.length > 0 ? ` · pending ${routerGovernancePending.join(' / ')}` : ' · cleared'}
                              {routerPacket?.next_governance_agent ? ` · next ${String(routerPacket.next_governance_agent)}` : ''}
                            </div>
                          </div>
                          <div className="control-transition-item">
                            <div className="control-transition-title">明细入口</div>
                            <div className="control-transition-meta">
                              {routerDetailFile || 'detail_file 暂无'}
                              {routerHookFile ? ` · hooks ${routerHookFile}` : ''}
                            </div>
                            <div className="control-host-capabilities">
                              {routerDetailFile && (
                                <button
                                  className="dc-btn"
                                  onClick={() => window.open(`/api/agent-router/detail?path=${encodeURIComponent(routerDetailFile)}`, '_blank', 'noopener,noreferrer')}
                                >
                                  打开 detail
                                </button>
                              )}
                              {routerHookFile && (
                                <button
                                  className="dc-btn"
                                  onClick={() => window.open(`/api/agent-router/detail?path=${encodeURIComponent(routerHookFile)}`, '_blank', 'noopener,noreferrer')}
                                >
                                  打开 hooks
                                </button>
                              )}
                            </div>
                          </div>
                        </div>
                      </section>
                    </div>
                    </div>
                  </section>
                </div>
              ) : (
                <div className="empty">暂无路由/专工快照。可先在硅炁对话触发 gate / route。</div>
              ))}
              {settingsTab === 'runtime' && (
              <>
              <div className="settings-grid settings-runtime-stack">
                <div className="modal-section settings-card settings-card-full settings-card-runtime settings-console-card settings-runtime-hero">
                  <div className="modal-section-title">运行策略</div>
                  <div className="settings-card-sub">模型能力已从这个弹窗退出。设置页只负责运行态边界、页面信息架构和主控收纳，避免过时表单继续占据主空间。</div>
                  <div className="settings-runtime-cards">
                    <div className="settings-runtime-card">
                      <div className="settings-runtime-card-kicker">职责边界</div>
                      <div className="settings-runtime-card-title">主控收纳</div>
                      <p className="settings-runtime-card-lead">高级主控放设置</p>
                      <p className="settings-runtime-card-body">Route / Host / Fallback / 12 专工保留在这里，首页只留轻量入口。</p>
                    </div>
                    <div className="settings-runtime-card">
                      <div className="settings-runtime-card-kicker">职责边界</div>
                      <div className="settings-runtime-card-title">欢迎页职责</div>
                      <p className="settings-runtime-card-lead">回到默认引导</p>
                      <p className="settings-runtime-card-body">空白态应直接展示欢迎语、12 专工和开始方式，不再让隐形历史占位。</p>
                    </div>
                    <div className="settings-runtime-card">
                      <div className="settings-runtime-card-kicker">视觉</div>
                      <div className="settings-runtime-card-title">滚动与深色</div>
                      <p className="settings-runtime-card-lead">深色同系</p>
                      <p className="settings-runtime-card-body">滚动条、弹窗和浮层统一跟页面背景同色系，只保留轻微色差。</p>
                    </div>
                  </div>
                </div>
                <div className="modal-section settings-card settings-console-card settings-runtime-section">
                  <div className="modal-section-title">自动化与节奏</div>
                  <div className="settings-card-sub">这里只保留仍然有效的运行边界项，避免设置页重新退化成配置表单。</div>
                  <div className="cfg-row settings-row-split">
                  <label className="cfg-label">进化间隔</label>
                  <input
                    type="number"
                    value={ctx.configForm.evolution_interval_minutes}
                    onChange={(e) =>
                      ctx.setConfigForm((p) => ({
                        ...p,
                        evolution_interval_minutes: Number(e.target.value),
                      }))
                    }
                    min={5}
                    max={1440}
                    className="cfg-input cfg-input-num"
                  />
                  <span className="cfg-unit">分钟</span>
                  <label className="cfg-label">自动级别</label>
                  <select
                    value={ctx.configForm.auto_apply_level}
                    onChange={(e) => ctx.setConfigForm((p) => ({ ...p, auto_apply_level: e.target.value }))}
                    className="cfg-select"
                  >
                    <option value="L0">L0 仅建议</option>
                    <option value="L1">L1 自动可逆</option>
                    <option value="L2">L2 自动全部</option>
                  </select>
                </div>
                  <div className="settings-runtime-item" style={{ marginTop: 12 }}>
                    <span className="settings-runtime-label">Cursor 执行宿主</span>
                    <select
                      className="cfg-select"
                      value={ctx.executionHostPreference}
                      onChange={(e) => ctx.selectExecutionHostPreference(e.target.value)}
                    >
                      <option value="ide">Cursor IDE</option>
                      <option value="headless">无头 Agent CLI</option>
                      <option value="cursor-sdk-local">Cursor SDK 本地</option>
                    </select>
                    <span style={{ color: '#64748b', fontWeight: 400 }}>
                      代码类意图按单次请求透传宿主；SDK 本地失败时可在执行卡片改用 IDE 再送上一问。
                    </span>
                  </div>
                  {ctx.executionHostPreference === 'cursor-sdk-local' && (
                    <div className="settings-runtime-item" style={{ marginTop: 8 }}>
                      <span className="settings-runtime-label">SDK 模型</span>
                      <select
                        className="cfg-select"
                        value={ctx.cursorSdkModel}
                        onChange={(e) => ctx.selectCursorSdkModel(e.target.value)}
                      >
                        {ctx.cursorSdkModelOptions.map((item) => (
                          <option key={item.id} value={item.id}>{item.label}</option>
                        ))}
                      </select>
                      <span style={{ color: '#64748b', fontWeight: 400 }}>
                        传给 Cursor SDK 的 model id；默认用 GPT 5.5 Medium。
                      </span>
                    </div>
                  )}
                  <div className="settings-inline-summary">
                    <span className="settings-inline-pill">当前 {ctx.configForm.evolution_interval_minutes} 分钟</span>
                    <span className="settings-inline-pill">策略 {settingsPolicyCount} 条</span>
                    <span className="settings-inline-pill">状态 {settingsReadyLabel}</span>
                  </div>
                </div>
                <div className="modal-section settings-card settings-console-card settings-runtime-section">
                  <div className="modal-section-title">陈列与职责</div>
                  <div className="settings-card-sub">把设置页改成横向矩形阅读流：左边看边界，右边看摘要，下面再看策略卡，避免一根长竖条把所有信息串在一起。</div>
                  <div className="settings-note-cards">
                    <div className="settings-note-card">
                      <div className="settings-note-card-title">首页</div>
                      <p>只保留欢迎引导、对话流、底栏和轻量浮条。</p>
                    </div>
                    <div className="settings-note-card">
                      <div className="settings-note-card-title">设置</div>
                      <p>承接低频高密度信息，如高级主控、自动化边界、策略摘要。</p>
                    </div>
                    <div className="settings-note-card">
                      <div className="settings-note-card-title">模型能力</div>
                      <p>不再作为设置主叙事，避免过时能力继续打断开发态控制台。</p>
                    </div>
                  </div>
                </div>
                {Object.keys(ctx.config.policy_rules_summary || {}).length > 0 && (
                  <div className="modal-section settings-card settings-card-full settings-console-card settings-runtime-section">
                    <div className="modal-section-title">策略卡概览</div>
                    <div className="settings-card-sub">这里显示当前策略卡摘要，帮助你判断自动化边界是否合适。</div>
                    <div className="policy-grid">
                      {Object.entries(ctx.config.policy_rules_summary || {}).map(([key, desc]) => (
                        <div key={key} className="policy-item">
                          <div className="policy-key">{key}</div>
                          <div className="policy-desc">{desc}</div>
                        </div>
                      ))}
                    </div>
                  </div>
                )}
              </div>
              <div className="settings-actions">
                <button className="btn btn-blue" onClick={ctx.saveConfig}>保存运行设置</button>
                {ctx.configMsg && (
                  <span className={`config-toast ${ctx.configOk ? 'toast-ok' : 'toast-err'}`}>
                    {ctx.configMsg}
                  </span>
                )}
              </div>
              </>
              )}
                  {settingsTab === 'situational' && (
                    <div className="situational-awareness-page">
                      <NorthStarIndicator visible={settingsTab === 'situational'} />
                      <SkyeyePanel visible={settingsTab === 'situational'} />
                      <ObservabilityAuxCards visible={settingsTab === 'situational'} />
                      <BigDipperChart visible={settingsTab === 'situational'} />
                      <EvolutionApprovalPanel visible={settingsTab === 'situational'} />
                    </div>
                  )}
                </div>
              </div>
            </div>
          </div>
        </div>
      )}

      {ctx.showGovDetailModal && (
        <div className="modal-overlay" onClick={(e) => e.target === e.currentTarget && ctx.setShowGovDetailModal(false)}>
          <div className="modal modal-wide governance-modal">
            <div className="modal-head">
              <span>🏥 治理健康详情</span>
              <button className="modal-close" onClick={() => ctx.setShowGovDetailModal(false)}>✕</button>
            </div>
            <div className="modal-body">
              <div className="gov-modal-hero">
                <div>
                  <div className="gov-modal-title">治理汇报弹窗</div>
                  <div className="gov-modal-sub">
                    首页只保留低噪音摘要，完整巡检、审计维度、成熟度和能力图谱统一收进这里。
                  </div>
                </div>
                <button className="dc-btn" onClick={() => ctx.fetchAll()} title="刷新治理数据">🔄 刷新</button>
              </div>

              <div className="gov-modal-summary">
                <div className="gov-modal-score-card">
                  <div className="dc-ring gov-modal-ring">
                    <svg viewBox="0 0 80 80">
                      <circle cx="40" cy="40" r="34" className="ring-bg" strokeWidth={4} />
                      <circle
                        cx="40"
                        cy="40"
                        r="34"
                        className={`ring-fg ${ctx.scoreClass}`}
                        strokeDasharray={ctx.miniRingDash}
                        strokeWidth={4}
                        style={{ transform: 'rotate(-90deg)', transformOrigin: 'center' }}
                      />
                    </svg>
                    <span className={`dc-ring-num ${ctx.scoreClass}`}>{String(ctx.governance.score ?? 0)}</span>
                  </div>
                  <div className="gov-modal-score-meta">
                    <div className={`gov-modal-score-big ${ctx.scoreClass}`}>
                      {ctx.governance.score}<small>/{ctx.governance.max_score}</small>
                    </div>
                    <div className="gov-modal-score-sub">
                      {ctx.governance.mode === 'full' ? '完整检查' : ctx.governance.mode === 'quick' ? '快速检查' : String(ctx.governance.mode || '未检查')}
                    </div>
                    <div className="gov-modal-score-sub">最近检查 {ctx.governance.last_check_time || '-'}</div>
                  </div>
                </div>
                <div className="gov-modal-summary-grid">
                  <div className="gov-modal-summary-card">
                    <span className="gov-modal-summary-label">巡检结果</span>
                    <strong>{Number(ctx.governance.passed) || 0} 通过 / {Number(ctx.governance.failed) || 0} 未通过</strong>
                    <span>当前展示 {governanceCheckEntries.length} 项常驻检查</span>
                  </div>
                  <div className="gov-modal-summary-card">
                    <span className="gov-modal-summary-label">审计状态</span>
                    <strong>{ctx.governance.mode === 'quick' ? '快速汇报' : '完整汇报'}</strong>
                    <span>{ctx.governance.mode === 'quick' ? '适合首页摘要，不等于全量治理总表' : '当前结果来自完整治理链'}</span>
                  </div>
                  <div className="gov-modal-summary-card">
                    <span className="gov-modal-summary-label">能力图谱</span>
                    <strong>{(ctx.governance.connectivity as { total_capabilities?: number })?.total_capabilities ?? 0} 能力</strong>
                    <span>{(ctx.governance.connectivity as { edges?: number })?.edges ?? 0} 条数据流</span>
                  </div>
                </div>
              </div>

              {governanceCheckEntries.length > 0 ? (
                <>
                  <section className="gov-modal-section">
                    <div className="gov-modal-section-title">重点风险</div>
                    {governanceCheckEntries.filter(([, check]) => !check.passed).slice(0, 3).length > 0 ? (
                      <div className="gov-risk-list">
                        {governanceCheckEntries.filter(([, check]) => !check.passed).slice(0, 3).map(([key, check]) => (
                          <div key={key} className={`gov-risk-item ${ctx.checkClass(check)}`}>
                            <div className="gov-risk-head">
                              <strong>{ctx.checkLabel(key)}</strong>
                              <span>{check.severity === 'block' ? '阻断' : '关注'}</span>
                            </div>
                            <div className="gov-risk-detail">{check.message || '存在需要处理的治理信号。'}</div>
                          </div>
                        ))}
                      </div>
                    ) : (
                      <div className="gov-risk-empty">当前没有显性失败项，治理卡保持健康。</div>
                    )}
                  </section>

                  {ctx.governance.mode === 'quick' && (
                    <div className="check-detail-banner">当前为快速巡检，仅展示 11 项常驻检查；不是全量治理链路总表。</div>
                  )}

                  <section className="gov-modal-section">
                    <div className="gov-modal-section-title">巡检明细</div>
                    <div className="checks-grid">
                      {governanceCheckGroups.map((group) => (
                        <section key={group.id} className="check-group">
                          <div className="check-group-title">{group.title}</div>
                          <div className="check-group-list">
                            {group.entries.map(([key, check]) => (
                              <div key={key} className={`check-item ${ctx.checkClass(check)}`}>
                                <span className="check-icon">
                                  {check.passed ? '✅' : check.severity === 'block' ? '🚫' : '⚠️'}
                                </span>
                                <div className="check-body">
                                  <div className="check-name">{ctx.checkLabel(key)}</div>
                                  <div className="check-detail">{check.message || ''}</div>
                                </div>
                                <div className={`check-badge ${check.passed ? 'badge-pass' : 'badge-fail'}`}>
                                  {check.passed ? '通过' : '未通过'}
                                </div>
                              </div>
                            ))}
                          </div>
                        </section>
                      ))}
                    </div>
                  </section>

                  <section className="gov-modal-section">
                    <div className="gov-modal-section-title">深度指标</div>
                    <div className="dc-dual-section gov-modal-dual">
                      {(ctx.governance.thinking_quality as { total_audits?: number; dimension_avgs?: Record<string, number> }) && (
                        <div className="dc-dual-col">
                          <div className="dc-section-title">
                            审计维度 <small>({(ctx.governance.thinking_quality as { total_audits?: number }).total_audits}次)</small>
                          </div>
                          <div className="dc-dim-grid">
                            {Object.entries((ctx.governance.thinking_quality as { dimension_avgs?: Record<string, number> }).dimension_avgs || {}).map(([dim, val]) => (
                              <div key={dim} className="dc-dim-item">
                                <span className="dc-dim-label">{ctx.dimLabel(dim)}</span>
                                <div className="dc-dim-bar-wrap">
                                  <div
                                    className={`dc-dim-bar ${(val as number) >= 0.8 ? 'bar-good' : (val as number) >= 0.6 ? 'bar-warn' : 'bar-bad'}`}
                                    style={{ width: `${(val as number) * 100}%` }}
                                  />
                                </div>
                                <span className={`dc-dim-val ${(val as number) >= 0.8 ? 'score-good' : (val as number) >= 0.6 ? 'score-warn' : 'score-bad'}`}>
                                  {((val as number) * 100).toFixed(0)}%
                                </span>
                              </div>
                            ))}
                          </div>
                        </div>
                      )}
                      {(ctx.governance.maturity_711 as { avg_pct?: number; modules?: Record<string, { score_pct: number; rating: string }> })?.avg_pct != null && (
                        <div className="dc-dual-col">
                          <div className="dc-section-title">
                            711成熟度 <small>(均{(ctx.governance.maturity_711 as { avg_pct: number }).avg_pct.toFixed(0)}%)</small>
                          </div>
                          <div className="dc-dim-grid">
                            {Object.entries((ctx.governance.maturity_711 as { modules: Record<string, { score_pct: number; rating: string }> }).modules || {}).map(([name, mod]) => (
                              <div key={name} className="dc-dim-item">
                                <span className="dc-dim-label">{ctx.moduleLabel(name)}</span>
                                <div className="dc-dim-bar-wrap">
                                  <div
                                    className={`dc-dim-bar ${mod.score_pct >= 80 ? 'bar-good' : mod.score_pct >= 50 ? 'bar-warn' : 'bar-bad'}`}
                                    style={{ width: `${mod.score_pct}%` }}
                                  />
                                </div>
                                <span className={`dc-dim-val ${mod.score_pct >= 80 ? 'score-good' : mod.score_pct >= 50 ? 'score-warn' : 'score-bad'}`}>
                                  {mod.rating}
                                </span>
                              </div>
                            ))}
                          </div>
                        </div>
                      )}
                    </div>
                  </section>

                  {(ctx.governance.skill_tree as { health_pct?: number; total_score?: number; max_score?: number; dimensions?: Record<string, { score: number; stars?: string }> })?.health_pct != null && (
                    <section className="gov-modal-section">
                      <div className="gov-modal-section-title">能力图谱</div>
                      <div className="dc-skill-tree gov-modal-skill-tree">
                        <div className="dc-section-title">
                          SIQQIS_CORE能力 <small>
                            ({(ctx.governance.skill_tree as { health_pct: number }).health_pct.toFixed(0)}% · {(ctx.governance.skill_tree as { total_score?: number }).total_score}/{(ctx.governance.skill_tree as { max_score?: number }).max_score})
                          </small>
                        </div>
                        <div className="dc-skill-grid">
                          {Object.entries((ctx.governance.skill_tree as { dimensions?: Record<string, { score: number; stars?: string }> }).dimensions || {}).map(([name, dim]) => (
                            <div key={name} className="dc-skill-item">
                              <span className="dc-skill-label">{ctx.skillDimLabel(name)}</span>
                              <div className="dc-dim-bar-wrap">
                                <div
                                  className={`dc-dim-bar ${dim.score >= 3.5 ? 'bar-good' : dim.score >= 2.5 ? 'bar-warn' : 'bar-bad'}`}
                                  style={{ width: `${(dim.score / 4) * 100}%` }}
                                />
                              </div>
                              <span className="dc-skill-stars">{dim.stars}</span>
                            </div>
                          ))}
                        </div>
                        {(ctx.governance.connectivity as { total_capabilities?: number; edges?: number; by_dimension?: Record<string, { count: number; ids: string[] }> }) && (
                          <div className="dc-connectivity gov-modal-connectivity">
                            <div className="dc-conn-header">
                              连通性图谱 · {(ctx.governance.connectivity as { total_capabilities: number }).total_capabilities} 能力 · {(ctx.governance.connectivity as { edges: number }).edges} 条数据流
                            </div>
                            <div className="dc-conn-grid">
                              {Object.entries((ctx.governance.connectivity as { by_dimension: Record<string, { count: number; ids: string[] }> }).by_dimension || {}).map(([dimName, dim]) => (
                                <div key={dimName} className="dc-conn-dim">
                                  <span className="dc-conn-dim-name">{ctx.moduleLabel(dimName) || ctx.dimLabel(dimName) || dimName}</span>
                                  <span className="dc-conn-dim-count">{dim.count}</span>
                                  <div className="dc-conn-caps">
                                    {dim.ids.map((cap) => (
                                      <span key={cap} className="dc-conn-cap" title={cap}>●</span>
                                    ))}
                                  </div>
                                </div>
                              ))}
                            </div>
                          </div>
                        )}
                      </div>
                    </section>
                  )}

                  {/* P2-P7: 体征仪表盘 · 漂移探针 · 防火墙 · 历史记录 */}
                  <section className="gov-modal-section">
                    <div className="gov-modal-section-title">体征仪表盘</div>
                    <VitalsDashboardPanel vitals={ctx.governance.vitals_alerts as VitalsAlerts | undefined} />
                  </section>
                  <section className="gov-modal-section">
                    <div className="gov-modal-section-title">漂移探针</div>
                    <DriftProbePanel
                      drift={ctx.governance.drift as DriftGovernance | undefined}
                      onRefresh={() => ctx.fetchAll()}
                    />
                  </section>
                  <section className="gov-modal-section">
                    <div className="gov-modal-section-title">防火墙观测</div>
                    <FirewallPanel
                      verdict={ctx.governance.firewall_verdict as FirewallVerdict | undefined}
                    />
                  </section>
                  <section className="gov-modal-section">
                    <div className="gov-modal-section-title">治理历史</div>
                    <GovernanceHistoryPanel />
                  </section>
                </>
              ) : (
                <div className="empty">暂无检查结果，点击治理卡片中的「🔍 立即检查」运行一次</div>
              )}
            </div>
          </div>
        </div>
      )}

      {ctx.confirmDialog.show && (
        <div
          className="modal-overlay confirm-overlay"
          onClick={(e) => e.target === e.currentTarget && ctx.setConfirmDialog((p) => ({ ...p, show: false }))}
        >
          <div className="confirm-box">
            <div className="confirm-icon">⚠️</div>
            <div className="confirm-title">确认执行</div>
            <div className="confirm-cmd">{ctx.confirmDialog.command}</div>
            <div className="confirm-risk">{ctx.confirmDialog.risk}</div>
            <div className="confirm-btns">
              <button className="btn btn-cancel" onClick={() => ctx.setConfirmDialog((p) => ({ ...p, show: false }))}>
                取消
              </button>
              <button
                className="btn btn-danger-fill"
                onClick={() => ctx.confirmDialog.onOk?.()}
              >
                确认执行
              </button>
            </div>
          </div>
        </div>
      )}
    </>
  );
}
