import React, { useState, useEffect } from 'react';
import { DriftProbePanel } from './DriftProbePanel';
import { GovBriefModal } from './GovBriefModal';
import { FirewallPanel } from './FirewallPanel';
import { GovernanceHistoryPanel } from './GovernanceHistoryPanel';
import { VitalsDashboardPanel } from './VitalsDashboardPanel';
import { RestartViolationsPanel } from './RestartViolationsPanel';
import type { DriftGovernance, FirewallVerdict, VitalsAlerts } from '../types';

interface GovPageState {
  score: number;
  passed: number;
  failed: number;
  last_check: string;
  drift?: DriftGovernance;
  firewall_verdict?: FirewallVerdict;
  vitals_alerts?: VitalsAlerts;
  ml_status?: Record<string, unknown>;
  batch_loading: boolean;
}

export function GovernanceCenterPage() {
  const [briefOpen, setBriefOpen] = useState(false);
  const [state, setState] = useState<GovPageState>({
    score: 0, passed: 0, failed: 0, last_check: '', batch_loading: true,
  });

  const fetchAll = async () => {
    setState((s) => ({ ...s, batch_loading: true }));
    try {
      const [govResp, batchResp] = await Promise.all([
        fetch('/api/governance').then(r => r.json()),
        fetch('/api/governance/batch-check', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' }).then(r => r.json()),
      ]);
      const results = batchResp.results || {};
      setState({
        score: govResp.score || 0,
        passed: govResp.passed || 0,
        failed: govResp.failed || 0,
        last_check: govResp.last_check_time || '',
        drift: results.drift_pseudo || undefined,
        firewall_verdict: results.firewall_verdict || undefined,
        vitals_alerts: results.vitals_alerts || undefined,
        ml_status: results.firewall_ml || undefined,
        batch_loading: false,
      });
    } catch {
      setState((s) => ({ ...s, batch_loading: false }));
    }
  };

  useEffect(() => { fetchAll(); }, []);

  return (
    <div className="gov-center-page">
      <div className="gov-center-header">
        <h2>🏛 治理中心</h2>
        <div className="gov-center-actions">
          <button className="gov-btn" onClick={() => setBriefOpen(true)}>生成简报</button>
          <button className="gov-btn" onClick={fetchAll} disabled={state.batch_loading}>
            {state.batch_loading ? '刷新中...' : '刷新'}
          </button>
          <a href="/" className="gov-center-back">← 返回控制台</a>
        </div>
      </div>
      <div className="gov-center-grid">
        <div className="gov-center-card gov-card-score">
          <h4>治理评分</h4>
          <div className="gov-score-ring">
            <span className="gov-score-num">{state.score}</span>
            <span className="gov-score-max">/100</span>
          </div>
          <p>通过: {state.passed} | 失败: {state.failed}</p>
          <p className="gov-check-ts">最近检查: {state.last_check?.slice(0, 19)?.replace('T', ' ') || '-'}</p>
        </div>
        <div className="gov-center-card gov-card-brief">
          <h4>巡检明细</h4>
          <GovBriefModal visible={briefOpen} onClose={() => setBriefOpen(false)} />
          <p className="gov-card-hint">点击「生成简报」面板查看详情</p>
        </div>
        <div className="gov-center-card gov-card-drift">
          <DriftProbePanel drift={state.drift} onRefresh={fetchAll} />
        </div>
        <div className="gov-center-card gov-card-fw">
          <FirewallPanel verdict={state.firewall_verdict} mlStatus={state.ml_status} />
        </div>
        <div className="gov-center-card gov-card-vitals">
          <VitalsDashboardPanel vitals={state.vitals_alerts} />
        </div>
        <div className="gov-center-card gov-card-violations">
          <RestartViolationsPanel />
        </div>
        <div className="gov-center-card gov-card-history">
          <GovernanceHistoryPanel />
        </div>
      </div>
    </div>
  );
}
