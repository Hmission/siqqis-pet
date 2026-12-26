import React, { useState } from 'react';

interface GovBriefModalProps {
  visible: boolean;
  onClose: () => void;
}

export function GovBriefModal({ visible, onClose }: GovBriefModalProps) {
  const [generating, setGenerating] = useState(false);
  const [brief, setBrief] = useState('');
  const [error, setError] = useState('');

  const handleGenerate = async () => {
    setGenerating(true);
    setBrief('');
    setError('');
    try {
      const resp = await fetch('/api/governance/brief', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ question: '生成当前治理状态简报' }),
      });
      const data = await resp.json();
      if (data.ok && data.brief) {
        setBrief(data.brief);
      } else {
        setError(data.error || '简报生成失败');
      }
    } catch (e: unknown) {
      setError('请求异常: ' + String(e));
    }
    setGenerating(false);
  };

  if (!visible) return null;

  return (
    <div className="modal-overlay" onClick={onClose}>
      <div className="gov-brief-modal" onClick={(e) => e.stopPropagation()}>
        <div className="gov-brief-header">
          <h3>🤖 LLM 治理简报</h3>
          <button className="gov-btn-sm" onClick={onClose}>✕</button>
        </div>
        <div className="gov-brief-body">
          {!brief && !error && !generating && (
            <p className="gov-brief-hint">点击生成按钮，AI 将分析当前治理状态并输出简报与优化建议。</p>
          )}
          {generating && <p className="gov-brief-loading">⏳ 正在生成简报（调用 LLM 中）...</p>}
          {error && <p className="gov-brief-error">❌ {error}</p>}
          {brief && (
            <div className="gov-brief-content">
              {brief.split('\n').map((line, i) => <p key={i}>{line}</p>)}
            </div>
          )}
        </div>
        <div className="gov-brief-footer">
          <button className="gov-btn" onClick={handleGenerate} disabled={generating}>
            {generating ? '生成中...' : '生成简报'}
          </button>
        </div>
      </div>
    </div>
  );
}
