/**
 * DispatchConsolePage — 调度台看板 (B2-1)
 *
 * 批量任务面板 + 执行列表 + 全局指标
 * 对接 /api/taiji/* 后端
 */

import React, { useCallback, useEffect, useRef, useState } from "react";
import "../styles/dispatch-console.css";

/* ── 类型 ── */

interface DashboardMetrics {
  active_executions: number;
  total_executions: number;
  success_rate: number;
  avg_duration_ms: number;
  qps: number;
  circuit_breaker_trips: number;
  uptime_hours: number;
}

interface ExecutionItem {
  execution_id: string;
  pipeline_id: string;
  project_id: string;
  status: string;
  progress: number;
  current_step: string | null;
  error: string | null;
  created_at: string;
  completed_at: string | null;
}

interface BatchItem {
  batch_id: string;
  total: number;
  pending: number;
  processing: number;
  completed: number;
  failed: number;
  cancelled: number;
  created_at: string;
  executions: ExecutionItem[];
}

/* ── 颜色映射 ── */

const STATUS_COLOR: Record<string, string> = {
  pending: "#94a3b8",
  processing: "#60a5fa",
  completed: "#4ade80",
  failed: "#f87171",
  cancelled: "#a78bfa",
};

const STATUS_LABEL: Record<string, string> = {
  pending: "待处理",
  processing: "执行中",
  completed: "已完成",
  failed: "失败",
  cancelled: "已取消",
};

/* ── 组件 ── */

export function DispatchConsolePage() {
  const [metrics, setMetrics] = useState<DashboardMetrics | null>(null);
  const [executions, setExecutions] = useState<ExecutionItem[]>([]);
  const [batches, setBatches] = useState<BatchItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [execLoading, setExecLoading] = useState<Record<string, boolean>>({});
  const [batchText, setBatchText] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const mountedRef = useRef(true);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  const fetchAll = useCallback(async () => {
    setLoading(true);
    try {
      const [metricsRes, execRes, batchRes] = await Promise.all([
        fetch("/api/taiji/metrics/dashboard").then((r) => r.json()),
        fetch(`/api/taiji/execution${statusFilter ? `?status=${statusFilter}` : ""}`).then((r) => r.json()),
        fetch("/api/taiji/batch?limit=10").then((r) => r.json()),
      ]);
      if (!mountedRef.current) return;
      setMetrics(metricsRes?.data ?? null);
      setExecutions(execRes?.data ?? []);
      setBatches(batchRes?.data ?? []);
    } catch (e) {
      console.error("[dispatch] fetchAll failed:", e);
    } finally {
      if (mountedRef.current) setLoading(false);
    }
  }, [statusFilter]);

  useEffect(() => {
    fetchAll();
  }, [fetchAll]);

  /* 操作 execution */
  const doAction = useCallback(async (eid: string, action: string) => {
    setExecLoading((prev) => ({ ...prev, [`${eid}:${action}`]: true }));
    try {
      await fetch(`/api/taiji/execution/${eid}/${action}`, { method: "POST" });
      fetchAll();
    } catch (e) {
      console.error(`[dispatch] ${action} ${eid} failed:`, e);
    } finally {
      setExecLoading((prev) => ({ ...prev, [`${eid}:${action}`]: false }));
    }
  }, [fetchAll]);

  /* 提交批量 */
  const handleBatchSubmit = useCallback(async () => {
    let requests: Array<Record<string, unknown>>;
    try {
      requests = JSON.parse(batchText);
      if (!Array.isArray(requests)) throw new Error("需要 JSON 数组");
    } catch {
      alert("批次输入格式错误。请输入 JSON 数组，如 [{ \"execution_id\": \"e1\", \"project_id\": \"p1\" }]");
      return;
    }
    setBatchText("");
    await fetch("/api/taiji/batch/submit", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ executions: requests }),
    });
    fetchAll();
  }, [batchText, fetchAll]);

  /* ── 渲染 ── */

  return (
    <div className="dispatch-page">
      <div className="dispatch-header">
        <h2>调度台看板</h2>
        <div className="dispatch-header-actions">
          <select
            className="dc-select"
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
          >
            <option value="">全部状态</option>
            <option value="pending">待处理</option>
            <option value="processing">执行中</option>
            <option value="completed">已完成</option>
            <option value="failed">失败</option>
            <option value="cancelled">已取消</option>
          </select>
          <button className="dc-btn" onClick={fetchAll} disabled={loading}>
            {loading ? "刷新中…" : "🔄 刷新"}
          </button>
          <a href="/" className="dc-btn dc-btn-link">
            ← 返回控制台
          </a>
        </div>
      </div>

      {/* ── 指标卡片 ── */}
      <div className="dispatch-metrics">
        <div className="dispatch-metric-card">
          <div className="dmc-value" style={{ color: "#60a5fa" }}>
            {metrics?.active_executions ?? "—"}
          </div>
          <div className="dmc-label">活跃执行</div>
        </div>
        <div className="dispatch-metric-card">
          <div className="dmc-value" style={{ color: "#94a3b8" }}>
            {metrics?.total_executions ?? "—"}
          </div>
          <div className="dmc-label">总执行数</div>
        </div>
        <div className="dispatch-metric-card">
          <div className="dmc-value" style={{ color: "#4ade80" }}>
            {metrics?.success_rate != null ? `${metrics.success_rate}%` : "—"}
          </div>
          <div className="dmc-label">成功率</div>
        </div>
        <div className="dispatch-metric-card">
          <div className="dmc-value" style={{ color: "#facc15" }}>
            {metrics?.qps ?? "—"}
          </div>
          <div className="dmc-label">QPS</div>
        </div>
        <div className="dispatch-metric-card">
          <div className="dmc-value" style={{ color: "#f87171" }}>
            {metrics?.circuit_breaker_trips ?? "—"}
          </div>
          <div className="dmc-label">熔断次数</div>
        </div>
      </div>

      {/* ── 主区域：执行列表 + 批量面板 ── */}
      <div className="dispatch-main">
        {/* 执行列表 */}
        <div className="dispatch-section">
          <h3 className="dispatch-section-title">执行列表</h3>
          {executions.length === 0 ? (
            <div className="dispatch-empty">暂无执行记录</div>
          ) : (
            <div className="dispatch-table-wrap">
              <table className="dispatch-table">
                <thead>
                  <tr>
                    <th>ID</th>
                    <th>状态</th>
                    <th>进度</th>
                    <th>当前步骤</th>
                    <th>创建时间</th>
                    <th>操作</th>
                  </tr>
                </thead>
                <tbody>
                  {executions.map((ex) => (
                    <tr key={ex.execution_id}>
                      <td className="dt-code" title={ex.execution_id}>
                        {ex.execution_id.length > 16
                          ? `${ex.execution_id.slice(0, 16)}…`
                          : ex.execution_id}
                      </td>
                      <td>
                        <span
                          className="dispatch-status-badge"
                          style={{ backgroundColor: STATUS_COLOR[ex.status] ?? "#94a3b8" }}
                        >
                          {STATUS_LABEL[ex.status] ?? ex.status}
                        </span>
                      </td>
                      <td>
                        <div className="dispatch-progress-bar">
                          <div
                            className="dispatch-progress-fill"
                            style={{
                              width: `${(ex.progress ?? 0) * 100}%`,
                              backgroundColor: STATUS_COLOR[ex.status] ?? "#94a3b8",
                            }}
                          />
                        </div>
                        <span className="dispatch-progress-text">
                          {((ex.progress ?? 0) * 100).toFixed(0)}%
                        </span>
                      </td>
                      <td className="dt-muted">{ex.current_step ?? "—"}</td>
                      <td className="dt-muted">
                        {ex.created_at ? new Date(ex.created_at).toLocaleString("zh-CN") : "—"}
                      </td>
                      <td>
                        <div className="dispatch-actions">
                          {ex.status === "processing" && (
                            <button
                              className="dispatch-action-btn"
                              onClick={() => doAction(ex.execution_id, "pause")}
                              disabled={execLoading[`${ex.execution_id}:pause`]}
                              title="暂停"
                            >
                              ⏸
                            </button>
                          )}
                          {(ex.status === "pending" || ex.status === "processing") && (
                            <button
                              className="dispatch-action-btn"
                              onClick={() => doAction(ex.execution_id, "cancel")}
                              disabled={execLoading[`${ex.execution_id}:cancel`]}
                              title="取消"
                            >
                              ⏹
                            </button>
                          )}
                          {ex.status === "failed" && (
                            <button
                              className="dispatch-action-btn"
                              onClick={() => doAction(ex.execution_id, "retry")}
                              disabled={execLoading[`${ex.execution_id}:retry`]}
                              title="重试"
                            >
                              🔄
                            </button>
                          )}
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>

        {/* 批量面板 */}
        <div className="dispatch-section dispatch-section--narrow">
          <h3 className="dispatch-section-title">批量提交</h3>
          <textarea
            className="dispatch-batch-input"
            rows={6}
            placeholder={`JSON 数组格式，每项一个 execution 请求：\n[\n  { "execution_id": "e1", "project_id": "p1" },\n  { "execution_id": "e2", "project_id": "p1" }\n]`}
            value={batchText}
            onChange={(e) => setBatchText(e.target.value)}
          />
          <button className="dc-btn dc-btn-primary" onClick={handleBatchSubmit} disabled={!batchText.trim()}>
            提交批量
          </button>

          <h3 className="dispatch-section-title" style={{ marginTop: 24 }}>
            最近批次
          </h3>
          {batches.length === 0 ? (
            <div className="dispatch-empty">暂无批次</div>
          ) : (
            <div className="dispatch-batch-list">
              {batches.map((b) => (
                <div key={b.batch_id} className="dispatch-batch-card">
                  <div className="dbc-head">
                    <code className="dbc-id">{b.batch_id.length > 20 ? `${b.batch_id.slice(0, 20)}…` : b.batch_id}</code>
                    <span className="dbc-time">
                      {b.created_at ? new Date(b.created_at).toLocaleString("zh-CN") : ""}
                    </span>
                  </div>
                  <div className="dbc-stats">
                    <span>总 {b.total}</span>
                    {b.pending > 0 && <span style={{ color: "#94a3b8" }}>待办 {b.pending}</span>}
                    {b.processing > 0 && <span style={{ color: "#60a5fa" }}>执行 {b.processing}</span>}
                    {b.completed > 0 && <span style={{ color: "#4ade80" }}>完成 {b.completed}</span>}
                    {b.failed > 0 && <span style={{ color: "#f87171" }}>失败 {b.failed}</span>}
                    {b.cancelled > 0 && <span style={{ color: "#a78bfa" }}>取消 {b.cancelled}</span>}
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
