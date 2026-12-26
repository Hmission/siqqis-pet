// ADR-0201 · KgCockpitViews — 知识驾驶台视图渲染模块
// 提取自 settings_kg_page.js L802-L1017
(function(window) {
    'use strict';
    var S = window._kgShared;

    // ── RO 依赖（闭包只读） ──
    var escapeHtml = S.escapeHtml;

    function renderKgCockpitFlow() {
        var model = S.kgKnowledgeCockpitViewModel || {};
        var objectMeta = model.object || {};
        var tabs = document.getElementById('kg-cockpit-view-tabs');
        var title = document.getElementById('kg-cockpit-title');
        var oneLiner = document.getElementById('kg-cockpit-one-liner');
        var help = document.getElementById('kg-map-help');
        if (title) title.textContent = '看懂对象：' + (objectMeta.id || '/settings/kg');
        if (oneLiner) oneLiner.textContent = objectMeta.explain_one_liner || '先看结构，再追路径、时间线、证据和影响。';
        if (help) help.textContent = '结构 / 路径 / 时间线 / 证据 / 影响';
        if (!tabs) return;
        var options = model.view_options || [];
        tabs.innerHTML = options.map(function(option) {
            var id = String(option.id || '');
            var active = id === S.kgCockpitActiveView ? 'active' : '';
            return '<button class="' + active + '" type="button" data-kg-cockpit-view="' + escapeHtml(id) + '">' + escapeHtml(option.label || id) + '</button>';
        }).join('');
    }

    function currentCockpitView() {
        var model = S.kgKnowledgeCockpitViewModel || {};
        var views = model.views || {};
        return views[S.kgCockpitActiveView] || views.structureView || null;
    }

    function cockpitFocusFromNode(node) {
        var title = node && (node.title || node.label || node.id) || '知识节点';
        var summary = node && (node.summary || node.claim || node.why || node.status || '') || '';
        return {
            id: String((node && node.id) || ''),
            label: String(title),
            type_label: String((node && node.kind) || '知识'),
            state_label: '已渲染',
            owner_label: '驾驶台视图',
            summary: summary || '当前节点来自看懂对象视图渲染。',
            trust_gates: { traceable: true, verifiable: true, accountable: true, ready: true, missing: [] },
            nine_can: { satisfied: ['可视化', '可操作'], missing: [] },
            seven_eleven: ['自描述', '自验证'],
            degree: Number((node && node.degree) || 0),
            atom_dimensions: {
                content_dimension: { type: 'cockpit_view', source_ref: String((node && node.id) || '') },
                business_dimension: { label: '知识驾驶台' },
                technical_dimension: { label: 'view_model_renderer' },
                accountability: { owner: 'frontend-kg' },
                timeline: { lifecycle: String(S.kgCockpitActiveView || 'structureView') },
                governance_ledger: { source: 'kg_node_meta', human_review: { queue: 'knowledge_governance_review', required: false } },
                seven_self_ledger: { summary: { ready_count: 2, total: 7, overall: 'candidate' }, items: [] }
            },
            seven_self_ledger: { summary: { ready_count: 2, total: 7, overall: 'candidate' }, items: [] }
        };
    }

    function cockpitNodeLayout(nodes, centerId) {
        var positions = {};
        var centerX = 600;
        var centerY = 360;
        var center = (nodes || []).find(function(node) { return String(node.id || '') === String(centerId || ''); }) || (nodes || [])[0] || null;
        if (center) positions[String(center.id)] = { x: centerX, y: centerY };
        var ring1 = (nodes || []).filter(function(node) { return Number(node.ring || 1) === 1 && (!center || node.id !== center.id); });
        var ring2 = (nodes || []).filter(function(node) { return Number(node.ring || 2) >= 2 && (!center || node.id !== center.id); });
        ring1.forEach(function(node, index) {
            var angle = (Math.PI * 2 / Math.max(1, ring1.length)) * index - Math.PI / 2;
            positions[String(node.id)] = { x: centerX + Math.cos(angle) * 180, y: centerY + Math.sin(angle) * 180 };
        });
        ring2.forEach(function(node, index) {
            var angle = (Math.PI * 2 / Math.max(1, ring2.length)) * index - Math.PI / 2;
            positions[String(node.id)] = { x: centerX + Math.cos(angle) * 280, y: centerY + Math.sin(angle) * 280 };
        });
        (nodes || []).forEach(function(node, index) {
            if (positions[String(node.id)]) return;
            var angle = (Math.PI * 2 / Math.max(1, nodes.length)) * index;
            positions[String(node.id)] = { x: centerX + Math.cos(angle) * 220, y: centerY + Math.sin(angle) * 220 };
        });
        return positions;
    }

    function renderCockpitStructureView(view) {
        var nodes = (view.nodes || []).map(function(node) { return Object.assign({ ring: Number(node.ring || 1) }, node); });
        var edges = (view.edges || []).slice(0, 40);
        var center = (view.center || (nodes[0] && nodes[0].id) || '/settings/kg');
        var pos = cockpitNodeLayout(nodes, center);
        return { nodes: nodes, edges: edges, positions: pos, subtitle: view.summary || '结构视图' };
    }

    function renderCockpitPathView(view) {
        var paths = (view.paths || []);
        var first = paths[0] || {};
        var steps = (first.steps || []).map(function(step, index) {
            return { id: String(step), title: String(step), kind: 'code_file', ring: index === 0 ? 0 : 1 };
        });
        var edges = [];
        for (var i = 0; i < Math.max(0, steps.length - 1); i += 1) {
            edges.push({ source: steps[i].id, target: steps[i + 1].id, type: 'depends_on', why: first.reason || '路径关系' });
        }
        var pos = {};
        steps.forEach(function(node, index) {
            pos[node.id] = { x: 180 + index * 210, y: 360 + ((index % 2 === 0) ? -30 : 30) };
        });
        return { nodes: steps, edges: edges, positions: pos, subtitle: view.summary || '路径视图' };
    }

    function renderCockpitTimelineView(view) {
        var events = (view.events || []).slice(0, 8);
        var nodes = events.map(function(event, index) {
            return {
                id: String(event.id || ('timeline-' + index)),
                title: String(event.label || event.phase || '事件'),
                kind: String(event.kind || 'time_event'),
                summary: String(event.phase || ''),
                ring: index === 0 ? 0 : 1
            };
        });
        var edges = [];
        for (var i = 0; i < Math.max(0, nodes.length - 1); i += 1) {
            edges.push({ source: nodes[i].id, target: nodes[i + 1].id, type: 'changed_by', why: '时间推进' });
        }
        var pos = {};
        nodes.forEach(function(node, index) {
            pos[node.id] = { x: 160 + index * 210, y: 360 };
        });
        return { nodes: nodes, edges: edges, positions: pos, subtitle: '时间线视图' };
    }

    function renderCockpitEvidenceView(view) {
        var items = (view.items || []).slice(0, 10);
        var nodes = items.map(function(item, index) {
            return {
                id: String(item.id || ('evidence-' + index)),
                title: String(item.claim || item.id || '证据'),
                kind: String(item.source || 'evidence'),
                summary: String(item.status || ''),
                ring: index < 5 ? 1 : 2
            };
        });
        var pos = cockpitNodeLayout(nodes, (nodes[0] && nodes[0].id) || '');
        return { nodes: nodes, edges: [], positions: pos, subtitle: '证据视图' };
    }

    function renderCockpitImpactView(view) {
        var impacts = (view.impacts || []).slice(0, 8);
        var nodes = [{ id: '/settings/kg', title: '/settings/kg', kind: 'feature', ring: 0 }];
        impacts.forEach(function(impact, index) {
            nodes.push({
                id: String(impact.target || ('impact-' + index)),
                title: String(impact.target || '影响对象'),
                kind: 'feature',
                summary: String((impact.level || 'medium') + ' · ' + (impact.why || '')),
                ring: 1
            });
        });
        var edges = nodes.slice(1).map(function(node) {
            return { source: '/settings/kg', target: node.id, type: 'depends_on', why: node.summary || '影响链' };
        });
        var pos = cockpitNodeLayout(nodes, '/settings/kg');
        return { nodes: nodes, edges: edges, positions: pos, subtitle: view.summary || '影响视图' };
    }

    function renderCockpitLocalNetworkView(view) {
        var centerId = String(view.center || '');
        var oneHop = (view.one_hop || []).slice(0, 8);
        var twoHop = (view.two_hop || []).slice(0, 10);
        var nodes = [];
        var edges = [];
        if (centerId) {
            nodes.push({ id: centerId, title: centerId, kind: 'feature', ring: 0 });
        }
        oneHop.forEach(function(n) {
            var nid = String(n.id || n.title || 'hop1');
            nodes.push({ id: nid, title: String(n.title || nid), kind: String(n.kind || 'knowledge'), ring: 1 });
            if (centerId) edges.push({ source: centerId, target: nid, type: 'neighbor', why: '一跳邻域' });
        });
        twoHop.forEach(function(n) {
            var nid = String(n.id || n.title || 'hop2');
            nodes.push({ id: nid, title: String(n.title || nid), kind: String(n.kind || 'knowledge'), ring: 2 });
            // 连到第一个一跳邻居
            if (oneHop.length > 0) {
                var hop0 = String(oneHop[0].id || oneHop[0].title || '');
                if (hop0) edges.push({ source: hop0, target: nid, type: 'neighbor', why: '二跳邻域' });
            }
        });
        if (nodes.length === 0) {
            return { nodes: [], edges: [], positions: {}, subtitle: '邻域视图 — 无可展示节点' };
        }
        var pos = cockpitNodeLayout(nodes, centerId);
        return { nodes: nodes, edges: edges, positions: pos, subtitle: view.title || '邻域视图' };
    }

    function renderCockpitCompareView(view) {
        var rows = (view.rows || []).slice(0, 10);
        var nodes = [];
        rows.forEach(function(row, index) {
            var nid = 'compare:' + (row.name || index);
            var statusShort = String(row.status || 'unknown');
            nodes.push({
                id: nid,
                title: String(row.name || '指标') + ' · ' + String(row.covered || ''),
                kind: String(row.covered || '指标'),
                summary: '状态: ' + statusShort,
                ring: statusShort === 'aligned' ? 0 : 2
            });
        });
        var pos = cockpitNodeLayout(nodes, (nodes[0] && nodes[0].id) || '');
        return { nodes: nodes, edges: [], positions: pos, subtitle: view.title || '覆盖视图' };
    }

    function renderKgCockpitViewCanvas() {
        var view = currentCockpitView();
        if (!view) return null;
        if (S.kgCockpitActiveView === 'pathView') return renderCockpitPathView(view);
        if (S.kgCockpitActiveView === 'timelineView') return renderCockpitTimelineView(view);
        if (S.kgCockpitActiveView === 'evidenceView') return renderCockpitEvidenceView(view);
        if (S.kgCockpitActiveView === 'impactView') return renderCockpitImpactView(view);
        if (S.kgCockpitActiveView === 'localNetworkView') return renderCockpitLocalNetworkView(view);
        if (S.kgCockpitActiveView === 'compareView') return renderCockpitCompareView(view);
        return renderCockpitStructureView(view);
    }

    // ── 公共 API ──
    window.KgCockpitViews = {
    renderKgCockpitFlow: renderKgCockpitFlow,
    currentCockpitView: currentCockpitView,
    cockpitFocusFromNode: cockpitFocusFromNode,
    cockpitNodeLayout: cockpitNodeLayout,
    renderCockpitStructureView: renderCockpitStructureView,
    renderCockpitPathView: renderCockpitPathView,
    renderCockpitTimelineView: renderCockpitTimelineView,
    renderCockpitEvidenceView: renderCockpitEvidenceView,
    renderCockpitImpactView: renderCockpitImpactView,
    renderCockpitLocalNetworkView: renderCockpitLocalNetworkView,
    renderCockpitCompareView: renderCockpitCompareView,
    renderKgCockpitViewCanvas: renderKgCockpitViewCanvas
    };
})(window);
