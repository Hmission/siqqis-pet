/**
 * 天眼面板 — 全局态势一页纸
 * 消费 GET /api/siqqis/skyeye
 */
import React, { useEffect, useState, useCallback } from 'react';

interface DeclarationDriftData {
  timestamp?: string;
  total?: number;
  by_category?: Record<string, number>;
  by_severity?: Record<string, number>;
  top_drifts?: { id?: string; severity?: string; category?: string }[];
  note?: string;
}

interface SkyeyeData {
  timestamp?: string;
  data_continuity_note?: string;
  observable_data_classes?: Record<string, string>;
  governance?: {
    score: number;
    passed: number;
    failed: number;
    total: number;
    failed_items?: { name: string; detail: string }[];
  };
  nine_chains?: Record<string, { score: number; status: string }>;
  bridges?: {
    healthy: number;
    total: number;
    details?: Record<string, { score: number; status: string }>;
  };
  hotspots?: { type: string; chain?: string; name?: string; score?: number; detail?: string }[];
  maturity_711?: { average_pct: number; module_count: number };
  decoupling?: { overall: number; reverse_violations: number };
  self_description?: { coverage_pct: number };
  daemon?: { status: string };
  inbox_pending?: number;
  weakest_chain?: string;
}

const CHAIN_LABELS: Record<string, string> = {
  intelligence: '智能链',
  trust: '信任链',
  cognitive: '认知链',
  governance: '治理链',
  evolution: '演化链',
  business: '业务链',
  observable: '可观测链',
  dev: '开发链',
  infra: '基础设施链',
};

const BRIDGE_LABELS: Record<string, string> = {
  trust_gate: '信任闸门',
  audit_trail: '审计追踪',
  governance_eval: '治理评估',
  evolution_drive: '演化驱动',
  business_feedback: '业务反馈',
  cognitive_sync: '认知同步',
};

function scoreColor(score: number): string {
  if (score >= 80) return '#22c55e';
  if (score >= 60) return '#eab308';
  return '#ef4444';
}

function statusBadge(status: string): string {
  if (status === 'healthy' || status === 'running') return '🟢';
  if (status === 'warning' || status === 'degraded' || status === 'partial') return '🟡';
  if (status === 'critical' || status === 'broken') return '🔴';
  return '⚪';
}

export function SkyeyePanel({ visible }: { visible: boolean }) {
  const [data, setData] = useState<SkyeyeData | null>(null);
  const [drift, setDrift] = useState<DeclarationDriftData | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');

  const fetchData = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const [resMain, resDrift] = await Promise.all([
        fetch('/api/siqqis/skyeye'),
        fetch('/api/siqqis/skyeye/declaration-drift'),
      ]);
      if (!resMain.ok) throw new Error(`HTTP ${resMain.status}`);
      setData(await resMain.json());
      if (resDrift.ok) {
        setDrift(await resDrift.json());
      } else {
        setDrift(null);
      }
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : '加载失败');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (visible) fetchData();
  }, [visible, fetchData]);

  if (!visible) return null;

  if (loading && !data) {
    return <div className="skyeye-panel"><p className="skyeye-loading">加载天眼数据中...</p></div>;
  }
  if (error && !data) {
    return (
      <div className="skyeye-panel">
        <p className="skyeye-error">天眼加载失败: {error}</p>
        <button type="button" className="skyeye-retry-btn" onClick={fetchData}>重试</button>
      </div>
    );
  }
  if (!data) return null;

  const gov = data.governance;
  const chains = data.nine_chains || {};
  const bridges = data.bridges;
  const hotspots = data.hotspots || [];

  return (
    <div className="skyeye-panel">
      <div className="skyeye-header">
        <h3 className="skyeye-title">天眼态势总览</h3>
        <button type="button" className="skyeye-refresh" onClick={fetchData} disabled={loading}>
          {loading ? '刷新中...' : '刷新'}
        </button>
      </div>

      {/* 治理总分仪表盘 */}
      <div className="skyeye-grid">
        <div className="skyeye-card skyeye-card-score">
          <div className="skyeye-score-ring" style={{ borderColor: scoreColor(gov?.score || 0) }}>
            <span className="skyeye-score-value">{gov?.score ?? '-'}</span>
          </div>
          <div className="skyeye-score-meta">
            <span className="skyeye-score-label">治理总分</span>
            <span className="skyeye-score-detail">
              {gov?.passed ?? 0} 通过 / {gov?.failed ?? 0} 失败 / {gov?.total ?? 0} 总计
            </span>
          </div>
        </div>

        <div className="skyeye-card">
          <div className="skyeye-card-title">711 成熟度</div>
          <div className="skyeye-metric-big" style={{ color: scoreColor(data.maturity_711?.average_pct || 0) }}>
            {data.maturity_711?.average_pct?.toFixed(0) ?? '-'}%
          </div>
          <div className="skyeye-metric-sub">{data.maturity_711?.module_count ?? 0} 模块</div>
        </div>

        <div className="skyeye-card">
          <div className="skyeye-card-title">解耦分</div>
          <div className="skyeye-metric-big" style={{ color: scoreColor(data.decoupling?.overall || 0) }}>
            {data.decoupling?.overall ?? '-'}
          </div>
          <div className="skyeye-metric-sub">{data.decoupling?.reverse_violations ?? 0} 条反向依赖</div>
        </div>

        <div className="skyeye-card">
          <div className="skyeye-card-title">守护进程</div>
          <div className="skyeye-metric-big">
            {statusBadge(data.daemon?.status || 'unknown')} {data.daemon?.status === 'running' ? '在线' : data.daemon?.status || '未知'}
          </div>
          <div className="skyeye-metric-sub">收件箱 {data.inbox_pending ?? 0} 条待处理</div>
        </div>

        <div className="skyeye-card">
          <div className="skyeye-card-title">声明漂移</div>
          <div
            className="skyeye-metric-big"
            style={{ color: scoreColor(drift?.total != null && drift.total > 50 ? 40 : 85) }}
          >
            {drift?.total ?? '—'}
          </div>
          <div className="skyeye-metric-sub">
            {drift?.note
              ? drift.note.slice(0, 80)
              : `高 ${drift?.by_severity?.high ?? 0} · 警 ${drift?.by_severity?.warn ?? 0} · 信息 ${drift?.by_severity?.info ?? 0}`}
          </div>
        </div>
      </div>

      {data.data_continuity_note && (
        <div className="skyeye-section skyeye-continuity-note">
          <h4 className="skyeye-section-title">数据连续性说明</h4>
          <p className="skyeye-continuity-text">{data.data_continuity_note}</p>
          {data.observable_data_classes && Object.keys(data.observable_data_classes).length > 0 && (
            <ul className="skyeye-dc-list">
              {Object.entries(data.observable_data_classes).map(([id, dc]) => (
                <li key={id}>
                  <code>{id}</code>: {dc || '—'}
                  {(dc === 'session' || dc === 'event') && (
                    <span className="skyeye-dc-hint">（无活跃会话时非连续写入属正常）</span>
                  )}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}

      {/* 九链健康条形图 */}
      <div className="skyeye-section">
        <h4 className="skyeye-section-title">九链健康</h4>
        <div className="skyeye-chains">
          {Object.entries(chains).map(([cid, cdata]) => {
            const score = typeof cdata === 'object' ? (cdata?.score ?? 0) : 0;
            const pct = Math.min(100, Math.max(0, score));
            return (
              <div key={cid} className="skyeye-chain-row">
                <span className="skyeye-chain-label">{CHAIN_LABELS[cid] || cid}</span>
                <div className="skyeye-chain-bar-bg">
                  <div
                    className="skyeye-chain-bar-fill"
                    style={{ width: `${pct}%`, backgroundColor: scoreColor(pct) }}
                  />
                </div>
                <span className="skyeye-chain-score">{score}</span>
              </div>
            );
          })}
        </div>
      </div>

      {/* 跨链桥状态 */}
      {bridges && (
        <div className="skyeye-section">
          <h4 className="skyeye-section-title">
            跨链桥 ({bridges.healthy}/{bridges.total} 健康)
          </h4>
          <div className="skyeye-bridges">
            {Object.entries(bridges.details || {}).map(([bid, bdata]) => (
              <div key={bid} className="skyeye-bridge-item">
                <span>{statusBadge(typeof bdata === 'object' ? (bdata?.status || '') : '')}</span>
                <span className="skyeye-bridge-label">{BRIDGE_LABELS[bid] || bid}</span>
                <span className="skyeye-bridge-score">
                  {typeof bdata === 'object' ? bdata?.score ?? 0 : 0}
                </span>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* 热点列表 */}
      {hotspots.length > 0 && (
        <div className="skyeye-section">
          <h4 className="skyeye-section-title">热点与告警</h4>
          <ul className="skyeye-hotspot-list">
            {hotspots.map((h, i) => (
              <li key={i} className="skyeye-hotspot-item">
                <span className="skyeye-hotspot-type">
                  {h.type === 'weakest_chain' ? '🔗 最弱链路' : '⚠️ 治理失败'}
                </span>
                <span className="skyeye-hotspot-detail">
                  {h.chain && `${CHAIN_LABELS[h.chain] || h.chain} `}
                  {h.name && h.name}
                  {h.score != null && ` (${h.score})`}
                  {h.detail && ` — ${h.detail}`}
                </span>
              </li>
            ))}
          </ul>
        </div>
      )}

      {/* 自描述覆盖率 */}
      <div className="skyeye-section">
        <h4 className="skyeye-section-title">自描述覆盖率</h4>
        <div className="skyeye-chain-row">
          <span className="skyeye-chain-label">Docstring</span>
          <div className="skyeye-chain-bar-bg">
            <div
              className="skyeye-chain-bar-fill"
              style={{
                width: `${data.self_description?.coverage_pct || 0}%`,
                backgroundColor: scoreColor(data.self_description?.coverage_pct || 0),
              }}
            />
          </div>
          <span className="skyeye-chain-score">{data.self_description?.coverage_pct ?? 0}%</span>
        </div>
      </div>
    </div>
  );
}
