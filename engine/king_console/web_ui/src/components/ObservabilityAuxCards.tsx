/**
 * MoE / 组织层 / 演化闭环 轻量卡片
 * GET /api/siqqis/model-health | organization-health | evolution/loop-status
 */
import React, { useEffect, useState, useCallback } from 'react';

interface ObservabilityAuxCardsProps {
  visible: boolean;
}

export function ObservabilityAuxCards({ visible }: ObservabilityAuxCardsProps) {
  const [modelHealth, setModelHealth] = useState<Record<string, unknown> | null>(null);
  const [orgHealth, setOrgHealth] = useState<Record<string, unknown> | null>(null);
  const [evoLoop, setEvoLoop] = useState<Record<string, unknown> | null>(null);
  const [err, setErr] = useState<string>('');

  const load = useCallback(async () => {
    setErr('');
    try {
      const [r1, r2, r3] = await Promise.all([
        fetch('/api/siqqis/model-health').then((r) => r.json()),
        fetch('/api/siqqis/organization-health').then((r) => r.json()),
        fetch('/api/siqqis/evolution/loop-status').then((r) => r.json()),
      ]);
      setModelHealth(r1);
      setOrgHealth(r2);
      setEvoLoop(r3);
    } catch (e) {
      setErr(String(e));
    }
  }, []);

  useEffect(() => {
    if (!visible) return;
    void load();
    const t = window.setInterval(() => void load(), 60000);
    return () => window.clearInterval(t);
  }, [visible, load]);

  if (!visible) return null;

  const cere = modelHealth?.cerebellum_health as Record<string, unknown> | undefined;
  const ch = cere?.layers as
    | Record<string, { n?: number; success_rate?: number | null; avg_latency_ms?: number | null }>
    | undefined;

  const orgLayer = orgHealth?.organization_layer as Record<string, unknown> | undefined;
  const loopH = evoLoop?.loop_health as Record<string, unknown> | undefined;

  return (
    <div className="obs-aux-grid">
      {err && <div className="obs-aux-err">{err}</div>}

      <section className="obs-aux-card">
        <h4 className="obs-aux-title">MoE 层健康</h4>
        {!ch && <p className="obs-aux-muted">加载中或尚无聚合…</p>}
        {ch && (
          <ul className="obs-aux-list">
            {Object.entries(ch).map(([k, v]) => (
              <li key={k}>
                <code>{k}</code>
                {typeof v?.success_rate === 'number' && (
                  <span> · 成功率 {(v.success_rate * 100).toFixed(1)}%</span>
                )}
                {typeof v?.n === 'number' && <span> · n={v.n}</span>}
                {v?.avg_latency_ms != null && <span> · 延迟 {v.avg_latency_ms}ms</span>}
              </li>
            ))}
          </ul>
        )}
      </section>

      <section className="obs-aux-card">
        <h4 className="obs-aux-title">组织层</h4>
        {orgHealth?.wired === false && (
          <p className="obs-aux-muted">{(orgHealth.hint as string) || '未接线'}</p>
        )}
        {orgLayer && (
          <>
            <p>
              <strong>路由</strong> {String(orgLayer.route_decision || '—')}
            </p>
            <p>
              <strong>Spot check</strong> {String(orgLayer.spot_check_verdict || '—')}
            </p>
            <p className="obs-aux-collab">
              <strong>协作链</strong>{' '}
              {Array.isArray(orgLayer.collaboration_chain) && (orgLayer.collaboration_chain as string[]).length
                ? (orgLayer.collaboration_chain as string[]).join(' → ')
                : '—'}
            </p>
          </>
        )}
      </section>

      <section className="obs-aux-card">
        <h4 className="obs-aux-title">演化闭环</h4>
        {loopH && (
          <>
            <p>
              <strong>整体</strong> {String(loopH.overall || '—')}
            </p>
            <p>
              <strong>闭合度</strong>{' '}
              {typeof loopH.completeness_pct === 'number' ? `${loopH.completeness_pct}%` : '—'}
            </p>
          </>
        )}
        {!loopH && evoLoop && typeof (evoLoop as { error?: unknown }).error !== 'undefined' && (
          <p className="obs-aux-muted">{String((evoLoop as { error?: unknown }).error)}</p>
        )}
      </section>
    </div>
  );
}
