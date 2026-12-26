/**
 * EditingCenterPage — 剪辑中心 (B3-1)
 *
 * 多轨时间线 + 媒体面板 + 预览窗口 + 导出按钮
 * 对接 /api/taiji/editing/* 后端适配器
 */

import React, { useState } from "react";
import "../styles/editing-center.css";

/* ── 类型 ── */

interface TrackClip {
  clip_id: string;
  node_id: string;
  node_name: string;
  status: string;
  content_type: string;
  duration_ms: number;
  source_url: string;
  thumbnail_url: string;
}

interface TrackInfo {
  track_id: string;
  track_name: string;
  track_type: string;
  order: number;
  clip_count: number;
  clips: TrackClip[];
}

interface TracksResponse {
  execution_id: string;
  total_tracks: number;
  tracks: TrackInfo[];
}

interface TimelineSegment {
  clip_id: string;
  node_id: string;
  node_name: string;
  start_ms: number;
  end_ms: number;
  duration_ms: number;
  source_url: string;
}

interface TimelineTrack {
  track_id: string;
  track_name: string;
  track_type: string;
  order: number;
  segments: TimelineSegment[];
}

interface TimelineResponse {
  execution_id: string;
  total_duration_ms: number;
  total_tracks: number;
  fps: number;
  resolution: string;
  tracks: TimelineTrack[];
}

interface PreviewResponse {
  execution_id: string;
  clip_id: string;
  node_name: string;
  content_type: string;
  preview_url: string;
  is_playable: boolean;
  formats: string[];
  message: string;
}

/* ── 辅助函数 ── */

function fmtDuration(ms: number): string {
  if (!ms || ms <= 0) return "--:--";
  const totalSec = Math.floor(ms / 1000);
  const min = Math.floor(totalSec / 60);
  const sec = totalSec % 60;
  return `${min}:${sec.toString().padStart(2, "0")}`;
}

function trackIcon(trackType: string): string {
  switch (trackType) {
    case "video": return "🎬";
    case "audio": return "🎵";
    case "subtitle": return "📝";
    case "effect": return "✨";
    default: return "📁";
  }
}

/* ── 主组件 ── */

export function EditingCenterPage() {
  const [executionId, setExecutionId] = useState("");
  const [tracks, setTracks] = useState<TrackInfo[]>([]);
  const [timeline, setTimeline] = useState<TimelineTrack[]>([]);
  const [totalDurationMs, setTotalDurationMs] = useState(0);
  const [resolution, setResolution] = useState("1920x1080");
  const [fps, setFps] = useState(30);
  const [selectedClip, setSelectedClip] = useState<TrackClip | null>(null);
  const [previewData, setPreviewData] = useState<PreviewResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [exporting, setExporting] = useState(false);
  const [exportMsg, setExportMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [exportFormat, setExportFormat] = useState("timeline");
  const [exportRes, setExportRes] = useState("1920x1080");
  const [exportFps, setExportFps] = useState(30);

  /* ── 加载数据 ── */

  async function loadEditingData() {
    const eid = executionId.trim();
    if (!eid) return;
    setLoading(true);
    setExportMsg(null);
    setSelectedClip(null);
    setPreviewData(null);

    try {
      const [tracksRes, timelineRes] = await Promise.all([
        fetch(`/api/taiji/editing/${eid}/tracks`),
        fetch(`/api/taiji/editing/${eid}/timeline`),
      ]);

      if (!tracksRes.ok) {
        const err = await tracksRes.json();
        setExportMsg({ ok: false, text: `加载失败: ${err?.error || tracksRes.statusText}` });
        return;
      }

      const tData: { status: string; data: TracksResponse } = await tracksRes.json();
      const tlData: { status: string; data: TimelineResponse } = await timelineRes.json();

      if (tData.status === "ok" && tData.data) {
        setTracks(tData.data.tracks || []);
      }
      if (tlData.status === "ok" && tlData.data) {
        setTimeline(tlData.data.tracks || []);
        setTotalDurationMs(tlData.data.total_duration_ms || 0);
        setResolution(tlData.data.resolution || "1920x1080");
        setFps(tlData.data.fps || 30);
      }
    } catch (e: unknown) {
      setExportMsg({ ok: false, text: `请求失败: ${e instanceof Error ? e.message : String(e)}` });
    } finally {
      setLoading(false);
    }
  }

  async function handleClipClick(clip: TrackClip) {
    setSelectedClip(clip);
    setPreviewData(null);
    try {
      const res = await fetch(`/api/taiji/editing/${executionId.trim()}/preview/${clip.clip_id}`);
      if (res.ok) {
        const pData: { status: string; data: PreviewResponse } = await res.json();
        if (pData.status === "ok") setPreviewData(pData.data);
      }
    } catch {
      // ignore preview fetch errors
    }
  }

  async function handleExport() {
    const eid = executionId.trim();
    if (!eid) return;
    setExporting(true);
    setExportMsg(null);
    try {
      const res = await fetch(`/api/taiji/editing/${eid}/export`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          format: exportFormat,
          resolution: exportRes,
          fps: exportFps,
        }),
      });
      const data = await res.json();
      if (data.status === "ok") {
        setExportMsg({ ok: true, text: `导出任务已提交 (ID: ${data.data.export_id})` });
      } else {
        setExportMsg({ ok: false, text: data.error || "导出失败" });
      }
    } catch (e: unknown) {
      setExportMsg({ ok: false, text: `导出请求失败: ${e instanceof Error ? e.message : String(e)}` });
    } finally {
      setExporting(false);
    }
  }

  /* ── 渲染：媒体面板 ── */

  function renderMediaPanel() {
    if (tracks.length === 0) {
      return (
        <div className="ec-empty">
          <div className="ec-empty-icon">🎬</div>
          <div>输入 Execution ID 加载媒体资源</div>
        </div>
      );
    }

    return (
      <div className="ec-media-list">
        {tracks.map((track) => (
          <div key={track.track_id} className="ec-track-group">
            <div className="ec-track-group-header">
              <span className="ec-track-icon">{trackIcon(track.track_type)}</span>
              <span className="ec-track-name">{track.track_name}</span>
              <span className="ec-track-count">{track.clip_count} 片段</span>
            </div>
            <div className="ec-clip-list">
              {track.clips.length === 0 && (
                <div className="ec-clip-empty">暂无片段</div>
              )}
              {track.clips.map((clip) => (
                <div
                  key={clip.clip_id}
                  className={`ec-clip-item${selectedClip?.clip_id === clip.clip_id ? " selected" : ""}`}
                  onClick={() => handleClipClick(clip)}
                >
                  <div className="ec-clip-thumb">
                    {clip.thumbnail_url ? (
                      <img src={clip.thumbnail_url} alt={clip.node_name} />
                    ) : (
                      <div className="ec-clip-thumb-placeholder">
                        {track.track_type === "video" ? "🎬" : track.track_type === "audio" ? "🎵" : "📄"}
                      </div>
                    )}
                  </div>
                  <div className="ec-clip-info">
                    <div className="ec-clip-name">{clip.node_name}</div>
                    <div className="ec-clip-meta">
                      <span className="ec-clip-duration">{fmtDuration(clip.duration_ms)}</span>
                      <span className={`ec-clip-status status-${clip.status}`}>{clip.status}</span>
                    </div>
                  </div>
                </div>
              ))}
            </div>
          </div>
        ))}
      </div>
    );
  }

  /* ── 渲染：预览窗口 ── */

  function renderPreview() {
    if (!selectedClip) {
      return (
        <div className="ec-preview-empty">
          <div className="ec-empty-icon">🎥</div>
          <div>选择片段预览</div>
        </div>
      );
    }

    return (
      <div className="ec-preview-content">
        <div className="ec-preview-header">
          <span className="ec-preview-title">{selectedClip.node_name}</span>
          <span className="ec-preview-duration">{fmtDuration(selectedClip.duration_ms)}</span>
        </div>

        {previewData?.is_playable && previewData.preview_url ? (
          <div className="ec-preview-player">
            {previewData.content_type === "audio" ? (
              <div className="ec-preview-audio">
                <div className="ec-preview-audio-icon">🎵</div>
                <audio controls src={previewData.preview_url} style={{ width: "100%" }} />
              </div>
            ) : (
              <video controls src={previewData.preview_url} style={{ width: "100%", maxHeight: 280 }} />
            )}
          </div>
        ) : (
          <div className="ec-preview-info">
            <div className="ec-preview-info-row">
              <span className="ec-preview-label">类型:</span>
              <span>{previewData?.content_type || selectedClip.content_type}</span>
            </div>
            <div className="ec-preview-info-row">
              <span className="ec-preview-label">时长:</span>
              <span>{fmtDuration(selectedClip.duration_ms)}</span>
            </div>
            <div className="ec-preview-info-row">
              <span className="ec-preview-label">节点:</span>
              <span>{selectedClip.node_id}</span>
            </div>
            <div className="ec-preview-info-row">
              <span className="ec-preview-label">状态:</span>
              <span className={`status-${selectedClip.status}`}>{selectedClip.status}</span>
            </div>
            {previewData?.message && (
              <div className="ec-preview-info-row ec-preview-note">{previewData.message}</div>
            )}
          </div>
        )}
      </div>
    );
  }

  /* ── 渲染：时间线 ── */

  function renderTimeline() {
    const scale = totalDurationMs > 0 ? Math.max(400, Math.min(2000, totalDurationMs / 10)) : 800;

    return (
      <div className="ec-timeline-container">
        <div className="ec-timeline-header">
          <span className="ec-timeline-title">时间线</span>
          <span className="ec-timeline-meta">
            {fmtDuration(totalDurationMs)} / {fps}fps / {resolution}
          </span>
        </div>

        {timeline.length === 0 ? (
          <div className="ec-timeline-empty">无时间线数据</div>
        ) : (
          <div className="ec-timeline-tracks">
            {/* 时间标尺 */}
            <div className="ec-timeline-ruler">
              <div className="ec-timeline-ruler-label" style={{ minWidth: 100 }} />
              <div className="ec-timeline-ruler-scale" style={{ width: scale }}>
                {totalDurationMs > 0 &&
                  Array.from({ length: Math.min(20, Math.ceil(totalDurationMs / 5000)) }, (_, i) => (
                    <div
                      key={i}
                      className="ec-ruler-tick"
                      style={{ left: `${(i * 5000 / totalDurationMs) * 100}%` }}
                    >
                      <span className="ec-ruler-label">{fmtDuration(i * 5000)}</span>
                    </div>
                  ))}
              </div>
            </div>

            {/* 轨道行 */}
            {timeline.map((track) => (
              <div key={track.track_id} className="ec-timeline-track-row">
                <div className="ec-timeline-track-label">
                  <span className="ec-track-icon">{trackIcon(track.track_type)}</span>
                  <span className="ec-track-label-name">{track.track_name}</span>
                </div>
                <div
                  className="ec-timeline-track-lane"
                  style={{ width: scale, position: "relative" }}
                  onClick={() => {
                    // 点击轨道展开媒体面板对应轨道
                    const found = tracks.find((t) => t.track_id === track.track_id);
                    if (found && found.clips.length > 0) {
                      handleClipClick(found.clips[0]);
                    }
                  }}
                >
                  {track.segments.map((seg) => {
                    const leftPct = totalDurationMs > 0 ? (seg.start_ms / totalDurationMs) * 100 : 0;
                    const widthPct = totalDurationMs > 0 ? (seg.duration_ms / totalDurationMs) * 100 : 10;
                    return (
                      <div
                        key={seg.clip_id}
                        className={`ec-timeline-segment ec-seg-${track.track_type}`}
                        style={{ left: `${leftPct}%`, width: `${widthPct}%` }}
                        title={`${seg.node_name} (${fmtDuration(seg.duration_ms)})`}
                        onClick={(e) => {
                          e.stopPropagation();
                          const found = tracks
                            .find((t) => t.track_id === track.track_id)
                            ?.clips.find((c) => c.clip_id === seg.clip_id);
                          if (found) handleClipClick(found);
                        }}
                      >
                        <span className="ec-seg-label">{seg.node_name}</span>
                      </div>
                    );
                  })}
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
    );
  }

  /* ── 渲染：导出面板 ── */

  function renderExportPanel() {
    return (
      <div className="ec-export-panel">
        <div className="ec-export-title">导出设置</div>
        <div className="ec-export-controls">
          <div className="ec-export-field">
            <label>格式</label>
            <select value={exportFormat} onChange={(e) => setExportFormat(e.target.value)}>
              <option value="timeline">时间线项目 (JSON)</option>
              <option value="premiere">Premiere Pro (XML)</option>
              <option value="finalcut">Final Cut Pro (FCPXML)</option>
              <option value="davinci">DaVinci Resolve (DRP)</option>
            </select>
          </div>
          <div className="ec-export-field">
            <label>分辨率</label>
            <select value={exportRes} onChange={(e) => setExportRes(e.target.value)}>
              <option value="3840x2160">4K (3840x2160)</option>
              <option value="1920x1080">1080p (1920x1080)</option>
              <option value="1280x720">720p (1280x720)</option>
            </select>
          </div>
          <div className="ec-export-field">
            <label>帧率</label>
            <select value={exportFps} onChange={(e) => setExportFps(Number(e.target.value))}>
              <option value="60">60 fps</option>
              <option value="30">30 fps</option>
              <option value="24">24 fps</option>
            </select>
          </div>
          <button
            className="ec-btn-export"
            onClick={handleExport}
            disabled={exporting || tracks.length === 0}
          >
            {exporting ? "导出中..." : "⬇ 导出项目"}
          </button>
        </div>
      </div>
    );
  }

  /* ── 主渲染 ── */

  return (
    <div className="editing-page">
      {/* 头部 */}
      <div className="editing-header">
        <h2>🎬 剪辑中心</h2>
        <div className="editing-header-actions">
          <input
            className="ec-search-input"
            type="text"
            placeholder="输入 Execution ID..."
            value={executionId}
            onChange={(e) => setExecutionId(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && loadEditingData()}
          />
          <button className="ec-btn-load" onClick={loadEditingData} disabled={loading}>
            {loading ? "加载中..." : "加载"}
          </button>
        </div>
      </div>

      {/* Toast */}
      {exportMsg && (
        <div className={`editing-toast ${exportMsg.ok ? "ok" : "error"}`}>
          <span>{exportMsg.text}</span>
          <button className="ec-toast-close" onClick={() => setExportMsg(null)}>✕</button>
        </div>
      )}

      {/* 主内容区：三栏布局 */}
      <div className="editing-main">
        {/* 左栏：媒体面板 */}
        <div className="editing-media-panel">
          <div className="ec-panel-title">媒体资源</div>
          {renderMediaPanel()}
        </div>

        {/* 右栏：预览 + 导出 */}
        <div className="editing-side">
          {/* 预览窗口 */}
          <div className="editing-preview">
            <div className="ec-panel-title">预览</div>
            {renderPreview()}
          </div>

          {/* 导出面板 */}
          {renderExportPanel()}
        </div>
      </div>

      {/* 底部：时间线 */}
      <div className="editing-timeline-section">
        {renderTimeline()}
      </div>
    </div>
  );
}
