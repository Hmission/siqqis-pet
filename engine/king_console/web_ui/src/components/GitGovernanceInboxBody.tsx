/**
 * Git 治理收件箱专用视图：表格化、中文标签、可观测字段；原始 JSON 折叠在「审计」区，符合控制台展示规范。
 */
import React from 'react';

const STEP_LABELS: Record<string, string> = {
  index_refresh: '索引刷新',
  doc_sync: '文档同步',
  git_add: '暂存（git add）',
  git_commit: '提交（git commit）',
  git_push: '推送（git push）',
  pre_commit: '预提交 / 统一门禁',
};

function modeLabel(mode: unknown): string {
  const s = String(mode ?? '').trim();
  if (s === 'worker') return '工作者模式（本地治理，不自动推送）';
  if (s === 'integrator') return '集成者模式（可含推送）';
  return s || '—';
}

function formatStepStatus(v: unknown): { text: string; tone: 'ok' | 'bad' | 'skip' | 'neutral' } {
  if (v === true) return { text: '是 / 已通过', tone: 'ok' };
  if (v === false) return { text: '否 / 未通过', tone: 'bad' };
  const s = String(v ?? '');
  if (/^skipped/i.test(s) || s.includes('skipped')) {
    const m = s.match(/\(([^)]+)\)/);
    const inner = m ? m[1] : '';
    return {
      text: inner ? `已跳过（${inner}）` : '已跳过',
      tone: 'skip',
    };
  }
  if (s.length > 120) return { text: `${s.slice(0, 120)}…`, tone: 'neutral' };
  return { text: s || '—', tone: 'neutral' };
}

function pickString(obj: Record<string, unknown>, keys: string[]): string {
  for (const k of keys) {
    const v = obj[k];
    if (v !== undefined && v !== null && String(v).trim() !== '') return String(v);
  }
  return '';
}

type Props = {
  data: Record<string, unknown>;
  summary?: string;
  onCopy: (text: string) => void;
};

export function GitGovernanceInboxBody({ data, summary, onCopy }: Props) {
  const success = data.success === true;
  const sessionId = pickString(data, ['session_id']);
  const mode = data.mode;
  const branch = pickString(data, ['git_branch']);
  const root = pickString(data, ['git_worktree_root']);
  const err = pickString(data, ['error', 'message']);
  const started = pickString(data, ['started_at']);
  const finished = pickString(data, ['finished_at']);
  const elapsed = data.elapsed_seconds;
  const pushStatus = pickString(data, ['push_status']);
  const stepsRaw = data.steps;
  const steps =
    stepsRaw !== null && typeof stepsRaw === 'object' && !Array.isArray(stepsRaw)
      ? (stepsRaw as Record<string, unknown>)
      : null;

  const jsonFull = JSON.stringify(data, null, 2);

  return (
    <div className="gg-inbox-panel">
      {summary?.trim() ? (
        <div className="gg-inbox-lead" role="status">
          <span className={`gg-badge ${success ? 'gg-badge-ok' : 'gg-badge-bad'}`}>{success ? '成功' : '失败'}</span>
          <span className="gg-inbox-lead-text">{summary.trim()}</span>
        </div>
      ) : (
        <div className="gg-inbox-lead">
          <span className={`gg-badge ${success ? 'gg-badge-ok' : 'gg-badge-bad'}`}>{success ? '成功' : '失败'}</span>
        </div>
      )}

      <div className="gg-inbox-hint">
        完整会话落盘：
        <code className="gg-code">
          data/governance/sessions/{sessionId || '〈session_id〉'}.json
        </code>
      </div>

      <table className="gg-kv-table" aria-label="Git 治理摘要">
        <tbody>
          <tr>
            <th scope="row">会话 ID</th>
            <td>
              <code className="gg-code">{sessionId || '—'}</code>
              {sessionId ? (
                <button type="button" className="dc-btn dc-btn-xs gg-inline-btn inbox-action-btn" onClick={() => onCopy(sessionId)}>
                  复制
                </button>
              ) : null}
            </td>
          </tr>
          <tr>
            <th scope="row">运行模式</th>
            <td>{modeLabel(mode)}</td>
          </tr>
          <tr>
            <th scope="row">分支</th>
            <td>
              <code className="gg-code">{branch || '—'}</code>
            </td>
          </tr>
          <tr>
            <th scope="row">工作区根目录</th>
            <td>
              <span className="gg-mono-path" title={root || undefined}>
                {root || '—'}
              </span>
            </td>
          </tr>
          {started ? (
            <tr>
              <th scope="row">开始时间</th>
              <td>{started}</td>
            </tr>
          ) : null}
          {finished ? (
            <tr>
              <th scope="row">结束时间</th>
              <td>{finished}</td>
            </tr>
          ) : null}
          {elapsed !== undefined && elapsed !== null ? (
            <tr>
              <th scope="row">耗时</th>
              <td>
                {typeof elapsed === 'number' ? `${elapsed} 秒` : String(elapsed)}
              </td>
            </tr>
          ) : null}
          {pushStatus ? (
            <tr>
              <th scope="row">推送状态</th>
              <td>{pushStatus}</td>
            </tr>
          ) : null}
          {err ? (
            <tr>
              <th scope="row">错误摘要</th>
              <td className="gg-cell-error">{err}</td>
            </tr>
          ) : null}
        </tbody>
      </table>

      {steps && Object.keys(steps).length > 0 ? (
        <div className="gg-steps-block">
          <div className="gg-section-title">步骤矩阵（可观测）</div>
          <table className="gg-steps-table" aria-label="治理步骤">
            <thead>
              <tr>
                <th scope="col">步骤</th>
                <th scope="col">状态（规范化）</th>
                <th scope="col">原始值</th>
              </tr>
            </thead>
            <tbody>
              {Object.entries(steps).map(([key, val]) => {
                const label = STEP_LABELS[key] || key;
                const st = formatStepStatus(val);
                return (
                  <tr key={key}>
                    <td>
                      <span className="gg-step-name">{label}</span>
                      <span className="gg-step-key">{key}</span>
                    </td>
                    <td>
                      <span className={`gg-step-pill gg-tone-${st.tone}`}>{st.text}</span>
                    </td>
                    <td>
                      <code className="gg-code-sm">{typeof val === 'object' ? JSON.stringify(val) : String(val)}</code>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      ) : null}

      <div className="gg-toolbar">
        <button type="button" className="dc-btn dc-btn-xs inbox-action-btn" onClick={() => onCopy(jsonFull)}>
          复制完整 JSON
        </button>
        <button type="button" className="dc-btn dc-btn-xs inbox-action-btn" onClick={() => onCopy(sessionId || '')} disabled={!sessionId}>
          仅复制会话 ID
        </button>
      </div>

      <details className="gg-raw-details">
        <summary>审计：查看原始结构化数据（导出 / 对照仓库 JSON）</summary>
        <pre className="gg-raw-pre">{jsonFull}</pre>
      </details>
    </div>
  );
}

export function tryParseGitGovernanceData(
  source: string | undefined,
  body: string | undefined,
  payload: Record<string, unknown> | undefined
): Record<string, unknown> | null {
  if (source !== 'git_governance') return null;
  if (payload && typeof payload === 'object' && !Array.isArray(payload) && Object.keys(payload).length > 0) {
    return payload;
  }
  if (!body?.trim()) return null;
  const t = body.trim();
  if (t[0] === '{') {
    try {
      const o = JSON.parse(t) as unknown;
      if (o && typeof o === 'object' && !Array.isArray(o)) return o as Record<string, unknown>;
    } catch {
      /* fall through */
    }
  }
  const i = t.indexOf('{');
  if (i >= 0) {
    try {
      const o = JSON.parse(t.slice(i)) as unknown;
      if (o && typeof o === 'object' && !Array.isArray(o)) return o as Record<string, unknown>;
    } catch {
      return null;
    }
  }
  return null;
}

export function isGitGovernanceShape(obj: Record<string, unknown>): boolean {
  return (
    ('session_id' in obj && typeof obj.session_id === 'string') ||
    ('steps' in obj && obj.steps !== null && typeof obj.steps === 'object') ||
    ('git_branch' in obj && 'mode' in obj)
  );
}
