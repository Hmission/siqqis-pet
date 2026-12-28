/**
 * 硅炁工作台 · 会话展示/交接纯工具层（零依赖 IIFE；从 chat_client.js 分离，不触网不写状态）。
 * 暴露 window.SiqqisChatSessionsKit，由 chat_client.js 消费。
 */
(function () {
    'use strict';

    function fmtSessionTime(iso) {
        var s = String(iso || '');
        if (!s) return '';
        var d = new Date(s);
        if (isNaN(d.getTime())) return s.slice(0, 16).replace('T', ' ');
        var mm = String(d.getMonth() + 1).padStart(2, '0');
        var dd = String(d.getDate()).padStart(2, '0');
        var hh = String(d.getHours()).padStart(2, '0');
        var mi = String(d.getMinutes()).padStart(2, '0');
        return mm + '-' + dd + ' ' + hh + ':' + mi;
    }
    function modeLabel(v) {
        return ({ assistant: '日常助手', governance: '治理专员', readonly: '只读顾问', patrol: '巡检分析' })[v] || v || '日常助手';
    }
    function permLabel(v) {
        return ({ readonly: '只读', standard: '标准' })[v] || v || '标准';
    }
    function statusLabel(v) {
        return v === 'archived' ? '已归档' : '进行中';
    }
    function riskLabel(v) {
        return ({ low: '轻微', medium: '中等', high: '高风险' })[v] || v || '中等';
    }
    function eventLabel(ev) {
        var map = {
            created: '创建会话', title_updated: '标题更新', pinned_changed: '置顶变更',
            status_changed: '状态变更', mode_changed: '模式变更', permission_changed: '权限变更',
            compacted: '整理上下文', closed: '会话收口', stopped: '停止执行',
        };
        var e = (ev && ev.event) || '事件';
        var p = (ev && ev.payload) || {};
        var label = map[e] || e;
        if (e === 'mode_changed') label += '：' + modeLabel(p.from) + ' → ' + modeLabel(p.to);
        else if (e === 'permission_changed') label += '：' + permLabel(p.from) + ' → ' + permLabel(p.to);
        else if (e === 'title_updated') label += '：' + (p.title || '');
        else if (e === 'status_changed') label += '：' + (p.from || '') + ' → ' + (p.to || '');
        return label + ' · ' + fmtSessionTime(ev && ev.created_at);
    }
    function mapMessages(rows) {
        return (Array.isArray(rows) ? rows : []).map(function (msg) {
            return { role: msg.role || 'assistant', content: msg.content || '' };
        });
    }
    function handoffMarkdown(d, opts) {
        var o = opts || {};
        var s = (d && d.summary) || '';
        var lines = ['# 对话交接摘要', '', '- 会话：' + (o.title || '对话') + '（' + (o.sessionId || '未保存') + '）', ''];
        lines.push('## 摘要', '', s || '（暂无摘要）', '');
        var cands = Array.isArray(d && d.memory_candidates) ? d.memory_candidates : [];
        if (cands.length) {
            lines.push('## 记忆候选', '');
            cands.forEach(function (c) { lines.push('- [ ] ' + String((c && c.text) || '')); });
            lines.push('');
        }
        return lines.join('\n');
    }
    function downloadText(filename, text, mime) {
        var blob = new Blob([text], { type: mime || 'text/plain;charset=utf-8' });
        var href = URL.createObjectURL(blob);
        var a = document.createElement('a');
        a.href = href;
        a.download = filename;
        document.body.appendChild(a);
        a.click();
        setTimeout(function () {
            URL.revokeObjectURL(href);
            if (a.parentNode) a.parentNode.removeChild(a);
        }, 100);
    }

    window.SiqqisChatSessionsKit = {
        fmtSessionTime: fmtSessionTime,
        modeLabel: modeLabel,
        permLabel: permLabel,
        statusLabel: statusLabel,
        riskLabel: riskLabel,
        eventLabel: eventLabel,
        mapMessages: mapMessages,
        handoffMarkdown: handoffMarkdown,
        downloadText: downloadText,
    };
})();
