/**
 * 硅炁桌宠对话客户端（轻量 ReAct 工作台 · 单发行包）
 * 链路：桌宠本机写闸门 /api/pet/chat/stream + /api/pet/chat/sessions*（同源 + JSON + x-pet-token）。
 * 职责：流式对话渲染（Markdown/思考折叠/动作行/审批条/继续/停止/错误诚实）、多会话工作台
 * （左会话栏/顶栏模式权限/右治理抽屉/分页/交接导出/记忆候选确认/彻底删除）；展示与交接纯工具在 chat_sessions.js。
 * 边界：不直连模型/不复制 DSH；只经桌宠代理访问 core；用户可见文案只使用中文产品语言。
 */
(function () {
    var btn = document.getElementById('dws-chat-btn');
    var panel = document.getElementById('dws-chat-panel');
    var closeBtn = document.getElementById('dws-chat-close');
    var emptyEl = document.getElementById('dws-chat-empty');
    var messagesEl = document.getElementById('dws-chat-messages');
    var inputEl = document.getElementById('dws-chat-input');
    var sendBtn = document.getElementById('dws-chat-send');
    if (!btn || !panel || !messagesEl || !inputEl || !sendBtn) return;

    // 轻量 ReAct 工作台：会话侧栏 / 顶栏 / 右治理抽屉（DOM 缺失时自动降级为旧单会话界面）
    var chatCardEl = document.querySelector('#chat-panel .chat-card');
    var workbenchToggleEl = document.getElementById('chat-workbench-toggle');
    var toggleSessionsEl = document.getElementById('chat-toggle-sessions');
    var toggleSideEl = document.getElementById('chat-toggle-side');
    var sessionTitleEl = document.getElementById('chat-session-title');
    var contextChipEl = document.getElementById('chat-context-chip');
    var newSessionEl = document.getElementById('chat-new-session');
    var sessionSearchEl = document.getElementById('chat-session-search');
    var sessionListEl = document.getElementById('chat-session-list');
    var sessionEmptyEl = document.getElementById('chat-session-empty');
    var filterActiveEl = document.getElementById('chat-session-filter-active');
    var filterArchivedEl = document.getElementById('chat-session-filter-archived');
    var todoListEl = document.getElementById('chat-todo-list');
    var overviewBodyEl = document.getElementById('chat-overview-body');
    var activityListEl = document.getElementById('chat-activity-list');
    var loadOlderEl = document.getElementById('chat-load-older');
    var stopBtnEl = document.getElementById('dws-chat-stop');
    var globalUsageEl = document.getElementById('chat-global-usage');
    var modeSelectEl = document.getElementById('chat-session-mode');
    var permSelectEl = document.getElementById('chat-session-permission');
    var handoffSummaryEl = document.getElementById('chat-handoff-summary');
    var candidatesEl = document.getElementById('chat-memory-candidates');
    var handoffCopyEl = document.getElementById('chat-handoff-copy');
    var handoffMdEl = document.getElementById('chat-handoff-export-md');
    var handoffJsonEl = document.getElementById('chat-handoff-export-json');
    var sideTabEls = [].slice.call(document.querySelectorAll('.chat-side-tabs [data-tab]'));
    var sidePaneEls = [].slice.call(document.querySelectorAll('.chat-side-pane[data-pane]'));
    if (todoListEl && !todoListEl.children.length) todoListEl.textContent = '暂无待办';
    if (overviewBodyEl && !overviewBodyEl.textContent.trim()) overviewBodyEl.textContent = '选择或开始一段对话后显示会话概览。';
    if (activityListEl && !activityListEl.textContent.trim()) activityListEl.textContent = '暂无执行记录';

    var apiBase = (window._apiOrigin ? window._apiOrigin() : '') + (window.API_BASE || '');
    var CHAT_STREAM_PATH = '/api/pet/chat/stream';
    function petToken() {
        var meta = document.querySelector('meta[name="pet-local-token"]');
        return (meta && meta.getAttribute('content')) || '';
    }
    function postHeaders() {
        return { 'Content-Type': 'application/json', 'x-pet-token': petToken() };
    }
    function zhChatError(raw) {
        var s = String(raw == null ? '' : raw).trim();
        if (!s) return '请求失败';
        if (s === 'unreachable' || /Failed to fetch|NetworkError|fetch failed|Load failed/i.test(s)) return '无法连接硅炁';
        if (s === 'embodiment_disabled') return '功能已关闭';
        if (s === 'timeout' || /aborted|abort/i.test(s)) return '请求超时，请稍后重试';
        if (s === 'empty_message') return '消息为空';
        if (s === 'message_too_long') return '消息过长（上限 4000 字）';
        if (/^model_not_configured/i.test(s)) return '尚未配置模型：请在「对话 → 模型设置」填写 API Key / 模型 / 接口地址（本机模型可留空 Key）';
        if (/^model_config_error/i.test(s)) return '模型配置有误：请在「对话 → 模型设置」检查接口地址 / Key';
        if (/^llm_unavailable/i.test(s)) return '模型调用失败：' + s.replace(/^llm_unavailable:\s*/i, '').slice(0, 120);
        var m = /^http_(\d+)$/.exec(s);
        if (m) return '服务返回 ' + m[1];
        if (/[\u4e00-\u9fff]/.test(s)) return s;
        return '请求失败';
    }

    var SESSION_KEY = 'king_current_session_id';
    var STREAM_TIMEOUT_MS = 45000;
    var LEGACY_SESSION_KEY = 'dws_shadow_chat_session';
    var _loaded = false;
    var _sending = false;
    var _sessionId = localStorage.getItem(SESSION_KEY) || localStorage.getItem(LEGACY_SESSION_KEY) || '';
    if (_sessionId && !localStorage.getItem(SESSION_KEY)) {
        try {
            localStorage.setItem(SESSION_KEY, _sessionId);
        } catch (_e) { /* ignore */ }
    }
    var _messages = [];
    var _oldestMessageId = null;
    var _hasMoreMessages = false;
    var _loadingOlder = false;
    var _activeController = null;
    var _stopping = false;
    var _draftMode = 'assistant';
    var _draftPermission = 'standard';
    var _lastCloseout = null;
    var _savedCandidateKeys = {};
    var _lastApprovalMeta = null;
    function toggle() {
        panel.classList.toggle('open');
        if (panel.classList.contains('open')) {
            ensureLoaded();
            focusInput();
        }
    }

    function close() {
        panel.classList.remove('open');
    }

    function focusInput() {
        window.requestAnimationFrame(function () {
            inputEl.focus();
            inputEl.setSelectionRange(inputEl.value.length, inputEl.value.length);
        });
    }

    function setSending(next) {
        _sending = !!next;
        sendBtn.disabled = _sending;
        inputEl.disabled = _sending;
        sendBtn.textContent = _sending ? '发送中...' : '发送';
        if (stopBtnEl) {
            stopBtnEl.hidden = !_sending;
            stopBtnEl.disabled = !_sending || _stopping;
            stopBtnEl.textContent = _stopping ? '停止中...' : '停止';
        }
    }
    function stopSending() {
        if (!_sending || _stopping) return;
        _stopping = true;
        if (stopBtnEl) { stopBtnEl.disabled = true; stopBtnEl.textContent = '停止中...'; }
        if (_activeController) {
            try { _activeController.abort('user_stop'); }
            catch (_e) { try { _activeController.abort(); } catch (_e2) { /* ignore */ } }
        }
        var sid = _sessionId;
        if (sid) {
            fetch(apiUrl(SESSION_API + '/' + encodeURIComponent(sid) + '/stop'), {
                method: 'POST', headers: postHeaders(), body: '{}',
            }).then(function () {
                if (sid === _sessionId) { loadSessionDetail(sid); refreshSessions(); }
            }).catch(function () { /* ignore */ });
        }
    }

    function updateEmptyState() {
        var hasMessages = _messages.length > 0;
        if (emptyEl) emptyEl.hidden = hasMessages;
        messagesEl.hidden = !hasMessages;
    }

    function scrollToBottom() {
        window.requestAnimationFrame(function () {
            messagesEl.scrollTop = messagesEl.scrollHeight;
        });
    }

    function formatRole(role) {
        if (role === 'user') return '你';
        if (role === 'assistant') return '硅炁';
        return '系统';
    }

    function apiUrl(path) {
        return apiBase + path;
    }
    var ChatSessionKit = window.SiqqisChatSessionsKit || {};
    var _fmtSessionTime = ChatSessionKit.fmtSessionTime || function (s) { return String(s || ''); };
    var _modeLabel = ChatSessionKit.modeLabel || function (v) { return v || '日常助手'; };
    var _permLabel = ChatSessionKit.permLabel || function (v) { return v || '标准'; };
    var _statusLabel = ChatSessionKit.statusLabel || function (v) { return v === 'archived' ? '已归档' : '进行中'; };
    var _riskLabel = ChatSessionKit.riskLabel || function (v) { return v || '中等'; };
    var _eventLabel = ChatSessionKit.eventLabel || function (ev) { return (ev && ev.event) || '事件'; };
    var _mapMessages = ChatSessionKit.mapMessages || function (rows) { return Array.isArray(rows) ? rows : []; };
    var _downloadText = ChatSessionKit.downloadText || function () {};

    /* ── 十七期 W6：回复 md 渲染（零依赖 · 先转义后转换 · 词表最小集）──
     * 大王：“聊天窗口内回复内容都是 md 格式，没有 md 展示解析？”
     * 铁律：先 _mdEsc 转义再替换 md 记号（XSS 安全；链接仅放行 http/https/mailto）；
     * 原文同时存 el.dataset.mdSrc（供 _messages 回读保真，不丢 md 记号）。 */
    function _mdEsc(s) {
        return String(s == null ? '' : s)
            .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;');
    }
    function _mdInline(esc) {
        var codes = [];
        var s = esc.replace(/`([^`\n]+)`/g, function (_m, c) {
            codes.push(c); return '\u0000C' + (codes.length - 1) + '\u0000';
        });
        s = s.replace(/\*\*([^*\n]+)\*\*/g, '<strong>$1</strong>');
        s = s.replace(/(^|[^*])\*([^*\n]+)\*(?!\*)/g, '$1<em>$2</em>');
        s = s.replace(/\[([^\]\n]+)\]\((https?:\/\/[^\s)]+|mailto:[^\s)]+)\)/g,
            '<a class="md-link" href="$2" target="_blank" rel="noopener noreferrer">$1</a>');
        s = s.replace(/\u0000C(\d+)\u0000/g, function (_m, i) {
            return '<code class="md-code">' + codes[+i] + '</code>';
        });
        return s;
    }
    function _mdRender(src) {
        var lines = _mdEsc(src).replace(/\r\n?/g, '\n').split('\n');
        var out = [];
        var i = 0, n = lines.length;
        while (i < n) {
            var line = lines[i];
            if (/^\s*```/.test(line)) {                      // 代码块
                var buf = [];
                i++;
                while (i < n && !/^\s*```\s*$/.test(lines[i])) { buf.push(lines[i]); i++; }
                i++;
                out.push('<pre class="md-pre"><code>' + buf.join('\n') + '</code></pre>');
                continue;
            }
            var mh = /^(#{1,4})\s+(.*)$/.exec(line);         // 标题
            if (mh) { out.push('<div class="md-h md-h' + mh[1].length + '">' + _mdInline(mh[2]) + '</div>'); i++; continue; }
            if (/^\s*&gt;\s?/.test(line)) {                   // 引用（_mdEsc 已把 > 转义为 &gt;）
                var qb = [];
                while (i < n && /^\s*&gt;\s?/.test(lines[i])) { qb.push(_mdInline(lines[i].replace(/^\s*&gt;\s?/, ''))); i++; }
                out.push('<blockquote class="md-quote">' + qb.join('<br>') + '</blockquote>');
                continue;
            }
            if (/^\s*[-*+]\s+/.test(line)) {                 // 无序列表
                var ub = [];
                while (i < n && /^\s*[-*+]\s+/.test(lines[i])) { ub.push('<li>' + _mdInline(lines[i].replace(/^\s*[-*+]\s+/, '')) + '</li>'); i++; }
                out.push('<ul class="md-ul">' + ub.join('') + '</ul>');
                continue;
            }
            if (/^\s*\d{1,3}[.)]\s+/.test(line)) {           // 有序列表
                var ob = [];
                while (i < n && /^\s*\d{1,3}[.)]\s+/.test(lines[i])) { ob.push('<li>' + _mdInline(lines[i].replace(/^\s*\d{1,3}[.)]\s+/, '')) + '</li>'); i++; }
                out.push('<ol class="md-ol">' + ob.join('') + '</ol>');
                continue;
            }
            if (/^\s*(-{3,}|\*{3,})\s*$/.test(line)) { out.push('<hr class="md-hr">'); i++; continue; }
            if (!line.trim()) { i++; continue; }
            var pb = [];
            while (i < n && lines[i].trim() &&
                   !/^\s*(```|#{1,4}\s|&gt;\s?|[-*+]\s|\d{1,3}[.)]\s|-{3,}\s*$|\*{3,}\s*$)/.test(lines[i])) {
                pb.push(_mdInline(lines[i])); i++;
            }
            out.push('<div class="md-p">' + pb.join('<br>') + '</div>');
        }
        return out.join('');
    }
    /* ── 十七期 W7：对齐街道办（king_console）成熟范式 —— marked + highlight.js + DOMPurify ──
     * 街道办同款三件套（CDN 延迟加载）；不可达时回退 W6 自研 _mdRender（离线保底，双径同观感）。
     * 管道：marked.parse → hljs 高亮 → 代码块头（语言标+复制钮）→ DOMPurify.sanitize。 */
    var _mdMarkedReady = false;
    function _mdDecodeCode(code) {
        return code.replace(/&amp;/g, '&').replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&quot;/g, '"');
    }
    function _mdHighlight(html) {
        var hljs = window.hljs;
        if (!hljs) return html;
        return html
            .replace(/<pre><code class="language-(\w+)">([\s\S]*?)<\/code><\/pre>/g, function (match, lang, code) {
                try {
                    if (hljs.getLanguage(lang)) {
                        return '<pre><code class="hljs language-' + lang + '">' +
                            hljs.highlight(_mdDecodeCode(code), { language: lang }).value + '</code></pre>';
                    }
                } catch (e) { /* ignore */ }
                return match;
            })
            .replace(/<pre><code>([\s\S]*?)<\/code><\/pre>/g, function (match, code) {
                try {
                    return '<pre><code class="hljs">' + hljs.highlightAuto(_mdDecodeCode(code)).value + '</code></pre>';
                } catch (e) { /* ignore */ }
                return match;
            });
    }
    function _mdAddCopyBtn(html) {
        return html.replace(/<pre><code(.*?)>([\s\S]*?)<\/code><\/pre>/g, function (match, attrs, code) {
            var m = attrs.match(/language-(\w+)/);
            var label = m ? '<span class="code-lang">' + m[1] + '</span>' : '';
            return '<div class="code-block-wrapper"><div class="code-block-header">' + label +
                '<button class="code-copy-btn" onclick="window._copyCode(this)">复制</button></div>' +
                '<pre><code' + attrs + '>' + code + '</code></pre></div>';
        });
    }
    function _mdFallbackCopy(text, btn) {
        var ta = document.createElement('textarea');
        ta.value = text;
        ta.style.cssText = 'position:fixed;left:-9999px;';
        document.body.appendChild(ta);
        ta.select();
        try {
            document.execCommand('copy');
            btn.textContent = '✓ 已复制';
            setTimeout(function () { btn.textContent = '复制'; }, 1500);
        } catch (e) { /* ignore */ }
        document.body.removeChild(ta);
    }
    window._copyCode = function (btn) {
        var wrap = btn.closest('.code-block-wrapper');
        var pre = wrap && wrap.querySelector('pre code');
        if (!pre) return;
        var text = pre.textContent || pre.innerText || '';
        if (navigator.clipboard && navigator.clipboard.writeText) {
            navigator.clipboard.writeText(text).then(function () {
                btn.textContent = '✓ 已复制';
                setTimeout(function () { btn.textContent = '复制'; }, 1500);
            }).catch(function () { _mdFallbackCopy(text, btn); });
        } else {
            _mdFallbackCopy(text, btn);
        }
    };
    function _mdStructured(src) {
        var marked = window.marked, DOMPurify = window.DOMPurify;
        if (marked && typeof marked.parse === 'function') {
            try {
                if (!_mdMarkedReady && typeof marked.setOptions === 'function') {
                    marked.setOptions({ breaks: true, gfm: true });
                    _mdMarkedReady = true;
                }
                var html = marked.parse(src);
                html = _mdHighlight(html);
                html = _mdAddCopyBtn(html);
                if (DOMPurify && typeof DOMPurify.sanitize === 'function') {
                    return DOMPurify.sanitize(html, {
                        ADD_ATTR: ['class', 'onclick', 'data-code'],
                        ADD_TAGS: ['button'],
                    });
                }
                return html;
            } catch (e) {
                console.warn('[chat] marked 渲染异常，回退自研渲染：', e);
            }
        }
        return _mdRender(src);   // W6 自研渲染器（离线/异常保底）
    }
    function _mdInto(el, raw) {
        if (!el) return;
        var src = String(raw == null ? '' : raw);
        el.dataset.mdSrc = src;
        el.innerHTML = _mdStructured(src);
    }
    /* ── 十七期 W9：compact 气泡内结构懒建 —— [思考折叠块(可选)] + [回复体] ──
     * 思考折叠块（thinking/reasoning 原文等宽）与回复体分离；
     * 无 kind 的旧链路/历史/fallback 永不建思考块（零行为变化）。 */
    function _ensureReplyBody(bubble) {
        var rb = bubble.querySelector('.dws-reply-body');
        if (rb) return rb;
        var old = bubble.dataset.mdSrc || '';
        bubble.innerHTML = '';
        rb = document.createElement('div');
        rb.className = 'dws-reply-body';
        bubble.appendChild(rb);
        if (old) rb.dataset.mdSrc = old;
        return rb;
    }
    /* W26（对齐 IDE 深度思考形态）：思考块按序追加——每轮一个新块，标题带时长；
     * 与工具卡交替成“深度思考→行动→深度思考”链（旧单例 _ensureThinkFold 的升级版）。 */
    function _appendThinkFold(bubble, ms) {
        var rb = _ensureReplyBody(bubble);
        var d = document.createElement('details');
        d.className = 'dws-think-fold';
        var s = document.createElement('summary');
        s.className = 'dws-think-summary';
        s.textContent = (ms > 0)
            ? ('💭 深度思考 · ' + Math.round(ms / 1000) + 's · 点击展开')
            : '💡 思考过程 · 点击展开';
        var pre = document.createElement('pre');
        pre.className = 'dws-think-pre';
        d.appendChild(s);
        d.appendChild(pre);
        bubble.insertBefore(d, rb);
        return pre;
    }
    /* W27（对齐 IDE“已操作·1次检索”配对视）：动作行按序追加——与深度思考块交替成链 */
    function _appendActionLine(bubble, tool, args) {
        var rb = _ensureReplyBody(bubble);
        var el = document.createElement('div');
        el.className = 'dws-action-line';
        var _a = args && typeof args === 'object' ? JSON.stringify(args) : String(args || '');
        el.textContent = '🛠 ' + (tool || 'tool') + (_a && _a !== '{}' ? ' · ' + _a.slice(0, 90) : '');
        bubble.insertBefore(el, rb);
        return el;
    }
    /* W11（ADR-0388 契约 §二）：状态条族 —— 门禁/在岗/收口/阻断四 kind；
     * 同 kind 保最新（gate_recheck 覆盖 gate；routing 与 governance/route 去重），封顶 4 条。 */
    function _statusLine(bubble, kind, text) {
        var el = bubble.querySelector('.dws-status-line[data-kind="' + kind + '"]');
        if (!el) {
            _ensureReplyBody(bubble);
            var all = bubble.querySelectorAll('.dws-status-line');
            if (all.length >= 4) { all[all.length - 1].parentNode.removeChild(all[all.length - 1]); }
            el = document.createElement('div');
            el.className = 'dws-status-line';
            el.setAttribute('data-kind', kind);
            bubble.insertBefore(el, bubble.firstChild);
        }
        el.textContent = text;
        return el;
    }
    async function _decideApproval(approvalId, decision) {
        if (!approvalId) return false;
        try {
            var data = await _jsonFetch('/api/pet/chat/approvals/' + encodeURIComponent(approvalId) + '/decide', {
                method: 'POST', headers: postHeaders(), body: JSON.stringify({ decision: decision }),
            });
            _clearConfirmBars();
            _lastApprovalMeta = null;
            _systemNotice(String((data && data.response) || (decision === 'reject' ? '已取消待确认操作。' : '已确认执行。')));
            if (_sessionId) { await loadSessionDetail(_sessionId); await refreshSessions(); }
            return true;
        } catch (err) {
            _systemNotice('审批操作失败：' + String((err && err.message) || err).slice(0, 100));
            return false;
        }
    }
    /* W11（契约 §三）：确认行动条 —— recon→exec 的桥（点✅发字面“确认”，由词表保证命中） */
    function _ensureConfirmBar(host, approvalId, risk) {
        if (!host || host.querySelector('.dws-confirm-bar')) return;
        var bar = document.createElement('div');
        bar.className = 'dws-confirm-bar';
        var ok = document.createElement('button');
        ok.type = 'button';
        ok.textContent = '✅ 确认执行';
        ok.addEventListener('click', function (e) { e.stopPropagation(); _sendConfirm(); });
        var edit = document.createElement('button');
        edit.type = 'button';
        edit.className = 'secondary';
        edit.textContent = '✏️ 改方案';
        edit.addEventListener('click', function (e) { e.stopPropagation(); focusInput(); });
        var cancel = document.createElement('button');
        cancel.type = 'button';
        cancel.className = 'secondary';
        cancel.textContent = '取消';
        cancel.addEventListener('click', function (e) {
            e.stopPropagation();
            if (approvalId) _decideApproval(approvalId, 'reject');
            else { inputEl.value = '取消'; sendMessage(); }
        });
        bar.appendChild(ok);
        bar.appendChild(edit);
        bar.appendChild(cancel);
        if (risk) {
            var rEl = document.createElement('span');
            rEl.className = 'dws-confirm-risk';
            rEl.textContent = '风险：' + _riskLabel(risk) + (approvalId ? ' · 待确认' : '');
            bar.appendChild(rEl);
        }
        host.appendChild(bar);
    }
    function _sendConfirm() {
        if (_sending) return;
        inputEl.value = '确认';
        sendMessage();
    }
    /* W16（契约 §三）：到限续跑条——「▶ 继续」发字面“继续”（后端 _continue_states 命中续跑） */
    function _ensureContinueBar(host) {
        if (!host || host.querySelector('.dws-confirm-bar')) return;
        var bar = document.createElement('div');
        bar.className = 'dws-confirm-bar';
        var cont = document.createElement('button');
        cont.type = 'button';
        cont.textContent = '▶ 继续';
        cont.addEventListener('click', function (e) { e.stopPropagation(); _continueSend(); });
        bar.appendChild(cont);
        host.appendChild(bar);
    }
    function _continueSend() {
        if (_sending) return;
        inputEl.value = '继续';
        sendMessage();
    }

    function appendMessage(role, content, options) {
        var opts = options || {};
        var row = document.createElement('div');
        row.className = 'dws-chat-bubble-row role-' + role;

        var label = document.createElement('div');
        label.className = 'dws-chat-role';
        label.textContent = formatRole(role);

        var bubble = document.createElement('div');
        bubble.className = 'dws-chat-bubble';
        _mdInto(bubble, content || '');   // 十七期 W6：md 渲染（先转义后转换）
        if (opts.streaming) bubble.classList.add('is-streaming');

        row.appendChild(label);
        row.appendChild(bubble);
        messagesEl.appendChild(row);
        scrollToBottom();
        return bubble;
    }

    function renderMessages(list, opts) {
        messagesEl.innerHTML = '';
        _messages = Array.isArray(list) ? list.slice() : [];
        _messages.forEach(function (msg) {
            appendMessage(msg.role || 'assistant', msg.content || '');
        });
        updateEmptyState();
        if (!(opts && opts.keepScroll)) scrollToBottom();
    }

    function buildHistory() {
        var list = _messages.filter(function (msg) {
            return (msg.role === 'user' || msg.role === 'assistant') && String(msg.content || '').trim();
        });
        // 本轮用户消息已加入 _messages：历史只带前轮，不重复当前 message
        if (list.length && list[list.length - 1].role === 'user') list = list.slice(0, -1);
        return list.slice(-20).map(function (msg) {
            return { role: msg.role, content: msg.content || '' };
        });
    }

    function createIdleAbort(timeoutMs, reason) {
        var controller = new AbortController();
        var timer = null;
        function clear() {
            if (timer) {
                window.clearTimeout(timer);
                timer = null;
            }
        }
        function arm() {
            clear();
            timer = window.setTimeout(function () {
                try {
                    controller.abort(reason || 'stream_idle_timeout');
                } catch (_e) {
                    controller.abort();
                }
            }, timeoutMs);
        }
        arm();
        return { controller: controller, reset: arm, clear: clear };
    }

    /* ── 轻量 ReAct 工作台：会话管理 / 右抽屉 / 生命周期入口 ── */
    var _sessions = [];
    var _sessionFilter = 'active';
    var _activeSession = null;
    var _openSessionMenuId = null;
    var _sessionsCollapsed = _readPaneFlag('siqqis_chat_sessions_collapsed');
    var _sideCollapsed = _readPaneFlag('siqqis_chat_side_collapsed');
    var _sideTab = 'plan';
    var _sessionSearchTimer = null;
    var SESSION_API = '/api/pet/chat/sessions';

    function _sessionHeaders(write) {
        return write ? postHeaders() : {};
    }
    async function _jsonFetch(path, opts) {
        var res = await fetch(apiUrl(path), Object.assign({ cache: 'no-store' }, opts || {}));
        var data = {};
        try { data = await res.json(); } catch (_e) { data = {}; }
        if (!res.ok || (data && data.ok === false)) {
            var reason = (data && (data.error || data.reason || data.message)) || ('http_' + res.status);
            throw new Error(String(reason));
        }
        return data;
    }
    function _readPaneFlag(key) {
        try { return localStorage.getItem(key) === '1'; } catch (_e) { return false; }
    }
    function _savePaneFlag(key, value) {
        try { if (value) localStorage.setItem(key, '1'); else localStorage.removeItem(key); } catch (_e) { /* ignore */ }
    }
    function applyPaneState() {
        if (!chatCardEl) return;
        chatCardEl.classList.toggle('sessions-collapsed', !!_sessionsCollapsed);
        chatCardEl.classList.toggle('side-collapsed', !!_sideCollapsed);
        if (toggleSessionsEl) {
            toggleSessionsEl.setAttribute('aria-expanded', _sessionsCollapsed ? 'false' : 'true');
            toggleSessionsEl.title = _sessionsCollapsed ? '展开会话栏' : '收起会话栏';
            toggleSessionsEl.setAttribute('aria-label', toggleSessionsEl.title);
        }
        if (toggleSideEl) {
            toggleSideEl.setAttribute('aria-expanded', _sideCollapsed ? 'false' : 'true');
            toggleSideEl.title = _sideCollapsed ? '展开侧栏' : '收起侧栏';
            toggleSideEl.setAttribute('aria-label', toggleSideEl.title);
        }
    }
    function setSessionsCollapsed(next) {
        _sessionsCollapsed = !!next;
        _savePaneFlag('siqqis_chat_sessions_collapsed', _sessionsCollapsed);
        applyPaneState();
        if (!_sessionsCollapsed) refreshSessions();
    }
    function setSideCollapsed(next) {
        _sideCollapsed = !!next;
        _savePaneFlag('siqqis_chat_side_collapsed', _sideCollapsed);
        applyPaneState();
        if (!_sideCollapsed && _sessionId) loadSessionDetail(_sessionId);
    }
    function updateSessionTitle(title) {
        if (sessionTitleEl) sessionTitleEl.textContent = title || '新对话';
    }
    function updateContextChip(percent) {
        if (!contextChipEl) return;
        if (percent == null) contextChipEl.textContent = '上下文 --';
        else contextChipEl.textContent = '上下文 ' + Math.round(Number(percent) || 0) + '%';
    }
    function _clearConfirmBars() {
        var bars = document.querySelectorAll('.dws-confirm-bar');
        for (var i = 0; i < bars.length; i++) { bars[i].parentNode.removeChild(bars[i]); }
    }
    function _systemNotice(text) {
        appendMessage('system', text);
        updateEmptyState();
    }
    function _updateFilterButtons() {
        if (filterActiveEl) filterActiveEl.classList.toggle('active', _sessionFilter === 'active');
        if (filterArchivedEl) filterArchivedEl.classList.toggle('active', _sessionFilter === 'archived');
    }
    async function refreshSessions() {
        if (!sessionListEl) return;
        try {
            var q = sessionSearchEl ? String(sessionSearchEl.value || '').trim() : '';
            var params = '?status=' + encodeURIComponent(_sessionFilter) + '&limit=50';
            if (q) params += '&q=' + encodeURIComponent(q);
            var data = await _jsonFetch(SESSION_API + params);
            _sessions = Array.isArray(data.sessions) ? data.sessions : [];
            renderSessionList();
            if (globalUsageEl) {
                var gu = data && data.usage;
                globalUsageEl.textContent = gu
                    ? ('累计 ' + (gu.total_tokens || 0) + ' tokens' + (gu.cache_tokens ? ' · 缓存 ' + gu.cache_tokens : '') + ' · 会话 ' + (gu.sessions || 0))
                    : '';
            }
        } catch (_e) {
            _sessions = [];
            renderSessionList();
        }
    }
    async function _patchSession(id, body) {
        var data = await _jsonFetch(SESSION_API + '/' + encodeURIComponent(id), {
            method: 'PATCH',
            headers: _sessionHeaders(true),
            body: JSON.stringify(body || {}),
        });
        return data;
    }
    async function _deleteSessionReq(id, purge) {
        return _jsonFetch(SESSION_API + '/' + encodeURIComponent(id) + (purge ? '?purge=true' : ''), {
            method: 'DELETE',
            headers: _sessionHeaders(true),
        });
    }
    function _beginSessionRename(sess, titleEl) {
        var editingItem = titleEl.closest ? titleEl.closest('.chat-session-item') : null;
        if (editingItem) editingItem.classList.add('renaming');
        var input = document.createElement('input');
        input.type = 'text';
        input.className = 'chat-session-rename';
        input.maxLength = 80;
        input.value = sess.title || '新对话';
        titleEl.replaceWith(input);
        input.focus();
        input.select();
        var done = false;
        async function commit() {
            if (done) return;
            done = true;
            var val = input.value.trim();
            if (!val) { renderSessionList(); return; }
            try {
                await _patchSession(sess.id, { title: val });
                if (sess.id === _sessionId) updateSessionTitle(val);
                await refreshSessions();
                if (sess.id === _sessionId) loadSessionDetail(sess.id);
            } catch (err) {
                _systemNotice('重命名失败：' + String(err.message || err).slice(0, 100));
                renderSessionList();
            }
        }
        input.addEventListener('keydown', function (e) {
            if (e.key === 'Enter') { e.preventDefault(); commit(); }
            else if (e.key === 'Escape') { done = true; renderSessionList(); }
        });
        input.addEventListener('blur', function () { commit(); });
    }
    function renderSessionList() {
        if (!sessionListEl) return;
        if (_openSessionMenuId && !_sessions.some(function (s) { return s.id === _openSessionMenuId; })) {
            _openSessionMenuId = null;
        }
        sessionListEl.innerHTML = '';
        if (sessionEmptyEl) sessionEmptyEl.hidden = _sessions.length > 0;
        _sessions.forEach(function (sess) {
            var item = document.createElement('div');
            item.className = 'chat-session-item' + (sess.id === _sessionId ? ' active' : '');
            item.dataset.sessionId = sess.id;
            var head = document.createElement('div');
            head.className = 'chat-session-item-head';
            var title = document.createElement('span');
            title.className = 'chat-session-item-title';
            title.textContent = sess.title || '新对话';
            var moreBtn = document.createElement('button');
            moreBtn.type = 'button';
            moreBtn.className = 'chat-session-more';
            moreBtn.textContent = '⋯';
            moreBtn.title = '更多操作';
            moreBtn.setAttribute('aria-label', '更多操作');
            moreBtn.setAttribute('aria-expanded', _openSessionMenuId === sess.id ? 'true' : 'false');
            moreBtn.addEventListener('click', function (e) {
                e.stopPropagation();
                _openSessionMenuId = _openSessionMenuId === sess.id ? null : sess.id;
                renderSessionList();
            });
            head.appendChild(title);
            head.appendChild(moreBtn);
            var meta = document.createElement('span');
            meta.className = 'chat-session-item-meta';
            meta.textContent = _fmtSessionTime(sess.updated_at) + ' · ' + (sess.message_count || 0) + ' 条' + (sess.pinned ? ' · 置顶' : '');
            item.appendChild(head);
            item.appendChild(meta);
            if (_openSessionMenuId === sess.id) {
                var menu = document.createElement('div');
                menu.className = 'chat-session-menu';
                menu.setAttribute('role', 'menu');
                function addAction(label, options, handler) {
                    var btn = document.createElement('button');
                    btn.type = 'button';
                    btn.setAttribute('role', 'menuitem');
                    btn.textContent = label;
                    if (options && options.className) btn.className = options.className;
                    btn.addEventListener('click', function (e) {
                        e.stopPropagation();
                        handler(btn);
                    });
                    menu.appendChild(btn);
                    return btn;
                }
                addAction('重命名', null, function () {
                    _openSessionMenuId = null;
                    if (menu.parentNode) menu.parentNode.removeChild(menu);
                    _beginSessionRename(sess, title);
                });
                addAction(sess.pinned ? '取消置顶' : '置顶', null, async function () {
                    _openSessionMenuId = null;
                    try { await _patchSession(sess.id, { pinned: !sess.pinned }); await refreshSessions(); }
                    catch (err) { _systemNotice('置顶失败：' + String(err.message || err).slice(0, 80)); }
                });
                addAction(sess.status === 'archived' ? '恢复' : '归档', null, async function () {
                    _openSessionMenuId = null;
                    try {
                        await _patchSession(sess.id, { status: sess.status === 'archived' ? 'active' : 'archived' });
                        await refreshSessions();
                        if (sess.id === _sessionId) loadSessionDetail(sess.id);
                    } catch (err) { _systemNotice('归档失败：' + String(err.message || err).slice(0, 80)); }
                });
                var delArmed = false; var delTimer = null;
                addAction('删除', { className: 'danger' }, async function (btn) {
                    if (!delArmed) {
                        delArmed = true; btn.textContent = '再点确认删除'; btn.classList.add('armed');
                        delTimer = setTimeout(function () { delArmed = false; btn.textContent = '删除'; btn.classList.remove('armed'); }, 5000);
                        return;
                    }
                    if (delTimer) clearTimeout(delTimer);
                    _openSessionMenuId = null;
                    try {
                        await _deleteSessionReq(sess.id);
                        if (sess.id === _sessionId) newSession();
                        await refreshSessions();
                    } catch (err) { _systemNotice('删除失败：' + String(err.message || err).slice(0, 80)); }
                });
                var purgeArmed = false; var purgeTimer = null;
                addAction('彻底删除', { className: 'danger' }, async function (btn) {
                    if (!purgeArmed) {
                        purgeArmed = true; btn.textContent = '再点确认彻底删除'; btn.classList.add('armed');
                        purgeTimer = setTimeout(function () { purgeArmed = false; btn.textContent = '彻底删除'; btn.classList.remove('armed'); }, 5000);
                        return;
                    }
                    if (purgeTimer) clearTimeout(purgeTimer);
                    _openSessionMenuId = null;
                    try {
                        await _deleteSessionReq(sess.id, true);
                        if (sess.id === _sessionId) newSession();
                        await refreshSessions();
                    } catch (err) { _systemNotice('彻底删除失败：' + String(err.message || err).slice(0, 80)); }
                });
                item.appendChild(menu);
            }
            item.addEventListener('click', function (e) {
                if (e.target && e.target.closest && e.target.closest('.chat-session-more, .chat-session-menu')) return;
                if (_openSessionMenuId === sess.id) { _openSessionMenuId = null; renderSessionList(); return; }
                if (_sending) return;
                if (sess.id !== _sessionId) selectSession(sess.id);
            });
            sessionListEl.appendChild(item);
        });
    }
    function newSession() {
        _clearConfirmBars();
        _openSessionMenuId = null;
        _sessionId = '';
        try { localStorage.removeItem(SESSION_KEY); } catch (_e) { /* ignore */ }
        _activeSession = null;
        _messages = [];
        _oldestMessageId = null; _hasMoreMessages = false; _loadingOlder = false; _updateLoadOlder();
        _lastCloseout = null; _savedCandidateKeys = {}; _lastApprovalMeta = null;
        _draftMode = 'assistant'; _draftPermission = 'standard';
        if (modeSelectEl) modeSelectEl.value = 'assistant';
        if (permSelectEl) permSelectEl.value = 'standard';
        renderMessages([]);
        updateSessionTitle('新对话');
        updateContextChip(0);
        renderTodos([]);
        renderHandoff(null);
        if (overviewBodyEl) overviewBodyEl.textContent = '新对话尚未开始。发送第一句话后会创建会话。';
        if (activityListEl) activityListEl.textContent = '暂无执行记录';
        renderSessionList();
        updateEmptyState();
        focusInput();
    }
    function _updateLoadOlder() {
        if (!loadOlderEl) return;
        loadOlderEl.hidden = !(_hasMoreMessages && _sessionId);
        loadOlderEl.disabled = _loadingOlder;
        loadOlderEl.textContent = _loadingOlder ? '加载中...' : '加载更早的消息';
    }
    function _applyPagination(data) {
        _oldestMessageId = data && data.oldest_id != null ? data.oldest_id : null;
        _hasMoreMessages = !!(data && data.has_more);
        _updateLoadOlder();
    }
    async function loadSessionMessages(sid) {
        _oldestMessageId = null; _hasMoreMessages = false; _loadingOlder = false; _updateLoadOlder();
        try {
            var data = await _jsonFetch(SESSION_API + '/' + encodeURIComponent(sid) + '/messages?limit=30');
            _applyPagination(data);
            renderMessages(_mapMessages(data.messages));
            return;
        } catch (err) {
            _hasMoreMessages = false; _updateLoadOlder();
            renderMessages([]);
            _systemNotice('加载历史消息失败：' + String((err && err.message) || err).slice(0, 100));
        }
    }
    async function loadOlderMessages() {
        if (_loadingOlder || !_hasMoreMessages || _oldestMessageId == null || !_sessionId) return;
        _loadingOlder = true;
        _updateLoadOlder();
        var sid = _sessionId;
        try {
            var data = await _jsonFetch(SESSION_API + '/' + encodeURIComponent(sid) + '/messages?limit=30&before_id=' + encodeURIComponent(String(_oldestMessageId)));
            if (sid !== _sessionId) return;
            var rows = _mapMessages(data.messages);
            _applyPagination(data);
            if (rows.length) {
                var prevH = messagesEl.scrollHeight;
                var prevTop = messagesEl.scrollTop;
                renderMessages(rows.concat(_messages), { keepScroll: true });
                messagesEl.scrollTop = prevTop + (messagesEl.scrollHeight - prevH);
            }
        } catch (err) {
            _systemNotice('加载更早消息失败：' + String((err && err.message) || err).slice(0, 100));
        } finally {
            _loadingOlder = false;
            _updateLoadOlder();
        }
    }
    async function selectSession(id) {
        if (!id || _sending) return;
        _clearConfirmBars();
        _openSessionMenuId = null;
        _sessionId = id;
        persistSession(id);
        _lastCloseout = null; _savedCandidateKeys = {}; _lastApprovalMeta = null;
        var sess = _sessions.filter(function (s) { return s.id === id; })[0] || null;
        _activeSession = sess;
        if (sess) updateSessionTitle(sess.title || '新对话');
        renderSessionList();
        await loadSessionMessages(id);
        await loadSessionDetail(id);
    }
    function renderTodos(todos) {
        if (!todoListEl) return;
        todoListEl.innerHTML = '';
        if (!Array.isArray(todos) || !todos.length) {
            todoListEl.textContent = '暂无待办';
            return;
        }
        todos.forEach(function (t) {
            var row = document.createElement('div');
            row.className = 'chat-todo-item' + (t.status === 'done' ? ' done' : '');
            var cb = document.createElement('input');
            cb.type = 'checkbox'; cb.checked = t.status === 'done';
            cb.addEventListener('change', async function () {
                if (!_sessionId) return;
                try {
                    await _jsonFetch(SESSION_API + '/' + encodeURIComponent(_sessionId) + '/todos', {
                        method: 'PATCH', headers: _sessionHeaders(true),
                        body: JSON.stringify({ id: t.id, status: cb.checked ? 'done' : 'pending' }),
                    });
                    loadSessionDetail(_sessionId);
                } catch (err) { _systemNotice('待办更新失败：' + String(err.message || err).slice(0, 80)); }
            });
            var text = document.createElement('span');
            text.textContent = t.text || '';
            row.appendChild(cb); row.appendChild(text);
            todoListEl.appendChild(row);
        });
    }
    function renderOverview(data) {
        if (!overviewBodyEl) return;
        overviewBodyEl.innerHTML = '';
        var s = (data && data.session) || {};
        var usage = (data && data.usage) || {};
        var ctx = (data && data.context) || {};
        function addLine(label, value) {
            var line = document.createElement('div');
            line.className = 'chat-side-line';
            line.textContent = label + '：' + (value == null || value === '' ? '未知' : String(value));
            overviewBodyEl.appendChild(line);
        }
        addLine('标题', s.title || '新对话');
        addLine('状态', _statusLabel(s.status));
        addLine('模式', _modeLabel(s.mode));
        addLine('权限', _permLabel(s.permission));
        addLine('消息', s.message_count != null ? s.message_count + ' 条' : '未知');
        addLine('上下文', ctx.percent != null ? Math.round(ctx.percent) + '%' : '未知');
        addLine('用量', usage.total_tokens != null ? usage.total_tokens + ' tokens' + (usage.estimated ? '（估算）' : '') : '暂无');
        addLine('缓存命中', usage.cache_tokens != null ? usage.cache_tokens + ' tokens' : '暂无');
        addLine('工具调用', usage.tool_calls != null ? usage.tool_calls : 0);
        addLine('待确认', data && data.pending_approval ? (data.pending_approval.summary || data.pending_approval.tool) : '无');
        if (s.summary) {
            var title = document.createElement('div');
            title.className = 'chat-side-title'; title.textContent = '会话摘要';
            overviewBodyEl.appendChild(title);
            var body = document.createElement('div');
            body.className = 'chat-side-line'; body.textContent = s.summary;
            overviewBodyEl.appendChild(body);
        }
        var events = Array.isArray(data && data.events) ? data.events.slice(0, 10) : [];
        if (events.length) {
            var et = document.createElement('div');
            et.className = 'chat-side-title'; et.textContent = '近期事件';
            overviewBodyEl.appendChild(et);
            events.forEach(function (ev) {
                var line = document.createElement('div');
                line.className = 'chat-side-line';
                line.textContent = _eventLabel(ev);
                overviewBodyEl.appendChild(line);
            });
        }
    }
    async function loadActivity(id) {
        if (!activityListEl) return;
        activityListEl.innerHTML = '';
        try {
            var data = await _jsonFetch(SESSION_API + '/' + encodeURIComponent(id) + '/runs?limit=10');
            var runs = Array.isArray(data.runs) ? data.runs : [];
            if (!runs.length) { activityListEl.textContent = '暂无执行记录'; return; }
            var kindZh = { reasoning: '思考', tool_call: '动作', tool_result: '结果', approval: '审批', response: '回复', error: '错误', plan: '计划' };
            runs.forEach(function (run) {
                var head = document.createElement('div');
                head.className = 'chat-activity-item';
                var b = document.createElement('b');
                b.textContent = '执行 · ' + _fmtSessionTime(run.created_at) + ' · ' + (run.status || '');
                head.appendChild(b);
                activityListEl.appendChild(head);
                (run.steps || []).slice(-20).forEach(function (st) {
                    var line = document.createElement('div');
                    line.className = 'chat-side-line';
                    var tool = st.tool ? (' ' + st.tool) : '';
                    var txt = (kindZh[st.kind] || st.kind || '步骤') + tool;
                    if (st.result_text) txt += ' · ' + String(st.result_text).slice(0, 80);
                    line.textContent = txt;
                    activityListEl.appendChild(line);
                });
            });
        } catch (_e) {
            activityListEl.textContent = '活动记录暂不可用';
        }
    }
    function _syncSessionControls(sess) {
        var mode = (sess && sess.mode) || 'assistant';
        var perm = (sess && sess.permission) || 'standard';
        if (modeSelectEl) modeSelectEl.value = mode;
        if (permSelectEl) permSelectEl.value = perm;
    }
    async function _onSessionSettingChange() {
        var mode = modeSelectEl ? modeSelectEl.value : 'assistant';
        var perm = permSelectEl ? permSelectEl.value : 'standard';
        if (!_sessionId) {
            try {
                var created = await _jsonFetch(SESSION_API, {
                    method: 'POST', headers: _sessionHeaders(true),
                    body: JSON.stringify({ mode: mode, permission: perm }),
                });
                if (created && created.session) {
                    _draftMode = 'assistant'; _draftPermission = 'standard';
                    _activeSession = created.session;
                    updateSessionTitle(created.session.title || '新对话');
                    persistSession(created.session.id);
                    _syncSessionControls(created.session);
                    await refreshSessions();
                }
            } catch (err) {
                _systemNotice('创建会话失败：' + String((err && err.message) || err).slice(0, 100));
            }
            return;
        }
        try {
            var data = await _patchSession(_sessionId, { mode: mode, permission: perm });
            if (data && data.session) {
                _activeSession = data.session;
                _syncSessionControls(data.session);
                renderOverview(data);
            }
            await refreshSessions();
        } catch (err) {
            _systemNotice('更新会话设置失败：' + String((err && err.message) || err).slice(0, 100));
            if (_activeSession) _syncSessionControls(_activeSession);
        }
    }
    function _handoffPayload() {
        if (_lastCloseout && _lastCloseout.session_id === _sessionId) return _lastCloseout;
        return {
            session_id: _sessionId,
            summary: (_activeSession && _activeSession.summary) || '',
            memory_candidates: [],
        };
    }
    function renderHandoff(data) {
        var d = data || {};
        var summary = String(d.summary || '');
        if (handoffSummaryEl) handoffSummaryEl.textContent = summary || '生成交接摘要后显示。';
        if (!candidatesEl) return;
        candidatesEl.innerHTML = '';
        var list = Array.isArray(d.memory_candidates) ? d.memory_candidates : [];
        if (!list.length) { candidatesEl.textContent = '暂无记忆候选'; return; }
        list.forEach(function (c, idx) {
            var row = document.createElement('div');
            row.className = 'chat-candidate';
            var text = document.createElement('div');
            text.className = 'chat-side-line';
            text.textContent = c.text || '';
            var btn = document.createElement('button');
            btn.type = 'button';
            var key = (c.text || '') + '|' + (c.source_message_id != null ? c.source_message_id : idx);
            var saved = !!_savedCandidateKeys[key];
            btn.textContent = saved ? '已保存' : '保存为记忆';
            btn.disabled = saved;
            btn.addEventListener('click', function () { saveMemoryCandidate(c, key, btn); });
            row.appendChild(text);
            row.appendChild(btn);
            candidatesEl.appendChild(row);
        });
    }
    async function saveMemoryCandidate(c, key, btn) {
        var content = String((c && c.text) || '').trim();
        if (!content) return;
        btn.disabled = true; btn.textContent = '保存中...';
        try {
            await _jsonFetch('/api/pet/memory/add', {
                method: 'POST', headers: postHeaders(),
                body: JSON.stringify({
                    scope: (c && c.scope) || 'user',
                    content: content,
                    title: content.slice(0, 40),
                    kind: 'note',
                }),
            });
            _savedCandidateKeys[key] = true;
            btn.textContent = '已保存';
            _systemNotice('已保存到记忆库。');
        } catch (err) {
            btn.disabled = false; btn.textContent = '保存为记忆';
            _systemNotice('保存失败：' + String((err && err.message) || err).slice(0, 100));
        }
    }
    function _handoffMarkdown(d) {
        return (ChatSessionKit.handoffMarkdown || function () { return ''; })(d, {
            title: (_activeSession && _activeSession.title) || '对话',
            sessionId: _sessionId,
        });
    }
    function handoffCopy() {
        var d = _handoffPayload();
        var text = String(d.summary || '');
        if (!text) { _systemNotice('暂无交接摘要，请先点击「交接摘要」生成。'); return; }
        if (navigator.clipboard && navigator.clipboard.writeText) {
            navigator.clipboard.writeText(text).then(function () { _systemNotice('交接摘要已复制。'); })
                .catch(function () { _downloadText('handoff_' + (_sessionId || 'session') + '.txt', text); });
        } else {
            _downloadText('handoff_' + (_sessionId || 'session') + '.txt', text);
        }
    }
    function handoffExportMd() {
        var d = _handoffPayload();
        _downloadText('handoff_' + (_sessionId || 'session') + '.md', _handoffMarkdown(d), 'text/markdown;charset=utf-8');
    }
    function handoffExportJson() {
        var d = _handoffPayload();
        _downloadText('handoff_' + (_sessionId || 'session') + '.json', JSON.stringify(d, null, 2), 'application/json;charset=utf-8');
    }
    async function loadSessionDetail(id) {
        if (!id) return;
        try {
            var data = await _jsonFetch(SESSION_API + '/' + encodeURIComponent(id));
            _activeSession = data.session || null;
            if (data.session) {
                updateSessionTitle(data.session.title || '新对话');
                _syncSessionControls(data.session);
                if (!_lastCloseout || _lastCloseout.session_id !== id) {
                    renderHandoff({ session_id: id, summary: data.session.summary || '', memory_candidates: [] });
                }
            }
            if (data.context && data.context.percent != null) updateContextChip(data.context.percent);
            renderTodos(data.todos || []);
            renderOverview(data);
            if (_sideTab === 'activity') loadActivity(id);
        } catch (_e) { /* keep previous */ }
    }
    function _setSideTab(tab) {
        _sideTab = tab;
        sideTabEls.forEach(function (el) { el.classList.toggle('active', el.dataset.tab === tab); });
        sidePaneEls.forEach(function (el) { el.classList.toggle('active', el.dataset.pane === tab); });
        if (tab === 'activity' && _sessionId) loadActivity(_sessionId);
        else if ((tab === 'plan' || tab === 'overview') && _sessionId) loadSessionDetail(_sessionId);
    }
    function toggleWorkbench(force) {
        if (!chatCardEl) return;
        var open = typeof force === 'boolean' ? force : !chatCardEl.classList.contains('workbench');
        chatCardEl.classList.toggle('workbench', open);
        if (workbenchToggleEl) workbenchToggleEl.setAttribute('aria-expanded', open ? 'true' : 'false');
        applyPaneState();
        if (open) {
            refreshSessions();
            if (_sessionId) loadSessionDetail(_sessionId);
        } else {
            _openSessionMenuId = null;
        }
    }
    async function _sessionAction(path, body, okLine) {
        if (!_sessionId) { _systemNotice('请先发送一条消息或选择历史对话。'); return; }
        try {
            var data = await _jsonFetch(SESSION_API + '/' + encodeURIComponent(_sessionId) + path, {
                method: 'POST', headers: _sessionHeaders(true), body: JSON.stringify(body || {}),
            });
            _systemNotice(typeof okLine === 'function' ? okLine(data) : okLine);
            await loadSessionDetail(_sessionId);
            await refreshSessions();
        } catch (err) {
            _systemNotice('操作失败：' + String(err.message || err).slice(0, 100));
        }
    }
    function compactCurrent() {
        _sessionAction('/compact', {}, '已整理较早对话，完整历史仍保留。');
    }
    async function _runCloseout(body, okText) {
        if (!_sessionId) { _systemNotice('请先发送一条消息或选择历史对话。'); return; }
        try {
            var data = await _jsonFetch(SESSION_API + '/' + encodeURIComponent(_sessionId) + '/close', {
                method: 'POST', headers: _sessionHeaders(true), body: JSON.stringify(body || {}),
            });
            if (data && !data.session_id) data.session_id = _sessionId;
            _lastCloseout = data;
            renderHandoff(data);
            setSideCollapsed(false);
            _setSideTab('handoff');
            _systemNotice(typeof okText === 'function' ? okText(data) : (okText || '操作完成'));
            await loadSessionDetail(_sessionId);
            await refreshSessions();
        } catch (err) {
            _systemNotice('操作失败：' + String((err && err.message) || err).slice(0, 100));
        }
    }
    function handoffCurrent() {
        _runCloseout({ handoff: true }, function (data) {
            var s = String((data && data.summary) || '').slice(0, 240);
            return '交接摘要已生成：' + (s || '（空）');
        });
    }
    function closeCurrent() {
        _runCloseout({}, '会话已收口，摘要与记忆候选已生成。');
    }

    async function ensureLoaded() {
        if (_loaded) return;
        _loaded = true;
        _updateFilterButtons();
        refreshSessions();
        if (!_sessionId) {
            updateEmptyState();
            return;
        }
        try {
            await loadSessionMessages(_sessionId);
            await loadSessionDetail(_sessionId);
        } catch (_err) {
            updateEmptyState();
        }
    }

    function persistSession(sid) {
        if (!sid) return;
        var changed = sid !== _sessionId;
        _sessionId = sid;
        try {
            localStorage.setItem(SESSION_KEY, _sessionId);
        } catch (_e) { /* ignore */ }
        if (changed) {
            refreshSessions();
            if (_draftMode !== 'assistant' || _draftPermission !== 'standard') {
                var patch = { mode: _draftMode, permission: _draftPermission };
                _draftMode = 'assistant'; _draftPermission = 'standard';
                _patchSession(sid, patch).then(function () {
                    if (_sessionId === sid) loadSessionDetail(sid);
                }).catch(function () { /* ignore */ });
            }
        }
    }

    async function streamReplyCompact(messageText, assistantBubble) {
        var watchdog = createIdleAbort(STREAM_TIMEOUT_MS, 'siqqis_compact_stream_idle_timeout');
        _activeController = watchdog.controller;
        var response = await fetch(apiUrl(CHAT_STREAM_PATH), {
            method: 'POST',
            headers: postHeaders(),
            signal: watchdog.controller.signal,
            body: JSON.stringify({
                message: messageText,
                history: buildHistory(),
                session_id: _sessionId || undefined,
            }),
        });
        try {
            if (!response.ok || !response.body) {
                var errDetail = '';
                try {
                    var errJson = await response.json();
                    errDetail = String((errJson && (errJson.reason || errJson.message || errJson.error)) || '');
                } catch (_e2) { /* ignore */ }
                throw new Error(errDetail || ('http_' + response.status));
            }

            var reader = response.body.getReader();
            var decoder = new TextDecoder('utf-8');
            var buffer = '';

            while (true) {
                var chunk = await reader.read();
                if (chunk.done) break;
                watchdog.reset();
                buffer += decoder.decode(chunk.value, { stream: true });
                var parts = buffer.split('\n\n');
                buffer = parts.pop() || '';

                parts.forEach(function (part) {
                    var line = part.trim();
                    if (!line || line.indexOf('data: ') !== 0) return;
                    try {
                        var payload = JSON.parse(line.slice(6));
                        if (payload.session_id) {
                            persistSession(payload.session_id);
                        }
                        if (payload.type === 'meta') {
                            if (payload.session_title) updateSessionTitle(payload.session_title);
                            if (payload.context_percent != null) updateContextChip(payload.context_percent);
                        }
                        if (payload.type === 'session' && payload.title) {
                            updateSessionTitle(payload.title);
                            refreshSessions();
                        }
                        if (payload.type === 'context') {
                            if (payload.event === 'compacted') {
                                _statusLine(assistantBubble, 'tools', '已整理较早对话');
                            }
                            if (payload.percent != null) updateContextChip(payload.percent);
                        }
                        if (payload.type === 'approval') {
                            _lastApprovalMeta = payload;
                            _statusLine(assistantBubble, 'approval', '等待确认：' + String(payload.summary || payload.tool || '操作') +
                                (payload.risk ? ' · 风险：' + _riskLabel(payload.risk) : '') +
                                (payload.expires_at ? ' · 有效至 ' + _fmtSessionTime(payload.expires_at) : ''));
                        }
                        if (payload.type === 'set' && typeof payload.content === 'string') {
                            /* 十七期 W9（对齐业务仓创编范式）：按 kind 分流——
                             * thinking→思考折叠块（原文等宽，不渲染 md）；response/无 kind→主回复体（md 渲染）。 */
                            if (payload.kind === 'thinking' || payload.kind === 'reasoning') {
                                /* W26：思考/深度思考块按序追加，标题带时长（深度思考→行动交替链） */
                                _appendThinkFold(assistantBubble, payload.duration_ms).textContent = payload.content;
                            } else {
                                _mdInto(_ensureReplyBody(assistantBubble), payload.content);
                            }
                            scrollToBottom();
                        }
                        if (payload.type === 'token' && payload.content) {
                            if (payload.kind === 'governance') {
                                /* W11：旧门禁 token 兼容 → 状态条族 gate（升级直传后新链路不再产生） */
                                _statusLine(assistantBubble, 'gate', payload.content);
                            } else {
                                // 十七期 W6：从 dataset.mdSrc 累积原文再 md 重渲（不再 DOM textContent 回读）
                                var _rbT = _ensureReplyBody(assistantBubble);
                                _mdInto(_rbT, (_rbT.dataset.mdSrc || '') + payload.content);
                            }
                            scrollToBottom();
                        }
                        /* W11（契约 §一/§二）：治理族与路由事件 → 状态条族（每一拍必须可见） */
                        if (payload.type === 'governance') {
                            var _ge = payload.event || '';
                            if (_ge === 'gate' || _ge === 'gate_recheck') {
                                /* W12：文案去“放行”断言（idle=待机就绪；“放行”是 execution_guard 的结论不属门禁态）；score 缺省/'?' 不显示 */
                                var _sc = (payload.score != null && payload.score !== '?') ? ' · ' + payload.score + '分' : '';
                                _statusLine(assistantBubble, 'gate', '🛡 门禁' + (_ge === 'gate_recheck' ? '复核' : '就绪') +
                                    (payload.gate ? ' · ' + payload.gate : '') + _sc);
                            } else if (_ge === 'route') {
                                _statusLine(assistantBubble, 'route', '🧭 ' + (payload.agent_self || payload.agent_name || payload.agent_id || '专工') + '在岗');
                            } else if (_ge === 'route_failed' || _ge === 'gate_blocked' || _ge === 'execution_blocked' || _ge === 'route_blocked') {
                                _statusLine(assistantBubble, 'blocked', '⛔ ' + String(payload.error || payload.display_text || '已阻断').slice(0, 80));
                            } else if (_ge === 'return') {
                                _statusLine(assistantBubble, 'return', '✅ 收口 ' + (payload.status || ''));
                            }
                            scrollToBottom();
                        }
                        if (payload.type === 'routing') {
                            _statusLine(assistantBubble, 'route', payload.display_text || ('🧭 ' + (payload.agent_self || '专工') + '在岗'));
                            scrollToBottom();
                        }
                        if (payload.type === 'tool_call') {
                            /* W27：动作行按序追加（不再同 kind 覆盖——“思考→行动”配对链） */
                            _appendActionLine(assistantBubble, payload.tool, payload.args);
                            scrollToBottom();
                        }
                        if (payload.type === 'done') {
                            if (payload.session_id) persistSession(payload.session_id);
                            if (payload.context_percent != null) updateContextChip(payload.context_percent);
                            refreshSessions();
                            if (_sessionId) loadSessionDetail(_sessionId);
                            /* W16（契约 §三）：到限 → 「▶ 继续」条（优先于确认条）；否则 needs_confirmation → 确认行动条 */
                            if (payload.needs_continue === true) {
                                _ensureContinueBar(assistantBubble.parentNode || assistantBubble);
                            } else if (payload.needs_confirmation === true && payload.phase === 'recon') {
                                var _pa = (_lastApprovalMeta && _lastApprovalMeta.approval_id === payload.approval_id) ? _lastApprovalMeta : null;
                                _ensureConfirmBar(assistantBubble.parentNode || assistantBubble, payload.approval_id, _pa && _pa.risk);
                            }
                            /* W14/15/16：燃点+产物合并单条（同 kind 去重语义下信息并存） */
                            if (payload.tool_fire === true || (Array.isArray(payload.artifacts) && payload.artifacts.length)) {
                                var _txt = payload.tool_fire === true ? ('🛠 第' + (payload.iterations || 1) + '轮 · 工具 ' + (payload.tool_calls || 0) + ' 次') : '🛠 工具链';
                                if (Array.isArray(payload.artifacts) && payload.artifacts.length) {
                                    _txt += ' · 📦 产物 ' + payload.artifacts.length + ' 项：' + String(payload.artifacts[0]).slice(0, 60);
                                }
                                _statusLine(assistantBubble, 'tools', _txt);
                            }
                        }
                        if (payload.type === 'error' && payload.message) {
                            throw new Error(payload.message);
                        }
                    } catch (err) {
                        if (err instanceof Error) throw err;
                    }
                });
            }
        } finally {
            watchdog.clear();
            if (_activeController === watchdog.controller) _activeController = null;
        }
    }

    async function sendMessage() {
        var text = inputEl.value.trim();
        if (!text || _sending) return;

        /* W11：发新消息即清旧确认行动条（行动条=一次性桥） */
        var _bars = document.querySelectorAll('.dws-confirm-bar');
        for (var _bi = 0; _bi < _bars.length; _bi++) { _bars[_bi].parentNode.removeChild(_bars[_bi]); }

        _stopping = false;
        _lastApprovalMeta = null;
        setSending(true);
        updateEmptyState();

        var userMessage = { role: 'user', content: text };
        _messages.push(userMessage);
        appendMessage('user', text);
        inputEl.value = '';

        var assistantMessage = { role: 'assistant', content: '' };
        _messages.push(assistantMessage);

        var assistantBubble = appendMessage('assistant', '', { streaming: true });
        updateEmptyState();

        try {
            await streamReplyCompact(text, assistantBubble);
        } catch (_err) {
            if (_stopping) {
                var stopMsg = '已停止当前执行，已完成步骤已保留。';
                assistantBubble.classList.remove('is-streaming');
                _mdInto(assistantBubble, stopMsg);
                assistantMessage.content = stopMsg;
            } else {
                var msg = '发送失败：' + zhChatError(_err && _err.message);
                assistantBubble.classList.remove('is-streaming');
                assistantBubble.classList.add('is-error');
                assistantBubble.textContent = msg;
                assistantMessage.content = msg;
            }
        } finally {
            _stopping = false;
            assistantBubble.classList.remove('is-streaming');
            var _rbF = assistantBubble.querySelector('.dws-reply-body');
            assistantMessage.content = (_rbF && _rbF.dataset.mdSrc != null) ? _rbF.dataset.mdSrc
                : (assistantBubble.dataset.mdSrc != null ? assistantBubble.dataset.mdSrc : assistantBubble.textContent);
            setSending(false);
            updateEmptyState();
            scrollToBottom();
            focusInput();
        }
    }

    btn.addEventListener('click', toggle);
    closeBtn.addEventListener('click', close);
    sendBtn.addEventListener('click', sendMessage);
    inputEl.addEventListener('keydown', function (e) {
        if (e.key === 'Enter' && !e.shiftKey) {
            e.preventDefault();
            sendMessage();
        }
    });

    document.addEventListener('keydown', function (e) {
        var activeTag = document.activeElement && document.activeElement.tagName;
        if (e.ctrlKey && e.shiftKey && e.key === 'C') {
            e.preventDefault();
            toggle();
        }
        if (e.key === '`' && !e.ctrlKey && !e.altKey && activeTag !== 'INPUT' && activeTag !== 'TEXTAREA') {
            e.preventDefault();
            toggle();
        }
        if (e.key === 'Escape' && _openSessionMenuId) {
            _openSessionMenuId = null;
            renderSessionList();
            return;
        }
        if (e.key === 'Escape' && panel.classList.contains('open')) {
            close();
        }
    });
    document.addEventListener('click', function (e) {
        if (!_openSessionMenuId) return;
        if (e.target && e.target.closest && e.target.closest('.chat-session-item')) return;
        _openSessionMenuId = null;
        renderSessionList();
    });

    if (toggleSessionsEl) toggleSessionsEl.addEventListener('click', function (e) { e.stopPropagation(); setSessionsCollapsed(!_sessionsCollapsed); });
    if (toggleSideEl) toggleSideEl.addEventListener('click', function (e) { e.stopPropagation(); setSideCollapsed(!_sideCollapsed); });
    if (workbenchToggleEl) workbenchToggleEl.addEventListener('click', function (e) { e.stopPropagation(); toggleWorkbench(); });
    if (newSessionEl) newSessionEl.addEventListener('click', function (e) { e.stopPropagation(); newSession(); });
    if (sessionSearchEl) sessionSearchEl.addEventListener('input', function () {
        clearTimeout(_sessionSearchTimer);
        _sessionSearchTimer = setTimeout(function () { refreshSessions(); }, 220);
    });
    if (filterActiveEl) filterActiveEl.addEventListener('click', function () { _sessionFilter = 'active'; _updateFilterButtons(); refreshSessions(); });
    if (filterArchivedEl) filterArchivedEl.addEventListener('click', function () { _sessionFilter = 'archived'; _updateFilterButtons(); refreshSessions(); });
    sideTabEls.forEach(function (el) {
        el.addEventListener('click', function () { _setSideTab(el.dataset.tab || 'plan'); });
    });
    var compactBtnEl = document.getElementById('chat-compact-btn');
    var handoffBtnEl = document.getElementById('chat-handoff-btn');
    var closeSessionBtnEl = document.getElementById('chat-close-session-btn');
    if (compactBtnEl) compactBtnEl.addEventListener('click', compactCurrent);
    if (handoffBtnEl) handoffBtnEl.addEventListener('click', handoffCurrent);
    if (closeSessionBtnEl) closeSessionBtnEl.addEventListener('click', closeCurrent);
    if (stopBtnEl) stopBtnEl.addEventListener('click', function (e) { e.stopPropagation(); stopSending(); });
    if (loadOlderEl) loadOlderEl.addEventListener('click', function (e) { e.stopPropagation(); loadOlderMessages(); });
    if (modeSelectEl) modeSelectEl.addEventListener('change', _onSessionSettingChange);
    if (permSelectEl) permSelectEl.addEventListener('change', _onSessionSettingChange);
    if (handoffCopyEl) handoffCopyEl.addEventListener('click', handoffCopy);
    if (handoffMdEl) handoffMdEl.addEventListener('click', handoffExportMd);
    if (handoffJsonEl) handoffJsonEl.addEventListener('click', handoffExportJson);

    applyPaneState();
    updateEmptyState();

    // 诊断口（只读）：把渲染器暴露给探针，用来验证 Markdown/高亮/表格真的在工作。
    // 不参与业务，不写任何状态。
    window.__dwsChatRender = function (md) {
        try {
            return _mdStructured(String(md || ''));
        } catch (err) {
            return '<pre class="md-pre">render-error: ' + String((err && err.message) || err) + '</pre>';
        }
    };
    window.__dwsChatLibs = function () {
        return {
            marked: Boolean(window.marked && typeof window.marked.parse === 'function'),
            purify: Boolean(window.DOMPurify),
            hljs: Boolean(window.hljs && typeof window.hljs.highlight === 'function'),
        };
    };
})();
