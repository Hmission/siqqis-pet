// kg_ask_panel.js — Extracted from settings_kg_page.js (ADR-0201)
// Ask panel rendering and interaction
// Closure deps bridged via window._kgShared
(function(window) {
    'use strict';
    var S = window._kgShared;

    function showKgLinkCheckResult(data) {
        var statusMap = { pass: '✅ 通过', warn: '⚠️ 警告', fail: '❌ 失败', error: '💥 错误' };
        var lines = ['链路检查结果: ' + (statusMap[data.status] || data.status), ''];
        (data.checks || []).forEach(function(c) {
            lines.push(statusMap[c.status] + ' ' + c.label + ': ' + c.detail + ' (' + c.count + ')');
        });
        if (data.summary) {
            lines.push('');
            lines.push('总节点: ' + data.summary.total_nodes + ' | 总边: ' + data.summary.total_edges);
            lines.push('通过: ' + data.summary.pass_count + ' | 警告: ' + data.summary.warn_count + ' | 失败: ' + data.summary.fail_count);
        }
        alert(lines.join('\\n'));
    }

    function renderActionList(actions, mode) {
        var escapeHtml = S.escapeHtml;
        var target = document.getElementById('kg-actions-body');
        if (!target) return;
        if (!actions || !actions.length) {
            target.innerHTML = '<div class="kg-evidence-line">暂无处理建议，可以继续观察。</div>';
            return;
        }
        var productLabels = {
            status: ['查看待处理知识', '更新知识网状态', '查看治理摘要'],
            impact: ['查看影响范围', '带入变更验收', '记录影响说明'],
            governance: ['补充负责人', '补充有效期', '预览处理结果'],
            approval: ['确认为有效知识', '标记待核实', '提交人工确认']
        };
        var labels = productLabels[mode] || productLabels.status;
        target.innerHTML = actions.slice(0, 3).map(function(action, idx) {
            return '<div class="kg-action"><b>' + escapeHtml(labels[idx] || labels[0]) + '</b><br>' +
                escapeHtml((action && action.audit_hint) ? '处理前会先预览结果，不会直接改动知识网。' : '处理前会先预览结果，不会直接改动知识网。') + '</div>';
        }).join('');
    }

    function renderFocus(focus) {
        var displayKnowledgeName = S.displayKnowledgeName, escapeHtml = S.escapeHtml, typeLabel = S.typeLabel;
        var target = document.getElementById('kg-focus-body');
        var relationTarget = document.getElementById('kg-relation-path-body');
        if (!target) return;
        if (!focus || !focus.id) {
            target.innerHTML = '<div class="kg-evidence-line">当前没有选中的知识点。</div>';
            if (relationTarget) relationTarget.innerHTML = '<div class="kg-evidence-line">当前没有关系路径。</div>';
            return;
        }
        var safeName = displayKnowledgeName(focus.label || focus.id, typeLabel(focus.type) + '知识点');
        target.innerHTML =
            '<div class="kg-evidence-line"><b>' + escapeHtml(safeName) + '</b> <span class="kg-chip">' + escapeHtml(typeLabel(focus.type)) + '</span></div>' +
            '<div class="kg-evidence-line">来源状态：已记录</div>' +
            '<div class="kg-chip-row">' +
            '<span class="kg-chip">上游 ' + ((focus.incoming || []).length) + '</span>' +
            '<span class="kg-chip">下游 ' + ((focus.outgoing || []).length) + '</span>' +
            '</div>';
        if (relationTarget) {
            relationTarget.innerHTML =
                '<div class="kg-evidence-line">上游关系：' + ((focus.incoming || []).length) + ' 条</div>' +
                '<div class="kg-evidence-line">下游关系：' + ((focus.outgoing || []).length) + ' 条</div>' +
                '<div class="kg-evidence-line">影响范围会随“查影响”动作刷新。</div>';
        }
    }

    function renderEvidence(data) {
        var checkLabel = S.checkLabel, confidenceLabel = S.confidenceLabel, displayKnowledgeName = S.displayKnowledgeName, escapeHtml = S.escapeHtml;
        var target = document.getElementById('kg-evidence-body');
        var sourceTarget = document.getElementById('kg-source-chain-body');
        var healthTarget = document.getElementById('kg-health-check-body');
        if (!target) return;
        var limits = (data.limits || []).map(function(x) { return '<span class="kg-chip">' + escapeHtml(displayKnowledgeName(x, '边界已记录')) + '</span>'; }).join('');
        var dims = (data['711_dim'] || []).map(function(x) { return '<span class="kg-chip">' + escapeHtml(checkLabel(x)) + '</span>'; }).join('');
        var basisCount = ((data.explain || {}).evidence_basis || []).length;
        target.innerHTML =
            '<div class="kg-evidence-line"><b>判断依据</b>：' + escapeHtml(displayKnowledgeName(data.why, '已生成治理判断')) + '</div>' +
            '<div class="kg-evidence-line"><b>可信度</b>：' + escapeHtml(confidenceLabel(data.confidence)) + '</div>' +
            '<div class="kg-evidence-line"><b>边界</b><div class="kg-chip-row">' + (limits || '<span class="kg-chip">无异常边界</span>') + '</div></div>';
        if (sourceTarget) {
            sourceTarget.innerHTML =
                '<div class="kg-evidence-line">来源链已接入：' + (basisCount || 0) + ' 类证据。</div>' +
                '<div class="kg-evidence-line">页面默认只展示摘要，不暴露后台路径。</div>';
        }
        if (healthTarget) {
            healthTarget.innerHTML =
                '<div class="kg-evidence-line">检查维度</div><div class="kg-chip-row">' + (dims || '<span class="kg-chip">待补检查项</span>') + '</div>' +
                '<div class="kg-evidence-line">三铁律：来源链、校验结果、责任记录必须齐备。</div>';
        }
    }

    function renderModeResult(data) {
        var countObject = S.countObject, escapeHtml = S.escapeHtml, renderModeResult = S.renderModeResult, renderWorkbenchSummary = S.renderWorkbenchSummary, stateLabel = S.stateLabel;
        var mode = data.mode || 'status';
        var label = (S.kgModeMeta[mode] && S.kgModeMeta[mode].label) || mode;
        document.querySelectorAll('[data-kg-gate-card]').forEach(function(btn) {
            btn.classList.toggle('active', btn.getAttribute('data-kg-gate-card') === mode);
        });
        var title = document.getElementById('kg-operational-title');
        var body = document.getElementById('kg-operational-body');
        if (title) title.textContent = mode === 'status' ? '优先处理' : label;
        var result = data.result || {};
        if (body) {
            if (mode === 'status') {
                body.innerHTML = '<div class="kg-evidence-line">知识点 ' + (result.node_count || 0) + ' · 关系 ' + (result.edge_count || 0) + '</div>' +
                    '<div class="kg-evidence-line">确认状态</div><div class="kg-chip-row">' +
                    Object.keys(result.activation_state_counts || {}).map(function(k) { return '<span class="kg-chip">' + escapeHtml(stateLabel(k)) + ' ' + result.activation_state_counts[k] + '</span>'; }).join('') +
                    '</div>';
            } else if (mode === 'impact') {
                body.innerHTML = '<div class="kg-evidence-line">查询对象：' + escapeHtml(result.root || '—') + '</div>' +
                    '<div class="kg-evidence-line">可能影响：<b>' + (result.total_affected || 0) + '</b> 个知识点</div>';
            } else if (mode === 'governance') {
                body.innerHTML = '<div class="kg-evidence-line">待补信息：<b>' + (result.gap_count || 0) + '</b></div>' +
                    (result.gaps || []).slice(0, 8).map(function(g, idx) { return '<div class="kg-evidence-line">· 知识项 ' + (idx + 1) + ' <span class="kg-chip">需要补充</span></div>'; }).join('');
            } else if (mode === 'approval') {
                body.innerHTML = '<div class="kg-evidence-line">确认状态</div><div class="kg-chip-row">' +
                    Object.keys(result.approval_counts || {}).map(function(k) { return '<span class="kg-chip">' + escapeHtml(stateLabel(k)) + ' ' + result.approval_counts[k] + '</span>'; }).join('') +
                    '</div><div class="kg-evidence-line">最终确认仍需要人工审校。</div>';
            }
        }
        renderActionList(data.recommended_next_actions || [], mode);
        renderFocus(data.focus || {});
        renderEvidence(data);
        var output = document.getElementById('kg-mode-output');
        if (output) {
            output.textContent = label + '已完成：请查看优先处理、来源链、健康检查和处理动作。';
        }
        if (data.governance_backlog) S.kgGovernanceBacklog = data.governance_backlog;
        if (data.graph_truth) S.kgGraphTruth = data.graph_truth;
        if (data.freshness) renderWorkbenchSummary({
            node_count: (data.source || {}).node_count,
            edge_count: (data.source || {}).edge_count,
            governance_gap_count: result.gap_count,
            approval_drift_count: countObject(result.approval_counts || {}),
            activation_state_counts: result.activation_state_counts || result.approval_counts || {}
        }, data.freshness, S.kgGovernanceBacklog, S.kgGraphTruth);
    }

    function hideKgAskEmpty() {
        var hideKgAskEmpty = S.hideKgAskEmpty;
        var empty = document.getElementById('kg-ask-empty');
        if (empty) empty.hidden = true;
    }

    /** 移除「思考中…」加载提示条 */
    function removeKgAskThinking() {
        var log = document.getElementById('kg-ask-log');
        if (!log) return;
        var thinking = log.querySelector('.kg-ask-msg.assistant-thinking');
        if (thinking) thinking.remove();
    }

    function appendKgAskMessage(kind, html) {
        var appendKgAskMessage = S.appendKgAskMessage, hideKgAskEmpty = S.hideKgAskEmpty;
        var log = document.getElementById('kg-ask-log');
        if (!log) return;
        if (kind !== 'preview') {
            var preview = document.getElementById('kg-ask-orbit-preview');
            if (preview) preview.remove();
            S.kgOrbitAskPreview = null;
        }
        hideKgAskEmpty();
        var row = document.createElement('div');
        row.className = 'kg-ask-msg ' + (kind || 'assistant');
        row.innerHTML = html;
        log.appendChild(row);
        log.scrollTop = log.scrollHeight;
    }

    function askCardHtml(card) {
        var displayKnowledgeName = S.displayKnowledgeName, escapeHtml = S.escapeHtml;
        var items = (card.items || []).map(function(item) {
            return '<li>' + escapeHtml(item) + '</li>';
        }).join('');
        var chips = (card.chips || []).map(function(item) {
            return '<span class="kg-chip">' + escapeHtml(displayKnowledgeName(item, '状态')) + '</span>';
        }).join('');
        return '<div class="kg-ask-card-title">' + escapeHtml(card.title || '问谱卡') + '</div>' +
            '<div>' + escapeHtml(card.body || '') + '</div>' +
            (chips ? '<div class="kg-chip-row">' + chips + '</div>' : '') +
            (items ? '<ul class="kg-ask-card-list">' + items + '</ul>' : '');
    }

    function renderKgAskActions(actions) {
        var escapeHtml = S.escapeHtml;
        if (!actions || !actions.length) return '';
        return '<div class="kg-ask-actions">' + actions.map(function(action) {
            var actionId = action.id || action.mode || 'status';
            var isExport = actionId === 'kg.ask.source_chain' || actionId === 'kg.ask.export_doc';
            return '<button class="s-btn' + (isExport ? ' kg-export-btn' : '') + '" type="button" data-kg-ask-action="' + escapeHtml(action.mode || 'status') + '" data-kg-ask-action-id="' + escapeHtml(actionId) + '" data-kg-ask-action-label="' + escapeHtml(action.label || '看状态') + '">' + escapeHtml(action.label || '看状态') + '</button>';
        }).join('') + '</div>';
    }

    function renderKgAskCanvasMeta(data) {
        var escapeHtml = S.escapeHtml;
        var lens = data.lens || {};
        var strategy = lens.render_strategy || {};
        var visual = data.visual_state || {};
        var pack = data.candidate_action_package || {};
        var review = pack.human_review_entry || {};
        var layoutPlan = lens.layout_plan || {};
        var bridge = data.siqqis_bridge || {};
        var metrics = (data.quality_metrics || {}).metrics || {};
        var release = data.release_readiness || {};
        var library = (data.lens_library || []).slice(0, 9);
        if (!lens.id && !strategy.backend && !pack.schema) return '';
        var blocked = (visual.blocked_actions || []).map(function(item) {
            return '<span class="kg-chip warn">' + escapeHtml(item) + '</span>';
        }).join('');
        var lensChips = library.map(function(item) {
            var active = item.id === lens.id ? ' kg-chip' : ' kg-chip';
            return '<span class="' + active + '">' + escapeHtml(item.title || item.id) + '</span>';
        }).join('');
        return '<div class="kg-ask-msg assistant">' +
            '<div class="kg-ask-card-title">画布视角</div>' +
            '<div class="kg-evidence-line">当前视角：' + escapeHtml(lens.title || '问谱视角') + '</div>' +
            '<div class="kg-evidence-line">选择原因：' + escapeHtml(lens.reason || '由问题意图决定') + '</div>' +
            '<div class="kg-evidence-line">推荐画布：' + escapeHtml(strategy.backend || 'svg_dom_overlay') + ' · ' + escapeHtml(strategy.dimension || '2d') + '</div>' +
            '<div class="kg-evidence-line">布局计划：' + escapeHtml((layoutPlan.layout || lens.layout || 'semantic_focus') + ' · ' + ((layoutPlan.lanes || []).slice(0, 3).join(' / ') || '语义聚焦')) + '</div>' +
            '<div class="kg-evidence-line">动作包：' + (pack.writes === false ? '只预览，不写入知识事实' : '需要复核写入边界') + '</div>' +
            '<div class="kg-evidence-line">人审包：' + escapeHtml((review.queue || 'knowledge_governance_review') + ' · ' + (review.state || 'pending')) + '</div>' +
            '<div class="kg-evidence-line">硅炁下钻：' + escapeHtml(bridge.deep_link || '/settings/kg') + '</div>' +
            '<div class="kg-evidence-line">发布门：' + escapeHtml(release.overall || 'candidate_ready') + ' · 安全 ' + escapeHtml(((metrics.governance_safety || {}).status) || 'pass') + '</div>' +
            (lensChips ? '<div class="kg-evidence-line">可切视角</div><div class="kg-chip-row">' + lensChips + '</div>' : '') +
            (blocked ? '<div class="kg-chip-row">' + blocked + '</div>' : '') +
            '</div>';
    }

    /* L2 诊断卡片：消费后端 diagnosis_level / human_loop_required / governance_evaluator / quality_metrics / release_readiness */
    function renderKgAskDiagnosisCard(data) {
        var escapeHtml = S.escapeHtml;
        var evaluator = data.governance_evaluator || {};
        var metrics = (data.quality_metrics || {}).metrics || {};
        var release = data.release_readiness || {};
        var humanLoop = data.human_loop_required;
        var diagLevel = data.diagnosis_level;
        if (!humanLoop && evaluator.score == null && !release.overall && !Object.keys(metrics).length && !diagLevel) return '';
        var diagLabelMap = { L1: 'L1 正常', L2: 'L2 深度诊断', L3: 'L3 沙盒' };
        var diagColorMap = { L1: 'var(--kg-ok, #4caf50)', L2: 'var(--kg-note, #ff9800)', L3: 'var(--kg-accent, #5f55d6)' };
        var html = '<div class="kg-ask-card-title">诊断报告' + (diagLevel ? ' <span style="font-size:11px;color:' + (diagColorMap[diagLevel] || 'var(--kg-sub)') + '">' + escapeHtml(diagLabelMap[diagLevel] || diagLevel) + '</span>' : '') + '</div>';
        if (humanLoop) {
            html += '<div class="kg-evidence-line" style="color:var(--kg-warn, #f44336);font-weight:600;">⚠ 本轮回答需要人工复核，不可直接写入</div>';
        }
        if (evaluator.score != null) {
            var sc = Number(evaluator.score);
            var scoreColor = sc >= 80 ? 'var(--kg-ok, #4caf50)' : sc >= 60 ? 'var(--kg-note, #ff9800)' : 'var(--kg-warn, #f44336)';
            html += '<div class="kg-evidence-line">治理评分：<b style="color:' + scoreColor + '">' + escapeHtml(String(sc)) + '</b>' + (evaluator.level ? ' <span class="kg-chip">' + escapeHtml(String(evaluator.level)) + '</span>' : '') + '</div>';
        }
        var m = [];
        if (metrics.governance_safety) m.push('安全：' + escapeHtml(typeof metrics.governance_safety === 'string' ? metrics.governance_safety : (metrics.governance_safety.status || '—')));
        if (metrics.evidence_depth) m.push('证据深度：' + escapeHtml(typeof metrics.evidence_depth === 'string' ? metrics.evidence_depth : (metrics.evidence_depth.status || '—')));
        if (metrics.action_confidence) m.push('动作可信：' + escapeHtml(typeof metrics.action_confidence === 'string' ? metrics.action_confidence : (metrics.action_confidence.status || '—')));
        if (m.length) html += '<div class="kg-evidence-line">' + m.join(' · ') + '</div>';
        if (release.overall) {
            html += '<div class="kg-evidence-line">发布就绪：<span class="kg-chip">' + escapeHtml(String(release.overall)) + '</span></div>';
        }
        return html;
    }

    function renderKgAskGovernanceBacklog(data) {
        var escapeHtml = S.escapeHtml;
        var backlog = data.governance_backlog || S.kgGovernanceBacklog || {};
        var truth = data.graph_truth || S.kgGraphTruth || {};
        var counts = backlog.counts || {};
        if (!backlog.schema && !truth.schema) return '';
        return '<div class="kg-ask-msg assistant">' +
            '<div class="kg-ask-card-title">治理追账</div>' +
            '<div class="kg-evidence-line">节点元数据样本：' + escapeHtml(counts.kg_node_governance_gap_sample == null ? '—' : counts.kg_node_governance_gap_sample) + '</div>' +
            '<div class="kg-evidence-line">未观测能力：' + escapeHtml(counts.capabilities_without_observability == null ? '—' : counts.capabilities_without_observability) + '</div>' +
            '<div class="kg-evidence-line">星图漂移：' + escapeHtml(counts.starmap_total_drifts == null ? '—' : counts.starmap_total_drifts) + '</div>' +
            '<div class="kg-evidence-line">提醒数：' + escapeHtml(counts.backlog_total == null ? '—' : counts.backlog_total) + '，不作为独立归零目标。</div>' +
            '<div class="kg-evidence-line">' + (truth.degraded ? '主图需要更新，回答先按追账视角处理。' : '主图已连接，回答可回到画布与星图。') + '</div>' +
            '</div>';
    }

    function applyKgAskGraphFocus(graph, lensId) {
        var kgAskFocusEdgeKeys = S.kgAskFocusEdgeKeys, kgAskFocusNodeIds = S.kgAskFocusNodeIds, kgMapData = S.kgMapData, renderKgDrawer = S.renderKgDrawer, renderKgMap = S.renderKgMap;
        S.kgAskFocusNodeIds = new Set((graph && graph.focus_node_ids) || []);
        S.kgAskFocusEdgeKeys = new Set(((graph && graph.focus_edges) || []).map(function(edge) {
            return edge.source + '>' + edge.target;
        }));
        S.kgAskLensId = lensId || 'atom_semantic';
        var mapEl = document.getElementById('kg-map-canvas') || document.getElementById('kg-map-container');
        if (mapEl) mapEl.setAttribute('data-kg-lens', S.kgAskLensId);
        // 桥接问谱透镜 → 画布透镜，使 renderKgMap 中 KgViewSwitcher.applyLens 生效
        if (typeof kgViewLensId !== 'undefined') {
            kgViewLensId = S.kgAskLensId;
            if (window.KgViewSwitcher && window.KgViewSwitcher.saveLensPreference) {
                try { window.KgViewSwitcher.saveLensPreference(S.kgAskLensId); } catch (_) {}
            }
        }
        var nextFocus = (S.kgMapData.nodes || []).find(function(node) {
            return S.kgAskFocusNodeIds.has(node.id);
        });
        if (nextFocus) {
            S.kgMapFocus = nextFocus;
            renderKgDrawer(nextFocus);
        }
        renderKgMap(false);
    }

    function renderKgAskResponse(data) {
        var appendKgAskMessage = S.appendKgAskMessage, renderKgDrawer = S.renderKgDrawer, escapeHtml = S.escapeHtml;
        var cards = data.cards || [];
        // L3: 优先渲染 LLM 回答（带来源徽标）
        var llmHtml = '';
        if (data.llm_answer && data.llm_answer.text) {
            var badgeClass = data.llm_answer.degraded ? 'kg-source-badge degraded' : 'kg-source-badge';
            var badgeText = data.llm_answer.degraded ? 'LLM 回答（已降级）' : 'LLM 回答';
            llmHtml = '<div class="kg-llm-answer-block">' +
                '<span class="' + badgeClass + '">' + badgeText + '</span>' +
                '<div class="kg-llm-answer-text">' + escapeHtml(data.llm_answer.text) + '</div>' +
                (data.llm_answer.model ? '<span class="kg-llm-model">模型：' + escapeHtml(data.llm_answer.model) + '</span>' : '') +
                '</div>';
        } else {
            llmHtml = '<div class="kg-degraded-notice">图谱回答（LLM 不可用，已降级到模板）</div>';
        }
        var html = llmHtml + cards.map(askCardHtml).join('<hr style="border:none;border-top:1px solid var(--kg-line);margin:8px 0;">');
        html += renderKgAskCanvasMeta(data);
        html += renderKgAskGovernanceBacklog(data);
        html += renderKgAskActions(data.actions || []);
        appendKgAskMessage('assistant', html || '<div>问谱已完成。</div>');
        // L2 诊断卡单独渲染，独立于主回答
        var diagnosisHtml = renderKgAskDiagnosisCard(data);
        if (diagnosisHtml) {
            appendKgAskMessage('assistant-diagnosis', diagnosisHtml);
        }
        applyKgAskGraphFocus(data.graph || {}, (data.lens || {}).id || 'atom_semantic');
        if (data.focus) renderKgDrawer(data.focus);
        var modeOutput = document.getElementById('kg-mode-output');
        if (modeOutput) modeOutput.textContent = '问谱已完成：主画布已高亮相关子图，治理抽屉已同步。';
    }

    /* M6 Cursor SDK 问谱桥接 + 道路领域路由（WAVE-F 2026-07-18）
     * SDK 可用时走 window.__cursor_sdk.Agent.prompt 或 /api/cursor-sdk-proxy 流式接口；
     * SDK 不可用时自动 fallback：
     *   - 道路KG领域 (/archive/road/kg) → /api/road/kg/ask
     *   - 其他（系统KG/文保KG）→ /api/monitor/knowledge-governance/ask
     */
    var KG_SDK_ENABLED = false; // V6 强制禁用SDK直连，统一走 cursor-sdk-proxy 清洁路径

    var _kgRoadAskBase = (window.API_BASE || '') + '/api/road/kg/ask';
    function _isRoadKgDomain() {
        return (window.__KG_DEMO_DATA_SRC__ === 'road') ||
               (window.location.pathname.indexOf('/archive/road/kg') === 0);
    }

    function _kgSdkDetect() {
        // V6: 禁用SDK直连 — SDK响应不经过 _body.py 清洗，会泄漏治理术语
        // 统一走 /api/monitor/knowledge-governance/cursor-sdk-proxy（三层加固：输入过滤+提示词硬化+输出清洗）
        KG_SDK_ENABLED = false;
    }

    /* 向最后一条 assistant 消息追加流式文本块 */
    function appendKgAskMessageChunk(kind, text) {
        var appendKgAskMessage = S.appendKgAskMessage;
        var log = document.getElementById('kg-ask-log');
        if (!log) return;
        var last = log.querySelector('.kg-ask-msg.' + kind + ':last-child');
        if (!last) {
            appendKgAskMessage(kind, '');
            last = log.querySelector('.kg-ask-msg.' + kind + ':last-child');
        }
        if (last) {
            last.textContent += text;
            log.scrollTop = log.scrollHeight;
        }
    }

    /* 构建送入 Cursor SDK 的 prompt 前缀 */
    function buildKgAskPrompt(question, sliceCtx) {
        var nodes = (sliceCtx.nodes || []).slice(0, 20);
        var nodeList = nodes.map(function(n) {
            return (n.id || '') + ' [' + (n.type || n.semantic_type || '') + '] ' + (n.label || n.name || '');
        }).join('\n');
        return '你是知识图谱分析助手。当前切面：' + (sliceCtx.title || '全图') + '\n' +
            '节点样本（前20）：\n' + nodeList + '\n\n' +
            '用户问题：' + question;
    }

    /* M6 SDK 桥接主函数：SDK → proxy → fallback */
    async function kgSdkAsk(question) {
        var escapeHtml = S.escapeHtml;
        _kgSdkDetect();
        var seq = ++S.kgAskSeq;
        var sliceCtx = {
            title: (S.kgCurrentSlice && S.kgCurrentSlice.title) || '全图',
            nodes: (S.kgMapData && S.kgMapData.nodes) || [],
            edges: (S.kgMapData && S.kgMapData.edges) || [],
            sliceId: S.kgCurrentSlice && S.kgCurrentSlice.id
        };
        if (KG_SDK_ENABLED) {
            try {
                var prompt = buildKgAskPrompt(question, sliceCtx);
                appendKgAskMessage('assistant-sdk', '');
                var run = await window.__cursor_sdk.Agent.prompt(prompt);
                for await (var chunk of run.stream()) {
                    if (seq !== S.kgAskSeq) return;
                    appendKgAskMessageChunk('assistant-sdk', chunk.text || '');
                }
                return;
            } catch (sdkErr) {
                console.warn('[KG M6] SDK ask failed, trying proxy:', sdkErr);
            }
        }
        /* 道路KG领域优先路由 → /api/road/kg/ask (联合问谱推理) */
        if (_isRoadKgDomain()) {
            // 构建选中节点完整上下文
            var selectedNodes = [];
            if (S.kgMapSelectedIds && S.kgMapSelectedIds.size > 0) {
                S.kgMapSelectedIds.forEach(function(nid) {
                    var node = (S.kgMapData && S.kgMapData.nodes || []).find(function(n) { return n.id === nid; });
                    if (node) selectedNodes.push(node);
                });
            } else if (S.kgMapFocus && S.kgMapFocus.id) {
                selectedNodes.push(S.kgMapFocus);
            }
            if (window.__KG_DEMO__ && window.__KG_DEMO__.nodeMap) {
                selectedNodes = selectedNodes.map(function(n) {
                    var enriched = window.__KG_DEMO__.nodeMap[n.id];
                    if (enriched) {
                        for (var k in enriched) {
                            if (k.indexOf('_') === 0 || k === 'data' || k === 'style') {
                                n[k] = enriched[k];
                            }
                        }
                    }
                    return n;
                });
            }

            var roadRes = await fetch(S.apiBase + '/api/road/kg/ask', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    question: question,
                    selected_node_ids: Array.from(S.kgMapSelectedIds).map(function(n) { return typeof n === 'string' ? n : n.id; }),
                    context: {
                        title: sliceCtx.title,
                        sliceId: sliceCtx.sliceId,
                        nodes: selectedNodes.length > 0 ? selectedNodes : sliceCtx.nodes.slice(0, 30)
                    }
                })
            });
            if (roadRes.ok) {
                var roadData = await roadRes.json();
                if (seq !== S.kgAskSeq) return;
                if (roadData.ok !== false && (roadData.text || roadData.llm_answer)) {
                    var response = {
                        llm_answer: roadData.llm_answer || { text: roadData.text || '', model: 'doubao', degraded: false },
                        cards: roadData.cards || [],
                        actions: roadData.actions || [],
                        graph: roadData.graph || {},
                        lens: roadData.lens || { id: 'atom_semantic', title: '联合推理视角' },
                        governance_backlog: roadData.governance_backlog || {},
                        graph_truth: roadData.graph_truth || {},
                        diagnosis_level: roadData.diagnosis_level || 'L2'
                    };
                    renderKgAskResponse(response);
                    return;
                }
                var fallbackText = roadData.text || roadData.detail || '（未获取到有效回答）';
                var badge = '<span class="kg-source-badge degraded">道路KG回答</span>';
                appendKgAskMessage('assistant', badge + '<div class="kg-llm-answer-text">' + escapeHtml(fallbackText) + '</div>');
                return;
            }
            // 道路API不可用 → 直接返回友好提示，不降级到治理域
            var msg = '道路问谱推理服务暂未启动。\n\n请以管理员身份运行:\n  sc stop onetake-archive-server\n  sc start onetake-archive-server\n\n重启后即可使用自由文本联合问谱推理。';
            appendKgAskMessage('assistant', '<span class="kg-source-badge degraded">服务未就绪</span><div class="kg-llm-answer-text">' + escapeHtml(msg).replace(/\n/g,'<br>') + '</div>');
            return;
        }

        /* 尝试 /api/monitor/knowledge-governance/cursor-sdk-proxy（流式 SSE） */
        try {
            var proxyRes = await fetch(S.apiBase + '/api/monitor/knowledge-governance/cursor-sdk-proxy', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    question: question,
                    context: {
                        title: sliceCtx.title,
                        sliceId: sliceCtx.sliceId,
                        nodes: sliceCtx.nodes.slice(0, 30)
                    }
                })
            });
            if (proxyRes.ok) {
                if (seq !== S.kgAskSeq) return;
                var proxyData = await proxyRes.json();
                if (proxyData.text) {
                    /* L3: 显示来源徽标（llm_direct→LLM回答，其他→代理回答） */
                    var badge = proxyData.source === 'llm_direct'
                        ? '<span class="kg-source-badge">LLM 回答</span>'
                        : '<span class="kg-source-badge proxy">代理回答</span>';
                    appendKgAskMessage('assistant', badge + '<div class="kg-llm-answer-text">' + escapeHtml(proxyData.text) + '</div>');
                    return;
                }
            }
        } catch (proxyErr) {
            console.warn('[KG M6] proxy ask failed, using fallback:', proxyErr);
        }
        /* fallback: 现有 /api/monitor/knowledge-governance/ask */
        var res = await fetch(S.apiBase + '/api/monitor/knowledge-governance/ask', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                question: question,
                scope: 'settings',
                selected_node_id: S.kgMapFocus && S.kgMapFocus.id,
                selected_node_ids: Array.from(S.kgMapSelectedIds).map(function(n) { return typeof n === 'string' ? n : n.id; }),
                current_slice: S.kgCurrentSlice,
                filter: S.kgMapFilter,
                depth: 2
            })
        });
        if (!res.ok) throw new Error('问谱失败');
        var data = await res.json();
        if (seq !== S.kgAskSeq) return;
        renderKgAskResponse(data);
    }

    /* 导出动作：来源链包 / 知识文档 */
    async function handleKgAskExport(actionId, focusId) {
        var escapeHtml = S.escapeHtml;
        focusId = focusId || (S.kgMapFocus && S.kgMapFocus.id) || '';
        var endpoint = '';
        var label = '';
        if (actionId === 'kg.ask.source_chain') {
            endpoint = '/api/monitor/knowledge-governance/export-source-chain';
            label = '来源链包';
        } else if (actionId === 'kg.ask.export_doc') {
            endpoint = '/api/monitor/knowledge-governance/export-doc';
            label = '知识文档';
        } else {
            return;
        }
        appendKgAskMessage('assistant', '<div class="kg-ask-card-title">导出中</div><div>正在准备' + escapeHtml(label) + '…</div>');
        try {
            var url = S.apiBase + endpoint + '?focus_id=' + encodeURIComponent(focusId);
            var res = await fetch(url);
            if (!res.ok) throw new Error('导出失败（HTTP ' + res.status + '）');
            var blob = await res.blob();
            var downloadUrl = URL.createObjectURL(blob);
            var a = document.createElement('a');
            a.href = downloadUrl;
            a.download = label.replace(/[^\\u4e00-\\u9fa5\\w]/g, '_') + '_' + (focusId || 'export') + '.json';
            document.body.appendChild(a);
            a.click();
            document.body.removeChild(a);
            setTimeout(function() { URL.revokeObjectURL(downloadUrl); }, 1000);
            appendKgAskMessage('assistant', '<div class="kg-ask-card-title">导出完成</div><div>' + escapeHtml(label) + '已下载。</div>');
        } catch (e) {
            appendKgAskMessage('assistant', '<div class="kg-ask-card-title">导出失败</div><div>' + escapeHtml(e.message || '请稍后再试') + '</div>');
        }
    }

    async function submitKgAsk(promptText) {
        var escapeHtml = S.escapeHtml;
        var input = document.getElementById('kg-ask-input');
        var question = (promptText || (input && input.value) || '').trim();
        if (!question) return;
        if (input) input.value = '';
        appendKgAskMessage('user', escapeHtml(question));
        var seq = ++S.kgAskSeq;
        appendKgAskMessage('assistant-thinking', '<div class="kg-ask-card-title">思考中…</div>');
        try {
            await kgSdkAsk(question);
            // 回答完成后移除思考中提示
            removeKgAskThinking();
        } catch (e) {
            removeKgAskThinking();
            appendKgAskMessage('assistant', '<div class="kg-ask-card-title">问谱暂不可用</div><div>' + escapeHtml(e.message || '请稍后再试') + '</div>');
        }
    }

    function bindKgAskPanel() {
        var bindKgCubeClickTargets = S.bindKgCubeClickTargets, copyKgSliceLink = S.copyKgSliceLink, displayKnowledgeName = S.displayKnowledgeName, enterKgNodeSlice = S.enterKgNodeSlice, enterKgPathSlice = S.enterKgPathSlice, favoriteKgSlice = S.favoriteKgSlice, handlePanoramaCubeSlice = S.handlePanoramaCubeSlice, kgFindNode = S.kgFindNode, openKgGovernanceQueue = S.openKgGovernanceQueue, openKgPinnedSlice = S.openKgPinnedSlice, openKgSliceInNewCanvas = S.openKgSliceInNewCanvas, pinKgSlice = S.pinKgSlice, renderKgMap = S.renderKgMap;
        var form = document.getElementById('kg-ask-form');
        var input = document.getElementById('kg-ask-input');
        var clear = document.getElementById('kg-ask-clear');
        if (form && form.dataset.bound !== '1') {
            form.dataset.bound = '1';
            form.addEventListener('submit', function(event) {
                event.preventDefault();
                submitKgAsk();
            });
        }

        if (input && input.dataset.bound !== '1') {
            input.dataset.bound = '1';
            input.addEventListener('keydown', function(event) {
                if (event.key === 'Enter' && !event.shiftKey) {
                    event.preventDefault();
                    submitKgAsk();
                }
            });
        }
        if (clear && clear.dataset.bound !== '1') {
            clear.dataset.bound = '1';
            clear.addEventListener('click', function() {
                var log = document.getElementById('kg-ask-log');
                var empty = document.getElementById('kg-ask-empty');
                S.kgAskFocusNodeIds = new Set();
                S.kgAskFocusEdgeKeys = new Set();
                if (log && empty) {
                    log.innerHTML = '';
                    empty.hidden = false;
                    log.appendChild(empty);
                }
                renderKgMap(false);
            });
        }
        document.querySelectorAll('[data-kg-ask-prompt]').forEach(function(btn) {
            if (btn.dataset.bound === '1') return;
            btn.dataset.bound = '1';
            btn.addEventListener('click', function() {
                submitKgAsk(btn.getAttribute('data-kg-ask-prompt') || '');
            });
        });
        if (document.body && document.body.dataset.kgAskActionBound !== '1') {
            document.body.dataset.kgAskActionBound = '1';
            document.addEventListener('click', function(event) {
                var driverAction = event.target && event.target.closest ? event.target.closest('[data-kg-community-driver-action]') : null;
                if (driverAction) {
                    submitKgAsk(driverAction.getAttribute('data-kg-community-prompt') || '');
                    return;
                }
                var communityQueue = event.target && event.target.closest ? event.target.closest('[data-kg-community-open-queue]') : null;
                if (communityQueue) {
                    openKgGovernanceQueue(communityQueue.getAttribute('data-kg-community-open-queue') || 'community:all');
                    return;
                }
                var pinnedSlice = event.target && event.target.closest ? event.target.closest('[data-kg-open-pinned-slice]') : null;
                if (pinnedSlice) {
                    openKgPinnedSlice(pinnedSlice.getAttribute('data-kg-open-pinned-slice') || '');
                    return;
                }
                var sliceAction = event.target && event.target.closest ? event.target.closest('[data-kg-slice-action]') : null;
                if (sliceAction) {
                    var sliceMode = sliceAction.getAttribute('data-kg-slice-action') || '';
                    if (sliceMode === 'pin') pinKgSlice();
                    if (sliceMode === 'favorite') favoriteKgSlice();
                    if (sliceMode === 'ask') submitKgAsk('解释当前切面：' + ((S.kgCurrentSlice && S.kgCurrentSlice.title) || '全景切面'));
                    if (sliceMode === 'path') {
                        enterKgPathSlice();
                        submitKgAsk('测当前切面的关系路径和证据链：' + ((S.kgCurrentSlice && S.kgCurrentSlice.title) || '全景切面'));
                    }
                    if (sliceMode === 'street') {
                        var streetNode = S.kgCurrentSlice && (S.kgCurrentSlice.nodes || [])[0];
                        if (!streetNode && S.kgCurrentSlice && S.kgCurrentSlice.nodeIds && S.kgCurrentSlice.nodeIds[0]) streetNode = kgFindNode(S.kgCurrentSlice.nodeIds[0]);
                        if (streetNode) enterKgNodeSlice(streetNode, { reason: '已把当前切面切换为节点街景邻域。' });
                        submitKgAsk('进入节点街景视角，解释当前切面的上下游邻域：' + ((S.kgCurrentSlice && S.kgCurrentSlice.title) || '全景切面'));
                    }
                    if (sliceMode === 'copy-link') copyKgSliceLink();
                    if (sliceMode === 'open-canvas') openKgSliceInNewCanvas();
                    return;
                }
                var breadcrumbReset = event.target && event.target.closest ? event.target.closest('[data-kg-cube-breadcrumb-reset]') : null;
                if (breadcrumbReset) {
                    handlePanoramaCubeSlice('all');
                    return;
                }
                // ADR-0050 P66 · 删除 document.body 全局 [data-kg-cube-slice] 兜底 listener
                // 元素级 listener (bindKgCubeClickTargets) 已覆盖；全局兜底是潜在 bug 源（任何路径单击都会触发 handlePanoramaCubeSlice 下钻）
                var cubeReset = event.target && event.target.closest ? event.target.closest('[data-kg-panorama-reset]') : null;
                if (cubeReset) {
                    handlePanoramaCubeSlice('all');
                    return;
                }
                // 导出动作拦截（来源链包 / 知识文档）
                var exportAction = event.target && event.target.closest ? event.target.closest('[data-kg-ask-action-id="kg.ask.source_chain"],[data-kg-ask-action-id="kg.ask.export_doc"]') : null;
                if (exportAction) {
                    handleKgAskExport(exportAction.getAttribute('data-kg-ask-action-id') || '');
                    return;
                }
                var action = event.target && event.target.closest ? event.target.closest('[data-kg-ask-action]') : null;
                if (!action) return;
                var mode = action.getAttribute('data-kg-ask-action') || 'status';
                var select = document.getElementById('kg-mode-select');
                var queryInput = document.getElementById('kg-mode-query');
                if (!select) {
                    submitKgAsk(action.getAttribute('data-kg-ask-action-label') || mode);
                    return;
                }
                if (select) select.value = mode;
                if (queryInput && S.kgMapFocus) queryInput.value = displayKnowledgeName(S.kgMapFocus.label, '');
                window.runKgMode();
            });
        }
    }

    // Public API
    window.KgAskPanel = {
        showKgLinkCheckResult: showKgLinkCheckResult,
        renderModeResult: renderModeResult,
        hideKgAskEmpty: hideKgAskEmpty,
        appendKgAskMessage: appendKgAskMessage,
        submitKgAsk: submitKgAsk,
        bindKgAskPanel: bindKgAskPanel,
        handleKgAskExport: handleKgAskExport,
        applyKgAskGraphFocus: applyKgAskGraphFocus,
        // ADR-20260714 · 更新问谱台选中节点badge
        updateSelectionBadge: function() {
            var count = S.kgMapSelectedIds.size;
            var badge = document.getElementById('kg-ask-selection-badge');
            if (!badge) {
                var form = document.getElementById('kg-ask-form');
                if (!form) return;
                badge = document.createElement('div');
                badge.id = 'kg-ask-selection-badge';
                badge.className = 'kg-ask-selection-badge';
                badge.innerHTML = '<span class="kg-ask-selection-count"></span><button class="kg-ask-selection-clear" type="button" title="清除选中">&times;</button>';
                form.parentNode.insertBefore(badge, form);
                badge.querySelector('.kg-ask-selection-clear').addEventListener('click', function() {
                    S.kgMapSelectedIds.clear();
                    if (typeof S.kgMapFocus !== 'undefined') S.kgMapFocus = null;
                    if (typeof window.KgV2ChipsDrawer !== 'undefined') window.KgV2ChipsDrawer.renderKgDrawer(null);
                    if (typeof window.KgMapLayout !== 'undefined' && window.KgMapLayout.updateSelectionContext) {
                        window.KgMapLayout.updateSelectionContext();
                    }
                });
            }
            var countEl = badge.querySelector('.kg-ask-selection-count');
            if (count > 0) {
                badge.hidden = false;
                if (countEl) countEl.textContent = '已选中 ' + count + ' 个知识点';
            } else {
                badge.hidden = true;
            }
        }
    };
})(window);
