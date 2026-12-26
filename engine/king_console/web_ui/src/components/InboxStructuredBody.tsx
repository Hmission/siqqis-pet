/**
 * 收件箱正文：优先展示 summary / payload；否则尝试将 body 解析为 JSON 并表格化。
 * git_governance 来源走专用视图（中文标签 + 步骤矩阵 + 审计区原始 JSON）。
 */
import React from 'react';

import {
  GitGovernanceInboxBody,
  isGitGovernanceShape,
  tryParseGitGovernanceData,
} from './GitGovernanceInboxBody';
import { inboxKvKeyZh, inboxKvValueHint } from '../utils/inboxLabels';

type Props = {
  body?: string;
  summary?: string;
  payload?: Record<string, unknown>;
  source?: string;
  defaultCollapsed?: boolean;
  collapseChars?: number;
};

function tryParseJson(s: string): unknown {
  const t = s.trim();
  if (!t || (t[0] !== '{' && t[0] !== '[')) return null;
  try {
    return JSON.parse(t) as unknown;
  } catch {
    return null;
  }
}

function ScalarTable({ data }: { data: Record<string, unknown> }) {
  const rows = Object.entries(data).filter(([, v]) => v !== undefined);
  if (rows.length === 0) return null;
  return (
    <table className="inbox-kv-table">
      <tbody>
        {rows.map(([k, v]) => (
          <tr key={k}>
            <th>{inboxKvKeyZh(k)}</th>
            <td>
              {v !== null && typeof v === 'object' ? (
                <pre className="inbox-nested-pre">{JSON.stringify(v, null, 2)}</pre>
              ) : (
                inboxKvValueHint(k, v)
              )}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

export function InboxStructuredBody({
  body,
  summary,
  payload,
  source,
  defaultCollapsed = true,
  collapseChars = 360,
}: Props) {
  const [expanded, setExpanded] = React.useState(!defaultCollapsed);

  const structured = React.useMemo(() => {
    if (payload && typeof payload === 'object' && !Array.isArray(payload)) return payload;
    if (!body) return null;
    const p = tryParseJson(body);
    if (p && typeof p === 'object' && !Array.isArray(p)) return p as Record<string, unknown>;
    return null;
  }, [body, payload]);

  const gitGovData = React.useMemo(() => {
    const raw = tryParseGitGovernanceData(source, body, payload);
    if (!raw || !isGitGovernanceShape(raw)) return null;
    return raw;
  }, [source, body, payload]);

  const copyText = async (text: string) => {
    try {
      await navigator.clipboard.writeText(text);
    } catch {
      /* ignore */
    }
  };

  const rawText = body?.trim() || '';
  const isPlainOnly = !structured && rawText.length > 0;
  const showFold = isPlainOnly && rawText.length > collapseChars;
  const displayPlain = expanded || !showFold ? rawText : `${rawText.slice(0, collapseChars)}…`;

  const jsonBlob = structured ? JSON.stringify(structured, null, 2) : rawText;

  if (gitGovData) {
    return (
      <div className="inbox-structured-body inbox-structured-git-gov">
        <GitGovernanceInboxBody data={gitGovData} summary={summary} onCopy={(t) => void copyText(t)} />
      </div>
    );
  }

  return (
    <div className="inbox-structured-body">
      {summary && summary.trim() && <div className="inbox-summary-line">{summary}</div>}
      {source === 'git_governance' && (
        <div className="inbox-hint-line">
          完整会话结果可查阅仓库内 <code>data/governance/sessions/&lt;session_id&gt;.json</code>。
        </div>
      )}

      <div className="inbox-plain-toolbar">
        {structured && (
          <button type="button" className="dc-btn dc-btn-xs inbox-action-btn" onClick={() => void copyText(jsonBlob)}>
            复制 JSON
          </button>
        )}
        {rawText && !structured && (
          <button type="button" className="dc-btn dc-btn-xs inbox-action-btn" onClick={() => void copyText(rawText)}>
            复制正文
          </button>
        )}
        {showFold && (
          <button type="button" className="dc-btn dc-btn-xs inbox-action-btn" onClick={() => setExpanded((e) => !e)}>
            {expanded ? '收起' : '展开全文'}
          </button>
        )}
      </div>

      {structured && Object.keys(structured).length > 0 && <ScalarTable data={structured} />}

      {isPlainOnly && <pre className="inbox-plain-pre">{displayPlain}</pre>}
    </div>
  );
}
