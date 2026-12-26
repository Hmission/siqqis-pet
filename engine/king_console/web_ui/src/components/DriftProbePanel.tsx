import React, { useState } from 'react';
import type { DriftGovernance } from '../types';

interface Props {
  drift?: DriftGovernance;
  onRefresh?: () => void;
}

export function DriftProbePanel({ drift, onRefresh }: Props) {
  const [resetting, setResetting] = useState(false);
  const [resetMsg, setResetMsg] = useState('');

  const handleReset = async () => {
    setResetting(true);
    setResetMsg('');
    try {
      const resp = await fetch('/api/governance/drift/reset', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ reason: 'console_reset' }) });
      const data = await resp.json();
      setResetMsg(data.ok ? '基线已重置 ✓' : '重置失败: ' + (data.error || ''));
    } catch (e: unknown) {
      setResetMsg('请求异常: ' + String(e));
    }
    setResetting(false);
  };

  if (!drift) {
    return (
      <div className="gov-drift-panel">
        <h4>漂移探针</h4>
        <p className="gov-drift-empty">暂无数据（session_closure 生成伪稳定性报告后可见）</p>
      </div>
    );
  }

  const catColors: Record<string, string> = {
    high: '#e74c3c', warn: '#f39c12', info: '#3498db',
  };
  const maxSev = Math.max(1, drift.by_severity?.high || 0, drift.by_severity?.warn || 0, drift.by_severity?.info || 0);

  return (
    <div className="gov-drift-panel">
      <h4>漂移探针 <span className="drift-total-badge">{drift.total_drifts} 项</span></h4>
      <div className="drift-severity-row">
        {['high', 'warn', 'info'].map((sev) => {
          const count = drift.by_severity?.[sev] || 0;
          return (
            <div key={sev} className="drift-sev-item">
              <span className="drift-sev-label">{sev}</span>
              <div className="drift-sev-bar-bg">
                <div className="drift-sev-bar" style={{ width: `${(count / maxSev) * 100}%`, background: catColors[sev] || '#666' }} />
              </div>
              <span className="drift-sev-count">{count}</span>
            </div>
          );
        })}
      </div>
      <div className="drift-category-row">
        {Object.entries(drift.by_category || {}).slice(0, 8).map(([cat, count]) => (
          <span key={cat} className="drift-cat-tag" title={cat}>{cat.split('_')[0]}:{count}</span>
        ))}
      </div>
      {drift.samples && drift.samples.length > 0 && (
        <details className="drift-samples-detail">
          <summary>最近样本 ({drift.samples.length} 条)</summary>
          <div className="drift-samples-list">
            {drift.samples.slice(-10).reverse().map((s, i) => (
              <div key={i} className="drift-sample-item">
                <span className={`drift-sample-sev drift-sev-${s.severity}`}>{s.severity}</span>
                <code className="drift-sample-id">{s.drift_id?.slice(0, 60)}</code>
              </div>
            ))}
          </div>
        </details>
      )}
      <div className="drift-actions">
        <button className="gov-btn-sm" onClick={handleReset} disabled={resetting}>
          {resetting ? '重置中...' : '重置基线'}
        </button>
        {onRefresh && <button className="gov-btn-sm" onClick={onRefresh}>刷新</button>}
        {resetMsg && <span className="drift-reset-msg">{resetMsg}</span>}
      </div>
    </div>
  );
}
