/**
 * 北斗七星雷达图 — 711 七自映射到星位
 * 消费 GET /api/siqqis/north-star/big-dipper
 * 使用 Chart.js radar chart
 */
import React, { useEffect, useState, useCallback, useRef } from 'react';
import { Chart, RadarController, RadialLinearScale, PointElement, LineElement, Filler, Tooltip } from 'chart.js';

Chart.register(RadarController, RadialLinearScale, PointElement, LineElement, Filler, Tooltip);

interface BigDipperStar {
  position: string;
  dimension: string;
  role: string;
  score: number;
  max: number;
  detail: string;
}

interface BigDipperData {
  timestamp?: string;
  big_dipper?: BigDipperStar[];
  maturity_average?: number;
}

export function BigDipperChart({ visible }: { visible: boolean }) {
  const [data, setData] = useState<BigDipperData | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [selectedStar, setSelectedStar] = useState<BigDipperStar | null>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const chartRef = useRef<Chart | null>(null);

  const fetchData = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const res = await fetch('/api/siqqis/north-star/big-dipper');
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

  useEffect(() => {
    if (!data?.big_dipper || !canvasRef.current || !visible) return;

    if (chartRef.current) {
      chartRef.current.destroy();
      chartRef.current = null;
    }

    const stars = data.big_dipper;
    const labels = stars.map(s => `${s.position} · ${s.dimension}`);
    const scores = stars.map(s => s.score);

    chartRef.current = new Chart(canvasRef.current, {
      type: 'radar',
      data: {
        labels,
        datasets: [{
          label: '711 七自',
          data: scores,
          backgroundColor: 'rgba(99, 102, 241, 0.2)',
          borderColor: 'rgba(99, 102, 241, 0.8)',
          borderWidth: 2,
          pointBackgroundColor: scores.map(s =>
            s >= 4 ? '#22c55e' : s >= 3 ? '#eab308' : '#ef4444'
          ),
          pointRadius: 6,
          pointHoverRadius: 8,
        }],
      },
      options: {
        responsive: true,
        maintainAspectRatio: true,
        scales: {
          r: {
            min: 0,
            max: 5,
            ticks: {
              stepSize: 1,
              color: '#888',
              backdropColor: 'transparent',
            },
            grid: { color: 'rgba(200, 200, 200, 0.2)' },
            pointLabels: {
              color: '#ccc',
              font: { size: 11 },
            },
          },
        },
        plugins: {
          tooltip: {
            callbacks: {
              label: (ctx) => {
                const star = stars[ctx.dataIndex];
                return `${star.dimension}: ${star.score}/${star.max} — ${star.role}`;
              },
            },
          },
        },
        onClick: (_evt, elements) => {
          if (elements.length > 0) {
            const idx = elements[0].index;
            setSelectedStar(stars[idx]);
          }
        },
      },
    });

    return () => {
      if (chartRef.current) {
        chartRef.current.destroy();
        chartRef.current = null;
      }
    };
  }, [data, visible]);

  if (!visible) return null;

  if (loading && !data) {
    return <div className="bigdipper-panel"><p className="skyeye-loading">加载北斗七星数据中...</p></div>;
  }
  if (error && !data) {
    return (
      <div className="bigdipper-panel">
        <p className="skyeye-error">北斗七星加载失败: {error}</p>
        <button type="button" className="skyeye-retry-btn" onClick={fetchData}>重试</button>
      </div>
    );
  }
  if (!data?.big_dipper) return null;

  return (
    <div className="bigdipper-panel">
      <div className="bigdipper-header">
        <h3 className="bigdipper-title">
          北斗七星 · 711 雷达
          {data.maturity_average != null && (
            <span className="bigdipper-avg"> (均值 {data.maturity_average.toFixed(0)}%)</span>
          )}
        </h3>
        <button type="button" className="skyeye-refresh" onClick={fetchData} disabled={loading}>
          {loading ? '...' : '刷新'}
        </button>
      </div>

      <div className="bigdipper-chart-wrap">
        <canvas ref={canvasRef} />
      </div>

      {selectedStar && (
        <div className="bigdipper-detail">
          <div className="bigdipper-detail-header">
            <span className="bigdipper-detail-pos">{selectedStar.position}</span>
            <span className="bigdipper-detail-dim">{selectedStar.dimension}</span>
            <span className="bigdipper-detail-score">{selectedStar.score}/{selectedStar.max}</span>
          </div>
          <div className="bigdipper-detail-role">{selectedStar.role}</div>
          <div className="bigdipper-detail-info">{selectedStar.detail}</div>
          <button
            type="button"
            className="bigdipper-detail-close"
            onClick={() => setSelectedStar(null)}
          >
            关闭
          </button>
        </div>
      )}

      {/* 星位列表（移动端 fallback） */}
      <div className="bigdipper-star-list">
        {data.big_dipper.map((star, i) => (
          <div
            key={i}
            className="bigdipper-star-row"
            onClick={() => setSelectedStar(star)}
            role="button"
            tabIndex={0}
            onKeyDown={(e) => e.key === 'Enter' && setSelectedStar(star)}
          >
            <span className="bigdipper-star-pos">{star.position}</span>
            <span className="bigdipper-star-dim">{star.dimension}</span>
            <span
              className="bigdipper-star-score"
              style={{ color: star.score >= 4 ? '#22c55e' : star.score >= 3 ? '#eab308' : '#ef4444' }}
            >
              {star.score}/{star.max}
            </span>
            <span className="bigdipper-star-role">{star.role}</span>
          </div>
        ))}
      </div>
    </div>
  );
}
