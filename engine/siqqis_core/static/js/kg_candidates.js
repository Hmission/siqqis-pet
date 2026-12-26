/**
 * kg_candidates.js — 候选审批标签页 (ADR-0201 P5 提取)
 *
 * 从 settings_kg_page.js 提取的独立模块。
 * 通过 window._kgShared 访问共享状态（getter/setter 代理）。
 * 依赖: kg_shared_state.js（之前加载）、全局 esc/escAttr。
 */
(function(window) {
    'use strict';

    var S = window._kgShared;

    // ── 模块私有状态 ──
    var _kgCandState = { nodes: [], selected: new Set() };

    // ── 数据加载 ──

    function loadKgCandidates() {
        var signal = S._kgAbortInflight();
        var url = S.apiBase + '/api/creative/kg-candidates';
        var params = new URLSearchParams(location.search);
        var batchId = params.get('batch');
        if (batchId) url += '?batch_id=' + encodeURIComponent(batchId);

        fetch(url, { credentials: 'same-origin', signal: signal })
            .then(function (r) { return r.ok ? r.json() : Promise.reject('HTTP ' + r.status); })
            .then(function (data) {
                if (!data.success) { renderEmptyCand(); return; }
                _kgCandState.nodes = data.nodes || [];
                _kgCandState.selected = new Set();
                renderKgCandTable(data);
            })
            .catch(function (err) {
                if (err && err.name === 'AbortError') return;
                var tb = document.getElementById('kg-candidates-tbody');
                if (tb) tb.innerHTML = '<tr><td colspan="8" class="kg-candidates-empty">load failed</td></tr>';
            });
    }

    // ── 渲染 ──

    function renderKgCandTable(data) {
        var tbody = document.getElementById('kg-candidates-tbody');
        var info = document.getElementById('kg-candidates-batch-info');
        if (!tbody) return;
        var nodes = data.nodes || [];
        if (!nodes.length) {
            tbody.innerHTML = '<tr><td colspan="8" class="kg-candidates-empty">no candidates</td></tr>';
            if (info) info.textContent = '0 candidates';
            updateCandBtns();
            return;
        }
        var batchStr = '';
        if (data.batches && data.batches.length) {
            batchStr = data.batches.map(function (b) {
                return b.source + ' (' + b.nodes + ' nodes)';
            }).join(' | ');
        }
        if (info) info.textContent = nodes.length + ' candidates' + (batchStr ? ' | ' + batchStr : '');

        var html = '';
        for (var i = 0; i < nodes.length; i++) {
            var n = nodes[i];
            var stateClass = n.activation_state === 'confirmed' ? 'cand-confirmed'
                : n.activation_state === 'rejected' ? 'cand-rejected' : 'cand-pending';
            var stateLabel = n.activation_state === 'confirmed' ? 'confirmed'
                : n.activation_state === 'rejected' ? 'rejected' : 'pending';
            html += '<tr data-node-id="' + escAttr(n.node_id) + '">'
                + '<td>';
            if (n.activation_state === 'machine_suggested') {
                html += '<input type="checkbox" class="kg-cand-select" value="' + escAttr(n.node_id) + '">';
            }
            html += '</td>'
                + '<td><span class="kg-cand-type-tag type-' + escAttr(n.node_type) + '">' + esc(n.node_type) + '</span></td>'
                + '<td>' + esc(n.canonical_name || '') + '</td>'
                + '<td>' + esc(n.source || '') + '</td>'
                + '<td>' + ((n.confidence * 100).toFixed(0) || '--') + '%</td>'
                + '<td><span class="cand-state-badge ' + stateClass + '">' + stateLabel + '</span></td>'
                + '<td>' + (n.created_at || '').slice(0, 19).replace('T', ' ') + '</td>'
                + '<td>';
            if (n.activation_state === 'machine_suggested') {
                html += '<button class="s-btn s-btn-sm" onclick="window._candSingleAction(\'' + escAttr(n.node_id) + "',confirm'" + ')">confirm</button>'
                    + '<button class="s-btn s-btn-sm s-btn-ghost" style="margin-left:4px;" onclick="window._candSingleAction(\'' + escAttr(n.node_id) + "',reject'" + ')">reject</button>';
            }
            html += '</td></tr>';
        }
        tbody.innerHTML = html;

        var selectAll = document.getElementById('kg-candidates-select-all');
        if (selectAll) {
            selectAll.onchange = function () {
                var checked = selectAll.checked;
                document.querySelectorAll('.kg-cand-select').forEach(function (cb) { cb.checked = checked; });
                updateCandSel();
            };
        }
        document.querySelectorAll('.kg-cand-select').forEach(function (cb) {
            cb.addEventListener('change', updateCandSel);
        });
        updateCandBtns();
    }

    // ── 选择/按钮状态 ──

    function updateCandSel() {
        _kgCandState.selected = new Set();
        document.querySelectorAll('.kg-cand-select:checked').forEach(function (cb) {
            _kgCandState.selected.add(cb.value);
        });
        updateCandBtns();
    }

    function updateCandBtns() {
        var count = _kgCandState.selected.size;
        var cb = document.getElementById('kg-candidates-confirm-btn');
        var rb = document.getElementById('kg-candidates-reject-btn');
        if (cb) { cb.disabled = count === 0; cb.textContent = count > 0 ? 'batch confirm (' + count + ')' : 'batch confirm'; }
        if (rb) { rb.disabled = count === 0; rb.textContent = count > 0 ? 'batch reject (' + count + ')' : 'batch reject'; }
    }

    function renderEmptyCand() {
        var tb = document.getElementById('kg-candidates-tbody');
        if (tb) tb.innerHTML = '<tr><td colspan="8" class="kg-candidates-empty">no data</td></tr>';
    }

    // ── 单条操作（全局回调，供 onclick 调用） ──

    window._candSingleAction = function (nodeId, action) {
        showCandDialog([nodeId], action);
    };

    // ── 确认弹窗 ──

    function showCandDialog(nodeIds, action) {
        var dialog = document.getElementById('kg-candidates-dialog');
        var titleEl = document.getElementById('kg-candidates-dialog-title');
        var bodyEl = document.getElementById('kg-candidates-dialog-body');
        var confirmBtn = document.getElementById('kg-candidates-dialog-confirm');
        if (!dialog) return;
        var al = action === 'confirm' ? 'confirm' : 'reject';
        titleEl.textContent = 'batch ' + al + ' (' + nodeIds.length + ')';
        bodyEl.innerHTML = '<p>' + al + ' ' + nodeIds.length + ' nodes?</p>';
        confirmBtn.style.background = action === 'reject' ? '#dc2626' : '#6366f1';
        confirmBtn.textContent = al;
        confirmBtn.onclick = function () { execCandAction(nodeIds, action); };
        dialog.style.display = 'flex';
    }

    function execCandAction(nodeIds, action) {
        fetch(S.apiBase + '/api/creative/kg-candidates/approve', {
            method: 'POST',
            credentials: 'same-origin',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ node_ids: nodeIds, action: action }),
        })
        .then(function (r) { return r.json(); })
        .then(function (data) {
            document.getElementById('kg-candidates-dialog').style.display = 'none';
            if (data.success) { loadKgCandidates(); }
            else { alert('error: ' + (data.error || 'unknown')); }
        })
        .catch(function (err) {
            document.getElementById('kg-candidates-dialog').style.display = 'none';
            alert('network error: ' + (err.message || err));
        });
    }

    // ── 标签页绑定 ──

    function bindCandidatesTab() {
        var confirmBtn = document.getElementById('kg-candidates-confirm-btn');
        var rejectBtn = document.getElementById('kg-candidates-reject-btn');
        var refreshBtn = document.getElementById('kg-candidates-refresh-btn');
        var cancelBtn = document.getElementById('kg-candidates-dialog-cancel');

        if (confirmBtn) confirmBtn.addEventListener('click', function () {
            var ids = Array.from(_kgCandState.selected);
            if (ids.length) showCandDialog(ids, 'confirm');
        });
        if (rejectBtn) rejectBtn.addEventListener('click', function () {
            var ids = Array.from(_kgCandState.selected);
            if (ids.length) showCandDialog(ids, 'reject');
        });
        if (refreshBtn) refreshBtn.addEventListener('click', loadKgCandidates);
        if (cancelBtn) cancelBtn.addEventListener('click', function () {
            document.getElementById('kg-candidates-dialog').style.display = 'none';
        });

        var params = new URLSearchParams(location.search);
        if (params.get('tab') === 'candidates') {
            showCandTab();
        }
    }

    function showCandTab() {
        var mainPanel = document.querySelector('.kg-first-screen');
        var candidatesPanel = document.getElementById('kg-candidates-panel');
        if (mainPanel) mainPanel.style.display = 'none';
        if (candidatesPanel) {
            candidatesPanel.style.display = 'block';
            loadKgCandidates();
        }
    }

    // ── 初始化（DOMContentLoaded 后由主文件或直接调用） ──
    bindCandidatesTab();

    // ── 暴露公共 API ──
    window.KgCandidates = {
        loadKgCandidates: loadKgCandidates,
        bindCandidatesTab: bindCandidatesTab,
        showCandTab: showCandTab
    };

})(window);
