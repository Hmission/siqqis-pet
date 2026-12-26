/**
 * 北极星指示器 — 治理方向+主权秩序统一投影
 * 消费 GET /api/siqqis/north-star/unified
 */
import React, { useEffect, useState, useCallback } from 'react';

interface NorthStarDim {
  score?: number;
  trend?: string;
  failed_checks?: number;
  maturity_avg?: number;
  status?: string;
  daemon_status?: string;
  main_service_healthy?: boolean;
  session_bound?: boolean;
  loop_overall?: string;
  loop_completeness_pct?: number;
}

interface NorthStarData {
  timestamp?: string;
  north_star?: {
    color: string;
    governance?: NorthStarDim;
    sovereignty?: NorthStarDim;
    evolution?: NorthStarDim;
    key_signals?: string[];
  };
}

const COLOR_MAP: Record<string, { bg: string; text: string; label: string }> = {
  green: { bg: '#22c55e', text: '#ffffff', label: '全局健康' },
  amber: { bg: '#f59e0b', text: '#ffffff', label: '部分异常' },
  yellow: { bg: '#eab308', text: '#1a1a1a', label: '需要关注' },
  red: { bg: '#ef4444', text: '#ffffff', label: '紧急处理' },
};

function dimStatusIcon(status?: string): string {
  if (status === 'healthy' || status === 'clear') return '🟢';
  if (status === 'warning' || status === 'degraded' || status === 'partial') return '🟡';
  if (status === 'critical' || status === 'broken') return '🔴';
  return '⚪';
}

function trendArrow(trend?: string): string {
  if (trend === 'improving') return '↑';
  if (trend === 'declining') return '↓';
  return '→';
}

export function NorthStarIndicator({ visible }: { visible: boolean }) {
  const [data, setData] = useState<NorthStarData | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');

  const fetchData = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const res = await fetch('/api/siqqis/north-star/unified');
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      setData(await res.json());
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
    return <div className="northstar-panel"><p className="skyeye-loading">加载北极星数据中...</p></div>;
  }
  if (error && !data) {
    return (
      <div className="northstar-panel">
        <p className="skyeye-error">北极星加载失败: {error}</p>
        <button type="button" className="skyeye-retry-btn" onClick={fetchData}>重试</button>
      </div>
    );
  }
  if (!data?.north_star) return null;

  const ns = data.north_star;
  const colorInfo = COLOR_MAP[ns.color] || COLOR_MAP.yellow;

  return (
    <div className="northstar-panel">
      <div className="northstar-header">
        <div className="northstar-beacon" style={{ backgroundColor: colorInfo.bg, color: colorInfo.text }}>
          <span className="northstar-beacon-star">★</span>
          <span className="northstar-beacon-label">{colorInfo.label}</span>
        </div>
        <button type="button" className="skyeye-refresh" onClick={fetchData} disabled={loading}>
          {loading ? '...' : '刷新'}
        </button>
      </div>

      <div className="northstar-dims">
        <div className="northstar-dim-card">
          <div className="northstar-dim-header">
            <span>{dimStatusIcon(ns.governance?.status)}</span>
            <span className="northstar-dim-title">治理方向</span>
            <span className="northstar-dim-trend">{trendArrow(ns.governance?.trend)}</span>
          </div>
          <div className="northstar-dim-body">
            <div className="northstar-dim-score">{ns.governance?.score ?? '-'}</div>
            <div className="northstar-dim-detail">
              711均值 {ns.governance?.maturity_avg?.toFixed(0) ?? '-'}%
              {ns.governance?.failed_checks ? ` · ${ns.governance.failed_checks} 项失败` : ''}
            </div>
          </div>
        </div>

        <div className="northstar-dim-card">
          <div className="northstar-dim-header">
            <span>{dimStatusIcon(ns.sovereignty?.status)}</span>
            <span className="northstar-dim-title">主权秩序</span>
          </div>
          <div className="northstar-dim-body">
            <div className="northstar-dim-detail">
              守护进程 {ns.sovereignty?.daemon_status === 'running' ? '在线' : ns.sovereignty?.daemon_status || '未知'}
              {ns.sovereignty?.main_service_healthy ? ' · 主服务正常' : ' · 主服务异常'}
            </div>
          </div>
        </div>

        <div className="northstar-dim-card">
          <div className="northstar-dim-header">
            <span>{dimStatusIcon(ns.evolution?.status)}</span>
            <span className="northstar-dim-title">演化闭环</span>
          </div>
          <div className="northstar-dim-body">
            <div className="northstar-dim-detail">
              闭合度 {ns.evolution?.loop_completeness_pct ?? 0}%
              · {ns.evolution?.loop_overall || '未知'}
            </div>
          </div>
        </div>
      </div>

      {(ns.key_signals?.length ?? 0) > 0 && (
        <div className="northstar-signals">
          <h4 className="northstar-signals-title">关键信号</h4>
          <ul className="northstar-signal-list">
            {ns.key_signals!.map((sig, i) => (
              <li key={i} className="northstar-signal-item">⚡ {sig}</li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
