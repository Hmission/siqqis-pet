/* Legacy 抽屉面板：硅炁设置页已改用 panels/index.js（浮层卡片 + chain_panels.js）。
   若其它入口仍引用本文件，loadMaturity / loadIntelligence（monitor-first）等与 chain_panels 保持同步。
   场景 G 对称契约：`loadIntelligence` 的 monQuery / 顺序 / 卡片语义须与
   `human_review/web_ui/static/js/panels/chain_panels.js` 同 PR 或紧相邻提交修改；
   SSOT `docs/sop/SIQQIS_PERFORMANCE_SOP.md` §场景 G；
   契约测 `tests/web_ui/test_siqqis_intelligence_dual_loader_contract.py`。 */
(function() {
    // apiBase 对齐 panels/core.js: _apiOrigin 提供 nginx 反代主机，跨端口统一落地
    var apiBase = (window._apiOrigin ? window._apiOrigin() : '') + (window.API_BASE || '');
    var drawer = document.getElementById('galaxy-drawer');
    var overlay = document.getElementById('galaxy-drawer-overlay');
    var titleEl = document.getElementById('drawer-title');
    var bodyEl = document.getElementById('drawer-body');
    var radarChart = null;

    function esc(s) { var d = document.createElement('div'); d.textContent = s || ''; return d.innerHTML; }
    function fmtMetaTime(ts) {
        if (!ts) return '';
        if (String(ts).indexOf('last_row_time=') === 0) return String(ts).replace('last_row_time=', '');
        return String(ts).replace('T', ' ').replace('Z', '').substring(0, 19);
    }
    /** 技能树时效行：把"哪一次扫描测出来的"摊开显示，历史成绩不得冒充刚测（W1.4） */
    function _skillTreeAgeHtml(d) {
        d = d || {};
        var f = d.freshness || {};
        var status = String(f.status || 'unknown');
        var tone = status === 'stale' ? '#f59e0b' : (status === 'fresh' ? '#4ade80' : '#94a3b8');
        var tag = status === 'stale' ? '历史成绩 · 待刷新' : (status === 'fresh' ? '近期实测' : '时效未知');
        var when = d.scan_time ? fmtMetaTime(d.scan_time) : '未知';
        var age = (f.age_days != null) ? (' · ' + f.age_days + ' 天前') : '';
        var warnN = (d.warnings || []).length;
        var tip = [f.reason || '', '政策 ' + (f.policy || '-'), '来源 ' + (d.source || '-'),
                   '装配时间 ' + (d.generated_at ? fmtMetaTime(d.generated_at) : '-'),
                   warnN ? ('警告: ' + d.warnings.join(' | ')) : ''].join(' · ');
        var pill = warnN ? ('<span class="dw-meta-pill" title="' + esc(tip) + '">警告 ' + warnN + '</span>') : '';
        var unavail = d.data_available === false
            ? ('<span class="dw-meta-pill" style="color:#f87171;" title="' + esc(d.unavailable_reason || '') + '">账本不可用</span>') : '';
        return '<div style="font-size:10px;color:' + tone + ';margin:-2px 0 8px;" title="' + esc(tip) + '">' +
            esc(tag) + ' · 采样 ' + esc(when) + esc(age) + pill + unavail + '</div>';
    }
    function renderSourceMeta(meta, title) {
        if (!meta) return '';
        var rows = [];
        if (meta.source_path) rows.push('<span class="dw-meta-pill" title="来源路径">路径 ' + esc(meta.source_path) + '</span>');
        if (meta.time_field) rows.push('<span class="dw-meta-pill" title="时间字段">字段 ' + esc(meta.time_field) + '</span>');
        if (meta.freshness_basis) rows.push('<span class="dw-meta-pill" title="新鲜度依据">依据 ' + esc(meta.freshness_basis) + '</span>');
        if (meta.logical_time) rows.push('<span class="dw-meta-pill" title="逻辑时间">逻辑 ' + esc(fmtMetaTime(meta.logical_time)) + '</span>');
        if (meta.mtime_utc) rows.push('<span class="dw-meta-pill" title="文件时间">文件 ' + esc(fmtMetaTime(meta.mtime_utc)) + '</span>');
        if (meta.latest_timestamp) rows.push('<span class="dw-meta-pill" title="最近时间">最近 ' + esc(fmtMetaTime(meta.latest_timestamp)) + '</span>');
        if (meta.fallback_chain_logs_used !== undefined) rows.push('<span class="dw-meta-pill" title="是否回退到 chain_logs">回退 ' + (meta.fallback_chain_logs_used ? '是' : '否') + '</span>');
        if (!rows.length) return '';
        return '<div class="dw-source-meta">' +
            '<div class="dw-source-meta-title">' + esc(title || '数据来源') + '</div>' +
            '<div class="dw-source-meta-row">' + rows.join('') + '</div>' +
            '</div>';
    }

    /** 与 chain_panels.js `_formatMonitorBlock` 对齐 · legacy 抽屉用 */
    function legacyIntelligenceMonitorBlock(sum, title) {
        if (!sum) return '';
        var sr = (sum.completion_rate_pct !== undefined) ? sum.completion_rate_pct : ((sum.success_rate_pct !== undefined) ? sum.success_rate_pct : 0);
        var tone = sr >= 90 ? 'green' : sr >= 70 ? 'yellow' : 'red';
        var last = (sum.last_call_ts || '—').replace('T', ' ').replace('Z', '');
        var timeoutCount = sum.client_timeout_count || 0;
        var remoteErrorCount = sum.remote_error_count || 0;
        var remoteSr = (sum.remote_success_rate_pct !== undefined) ? sum.remote_success_rate_pct : (remoteErrorCount ? sr : 100);
        var timeoutRate = (sum.local_timeout_rate_pct !== undefined) ? sum.local_timeout_rate_pct : 0;
        return '<div class="dw-stat-card ' + tone + '" style="min-height:120px;align-items:flex-start;text-align:left;">' +
            '<div class="lbl" style="width:100%;font-weight:700;">' + esc(title) + '</div>' +
            '<div class="dws-fs-label" style="margin-top:4px;">本地完成率 <b>' + esc(String(sr)) + '%</b> · 远端可用 <b>' + esc(String(remoteSr)) + '%</b></div>' +
            '<div class="dws-fs-label" style="margin-top:2px;">本窗口 ' + (sum.calls_total_window || 0) + ' 次 · 今日 ' + (sum.calls_today || 0) + ' 次 · 本地超时率 ' + esc(String(timeoutRate)) + '%</div>' +
            '<div class="dws-fs-label" style="margin-top:2px;">P95 延迟 ' + (sum.p95_latency_ms || 0) + 'ms · 平均 ' + (sum.avg_latency_ms || 0) + 'ms</div>' +
            ((timeoutCount || remoteErrorCount) ? '<div class="dws-fs-label" style="margin-top:2px;color:#94a3b8;">本地超时 ' + timeoutCount + ' · 远端/连接错误 ' + remoteErrorCount + '</div>' : '') +
            '<div class="dws-fs-label" style="margin-top:2px;color:#94a3b8;">最近 ' + esc(last) + '</div>' +
            (sum.last_error ? '<div class="dws-fs-label" style="margin-top:4px;color:#f87171;">' + esc((sum.last_error || '').slice(0, 100)) + '</div>' : '') +
            '</div>';
    }

    /** monitor-first 两阶段 HTML · 与 chain_panels `_intelligenceCardHtml` 语义对齐 */
    function legacyIntelligenceHtml(ml, tel, mon, partial) {
        ml = ml || {};
        tel = tel || {};
        mon = mon || {};
        var models = ml.models || [];
        var routing = ml.routing || {};
        var sum = mon.summary || {};
        // ADR-0376 L13：旧桶 subbrain_122b / subbrain_qwennext_80b 按已退休型号命名，双脑归位后
        // 永远为空→面板把口径错配误显示成无流量。现取角色组，标题用后端下发值。
        var sb = sum.sub_brain || {};
        var cb = sum.cerebellum || {};
        var lg122 = sum.legacy_122b || {};
        var lgNext = sum.legacy_qwennext_80b || {};
        var recent = mon.recent_calls || [];
        var dist = mon.source_distribution || [];
        var html = '';

        html += '<div style="margin-bottom:14px;padding:10px 12px;border-radius:10px;border:1px solid rgba(59,130,246,0.25);background:rgba(59,130,246,0.06);">' +
            '<div style="font-weight:700;color:#93c5fd;margin-bottom:8px;">SIQQIS_CORE 远端模型脉搏</div>' +
            '<div class="dw-stat-grid" style="margin-bottom:8px;">' +
            legacyIntelligenceMonitorBlock(sb, sb.title || '副脑') +
            legacyIntelligenceMonitorBlock(cb, cb.title || '小脑') +
            (lg122.calls_total_window > 0 ? legacyIntelligenceMonitorBlock(lg122, lg122.title || '已退休 122B') : '') +
            (lgNext.calls_total_window > 0 ? legacyIntelligenceMonitorBlock(lgNext, lgNext.title || '已退休 QwenNext 80B') : '') +
            '</div>';
        if (dist.length) {
            html += '<div class="dws-fs-label" style="margin-bottom:6px;color:#94a3b8;">来源 / 任务（窗口内两远端 · Top）</div>' +
                '<div style="font-size:11px;line-height:1.5;color:#cbd5e1;max-height:64px;overflow-y:auto;">' +
                dist.slice(0, 8).map(function(d) {
                    return esc(d.group) + ' · ' + esc(d.key) + ' <span style="color:#888;">×' + d.count + '</span>';
                }).join(' · ') +
                '</div>';
        }
        html += '<div style="margin-top:8px;display:flex;flex-wrap:wrap;gap:6px;align-items:center;">' +
            '<button type="button" class="dw-ctrl-btn" data-dws-mm-bound="1" data-mode="all">全部最近</button>' +
            '<button type="button" class="dw-ctrl-btn" data-dws-mm-bound="1" data-mode="err">仅错误</button>' +
            '<span class="dws-fs-label" style="color:#64748b;">更新 ' + esc(mon.updated_at || '') + ' · 窗口 ' + (mon.window_size || 0) + ' 条</span>' +
            '</div></div>';

        if (recent.length) {
            html += '<div style="margin-top:6px;margin-bottom:10px;"><b>最近调用</b> <span class="dws-fs-label" style="color:#888;">元数据 only · 无完整 prompt</span></div>' +
                '<div style="overflow-x:auto;max-height:220px;">' +
                '<table class="dws-fs-label" style="width:100%;border-collapse:collapse;">' +
                '<thead><tr style="text-align:left;color:#94a3b8;">' +
                '<th>时间</th><th>来源</th><th>任务</th><th>组</th><th>模型</th><th>ms</th><th>态</th></tr></thead><tbody>' +
                recent.map(function(r) {
                    var t = (r.ts || '').replace('T', ' ').replace('Z', '').slice(0, 19);
                    return '<tr style="border-top:1px solid rgba(255,255,255,0.06);">' +
                        '<td style="white-space:nowrap;">' + esc(t) + '</td>' +
                        '<td style="max-width:90px;overflow:hidden;text-overflow:ellipsis;" title="' + esc(r.source) + '">' + esc((r.source || '').split('.').pop() || r.source) + '</td>' +
                        '<td style="max-width:100px;overflow:hidden;text-overflow:ellipsis;" title="' + esc(r.task_type) + '">' + esc((r.task_type || '').slice(0, 18)) + '</td>' +
                        '<td style="max-width:72px;">' + esc((r.group || '').replace('subbrain_', '')) + '</td>' +
                        '<td style="max-width:120px;overflow:hidden;" title="' + esc(r.model) + '">' + esc((r.model || '').slice(0, 28)) + '</td>' +
                        '<td>' + esc(String(r.latency_ms || 0)) + '</td>' +
                        '<td style="color:' + (r.ok ? '#4ade80' : '#f87171') + ';" title="' + esc(r.error_label_zh || r.error_raw || '') + '">' + esc(r.ok ? '✓' : (r.error_label_zh || '×')) + '</td>' +
                        '</tr>';
                }).join('') +
                '</tbody></table></div>';
        }

        if (partial) {
            html += '<div style="margin-top:14px;padding:12px;border-radius:8px;border:1px dashed rgba(148,163,184,0.35);color:#94a3b8;font-size:12px;line-height:1.5;">' +
                '正在加载今日账本、模型路由与系统遥测（后台快照）…' +
                '</div>';
            return html;
        }

        html += '<div style="margin:14px 0 10px 0;border-top:1px solid rgba(148,163,184,0.2);padding-top:10px;">' +
            '<div style="margin-bottom:8px;font-size:12px;color:#888;">模型路由策略: <span style="color:#f97316;font-weight:600;">' + esc(routing.strategy || '规则路由') + '</span></div>' +
            '<div class="dw-stat-grid">' +
            '<div class="dw-stat-card"><div class="val">' + (ml.total_calls_today || 0) + '</div><div class="lbl">今日调用(账本)</div></div>' +
            '<div class="dw-stat-card"><div class="val">' + (ml.total_tokens_today || '0') + '</div><div class="lbl">今日Token</div></div>' +
            '<div class="dw-stat-card"><div class="val">' + (ml.avg_latency_ms || '?') + 'ms</div><div class="lbl">平均延迟</div></div>' +
            '<div class="dw-stat-card ' + (ml.error_rate > 5 ? 'red' : 'green') + '"><div class="val">' + (ml.error_rate || 0) + '%</div><div class="lbl">错误率(全局)</div></div>' +
            '</div></div>';
        html += '<div style="margin-top:4px;margin-bottom:8px;"><b>在线模型 / 配置</b></div>';
        if (models.length) {
            models.forEach(function(m) {
                var statusDot = m.status === 'online' ? 'active' : '';
                html += '<div class="dw-agent-card ' + statusDot + '">' +
                    '<span class="dw-agent-dot ' + statusDot + '"></span>' +
                    '<div style="flex:1;"><div class="dw-agent-name">' + esc(m.name || m.model_id) + '</div>' +
                    '<div class="dw-agent-desc">' + esc(m.provider || '?') + ' · ' + esc(m.role || '') + '</div></div>' +
                    '<span class="dw-agent-badge">' + esc(m.status || '?') + '</span></div>';
            });
        } else {
            html += '<div style="color:#888;font-size:12px;">暂无在线模型（本地模型待接入）</div>';
        }
        if (tel && tel.cpu !== undefined) {
            html += '<div style="margin-top:16px;margin-bottom:8px;"><b>系统遥测</b></div>';
            html += '<div class="dw-stat-grid">' +
                '<div class="dw-stat-card"><div class="val">' + tel.cpu + '%</div><div class="lbl">CPU</div></div>' +
                '<div class="dw-stat-card"><div class="val">' + tel.memory + '%</div><div class="lbl">内存</div></div>' +
                '<div class="dw-stat-card"><div class="val">' + (tel.disk || '?') + '%</div><div class="lbl">磁盘</div></div>' +
                '<div class="dw-stat-card"><div class="val">' + (tel.gpu || 'N/A') + '</div><div class="lbl">GPU</div></div>' +
                '</div>';
        }
        html += '<div class="dw-control-bar">' +
            '<button class="dw-ctrl-btn" onclick="window.__dwAction(\'model-refresh\')">刷新模型状态</button>' +
            '<button class="dw-ctrl-btn" onclick="window.__dwAction(\'cost-report\')">成本报告</button>' +
            '</div>';
        return html;
    }

    function bindLegacyIntelligenceMonitor(rootEl, reloadFn) {
        var nodes = rootEl.querySelectorAll('[data-dws-mm-bound="1"]');
        nodes.forEach(function(btn) {
            if (btn.getAttribute('data-bound-mm') === '1') return;
            btn.setAttribute('data-bound-mm', '1');
            btn.addEventListener('click', function() {
                window.__dwsModelMonitorErrOnly = (btn.getAttribute('data-mode') === 'err');
                reloadFn();
            });
        });
    }

    var API = {
        open: function(title, loadFn) {
            titleEl.textContent = title;
            bodyEl.innerHTML = '<div style="text-align:center;color:#888;padding:30px;">加载中...</div>';
            drawer.classList.add('open');
            overlay.classList.add('open');
            if (loadFn) loadFn();
        },
        close: function() {
            drawer.classList.remove('open');
            overlay.classList.remove('open');
            if (radarChart) { radarChart.destroy(); radarChart = null; }
        },

        /* ── 面板：全局态势 (T10) — 展示+系统信息+控制 ── */
        loadSituation: function() {
            Promise.all([
                fetch(apiBase + '/api/siqqis/situation').then(function(r){return r.json();}),
                fetch(apiBase + '/api/system/info').then(function(r){return r.ok ? r.json() : {};}).catch(function(){return {};})
            ]).then(function(results) {
                var d = results[0]; var sys = results[1];
                var gov = d.governance || {};
                var m711 = d['711_maturity'] || {};
                var kb = d.knowledge || {};
                var hp = d.health || {};
                bodyEl.innerHTML =
                    /* 系统信息条 */
                    '<div style="background:rgba(139,92,246,0.08);border:1px solid rgba(139,92,246,0.2);border-radius:8px;padding:10px 14px;margin-bottom:16px;font-size:11px;color:#aaa;">' +
                    '<div style="font-weight:600;color:#c084fc;margin-bottom:4px;">SIQQIS_CORE聚变演化链路内核</div>' +
                    '<div>版本: ' + esc(sys.version || '?') + ' | 环境: ' + esc(sys.environment || '?') + ' | 运行: ' + esc(sys.uptime || '?') + '</div>' +
                    '<div>Python: ' + esc(sys.python_version || '?') + ' | 存储: ' + esc(sys.storage || '?') + '</div></div>' +
                    /* 指标卡片 */
                    '<div class="dw-stat-grid">' +
                    '<div class="dw-stat-card ' + (gov.score >= 80 ? 'green' : gov.score >= 60 ? 'yellow' : 'red') + '"><div class="val">' + (gov.score || '?') + '</div><div class="lbl">治理分</div></div>' +
                    '<div class="dw-stat-card ' + (m711.avg_pct >= 70 ? 'green' : 'yellow') + '"><div class="val">' + (m711.avg_pct || '?') + '%</div><div class="lbl">711均分</div></div>' +
                    '<div class="dw-stat-card"><div class="val">' + (kb.kg_nodes || '?') + '</div><div class="lbl">知识节点</div></div>' +
                    '<div class="dw-stat-card"><div class="val">' + (kb.docs || '?') + '</div><div class="lbl">文档数</div></div>' +
                    '</div>' +
                    '<div style="margin-bottom:12px;"><b>健康告警</b></div>' +
                    (hp.alert_summary && hp.alert_summary.length ?
                        hp.alert_summary.map(function(a){return '<div style="padding:4px 0;color:#f59e0b;font-size:12px;">⚠ ' + esc(a) + '</div>';}).join('') :
                        '<div style="color:#22c55e;font-size:12px;">✅ 无告警</div>') +
                    '<div style="margin-top:16px;"><b>711评级分布</b></div>' +
                    '<div style="display:flex;gap:12px;margin-top:8px;">' +
                    Object.keys(m711.ratings || {}).map(function(k){return '<div style="text-align:center;"><div style="font-size:20px;font-weight:700;color:#c084fc;">' + (m711.ratings[k]) + '</div><div style="font-size:11px;color:#888;">' + k + '级</div></div>';}).join('') +
                    '</div>' +
                    '<div style="margin-top:16px;font-size:11px;color:#666;">上次检查: ' + esc(gov.last_check || '?') + ' | 未提交: ' + (gov.uncommitted || 0) + '文件</div>' +
                    /* 控制区 */
                    '<div class="dw-control-bar">' +
                    '<button class="dw-ctrl-btn" onclick="window.__dwAction(\'governance\')">治理检查</button>' +
                    '<button class="dw-ctrl-btn" onclick="window.__dwAction(\'reindex\')">重建索引</button>' +
                    '<button class="dw-ctrl-btn" onclick="window.__dwAction(\'retro\')">触发复盘</button>' +
                    '<button class="dw-ctrl-btn dw-ctrl-refresh" onclick="window.__dwAction(\'refresh\')">刷新</button>' +
                    '</div>';
            }).catch(function(e) {
                bodyEl.innerHTML = '<div style="color:#ef4444;">加载失败: ' + esc(e.message) + '</div>';
            });
        },

        /* ── 面板：智能体阵容 (T11) — 展示+控制 ── */
        loadAgents: function() {
            fetch(apiBase + '/api/siqqis/agents-live').then(function(r){return r.json();}).then(function(d) {
                var agents = d.agents || [];
                var html = '<div style="margin-bottom:12px;font-size:12px;color:#888;">当前路由: <span style="color:#c084fc;font-weight:600;">' + esc(d.current_agent || '无') + '</span></div>';
                agents.forEach(function(a) {
                    html += '<div class="dw-agent-card ' + (a.is_active ? 'active' : '') + '">' +
                        '<span class="dw-agent-dot ' + (a.is_active ? 'active' : '') + '"></span>' +
                        '<div style="flex:1;"><div class="dw-agent-name">' + esc(a.name) + '</div>' +
                        '<div class="dw-agent-desc">' + esc(a.description) + '</div></div>' +
                        (a.maturity ? '<span class="dw-agent-badge">' + a.maturity.rating + ' ' + a.maturity.score_pct + '%</span>' : '') +
                        '</div>';
                });
                html += '<div class="dw-control-bar">' +
                    '<button class="dw-ctrl-btn" onclick="window.__dwAction(\'agent-status\')">路由状态</button>' +
                    '<button class="dw-ctrl-btn" onclick="window.__dwAction(\'chain-log\')">链路日志</button>' +
                    '</div>';
                bodyEl.innerHTML = html;
            }).catch(function(e) {
                bodyEl.innerHTML = '<div style="color:#ef4444;">加载失败: ' + esc(e.message) + '</div>';
            });
        },

        /* ── 面板：711成熟度雷达图 (T12) ── */
        loadMaturity: function() {
            fetch(apiBase + '/api/siqqis/maturity').then(function(r){return r.json();}).then(function(d) {
                var modules = d.modules || [];
                var labels = d.dimensions_labels || [];
                var html = '<div style="margin-bottom:8px;"><b>整体均分: ' + (d.average_pct || 0) + '%</b> (' + (d.module_count || 0) + '模块)</div>';
                var canChart = typeof Chart !== 'undefined' && labels.length && modules.length;
                if (canChart) {
                    html += '<div class="dw-radar-wrap"><canvas id="maturityRadar"></canvas></div>';
                } else {
                    html += '<div class="dw-radar-fallback">暂无雷达图（Chart 未加载或无维度数据）</div>';
                }
                html += '<ul class="dw-module-list">';
                modules.forEach(function(m) {
                    var idRaw = m.module != null ? String(m.module) : '';
                    var labelCn = m.label_cn != null ? String(m.label_cn) : '';
                    var primary = esc(labelCn || idRaw || '?');
                    var showSub = idRaw && labelCn && labelCn !== idRaw;
                    var rt = String(m.rating || '?');
                    var rtClass = rt.length ? rt.charAt(0) : '?';
                    html += '<li><div class="dw-module-list-text">' +
                        '<span class="dw-module-list-title">' + primary + '</span>' +
                        (showSub ? '<span class="dw-module-list-id">' + esc(idRaw) + '</span>' : '') +
                        '</div>' +
                        '<span class="rating-badge rating-' + esc(rtClass) + '">' + esc(rt) + ' ' + m.score_pct + '%</span></li>';
                });
                html += '</ul>';
                bodyEl.innerHTML = html;

                if (canChart) {
                    var ctx = document.getElementById('maturityRadar');
                    if (ctx) {
                        var top3 = modules.slice(0, 5);
                        var datasets = top3.map(function(m, i) {
                            var dims = m.dimensions || {};
                            var colors = ['rgba(168,85,247,0.5)', 'rgba(59,130,246,0.5)', 'rgba(34,197,94,0.5)', 'rgba(245,158,11,0.5)', 'rgba(236,72,153,0.5)'];
                            var leg = m.label_cn != null ? String(m.label_cn) : String(m.module || '');
                            return {
                                label: leg,
                                data: labels.map(function(l) { return dims[l] || 0; }),
                                borderColor: colors[i % colors.length],
                                backgroundColor: colors[i % colors.length].replace('0.5', '0.1'),
                                pointRadius: 3,
                            };
                        });
                        radarChart = new Chart(ctx, {
                            type: 'radar',
                            data: { labels: labels, datasets: datasets },
                            options: {
                                responsive: true,
                                maintainAspectRatio: true,
                                aspectRatio: 1,
                                scales: { r: { min: 0, max: 100, ticks: { color: '#666', backdropColor: 'transparent' }, grid: { color: 'rgba(255,255,255,0.06)' }, pointLabels: { color: '#aaa', font: { size: 10 } } } },
                                plugins: { legend: { labels: { color: '#aaa', font: { size: 10 } } } },
                            }
                        });
                    }
                }
                bodyEl.innerHTML += '<div class="dw-control-bar">' +
                    '<button class="dw-ctrl-btn" onclick="window.__dwAction(\'governance\')">运行治理流水线</button>' +
                    '<button class="dw-ctrl-btn" onclick="window.__dwAction(\'reindex\')">重建索引</button>' +
                    '</div>';
            }).catch(function(e) {
                bodyEl.innerHTML = '<div style="color:#ef4444;">加载失败: ' + esc(e.message) + '</div>';
            });
        },

        /* ── 面板：技能树雷达图 (T14) ── */
        loadSkillTree: function() {
            fetch(apiBase + '/api/siqqis/skill-tree').then(function(r){return r.json();}).then(function(d) {
                var labels = d.labels || [];
                var scores = d.scores || [];
                var maxS = d.max_score || 4;
                var pct = d.percentage || 0;
                var details = d.details || [];

                var html = '<div style="margin-bottom:8px;">' +
                    '<b>技能树总分: ' + (d.total_score || 0) + '/' + (d.total_max || 36) + ' (' + pct + '%)</b></div>';
                html += _skillTreeAgeHtml(d);
                html += '<div class="dw-radar-wrap"><canvas id="skillTreeRadar"></canvas></div>';
                html += '<div class="dw-module-list" style="margin-top:12px;">';
                details.forEach(function(dim) {
                    var starColor = dim.score >= 4 ? '#4ade80' : dim.score >= 3 ? '#fbbf24' : '#f87171';
                    html += '<div style="margin-bottom:8px;border-bottom:1px solid rgba(255,255,255,0.06);padding-bottom:6px;">' +
                        '<div style="display:flex;justify-content:space-between;align-items:center;">' +
                        '<span style="color:' + dim.color + ';font-weight:600;">' + esc(dim.label_cn) + '</span>' +
                        '<span style="color:' + starColor + ';font-size:11px;">' + esc(dim.stars) + ' ' + dim.score + '/' + maxS + '</span></div>' +
                        '<div style="font-size:10px;color:#666;">' + esc(dim.chain) + '</div></div>';
                });
                html += '</div>';
                bodyEl.innerHTML = html;

                if (typeof Chart !== 'undefined' && labels.length) {
                    var ctx = document.getElementById('skillTreeRadar');
                    if (ctx) {
                        var colors = details.map(function(dim) { return dim.color; });
                        radarChart = new Chart(ctx, {
                            type: 'radar',
                            data: {
                                labels: labels,
                                datasets: [{
                                    label: '当前能力',
                                    data: scores,
                                    borderColor: 'rgba(168,85,247,0.8)',
                                    backgroundColor: 'rgba(168,85,247,0.15)',
                                    pointBackgroundColor: colors,
                                    pointBorderColor: colors,
                                    pointRadius: 5,
                                    borderWidth: 2,
                                }]
                            },
                            options: {
                                responsive: true,
                                scales: { r: {
                                    min: 0, max: maxS,
                                    ticks: { stepSize: 1, color: '#666', backdropColor: 'transparent' },
                                    grid: { color: 'rgba(255,255,255,0.06)' },
                                    pointLabels: { color: '#ccc', font: { size: 11, weight: '600' } },
                                }},
                                plugins: {
                                    legend: { display: false },
                                    tooltip: {
                                        callbacks: {
                                            label: function(ctx2) {
                                                var dim = details[ctx2.dataIndex];
                                                return dim ? dim.label_cn + ' ' + dim.stars + ' (' + dim.chain + ')' : '';
                                            }
                                        }
                                    }
                                },
                            }
                        });
                    }
                }
            }).catch(function(e) {
                bodyEl.innerHTML = '<div style="color:#ef4444;">加载失败: ' + esc(e.message) + '</div>';
            });
        },

        /* ── 面板：任务图谱 (T13) ── */
        loadTaskGraph: function() {
            fetch(apiBase + '/api/siqqis/task-graph').then(function(r){return r.json();}).then(function(d) {
                if (!d.ok || d.has_active === false) {
                    bodyEl.innerHTML = '<div style="text-align:center;color:#888;padding:30px;">暂无活跃任务图谱</div>';
                    return;
                }
                var counts = d.counts || {};
                var total = (counts.pending || 0) + (counts.in_progress || 0) + (counts.completed || 0) + (counts.failed || 0);
                var done = counts.completed || 0;
                var pct = total > 0 ? Math.round(done / total * 100) : 0;
                var html = '<div style="margin-bottom:12px;"><b>' + esc(d.goal || '?') + '</b></div>';
                html += '<div class="dw-progress-bar"><div class="dw-progress-fill" style="width:' + pct + '%"></div></div>';
                html += '<div style="font-size:12px;color:#888;margin-bottom:16px;">' + done + '/' + total + ' 完成 (' + pct + '%)</div>';
                html += '<div class="dw-stat-grid">' +
                    '<div class="dw-stat-card"><div class="val">' + (counts.pending || 0) + '</div><div class="lbl">待执行</div></div>' +
                    '<div class="dw-stat-card" style="border-color:rgba(168,85,247,0.3);"><div class="val" style="color:#a855f7;">' + (counts.in_progress || 0) + '</div><div class="lbl">进行中</div></div>' +
                    '<div class="dw-stat-card green"><div class="val">' + (counts.completed || 0) + '</div><div class="lbl">已完成</div></div>' +
                    '<div class="dw-stat-card red"><div class="val">' + (counts.failed || 0) + '</div><div class="lbl">失败</div></div>' +
                    '</div>';
                var inProgress = d.in_progress || [];
                if (inProgress.length) {
                    html += '<div style="margin-top:12px;"><b>进行中</b></div>';
                    inProgress.forEach(function(t) {
                        html += '<div style="padding:6px 0;font-size:12px;border-bottom:1px solid rgba(255,255,255,0.04);"><span style="color:#a855f7;">●</span> ' + esc(t.title || t.id) + ' → ' + esc(t.agent || '?') + '</div>';
                    });
                }
                bodyEl.innerHTML = html;
            }).catch(function(e) {
                bodyEl.innerHTML = '<div style="color:#ef4444;">加载失败: ' + esc(e.message) + '</div>';
            });
        },

        /* ── 面板：演化时间轴 (T14) ── */
        loadEvolution: function() {
            fetch(apiBase + '/api/siqqis/evolution-timeline').then(function(r){return r.json();}).then(function(d) {
                var events = d.events || [];
                if (!events.length) {
                    bodyEl.innerHTML = '<div style="text-align:center;color:#888;padding:30px;">暂无演化事件</div>';
                    return;
                }
                var html = '<div style="margin-bottom:12px;font-size:12px;color:#888;">' + events.length + ' 条演化事件</div>';
                events.forEach(function(ev) {
                    var iconEmoji = ev.icon === 'route' ? '🔀' : ev.icon === 'alert' ? '⚠️' : ev.icon === 'review' ? '🔍' : '📌';
                    html += '<div class="dw-timeline-item">' +
                        '<div class="dw-timeline-icon ' + (ev.icon || '') + '">' + iconEmoji + '</div>' +
                        '<div class="dw-timeline-text"><div class="title">' + esc(ev.title) + '</div>' +
                        '<div class="time">' + esc(ev.timestamp ? ev.timestamp.substring(0, 19).replace('T', ' ') : '') +
                        (ev.duration ? ' · ' + ev.duration + 's' : '') + '</div>' +
                        (ev.detail ? '<div style="font-size:11px;color:#666;margin-top:2px;">' + esc(ev.detail) + '</div>' : '') +
                        '</div></div>';
                });
                bodyEl.innerHTML = html;
            }).catch(function(e) {
                bodyEl.innerHTML = '<div style="color:#ef4444;">加载失败: ' + esc(e.message) + '</div>';
            });
        },

        /* ── 面板：会话记忆 (T15) ── */
        loadSession: function() {
            fetch(apiBase + '/api/siqqis/session-memory').then(function(r){return r.json();}).then(function(d) {
                var entries = d.entries || [];
                if (!entries.length) {
                    bodyEl.innerHTML = '<div style="text-align:center;color:#888;padding:30px;">今日暂无记录</div>';
                    return;
                }
                var html = '<div style="margin-bottom:8px;font-size:12px;color:#888;">' + d.date + ' · ' + entries.length + '条</div>';
                html += '<table class="dw-session-table"><thead><tr><th>时间</th><th>摘要</th><th>智能体</th><th>状态</th></tr></thead><tbody>';
                entries.forEach(function(e) {
                    var statusColor = e.status === '✅' ? '#22c55e' : e.status === '⚠️' ? '#f59e0b' : '#888';
                    html += '<tr><td>' + esc(e.time) + '</td><td style="max-width:180px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;" title="' + esc(e.summary) + '">' + esc(e.summary) + '</td><td>' + esc(e.agent) + '</td><td style="color:' + statusColor + ';">' + esc(e.status) + '</td></tr>';
                });
                html += '</tbody></table>';
                html += renderSourceMeta(d.meta, '会话记忆来源');
                bodyEl.innerHTML = html;
            }).catch(function(e) {
                bodyEl.innerHTML = '<div style="color:#ef4444;">加载失败: ' + esc(e.message) + '</div>';
            });
        },

        /* ── 面板：智能链 · 模型推理 (T16) · monitor-first 与 chain_panels 对齐 ── */
        loadIntelligence: function() {
            /* SYNC: tail/recent/errors_only — keep identical to chain_panels.js loadIntelligence (场景 G) */
            var monQuery = 'tail=2500&recent=20' + (window.__dwsModelMonitorErrOnly ? '&errors_only=true' : '');
            fetch(apiBase + '/api/siqqis/model-call-monitor?' + monQuery)
                .then(function(r) { return r.ok ? r.json() : null; })
                .catch(function() { return null; })
                .then(function(mon) {
                    mon = mon || {};
                    bodyEl.innerHTML = legacyIntelligenceHtml({}, {}, mon, true);
                    bindLegacyIntelligenceMonitor(bodyEl, function() { API.loadIntelligence(); });
                    return Promise.all([
                        fetch(apiBase + '/api/siqqis/model-live').then(function(r) { return r.ok ? r.json() : null; }).catch(function() { return null; }),
                        fetch(apiBase + '/api/siqqis/telemetry').then(function(r) { return r.ok ? r.json() : null; }).catch(function() { return null; })
                    ]).then(function(results) {
                        var ml = results[0] || {};
                        var tel = results[1] || {};
                        bodyEl.innerHTML = legacyIntelligenceHtml(ml, tel, mon, false);
                        bindLegacyIntelligenceMonitor(bodyEl, function() { API.loadIntelligence(); });
                    }).catch(function(e) {
                        bodyEl.innerHTML = '<div style="color:#ef4444;">账本或遥测加载失败: ' + esc(e.message) + '</div>';
                    });
                })
                .catch(function(e) {
                    bodyEl.innerHTML = '<div style="color:#ef4444;">加载失败: ' + esc(e.message) + '</div>';
                });
        }
    };

    window.__galaxyDrawer = API;

    /* ── 控制动作分发器 ── */
    window.__dwAction = function(action) {
        var btn = event && event.target;
        if (btn) { btn.disabled = true; btn.textContent = '执行中...'; }
        fetch(apiBase + '/api/siqqis/action', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({action: action})
        }).then(function(r){return r.json();}).then(function(d) {
            if (btn) { btn.disabled = false; btn.textContent = d.ok ? '完成 ✓' : '失败'; }
            if (d.message) {
                var msgDiv = document.createElement('div');
                msgDiv.style.cssText = 'padding:8px 12px;margin-top:8px;background:rgba(139,92,246,0.1);border-radius:6px;font-size:11px;color:#c084fc;';
                msgDiv.textContent = d.message;
                bodyEl.appendChild(msgDiv);
            }
            setTimeout(function(){ if (btn) btn.textContent = action === 'refresh' ? '刷新' : btn.dataset.label || '执行'; }, 2000);
        }).catch(function(e) {
            if (btn) { btn.disabled = false; btn.textContent = '失败'; }
            alert('操作失败: ' + e.message);
        });
    };

    /* ── 映射：节点类型 → 面板 (T8 wiring) ── */
    var CHAIN_PANEL_MAP = {
        'intelligence': { title: '智能链 · 模型推理',   load: 'loadIntelligence' },
        'trust':        { title: '信任链 · 智能体阵容', load: 'loadAgents' },
        'cognitive':    { title: '认知链 · 任务图谱',   load: 'loadTaskGraph' },
        'governance':   { title: '治理链 · 711成熟度',  load: 'loadMaturity' },
        'evolution':    { title: '演化链 · 演化驾驶舱', load: 'loadEvolutionDashboard' },
        'business':     { title: '业务链 · 区块监控',   load: 'loadBlockMonitor' },
        'observable':   { title: '可观测链 · 会话记忆', load: 'loadSession' },
        'dev':          { title: '开发链 · CIP完整性',  load: 'loadCIP' },
        'infra':        { title: '基础设施链 · 资源',   load: 'loadSituation' },
    };

    /* ── 覆写星系 onClick 事件 (T8+T9+T10-T15) ── */
    var origOnClick = null;
    function patchGalaxyClick() {
        var dw = window.__siqqis;
        if (!dw) { setTimeout(patchGalaxyClick, 500); return; }

        var genomeContainer = document.getElementById('genome-container');
        if (!genomeContainer) return;
        var canvas = genomeContainer.querySelector('canvas');
        if (!canvas) { setTimeout(patchGalaxyClick, 500); return; }

        canvas.addEventListener('click', function(e) {
            setTimeout(function() {
                /* 读取最后 hover 的节点类型 */
                var planets = dw.getPlanets ? dw.getPlanets() : [];
                var moons = dw.getMoons ? dw.getMoons() : [];

                /* 检查所有交互mesh的userData */
                for (var i = 0; i < planets.length; i++) {
                    var p = planets[i];
                    if (p.mesh && p.mesh.userData && p.mesh.userData._justClicked) {
                        var chain = p.chain;
                        var mapping = CHAIN_PANEL_MAP[chain];
                        if (mapping) {
                            API.open(mapping.title, API[mapping.load]);
                        }
                        p.mesh.userData._justClicked = false;
                        return;
                    }
                }
            }, 100);
        });
    }

    /* ── 注入点击标记到星系 onClick (更可靠的方式) ── */
    function patchGalaxyOnClick() {
        var genomeContainer = document.getElementById('genome-container');
        if (!genomeContainer) { setTimeout(patchGalaxyOnClick, 500); return; }
        var canvas = genomeContainer.querySelector('canvas');
        if (!canvas) { setTimeout(patchGalaxyOnClick, 500); return; }

        canvas.addEventListener('click', function() {
            /* 延迟让星系原生onClick先执行完 */
            setTimeout(function() {
                var dw = window.__siqqis;
                if (!dw) return;
                /* 通过对外暴露的接口判断 */
            }, 50);
        });
    }

    /* ── 键盘快捷键 (Esc 关闭面板) ── */
    document.addEventListener('keydown', function(e) {
        if (e.key === 'Escape') API.close();
    });

    /* ── P3: 节点详情面板 ── */
    API.loadNodeDetail = function(nodeId) {
        fetch(apiBase + '/api/siqqis/node/' + encodeURIComponent(nodeId))
            .then(function(r){return r.json();})
            .then(function(d) {
                if (d.error) { bodyEl.innerHTML = '<div style="color:#ef4444;">' + esc(d.error) + '</div>'; return; }
                var html = '';
                var healthPct = Math.round((d.health || 0) * 100);
                var healthColor = healthPct >= 80 ? '#22c55e' : healthPct >= 50 ? '#f59e0b' : '#ef4444';
                html += '<div style="display:flex;align-items:center;gap:12px;margin-bottom:16px;">' +
                    '<div style="width:48px;height:48px;border-radius:50%;border:3px solid ' + healthColor + ';display:flex;align-items:center;justify-content:center;">' +
                    '<span style="font-size:16px;font-weight:700;color:' + healthColor + ';">' + healthPct + '</span></div>' +
                    '<div><div style="font-size:11px;color:#888;">健康度</div>' +
                    '<div style="font-size:12px;color:#ccc;">' + esc(d.desc || '') + '</div>' +
                    (d.alert ? '<div style="font-size:11px;color:#ef4444;margin-top:2px;">⚠ ' + esc(d.alert) + '</div>' : '') +
                    '</div></div>';
                /* metrics */
                if (d.metrics && d.metrics.length) {
                    html += '<div style="margin-bottom:16px;"><b>指标</b></div><div class="dw-stat-grid">';
                    d.metrics.forEach(function(m) {
                        html += '<div class="dw-stat-card"><div class="val">' + esc(m.value) + '</div><div class="lbl">' + esc(m.label) + '</div>';
                        if (m.type === 'progress' && m.progress !== undefined) {
                            html += '<div class="dw-progress-bar" style="margin-top:4px;"><div class="dw-progress-fill" style="width:' + Math.round(m.progress * 100) + '%"></div></div>';
                        }
                        html += '</div>';
                    });
                    html += '</div>';
                }
                /* controls */
                if (d.controls && d.controls.length) {
                    html += '<div style="margin-bottom:12px;"><b>控制</b></div>';
                    d.controls.forEach(function(c) {
                        html += '<div style="display:flex;align-items:center;justify-content:space-between;padding:8px 0;border-bottom:1px solid rgba(255,255,255,0.04);">';
                        html += '<span style="font-size:12px;color:#ccc;">' + esc(c.label) + '</span>';
                        if (c.type === 'select') {
                            html += '<select class="dw-ctrl-select" data-node="' + esc(nodeId) + '" data-key="' + esc(c.key) + '">';
                            (c.options || []).forEach(function(opt) {
                                html += '<option value="' + esc(opt) + '"' + (opt === c.value ? ' selected' : '') + '>' + esc(opt) + '</option>';
                            });
                            html += '</select>';
                        } else if (c.type === 'toggle') {
                            html += '<label class="dw-ctrl-toggle"><input type="checkbox" data-node="' + esc(nodeId) + '" data-key="' + esc(c.key) + '"' + (c.value ? ' checked' : '') + '><span class="slider"></span></label>';
                        } else if (c.type === 'slider') {
                            html += '<input type="range" class="dw-ctrl-slider" min="' + (c.min || 0) + '" max="' + (c.max || 100) + '" value="' + (c.value || 50) + '" data-node="' + esc(nodeId) + '" data-key="' + esc(c.key) + '">';
                        }
                        html += '</div>';
                    });
                }
                /* actions */
                if (d.actions && d.actions.length) {
                    html += '<div class="dw-control-bar">';
                    d.actions.forEach(function(a) {
                        html += '<button class="dw-ctrl-btn" data-label="' + esc(a.label) + '" onclick="window.__dwNodeAction(\'' + esc(nodeId) + '\',\'' + esc(a.key) + '\',' + (a.confirm ? 'true' : 'false') + ')">' + esc(a.label) + '</button>';
                    });
                    html += '</div>';
                }
                /* audit trail */
                if (d.audit_trail && d.audit_trail.length) {
                    html += '<div style="margin-top:16px;"><b>审计轨迹</b></div>';
                    d.audit_trail.forEach(function(a) {
                        var statusIcon = a.status === 'success' ? '✓' : a.status === 'failed' ? '✗' : '●';
                        var statusColor = a.status === 'success' ? '#22c55e' : a.status === 'failed' ? '#ef4444' : '#f59e0b';
                        html += '<div style="padding:4px 0;font-size:11px;border-bottom:1px solid rgba(255,255,255,0.03);">' +
                            '<span style="color:' + statusColor + ';">' + statusIcon + '</span> ' +
                            '<span style="color:#888;">' + esc(a.time || '') + '</span> ' +
                            '<span style="color:#ccc;">' + esc(a.summary || a.agent || '') + '</span>' +
                            (a.trace_id ? ' <span style="color:#555;font-size:10px;">#' + esc(a.trace_id.substring(0, 8)) + '</span>' : '') +
                            '</div>';
                    });
                }
                html += renderSourceMeta(d.audit_trail_meta, '审计轨迹来源');
                bodyEl.innerHTML = html;
                _bindControlEvents();
            }).catch(function(e) {
                bodyEl.innerHTML = '<div style="color:#ef4444;">加载失败: ' + esc(e.message) + '</div>';
            });
    };

    /* ── P5: CIP 链路完整性面板 ── */
    API.loadCIP = function() {
        fetch(apiBase + '/api/siqqis/cip/verify').then(function(r){return r.json();}).then(function(d) {
            var intColor = d.integrity === 'healthy' ? '#22c55e' : d.integrity === 'degraded' ? '#f59e0b' : '#ef4444';
            var html = '<div style="margin-bottom:12px;font-size:12px;color:#888;">链路完整性协议</div>';

            html += '<div style="display:flex;align-items:center;gap:10px;margin-bottom:14px;">';
            html += '<span style="display:inline-block;width:10px;height:10px;border-radius:50%;background:' + intColor + ';"></span>';
            html += '<span style="font-size:14px;font-weight:600;color:' + intColor + ';">' + esc(d.integrity || '?') + '</span>';
            html += '<span style="font-size:11px;color:#888;">覆盖率 ' + (d.cip_coverage_pct || 0) + '%</span>';
            html += '</div>';

            html += '<div class="dw-stat-grid">' +
                '<div class="dw-stat-card"><div class="val" style="color:#c084fc;">' + (d.total_traces || 0) + '</div><div class="lbl">总Trace</div></div>' +
                '<div class="dw-stat-card green"><div class="val">' + (d.verified || 0) + '</div><div class="lbl">已验证</div></div>' +
                '<div class="dw-stat-card"><div class="val" style="color:#888;">' + (d.legacy || 0) + '</div><div class="lbl">遗留</div></div>' +
                '<div class="dw-stat-card' + (d.broken > 0 ? ' red' : '') + '"><div class="val">' + (d.broken || 0) + '</div><div class="lbl">异常</div></div>' +
                '</div>';

            html += '<div class="dw-stat-grid" style="margin-top:8px;">' +
                '<div class="dw-stat-card"><div class="val" style="font-size:14px;">' + (d.total_blocks || 0) + '</div><div class="lbl">总区块</div></div>' +
                '<div class="dw-stat-card"><div class="val" style="font-size:14px;">' + (d.cip_blocks || 0) + '</div><div class="lbl">CIP区块</div></div>' +
                '<div class="dw-stat-card green"><div class="val" style="font-size:14px;">' + (d.valid_hashes || 0) + '</div><div class="lbl">有效哈希</div></div>' +
                '<div class="dw-stat-card' + (d.broken_hashes > 0 ? ' red' : '') + '"><div class="val" style="font-size:14px;">' + (d.broken_hashes || 0) + '</div><div class="lbl">损坏</div></div>' +
                '</div>';

            if (d.global_prev_hash) {
                html += '<div style="margin-top:12px;font-size:10px;font-family:monospace;color:#555;">全局链头: ' + esc(d.global_prev_hash) + '...</div>';
            }
            if (d.cip_baseline && d.cip_baseline.ts) {
                html += '<div style="margin-top:6px;font-size:10px;color:#888;">Baseline: ' + esc(d.cip_baseline.ts) + '</div>';
            }

            var samples = d.sample_results || [];
            if (samples.length) {
                html += '<div style="margin-top:14px;padding-top:12px;border-top:1px solid rgba(255,255,255,0.06);">';
                html += '<b style="font-size:12px;">验证样本</b>';
                samples.forEach(function(s) {
                    var sColor = s.status === 'verified' ? '#22c55e' : s.status === 'legacy' ? '#888' : '#ef4444';
                    var sIcon = s.status === 'verified' ? '✓' : s.status === 'legacy' ? '○' : '✗';
                    html += '<div style="display:flex;align-items:center;gap:8px;padding:4px 0;font-size:11px;">' +
                        '<span style="color:' + sColor + ';">' + sIcon + '</span>' +
                        '<span style="font-family:monospace;color:#888;">#' + esc((s.trace_id || '').substring(0, 8)) + '</span>' +
                        '<span style="color:' + sColor + ';">' + esc(s.status) + '</span>' +
                        '<span style="color:#555;">' + s.blocks + '块' + (s.with_cip ? ' · ' + s.with_cip + ' CIP' : '') + '</span>' +
                        '</div>';
                });
                html += '</div>';
            }

            bodyEl.innerHTML = html;
        }).catch(function(e) {
            bodyEl.innerHTML = '<div style="color:#ef4444;">CIP验证失败: ' + esc(e.message) + '</div>';
        });
    };

    /* ── P6: 演化驾驶舱面板 ── */
    API.loadEvolutionDashboard = function() {
        Promise.all([
            fetch(apiBase + '/api/siqqis/evolution/history').then(function(r){return r.json();}),
            fetch(apiBase + '/api/siqqis/evolution/speed').then(function(r){return r.json();}),
            fetch(apiBase + '/api/siqqis/cip/status').then(function(r){return r.json();}).catch(function(){return {};})
        ]).then(function(results) {
            var hist = results[0];
            var speed = results[1];
            var cip = results[2];

            var phaseColor = (hist.trust_phase || '').indexOf('4') >= 0 ? '#22c55e' :
                             (hist.trust_phase || '').indexOf('3') >= 0 ? '#3b82f6' :
                             (hist.trust_phase || '').indexOf('2') >= 0 ? '#f59e0b' : '#ef4444';

            var html = '<div style="margin-bottom:12px;font-size:12px;color:#888;">演化驾驶舱</div>';

            html += '<div style="display:flex;align-items:center;gap:10px;margin-bottom:14px;">';
            html += '<span style="padding:4px 12px;border-radius:10px;font-size:13px;font-weight:600;background:rgba(' + (phaseColor === '#22c55e' ? '34,197,94' : phaseColor === '#3b82f6' ? '59,130,246' : phaseColor === '#f59e0b' ? '245,158,11' : '239,68,68') + ',0.15);color:' + phaseColor + ';">' + esc(hist.trust_phase || '?') + '</span>';
            html += '<span style="font-size:12px;color:#888;">总成熟度 <b style="color:#c084fc;">' + (hist.overall_score || 0) + '%</b></span>';
            html += '</div>';

            var dist = hist.maturity_distribution || {};
            var total = (dist.mature || 0) + (dist.emerging || 0) + (dist.vision || 0);
            var mPct = total > 0 ? Math.round((dist.mature || 0) / total * 100) : 0;
            var ePct = total > 0 ? Math.round((dist.emerging || 0) / total * 100) : 0;
            var vPct = 100 - mPct - ePct;

            html += '<div style="margin-bottom:8px;font-size:11px;color:#888;">成熟度分布</div>';
            html += '<div style="display:flex;height:8px;border-radius:4px;overflow:hidden;background:rgba(255,255,255,0.05);margin-bottom:4px;">';
            if (mPct > 0) html += '<div style="width:' + mPct + '%;background:#22c55e;"></div>';
            if (ePct > 0) html += '<div style="width:' + ePct + '%;background:#f59e0b;"></div>';
            if (vPct > 0) html += '<div style="width:' + vPct + '%;background:#6366f1;"></div>';
            html += '</div>';
            html += '<div style="display:flex;gap:12px;font-size:10px;color:#888;margin-bottom:14px;">';
            html += '<span style="color:#22c55e;">● 成熟 ' + (dist.mature || 0) + '</span>';
            html += '<span style="color:#f59e0b;">● 生长 ' + (dist.emerging || 0) + '</span>';
            html += '<span style="color:#6366f1;">● 愿景 ' + (dist.vision || 0) + '</span>';
            html += '</div>';

            html += '<div class="dw-stat-grid">' +
                '<div class="dw-stat-card"><div class="val" style="font-size:14px;">' + (hist.governance_score || 0) + '</div><div class="lbl">治理分</div></div>' +
                '<div class="dw-stat-card"><div class="val" style="font-size:14px;">' + (speed.global_velocity || 0) + '</div><div class="lbl">日均速度</div></div>' +
                '<div class="dw-stat-card"><div class="val" style="font-size:14px;">' + (speed.global_total || 0) + '</div><div class="lbl">总执行</div></div>' +
                '<div class="dw-stat-card"><div class="val" style="font-size:14px;">' + ((cip.cip_coverage_pct || 0) + '%') + '</div><div class="lbl">CIP覆盖</div></div>' +
                '</div>';

            var chains = hist.chain_maturity || {};
            var chainKeys = Object.keys(chains);
            if (chainKeys.length) {
                html += '<div style="margin-top:14px;padding-top:12px;border-top:1px solid rgba(255,255,255,0.06);">';
                html += '<b style="font-size:12px;">链路成熟度</b>';
                chainKeys.sort(function(a,b) { return (chains[b].score || 0) - (chains[a].score || 0); });
                chainKeys.forEach(function(k) {
                    var cm = chains[k];
                    var score = cm.score || 0;
                    var barColor = score >= 70 ? '#22c55e' : score >= 40 ? '#f59e0b' : '#ef4444';
                    html += '<div style="margin-top:6px;">';
                    html += '<div style="display:flex;justify-content:space-between;font-size:11px;margin-bottom:2px;">';
                    html += '<span style="color:#a0a0a0;">' + esc(k) + '</span>';
                    html += '<span style="color:' + barColor + ';">' + score + '%</span>';
                    html += '</div>';
                    html += '<div class="dw-progress-bar"><div class="dw-progress-fill" style="width:' + score + '%;background:' + barColor + ';"></div></div>';
                    html += '</div>';
                });
                html += '</div>';
            }

            var speedChains = speed.chains || {};
            var speedKeys = Object.keys(speedChains);
            if (speedKeys.length) {
                html += '<div style="margin-top:14px;padding-top:12px;border-top:1px solid rgba(255,255,255,0.06);">';
                html += '<b style="font-size:12px;">链路演化速度</b>';
                speedKeys.sort(function(a,b) { return (speedChains[b].velocity_per_day || 0) - (speedChains[a].velocity_per_day || 0); });
                speedKeys.forEach(function(k) {
                    var sc = speedChains[k];
                    html += '<div style="display:flex;justify-content:space-between;padding:3px 0;font-size:11px;border-bottom:1px solid rgba(255,255,255,0.03);">';
                    html += '<span style="color:#a0a0a0;">' + esc(k) + '</span>';
                    html += '<span style="color:#888;">' + (sc.velocity_per_day || 0) + '/日 · ' + (sc.success_rate || 0) + '% · ' + (sc.avg_duration_s || 0) + 's</span>';
                    html += '</div>';
                });
                html += '</div>';
            }

            var events = hist.evolution_events || [];
            if (events.length) {
                html += '<div style="margin-top:14px;padding-top:12px;border-top:1px solid rgba(255,255,255,0.06);">';
                html += '<b style="font-size:12px;">演化时间线</b> <span style="font-size:10px;color:#555;">(最近 ' + events.length + ' 条)</span>';
                var prevDate = '';
                events.forEach(function(ev) {
                    if (ev.date !== prevDate) {
                        html += '<div style="font-size:10px;color:#555;margin-top:8px;margin-bottom:2px;">' + esc(ev.date) + '</div>';
                        prevDate = ev.date;
                    }
                    var sColor = ev.status === 'OK' || ev.status === '\u2705' ? '#22c55e' : ev.status === '\u26a0\ufe0f' ? '#f59e0b' : '#888';
                    html += '<div style="display:flex;gap:8px;padding:2px 0;font-size:10px;">';
                    html += '<span style="color:#555;min-width:35px;">' + esc(ev.time || '') + '</span>';
                    html += '<span style="color:' + sColor + ';min-width:14px;">' + (ev.status === 'OK' || ev.status === '\u2705' ? '✓' : '●') + '</span>';
                    html += '<span style="color:#a0a0a0;flex:1;">' + esc(ev.action || '') + '</span>';
                    html += '<span style="color:#555;">' + esc(ev.agent || '') + '</span>';
                    html += '</div>';
                });
                html += '</div>';
            }

            html += '<div style="margin-top:14px;text-align:center;">';
            html += '<button class="dw-action-btn" onclick="window.__dwShowCIP()">查看CIP完整性</button>';
            html += '</div>';

            bodyEl.innerHTML = html;
        }).catch(function(e) {
            bodyEl.innerHTML = '<div style="color:#ef4444;">加载失败: ' + esc(e.message) + '</div>';
        });
    };

    /* ── P4: 区块监控面板 ── */
    API.loadBlockMonitor = function(filterChain) {
        Promise.all([
            fetch(apiBase + '/api/siqqis/blocks/stats').then(function(r){return r.json();}),
            fetch(apiBase + '/api/siqqis/blocks?limit=30' + (filterChain ? '&chain=' + encodeURIComponent(filterChain) : '')).then(function(r){return r.json();})
        ]).then(function(results) {
            var stats = results[0];
            var blockData = results[1];
            var blocks = blockData.blocks || [];

            var byStatus = stats.by_status || {};
            var succN = byStatus.success || 0;
            var failN = byStatus.failed || 0;
            var partN = byStatus.partial || 0;
            var otherN = stats.total_blocks - succN - failN - partN;
            var succPct = stats.total_blocks > 0 ? Math.round(succN / stats.total_blocks * 100) : 0;

            var html = '<div style="margin-bottom:12px;font-size:12px;color:#888;">业务区块治理仪表盘</div>';

            html += '<div class="dw-stat-grid">' +
                '<div class="dw-stat-card"><div class="val" style="color:#c084fc;">' + stats.total_blocks + '</div><div class="lbl">总区块</div></div>' +
                '<div class="dw-stat-card green"><div class="val">' + stats.today_blocks + '</div><div class="lbl">今日</div></div>' +
                '<div class="dw-stat-card"><div class="val" style="color:#22c55e;">' + succPct + '%</div><div class="lbl">成功率</div></div>' +
                '<div class="dw-stat-card"><div class="val" style="color:#' + (stats.avg_quality >= 0.8 ? '22c55e' : stats.avg_quality >= 0.6 ? 'f59e0b' : 'ef4444') + ';">' + stats.avg_quality + '</div><div class="lbl">质量分</div></div>' +
                '</div>';

            html += '<div class="dw-stat-grid" style="margin-top:8px;">' +
                '<div class="dw-stat-card"><div class="val" style="font-size:14px;">' + stats.avg_duration_s + 's</div><div class="lbl">平均耗时</div></div>' +
                '<div class="dw-stat-card"><div class="val" style="font-size:14px;">' + stats.avg_confidence + '</div><div class="lbl">平均置信</div></div>' +
                '<div class="dw-stat-card"><div class="val" style="font-size:14px;">' + stats.error_rate_pct + '%</div><div class="lbl">错误率</div></div>' +
                '<div class="dw-stat-card"><div class="val" style="font-size:14px;">' + (stats.cost ? stats.cost.total_tokens : 0) + '</div><div class="lbl">总Tokens</div></div>' +
                '</div>';

            html += '<div style="margin-top:14px;display:flex;gap:6px;flex-wrap:wrap;align-items:center;">';
            html += '<span style="font-size:11px;color:#888;">状态分布:</span>';
            html += '<span style="font-size:11px;padding:2px 8px;border-radius:10px;background:rgba(34,197,94,0.15);color:#22c55e;">成功 ' + succN + '</span>';
            html += '<span style="font-size:11px;padding:2px 8px;border-radius:10px;background:rgba(239,68,68,0.15);color:#ef4444;">失败 ' + failN + '</span>';
            html += '<span style="font-size:11px;padding:2px 8px;border-radius:10px;background:rgba(245,158,11,0.15);color:#f59e0b;">部分 ' + partN + '</span>';
            if (otherN > 0) html += '<span style="font-size:11px;padding:2px 8px;border-radius:10px;background:rgba(255,255,255,0.06);color:#888;">其他 ' + otherN + '</span>';
            html += '</div>';

            var topAgents = stats.top_agents || [];
            if (topAgents.length) {
                html += '<div style="margin-top:12px;font-size:11px;color:#888;">活跃智能体</div>';
                html += '<div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:4px;">';
                topAgents.forEach(function(a) {
                    html += '<span style="font-size:11px;padding:2px 8px;border-radius:10px;background:rgba(139,92,246,0.12);color:#c084fc;">' + esc(a.agent) + ' ×' + a.count + '</span>';
                });
                html += '</div>';
            }

            html += '<div style="margin-top:16px;padding-top:12px;border-top:1px solid rgba(255,255,255,0.06);">';
            html += '<div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;">';
            html += '<b style="font-size:13px;">区块流水</b>';
            html += '<span style="font-size:11px;color:#888;">' + blockData.total + ' 条</span>';
            html += '</div>';

            if (!blocks.length) {
                html += '<div style="text-align:center;color:#888;padding:20px;">暂无区块记录</div>';
            } else {
                blocks.forEach(function(b) {
                    var statusIcon = b.status === 'success' ? '✓' : b.status === 'failed' ? '✗' : '●';
                    var statusColor = b.status === 'success' ? '#22c55e' : b.status === 'failed' ? '#ef4444' : '#f59e0b';
                    var bgAlpha = b.status === 'success' ? '34,197,94' : b.status === 'failed' ? '239,68,68' : '245,158,11';
                    html += '<div class="dw-block-row" data-trace="' + esc(b.trace_id) + '" style="display:flex;align-items:flex-start;gap:8px;padding:8px;margin-bottom:4px;border-radius:6px;cursor:pointer;transition:background 0.15s;" onmouseenter="this.style.background=\'rgba(139,92,246,0.08)\'" onmouseleave="this.style.background=\'transparent\'">' +
                        '<div style="width:22px;height:22px;border-radius:50%;display:flex;align-items:center;justify-content:center;font-size:11px;flex-shrink:0;background:rgba(' + bgAlpha + ',0.15);color:' + statusColor + ';">' + statusIcon + '</div>' +
                        '<div style="flex:1;min-width:0;">' +
                        '<div style="font-size:12px;font-weight:500;color:#e0e0e0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">' + esc(b.agent || '?') + (b.phase ? ' · ' + esc(b.phase) : '') + '</div>' +
                        '<div style="font-size:10px;color:#666;margin-top:1px;">' + esc((b.timestamp || '').substring(0, 19).replace('T', ' ')) +
                        (b.duration ? ' · ' + Math.round(b.duration) + 's' : '') +
                        (b.files_touched ? ' · ' + b.files_touched + '文件' : '') + '</div>' +
                        (b.summary ? '<div style="font-size:10px;color:#555;margin-top:1px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">' + esc(b.summary) + '</div>' : '') +
                        '</div>' +
                        '<span style="font-size:9px;color:#444;white-space:nowrap;font-family:monospace;">' + esc((b.trace_id || '').substring(0, 8)) + '</span>' +
                        '</div>';
                });
            }
            html += '</div>';

            bodyEl.innerHTML = html;

            bodyEl.querySelectorAll('.dw-block-row').forEach(function(row) {
                row.addEventListener('click', function() {
                    var traceId = this.dataset.trace;
                    if (traceId) _loadBlockDetail(traceId);
                });
            });
        }).catch(function(e) {
            bodyEl.innerHTML = '<div style="color:#ef4444;">加载失败: ' + esc(e.message) + '</div>';
        });
    };

    function _loadBlockDetail(traceId) {
        bodyEl.innerHTML = '<div style="text-align:center;color:#888;padding:30px;">加载区块详情...</div>';
        fetch(apiBase + '/api/siqqis/blocks/' + encodeURIComponent(traceId)).then(function(r){return r.json();}).then(function(d) {
            if (d.error) {
                bodyEl.innerHTML = '<div style="color:#ef4444;">' + esc(d.error) + '</div>';
                return;
            }
            titleEl.textContent = '执行报告 #' + traceId.substring(0, 8);

            var statusColor = d.status === 'success' ? '#22c55e' : d.status === 'failed' ? '#ef4444' : '#f59e0b';
            var statusLabel = d.status === 'success' ? '✓ 成功' : d.status === 'failed' ? '✗ 失败' : '◎ 进行中';
            var qualityLabel = d.quality_score >= 0.9 ? '优秀' : d.quality_score >= 0.7 ? '良好' : d.quality_score >= 0.5 ? '一般' : '需关注';

            var agentName = '系统';
            if (d.timeline && d.timeline.length) {
                agentName = d.timeline[0].agent || agentName;
            }
            var durationText = d.total_duration_s < 60 ? Math.round(d.total_duration_s) + '秒' : Math.round(d.total_duration_s / 60) + '分钟';

            /* ① 发生了什么 */
            var html = '<div style="margin-bottom:16px;">';
            html += '<div style="font-size:10px;color:#888;text-transform:uppercase;letter-spacing:1px;margin-bottom:6px;">发生了什么</div>';
            html += '<div style="font-size:14px;color:#e0e0e0;line-height:1.6;">';
            html += '<b style="color:#c084fc;">' + esc(agentName) + '</b> 执行了 ' + d.entry_count + ' 个步骤，';
            html += '耗时 ' + durationText + '，';
            html += '涉及 ' + d.files_touched.length + ' 个文件。';
            html += '</div>';
            html += '<div style="display:flex;align-items:center;gap:10px;margin-top:8px;">';
            html += '<span style="padding:3px 10px;border-radius:10px;font-size:12px;background:rgba(' + (d.status==='success'?'34,197,94':'239,68,68') + ',0.15);color:' + statusColor + ';">' + statusLabel + '</span>';
            html += '<span style="font-size:12px;color:' + (d.quality_score >= 0.7 ? '#22c55e' : '#f59e0b') + ';">质量: ' + qualityLabel + ' (' + d.quality_score + ')</span>';
            html += '</div></div>';

            /* ② 大王该关注什么 */
            var concerns = [];
            if (d.errors.length) concerns.push({ icon: '🚨', text: d.errors.length + ' 个错误需要处理', color: '#ef4444' });
            if (d.quality_score < 0.7) concerns.push({ icon: '⚠️', text: '质量评分偏低，建议审查', color: '#f59e0b' });
            if (d.total_duration_s > 300) concerns.push({ icon: '⏱️', text: '执行时间较长（' + durationText + '），可能存在瓶颈', color: '#f59e0b' });
            if (d.findings.length > 5) concerns.push({ icon: '📋', text: d.findings.length + ' 条发现，建议浏览', color: '#3b82f6' });
            if (concerns.length === 0) concerns.push({ icon: '✅', text: '一切正常，无需特别关注', color: '#22c55e' });

            html += '<div style="margin-bottom:16px;padding:12px;background:rgba(255,255,255,0.03);border-radius:8px;border:1px solid rgba(139,92,246,0.1);">';
            html += '<div style="font-size:10px;color:#888;text-transform:uppercase;letter-spacing:1px;margin-bottom:8px;">大王该关注什么</div>';
            concerns.forEach(function(c) {
                html += '<div style="display:flex;align-items:center;gap:8px;padding:4px 0;font-size:12px;color:' + c.color + ';">' + c.icon + ' ' + c.text + '</div>';
            });
            html += '</div>';

            /* ③ 大王能做什么 */
            html += '<div style="margin-bottom:16px;">';
            html += '<div style="font-size:10px;color:#888;text-transform:uppercase;letter-spacing:1px;margin-bottom:8px;">下一步行动</div>';
            html += '<div style="display:flex;flex-wrap:wrap;gap:6px;">';
            if (d.errors.length) {
                html += '<button class="dw-ctrl-btn" style="color:#ef4444;border-color:rgba(239,68,68,0.3);" onclick="window.__dwBlockMonitor()">查看错误链路</button>';
            }
            html += '<button class="dw-ctrl-btn" onclick="window.__dwBlockMonitor()">返回区块列表</button>';
            html += '<button class="dw-ctrl-btn dw-ctrl-refresh" onclick="window.__dwNodeAction && window.__dwNodeAction(\'evo_perceive\',\'trigger_retro\',true)">触发复盘</button>';
            html += '</div></div>';

            /* 折叠的技术详情 */
            html += '<details style="margin-top:12px;border-top:1px solid rgba(255,255,255,0.06);padding-top:10px;">';
            html += '<summary style="font-size:11px;color:#666;cursor:pointer;margin-bottom:8px;">技术详情</summary>';

            if (d.timeline && d.timeline.length) {
                html += '<div style="margin-bottom:10px;"><b style="font-size:11px;color:#888;">时间轴</b></div>';
                d.timeline.forEach(function(t) {
                    var tColor = t.status === 'success' ? '#22c55e' : t.status === 'failed' ? '#ef4444' : '#f59e0b';
                    html += '<div class="dw-timeline-item">' +
                        '<div class="dw-timeline-icon" style="background:rgba(' + (t.status==='success'?'34,197,94':'245,158,11') + ',0.15);color:' + tColor + ';font-size:9px;">' + esc(t.phase || '?').substring(0, 4) + '</div>' +
                        '<div class="dw-timeline-text">' +
                        '<div class="title">' + esc(t.agent) + (t.confidence ? ' · 置信 ' + t.confidence : '') + '</div>' +
                        '<div class="time">' + esc((t.ts || '').substring(0, 19).replace('T', ' ')) + (t.duration_s ? ' · ' + Math.round(t.duration_s) + 's' : '') + '</div>' +
                        '</div></div>';
                });
            }

            if (d.findings.length) {
                html += '<div style="margin-top:10px;"><b style="font-size:11px;color:#888;">发现 (' + d.findings.length + ')</b></div>';
                d.findings.forEach(function(f) {
                    html += '<div style="font-size:10px;padding:3px 0;color:#a0a0a0;">· ' + esc(f) + '</div>';
                });
            }

            if (d.files_touched.length) {
                html += '<div style="margin-top:10px;"><b style="font-size:11px;color:#888;">涉及文件 (' + d.files_touched.length + ')</b></div>';
                html += '<div style="max-height:100px;overflow-y:auto;margin-top:4px;">';
                d.files_touched.forEach(function(f) {
                    html += '<div style="font-size:10px;padding:2px 0;color:#666;font-family:monospace;">' + esc(f) + '</div>';
                });
                html += '</div>';
            }

            html += '<div style="margin-top:8px;font-size:10px;color:#555;">trace: ' + esc(traceId) + '</div>';
            html += '</details>';

            bodyEl.innerHTML = html;
        }).catch(function(e) {
            bodyEl.innerHTML = '<div style="color:#ef4444;">加载失败: ' + esc(e.message) + '</div>';
        });
    }

    API.loadBlocks = function(chain) { API.loadBlockMonitor(chain); };

    /* ── P3: 节点操控动作 ── */
    window.__dwNodeAction = function(nodeId, actionKey, needConfirm) {
        if (needConfirm && !confirm('确认执行: ' + actionKey + '?')) return;
        var btn = event && event.target;
        if (btn) { btn.disabled = true; btn.textContent = '执行中...'; }
        fetch(apiBase + '/api/siqqis/node/' + encodeURIComponent(nodeId) + '/action', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({action: actionKey})
        }).then(function(r){return r.json();}).then(function(d) {
            if (btn) { btn.disabled = false; btn.textContent = d.ok ? '完成 ✓' : '失败'; }
            if (d.message) {
                var msgDiv = document.createElement('div');
                msgDiv.style.cssText = 'padding:8px 12px;margin-top:8px;background:rgba(139,92,246,0.1);border-radius:6px;font-size:11px;color:#c084fc;';
                msgDiv.textContent = d.message;
                bodyEl.appendChild(msgDiv);
            }
            setTimeout(function(){ if (btn) btn.textContent = btn.dataset.label || '执行'; }, 2000);
        }).catch(function(e) {
            if (btn) { btn.disabled = false; btn.textContent = '失败'; }
        });
    };

    /* ── P3: 绑定控制组件事件 ── */
    function _bindControlEvents() {
        var selects = bodyEl.querySelectorAll('.dw-ctrl-select');
        selects.forEach(function(sel) {
            sel.addEventListener('change', function() {
                var nodeId = this.dataset.node;
                var key = this.dataset.key;
                var value = this.value;
                fetch(apiBase + '/api/siqqis/node/' + encodeURIComponent(nodeId) + '/action', {
                    method: 'POST',
                    headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify({action: 'set_config', key: key, value: value})
                }).catch(function(){});
            });
        });
        var toggles = bodyEl.querySelectorAll('.dw-ctrl-toggle input');
        toggles.forEach(function(tog) {
            tog.addEventListener('change', function() {
                var nodeId = this.dataset.node;
                var key = this.dataset.key;
                fetch(apiBase + '/api/siqqis/node/' + encodeURIComponent(nodeId) + '/action', {
                    method: 'POST',
                    headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify({action: 'set_config', key: key, value: this.checked})
                }).catch(function(){});
            });
        });
        var sliders = bodyEl.querySelectorAll('.dw-ctrl-slider');
        sliders.forEach(function(sl) {
            sl.addEventListener('input', function() {
                var nodeId = this.dataset.node;
                var key = this.dataset.key;
                fetch(apiBase + '/api/siqqis/node/' + encodeURIComponent(nodeId) + '/action', {
                    method: 'POST',
                    headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify({action: 'set_config', key: key, value: parseFloat(this.value)})
                }).catch(function(){});
            });
        });
    }

    window.__dwBlockMonitor = function(chain) {
        API.open('业务链 · 区块监控', function() { API.loadBlockMonitor(chain); });
    };

    window.__dwShowCIP = function() {
        API.open('链路完整性协议', API.loadCIP);
    };

    window.__dwShowSkillTree = function() {
        API.open('SIQQIS_CORE 技能树 · 九维雷达', API.loadSkillTree);
    };

    /* ── 暴露给星系模块的钩子 ── */
    window.__onGalaxyNodeClick = function(nodeData, nodeType) {
        if (!nodeData) return;
        if (nodeType === 'sun') {
            API.open('硅炁 · 全局态势', API.loadSituation);
        } else if (nodeType === 'planet') {
            var chain = nodeData.group || '';
            var mapping = CHAIN_PANEL_MAP[chain];
            if (mapping) {
                API.open(mapping.title, API[mapping.load]);
            }
        } else if (nodeType === 'moon') {
            if (nodeData.id === 'remote_model_pulse') {
                API.open('智能链 · 模型推理', API.loadIntelligence);
                return;
            }
            API.open((nodeData.name || '节点') + ' · 详情', function() {
                API.loadNodeDetail(nodeData.id);
            });
        }
    };

    /* ── 数据驱动化: 获取实时数据更新星系节点 (T8+T9) ── */
    function applyLiveData() {
        var controller = window.AbortController ? new AbortController() : null;
        var timer = controller ? setTimeout(function() { controller.abort(); }, 25000) : null;
        fetch(apiBase + '/api/siqqis/situation', controller ? { signal: controller.signal } : undefined).then(function(r){return r.json();}).then(function(d) {
            if (timer) clearTimeout(timer);
            var gov = d.governance || {};
            var score = gov.score || 77;
            // 合并而非整对象替换：防止 live.js 注入的 inspections/corePulse 等字段丢失 (T9)
            var ld = window.__galaxyLiveData || {};
            ld.governanceScore = score;
            ld.health711 = (d['711_maturity'] || {}).avg_pct || 68;
            ld.alerts = (d.health || {}).active_alerts || 0;
            window.__galaxyLiveData = ld;
        }).catch(function(){});
    }
    setTimeout(applyLiveData, 2000);
    setInterval(applyLiveData, 60000);

    /* ── P3: WebSocket 实时连接 ── */
    function connectWebSocket() {
        var proto = location.protocol === 'https:' ? 'wss:' : 'ws:';
        // apiBase 已含 //host:port (nginx反代)，统一走 nginx 确保 WebSocket 可达
        var wsUrl = proto + (apiBase || '//' + location.host) + '/api/siqqis/ws';
        try {
            var ws = new WebSocket(wsUrl);
            ws.onmessage = function(ev) {
                try {
                    var msg = JSON.parse(ev.data);
                    if (msg.type === 'health_update' || msg.type === 'health_snapshot') {
                        var dw = window.__siqqis;
                        if (dw && dw.applyNodeHealthData && msg.nodes) {
                            var nodes = [];
                            for (var nid in msg.nodes) {
                                if (!msg.nodes.hasOwnProperty(nid)) continue;
                                var h = msg.nodes[nid];
                                nodes.push({id: nid, health: h.health, pulse: h.pulse, alert: h.alert});
                            }
                            dw.applyNodeHealthData(nodes);
                        }
                    }
                    if (msg.type === 'block_event') {
                        var ld = window.__galaxyLiveData || {};
                        ld.recentExecutions = (ld.recentExecutions || 0) + 1;
                        ld.blockCount = (ld.blockCount || 0) + 1;
                        window.__galaxyLiveData = ld;
                        if (window.__siqqisToast) {
                            window.__siqqisToast('📦 ' + (msg.agent || '系统') + ': ' + (msg.summary || '新区块'));
                        }
                    }
                    if (msg.type === 'inspection_event') {
                        var dw2 = window.__siqqis;
                        if (dw2 && dw2.triggerComet) {
                            dw2.triggerComet(msg.inspection_id || msg.id, msg.phase || 'incoming');
                        }
                    }
                } catch(e) {}
            };
            ws.onclose = function() {
                setTimeout(connectWebSocket, 10000);
            };
            ws.onerror = function() {
                ws.close();
            };
        } catch(e) {
            setTimeout(connectWebSocket, 15000);
        }
    }
    setTimeout(connectWebSocket, 3000);
})();
