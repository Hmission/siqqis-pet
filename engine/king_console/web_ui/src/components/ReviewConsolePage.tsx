/**
 * ReviewConsolePage — 审核中心 (B2-2)
 *
 * 审核任务队列 + AI QC 对比视图 + 审核决策面板 + 审核日志
 * 对接 /api/taiji/qc/* 和 /api/taiji/review/* 后端
 */

import React, { useCallback, useEffect, useRef, useState } from "react";
import "../styles/review-console.css";

/* ── 类型 ── */

interface QCItem {
  task_id: string;
  node_id: string;
  node_name: string;
  agent_name: string;
  content_type: string;
  status: string;
  qc_score: number | null;
  qc_summary: string;
  created_at: string | null;
  reviewed_at: string | null;
  decision: string | null;
  reviewer: string | null;
}

interface QCDecisionsResponse {
  execution_id: string;
  total: number;
  pending: number;
  approved: number;
  rejected: number;
  decisions: QCItem[];
}

interface QCDetailResponse {
  task_id: string;
  node_id: string;
  node_name: string;
  agent_name: string;
  content_type: string;
  status: string;
  qc_score: number | null;
  qc_conclusion: string;
  qc_details: Array<{ aspect: string; score: number; comment: string }>;
  professional_score: number | null;
  professional_comment: string;
  professional_dimensions: Array<{ name: string; score: number; comment: string }>;
  original_output: Record<string, unknown>;
  created_at: string | null;
}

interface ReviewTaskItem {
  task_id: string;
  node_id: string;
  node_name: string;
  agent_name: string;
  content_type: string;
  status: string;
  decision: string | null;
  reviewer: string | null;
  comments: string | null;
  created_at: string | null;
  reviewed_at: string | null;
  wait_seconds: number;
  wait_formatted: string;
}

interface ReviewTasksResponse {
  execution_id: string;
  total: number;
  tasks: ReviewTaskItem[];
}

interface CompareResponse {
  task_id: string;
  node_id: string;
  node_name: string;
  content_type: string;
  original_output: Record<string, unknown>;
  qc_result: {
    score: number | null;
    conclusion: string;
    details: Array<{ aspect: string; score: number; comment: string }>;
    professional_assessment: Record<string, unknown>;
  };
  human_review: {
    decision: string | null;
    reviewer: string | null;
    comments: string | null;
    manual_fix_data: Record<string, unknown> | null;
    reviewed_at: string | null;
  };
  status: string;
}

/* ── 状态映射 ── */

const STATUS_COLOR: Record<string, string> = {
  pending: "#94a3b8",
  in_review: "#60a5fa",
  approved: "#4ade80",
  retry: "#facc15",
  manual_fix: "#f97316",
  terminated: "#f87171",
};
const STATUS_LABEL: Record<string, string> = {
  pending: "待审核",
  in_review: "审核中",
  approved: "已通过",
  retry: "退回重做",
  manual_fix: "人工修正",
  terminated: "已终止",
};

/* ── 组件 ── */

export function ReviewConsolePage() {
  const [executionId, setExecutionId] = useState("");
  const [qcData, setQcData] = useState<QCDecisionsResponse | null>(null);
  const [reviewTasks, setReviewTasks] = useState<ReviewTaskItem[]>([]);
  const [selectedTaskId, setSelectedTaskId] = useState<string | null>(null);
  const [compareData, setCompareData] = useState<CompareResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [detailLoading, setDetailLoading] = useState(false);
  const [taskFilter, setTaskFilter] = useState("pending");
  const [actionLoading, setActionLoading] = useState<string | null>(null);
  const [actionMsg, setActionMsg] = useState<{ type: "ok" | "error"; text: string } | null>(null);
  const mountedRef = useRef(true);

  useEffect(() => {
    mountedRef.current = true;
    return () => { mountedRef.current = false; };
  }, []);

  const fetchQC = useCallback(async (eid: string) => {
    if (!eid.trim()) return;
    setLoading(true);
    try {
      const [qcRes, taskRes] = await Promise.all([
        fetch(`/api/taiji/qc/${eid}/decisions`).then((r) => r.json()),
        fetch(`/api/taiji/review/${eid}/tasks${taskFilter ? `?status=${taskFilter}` : ""}`).then((r) => r.json()),
      ]);
      if (!mountedRef.current) return;
      setQcData(qcRes?.data ?? null);
      setReviewTasks(taskRes?.data?.tasks ?? []);
    } catch (e) {
      console.error("[review] fetch failed:", e);
    } finally {
      if (mountedRef.current) setLoading(false);
    }
  }, [taskFilter]);

  const handleSearch = useCallback(() => {
    fetchQC(executionId);
    setSelectedTaskId(null);
    setCompareData(null);
  }, [executionId, fetchQC]);

  const handleTaskSelect = useCallback(async (taskId: string, nodeId: string) => {
    if (!executionId.trim()) return;
    setSelectedTaskId(taskId);
    setDetailLoading(true);
    setCompareData(null);
    try {
      const res = await fetch(`/api/taiji/review/${executionId}/task/${nodeId}/compare`).then((r) => r.json());
      if (!mountedRef.current) return;
      setCompareData(res?.data ?? null);
    } catch (e) {
      console.error("[review] load compare failed:", e);
    } finally {
      if (mountedRef.current) setDetailLoading(false);
    }
  }, [executionId]);

  const handleDecide = useCallback(async (nodeId: string, action: string) => {
    if (!executionId.trim()) return;
    const key = `${nodeId}:${action}`;
    setActionLoading(key);
    setActionMsg(null);
    try {
      const res = await fetch(`/api/taiji/review/${executionId}/task/${nodeId}/decide`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ action, reviewer: "console", comments: "" }),
      }).then((r) => r.json());
      if (!mountedRef.current) return;
      if (res.status === "ok") {
        setActionMsg({ type: "ok", text: `✅ ${action} 成功` });
        fetchQC(executionId);
        setSelectedTaskId(null);
        setCompareData(null);
      } else {
        setActionMsg({ type: "error", text: `❌ ${res.error || "操作失败"}` });
      }
    } catch (e) {
      setActionMsg({ type: "error", text: `❌ 网络错误: ${e}` });
    } finally {
      if (mountedRef.current) setActionLoading(null);
    }
  }, [executionId, fetchQC]);

  /* ── 渲染 ── */

  return (
    <div className="review-page">
      <div className="review-header">
        <h2>审核中心</h2>
        <div className="review-header-actions">
          <input
            className="rc-input"
            type="text"
            placeholder="输入 execution_id..."
            value={executionId}
            onChange={(e) => setExecutionId(e.target.value)}
            onKeyDown={(e) => { if (e.key === "Enter") handleSearch(); }}
          />
          <button className="rc-btn" onClick={handleSearch} disabled={loading || !executionId.trim()}>
            {loading ? "加载中…" : "🔍 查询"}
          </button>
          <a href="/" className="rc-btn rc-btn-link">← 返回控制台</a>
        </div>
      </div>

      {actionMsg && (
        <div className={`review-toast ${actionMsg.type}`}>
          {actionMsg.text}
          <button className="review-toast-close" onClick={() => setActionMsg(null)}>✕</button>
        </div>
      )}

      {!executionId.trim() ? (
        <div className="review-empty">输入 execution_id 查询审核任务</div>
      ) : loading ? (
        <div className="review-empty">加载中…</div>
      ) : (
        <div className="review-main">
          {/* ── 左侧：审核任务队列 ── */}
          <div className="review-section review-section--wide">
            <div className="review-section-head">
              <h3 className="review-section-title">审核任务队列</h3>
              <div className="review-filter-bar">
                <select className="rc-select" value={taskFilter} onChange={(e) => setTaskFilter(e.target.value)}>
                  <option value="">全部状态</option>
                  <option value="pending">待审核</option>
                  <option value="approved">已通过</option>
                  <option value="retry">退回重做</option>
                  <option value="manual_fix">人工修正</option>
                  <option value="terminated">已终止</option>
                </select>
                <select className="rc-select" value={executionId} onChange={(e) => { setExecutionId(e.target.value); }}>
                  <option value="">切换 execution</option>
                </select>
              </div>
            </div>

            {/* QC 摘要 */}
            {qcData && (
              <div className="review-qc-summary">
                <span>QC 总计 <strong>{qcData.total}</strong></span>
                <span className="rqs-pending">待审 {qcData.pending}</span>
                <span className="rqs-approved">通过 {qcData.approved}</span>
                <span className="rqs-rejected">退回 {qcData.rejected}</span>
              </div>
            )}

            {reviewTasks.length === 0 ? (
              <div className="review-empty">暂无审核任务</div>
            ) : (
              <div className="review-task-list">
                {reviewTasks.map((task) => (
                  <div
                    key={task.task_id}
                    className={`review-task-card ${selectedTaskId === task.task_id ? "selected" : ""}`}
                    onClick={() => handleTaskSelect(task.task_id, task.node_id)}
                  >
                    <div className="rtc-head">
                      <span
                        className="review-status-badge"
                        style={{ backgroundColor: STATUS_COLOR[task.status] ?? "#94a3b8" }}
                      >
                        {STATUS_LABEL[task.status] ?? task.status}
                      </span>
                      <code className="rtc-node-id">{task.node_id.length > 20 ? `${task.node_id.slice(0, 20)}…` : task.node_id}</code>
                    </div>
                    <div className="rtc-body">
                      <span className="rtc-node-name">{task.node_name}</span>
                      <span className="rtc-agent">{task.agent_name}</span>
                      <span className="rtc-type">{task.content_type}</span>
                    </div>
                    <div className="rtc-foot">
                      {task.wait_formatted && task.status === "pending" && (
                        <span className="rtc-wait">⏳ 等待 {task.wait_formatted}</span>
                      )}
                      {task.reviewer && (
                        <span className="rtc-reviewer">👤 {task.reviewer}</span>
                      )}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>

          {/* ── 右侧：审核详情面板 ── */}
          <div className="review-section">
            <h3 className="review-section-title">审核详情</h3>

            {detailLoading ? (
              <div className="review-empty">加载详情中…</div>
            ) : !compareData ? (
              <div className="review-empty">选择一个任务查看详情</div>
            ) : (
              <div className="review-detail-panel">
                {/* 操作按钮 */}
                {compareData.status === "pending" && (
                  <div className="review-action-bar">
                    <span className="review-action-label">审核决策：</span>
                    <button
                      className="rc-btn rc-btn-accept"
                      onClick={() => handleDecide(compareData.node_id, "accept")}
                      disabled={actionLoading?.startsWith(compareData.node_id)}
                    >
                      {actionLoading === `${compareData.node_id}:accept` ? "提交中…" : "✅ 通过"}
                    </button>
                    <button
                      className="rc-btn rc-btn-reject"
                      onClick={() => handleDecide(compareData.node_id, "reject")}
                      disabled={actionLoading?.startsWith(compareData.node_id)}
                    >
                      {actionLoading === `${compareData.node_id}:reject` ? "提交中…" : "🔄 退回"}
                    </button>
                    <button
                      className="rc-btn rc-btn-redo"
                      onClick={() => handleDecide(compareData.node_id, "redo")}
                      disabled={actionLoading?.startsWith(compareData.node_id)}
                    >
                      {actionLoading === `${compareData.node_id}:redo` ? "提交中…" : "✏️ 修正"}
                    </button>
                    <button
                      className="rc-btn rc-btn-terminate"
                      onClick={() => handleDecide(compareData.node_id, "terminate")}
                      disabled={actionLoading?.startsWith(compareData.node_id)}
                    >
                      {actionLoading === `${compareData.node_id}:terminate` ? "提交中…" : "⏹ 终止"}
                    </button>
                  </div>
                )}

                {compareData.status !== "pending" && (
                  <div className="review-status-info">
                    <span
                      className="review-status-badge"
                      style={{ backgroundColor: STATUS_COLOR[compareData.status] ?? "#94a3b8" }}
                    >
                      {STATUS_LABEL[compareData.status] ?? compareData.status}
                    </span>
                    {compareData.human_review.reviewer && (
                      <span className="rsi-reviewer">👤 {compareData.human_review.reviewer}</span>
                    )}
                    {compareData.human_review.reviewed_at && (
                      <span className="rsi-time">🕐 {new Date(compareData.human_review.reviewed_at).toLocaleString("zh-CN")}</span>
                    )}
                    {compareData.human_review.comments && (
                      <div className="rsi-comments">📝 {compareData.human_review.comments}</div>
                    )}
                  </div>
                )}

                {/* 对比视图 */}
                <div className="review-compare-wrap">
                  {/* QC 评估 */}
                  <div className="review-compare-section">
                    <h4 className="rcs-title">
                      AI QC 评估
                      {compareData.qc_result.score != null && (
                        <span className={`rcs-score ${compareData.qc_result.score >= 80 ? "score-high" : compareData.qc_result.score >= 50 ? "score-mid" : "score-low"}`}>
                          {compareData.qc_result.score}/100
                        </span>
                      )}
                    </h4>
                    <p className="rcs-conclusion">{compareData.qc_result.conclusion}</p>
                    {compareData.qc_result.details.map((d, i) => (
                      <div key={i} className="rcs-detail">
                        <span className="rcs-detail-name">{d.aspect}</span>
                        <div className="rcs-detail-bar-wrap">
                          <div
                            className="rcs-detail-bar"
                            style={{ width: `${(d.score ?? 0) * 10}%`, backgroundColor: d.score >= 8 ? "#4ade80" : d.score >= 5 ? "#facc15" : "#f87171" }}
                          />
                        </div>
                        <span className="rcs-detail-score">{d.score}/10</span>
                        <span className="rcs-detail-comment">{d.comment}</span>
                      </div>
                    ))}
                    {compareData.qc_result.professional_assessment && (
                      <div className="rcs-professional">
                        <strong>专业评估：</strong>
                        <span>{(compareData.qc_result.professional_assessment as Record<string, unknown>)?.comment as string || ""}</span>
                      </div>
                    )}
                  </div>

                  {/* 原始输出 */}
                  <div className="review-compare-section">
                    <h4 className="rcs-title">原始输出</h4>
                    <pre className="rcs-json">{JSON.stringify(compareData.original_output, null, 2)}</pre>
                  </div>

                  {/* 人审结果 */}
                  <div className="review-compare-section">
                    <h4 className="rcs-title">人工审核</h4>
                    {compareData.human_review.decision ? (
                      <div className="rcs-human-result">
                        <span
                          className="review-status-badge"
                          style={{ backgroundColor: STATUS_COLOR[compareData.status] ?? "#94a3b8" }}
                        >
                          {compareData.human_review.decision}
                        </span>
                        {compareData.human_review.manual_fix_data && (
                          <pre className="rcs-json">{JSON.stringify(compareData.human_review.manual_fix_data, null, 2)}</pre>
                        )}
                      </div>
                    ) : (
                      <div className="review-empty">等待审核中</div>
                    )}
                  </div>
                </div>
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
