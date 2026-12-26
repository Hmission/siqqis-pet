/**
 * 硅炁 · 演化谱系待决策（消费 /api/siqqis/evolution/pending）
 * 与 king_console EvolutionApprovalPanel 同源 API，便于大王在 8000 盯盘时直接审批。
 */
(function () {
    var root = document.getElementById('dws-evolution-pending');
    if (!root) return;

    var apiBase = (window._apiOrigin ? window._apiOrigin() : '') + (window.API_BASE || '');
    var REFRESH_MS = 60000;
    var signalStats = null;
    var timer = null;
    var loading = false;
    var loopData = null;
    var lastData = null;
    var batchBusy = false;
    var batchSelectedIds = [];

    var STAGE_LABELS = {
        perceive: '感知', evaluate: '评估', suggest: '建议',
        approve: '审批', execute: '执行', verify: '验证',
        accumulate: '积累', score: '评分', writeback: '写回'
    };
    function stageStatusIcon(status) {
        if (status === 'active' || status === 'healthy') return '🟢';
        if (status === 'weak' || status === 'partial') return '🟡';
        if (status === 'empty' || status === 'broken') return '🔴';
        return '⚪';
    }

    function priorityClass(p) {
        var x = String(p || 'medium').toLowerCase();
        if (x === 'high' || x === 'critical') return 'dws-obs-pill dws-obs-pill--alert';
        if (x === 'low') return 'dws-obs-pill dws-obs-pill--muted';
        return 'dws-obs-pill dws-obs-pill--watch';
    }

    function decisionLevelPill(s) {
        var dl = (s.decision_level || 'king').toLowerCase();
        var label = s.decision_label || (dl === 'king' ? '需大王决策' : dl === 'system' ? '系统可自决' : '仅知会');
        if (dl === 'king') return '<span class="dws-obs-pill dws-obs-pill--alert">' + escapeHtml(label) + '</span>';
        if (dl === 'system') return '<span class="dws-obs-pill dws-obs-pill--muted">' + escapeHtml(label) + '</span>';
        return '<span class="dws-obs-pill dws-obs-pill--ok">' + escapeHtml(label) + '</span>';
    }

    function lineFromItem(s) {
        var snap = s.metrics_snapshot || {};
        if (s.human_summary) return s.human_summary;
        if (snap.recommendation) return String(snap.recommendation);
        if (snap.trace_digest) {
            var ov = snap.overall != null ? snap.overall : '—';
            var files = snap.changed_files;
            var n = Array.isArray(files) ? files.length : 0;
            return 'Spot-check：' + ov + '，涉及 ' + n + ' 个文件';
        }
        try {
            return JSON.stringify(snap).slice(0, 160);
        } catch (e) {
            return '—';
        }
    }

    function renderLoopStatus() {
        if (!loopData || !loopData.stages) return '';
        var stages = loopData.stages;
        var health = loopData.loop_health || {};
        var pct = health.completeness_pct != null ? health.completeness_pct : 0;
        var html = '<div style="padding:6px 0 8px 0;border-bottom:1px solid rgba(255,255,255,0.06);margin-bottom:8px;">' +
            '<div style="font-size:var(--fs-primary);font-weight:600;color:#c4b5fd;margin-bottom:6px;">演化闭环 (' + pct + '% 闭合)</div>' +
            '<div style="display:flex;flex-wrap:wrap;gap:3px 8px;">';
        var keys = Object.keys(stages);
        for (var i = 0; i < keys.length; i++) {
            var sid = keys[i];
            var stage = stages[sid];
            var label = STAGE_LABELS[sid] || sid;
            var icon = stageStatusIcon(stage.status);
            html += '<span style="font-size:var(--fs-label);white-space:nowrap;" title="' + escapeHtml(stage.detail || stage.status) + '">' +
                icon + ' ' + escapeHtml(label) + '</span>';
        }
        html += '</div>';
        html += '<div class="dws-fs-label dws-tx-muted" style="margin-top:4px;">' +
            (health.active_count || 0) + ' 活跃 · ' +
            (health.weak_count || 0) + ' 弱 · ' +
            (health.empty_count || 0) + ' 空</div></div>';
        return html;
    }

    function render(data, actionMsg) {
        var pending = (data && data.pending) || [];
        var count = (data && data.pending_count != null) ? data.pending_count : pending.length;

        lastData = { pending: pending, pending_count: count };

        var head =
            '<div class="dws-evo-head">' +
            '<span class="dws-evo-title">演化待决策 <span style="color:#94a3b8;font-weight:400;">(' + count + ')</span>' +
            (signalStats && signalStats.candidate_count != null
                ? ' <span style="color:#64748b;font-size:var(--fs-label);">信号候选 <span style="color:#c4b5fd;">(' + signalStats.candidate_count + ')</span></span>'
                : '') +
            '</span>' +
            '<div style="display:flex;align-items:center;gap:4px;">' +
            '<button type="button" class="dws-evo-refresh" id="dws-evo-batch-btn"' + (count === 0 ? ' disabled' : '') + ' data-bound="batch">批量管理</button>' +
            '<button type="button" class="dws-evo-refresh" id="dws-evo-refresh-btn">' + (loading ? '…' : '刷新') + '</button>' +
            '</div>' +
            '</div>';

        var bodyInner = renderLoopStatus();
        if (pending.length === 0) {
            bodyInner = '<p class="dws-evo-empty">暂无待决策项（谱系 pending 为空）</p>';
        } else {
            for (var i = 0; i < pending.length; i++) {
                var s = pending[i];
                var id = escapeHtml(s.suggestion_id || '');
                var snap = s.metrics_snapshot || {};
                var pri = (snap.priority != null ? snap.priority : 'medium');
                var line = escapeHtml(lineFromItem(s));
                var src = escapeHtml(s.source || 'manual');
                var created = escapeHtml((s.created_at || '').slice(0, 16));
                bodyInner +=
                    '<div class="dws-evo-card" data-sid="' + id + '">' +
                    '<div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">' +
                    decisionLevelPill(s) +
                    '<span class="' + priorityClass(pri) + '">' + escapeHtml(String(pri)) + '</span>' +
                    '<span class="dws-fs-label dws-tx-muted">' + id.slice(0, 8) + '…</span>' +
                    '</div>' +
                    '<div class="dws-evo-body">' + line + '</div>' +
                    '<div class="dws-evo-meta"><span>来源: ' + src + '</span><span>' + created + '</span></div>' +
                    '<div class="dws-evo-actions">' +
                    '<button type="button" class="dws-evo-accept" data-act="accept" data-id="' + id + '">接受</button>' +
                    '<button type="button" class="dws-evo-reject" data-act="reject" data-id="' + id + '">拒绝</button>' +
                    '</div></div>';
            }
        }
        if (actionMsg) {
            bodyInner += '<div class="dws-evo-msg">' + escapeHtml(actionMsg) + '</div>';
        }

        root.innerHTML = '<div class="dws-evo-inner">' + head + bodyInner + '</div>';

        var btn = document.getElementById('dws-evo-refresh-btn');
        if (btn) btn.addEventListener('click', function () { fetchPending(''); });

        var batchBtn = document.getElementById('dws-evo-batch-btn');
        if (batchBtn && batchBtn.getAttribute('data-bound') === 'batch') {
            batchBtn.setAttribute('data-bound', 'bound');
            batchBtn.addEventListener('click', openBatchModal);
        }

        var buttons = root.querySelectorAll('.dws-evo-actions button[data-id]');
        for (var j = 0; j < buttons.length; j++) {
            buttons[j].setAttribute('data-bound', 'action');
            buttons[j].addEventListener('click', onActionClick);
        }
    }

    function onActionClick(ev) {
        var t = ev.currentTarget;
        var act = t.getAttribute('data-act');
        var id = t.getAttribute('data-id');
        if (!id || !act) return;
        t.disabled = true;
        var path = act === 'accept' ? 'accept' : 'reject';
        fetch(apiBase + '/api/siqqis/evolution/' + path + '/' + encodeURIComponent(id), { method: 'POST' })
            .then(function (r) { return r.json(); })
            .then(function (data) {
                if (data && data.ok) {
                    fetchPending((act === 'accept' ? '已接受 ' : '已拒绝 ') + id.slice(0, 8));
                } else {
                    fetchPending('操作失败: ' + (data && data.error ? data.error : '未知'));
                }
            })
            .catch(function (e) {
                fetchPending('请求失败: ' + (e && e.message ? e.message : String(e)));
            });
    }

    function fetchLoopStatus() {
        fetch(apiBase + '/api/siqqis/evolution/loop-status')
            .then(function (r) { return r.ok ? r.json() : null; })
            .then(function (d) { if (d) loopData = d; })
            .catch(function () {});
    }

    function fetchSignalStats() {
        fetch(apiBase + '/api/monitor/knowledge-governance/signals/stats')
            .then(function (r) { return r.ok ? r.json() : null; })
            .then(function (d) { if (d && d.ok) signalStats = d; })
            .catch(function () {});
    }

    function fetchPending(actionMsg) {
        loading = true;
        fetchLoopStatus();
        fetchSignalStats();
        fetch(apiBase + '/api/siqqis/evolution/pending')
            .then(function (r) {
                if (!r.ok) throw new Error('HTTP ' + r.status);
                return r.json();
            })
            .then(function (data) {
                loading = false;
                render(data, actionMsg || '');
            })
            .catch(function (e) {
                loading = false;
                root.innerHTML =
                    '<div class="dws-evo-inner"><div class="dws-evo-head"><span class="dws-evo-title">演化待决策</span></div>' +
                    '<p class="dws-evo-empty">加载失败: ' + escapeHtml(e.message || String(e)) + '</p></div>';
            });
    }

    function schedule() {
        if (timer) clearInterval(timer);
        timer = setInterval(function () { fetchPending(''); }, REFRESH_MS);
    }

    // ──────────────────────────────
    // 批量管理
    // ──────────────────────────────
    function openBatchModal() {
        var pending = (lastData && lastData.pending) || [];
        if (pending.length === 0) return;
        batchSelectedIds = [];

        // 暂停定时刷新
        if (timer) { clearInterval(timer); timer = null; }

        // 构建弹窗HTML
        var rows = '';
        for (var i = 0; i < pending.length; i++) {
            var s = pending[i];
            var id = escapeHtml(s.suggestion_id || '');
            var snap = s.metrics_snapshot || {};
            var pri = (snap.priority != null ? snap.priority : 'medium');
            var line = escapeHtml(lineFromItem(s));
            var src = escapeHtml(s.source || 'manual');
            rows +=
                '<tr class="dws-evo-batch-row">' +
                '<td><input type="checkbox" class="dws-evo-batch-cb" data-id="' + id + '"></td>' +
                '<td class="dws-tx-muted" style="font-size:11px;">' + id.slice(0, 12) + '</td>' +
                '<td style="max-width:260px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;" title="' + escapeHtml(lineFromItem(s)) + '">' + line + '</td>' +
                '<td>' + priorityClass(pri) + '</td>' +
                '<td>' + decisionLevelPill(s) + '</td>' +
                '<td class="dws-tx-muted" style="font-size:11px;">' + src + '</td>' +
                '</tr>';
        }

        var html =
            '<div class="dws-evo-batch-backdrop" id="dws-evo-batch-backdrop"></div>' +
            '<div class="dws-evo-batch-modal" style="position:relative;">' +
            '<div class="dws-evo-batch-header">' +
            '<span class="dws-evo-batch-title">演化待决策 · 批量管理</span>' +
            '<button type="button" class="dws-evo-batch-close" id="dws-evo-batch-close">&times;</button>' +
            '</div>' +
            '<div class="dws-evo-batch-body">' +
            '<div class="dws-evo-batch-summary" id="dws-evo-batch-summary">共 ' + pending.length + ' 项待决策 · 已选 <b id="dws-evo-batch-sel-count">0</b> 项</div>' +
            '<div class="dws-evo-batch-table-wrap">' +
            '<table class="dws-evo-batch-table">' +
            '<thead><tr>' +
            '<th><input type="checkbox" id="dws-evo-batch-select-all" title="全选/取消全选"></th>' +
            '<th>ID</th><th>摘要</th><th>优先级</th><th>决策级别</th><th>来源</th>' +
            '</tr></thead>' +
            '<tbody>' + rows + '</tbody>' +
            '</table>' +
            '</div>' +
            '</div>' +
            '<div class="dws-evo-batch-footer">' +
            '<span class="dws-evo-batch-status" id="dws-evo-batch-status"></span>' +
            '<div style="display:flex;gap:8px;">' +
            '<button type="button" class="dws-evo-batch-accept" id="dws-evo-batch-accept-btn" disabled>批量接受</button>' +
            '<button type="button" class="dws-evo-batch-reject" id="dws-evo-batch-reject-btn" disabled>批量拒绝</button>' +
            '<button type="button" class="dws-evo-batch-cancel" id="dws-evo-batch-cancel-btn">关闭</button>' +
            '</div></div>' +
            '</div>';

        // 注入DOM——容器即fixed，与mind-full-drawer同构
        var container = document.createElement('div');
        container.id = 'dws-evo-batch-container';
        container.innerHTML = html;
        document.body.appendChild(container);

        // 事件绑定
        bindBatchEvents(pending);
    }

    function closeBatchModal() {
        var container = document.getElementById('dws-evo-batch-container');
        if (container) container.remove();
        batchSelectedIds = [];
        batchBusy = false;
        // 恢复定时刷新
        schedule();
        // 刷新一次
        fetchPending('');
    }

    function bindBatchEvents(pending) {
        var selAll = document.getElementById('dws-evo-batch-select-all');
        var acceptBtn = document.getElementById('dws-evo-batch-accept-btn');
        var rejectBtn = document.getElementById('dws-evo-batch-reject-btn');
        var closeBtn = document.getElementById('dws-evo-batch-close');
        var cancelBtn = document.getElementById('dws-evo-batch-cancel-btn');
        var overlay = document.getElementById('dws-evo-batch-backdrop');
        var selCount = document.getElementById('dws-evo-batch-sel-count');
        var statusEl = document.getElementById('dws-evo-batch-status');
        var cbs = document.querySelectorAll('.dws-evo-batch-cb');

        function updateSelection() {
            batchSelectedIds = [];
            for (var i = 0; i < cbs.length; i++) {
                if (cbs[i].checked) batchSelectedIds.push(cbs[i].getAttribute('data-id'));
            }
            var n = batchSelectedIds.length;
            if (selCount) selCount.textContent = n;
            if (acceptBtn) acceptBtn.disabled = (n === 0 || batchBusy);
            if (rejectBtn) rejectBtn.disabled = (n === 0 || batchBusy);
            if (selAll) selAll.checked = (n > 0 && n === cbs.length);
        }

        if (selAll) {
            selAll.addEventListener('click', function () {
                var checked = selAll.checked;
                for (var i = 0; i < cbs.length; i++) { cbs[i].checked = checked; }
                updateSelection();
            });
        }

        for (var i = 0; i < cbs.length; i++) {
            cbs[i].addEventListener('change', updateSelection);
        }

    function showBatchConfirm(msg, onOk) {
        // 移除可能残留的旧确认弹窗
        var old = document.getElementById('dws-evo-batch-confirm-overlay');
        if (old) old.remove();
        var overlay = document.createElement('div');
        overlay.id = 'dws-evo-batch-confirm-overlay';
        overlay.className = 'dws-evo-batch-confirm-overlay';
        overlay.innerHTML =
            '<div class="dws-evo-batch-confirm-backdrop"></div>' +
            '<div class="dws-evo-batch-confirm-card">' +
            '<div class="dws-evo-batch-confirm-icon">⚠️</div>' +
            '<div class="dws-evo-batch-confirm-msg">' + msg + '</div>' +
            '<div class="dws-evo-batch-confirm-btns">' +
            '<button class="dws-evo-batch-confirm-cancel" id="dws-evo-batch-confirm-cancel">取消</button>' +
            '<button class="dws-evo-batch-confirm-ok" id="dws-evo-batch-confirm-ok">确定</button>' +
            '</div></div>';
        document.body.appendChild(overlay);

        function cleanup() { overlay.remove(); document.removeEventListener('keydown', escHandler); }
        var escHandler = function (e) { if (e.key === 'Escape') cleanup(); };
        document.addEventListener('keydown', escHandler);
        document.getElementById('dws-evo-batch-confirm-cancel').addEventListener('click', cleanup);
        document.getElementById('dws-evo-batch-confirm-ok').addEventListener('click', function () { cleanup(); onOk(); });
        overlay.querySelector('.dws-evo-batch-confirm-backdrop').addEventListener('click', cleanup);
    }

    function doBatchAction(path, label) {
        if (batchBusy || batchSelectedIds.length === 0) return;
        var confirmMsg = label === '拒绝'
            ? '确定<b>拒绝</b>选中的 <b>' + batchSelectedIds.length + '</b> 项建议？\n此操作不可撤销。'
            : '确定<b>接受</b>选中的 <b>' + batchSelectedIds.length + '</b> 项建议？';
        showBatchConfirm(confirmMsg, function () {
            batchBusy = true;
            if (acceptBtn) { acceptBtn.disabled = true; acceptBtn.textContent = '处理中…'; }
            if (rejectBtn) { rejectBtn.disabled = true; rejectBtn.textContent = '处理中…'; }
            if (statusEl) statusEl.textContent = '处理中…';
            fetch(apiBase + '/api/siqqis/evolution/batch-' + path, {
                method: 'POST',
                credentials: 'include',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ ids: batchSelectedIds })
            })
            .then(function (r) { return r.json(); })
            .then(function (result) {
                var ok = result && result.ok;
                var successKey = path === 'accept' ? 'accepted' : 'rejected';
                var successCount = (result && result[successKey]) || 0;
                var failCount = (result && result.failed) || 0;
                var msg = (ok ? '完成' : '部分成功') + '：已' + label + ' ' + successCount + ' 项';
                if (failCount > 0) msg += '，' + failCount + ' 项失败';
                if (statusEl) {
                    statusEl.textContent = msg;
                    statusEl.style.color = (failCount === 0 ? '#10b981' : '#f59e0b');
                }
                setTimeout(function () { closeBatchModal(); }, 1500);
            })
            .catch(function (e) {
                if (statusEl) { statusEl.textContent = '请求失败: ' + (e && e.message ? e.message : String(e)); statusEl.style.color = '#ef4444'; }
                batchBusy = false;
                if (acceptBtn) { acceptBtn.disabled = (batchSelectedIds.length === 0); acceptBtn.textContent = '批量接受'; }
                if (rejectBtn) { rejectBtn.disabled = (batchSelectedIds.length === 0); rejectBtn.textContent = '批量拒绝'; }
            });
        });
    }

        if (acceptBtn) acceptBtn.addEventListener('click', function () { doBatchAction('accept', '接受'); });
        if (rejectBtn) rejectBtn.addEventListener('click', function () { doBatchAction('reject', '拒绝'); });

        var closeHandler = function (e) {
            if (e.target === overlay || e.target === closeBtn || e.target === cancelBtn) {
                closeBatchModal();
            }
        };
        if (overlay) overlay.addEventListener('click', closeHandler);
        if (closeBtn) closeBtn.addEventListener('click', closeHandler);
        if (cancelBtn) cancelBtn.addEventListener('click', closeHandler);

        // ESC关闭
        document.addEventListener('keydown', function escHandler(e) {
            if (e.key === 'Escape') {
                closeBatchModal();
                document.removeEventListener('keydown', escHandler);
            }
        });
    }

    window.addEventListener('dws:kernel-health-update', function () {
        fetchPending('');
    });

    fetchPending('');
    schedule();

    window.__dwsEvolutionPending = { refresh: function () { fetchPending(''); } };
})();
