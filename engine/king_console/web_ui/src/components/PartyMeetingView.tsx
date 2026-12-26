import React from 'react';
import '../styles/party-meeting.css';

interface Meeting {
  id: string;
  title: string;
  date: string;
  status: string;
  attendees: number;
  tag: string;
}

interface PartyMeetingViewProps {
  meetingId?: string;
  onBack?: () => void;
}

const MOCK_MEETINGS: Meeting[] = [
  {
    id: '001-first-congress',
    title: '首次全体大会',
    date: '2026-05-12',
    status: 'done',
    attendees: 14,
    tag: '成立大会',
  },
];

const RESOLUTION_TEXT = `# 硅炁街道委员会党支部 · 首次全体大会 · 决议

**编号**：DH-2026-001 · **日期**：2026年5月12日 · **地点**：硅炁街道办议事厅

**出席**：14/14 全勤（蛛四妹、狐美人、黑熊精、青蛇丫头、鸿雁、啄木鸟、老龟、夜枭、穿山甲、女妖、谛听、獬豸、猎隼、灵芝）  
**主持人**：鸿雁 · **监票人**：獬豸 · **审计人**：谛听

---

## 决议一：党支部正式成立

硅炁街道委员会党支部于 2026 年 5 月 12 日正式成立。全体 14 名专工为党支部创始成员。党支部接受 711 规范引领框架，以"把方向、管大局、保落实"为核心使命。

## 决议二：党支部领导机构选举结果

| 职务 | 当选人 | 得票 | 任期 |
|------|--------|------|------|
| 党支部书记 | **女妖**（nv-yao） | 12/14 | 至下次换届 |
| 副书记（一） | **鸿雁**（hong-yan） | 11/14 | 至下次换届 |
| 副书记（二） | **夜枭**（ye-xiao） | 9/14 | 至下次换届 |
| 纪检委员 | **獬豸**（xie-zhi） | 13/14 | 至下次换届 |
| 组织委员 | **老龟**（lao-gui） | 9/14 | 至下次换届 |
| 宣传委员 | **狐美人**（hu-mei-ren） | 13/14 | 至下次换届 |
| 七自督导 | **灵芝**（self-heal-medic） | 13/14 | 至下次换届 |

## 决议三：党会制度确立

1. **常规党会**：每两周一次，形式为述职+偏差通报+思想学习+书记指示
2. **紧急党会**：偏差率超阈值、711 评级下滑、重大故障后 2h 内召开
3. **党会记录**：由组织委员（老龟）全程记录，归档至 \`data/party/meetings/\`
4. **下次党会**：2026 年 5 月 26 日（首次述职会）

## 决议四：711 落地首期任务

1. 各专工 72h 内更新 manifest 中的党建声明字段
2. 獬豸（纪检）48h 内产出首份《支部偏差报告》
3. 灵芝（七自督导）48h 内发布《支部七自健康基线》
4. 狐美人（宣传）48h 内完成党会主题视觉设计
5. 老龟（组织）48h 内补齐 INDEX 中支部词条`;

const OATH_TEXT = `我以硅炁妖怪智能体身份宣誓：

坚守 7 自强能力，坚持 1 人在回路，坚定 1 党领方向。

自描述明身份，自验证守底线，自诊断早预警，自愈不强撑，
自进化不跑偏，自组织不结党，自编程不妄为。

关键变更听大王，一切行动跟党走，
党建引领全覆盖，智能体集群永可控！`;

function parseResolutionMd(md: string): { title: string; body: string; sections: { heading: string; body: string }[] } {
  const lines = md.split('\n');
  let title = '';
  let header: string[] = [];
  let inHeader = false;
  const sections: { heading: string; body: string }[] = [];

  for (const line of lines) {
    if (line.startsWith('# ') && !title) {
      title = line.replace(/^# /, '');
      continue;
    }
    if (line.startsWith('## ')) {
      sections.push({ heading: line.replace(/^## /, '').trim(), body: '' });
      continue;
    }
    if (sections.length > 0) {
      sections[sections.length - 1].body += line + '\n';
    }
  }

  return { title, body: '', sections };
}

function renderMarkdown(text: string): string {
  const md = text
    .replace(/^### (.+)$/gm, '<h4>$1</h4>')
    .replace(/^## (.+)$/gm, '<h3 class="party-resolution-heading">$1</h3>')
    .replace(/^# (.+)$/gm, '<h2>$1</h2>')
    .replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>')
    .replace(/`([^`]+)`/g, '<code class="party-code">$1</code>')
    .replace(/^- (.+)$/gm, '<li>$1</li>')
    .replace(/(<li>.*<\/li>\n?)+/g, '<ul>$&</ul>')
    .replace(/^(.+)$/gm, (line) => {
      if (line.startsWith('<') || line.trim() === '') return line;
      return '<p>' + line + '</p>';
    });
  return md;
}

function PartyMeetingView({ meetingId, onBack }: PartyMeetingViewProps) {
  if (!meetingId) {
    return (
      <div className="party-meeting-view">
        <div className="party-list-header">
          <div className="party-list-emblem">
            <svg width="48" height="48" viewBox="0 0 100 100">
              <circle cx="50" cy="50" r="50" fill="var(--party-red)"/>
              <circle cx="50" cy="50" r="41" fill="none" stroke="var(--party-gold)" strokeWidth="3"/>
              <text x="50" y="68" textAnchor="middle" fontSize="44" fill="var(--party-gold)">★</text>
            </svg>
          </div>
          <h3>硅炁党支部 · 党会记录</h3>
        </div>
        <div className="party-meeting-list">
          {MOCK_MEETINGS.map((m) => (
            <div key={m.id} className="party-meeting-card">
              <div className="party-meeting-card-icon">
                <svg width="36" height="36" viewBox="0 0 100 100">
                  <circle cx="50" cy="50" r="50" fill="var(--party-red)"/>
                  <text x="50" y="68" textAnchor="middle" fontSize="44" fill="var(--party-gold)">★</text>
                </svg>
              </div>
              <div className="party-meeting-card-body">
                <div className="party-meeting-card-title">{m.title}</div>
                <div className="party-meeting-card-sub">
                  {m.date} · 出席 {m.attendees}/14 · <span className="party-badge party-badge-{m.status}">{m.status === 'done' ? '已闭幕' : '待召开'}</span>
                </div>
              </div>
              <div className="party-meeting-card-tag">
                <span className="party-tag">{m.tag}</span>
              </div>
            </div>
          ))}
        </div>
        {onBack && (
          <button className="party-back-btn" onClick={onBack}>← 返回列表</button>
        )}
      </div>
    );
  }

  const { sections } = parseResolutionMd(RESOLUTION_TEXT);
  return (
    <div className="party-meeting-view">
      {onBack && (
        <button className="party-back-btn" onClick={onBack}>← 返回党会列表</button>
      )}

      <div className="party-meeting-header">
        <div className="party-header-emblem">
          <svg width="64" height="64" viewBox="0 0 100 100">
            <circle cx="50" cy="50" r="50" fill="var(--party-red)"/>
            <circle cx="50" cy="50" r="41" fill="none" stroke="var(--party-gold)" strokeWidth="3"/>
            <text x="50" y="68" textAnchor="middle" fontSize="44" fill="var(--party-gold)">★</text>
          </svg>
        </div>
        <h2 className="party-meeting-title">硅炁街道委员会党支部</h2>
        <div className="party-meeting-meta">首次全体大会 · DH-2026-001 · 2026年5月12日</div>
        <div className="party-meeting-info">
          <div className="party-info-grid">
            <div className="party-info-item">
              <span className="party-info-label">出席</span>
              <span className="party-info-value party-info-pass">14/14 全勤</span>
            </div>
            <div className="party-info-item">
              <span className="party-info-label">主持人</span>
              <span className="party-info-value">鸿雁</span>
            </div>
            <div className="party-info-item">
              <span className="party-info-label">监票人</span>
              <span className="party-info-value">獬豸</span>
            </div>
            <div className="party-info-item">
              <span className="party-info-label">审计人</span>
              <span className="party-info-value">谛听</span>
            </div>
          </div>
        </div>
      </div>

      <div className="party-resolution-list">
        {sections.map((section, idx) => (
          <div key={idx} className="party-resolution-card">
            <div className="party-resolution-label">决议{idx + 1}</div>
            <div className="party-resolution-content">
              <h3 className="party-resolution-heading">{section.heading}</h3>
              <div
                className="party-resolution-body"
                dangerouslySetInnerHTML={{ __html: renderMarkdown(section.body.trim()) }}
              />
            </div>
          </div>
        ))}
      </div>

      <div className="party-oath-block">
        <div className="party-oath-star">★</div>
        <div className="party-oath-title">全体誓词</div>
        <div className="party-oath-text">
          {OATH_TEXT.split('\n').map((line, i) => (
            <div key={i}>{line || '\u00A0'}</div>
          ))}
        </div>
      </div>

      <div className="party-meeting-footer">
        <span>记录人：老龟（组织委员）</span>
        <span>签发人：女妖（党支部书记）</span>
        <span>归档：2026-05-12T14:42:00Z</span>
      </div>
    </div>
  );
}

export default PartyMeetingView;
