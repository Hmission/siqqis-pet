/**
 * kg_node_card_renderer.js — 节点卡片渲染器
 *
 * 职责：
 *   - 提供三种卡片模式渲染：compact（hover弹窗）/ full（侧栏）/ governance（治理卡响应）
 *   - 统一 display_name / label / id 优先级规则
 *   - display_name 缺失时标注 [自描述缺失] 警示
 *   - 纯函数模块，无副作用，不修改 DOM
 *
 * SSOT: docs/platform/20260509_KG_NODE_CARD_RENDERER_DESIGN.md
 * 依赖：无外部依赖（纯字符串处理）
 *
 * MODIFY_CONDITIONS:
 *   新增字段 → 同步设计文档 §2 节点字段约定
 *   新增 type_token → 同步 §3 枚举表 + kg_s5_s8_icons CSS
 */
(function() {
    'use strict';

    var NINE_CAN_LABELS = ['可视化','可操作','可编辑','可推理','可训练','可激活','可复用','可通用','可持续'];
    var THREE_IRON_LABELS = ['可追溯','可验证','可问责'];
    var SEVEN_ELEVEN_DIMS = ['价值','可行','技术','流程','资源','风险','运营'];

    var TYPE_ICONS = {
        'feature': '⚙',
        'api': '↗',
        'code_file': '{}',
        'document': '📄',
        'test': '✓',
        'evidence': '🔗',
        'decision': '⚖',
        'report': '📊',
        'log_event': '⏱',
        'time_event': '🕐'
    };

    function _escHtml(str) {
        return String(str || '').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');
    }

    function _truncate(str, max) {
        if (!str) return '';
        return str.length > max ? str.slice(0, max) + '…' : str;
    }

    function _getTitle(node, withWarning) {
        var title = node.display_name || node.label || node.id || '(无名节点)';
        if (withWarning && !node.display_name) {
            return _escHtml(title) + ' <span class="kg-nc-missing-label" title="节点缺少自描述 display_name">[自描述缺失]</span>';
        }
        return _escHtml(title);
    }

    function _healthColor(score) {
        if (score == null) return 'rgba(120,120,120,.5)';
        if (score >= 0.8) return 'rgba(72,187,120,.9)';
        if (score >= 0.5) return 'rgba(237,180,60,.85)';
        return 'rgba(239,68,68,.8)';
    }

    // ── compact 模式：用于 hover 弹窗 ──────────────────────────────────────────
    function _renderCompact(node) {
        var typeIcon = TYPE_ICONS[node.type_token || node.type || ''] || '';
        var title = _getTitle(node, true);
        var cluster = node.cluster ? '<span class="kg-nc-cluster-dot" style="background:' + _escHtml(
            window.KgCockpitEngine && window.KgCockpitEngine.clusterColor
                ? window.KgCockpitEngine.clusterColor(node.cluster)
                : '#5f55d6'
        ) + '"></span><span class="kg-nc-cluster">' + _escHtml(node.cluster) + '</span>' : '';
        var desc = node.description
            ? '<p class="kg-nc-desc">' + _escHtml(_truncate(node.description, 100)) + '</p>'
            : '';
        return '<div class="kg-node-card kg-node-card--compact">' +
            '<div class="kg-nc-header">' +
                (typeIcon ? '<span class="kg-nc-type-icon">' + typeIcon + '</span>' : '') +
                '<span class="kg-nc-title">' + title + '</span>' +
            '</div>' +
            (cluster ? '<div class="kg-nc-cluster-row">' + cluster + '</div>' : '') +
            desc +
        '</div>';
    }

    // ── full 模式：侧栏详情（预留）────────────────────────────────────────────
    function _renderFull(node) {
        var title = _getTitle(node, true);
        var typeIcon = TYPE_ICONS[node.type_token || node.type || ''] || '';
        var scoreVal = node.nine_can_score != null ? Math.round(Number(node.nine_can_score) * 100) : null;
        var scoreHtml = scoreVal != null
            ? '<div class="kg-nc-score-row"><span>九可分</span><span class="kg-nc-score-bar"><span style="width:' + scoreVal + '%;background:' + _healthColor(node.nine_can_score) + '"></span></span><b>' + scoreVal + '%</b></div>'
            : '';
        var desc = node.description
            ? '<p class="kg-nc-desc">' + _escHtml(node.description) + '</p>'
            : '';
        var tags = [
            node.cluster ? '<span class="kg-nc-tag">' + _escHtml(node.cluster) + '</span>' : '',
            (node.type_token || node.type) ? '<span class="kg-nc-tag">' + _escHtml(node.type_token || node.type) + '</span>' : ''
        ].filter(Boolean).join('');
        return '<div class="kg-node-card kg-node-card--full">' +
            '<div class="kg-nc-header">' +
                (typeIcon ? '<span class="kg-nc-type-icon">' + typeIcon + '</span>' : '') +
                '<span class="kg-nc-title">' + title + '</span>' +
            '</div>' +
            (tags ? '<div class="kg-nc-tags">' + tags + '</div>' : '') +
            desc + scoreHtml +
        '</div>';
    }

    // ── governance 模式：左下角治理卡响应 ────────────────────────────────────
    function _renderGovernance(node) {
        var title = _getTitle(node, false);

        // Section 1: 711 七维
        var sevEleven = node.seven_eleven || {};
        var sevenHtml = '<div class="kg-nc-gov-section"><div class="kg-nc-gov-label">711 维度</div>' +
            SEVEN_ELEVEN_DIMS.map(function(dim, i) {
                var satisfied = sevEleven[dim] || sevEleven['dim_' + i];
                return '<span class="kg-nc-gov-dim' + (satisfied ? ' satisfied' : '') + '">' + _escHtml(dim) + '</span>';
            }).join('') + '</div>';

        // Section 2: 九可分数
        var scoreVal = node.nine_can_score != null ? Math.round(Number(node.nine_can_score) * 100) : null;
        var nineHtml = '<div class="kg-nc-gov-section"><div class="kg-nc-gov-label">九可分数</div>' +
            '<div class="kg-nc-score-bar"><span style="width:' + (scoreVal || 0) + '%;background:' + _healthColor(node.nine_can_score) + '"></span></div>' +
            '<b>' + (scoreVal != null ? scoreVal + '%' : '暂无') + '</b>' +
        '</div>';

        // Section 3: 三铁律
        var trustGates = node.trust_gates || {};
        var ironHtml = '<div class="kg-nc-gov-section"><div class="kg-nc-gov-label">三铁律</div>' +
            THREE_IRON_LABELS.map(function(label) {
                var ok = trustGates[label] || (trustGates.satisfied && trustGates.satisfied.indexOf(label) >= 0);
                return '<span class="kg-nc-iron' + (ok ? ' satisfied' : '') + '">' + _escHtml(label) + '</span>';
            }).join('') + '</div>';

        return '<div class="kg-node-card kg-node-card--governance">' +
            '<div class="kg-nc-header"><span class="kg-nc-title">' + title + '</span></div>' +
            sevenHtml + nineHtml + ironHtml +
        '</div>';
    }

    // ── 公开接口 ───────────────────────────────────────────────────────────────
    window.KgNodeCardRenderer = {
        renderKgNodeCard: function(node, mode) {
            if (!node) return '';
            switch (mode) {
                case 'full':       return _renderFull(node);
                case 'governance': return _renderGovernance(node);
                default:           return _renderCompact(node);
            }
        },

        validateKgNodeCardContract: function(node) {
            var warnings = [];
            if (!node) return { valid: false, warnings: ['node is null'] };
            if (!node.id) warnings.push('缺少 id 字段');
            if (!node.label && !node.display_name) warnings.push('缺少 label 或 display_name');
            if (!node.display_name) warnings.push('缺少 display_name（会显示 [自描述缺失] 警示）');
            return { valid: !!node.id, warnings: warnings };
        },

        getKnowledgeSummary: function(node) {
            if (!node) return '';
            var parts = [];
            var title = node.display_name || node.label || node.id;
            if (node.description) parts.push(node.description);
            if (node.cluster) parts.push('领域：' + node.cluster);
            if (node.type_token || node.type) parts.push('类型：' + (node.type_token || node.type));
            return parts.join('\n') || title;
        },

        version: '1.0.0',
        _design_ssot: 'docs/platform/20260509_KG_NODE_CARD_RENDERER_DESIGN.md'
    };
})();
