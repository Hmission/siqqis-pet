import React, { useState, useEffect } from 'react';
import type { GovHistoryEntry } from '../types';

export function GovernanceHistoryPanel() {
  const [expanded, setExpanded] = useState(false);
  const [history, setHistory] = useState<GovHistoryEntry[]>([]);
  const [loading, setLoading] = useState(false);

  const fetchHistory = async () => {
    setLoading(true);
    try {
      const resp = await fetch('/api/governance/history');
      const data = await resp.json();
      if (data.history) {
        setHistory(data.history);
      }
    } catch {
      // silently fail
    }
    setLoading(false);
  };

  useEffect(() => {
    if (expanded && history.length === 0) {
      fetchHistory();
    }
  }, [expanded]);

  return (
    <div className="gov-history-panel">
      <h4>
        治理历史记录
        <button className="gov-btn-sm" onClick={() => setExpanded(!expanded)}>
          {expanded ? '收起' : '展开'}
        </button>
      </h4>
      {expanded && (
        <div className="gov-history-list">
          {loading && <p className="gov-history-loading">加载中...</p>}
          {!loading && history.length === 0 && <p className="gov-history-empty">暂无历史记录</p>}
          {!loading && history.map((entry) => (
            <div key={entry.id} className={`gov-history-item gov-history-${entry.type}`}>
              <span className="gov-history-type">{entry.type === 'alert' ? '🔔' : '📋'}</span>
              <span className="gov-history-ts">{entry.ts?.slice(0, 19)?.replace('T', ' ')}</span>
              <span className="gov-history-summary">{entry.summary?.slice(0, 80)}</span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
