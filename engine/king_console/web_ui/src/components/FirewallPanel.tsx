import React from 'react';
import type { FirewallVerdict } from '../types';

interface Props {
  verdict?: FirewallVerdict;
  mlStatus?: Record<string, unknown>;
  coverage?: Record<string, unknown>;
  correlation?: Record<string, unknown>;
}

export function FirewallPanel({ verdict, mlStatus }: Props) {
  return (
    <div className="gov-fw-panel">
      <h4>🛡 防火墙观测</h4>
      {!verdict ? (
        <p className="gov-fw-empty">暂无防火墙裁决数据</p>
      ) : (
        <>
          <div className="gov-fw-row">
            <span className="gov-fw-label">裁决:</span>
            <span className={`gov-fw-verdict gov-fw-${verdict.verdict}`}>{verdict.verdict}</span>
            <span className="gov-fw-scan">{verdict.scan_type}</span>
          </div>
          <div className="gov-fw-row">
            <span className="gov-fw-label">可疑信号:</span>
            <span className={verdict.suspicious_signal_count > 0 ? 'gov-fw-warn' : 'gov-fw-ok'}>
              {verdict.suspicious_signal_count}
            </span>
          </div>
          {verdict.signals && verdict.signals.length > 0 && (
            <details className="gov-fw-detail">
              <summary>信号列表 ({verdict.signals.length})</summary>
              <div className="gov-fw-signals">
                {verdict.signals.map((s, i) => (
                  <div key={i} className={`gov-fw-signal ${s.suspicious ? 'suspicious' : 'clean'}`}>
                    <span className="fw-sig-name">{s.signal}</span>
                    <span className={`fw-sig-status ${s.suspicious ? 'warn' : 'ok'}`}>
                      {s.suspicious ? '⚠' : '✓'}
                    </span>
                  </div>
                ))}
              </div>
            </details>
          )}
          <div className="gov-fw-row">
            <span className="gov-fw-label">时间:</span>
            <span className="gov-fw-ts">{verdict.ts}</span>
          </div>
        </>
      )}
      {mlStatus && (
        <div className="gov-fw-ml">
          <details>
            <summary>ML 训练状态</summary>
            <pre className="gov-fw-ml-pre">{JSON.stringify(mlStatus, null, 2).slice(0, 500)}</pre>
          </details>
        </div>
      )}
    </div>
  );
}
