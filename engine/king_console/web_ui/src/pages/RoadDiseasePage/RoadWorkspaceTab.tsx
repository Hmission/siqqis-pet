import React, { useState, useEffect, useCallback } from 'react';

// ── 类型定义 ──

interface RoadSegment {
  id: string;
  name: string;
  route_name: string;
  start_stake: string;
  end_stake: string;
  lane_count: number;
  surface_type: string;
  last_inspection: string | null;
  pci_score: number | null;
}

interface InspectionTask {
  id: string;
  segment_id: string;
  segment_name: string;
  date: string;
  type: 'auto' | 'manual';
  status: 'pending' | 'in_progress' | 'completed' | 'failed';
  disease_count: number;
  operator: string;
}

type InspectionFilter = 'all' | 'pending' | 'in_progress' | 'completed';

// ── PCI 等级计算（JTG 5210-2018）──

const PCI_LEVELS: { min: number; max: number; label: string; color: string; action: string }[] = [
  { min: 90, max: 100, label: '优', color: '#2ea043', action: '日常养护' },
  { min: 80, max: 89,  label: '良', color: '#a371f7', action: '预防性养护' },
  { min: 70, max: 79,  label: '中', color: '#d29922', action: '修复性养护' },
  { min: 60, max: 69,  label: '次', color: '#f0883e', action: '大修' },
  { min: 0,  max: 59,  label: '差', color: '#f85149', action: '改建' },
];

function getPCILevel(score: number | null) {
  if (score === null) return null;
  return PCI_LEVELS.find(l => score >= l.min && score <= l.max) || PCI_LEVELS[4];
}

// ── 组件 ──

export const RoadWorkspaceTab: React.FC = () => {
  const [segments, setSegments] = useState<RoadSegment[]>([]);
  const [inspections, setInspections] = useState<InspectionTask[]>([]);
  const [inspectionFilter, setInspectionFilter] = useState<InspectionFilter>('all');
  const [loading, setLoading] = useState(true);
  const [selectedSegment, setSelectedSegment] = useState<string | null>(null);

  // 加载路段列表
  const loadSegments = useCallback(async () => {
    try {
      const res = await fetch('/api/road/segments');
      const data = await res.json();
      if (data.ok) setSegments(data.segments || []);
    } catch (err) {
      console.warn('路段数据加载失败', err);
    } finally {
      setLoading(false);
    }
  }, []);

  // 加载巡检任务
  const loadInspections = useCallback(async () => {
    try {
      const res = await fetch('/api/road/inspections');
      const data = await res.json();
      if (data.ok) setInspections(data.inspections || []);
    } catch {
      console.warn('巡检数据加载失败');
    }
  }, []);

  useEffect(() => {
    loadSegments();
    loadInspections();
  }, [loadSegments, loadInspections]);

  const filteredInspections = inspectionFilter === 'all'
    ? inspections
    : inspections.filter(i => i.status === inspectionFilter);

  const statusLabel: Record<string, string> = {
    pending: '待执行', in_progress: '进行中', completed: '已完成', failed: '失败',
  };
  const statusColor: Record<string, string> = {
    pending: '#8b949e', in_progress: '#58a6ff', completed: '#2ea043', failed: '#f85149',
  };

  if (loading) {
    return <div className="road-workspace-loading">加载路段数据...</div>;
  }

  return (
    <div className="road-workspace-tab">
      {/* 路段列表 */}
      <section className="road-section">
        <div className="road-section-header">
          <h3>🛣️ 路段管理</h3>
          <span className="road-section-count">{segments.length} 个路段</span>
        </div>
        <div className="road-segment-grid">
          {segments.map(seg => {
            const pci = getPCILevel(seg.pci_score);
            return (
              <div
                key={seg.id}
                className={`road-segment-card ${selectedSegment === seg.id ? 'selected' : ''}`}
                onClick={() => setSelectedSegment(seg.id)}
              >
                <div className="seg-card-header">
                  <span className="seg-name">{seg.name}</span>
                  {pci && (
                    <span className="seg-pci-badge" style={{ background: pci.color }}>
                      PCI {seg.pci_score} · {pci.label}
                    </span>
                  )}
                </div>
                <div className="seg-card-meta">
                  <span>📍 {seg.start_stake} → {seg.end_stake}</span>
                  <span>🛞 {seg.lane_count}车道</span>
                  <span>🪨 {seg.surface_type}</span>
                </div>
                <div className="seg-card-footer">
                  <span>📅 最近巡检：{seg.last_inspection || '无'}</span>
                  {pci && <span className="seg-action-hint">{pci.action}</span>}
                </div>
              </div>
            );
          })}
        </div>
      </section>

      {/* 巡检任务 */}
      <section className="road-section">
        <div className="road-section-header">
          <h3>📋 巡检任务</h3>
          <div className="road-filter-bar">
            {(['all', 'pending', 'in_progress', 'completed'] as InspectionFilter[]).map(f => (
              <button
                key={f}
                className={`road-filter-btn ${inspectionFilter === f ? 'active' : ''}`}
                onClick={() => setInspectionFilter(f)}
              >
                {f === 'all' ? '全部' : statusLabel[f]}
              </button>
            ))}
          </div>
          <button className="road-btn-primary" onClick={loadInspections}>
            🔄 刷新
          </button>
        </div>
        <table className="road-table">
          <thead>
            <tr>
              <th>路段</th><th>日期</th><th>类型</th><th>病害数</th><th>状态</th><th>操作员</th>
            </tr>
          </thead>
          <tbody>
            {filteredInspections.map(ins => (
              <tr key={ins.id}>
                <td>{ins.segment_name}</td>
                <td>{ins.date}</td>
                <td>{ins.type === 'auto' ? '🤖 自动' : '👤 人工'}</td>
                <td>{ins.disease_count}</td>
                <td><span style={{ color: statusColor[ins.status] }}>● {statusLabel[ins.status]}</span></td>
                <td>{ins.operator}</td>
              </tr>
            ))}
            {filteredInspections.length === 0 && (
              <tr><td colSpan={6} className="road-empty-row">暂无巡检任务</td></tr>
            )}
          </tbody>
        </table>
      </section>
    </div>
  );
};

export default RoadWorkspaceTab;
