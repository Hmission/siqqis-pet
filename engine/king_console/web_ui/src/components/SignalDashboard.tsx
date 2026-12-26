/**
 * 信号仪表盘 — ADR-0211 Wave 2.1
 * 消费 GET /api/monitor/knowledge-governance/signals/stats
 *      GET /api/monitor/knowledge-governance/signals/health
 *      POST /api/monitor/knowledge-governance/signals/bridge
 * 展示十信号进化引擎状态、信号分布、健康度检查、桥接触发。
 */
import React, { useEffect, useState, useCallback } from 'react';

interface SignalStats {
  ok: boolean;
  signal_count?: number;
  by_type?: Record<string, number>;
  by_severity?: Record<string, number>;
  candidate_count?: number;
  candidate_by_status?: Record<string, number>;
  bridge_bridged?: number;
  bridge_last_run?: string | null;
  ledger_total?: number;
  ledger_by_status?: Record<string, number>;
}

interface HealthCheck {
  check: string;
  status: string;
  detail: string;
}

interface SignalHealth {
  ok: boolean;
  overall: string;
  health_pct: number;
  score: string;
  checks: HealthCheck[];
  adr: string;
}

const CHECK_LABELS: Record<string, string> = {
  signal_index: '信号索引',
  candidates: '候选文件',
  bridge: '桥接状态',
  lineage_connection: '谱系连接',
  frontend_panel: '前端面板',
};

function checkStatusIcon(status: string): string {
  if (status === 'ok') return '🟢';
  if (status === 'warn') return '🟡';
  if (status === 'error' || status === 'missing') return '🔴';
  return '⚪';
}

function healthClass(pct: number): string {
  if (pct >= 80) return 'evo-health-ok';
  if (pct >= 50) return 'evo-health-warn';
  return 'evo-health-broken';
}

export function SignalDashboard({ visible }: { visible: boolean }) {
  const [stats, setStats] = useState<SignalStats | null>(null);
  const [health, setHealth] = useState<SignalHealth | null>(null);
  const [loading, setLoading] = useState(false);
  const [bridgeMsg, setBridgeMsg] = useState('');
  const [bridging, setBridging] = useState(false);
  const [error, setError] = useState('');

  const fetchData = useCallback(async () => {
    setLoading(true);
    setError('');
    const base = '/api/monitor/knowledge-governance';
    try {
      const [statsRes, healthRes] = await Promise.all([
        fetch(`${base}/signals/stats`),
        fetch(`${base}/signals/health`),
      ]);
      if (!statsRes.ok) throw new Error(`stats HTTP ${statsRes.status}`);
      const statsData = await statsRes.json();
      setStats(statsData);

      if (healthRes.ok) {
        setHealth(await healthRes.json());
      }
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : '加载失败');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (visible) {
      fetchData();
    }
  }, [visible, fetchData]);

  const handleBridge = useCallback(async () => {
    setBridging(true);
    setBridgeMsg('');
    try {
      const res = await fetch('/api/monitor/knowledge-governance/signals/bridge', {
        method: 'POST',
      });
      const data = await res.json();
      if (data.ok) {
        const bridged = data.bridged_count ?? data.bridged ?? 0;
        setBridgeMsg(`桥接完成：${bridged} 条候选已写入谱系`);
        fetchData();
      } else {
        setBridgeMsg(`桥接失败: ${data.error || '未知错误'}`);
      }
    } catch (e: unknown) {
      setBridgeMsg(e instanceof Error ? e.message : '请求失败');
    } finally {
      setBridging(false);
    }
  }, [fetchData]);

  if (!visible) return null;

  return (
    <div className="evolution-panel">
      {/* 健康度总览 */}
      {health && (
        <div className="evo-loop-section">
          <h4 className="skyeye-section-title">
            信号引擎健康度
            <span className={`evo-health-badge ${healthClass(health.health_pct)}`}>
              {health.overall} · {health.score}
            </span>
          </h4>
          <div className="evo-loop-stages">
            {health.checks.map((c) => (
              <div key={c.check} className="evo-loop-stage">
                <span className="evo-loop-stage-icon">{checkStatusIcon(c.status)}</span>
                <span className="evo-loop-stage-name">{CHECK_LABELS[c.check] || c.check}</span>
                <span className="evo-loop-stage-status">{c.detail}</span>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* 信号统计 */}
      {stats && (
        <div className="evo-pending-section">
          <div className="skyeye-header">
            <h4 className="skyeye-section-title">
              信号统计
              {stats.signal_count != null && (
                <span style={{ color: '#94a3b8', fontWeight: 400 }}>
                  {' '}({stats.signal_count} 信号)
                </span>
              )}
            </h4>
            <button
              type="button"
              className="skyeye-refresh"
              onClick={fetchData}
              disabled={loading}
            >
              {loading ? '...' : '刷新'}
            </button>
          </div>

          {error && <p className="skyeye-error">{error}</p>}

          {/* 按类型分布 */}
          {stats.by_type && Object.keys(stats.by_type).length > 0 && (
            <div className="evo-signal-grid">
              <div className="evo-signal-grid-title">按类型分布</div>
              <div className="drift-category-row">
                {Object.entries(stats.by_type)
                  .sort(([, a], [, b]) => b - a)
                  .map(([type, count]) => (
                    <span key={type} className="drift-cat-tag" title={`${type}: ${count}`}>
                      {type}:{count}
                    </span>
                  ))}
              </div>
            </div>
          )}

          {/* 按严重度分布 */}
          {stats.by_severity && Object.keys(stats.by_severity).length > 0 && (
            <div className="evo-signal-grid">
              <div className="evo-signal-grid-title">按严重度分布</div>
              <div className="drift-category-row">
                {Object.entries(stats.by_severity).map(([sev, count]) => (
                  <span key={sev} className="drift-cat-tag" title={`${sev}: ${count}`}>
                    {sev}:{count}
                  </span>
                ))}
              </div>
            </div>
          )}

          {/* 候选 & 桥接 & 台账 */}
          <div className="evo-signal-grid">
            <div className="evo-signal-grid-title">候选 / 桥接 / 台账</div>
            <div className="evo-loop-summary">
              {stats.candidate_count != null && (
                <span>候选 {stats.candidate_count}</span>
              )}
              {stats.bridge_bridged != null && (
                <span> · 已桥接 {stats.bridge_bridged}</span>
              )}
              {stats.ledger_total != null && (
                <span> · 台账 {stats.ledger_total}</span>
              )}
              {stats.bridge_last_run && (
                <span style={{ color: '#64748b', fontSize: '11px' }}>
                  {' '}· 上次 {String(stats.bridge_last_run).slice(0, 16)}
                </span>
              )}
            </div>
          </div>

          {/* 桥接动作 */}
          <div className="evo-signal-actions">
            <button
              type="button"
              className="evo-btn evo-btn-accept"
              onClick={handleBridge}
              disabled={bridging}
            >
              {bridging ? '桥接中...' : '触发信号桥接'}
            </button>
            {bridgeMsg && (
              <span className={`evo-action-msg ${bridgeMsg.includes('失败') ? 'skyeye-error' : ''}`}>
                {bridgeMsg}
              </span>
            )}
          </div>
        </div>
      )}

      {!stats && !loading && !error && (
        <p className="evo-empty">暂无信号数据（运行 kg_signal_runner.py --save 生成）</p>
      )}
    </div>
  );
}
