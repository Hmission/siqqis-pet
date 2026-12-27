/**
 * 桌宠对话客户端（V20 搬自 SIQQIS_CORE 具身页；W9 恢复复用并改接桌宠具身桥 /api/pet/chat/*）
 * 来源：F:\SIQQIS_CORE\siqqis_core\static\js\siqqis_chat.js（1013 行 / 零框架 IIFE / 与 king_console 同源范式）
 * 搬过来只改"宿主适配"，协议与渲染逐字保留：
 *   - apiBase 由 window._apiOrigin/API_BASE 兜底为空 → 同源。桌宠 main.js 已把 /api/* 反代到 8899
 *     （W9 改接桌宠本机具身桥 /api/pet/chat/stream 与 /api/pet/chat/history，带写闸门令牌）。
 *   - DOM 选择器沿用 #dws-chat-*；桌宠在 #chat-panel 里按同一套 id 落 DOM（见 index.html）。
 *   - 输入：桌宠自己的底部输入条驱动（写入 #dws-chat-input 再点 #dws-chat-send），
 *     客户端自带的 .dws-chat-composer 在桌宠里是隐藏的（display:none）。
 * 渲染能力（与具身页一致）：Markdown(标题/列表/代码/引用/加粗，带 marked+hljs+DOMPurify 时升级为全量
 * GFM+高亮，缺失时自动回退自研渲染器) / 思考折叠 / 工具调用与结果卡 / 门禁·在岗·收口状态条 /
 * 确认行动条 / 续跑条。
 */
/**
 * 硅炁桌宠对话控制器
 * 修改前置条件:
 * - 投影窗只允许改宿主侧模板与脚本，禁止改 8099 本体
 * - 发送链统一走桌宠本机写闸门 /api/pet/chat/stream（具身桥代理）
 * - 小窗（默认）: presentation=compact，SSE 为宿主映射（meta/set/token/done）
 * - 大窗（.dws-expanded）: presentation=rich，SSE 为 8099 think-stream 原样透传，宿主解析事件子集
 * - session_id 与 8099 控制台共用 localStorage key：king_current_session_id
 * 修改约束:
 * - 禁止再依赖跨端口 iframe 内部 DOM/CSS 来修布局
 * - 输入区必须由宿主 flex 布局吸底，且不展示模型选择行
 * - 展开/收起切换 presentation 自下一轮发送起生效（不在单轮内混协议）
 */
(function () {
    var btn = document.getElementById('dws-chat-btn');
    var panel = document.getElementById('dws-chat-panel');
    var closeBtn = document.getElementById('dws-chat-close');
    var expandBtn = document.getElementById('dws-chat-expand');
    var emptyEl = document.getElementById('dws-chat-empty');
    var messagesEl = document.getElementById('dws-chat-messages');
    var inputEl = document.getElementById('dws-chat-input');
    var sendBtn = document.getElementById('dws-chat-send');
    if (!btn || !panel || !messagesEl || !inputEl || !sendBtn) return;

    // 轻量 ReAct 工作台：会话侧栏 / 顶栏 / 右治理抽屉（DOM 缺失时自动降级为旧单会话界面）
    var chatCardEl = document.querySelector('#chat-panel .chat-card');
    var workbenchToggleEl = document.getElementById('chat-workbench-toggle');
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
    var sideTabEls = [].slice.call(document.querySelectorAll('.chat-side-tabs [data-tab]'));
    var sidePaneEls = [].slice.call(document.querySelectorAll('.chat-side-pane[data-pane]'));
    if (todoListEl && !todoListEl.children.length) todoListEl.textContent = '暂无待办';
    if (overviewBodyEl && !overviewBodyEl.textContent.trim()) overviewBodyEl.textContent = '选择或开始一段对话后显示会话概览。';
    if (activityListEl && !activityListEl.textContent.trim()) activityListEl.textContent = '暂无执行记录';

    var apiBase = (window._apiOrigin ? window._apiOrigin() : '') + (window.API_BASE || '');
    var CHAT_HISTORY_PATH = '/api/pet/chat/history';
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

    /** 与 king_console/web_ui useConsole 一致，便于 8000 浮窗与 8099 续聊同源 */
    var SESSION_KEY = 'king_current_session_id';
    var EXECUTION_HOST_KEY = 'king_execution_host';
    var CURSOR_SDK_MODEL_KEY = 'king_cursor_sdk_model';
    var DEFAULT_CURSOR_SDK_MODEL = 'gpt-5.5';
    var CURSOR_SDK_MODELS = [
        ['gpt-5.5', 'GPT 5.5'],
        ['claude-opus-4-7', 'Claude Opus 4.7'],
        ['claude-sonnet-4-6', 'Claude Sonnet 4.6'],
        ['gpt-5.4', 'GPT 5.4'],
        ['gpt-5.3-codex', 'GPT 5.3 Codex'],
        ['gemini-3.1-pro', 'Gemini 3.1 Pro'],
        ['composer-2', 'Composer 2'],
        ['default', 'Cursor Default'],
    ];
    var STREAM_TIMEOUT_MS = 45000;
    var FALLBACK_TIMEOUT_MS = 120000;
    var LEGACY_SESSION_KEY = 'dws_shadow_chat_session';
    var EXPANDED_KEY = 'dws_expanded';
    var _expanded = false; // 具身桥只透传 compact SSE；富视图展开停用
    var _loaded = false;
    var _sending = false;
    var _sessionId = localStorage.getItem(SESSION_KEY) || localStorage.getItem(LEGACY_SESSION_KEY) || '';
    if (_sessionId && !localStorage.getItem(SESSION_KEY)) {
        try {
            localStorage.setItem(SESSION_KEY, _sessionId);
        } catch (_e) { /* ignore */ }
    }
    var _messages = [];
    var _sdkHostEnabled = localStorage.getItem(EXECUTION_HOST_KEY) === 'cursor-sdk-local';
    var _sdkModel = (localStorage.getItem(CURSOR_SDK_MODEL_KEY) || DEFAULT_CURSOR_SDK_MODEL).trim() || DEFAULT_CURSOR_SDK_MODEL;
    var _sdkHostBar = null;

    function syncPanelState() {
        if (_expanded) {
            panel.classList.add('dws-expanded');
            expandBtn.textContent = '⬇️';
            expandBtn.title = '收起';
        } else {
            panel.classList.remove('dws-expanded');
            expandBtn.textContent = '⬆️';
            expandBtn.title = '展开';
        }
        syncSdkHostBar();
    }

    function syncSdkHostBar() {
        /* W11（ADR-0388 契约 §五）：SDK 本地执行开关前端隐藏——半成品不冒烟
         * （execution_host 在 think-stream 链从未被 8099 消费；后端能力保留，
         * 二期随 cursor-driver 升席接入 think-stream 确认链）。 */
        return;
    }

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
     * 对齐业务仓创编（thinking 折叠块 + pure 正文）/ 街道办 rich 思考卡；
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
    /* W11（契约 §三）：确认行动条 —— recon→exec 的桥（点✅发字面“确认”，由词表保证命中） */
    function _ensureConfirmBar(host) {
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
        bar.appendChild(ok);
        bar.appendChild(edit);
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

    function appendRichTurnShell() {
        var row = document.createElement('div');
        row.className = 'dws-chat-bubble-row role-assistant dws-rich-row';

        var label = document.createElement('div');
        label.className = 'dws-chat-role';
        label.textContent = '硅炁 · 工作台视图';

        var root = document.createElement('div');
        root.className = 'dws-rich-turn is-streaming';

        row.appendChild(label);
        row.appendChild(root);
        messagesEl.appendChild(row);
        scrollToBottom();
        return root;
    }

    function renderMessages(list) {
        messagesEl.innerHTML = '';
        _messages = Array.isArray(list) ? list.slice() : [];
        _messages.forEach(function (msg) {
            appendMessage(msg.role || 'assistant', msg.content || '');
        });
        updateEmptyState();
        scrollToBottom();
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

    function executionHostForPresentation(presentation) {
        /* W11（契约 §五）：SDK 开关隐藏后不再发送 execution_host（think-stream 不消费，发之无益）。 */
        return '';
    }

    function sdkModelForPresentation(presentation) {
        if (executionHostForPresentation(presentation) !== 'cursor-sdk-local') return '';
        return (_sdkModel || DEFAULT_CURSOR_SDK_MODEL).trim() || DEFAULT_CURSOR_SDK_MODEL;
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
    function _fmtSessionTime(iso) {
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
    async function _deleteSessionReq(id) {
        return _jsonFetch(SESSION_API + '/' + encodeURIComponent(id), {
            method: 'DELETE',
            headers: _sessionHeaders(true),
        });
    }
    function _beginSessionRename(sess, titleEl) {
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
        sessionListEl.innerHTML = '';
        if (sessionEmptyEl) sessionEmptyEl.hidden = _sessions.length > 0;
        _sessions.forEach(function (sess) {
            var item = document.createElement('div');
            item.className = 'chat-session-item' + (sess.id === _sessionId ? ' active' : '');
            item.dataset.sessionId = sess.id;
            var title = document.createElement('span');
            title.className = 'chat-session-item-title';
            title.textContent = sess.title || '新对话';
            var meta = document.createElement('span');
            meta.className = 'chat-session-item-meta';
            meta.textContent = _fmtSessionTime(sess.updated_at) + ' · ' + (sess.message_count || 0) + ' 条' + (sess.pinned ? ' · 置顶' : '');
            var actions = document.createElement('div');
            actions.className = 'chat-session-item-actions';
            var renameBtn = document.createElement('button');
            renameBtn.type = 'button'; renameBtn.textContent = '重命名';
            renameBtn.addEventListener('click', function (e) { e.stopPropagation(); _beginSessionRename(sess, title); });
            var pinBtn = document.createElement('button');
            pinBtn.type = 'button'; pinBtn.textContent = sess.pinned ? '取消置顶' : '置顶';
            pinBtn.addEventListener('click', async function (e) {
                e.stopPropagation();
                try { await _patchSession(sess.id, { pinned: !sess.pinned }); await refreshSessions(); }
                catch (err) { _systemNotice('置顶失败：' + String(err.message || err).slice(0, 80)); }
            });
            var archBtn = document.createElement('button');
            archBtn.type = 'button'; archBtn.textContent = sess.status === 'archived' ? '恢复' : '归档';
            archBtn.addEventListener('click', async function (e) {
                e.stopPropagation();
                try {
                    await _patchSession(sess.id, { status: sess.status === 'archived' ? 'active' : 'archived' });
                    await refreshSessions();
                    if (sess.id === _sessionId) loadSessionDetail(sess.id);
                } catch (err) { _systemNotice('归档失败：' + String(err.message || err).slice(0, 80)); }
            });
            var delBtn = document.createElement('button');
            delBtn.type = 'button'; delBtn.textContent = '删除';
            var armed = false; var armTimer = null;
            delBtn.addEventListener('click', async function (e) {
                e.stopPropagation();
                if (!armed) {
                    armed = true; delBtn.textContent = '再点确认删除';
                    armTimer = setTimeout(function () { armed = false; delBtn.textContent = '删除'; }, 5000);
                    return;
                }
                if (armTimer) clearTimeout(armTimer);
                try {
                    await _deleteSessionReq(sess.id);
                    if (sess.id === _sessionId) newSession();
                    await refreshSessions();
                } catch (err) { _systemNotice('删除失败：' + String(err.message || err).slice(0, 80)); }
            });
            actions.appendChild(renameBtn); actions.appendChild(pinBtn); actions.appendChild(archBtn); actions.appendChild(delBtn);
            item.appendChild(title); item.appendChild(meta); item.appendChild(actions);
            item.addEventListener('click', function () {
                if (_sending) return;
                if (sess.id !== _sessionId) selectSession(sess.id);
            });
            sessionListEl.appendChild(item);
        });
    }
    function newSession() {
        _clearConfirmBars();
        _sessionId = '';
        try { localStorage.removeItem(SESSION_KEY); } catch (_e) { /* ignore */ }
        _activeSession = null;
        _messages = [];
        renderMessages([]);
        updateSessionTitle('新对话');
        updateContextChip(0);
        renderTodos([]);
        if (overviewBodyEl) overviewBodyEl.textContent = '新对话尚未开始。发送第一句话后会创建会话。';
        if (activityListEl) activityListEl.textContent = '暂无执行记录';
        renderSessionList();
        updateEmptyState();
        focusInput();
    }
    async function loadSessionMessages(sid) {
        try {
            var data = await _jsonFetch(SESSION_API + '/' + encodeURIComponent(sid) + '/messages?limit=100');
            var rows = Array.isArray(data.messages) ? data.messages : [];
            renderMessages(rows.map(function (msg) {
                return { role: msg.role || 'assistant', content: msg.content || '' };
            }));
            return;
        } catch (_e) { /* fallback legacy history */ }
        try {
            var res = await fetch(apiUrl(CHAT_HISTORY_PATH) + '?session_id=' + encodeURIComponent(sid), { cache: 'no-store' });
            var data2 = await res.json();
            if (data2 && data2.ok && Array.isArray(data2.messages)) {
                renderMessages(data2.messages.map(function (msg) {
                    return { role: msg.role || 'assistant', content: msg.content || '' };
                }));
                return;
            }
        } catch (_e2) { /* ignore */ }
        renderMessages([]);
    }
    async function selectSession(id) {
        if (!id || _sending) return;
        _clearConfirmBars();
        _sessionId = id;
        persistSession(id);
        var sess = _sessions.filter(function (s) { return s.id === id; })[0] || null;
        _activeSession = sess;
        if (sess) updateSessionTitle(sess.title || '新对话');
        renderSessionList();
        await loadSessionMessages(id);
        await loadSessionDetail(id);
    }
    function _modeLabel(v) {
        return ({ assistant: '日常助手', governance: '治理专员', readonly: '只读顾问', patrol: '巡检分析' })[v] || v || '日常助手';
    }
    function _permLabel(v) {
        return ({ readonly: '只读', standard: '标准', autonomous: '自主' })[v] || v || '标准';
    }
    function _statusLabel(v) {
        return v === 'archived' ? '已归档' : '进行中';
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
    async function loadSessionDetail(id) {
        if (!id) return;
        try {
            var data = await _jsonFetch(SESSION_API + '/' + encodeURIComponent(id));
            _activeSession = data.session || null;
            if (data.session) updateSessionTitle(data.session.title || '新对话');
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
        if (open) {
            refreshSessions();
            if (_sessionId) loadSessionDetail(_sessionId);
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
    function handoffCurrent() {
        _sessionAction('/close', { handoff: true }, function (data) {
            var s = String((data && data.summary) || '').slice(0, 240);
            return '交接摘要已生成：' + (s || '（空）');
        });
    }
    function closeCurrent() {
        _sessionAction('/close', {}, '会话已收口，摘要与记忆候选已生成。');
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
        if (changed) refreshSessions();
    }

    function _cardBody(root, cardClass, titleText, forceNew) {
        var el = forceNew ? null : root.querySelector('.' + cardClass);
        if (el) return el.querySelector('.dws-rich-card-body');
        el = document.createElement('div');
        el.className = 'dws-rich-card ' + cardClass;
        var h = document.createElement('div');
        h.className = 'dws-rich-section-title';
        h.textContent = titleText;
        var b = document.createElement('div');
        b.className = 'dws-rich-card-body';
        el.appendChild(h);
        el.appendChild(b);
        root.appendChild(el);
        return b;
    }

    function summarizeGovernanceEvent(ev) {
        var name = ev.event || 'governance';
        if (name === 'gate') {
            return (ev.gate || 'unknown') + ' · 治理分 ' + (ev.score != null ? ev.score : '?');
        }
        if (name === 'gate_recheck') {
            return '复检 ' + (ev.gate || 'unknown');
        }
        if (name === 'route') {
            return '→ ' +
                (ev.agent_name || ev.agent_id || '') +
                (ev.agent_self ? '（' + ev.agent_self + '）' : '') +
                (ev.trace_id ? ' · trace ' + ev.trace_id : '');
        }
        if (name === 'route_failed' || name === 'route_blocked' || name === 'gate_blocked') {
            return (ev.error || ev.message || '链路被门禁阻断');
        }
        if (name === 'checkpoint') return '检查点 ' + (ev.status || 'created');
        if (name === 'return') return '回归 ' + (ev.status || '');
        if (name === 'verify') return '验证 ' + (ev.ok ? '通过' : '未通过');
        return JSON.stringify(ev);
    }

    function ensureRichReply(root) {
        var wrap = root.querySelector('.dws-rich-reply');
        var body;
        if (!wrap) {
            wrap = document.createElement('div');
            wrap.className = 'dws-rich-reply';
            var h = document.createElement('div');
            h.className = 'dws-rich-section-title';
            h.textContent = '回复';
            body = document.createElement('div');
            body.className = 'dws-rich-reply-body';
            wrap.appendChild(h);
            wrap.appendChild(body);
            root.appendChild(wrap);
        } else {
            body = wrap.querySelector('.dws-rich-reply-body');
        }
        return body;
    }

    function ensureRichTools(root) {
        var wrap = root.querySelector('.dws-rich-tools');
        if (wrap) return wrap.querySelector('ul');
        wrap = document.createElement('div');
        wrap.className = 'dws-rich-tools';
        var h = document.createElement('div');
        h.className = 'dws-rich-section-title';
        h.textContent = '工具调用';
        wrap.appendChild(h);
        var ul = document.createElement('ul');
        wrap.appendChild(ul);
        root.appendChild(wrap);
        return ul;
    }

    /**
     * 解析 8099 think-stream 单条 data 行（与 useConsole consumeThinkStream 事件子集对齐）
     */
    function applyKingEvent(ev, root, assistantMessage) {
        if (ev && typeof ev.session_id === 'string' && ev.session_id) {
            persistSession(ev.session_id);
        }
        var t = ev.type;
        if (t === 'governance') {
            var eventName = ev.event || 'governance';
            var cardClass = eventName.indexOf('gate') === 0 ? 'dws-rich-gate' :
                (eventName.indexOf('route') === 0 ? 'dws-rich-route' : 'dws-rich-governance');
            var title = eventName.indexOf('gate') === 0 ? '门禁' :
                (eventName.indexOf('route') === 0 ? '路由' : '治理');
            _cardBody(root, cardClass, title).textContent = summarizeGovernanceEvent(ev);
        } else if (t === 'routing') {
            _cardBody(root, 'dws-rich-route', '路由').textContent =
                '阶段 ' +
                (ev.phase || 'recon') +
                ' · ' +
                (ev.agent_name || ev.agent_id || '') +
                (ev.task_type ? ' · ' + ev.task_type : '');
        } else if (t === 'thinking') {
            /* W26：reasoning 新卡按序（标题带时长）；普通思考沿用单卡刷新 */
            var _hdr = '思考';
            if (ev.kind === 'reasoning') {
                _hdr = '深度思考' + ((ev.duration_ms > 0) ? ' · ' + Math.round(ev.duration_ms / 1000) + 's' : '');
                _cardBody(root, 'dws-rich-thinking', _hdr, true).textContent = ev.message || '';
            } else {
                _cardBody(root, 'dws-rich-thinking', _hdr).textContent = ev.message || '思考中...';
            }
        } else if (t === 'tool_call') {
            /* W27：动作卡按序追加（与深度思考卡交替成链——“思考→行动”配对视） */
            var _a2 = ev.args && typeof ev.args === 'object' ? JSON.stringify(ev.args) : String(ev.args || '');
            _cardBody(root, 'dws-rich-thinking', '动作 · ' + (ev.tool || 'tool'), true).textContent = (_a2 && _a2 !== '{}') ? _a2.slice(0, 120) : '已执行';
        } else if (t === 'tool_result') {
            _cardBody(root, 'dws-rich-tool-result', '工具结果').textContent =
                (ev.ok === false ? '✗ ' : '✓ ') + String(ev.result || ev.error || (ev.tool ? (ev.tool + ' 完成') : '工具返回')).slice(0, 160);
        } else if (t === 'response') {
            var body = ensureRichReply(root);
            _mdInto(body, ev.content || '');   // 十七期 W6：rich 回复体 md 渲染
            assistantMessage.content = ev.content || '';
        } else if (t === 'routing') {
            _statusLine(root, 'route', ev.display_text || ('🧭 ' + (ev.agent_self || '专工') + '在岗'));   // W11：在岗宣告
        } else if (t === 'error') {
            var rb = ensureRichReply(root);
            var em = ev.error || ev.message || '未知';
            rb.textContent = '错误：' + em;
            throw new Error(em || 'stream_error');
        } else if (t === 'done') {
            if (ev.session_id) persistSession(ev.session_id);
            /* W14/15/16：燃点+产物合并单条（同 kind 去重语义下信息并存） */
            if (ev.tool_fire === true || (Array.isArray(ev.artifacts) && ev.artifacts.length)) {
                var _txt = ev.tool_fire === true ? ('🛠 第' + (ev.iterations || 1) + '轮 · 工具 ' + (ev.tool_calls || 0) + ' 次') : '🛠 工具链';
                if (Array.isArray(ev.artifacts) && ev.artifacts.length) {
                    _txt += ' · 📦 产物 ' + ev.artifacts.length + ' 项：' + String(ev.artifacts[0]).slice(0, 60);
                }
                _statusLine(root, 'tools', _txt);
            }
            /* W16（契约 §三）：到限 → 「▶ 继续」条（优先于确认条） */
            if (ev.needs_continue === true) {
                _ensureContinueBar(root.parentNode || root);
            } else if (ev.needs_confirmation === true && ev.phase === 'recon') {
                _ensureConfirmBar(root.parentNode || root);
            }
            var resp = ev.response;
            if (resp) {
                /* W13：门禁阻断的 done.response 与门禁卡重复——已有阻断卡时不叠加“执行出错”回执 */
                var _dup = /^(执行出错|⛔ 本轮已被门禁阻断)/.test(String(resp)) &&
                    root.querySelector('.dws-rich-gate, .dws-status-line[data-kind="blocked"]');
                if (!_dup) {
                    var b = ensureRichReply(root);
                    if (!b.dataset.mdSrc) {                 // 十七期 W6：md 化（原 textContent 检测同义）
                        _mdInto(b, typeof resp === 'string' ? resp : '');
                        assistantMessage.content = b.dataset.mdSrc;
                    }
                }
            }
        }
    }

    async function streamReplyCompact(messageText, assistantBubble) {
        var executionHost = executionHostForPresentation('compact');
        var sdkModel = sdkModelForPresentation('compact');
        var watchdog = createIdleAbort(STREAM_TIMEOUT_MS, 'siqqis_compact_stream_idle_timeout');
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
                            _statusLine(assistantBubble, 'approval', '等待确认：' + String(payload.summary || payload.tool || '操作'));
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
                                _ensureConfirmBar(assistantBubble.parentNode || assistantBubble);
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
        }
    }

    async function streamReplyRich(messageText, richRoot, assistantMessage) {
        var executionHost = executionHostForPresentation('rich');
        var sdkModel = sdkModelForPresentation('rich');
        var watchdog = createIdleAbort(STREAM_TIMEOUT_MS, 'siqqis_rich_stream_idle_timeout');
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
                throw new Error('stream_failed');
            }

            var reader = response.body.getReader();
            var decoder = new TextDecoder('utf-8');
            var buf = '';
            var evtCount = 0;

            while (true) {
                var chunk = await reader.read();
                if (chunk.done) break;
                watchdog.reset();
                buf += decoder.decode(chunk.value, { stream: true });
                var blocks = buf.split('\n\n');
                buf = blocks.pop() || '';

                for (var bi = 0; bi < blocks.length; bi++) {
                    var block = blocks[bi];
                    var line = null;
                    var lines = block.split('\n');
                    for (var li = 0; li < lines.length; li++) {
                        if (lines[li].indexOf('data: ') === 0) {
                            line = lines[li].slice(6).trim();
                            break;
                        }
                    }
                    if (line == null) continue;
                    if (line === '[DONE]') {
                        scrollToBottom();
                        return;
                    }
                    try {
                        var ev = JSON.parse(line);
                    } catch (_parseErr) {
                        continue;
                    }
                    evtCount++;
                    try {
                        applyKingEvent(ev, richRoot, assistantMessage);
                    } catch (err) {
                        if (err instanceof Error) throw err;
                    }
                    scrollToBottom();
                }
            }
            if (evtCount === 0) {
                throw new Error('empty_stream');
            }
        } finally {
            watchdog.clear();
        }
    }


    async function sendMessage() {
        var text = inputEl.value.trim();
        if (!text || _sending) return;

        /* W11：发新消息即清旧确认行动条（行动条=一次性桥） */
        var _bars = document.querySelectorAll('.dws-confirm-bar');
        for (var _bi = 0; _bi < _bars.length; _bi++) { _bars[_bi].parentNode.removeChild(_bars[_bi]); }

        setSending(true);
        updateEmptyState();

        var userMessage = { role: 'user', content: text };
        _messages.push(userMessage);
        appendMessage('user', text);
        inputEl.value = '';

        var assistantMessage = { role: 'assistant', content: '' };
        _messages.push(assistantMessage);

        var useRich = _expanded;
        var assistantBubble = null;
        var richRoot = null;

        if (useRich) {
            richRoot = appendRichTurnShell();
        } else {
            assistantBubble = appendMessage('assistant', '', { streaming: true });
        }
        updateEmptyState();

        try {
            if (useRich) {
                await streamReplyRich(text, richRoot, assistantMessage);
            } else {
                await streamReplyCompact(text, assistantBubble);
            }
        } catch (_err) {
            var msg = '发送失败：' + zhChatError(_err && _err.message);
            if (useRich) {
                var b2 = ensureRichReply(richRoot);
                b2.classList.add('is-error');
                b2.textContent = msg;
                assistantMessage.content = msg;
            } else {
                if (assistantBubble) {
                    assistantBubble.classList.remove('is-streaming');
                    assistantBubble.classList.add('is-error');
                    assistantBubble.textContent = msg;
                }
                assistantMessage.content = msg;
            }
        } finally {
            if (assistantBubble) assistantBubble.classList.remove('is-streaming');
            if (richRoot) richRoot.classList.remove('is-streaming');
            if (!useRich && assistantBubble) {
                // 十七期 W6/W9：md 原文优先（reply body → bubble 兜底），不回读渲染后纯文本
                var _rbF = assistantBubble.querySelector('.dws-reply-body');
                assistantMessage.content = (_rbF && _rbF.dataset.mdSrc != null) ? _rbF.dataset.mdSrc
                    : (assistantBubble.dataset.mdSrc != null ? assistantBubble.dataset.mdSrc : assistantBubble.textContent);
            } else if (useRich && !assistantMessage.content && richRoot) {
                var rb = richRoot.querySelector('.dws-rich-reply-body');
                if (rb) assistantMessage.content = rb.dataset.mdSrc != null
                    ? rb.dataset.mdSrc : (rb.textContent || '');
            }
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
        if (e.key === 'Escape' && panel.classList.contains('open')) {
            close();
        }
    });

    expandBtn.addEventListener('click', function () {
        /* 具身桥只透传 compact SSE：展开富视图停用，保持单一对话形态 */
        _expanded = false;
        syncPanelState();
    });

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

    syncPanelState();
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
