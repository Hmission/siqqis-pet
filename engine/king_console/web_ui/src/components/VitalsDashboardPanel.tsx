/**
 * 体征仪表盘 — ECG/EEG/告警列表
 * P1: 8099 治理链低风险赋能
 */
import React from 'react';
import type { VitalsAlerts } from '../types';

interface Props {
  vitals?: VitalsAlerts;
}

export const VitalsDashboardPanel: React.FC<Props> = ({ vitals }) => {
  if (!vitals) return null;

  const { ecg, eeg, alerts, total_alerts, hotspots } = vitals;

  // SVG 脉冲曲线 — 简单正弦模拟 (实际数据应来自 ecg)
  const pulsePoints = ecg?.bpm
    ? Array.from({ length: 40 }, (_, i) => {
        const x = i * 8;
        const base = 30;
        const beat = Math.sin((i / 40) * Math.PI * 2 * (ecg.bpm / 60)) * 15;
        const spike = i % 10 === 0 ? 20 : 0;
        return `${x},${base + beat + spike}`;
      }).join(' ')
    : '';

  return (
    <div className="vitals-dashboard">
      {/* ECG 脉冲 */}
      <div className="vitals-card vitals-ecg">
        <div className="vitals-card-title">ECG 脉搏</div>
        <svg viewBox="0 0 320 70" className="vitals-ecg-svg" preserveAspectRatio="none">
          <polyline
            points={pulsePoints || '0,40 320,40'}
            fill="none"
            stroke="#5b8def"
            strokeWidth="2"
            strokeLinecap="round"
            strokeLinejoin="round"
          />
        </svg>
        <div className="vitals-ecg-bpm">{ecg?.bpm ?? '--'} BPM</div>
      </div>

      {/* EEG 波段 */}
      <div className="vitals-card vitals-eeg">
        <div className="vitals-card-title">EEG 脑波</div>
        <div className="vitals-eeg-bands">
          {[
            { key: 'alpha', label: 'α', val: eeg?.alpha, hue: 200 },
            { key: 'beta', label: 'β', val: eeg?.beta, hue: 140 },
            { key: 'theta', label: 'θ', val: eeg?.theta, hue: 50 },
            { key: 'delta', label: 'δ', val: eeg?.delta, hue: 340 },
          ].map((band) => (
            <div key={band.key} className="vitals-eeg-band">
              <div className="vitals-eeg-label">{band.label}</div>
              <div className="vitals-eeg-bar-track">
                <div
                  className="vitals-eeg-bar-fill"
                  style={{
                    height: `${Math.min((band.val ?? 0) * 100, 100)}%`,
                    backgroundColor: `hsl(${band.hue}, 70%, 55%)`,
                  }}
                />
              </div>
              <div className="vitals-eeg-val">{((band.val ?? 0) * 100).toFixed(0)}%</div>
            </div>
          ))}
        </div>
      </div>

      {/* 告警列表 */}
      <div className="vitals-card vitals-alerts-card">
        <div className="vitals-card-title">
          告警列表
          {total_alerts > 0 && <span className="vitals-alert-badge">{total_alerts}</span>}
        </div>
        {alerts && alerts.length > 0 ? (
          <div className="vitals-alert-list">
            {alerts.slice(0, 8).map((alert, i) => (
              <div key={i} className={`vitals-alert-item vitals-alert-${alert.severity}`}>
                <span className="vitals-alert-kind">{alert.kind}</span>
                <span className="vitals-alert-title">{alert.title || alert.body}</span>
                <span className="vitals-alert-ts">{alert.ts?.slice(11, 19)}</span>
              </div>
            ))}
          </div>
        ) : (
          <div className="vitals-alert-empty">暂无告警</div>
        )}
      </div>

      {/* 热点模块 */}
      {hotspots && hotspots.length > 0 && (
        <div className="vitals-card vitals-hotspots">
          <div className="vitals-card-title">热点模块</div>
          <div className="vitals-hotspot-list">
            {hotspots.slice(0, 6).map((h, i) => (
              <div key={i} className={`vitals-hotspot-item vitals-hotspot-${h.severity}`}>
                <span className="vitals-hotspot-module">{h.module}</span>
                <span className="vitals-hotspot-severity">{h.severity}</span>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
};
