/**
 * 硅炁系统内核面板 — L0 一眼态势条 + 详情区收纳表盘/全量群生命/巡检/事件；排障元数据单独折叠
 * （效率记分附注 / 展开依据：siqqis_capability_page.js 浮层；与巡检语义分离）
 * 数据源: /api/siqqis/situation + /api/siqqis/group-life-observability + /api/siqqis/plan-digest-summary + /api/siqqis_core/patrol/status + WebSocket
 * 修改前置条件:
 * - 先读 docs/platform/SIQQIS_711_SELF_EVOLUTION_MASTER_PLAN.md，确认北极星/北斗七星是内核面板投影层
 * 修改约束:
 * - 只消费后端聚合接口，不在前端自行推导治理或主权语义
 */
(function () {
    var feedRoot = document.getElementById('dws-kernel-feed');
    if (!feedRoot) return;

    var apiBase = (window._apiOrigin ? window._apiOrigin() : '') + (window.API_BASE || '');
    var executionStabilityCache = null;
    var KF_DETAILS_STORAGE = 'dws_kernel_feed_details_expanded';
    var _pendingRequests = {};        // key -> { controller, promise }  · 请求去重防风暴
    var _FETCH_TIMEOUT_MS = 25000;    // 25s 超时，比后端 60s 更激进

    function formatTimeAgo(isoStr) {
        if (!isoStr || typeof isoStr !== 'string') return '';
        var t = new Date(isoStr).getTime();
        if (isNaN(t)) return '';
        var diff = (Date.now() - t) / 60000;
        if (diff < 1) return '刚刚';
        if (diff < 60) return Math.floor(diff) + '分钟前';
        if (diff < 1440) return Math.floor(diff / 60) + '小时前';
        return Math.floor(diff / 1440) + '天前';
    }

    function formatMetaTime(value) {
        if (!value) return '';
        var text = String(value);
        if (text.indexOf('last_row_time=') === 0) return text.replace('last_row_time=', '');
        return text.replace('T', ' ').replace('Z', '').substring(0, 19);
    }

    function buildWsUrl(path) {
        var proto = location.protocol === 'https:' ? 'wss:' : 'ws:';
        // apiBase 已含 //host:port (nginx反代)，不应再拼 location.host
        return proto + (apiBase || '//' + location.host) + path;
    }

    /** 统一请求入口：AbortController + 请求去重。
     *  同名 reqKey 仍在进行中 → 跳过，防 polling 叠积风暴。
     *  @returns {Promise|null} null 表示已去重跳过
     */
    function _abortableFetch(reqKey, url, timeoutMs) {
        if (_pendingRequests[reqKey]) return null;  // 去重
        var controller = window.AbortController ? new AbortController() : null;
        var ms = typeof timeoutMs === 'number' ? timeoutMs : _FETCH_TIMEOUT_MS;
        var timer = controller ? setTimeout(function () { controller.abort(); }, ms) : null;
        var p = fetch(url, controller ? { signal: controller.signal } : undefined)
            .finally(function () {
                if (timer) clearTimeout(timer);
                delete _pendingRequests[reqKey];
            });
        _pendingRequests[reqKey] = { controller: controller, promise: p };
        return p;
    }

    function renderMetaBlock(meta, title) {
        if (!meta) return '';
        var pills = [];
        if (meta.source_path) pills.push('<span class="dw-meta-pill" title="来源路径">路径 ' + escapeHtml(meta.source_path) + '</span>');
        if (meta.time_field) pills.push('<span class="dw-meta-pill" title="时间字段">字段 ' + escapeHtml(meta.time_field) + '</span>');
        if (meta.freshness_basis) pills.push('<span class="dw-meta-pill" title="新鲜度依据">依据 ' + escapeHtml(meta.freshness_basis) + '</span>');
        if (meta.logical_time) pills.push('<span class="dw-meta-pill" title="逻辑时间">逻辑 ' + escapeHtml(formatMetaTime(meta.logical_time)) + '</span>');
        if (meta.mtime_utc) pills.push('<span class="dw-meta-pill" title="文件时间">文件 ' + escapeHtml(formatMetaTime(meta.mtime_utc)) + '</span>');
        if (meta.fallback_chain_logs_used !== undefined) pills.push('<span class="dw-meta-pill" title="是否回退至chain_logs">回退 ' + (meta.fallback_chain_logs_used ? '是' : '否') + '</span>');
        if (!pills.length) return '';
        return '<div class="dw-source-meta">' +
            '<div class="dw-source-meta-title">' + escapeHtml(title || '数据来源') + '</div>' +
            '<div class="dw-source-meta-row">' + pills.join('') + '</div>' +
            '</div>';
    }

    function updatePatrolSummaryL0(patrol, items, stability) {
        // 合并进标题行后文案要更紧凑（240px 列宽塞得下）：
        //   旧: "巡检 6项 · 2关注 · 1分钟前"   （独立一行）
        //   新: "6项·1关注·刚刚"              （标题后缀 · 无"巡检"前缀 · 紧分隔）
        // 2026-04-19 大王钦点：只要看见它活着就行。
        var sumEl = document.getElementById('kf-patrol-summary-l0');
        if (!sumEl) return;
        if (!patrol) return;
        if (!items || !items.length) {
            var bits0 = [];
            if (stability) {
                var st0 = String(stability.status || 'warn').toLowerCase();
                if (st0 !== 'pass' && st0 !== 'ok') bits0.push('稳定性注');
            }
            bits0.push('暂无分项');
            var t0 = patrol.last_check ? formatTimeAgo(patrol.last_check) : '';
            sumEl.textContent = bits0.join('·') + (t0 ? '·' + t0 : '');
            return;
        }
        var pass = 0, warn = 0, fail = 0;
        for (var i = 0; i < items.length; i++) {
            var s = String((items[i].status || 'unknown')).toLowerCase();
            if (s === 'pass' || s === 'ok') pass++;
            else if (s === 'warn') warn++;
            else fail++;
        }
        var bits = [];
        if (stability) {
            var st = String(stability.status || 'warn').toLowerCase();
            if (st !== 'pass' && st !== 'ok') {
                bits.push('稳定性注');
            }
        }
        bits.push((pass + warn + fail) + '项');
        if (fail > 0) bits.push(fail + '异常');
        if (warn > 0) bits.push(warn + '关注');
        if (fail === 0 && warn === 0) bits.push('全正常');
        var t = patrol.last_check ? formatTimeAgo(patrol.last_check) : '';
        sumEl.textContent = bits.join('·') + (t ? '·' + t : '');
    }

    function loadPatrol() {
        var itemsEl = document.getElementById('kf-patrol-rows') || document.getElementById('kf-patrol-items');
        var timeEl = document.getElementById('kf-patrol-time');
        if (!itemsEl) return;

        var p = _abortableFetch('patrol', apiBase + '/api/siqqis_core/patrol/status', 25000);
        if (!p) return;
        p.then(function (r) { return r.json(); })
            .then(function (res) {
                var patrol = res && res.status === 'ok' ? res.data : null;
                if (!patrol) {
                    var err = res && res.error ? String(res.error) : '后端无可用巡检数据';
                    itemsEl.innerHTML = '<div style="padding:4px 0;color:#888;">巡检暂不可用：' + err + '</div>';
                    if (timeEl) timeEl.textContent = '';
                    var sumBad = document.getElementById('kf-patrol-summary-l0');
                    if (sumBad) sumBad.textContent = '暂不可用';
                    return;
                }
                var lastCheck = patrol.last_check || '';
                if (timeEl) timeEl.textContent = lastCheck ? '| ' + formatTimeAgo(lastCheck) : '';

                var items = patrol.patrol_items || [];
                var nameMap = {
                    'chain_health': '链路健康',
                    'pipeline_monitor_health': '流水线监控',
                    'rule_conflicts': '规则冲突',
                    'feedback_health': '反馈健康',
                    'chain_completeness': '链路完备',
                    'chain_continuity': '链路连续',
                    'plana_chain_inspection': 'PlaNa 链巡检',
                    'nine_chain_scores': '九链评分',
                    'cross_chain_bridge': '跨链桥健康',
                    'cross_chain_bridge_health': '跨链桥健康'
                };
                function patrolSourceZh(src) {
                    if (!src) return '';
                    var s = String(src).trim();
                    var m = s.match(/^PATROL-(\d+)$/i);
                    if (m) return '巡检线·' + m[1];
                    var pm = s.match(/^patrol[-_]?(\d+)$/i);
                    if (pm) return '巡检线·' + pm[1];
                    return s;
                }
                var stability = executionStabilityCache;
                if (items.length === 0) {
                    itemsEl.innerHTML = '<div style="padding:4px 0;color:#666;">暂无巡检数据</div>';
                    updatePatrolSummaryL0(patrol, [], executionStabilityCache);
                } else {
                    var html = items.map(function (p) {
                        var s = (p.status || 'unknown').toLowerCase();
                        var icon = s === 'pass' || s === 'ok' ? '🟢' : s === 'warn' ? '🟡' : '🔴';
                        var rawName = p.check || p.source || '-';
                        var name = nameMap[rawName] || rawName;
                        var src = p.source || '';
                        var srcZh = patrolSourceZh(src);
                        var is7 = /^patrol-7$/i.test(src) || (rawName + '').indexOf('feedback') >= 0;
                        var label = srcZh ? (srcZh + ' ' + name) : name;
                        if (is7 && name.indexOf('反馈') < 0) label += '（反馈健康）';
                        return '<div class="kf-patrol-row' + (is7 ? ' patrol-7' : '') + '">' +
                            '<span>' + icon + '</span><span style="flex:1;">' + label + '</span>' +
                            '</div>';
                    }).join('');
                    if (stability) {
                        var stabilityStatus = (stability.status || 'warn').toLowerCase();
                        var stabilityIcon = stabilityStatus === 'pass' ? '🟢' : stabilityStatus === 'warn' ? '🟡' : '🔴';
                        var execPermission = stability.exec_permission || '--';
                        var execZh = _glPatrolExecLabel(execPermission);
                        var brief = stability.human_brief || '暂无稳定性摘要';
                        html = '<div class="kf-patrol-row" title="' + brief.replace(/"/g, '&quot;') + '">' +
                            '<span>' + stabilityIcon + '</span>' +
                            '<span style="flex:1;">执行稳定性</span>' +
                            '<span style="font-size:var(--fs-label);color:#94a3b8;" title="执行许可（原始值）：' + String(execPermission).replace(/"/g, '&quot;') + '">' + escapeHtml(execZh) + '</span>' +
                            '</div>' + html;
                    }
                    itemsEl.innerHTML = html;
                    updatePatrolSummaryL0(patrol, items, stability);
                }
            })
            .catch(function (e) {
                var msg = (e && e.name === 'AbortError') ? '请求超时' : '请求失败';
                itemsEl.innerHTML = '<div style="padding:4px 0;color:#888;">巡检暂不可用：' + msg + '</div>';
                if (timeEl) timeEl.textContent = '';
                var sumCatch = document.getElementById('kf-patrol-summary-l0');
                if (sumCatch) sumCatch.textContent = '暂不可用';
            });
    }

    function applyKernelEventsMeta(meta, eventsLen) {
        var metaHtml = renderMetaBlock(meta, '内核事件来源');
        var metaWrap = document.getElementById('kf-kernel-events-meta');
        var metaBtn = document.getElementById('kf-kernel-events-meta-toggle');
        if (metaWrap) {
            metaWrap.innerHTML = metaHtml;
            metaWrap.hidden = true;
        }
        if (metaBtn) {
            var showBtn = !!metaHtml && eventsLen > 0;
            metaBtn.style.display = showBtn ? 'inline-block' : 'none';
            metaBtn.setAttribute('aria-expanded', 'false');
            metaBtn.textContent = '排障元数据 ▾';
        }
    }

    function loadKernelEvents() {
        var bodyEl = document.getElementById('kf-kernel-events-body');
        var timeEl = document.getElementById('kf-kernel-events-time');
        if (!bodyEl) return;
        var p = _abortableFetch('kernel-events', apiBase + '/api/siqqis/kernel-events');
        if (!p) return;
        p.then(function (r) { return r.ok ? r.json() : Promise.reject(new Error('kernel-events unavailable')); })
            .then(function (res) {
                var events = (res && res.events) || [];
                var meta = (res && res.meta) || {};
                if (timeEl) timeEl.textContent = events.length && events[0].ts ? '| ' + formatTimeAgo(events[0].ts) : '';
                if (!events.length) {
                    bodyEl.innerHTML = '<div style="padding:4px 0;color:#666;font-size:var(--fs-label);">暂无事件</div>';
                    applyKernelEventsMeta(meta, 0);
                    return;
                }
                var html = events.slice(0, 5).map(function (ev) {
                    var level = String(ev.level || 'info').toLowerCase();
                    var dotClass = level === 'success' ? 'ok' : level === 'warning' || level === 'warn' ? 'warn' : 'info';
                    return '<div class="kf-event-item">' +
                        '<span class="kf-event-dot ' + dotClass + '"></span>' +
                        '<div style="flex:1;min-width:0;">' +
                        '<div>' + escapeHtml(ev.message || '—') + '</div>' +
                        '<div class="kf-event-time">' + escapeHtml(formatMetaTime(ev.ts || '')) + (ev.agent ? ' · ' + escapeHtml(ev.agent) : '') + '</div>' +
                        '</div></div>';
                }).join('');
                bodyEl.innerHTML = html;
                applyKernelEventsMeta(meta, events.length);
            })
            .catch(function (e) {
                if (timeEl) timeEl.textContent = '';
                bodyEl.innerHTML = '<div style="padding:4px 0;color:#888;">内核事件暂不可用</div>';
                applyKernelEventsMeta({}, 0);
            });
    }

    function loadExecutionStability() {
        var p = _abortableFetch('exec-stability', apiBase + '/api/siqqis/execution-stability');
        if (!p) return;
        p.then(function (r) { return r.ok ? r.json() : Promise.reject(new Error('execution-stability unavailable')); })
            .then(function (data) {
                executionStabilityCache = data || null;
                window.__dwsExecutionStability = executionStabilityCache;
                // 保留上次好值，供 .catch() 降级时持旧不归零
                var pulse = data && data.embodied_posture && data.embodied_posture.proprioceptive_pulse;
                if (pulse) window.__lastKnownPulse = pulse;
                try {
                    window.dispatchEvent(new CustomEvent('dws:execution-stability', { detail: executionStabilityCache }));
                } catch (e) { /* ignore */ }
                loadPatrol();
            })
            .catch(function () {
                executionStabilityCache = null;
                window.__dwsExecutionStability = null;
                var lastPulse = window.__lastKnownPulse;
                // 2026-10-20 W1：接口离线曾给七维代 0.5 中值冒充测量（真值契约禁止的二次洗白）。
                // 有上次好值 → 如实持旧并标注；没有 → 逐维传 null，由渲染层显示「缺测」。
                var degradedDims = {};
                _PULSE_KEYS.forEach(function (k) {
                    degradedDims[k] = lastPulse ? _pulseNum(lastPulse[k]) : null;
                });
                try {
                    window.dispatchEvent(new CustomEvent('dws:execution-stability', {
                        detail: {
                            degraded: true,
                            embodied_posture: {
                                proprioceptive_pulse: {
                                    partial: true,
                                    status_tone: 'unknown',
                                    body_feeling: lastPulse ? '接口暂断 · 持上次好值' : '不确定态势（execution-stability 离线）',
                                    growth_summary: lastPulse ? '接口暂断，持上次好值展示' : '接口离线，未造测量值',
                                    v: degradedDims.v, p: degradedDims.p, l: degradedDims.l,
                                    c: degradedDims.c, t: degradedDims.t, g: degradedDims.g, s: degradedDims.s,
                                },
                            },
                        },
                    }));
                } catch (e) { /* ignore */ }
            });
    }

    function _stabilityToneKey(st) {
        var s = String(st || '').toLowerCase();
        if (s === 'pass') return 'ok';
        if (s === 'warn') return 'watch';
        if (s === 'fail') return 'alert';
        return 'muted';
    }

    /** 群生命展示层中文（API 枚举不变；英文进 title 便于排障） */
    var _GL_PHASE_ZH = { growth: '增长期', recovery: '恢复期', stable: '稳态' };
    var _GL_EXEC_ZH = {
        allow: '允许执行',
        blocked: '已阻塞',
        deny: '拒绝执行',
        read_only: '只读',
        auto_pass: '自动通过',
        warn: '关注'
    };
    var _GL_ORG_ST_ZH = {
        executing: '执行中', idle: '空闲', busy: '忙碌', offline: '离线', unknown: '未知'
    };
    var _GL_TERM_ZH = {
        completed: '已完成', failed: '失败', running: '运行中', pending: '排队', cancelled: '已取消'
    };

    function _glMapPhase(raw) {
        var k = String(raw || '').toLowerCase();
        return _GL_PHASE_ZH[k] || (raw && String(raw)) || '—';
    }

    function _glMapExecPerm(raw) {
        var k = String(raw || '').toLowerCase();
        if (_GL_EXEC_ZH[k]) return { text: _GL_EXEC_ZH[k], tip: raw ? '执行许可（原始）：' + raw : '' };
        return { text: (raw && String(raw)) || '—', tip: raw ? '执行许可（原始）：' + raw : '' };
    }

    function _glMapOrgStatus(raw) {
        var k = String(raw || '').toLowerCase();
        return _GL_ORG_ST_ZH[k] || (raw && String(raw)) || '—';
    }

    function _glMapTerminal(raw) {
        var k = String(raw || '').toLowerCase();
        return _GL_TERM_ZH[k] || (raw && String(raw)) || '—';
    }

    function _glMapMemoryBus(raw) {
        var s = String(raw || '').trim();
        if (!s || s === '—') return { text: '—', tip: '' };
        var k = s.toLowerCase();
        if (k === 'ok' || k === 'healthy') return { text: '正常', tip: '记忆总线（原始）：' + s };
        if (k === 'warn' || k === 'degraded') return { text: '关注', tip: '记忆总线（原始）：' + s };
        if (k === 'fail' || k === 'stale' || k === 'error') return { text: '异常', tip: '记忆总线（原始）：' + s };
        return { text: s.length > 10 ? s.slice(0, 10) + '…' : s, tip: '记忆总线（原始）：' + s };
    }

    function _glPatrolExecLabel(raw) {
        var k = String(raw || '').toLowerCase();
        if (k === 'allow') return '允许';
        if (k === 'blocked' || k === 'deny') return '拒绝';
        if (k === 'read_only') return '只读';
        if (k === 'auto_pass') return '自动通过';
        if (k === 'warn') return '关注';
        if (k === 'pass' || k === 'ok') return '通过';
        if (!raw || raw === '--') return '—';
        return String(raw);
    }

    function _glAgentDisplayName(ownerRaw) {
        var map = window.__dwsAgentNameById || {};
        var id = String(ownerRaw || '').trim();
        if (!id || id === '—') return '—';
        if (map[id]) return map[id];
        return id;
    }

    function renderGroupLifeL0(data) {
        var el = document.getElementById('kf-gl-l0');
        if (!el) return;
        if (!data || data._type !== 'group_life_observability') {
            el.textContent = '🧬 群生命 数据未就绪';
            el.setAttribute('title', '');
            return;
        }
        var db = data.dashboards || {};
        var ts = db.total_state || {};
        var mt = db.mainline_temperature || {};
        var risk0 = (mt.top_risks && mt.top_risks[0]) ? String(mt.top_risks[0]) : '';
        var riskShort = risk0.length > 40 ? risk0.slice(0, 40) + '…' : risk0;
        var phaseZh = _glMapPhase(String(ts.life_phase || ''));
        var execM = _glMapExecPerm(String(ts.exec_permission || ''));
        var when = data.generated_at ? formatTimeAgo(data.generated_at) : '--';
        var bits = [when, phaseZh, execM.text];
        if (risk0) bits.push('风险 ' + riskShort);
        el.textContent = '🧬 ' + bits.join(' · ');
        el.setAttribute('title', risk0 || execM.tip || '');
    }

    function renderGroupLifePanel(data) {
        renderGroupLifeL0(data);
        var updatedEl = document.getElementById('kf-gl-updated');
        var dashEl = document.getElementById('kf-gl-dashboards');
        var orgEl = document.getElementById('kf-gl-org-units');
        var factsEl = document.getElementById('kf-gl-workflow-facts');
        // 新：5 指数行第 6 格"专工"指数卡（#kf-e-org-count）接收 org.active_org_units.length
        var orgCountEl = document.getElementById('kf-e-org-count');
        if (!dashEl || !orgEl || !factsEl) return;

        function stripPills(html) {
            return '<div class="dws-obs-pill-row kf-gl-pill-strip">' + html + '</div>';
        }

        if (!data || data._type !== 'group_life_observability') {
            if (updatedEl) updatedEl.textContent = '--';
            dashEl.innerHTML = stripPills(obsPillHtml('数据未就绪', 'muted'));
            orgEl.innerHTML = '<div class="dws-obs-pill-row kf-gl-pill-strip">' + obsPillHtml('专工 未就绪', 'muted') + '</div>';
            factsEl.innerHTML = '<div class="dws-obs-pill-row kf-gl-pill-strip">' + obsPillHtml('终端 未就绪', 'muted') + '</div>';
            if (orgCountEl) orgCountEl.textContent = '--';
            return;
        }

        if (updatedEl) updatedEl.textContent = data.generated_at ? formatTimeAgo(data.generated_at) : '--';

        var db = data.dashboards || {};
        var ts = db.total_state || {};
        var mt = db.mainline_temperature || {};
        var ih = db.institution_health || {};
        var cn = db.constellation || {};
        var fi = (ih.fact_and_immune && ih.fact_and_immune.fact_layer_health) || {};
        var im = (ih.fact_and_immune && ih.fact_and_immune.immune_health) || {};
        var risk0 = (mt.top_risks && mt.top_risks[0]) ? String(mt.top_risks[0]) : '';
        var riskShort = risk0.length > 24 ? risk0.slice(0, 24) + '…' : risk0;
        var stabRaw = String(mt.execution_stability || '');

        var phaseRaw = String(ts.life_phase || '');
        var phaseZh = _glMapPhase(phaseRaw);
        var phaseTone = phaseRaw === 'growth' ? 'ok' : phaseRaw === 'recovery' ? 'alert' : 'watch';

        var execRaw = String(ts.exec_permission || '');
        var execM = _glMapExecPerm(execRaw);
        var execTone = execRaw === 'blocked' ? 'alert' : execRaw === 'allow' ? 'ok' : 'watch';

        var riskPill = risk0
            ? obsPillHtml('风险 ' + riskShort, _stabilityToneKey(stabRaw), risk0)
            : obsPillHtml('风险 无', 'ok');

        var mbM = _glMapMemoryBus(fi.memory_bus_status);
        var fr = String(fi.freshness || '—').slice(0, 12);
        var traces = cn.traces != null ? String(cn.traces) : '—';
        var traceTone = cn.traces != null && Number(cn.traces) > 0 ? 'ok' : 'muted';

        var imG = im.governance_score;
        var tsG = ts.governance_score;
        var hideImmunePill = imG != null && tsG != null && Number(imG) === Number(tsG);

        var pills = [];
        pills.push(obsPillHtml(phaseZh, phaseTone, phaseRaw ? '生命周期阶段（原始）：' + phaseRaw : ''));
        pills.push(obsPillHtml(execM.text, execTone, execM.tip || undefined));
        pills.push(riskPill);
        pills.push(obsPillHtml('记忆总线 ' + mbM.text, 'muted', mbM.tip || undefined));
        pills.push(obsPillHtml('新鲜度 ' + fr, 'muted', fi.freshness ? String(fi.freshness) : ''));
        if (!hideImmunePill && imG != null) {
            pills.push(obsPillHtml('免疫 ' + String(imG), 'muted'));
        }
        pills.push(obsPillHtml('链路迹 ' + traces, traceTone));

        dashEl.innerHTML = stripPills(pills.join(''));

        var org = data.organization_layer || {};
        var mws = org.multi_window_summary || {};
        var crossTotal = mws.total_specialists;
        var units = org.active_org_units || [];
        if (orgCountEl) {
            if (crossTotal != null && crossTotal > 0) {
                orgCountEl.textContent = String(crossTotal);
            } else {
                orgCountEl.textContent = String(units.length);
            }
        }
        if (!units.length) {
            orgEl.innerHTML = '<div class="dws-obs-pill-row kf-gl-pill-strip">' + obsPillHtml('在岗 0', 'muted') + '</div>';
        } else {
            orgEl.innerHTML = '<div class="dws-obs-pill-row kf-gl-pill-strip">' + units.map(function (u) {
                var ownerDisp = _glAgentDisplayName(u.owner);
                var ownerShort = ownerDisp.length > 10 ? ownerDisp.slice(0, 10) + '…' : ownerDisp;
                var stRaw = String(u.status || '');
                var stZh = _glMapOrgStatus(stRaw);
                var ut = stRaw.toLowerCase() === 'executing' ? 'watch' : 'ok';
                var tip = [u.owner, u.trace_id, u.activation_id, stRaw ? 'status=' + stRaw : ''].filter(Boolean).join(' ');
                return obsPillHtml(ownerShort + ' · ' + stZh, ut, tip || undefined);
            }).join('') + '</div>';
        }

        var facts = org.workflow_execution_facts || [];
        if (!facts.length) {
            factsEl.innerHTML = '<div class="dws-obs-pill-row kf-gl-pill-strip">' + obsPillHtml('终端 0', 'muted') + '</div>';
        } else {
            factsEl.innerHTML = '<div class="dws-obs-pill-row kf-gl-pill-strip">' + facts.map(function (row) {
                var stRaw = String(row.terminal_status || '');
                var stZh = _glMapTerminal(stRaw);
                var ex = String(row.execution_id || '').slice(-8) || '—';
                var ft = stRaw.toLowerCase() === 'failed' ? 'alert' : stRaw.toLowerCase() === 'completed' ? 'ok' : 'watch';
                var wf = row.workflow_id ? String(row.workflow_id).slice(0, 8) : '';
                var lab = '执行·' + ex + (wf ? '·流水' + wf : '') + '·' + stZh;
                return obsPillHtml(lab, ft, [row.execution_id, stRaw ? '终端态（原始）：' + stRaw : ''].filter(Boolean).join(' '));
            }).join('') + '</div>';
        }
    }

    function refreshAgentNameMap() {
        return fetch(apiBase + '/api/siqqis/agents-live')
            .then(function (r) { return r.ok ? r.json() : {}; })
            .then(function (d) {
                var m = {};
                (d.agents || []).forEach(function (a) {
                    if (a && a.id) m[a.id] = a.name || a.id;
                });
                window.__dwsAgentNameById = m;
                return m;
            })
            .catch(function () { return window.__dwsAgentNameById || {}; });
    }

    function loadGroupLifeObservability() {
        var glP = _abortableFetch('group-life', apiBase + '/api/siqqis/group-life-observability');
        if (!glP) return;
        var glData = glP.then(function (r) { return r.ok ? r.json() : null; })
            .catch(function () { return null; });
        Promise.all([glData, refreshAgentNameMap()])
            .then(function (pair) {
                var data = pair[0];
                window.__dwsGroupLifeObservability = data || null;
                renderGroupLifePanel(data || {});
                try {
                    window.dispatchEvent(new CustomEvent('dws:group-life-observability', { detail: data }));
                } catch (e) { /* ignore */ }
            });
    }

    function loadPlanDigestSummary() {
        var p = _abortableFetch('plan-digest', apiBase + '/api/siqqis/plan-digest-summary');
        if (!p) return;
        p.then(function (r) { return r.ok ? r.json() : Promise.reject(new Error('plan-digest unavailable')); })
            .then(function (data) {
                window.__dwsPlanDigestSummary = data || null;
                try {
                    window.dispatchEvent(new CustomEvent('dws:plan-digest-summary', { detail: data }));
                } catch (e) { /* ignore */ }
                try {
                    if (window.__orreryRefreshTooltip) window.__orreryRefreshTooltip();
                } catch (e2) { /* ignore */ }
            })
            .catch(function () {
                window.__dwsPlanDigestSummary = null;
            });
    }

    function updateGauges(data) {
        var gov = data.governance || {};
        var live = data.orrery_live || {};
        var gScore = document.getElementById('kf-g-score');
        var gUncommit = document.getElementById('kf-g-uncommit');
        var gInbox = document.getElementById('kf-g-inbox');
        var gModels = document.getElementById('kf-g-models');
        var score = live.governanceScore !== undefined ? live.governanceScore : (gov.score || 0);
        var uc = gov.uncommitted || 0;
        var inboxN = live.inboxPending !== undefined ? live.inboxPending : (data.inbox_pending || 0);
        var models = live.modelsOnline !== undefined ? live.modelsOnline : (data.models_online || 0);

        if (gScore) {
            gScore.textContent = score;
            gScore.style.color = score >= 80 ? '#4ade80' : score >= 60 ? '#f59e0b' : '#f87171';
        }
        if (gUncommit) {
            gUncommit.textContent = uc;
            var baseColor = uc > 20 ? '#f87171' : uc > 5 ? '#f59e0b' : '#4ade80';
            var refreshAgeS = (typeof gov.uncommitted_refresh_age_s === 'number') ? gov.uncommitted_refresh_age_s : -1;
            var refreshAge = gov.uncommitted_refresh_age || '';
            var refreshTrigger = gov.uncommitted_refresh_trigger || '';
            // MR-05 地图-真实对齐：>5 分钟未刷新视为 stale，数字变灰让大王一眼看出地图滞后
            var isStale = refreshAgeS < 0 || refreshAgeS > 300;
            gUncommit.style.color = isStale ? '#6b7280' : baseColor;
            gUncommit.style.opacity = isStale ? '0.55' : '1';
            var triggerLabel = refreshTrigger === 'post_commit_hook'
                ? '提交后钩子'
                : (refreshTrigger === 'live_scan' ? '实时扫描' : (refreshTrigger || '守护巡检'));
            gUncommit.title = refreshAge
                ? ('需提交刷新 · ' + refreshAge + ' · via ' + triggerLabel + (isStale ? ' · 已滞后（MR-05 地图滞后）' : ''))
                : '需提交刷新 · 暂无新鲜度数据（等待首次采样）';
        }
        /* 收件箱读数优先级：大王收件箱(king_outbox 未读，管理器 SSE 实时广播) > situation 旧口径(agent_inbox)
         * window._koUnreadCount 由 _partial_king_outbox.html updateNavBadge 维护 */
        if (gInbox) gInbox.textContent = (typeof window._koUnreadCount === 'number') ? window._koUnreadCount : inboxN;
        if (gModels) {
            gModels.textContent = models;
            gModels.style.color = models >= 2 ? '#4ade80' : models >= 1 ? '#f59e0b' : '#f87171';
        }
    }

    function gateLabel(gate) {
        if (gate === 'governance_blocked') return '阻塞';
        if (gate === 'agent_active') return '执行';
        if (gate === 'idle') return '稳态';
        return '离线';
    }

    function renderNorthStar(data) {
        var north = (data && data.north_star) || {};
        var maturity = (data && data.maturity) || {};
        var router = (data && data.router) || {};
        var state = north.state || 'offline';
        var stateText = state === 'healthy' ? '稳态' : state === 'watch' ? '观察' : state === 'alert' ? '告警' : '离线';
        var color = north.color || (state === 'healthy' ? '#4ade80' : state === 'watch' ? '#f59e0b' : '#f87171');

        var stateEl = document.getElementById('kf-north-state');
        var starEl = document.getElementById('kf-north-star');
        var badgeEl = document.getElementById('kf-north-state-badge');
        var govEl = document.getElementById('kf-north-gov');
        var m711El = document.getElementById('kf-north-711');
        var gateEl = document.getElementById('kf-north-gate');
        var pillsEl = document.getElementById('kf-north-pills');

        if (stateEl) { stateEl.textContent = stateText; stateEl.style.color = color; }
        if (starEl) { starEl.style.color = color; starEl.style.opacity = Math.max(0.45, north.brightness || 0.5); }
        if (badgeEl) { badgeEl.textContent = stateText; badgeEl.style.color = color; }
        if (govEl) { govEl.textContent = stateText; govEl.style.color = color; }
        if (m711El) { m711El.textContent = maturity.avg_pct != null ? Math.round(maturity.avg_pct) + '%' : '--'; m711El.style.color = '#c084fc'; }
        if (gateEl) { gateEl.textContent = gateLabel(router.gate); gateEl.style.color = router.gate === 'governance_blocked' ? '#f87171' : router.gate === 'agent_active' ? '#f59e0b' : '#4ade80'; }
        var reasonBase = north.reason || '北极星状态未接线';
        if (router.gate === 'governance_blocked') {
            reasonBase = reasonBase + ' · 主权门禁阻塞：请处理 agent_router 待批/阻塞项后再看北极星。';
        } else if (state === 'watch' && router.gate === 'agent_active') {
            reasonBase = reasonBase + ' · 门禁「执行」：专工在岗时常为观察态，属正常而非故障。';
        }
        var stateTone = state === 'healthy' ? 'ok' : state === 'watch' ? 'watch' : state === 'alert' ? 'alert' : 'muted';
        var gateTone = router.gate === 'governance_blocked' ? 'alert' : router.gate === 'agent_active' ? 'watch' : 'ok';
        if (pillsEl) {
            pillsEl.setAttribute('title', reasonBase);
            pillsEl.innerHTML =
                obsPillHtml(stateText, stateTone) +
                obsPillHtml('门禁 ' + gateLabel(router.gate), gateTone);
        }
    }

    function renderBigDipper(data) {
        var summaryEl = document.getElementById('kf-dipper-summary');
        var gridEl = document.getElementById('kf-star-grid');
        if (!gridEl) return;
        var stars = (data && data.stars) || [];
        if (summaryEl) {
            var healthy = data && data.healthy_count != null ? data.healthy_count : 0;
            summaryEl.textContent = healthy + '/7 健康';
            summaryEl.style.color = healthy >= 5 ? '#4ade80' : healthy >= 3 ? '#f59e0b' : '#f87171';
        }
        if (!stars.length) {
            gridEl.innerHTML = '<div class="kf-star-chip"><div class="kf-star-top"><span class="kf-star-name">未接线</span><span class="kf-star-score">--</span></div><div class="kf-star-label">暂无 711 七星数据</div></div>';
            return;
        }
        gridEl.innerHTML = stars.map(function (star) {
            var status = star.status || 'offline';
            var color = status === 'healthy' ? '#4ade80' : status === 'watch' ? '#f59e0b' : '#f87171';
            return '<div class="kf-star-chip is-' + status + '">' +
                '<div class="kf-star-top">' +
                '<span class="kf-star-name">' + (star.star || '-') + '</span>' +
                '<span class="kf-star-score" style="color:' + color + ';">' + ((star.score != null) ? star.score.toFixed(1) : '--') + '</span>' +
                '</div>' +
                '<div class="kf-star-label">' + (star.label || '-') + '</div>' +
                '</div>';
        }).join('');
    }

    function loadNorthStar() {
        var p = _abortableFetch('north-star', apiBase + '/api/siqqis/north-star');
        if (!p) return;
        p.then(function (r) { return r.json(); })
            .then(function (data) { renderNorthStar(data); })
            .catch(function () { renderNorthStar({ north_star: { state: 'offline', reason: '北极星接口不可用' } }); });
    }

    function loadBigDipper() {
        var p = _abortableFetch('big-dipper', apiBase + '/api/siqqis/big-dipper');
        if (!p) return;
        p.then(function (r) { return r.json(); })
            .then(function (data) { renderBigDipper(data); })
            .catch(function () { renderBigDipper({ stars: [] }); });
    }

    function loadStatus() {
        var p = _abortableFetch('status', apiBase + '/api/siqqis/situation');
        if (!p) return;
        p.then(function (r) { return r.json(); })
            .then(function (data) { updateGauges(data); })
            .catch(function () {});
    }

    /* ── 本体感知脉搏雷达（七维 · Kal 身体态势） ── */
    var _pulseChart = null;
    var _PULSE_LABELS = ['生机(v)', '安稳(p)', '余裕(l)', '清明(c)', '信任(t)', '成长(g)', '协调(s)'];
    var _PULSE_KEYS = ['v', 'p', 'l', 'c', 't', 'g', 's'];
    var _PULSE_DIM_ZH = { v: '生机', p: '安稳', l: '余裕', c: '清明', t: '信任', g: '成长', s: '协调' };

    var _PULSE_MISSING = '缺测';

    function _pulseNum(raw) {
        if (raw === null || raw === undefined) return null;
        if (typeof raw === 'string') {
            var s = raw.trim();
            if (s === '') return null;
            raw = s;
        }
        if (typeof raw === 'boolean') return null;
        var n = Number(raw);
        return isFinite(n) ? n : null;
    }

    function _pulseDimEvidence(pulse, k) {
        var mq = (pulse && pulse.measurement_quality) || {};
        var e = mq[k];
        if (!e || typeof e !== 'object') return '';
        var bits = [];
        if (e.status) bits.push('状态=' + e.status);
        if (e.measurement_kind) bits.push('信号=' + e.measurement_kind);
        if (e.source) bits.push('来源=' + e.source);
        if (e.sample_count != null) bits.push('样本=' + e.sample_count);
        if (e.reason) bits.push('原因=' + e.reason);
        return bits.join(' · ');
    }

    function _pulseAttr(text) {
        return String(text == null ? '' : text).replace(/&/g, '&amp;').replace(/"/g, '&quot;')
            .replace(/</g, '&lt;').replace(/>/g, '&gt;');
    }

    function _pulseColor(val) {
        var v = _pulseNum(val);
        if (v === null) return '#64748b';
        if (v >= 0.7) return '#4ade80';
        if (v >= 0.4) return '#fbbf24';
        return '#f87171';
    }

    function _pulseToneClass(tone) {
        var t = String(tone || 'unknown').toLowerCase();
        if (t === 'ok' || t === 'watch' || t === 'alert' || t === 'unknown') return t;
        return 'unknown';
    }

    function _pulseAgeLabel(sec) {
        if (sec == null || sec === '') return '未知';
        var n = Number(sec);
        if (!isFinite(n) || n < 0) return '未知';
        if (n < 60) return Math.round(n) + '秒';
        if (n < 3600) return Math.round(n / 60) + '分钟';
        return Math.round(n / 3600) + '小时';
    }

    function _pulseFreshnessSummary(pulse) {
        var src = (pulse && pulse.freshness_sources) || {};
        var gate = src.gate_live || {};
        var snap = src.active_snapshot || {};
        var sub = src.subconscious_pulse || {};
        var parts = [];
        parts.push('门禁实时 ' + (gate.generated_at ? '刚生成' : '未知'));
        parts.push('心智快照 ' + _pulseAgeLabel(
            snap.snapshot_header_age_sec != null ? snap.snapshot_header_age_sec : snap.source_age_sec
        ));
        parts.push('潜意识脉搏 ' + _pulseAgeLabel(sub.source_age_sec));
        return parts.join(' · ');
    }

    function renderProprioceptivePulse(data) {
        var section = document.getElementById('kf-proprioceptive-section');
        if (!section) return;
        var ep = (data || {}).embodied_posture || {};
        var pulse = ep.proprioceptive_pulse;
        var pulseAvailable = !!(pulse && typeof pulse === 'object');
        if (!pulseAvailable) {
            // 整份缺失 ≠ 七维全零：不造值，交给缺测分支渲染
            pulse = {
                partial: true,
                status_tone: 'unknown',
                body_feeling: '本体感知不可用（快照缺失）',
                growth_summary: '等待执行稳定性快照',
            };
        }
        // 成长分已经在后端倒算过了（1 - 原始值），前端不再反转
        section.style.display = '';
        var feelEl = document.getElementById('kf-pulse-body-feeling');
        var missingDims = _PULSE_KEYS.filter(function (k) { return _pulseNum(pulse[k]) === null; });
        if (feelEl) {
            // 显式 status_tone/partial 优先；两者都被上游削掉时按缺测维判型，禁把"有缺测"显示成平稳
            var declared = pulse.status_tone || (pulse.partial ? 'unknown' : null);
            var tone = _pulseToneClass(declared || (missingDims.length ? 'unknown' : (pulseAvailable ? 'watch' : 'unknown')));
            feelEl.className = 'kf-pulse-status-pill kf-pulse-status-pill--' + tone;
            feelEl.textContent = pulse.body_feeling
                || (pulseAvailable ? (missingDims.length ? '状态含缺测（' + missingDims.length + ' 维）' : '状态平稳') : '本体感知不可用');
            feelEl.title = '本体感知态势 · ' + _pulseFreshnessSummary(pulse) + (function () {
                var ov = ((pulse.measurement_quality || {}).overall) || {};
                var bits = [];
                if (ov.status) bits.push('测量=' + ov.status);
                var unknown = (ov.unknown_dimensions && ov.unknown_dimensions.length) ? ov.unknown_dimensions : missingDims;
                if (unknown && unknown.length) {
                    bits.push('缺测维=' + unknown.map(function (k) { return _PULSE_DIM_ZH[k] || k; }).join('/'));
                }
                return bits.length ? ' · ' + bits.join(' · ') : '';
            })();
        }
        var growthEl = document.getElementById('kf-pulse-growth-summary');
        if (growthEl) {
            var freshnessSummary = _pulseFreshnessSummary(pulse);
            growthEl.textContent = (pulse.growth_summary || '') + (freshnessSummary ? ' · ' + freshnessSummary : '');
            growthEl.style.display = growthEl.textContent ? '' : 'none';
        }
        var dimsEl = document.getElementById('kf-pulse-dims');
        if (dimsEl) {
            dimsEl.innerHTML = _PULSE_KEYS.map(function (k) {
                var val = _pulseNum(pulse[k]);
                var zh = _PULSE_DIM_ZH[k] || k;
                var ev = _pulseDimEvidence(pulse, k);
                var tip = ev ? ' title="' + _pulseAttr(ev) + '"' : '';
                if (val === null) {
                    return '<div style="display:flex;align-items:center;gap:4px;"' + tip + '>' +
                        '<span style="width:56px;color:#94a3b8;">' + zh + '</span>' +
                        '<div style="flex:1;height:6px;background:repeating-linear-gradient(90deg,rgba(255,255,255,0.06) 0 4px,transparent 4px 8px);border-radius:3px;overflow:hidden;"></div>' +
                        '<span style="width:40px;text-align:right;color:#64748b;font-weight:600;">' + _PULSE_MISSING + '</span></div>';
                }
                var pct = Math.round(Math.max(0, Math.min(1, val)) * 100);
                var c = _pulseColor(val);
                return '<div style="display:flex;align-items:center;gap:4px;"' + tip + '>' +
                    '<span style="width:56px;color:#94a3b8;">' + zh + '</span>' +
                    '<div style="flex:1;height:6px;background:rgba(255,255,255,0.06);border-radius:3px;overflow:hidden;">' +
                    '<div style="width:' + pct + '%;height:100%;background:' + c + ';border-radius:3px;transition:width .4s;"></div></div>' +
                    '<span style="width:40px;text-align:right;color:' + c + ';font-weight:600;">' + val.toFixed(2) + '</span></div>';
            }).join('');
        }
        var canvas = document.getElementById('kf-proprioceptive-radar');
        if (!canvas || typeof Chart === 'undefined') return;
        var values = _PULSE_KEYS.map(function (k) { return _pulseNum(pulse[k]); });
        if (_pulseChart) {
            _pulseChart.data.datasets[0].data = values;
            _pulseChart.update('none');
        } else {
            _pulseChart = new Chart(canvas, {
                type: 'radar',
                data: {
                    labels: _PULSE_LABELS,
                    datasets: [{
                        label: '本体感知',
                        data: values,
                        spanGaps: false,
                        borderColor: 'rgba(196,181,253,0.8)',
                        backgroundColor: 'rgba(196,181,253,0.15)',
                        pointBackgroundColor: values.map(_pulseColor),
                        pointBorderColor: values.map(_pulseColor),
                        pointRadius: 4,
                        borderWidth: 2,
                    }]
                },
                options: {
                    responsive: true, maintainAspectRatio: true, aspectRatio: 1,
                    scales: { r: {
                        min: 0, max: 1,
                        ticks: { stepSize: 0.25, color: '#555', backdropColor: 'transparent', font: { size: 8 } },
                        grid: { color: 'rgba(255,255,255,0.06)' },
                        pointLabels: { color: '#aaa', font: { size: 9 } },
                    }},
                    plugins: { legend: { display: false } },
                }
            });
        }
    }

    window.addEventListener('dws:execution-stability', function (ev) {
        renderProprioceptivePulse(ev.detail);
    });

    function loadUnknownUnknowns() {
        var p = _abortableFetch('unknown-unknowns', apiBase + '/api/governance/unknown-unknowns');
        if (!p) return;
        p.then(function (r) { return r.ok ? r.json() : null; })
            .then(function (d) {
                if (d) {
                    renderWumingCard(d);
                    loadKgGateWeakStatus(d);
                    return;
                }
                loadKgGateWeakStatus(null);
            })
            .catch(function () { loadKgGateWeakStatus(null); });
    }

    function setKgBadge(id, text, title, tone) {
        var el = document.getElementById(id);
        if (!el) return;
        el.textContent = text;
        var toneValue = tone || 'muted';
        el.className = 'dws-kg-gate-badge dws-kg-gate-badge--' + toneValue;
        if (el.parentElement) {
            el.parentElement.classList.remove('dws-kg-gate-pill--ok', 'dws-kg-gate-pill--watch', 'dws-kg-gate-pill--alert', 'dws-kg-gate-pill--muted');
            el.parentElement.classList.add('dws-kg-gate-pill--' + toneValue);
        }
        if (title) el.parentElement && el.parentElement.setAttribute('title', title);
    }

    // ADR-0158: loadDws793EngineVitals now driven by metrics response
    function loadDws793FromMetrics(d) {
        var badge = document.getElementById('dws-793-engine-badge');
        var shape = d.shape || {};
        var summary = shape.summary || {};
        var conforms = shape.conforms === true;
        var edgeMissing = Number(summary.edge_missing_count || 0);
        var tone = conforms && edgeMissing === 0 ? 'ok' : 'alert';
        var bp = d.battle_perception || {};
        var bpText = bp.grade ? (' · 感知 ' + bp.grade + ' ' + (bp.skill_tree_score || 0) + '/4') : '';
        if (badge) {
            badge.textContent = conforms ? 'OK' : (edgeMissing ? (edgeMissing + '缺边') : '待检');
            badge.className = 'dws-kg-gate-badge dws-kg-gate-badge--' + tone;
        }
        var card = document.querySelector('.dws-793-engine-card');
        if (card) {
            card.classList.remove('dws-kg-gate-pill--ok', 'dws-kg-gate-pill--alert', 'dws-kg-gate-pill--muted');
            card.classList.add('dws-kg-gate-pill--' + tone);
            card.setAttribute('title', '793 引擎生命体征：' + (d.copy || (conforms ? '活体正常' : '需要巡检')) + bpText);
        }
    }

    // ADR-0158: Single /metrics request replaces two full-graph loads (detail=summary + engine-health/793)
    function loadKgGateWeakStatus(wuming) {
        /* 十七期 W10：发行包裁剪（SOP v0.2）后本函数全部写入目标均不可见——
         * 知识治理四门胶囊模板里 display:none、793 卡无宿主 id——
         * 还照发 metrics/usage 只会每 2 分钟两条 404 噪音。
         * 宿主存在性驱动：区块恢复可见（或 793 宿主出现）时请求自动复活，不删逻辑。 */
        var _cap = document.querySelector('.dws-kg-gate-capsule');
        var _visible = _cap && window.getComputedStyle(_cap).display !== 'none';
        if (!_visible && !document.getElementById('dws-793-engine-badge')) return;
        var mp = _abortableFetch('kg-metrics', apiBase + '/api/monitor/knowledge-governance/metrics');
        if (mp) {
            mp.then(function (r) { return r.ok ? r.json() : null; })
            .then(function (d) {
                if (!d) { loadDws793FromMetrics({}); return; }
                var counts = d.counts || {};
                var gov = d.governance || {};
                var fresh = d.freshness || {};
                var blind = wuming && wuming.blind_spot_issues ? Number(wuming.blind_spot_issues) : 0;
                var gap = Number(gov.gap_count || 0);
                var drift = Number(gov.approval_drift_count || 0);
                var nodeCount = Number(counts.node_count || 0);
                var freshStatus = String(fresh.status || 'unknown').toLowerCase();
                var freshTone = freshStatus === 'fresh' || freshStatus === 'ok' ? 'ok' : freshStatus === 'stale' ? 'watch' : 'muted';
                setKgBadge('dws-kg-badge-impact', blind > 0 ? (blind + '盲') : '待查', '影响未知：来自无明盲区探针，点击后输入焦点查询影响半径', blind > 0 ? 'watch' : 'muted');
                setKgBadge('dws-kg-badge-status', String(nodeCount || 0), '态势：KG 新鲜度=' + (fresh.status || 'unknown') + '，节点数=' + nodeCount, freshTone);
                setKgBadge('dws-kg-badge-governance', gap > 0 ? (gap + '缺') : 'OK', '守界：owner/lifecycle/711_checks 缺口数', gap > 0 ? 'alert' : 'ok');
                setKgBadge('dws-kg-badge-approval', drift > 0 ? (drift + '待') : 'OK', '审批：候选/机器建议态数量', drift > 0 ? 'watch' : 'ok');
                // 793 engine vitals from same metrics response (no second request)
                loadDws793FromMetrics(d);
            })
            .catch(function () { loadDws793FromMetrics({}); });
        }

        // KG 利用率 badge — 独立轻量请求（不涉及 KG 加载）
        var up = _abortableFetch('kg-usage', apiBase + '/api/monitor/knowledge-governance/usage?window=today');
        if (up) {
            up.then(function (r) { return r.ok ? r.json() : null; })
            .then(function (d) {
                if (!d) return;
                var total = (d.totals && d.totals.total_queries) || 0;
                var tone = d.health_status === 'active' ? 'ok' : d.health_status === 'low' ? 'watch' : 'muted';
                setKgBadge('dws-kg-badge-utilization', total > 0 ? String(total) : '未用',
                           '今日 ' + total + ' 次查询', tone);
            })
            .catch(function () {});
        }
    }

    function renderWumingCard(d) {
        var sec = document.getElementById('kf-wuming-section');
        if (!sec) return;
        sec.style.display = '';

        var drift = d.drift_issues || 0;
        var orphan = d.orphan_issues || 0;
        var blind = d.blind_spot_issues || 0;
        var idx = d.ignorance_index || 0;

        var elDrift = document.getElementById('kf-wm-drift');
        var elOrphan = document.getElementById('kf-wm-orphan');
        var elBlind = document.getElementById('kf-wm-blind');
        var elIndex = document.getElementById('kf-wm-index');
        var elTs = document.getElementById('kf-wuming-ts');
        var elEngines = document.getElementById('kf-wuming-engines');

        if (elDrift) elDrift.textContent = drift;
        if (elOrphan) elOrphan.textContent = orphan;
        if (elBlind) elBlind.textContent = blind;
        if (elIndex) elIndex.textContent = idx.toFixed(1);
        if (elTs && d.ts) {
            var ago = Math.round((Date.now() - new Date(d.ts).getTime()) / 60000);
            elTs.textContent = ago < 60 ? ago + '分钟前' : Math.round(ago / 60) + '小时前';
        }

        if (elEngines) {
            var engines = [
                { name: '交叉验真', status: d.cross_validation },
                { name: '孤儿探测', status: d.orphan_detection },
                { name: '盲区探针', status: d.blind_spot_probe },
            ];
            elEngines.innerHTML = engines.map(function (e) {
                var color = e.status === 'pass' ? '#4ade80' : e.status === 'warn' ? '#fbbf24' : e.status === 'fail' ? '#f87171' : '#94a3b8';
                return '<span style="color:' + color + ';">● ' + escapeHtml(e.name) + '</span>';
            }).join('');
        }
    }

    /* ── 批量轮询收敛 (ADR-0160 P2-3): 6 个独立 setInterval → 1 个统一 batch poll ── */
    if (window.SiqqisPoller) {
        SiqqisPoller.register('situation', function (data) { updateGauges(data); });
        SiqqisPoller.register('execution_stability', function (data) {
            executionStabilityCache = data || null;
            window.__dwsExecutionStability = executionStabilityCache;
            var pulse = data && data.embodied_posture && data.embodied_posture.proprioceptive_pulse;
            if (pulse) window.__lastKnownPulse = pulse;
            try { window.dispatchEvent(new CustomEvent('dws:execution-stability', { detail: executionStabilityCache })); } catch (e) {}
            loadPatrol();
        });
        SiqqisPoller.register('group_life', function (data) {
            window.__dwsGroupLifeObservability = data || null;
            renderGroupLifePanel(data || {});
            refreshAgentNameMap().then(function () {}).catch(function () {});
            try { window.dispatchEvent(new CustomEvent('dws:group-life-observability', { detail: data })); } catch (e) {}
        });
        SiqqisPoller.register('plan_digest', function (data) {
            window.__dwsPlanDigestSummary = data || null;
            try { window.dispatchEvent(new CustomEvent('dws:plan-digest-summary', { detail: data })); } catch (e) {}
            try { if (window.__orreryRefreshTooltip) window.__orreryRefreshTooltip(); } catch (e2) {}
        });
        SiqqisPoller.register('north_star', function (data) { renderNorthStar(data || { north_star: { state: 'degraded', reason: 'batch key 缺失' } }); });
        SiqqisPoller.register('big_dipper', function (data) { renderBigDipper(data || { stars: [] }); });
        SiqqisPoller.init({ interval: 30000 }); // 30s 统一轮询, 首次立即触发
    } else {
        // 降级: 独立轮询 (旧版兼容)
        loadStatus();
        loadExecutionStability();
        loadGroupLifeObservability();
        loadPlanDigestSummary();
        loadNorthStar();
        loadBigDipper();
        setInterval(loadStatus, 60000);
        setInterval(loadExecutionStability, 60000);
        setInterval(loadGroupLifeObservability, 60000);
        setInterval(loadPlanDigestSummary, 60000);
        setInterval(loadNorthStar, 60000);
        setInterval(loadBigDipper, 60000);
    }

    loadUnknownUnknowns();
    setInterval(loadUnknownUnknowns, 120000);
    setTimeout(loadPatrol, 1500);
    setInterval(loadPatrol, 120000);

    /* ── 巡检进度条控制 ── */
    var progressTimers = {};

    function startProgress(gaugeId, durationMs) {
        var el = document.getElementById('kf-p-' + gaugeId);
        if (!el) return;
        el.style.width = '0%';
        el.classList.add('active');
        var start = Date.now();
        if (progressTimers[gaugeId]) clearInterval(progressTimers[gaugeId]);
        progressTimers[gaugeId] = setInterval(function () {
            var elapsed = Date.now() - start;
            var pct = Math.min(100, (elapsed / durationMs) * 100);
            el.style.width = pct + '%';
            if (pct >= 100) {
                clearInterval(progressTimers[gaugeId]);
                delete progressTimers[gaugeId];
                el.classList.remove('active');
                setTimeout(function () { el.style.width = '0'; }, 600);
                loadStatus();
            }
        }, 50);
    }

    function stopProgress(gaugeId) {
        var el = document.getElementById('kf-p-' + gaugeId);
        if (!el) return;
        if (progressTimers[gaugeId]) {
            clearInterval(progressTimers[gaugeId]);
            delete progressTimers[gaugeId];
        }
        el.style.width = '100%';
        el.classList.remove('active');
        setTimeout(function () { el.style.width = '0'; }, 600);
        loadStatus();
    }

    var wsFanout = window.__dwsWsFanout;
    if (!wsFanout || typeof wsFanout !== 'object') {
        wsFanout = {
            _subscribers: [],
            subscribe: function (fn) {
                if (typeof fn !== 'function') return function () {};
                if (this._subscribers.indexOf(fn) === -1) this._subscribers.push(fn);
                return function () {
                    var idx = wsFanout._subscribers.indexOf(fn);
                    if (idx >= 0) wsFanout._subscribers.splice(idx, 1);
                };
            },
            emit: function (msg) {
                this._subscribers.slice().forEach(function (fn) {
                    try { fn(msg); } catch (e) { /* ignore */ }
                });
            }
        };
        window.__dwsWsFanout = wsFanout;
    }

    /* WebSocket — 接收巡检进度推送 */
    var wsUrl = buildWsUrl('/api/siqqis/ws');
    var _wsHealthUpdateThrottled = false;
    var _WS_HEALTH_UPDATE_COOLDOWN_MS = 30000;  // 30s 冷却，与后端推送周期对齐
    function connectWS() {
        try {
            var ws = new WebSocket(wsUrl);
            ws.onmessage = function (ev) {
                try {
                    var msg = JSON.parse(ev.data);
                    wsFanout.emit(msg);
                    if (msg.type === 'health_update') {
                        // ── P1-2 限流：30s 内不重复触发全量刷新 ──
                        if (_wsHealthUpdateThrottled) return;
                        _wsHealthUpdateThrottled = true;
                        setTimeout(function () { _wsHealthUpdateThrottled = false; }, _WS_HEALTH_UPDATE_COOLDOWN_MS);
                        // ── P1-2 分批：分3组 stagger 200ms，避免8请求同时发射 ──
                        loadStatus();
                        loadExecutionStability();
                        setTimeout(function () {
                            loadGroupLifeObservability();
                            loadPlanDigestSummary();
                            loadPatrol();
                        }, 200);
                        setTimeout(function () {
                            loadKernelEvents();
                            loadNorthStar();
                            loadBigDipper();
                        }, 400);
                        try {
                            window.dispatchEvent(new CustomEvent('dws:kernel-health-update'));
                        } catch (e) { /* ignore */ }
                    } else if (msg.type === 'inspect_start') {
                        startProgress(msg.gauge || 'score', msg.duration_ms || 5000);
                    } else if (msg.type === 'inspect_done') {
                        stopProgress(msg.gauge || 'score');
                    }
                } catch (e) { /* ignore */ }
            };
            ws.onclose = function () { setTimeout(connectWS, 10000); };
            ws.onerror = function () { ws.close(); };
        } catch (e) { /* WebSocket not available */ }
    }
    connectWS();

    window.__kernelFeed = {
        refresh: function () { loadStatus(); loadExecutionStability(); loadGroupLifeObservability(); loadPlanDigestSummary(); loadPatrol(); loadKernelEvents(); loadNorthStar(); loadBigDipper(); loadKgGateWeakStatus(null); },
        startProgress: startProgress,
        stopProgress: stopProgress
    };

    function initKernelFeedChrome() {
        /* 内核卡片「收件箱」表盘 → 点击弹窗：拉起已有收件箱管理器（_koToggleInbox 由 _partial_king_outbox.html 暴露） */
        var inboxVal = document.getElementById('kf-g-inbox');
        var inboxGauge = inboxVal ? inboxVal.closest('.kf-gauge') : null;
        if (inboxGauge) {
            inboxGauge.style.cursor = 'pointer';
            inboxGauge.title = '点击打开大王收件箱';
            inboxGauge.addEventListener('click', function () {
                if (typeof window._koToggleInbox === 'function') window._koToggleInbox();
            });
        }
        document.addEventListener('ko:unread-updated', function (ev) {
            if (inboxVal && ev && ev.detail) inboxVal.textContent = ev.detail.count;
        });

        var feed = document.getElementById('dws-kernel-feed');
        var hdr = document.getElementById('kf-kernel-header');
        if (hdr && feed) {
            hdr.addEventListener('click', function () {
                feed.classList.toggle('collapsed');
                var collapsed = feed.classList.contains('collapsed');
                hdr.setAttribute('aria-expanded', collapsed ? 'false' : 'true');
            });
            hdr.addEventListener('keydown', function (ev) {
                if (ev.key === 'Enter' || ev.key === ' ') {
                    ev.preventDefault();
                    hdr.click();
                }
            });
        }
        var toggle = document.getElementById('kf-kernel-details-toggle');
        var details = document.getElementById('kf-kernel-details');
        function setDetailsOpen(open) {
            if (!details || !toggle) return;
            details.hidden = !open;
            toggle.setAttribute('aria-expanded', open ? 'true' : 'false');
            toggle.textContent = open ? '详情 ▴' : '详情 ▾';
            try { localStorage.setItem(KF_DETAILS_STORAGE, open ? '1' : '0'); } catch (e) {}
        }
        if (toggle && details) {
            var startOpen = false;
            try { startOpen = localStorage.getItem(KF_DETAILS_STORAGE) === '1'; } catch (e2) {}
            setDetailsOpen(startOpen);
            toggle.addEventListener('click', function (e) {
                e.stopPropagation();
                setDetailsOpen(!!details.hidden);
            });
        }
        var metaBtn = document.getElementById('kf-kernel-events-meta-toggle');
        var metaWrap = document.getElementById('kf-kernel-events-meta');
        if (metaBtn && metaWrap) {
            metaBtn.addEventListener('click', function (e) {
                e.stopPropagation();
                metaWrap.hidden = !metaWrap.hidden;
                var shown = !metaWrap.hidden;
                metaBtn.setAttribute('aria-expanded', shown ? 'true' : 'false');
                metaBtn.textContent = shown ? '排障元数据 ▴' : '排障元数据 ▾';
            });
        }
    }
    initKernelFeedChrome();
    loadKernelEvents();

    /* SWR 初始数据注入 — 共 0ms 首显 */
    (function () {
        var swr = window.__DWS_SWR;
        if (!swr || !swr.has) return;
        var s = swr.get('situation');
        if (s) { updateGauges(s); }
        var ns = swr.get('north_star');
        if (ns) { renderNorthStar(ns); }
        var bd = swr.get('big_dipper');
        if (bd) { renderBigDipper(bd); }
        var gl = swr.get('group_life');
        if (gl) { renderGroupLifeL0(gl); }
        var es = swr.get('execution_stability');
        if (es) { executionStabilityCache = es; }
    })();
})();
