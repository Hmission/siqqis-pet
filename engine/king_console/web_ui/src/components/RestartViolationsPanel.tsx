/**
 * 违规列表面板 — Restart Intent Protocol 违规记录展示
 * 读 /api/governance/restart-violations 展示最近违规
 */
import React, { useEffect, useState } from 'react';

interface ViolationEntry {
  ts: string;
  port: number;
  service: string;
  reason: string;
  agent_id: string;
  detail: string;
}

interface ViolationsData {
  violations: ViolationEntry[];
  total: number;
  last_24h: number;
}

export const RestartViolationsPanel: React.FC = () => {
  const [data, setData] = useState<ViolationsData | null>(null);
  const [loading, setLoading] = useState(true);

  const fetchViolations = async () => {
    setLoading(true);
    try {
      const resp = await fetch('/api/governance/restart-violations').then(r => r.json());
      setData({
        violations: resp.violations || [],
        total: resp.total || 0,
        last_24h: resp.last_24h || 0,
      });
    } catch {
      // 静默失败
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => { fetchViolations(); }, []);

  return (
    <div className="restart-violations-panel">
      <div className="vitals-card-title">
        违规列表
        {data && data.last_24h > 0 && (
          <span className="vitals-alert-badge">{data.last_24h}</span>
        )}
      </div>

      {loading && <div className="vitals-alert-empty">加载中...</div>}

      {!loading && (!data || data.violations.length === 0) && (
        <div className="vitals-alert-empty">暂无违规记录</div>
      )}

      {!loading && data && data.violations.length > 0 && (
        <div className="vitals-alert-list">
          {data.violations.slice(0, 8).map((v, i) => (
            <div key={i} className="vitals-alert-item vitals-alert-high">
              <span className="vitals-alert-kind">{v.service || `:${v.port}`}</span>
              <span className="vitals-alert-title">
                {v.reason}
                {v.agent_id && <small style={{ opacity: 0.6, marginLeft: 6 }}>({v.agent_id})</small>}
              </span>
              <span className="vitals-alert-ts">{v.ts?.slice(11, 19)}</span>
            </div>
          ))}
          {data.total > 8 && (
            <div className="vitals-alert-item" style={{ opacity: 0.5, fontSize: '0.85em' }}>
              共 {data.total} 条记录，近24h {data.last_24h} 条
            </div>
          )}
        </div>
      )}
    </div>
  );
};
