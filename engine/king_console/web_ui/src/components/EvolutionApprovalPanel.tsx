/**
 * 演化建议审批面板 — 展示 pending 建议，提供 accept/reject 操作
 * 消费 GET /api/siqqis/evolution/pending
 *      POST /api/siqqis/evolution/accept/:id
 *      POST /api/siqqis/evolution/reject/:id
 *      GET /api/siqqis/evolution/loop-status
 */
import React, { useEffect, useState, useCallback } from 'react';
import { SignalDashboard } from './SignalDashboard';

interface PendingSuggestion {
  suggestion_id: string;
  created_at: string;
  source: string;
  metrics_snapshot: Record<string, unknown>;
  parent_id?: string;
  /** 后端 _derive_human_summary，避免展示截断 JSON */
  human_summary?: string;
  decision_level?: 'king' | 'system' | 'info';
  decision_label?: string;
}

interface LoopStage {
  status: string;
  detail?: string;
  evidence?: string;
}

interface LoopHealth {
  overall?: string;
  completeness_pct?: number;
  active_count?: number;
  weak_count?: number;
  empty_count?: number;
}

interface LoopData {
  stages?: Record<string, LoopStage>;
  loop_health?: LoopHealth;
}

const STAGE_LABELS: Record<string, string> = {
  perceive: '感知',
  evaluate: '评估',
  suggest: '建议',
  approve: '审批',
  execute: '执行',
  verify: '验证',
  accumulate: '积累',
  score: '评分',
  writeback: '写回',
};

function stageStatusIcon(status: string): string {
  if (status === 'active' || status === 'healthy') return '🟢';
  if (status === 'weak' || status === 'partial') return '🟡';
  if (status === 'empty' || status === 'broken') return '🔴';
  return '⚪';
}

export function EvolutionApprovalPanel({ visible }: { visible: boolean }) {
  const [pending, setPending] = useState<PendingSuggestion[]>([]);
  const [loopData, setLoopData] = useState<LoopData | null>(null);
  const [loading, setLoading] = useState(false);
  const [actionMsg, setActionMsg] = useState('');
  const [error, setError] = useState('');
  const [activeTab, setActiveTab] = useState<'evolution' | 'signals'>('evolution');

  const fetchPending = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const res = await fetch('/api/siqqis/evolution/pending');
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      setPending(data.pending || []);
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : '加载失败');
    } finally {
      setLoading(false);
    }
  }, []);

  const fetchLoop = useCallback(async () => {
    try {
      const res = await fetch('/api/siqqis/evolution/loop-status');
      if (res.ok) {
        setLoopData(await res.json());
      }
    } catch {
      // non-critical
    }
  }, []);

  useEffect(() => {
    if (visible) {
      fetchPending();
      fetchLoop();
    }
  }, [visible, fetchPending, fetchLoop]);

  const handleAction = useCallback(async (action: 'accept' | 'reject', id: string) => {
    setActionMsg('');
    try {
      const res = await fetch(`/api/siqqis/evolution/${action}/${id}`, { method: 'POST' });
      const data = await res.json();
      if (data.ok) {
        setActionMsg(`${action === 'accept' ? '已接受' : '已拒绝'} ${id.slice(0, 8)}`);
        fetchPending();
      } else {
        setActionMsg(`操作失败: ${data.error || '未知错误'}`);
      }
    } catch (e: unknown) {
      setActionMsg(e instanceof Error ? e.message : '操作失败');
    }
  }, [fetchPending]);

  if (!visible) return null;

  return (
    <div className="evolution-panel">
      {/* Tab 切换 — ADR-0211 Wave 2.2 */}
      <div className="evo-tab-bar">
        <button
          type="button"
          className={`evo-tab ${activeTab === 'evolution' ? 'evo-tab-active' : ''}`}
          onClick={() => setActiveTab('evolution')}
        >
          演化建议
        </button>
        <button
          type="button"
          className={`evo-tab ${activeTab === 'signals' ? 'evo-tab-active' : ''}`}
          onClick={() => setActiveTab('signals')}
        >
          信号候选
        </button>
      </div>

      {activeTab === 'evolution' ? (
        <>
          {/* 闭环九段进度 */}
          {loopData?.stages && (
            <div className="evo-loop-section">
              <h4 className="skyeye-section-title">
                演化闭环 ({loopData.loop_health?.completeness_pct ?? 0}% 闭合)
              </h4>
              <div className="evo-loop-stages">
                {Object.entries(loopData.stages).map(([stageId, stage]) => (
                  <div key={stageId} className="evo-loop-stage">
                    <span className="evo-loop-stage-icon">{stageStatusIcon(stage.status)}</span>
                    <span className="evo-loop-stage-name">{STAGE_LABELS[stageId] || stageId}</span>
                    <span className="evo-loop-stage-status">{stage.status}</span>
                  </div>
                ))}
              </div>
              <div className="evo-loop-summary">
                {loopData.loop_health?.active_count ?? 0} 活跃
                · {loopData.loop_health?.weak_count ?? 0} 弱
                · {loopData.loop_health?.empty_count ?? 0} 空
              </div>
            </div>
          )}

          {/* 待审批建议 */}
          <div className="evo-pending-section">
            <div className="skyeye-header">
              <h4 className="skyeye-section-title">待审批建议 ({pending.length})</h4>
              <button type="button" className="skyeye-refresh" onClick={fetchPending} disabled={loading}>
                {loading ? '...' : '刷新'}
              </button>
            </div>

            {actionMsg && <div className="evo-action-msg">{actionMsg}</div>}
            {error && <p className="skyeye-error">{error}</p>}

            {pending.length === 0 && !loading && !error && (
              <p className="evo-empty">暂无待审批建议</p>
            )}

            <div className="evo-pending-list">
              {pending.map((s) => {
                const snapshot = s.metrics_snapshot || {};
                const type = (snapshot.type as string) || '未分类';
                const recommendation =
                  (snapshot.recommendation as string) ||
                  s.human_summary ||
                  JSON.stringify(snapshot).slice(0, 100);
                const priority = (snapshot.priority as string) || 'medium';

                return (
                  <div key={s.suggestion_id} className="evo-pending-card">
                    <div className="evo-pending-header">
                      {s.decision_level === 'king' && (
                        <span className="evo-priority evo-priority-high" style={{background:'rgba(239,68,68,0.35)',color:'#fecaca'}}>{s.decision_label || '需大王决策'}</span>
                      )}
                      {s.decision_level === 'system' && (
                        <span className="evo-priority" style={{background:'rgba(100,116,139,0.3)',color:'#94a3b8'}}>{s.decision_label || '系统可自决'}</span>
                      )}
                      <span className={`evo-priority evo-priority-${priority}`}>{priority}</span>
                      <span className="evo-type">{type}</span>
                      <span className="evo-id">{s.suggestion_id.slice(0, 8)}</span>
                    </div>
                    <div className="evo-pending-body">{recommendation}</div>
                    <div className="evo-pending-meta">
                      <span>{s.created_at?.slice(0, 16) || '-'}</span>
                      <span>来源: {s.source || 'manual'}</span>
                    </div>
                    <div className="evo-pending-actions">
                      <button
                        type="button"
                        className="evo-btn evo-btn-accept"
                        onClick={() => handleAction('accept', s.suggestion_id)}
                      >
                        接受
                      </button>
                      <button
                        type="button"
                        className="evo-btn evo-btn-reject"
                        onClick={() => handleAction('reject', s.suggestion_id)}
                      >
                        拒绝
                      </button>
                    </div>
                  </div>
                );
              })}
            </div>
          </div>
        </>
      ) : (
        <SignalDashboard visible={true} />
      )}
    </div>
  );
}
