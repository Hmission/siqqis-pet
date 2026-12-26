// ADR-0201 · KgV2ChipsDrawer — V2 渲染芯片 + 抽屉 + 引擎提示 + 加载/错误/Schema 模块
// 提取自 settings_kg_page.js: engine tips + V2 chips/drawer + loading/error/schema
(function(window) {
    'use strict';
    var S = window._kgShared;

    // ── RO 依赖（闭包只读别名） ──
    var escapeHtml = S.escapeHtml,
        nodeFallback = S.nodeFallback,
        displayKnowledgeName = S.displayKnowledgeName;

    // ════════════════════════════════════════════════
    // §1 Engine Tips
    // ════════════════════════════════════════════════
    function placeKgEngineTip(dot) {
        var tip = dot && dot.querySelector ? dot.querySelector('.kg-engine-tip') : null;
        if (!dot || !tip) return;
        dot.classList.add('kg-tip-active');
        var rect = dot.getBoundingClientRect();
        var panel = dot.closest ? dot.closest('.kg-graph-panel') : null;
        var canvas = document.getElementById('kg-map-canvas');
        var boundaryRect = (panel || canvas || document.documentElement).getBoundingClientRect();
        var padding = 12;
        var tipWidth = 228;
        var tipHeight = Math.max(86, tip.offsetHeight || 96);
        var left = rect.left;
        var top = rect.bottom + 8;
        var minLeft = boundaryRect.left + padding;
        var maxLeft = Math.max(minLeft, boundaryRect.right - tipWidth - padding);
        var minTop = boundaryRect.top + padding;
        var maxTop = Math.max(minTop, boundaryRect.bottom - tipHeight - padding);
        if (left > maxLeft) left = maxLeft;
        if (left < minLeft) left = minLeft;
        if (top > maxTop) top = rect.top - tipHeight - 8;
        if (top > maxTop) top = maxTop;
        if (top < minTop) top = minTop;
        dot.style.setProperty('--kg-tip-left', Math.round(left) + 'px');
        dot.style.setProperty('--kg-tip-top', Math.round(top) + 'px');
    }

    function bindKgEngineTips() {
        if (document.body && document.body.dataset.kgEngineTipsBound === '1') return;
        if (document.body) document.body.dataset.kgEngineTipsBound = '1';
        document.querySelectorAll('.kg-engine-dot').forEach(function(dot) {
            dot.addEventListener('mouseenter', function() { placeKgEngineTip(dot); });
            dot.addEventListener('focus', function() { placeKgEngineTip(dot); });
            dot.addEventListener('mouseleave', function() { dot.classList.remove('kg-tip-active'); });
            dot.addEventListener('blur', function() { dot.classList.remove('kg-tip-active'); });
        });
    }


    // ════════════════════════════════════════════════
    // §2 V2 Chips + Drawer
    // ════════════════════════════════════════════════
    function chipHtml(items, klass) {
        var arr = items || [];
        if (!arr.length) return '<span class="kg-chip">暂无</span>';
        return arr.map(function(item) {
            return '<span class="' + (klass || 'kg-chip') + '">' + escapeHtml(item) + '</span>';
        }).join('');
    }

    // ─────────────────────────────────────────────────────────
    // S1 节点九维卡 v2 渲染（kg_orbit_shell.v2）
    // 后端契约：services/kg_node_v2.py + docs/platform/793_KG_BACKEND_CONTRACT_SSOT.md §kg_orbit_shell.v2
    // ─────────────────────────────────────────────────────────
    var KG_V2_GENERIC_BLACKLIST = ['知识', '知识点', '当前知识', '当前知识点', '未命名节点', '通用', '默认', 'default', 'unnamed', 'unknown'];

    function isGenericLabelClient(name) {
        if (name === null || name === undefined) return true;
        var stripped = String(name).trim();
        if (!stripped) return true;
        if (KG_V2_GENERIC_BLACKLIST.indexOf(stripped) !== -1) return true;
        if (KG_V2_GENERIC_BLACKLIST.indexOf(stripped.toLowerCase()) !== -1) return true;
        return false;
    }

    function kgV2NineCanIcon(state) {
        if (state === '满足') return '●';
        if (state === '部分') return '◐';
        if (state === '缺口') return '○';
        return '·';
    }

    function kgV2NineCanCnLabel(key) {
        var map = { visual: '可视', operable: '可操', editable: '可编', reasoning: '可推',
                    trainable: '可训', activatable: '可激', reusable: '可复', interoperable: '可通',
                    sustainable: '可持' };
        return map[key] || key;
    }

    function kgV2IronLampHtml(value, label) {
        var cls = 'kg-iron-lamp ' + (value || 'red');
        return '<span class="' + cls + '" data-state="' + escapeHtml(value || 'red') + '">' + escapeHtml(label) + '</span>';
    }

    function kgV2NineCanChips(items) {
        var arr = items || [];
        if (!arr.length) return '<span class="kg-chip warn">九可数据缺失</span>';
        return arr.map(function(item) {
            var icon = kgV2NineCanIcon(item.state);
            var label = kgV2NineCanCnLabel(item.key) + icon;
            var cls = 'kg-chip kg-can-' + (item.state === '满足' ? 'on' : item.state === '部分' ? 'mid' : item.state === '缺口' ? 'off' : 'na');
            var title = item.reason ? ' title="' + escapeHtml(item.reason) + '"' : '';
            return '<span class="' + cls + '"' + title + '>' + escapeHtml(label) + '</span>';
        }).join('');
    }

    function kgV2DiagnosisChips(items) {
        var arr = items || [];
        if (!arr.length) return '<span class="kg-chip">无诊断</span>';
        return arr.map(function(d) {
            var lvl = d.level || 'info';
            var cls = 'kg-chip kg-diag-' + lvl;
            var msg = d.msg || '';
            var hint = d.suggested_action ? ' · ' + d.suggested_action : '';
            return '<span class="' + cls + '" title="' + escapeHtml(hint) + '">[' + escapeHtml(lvl) + '] ' + escapeHtml(msg) + '</span>';
        }).join('');
    }

    function kgV2NodeCardHtml(node) {
        if (!node || node.schema_version !== 'v2') return '';
        var fc = node.face_coord || {};
        var iron = node.three_iron_status || {};
        var own = node.ownership || {};
        var heal = node.self_heal;
        var dispName = node.display_name || '';
        if (isGenericLabelClient(dispName) && typeof console !== 'undefined') {
            console.warn('[kg-v2] display_name 命中通名黑名单 (节点 id=' + (node.id || '?') + '): ' + dispName);
        }
        var html = '';
        html += '<div class="kg-v2-section" data-schema="v2">';
        html += '<div class="kg-v2-line"><b>九维卡</b> · v2</div>';
        html += '<div class="kg-v2-line">身份：' + escapeHtml(dispName || '(占位)') + ' · 类型：' + escapeHtml(node.type_token || '?') + '</div>';
        html += '<div class="kg-v2-line">切面：' + escapeHtml(fc.plane || '未定') + ' · ' + escapeHtml(fc.layer || 'L0') + ' · ' + escapeHtml(fc.sector || '未定') + '</div>';
        html += '<div class="kg-v2-line">三铁律：'
              + kgV2IronLampHtml(iron.trace, '可追溯')
              + kgV2IronLampHtml(iron.verify, '可验证')
              + kgV2IronLampHtml(iron.account, '可问责')
              + '</div>';
        html += '<div class="kg-v2-line">九可：</div><div class="kg-chip-row">' + kgV2NineCanChips(node.nine_can_status) + '</div>';
        html += '<div class="kg-v2-line">何以在此：' + escapeHtml(node.why_here || '(未声明)') + '</div>';
        html += '<div class="kg-v2-line">自诊断：</div><div class="kg-chip-row">' + kgV2DiagnosisChips(node.self_diagnosis) + '</div>';
        if (heal && heal.candidate) {
            var approval = heal.requires_approval ? '强制人审' : '可直接执行';
            html += '<div class="kg-v2-line">自愈候选：' + escapeHtml(heal.candidate)
                  + ' · 置信 ' + (typeof heal.confidence === 'number' ? heal.confidence.toFixed(2) : '?')
                  + ' · ' + escapeHtml(approval) + '</div>';
        }
        html += '<div class="kg-v2-line">责任：' + escapeHtml(own.owner_display || '待补')
              + ' · 审批 ' + escapeHtml(own.approval_state || 'none')
              + ' · 人在回路 ' + escapeHtml(own.human_loop_state || 'idle')
              + '</div>';
        html += '</div>';
        return html;
    }

    function kgV2HoverSummary(node) {
        if (!node || node.schema_version !== 'v2') return '';
        var iron = node.three_iron_status || {};
        var ironStr = '铁:' + (iron.trace || 'red')[0] + (iron.verify || 'red')[0] + (iron.account || 'red')[0];
        var nine = node.nine_can_status || [];
        var sat = 0, gap = 0, part = 0;
        for (var i = 0; i < nine.length; i++) {
            if (nine[i].state === '满足') sat++;
            else if (nine[i].state === '缺口') gap++;
            else if (nine[i].state === '部分') part++;
        }
        return '[V2 9' + sat + '满' + part + '部' + gap + '缺 · ' + ironStr + ']';
    }

    function renderKgDrawer(node) {
        var title = document.getElementById('kg-drawer-title');
        var subtitle = document.getElementById('kg-drawer-subtitle');
        var gates = document.getElementById('kg-drawer-gates');
        var nine = document.getElementById('kg-drawer-nine-can');
        var nineMissing = document.getElementById('kg-drawer-nine-can-missing');
        var dims = document.getElementById('kg-drawer-711');
        var summary = document.getElementById('kg-drawer-summary');
        var action = document.getElementById('kg-drawer-action');
        if (!node) return;
        var name = node.display_name || displayKnowledgeName(node.label, nodeFallback(node.type_label || '知识'));
        var trust = node.trust_gates || {};
        if (title) title.textContent = name;
        if (subtitle) subtitle.textContent = (node.type_label || '知识') + ' · ' + (node.state_label || '待确认') + ' · ' + (node.owner_label || '待补责任');
        if (gates) {
            gates.innerHTML =
                '<span class="kg-gate-pill ' + (trust.traceable ? 'ok' : 'warn') + '">可追溯</span>' +
                '<span class="kg-gate-pill ' + (trust.verifiable ? 'ok' : 'warn') + '">可验证</span>' +
                '<span class="kg-gate-pill ' + (trust.accountable ? 'ok' : 'warn') + '">可问责</span>';
        }
        if (nine) nine.innerHTML = chipHtml((node.nine_can || {}).satisfied || []);
        if (nineMissing) nineMissing.innerHTML = chipHtml((node.nine_can || {}).missing || [], 'kg-chip warn');
        if (dims) dims.innerHTML = chipHtml(node.seven_eleven || []);
        if (summary) summary.innerHTML = '<b>治理判断</b>：' + escapeHtml(node.summary || '已进入治理视图。');
        if (action) action.textContent = trust.ready ? '可进入确认或复用流程；关键跃迁仍需人在回路。' : '先补齐：' + ((trust.missing || []).join('、') || '可信闸门') + '。';
        var sourceTarget = document.getElementById('kg-source-chain-body');
        var evidenceTarget = document.getElementById('kg-evidence-body');
        var healthTarget = document.getElementById('kg-health-check-body');
        var relationTarget = document.getElementById('kg-relation-path-body');
        var atom = node.atom_dimensions || {};
        var contentDim = atom.content_dimension || {};
        var businessDim = atom.business_dimension || {};
        var techDim = atom.technical_dimension || {};
        var accountability = atom.accountability || {};
        var timeline = atom.timeline || {};
        var ledger = atom.governance_ledger || {};
        var selfLedger = node.seven_self_ledger || atom.seven_self_ledger || {};
        var selfSummary = selfLedger.summary || {};
        var review = ledger.human_review || {};
        if (sourceTarget) {
            sourceTarget.innerHTML =
                '<div class="kg-evidence-line">来源链：' + (trust.traceable ? '已接入' : '待补来源') + '</div>' +
                '<div class="kg-evidence-line">内容维：' + escapeHtml(contentDim.type || node.type_label || '知识') + ' · ' + escapeHtml(contentDim.source_ref || node.id || '') + '</div>' +
                '<div class="kg-evidence-line">业务维：' + escapeHtml(businessDim.label || 'OneTake / 设置域') + '</div>' +
                '<div class="kg-evidence-line">技术维：' + escapeHtml(techDim.label || '设置中心组件') + '</div>';
        }
        if (evidenceTarget) {
            evidenceTarget.innerHTML =
                '<div class="kg-evidence-line">证据摘要：' + escapeHtml(node.summary || '已进入图谱治理。') + '</div>' +
                '<div class="kg-evidence-line">责任维：' + escapeHtml(accountability.owner || node.owner_label || '待补责任') + '</div>' +
                '<div class="kg-evidence-line">时间维：' + escapeHtml(timeline.lifecycle || timeline.state || node.state_label || '待确认') + (timeline.updated_at ? ' · ' + escapeHtml(timeline.updated_at) : '') + '</div>' +
                '<div class="kg-evidence-line">治理账本：' + escapeHtml(ledger.source === 'kg_node_meta' ? '已接真实字段' : '待补责任账本') + '</div>' +
                '<div class="kg-evidence-line">7自强账本：' + escapeHtml((selfSummary.ready_count || 0) + '/' + (selfSummary.total || 7) + ' · ' + (selfSummary.overall || 'candidate')) + '</div>' +
                '<div class="kg-evidence-line">人审入口：' + escapeHtml((review.queue || 'knowledge_governance_review') + (review.required ? ' · 必须人审' : ' · 可选复核')) + '</div>';
        }
        if (healthTarget) {
            var selfItems = (selfLedger.items || []).map(function(item) {
                return '<span class="kg-chip ' + (item.status === 'ready' ? '' : 'warn') + '">' + escapeHtml(item.name || '自强') + '</span>';
            }).join('');
            healthTarget.innerHTML = '<div class="kg-evidence-line">健康检查：' + (trust.ready ? '三铁律齐备' : '仍有可信闸门缺口') + '</div>' +
                '<div class="kg-evidence-line">7自强运行态</div><div class="kg-chip-row">' + (selfItems || '<span class="kg-chip warn">待补账本</span>') + '</div>';
        }
        if (relationTarget) relationTarget.innerHTML = '<div class="kg-evidence-line">连接强度：' + (node.degree || 0) + ' 条关系</div><div class="kg-evidence-line">点击相邻节点可继续追踪上下游。</div>';
        // S1 节点九维卡 v2：在 drawer 体末尾追加 v2 章节（v1 字段已渲染完毕，向后兼容）
        if (node.schema_version === 'v2') {
            var drawerBody = document.getElementById('kg-drawer-body');
            if (drawerBody) {
                var existingV2 = drawerBody.querySelector('.kg-v2-section');
                if (existingV2) existingV2.parentNode.removeChild(existingV2);
                var html = kgV2NodeCardHtml(node);
                if (html) {
                    var wrapper = document.createElement('div');
                    wrapper.innerHTML = html;
                    drawerBody.appendChild(wrapper.firstChild);
                }
            }
        }
        // Phase 15: 符号级节点信息区块（code_symbol 或含 symbol_type 字段）
        if (node.type === 'code_symbol' || node.symbol_type) {
            var drawerBody2 = document.getElementById('kg-drawer-body');
            if (drawerBody2) {
                var existingSym = drawerBody2.querySelector('.kg-symbol-info-section');
                if (existingSym) existingSym.parentNode.removeChild(existingSym);
                var symType = node.symbol_type || 'code_symbol';
                var iconMap = { function: 'ƒ', class: 'C', method: 'm', variable: 'v', code_symbol: '⚙' };
                var icon = iconMap[symType] || '⚙';
                var symHtml = '<div class="kg-symbol-info-section" style="margin-top:12px;padding:10px;background:rgba(96,165,250,0.08);border-radius:6px;border-left:3px solid #60a5fa;">' +
                    '<div style="font-size:13px;font-weight:600;color:#60a5fa;margin-bottom:6px;">' + icon + ' 符号级信息</div>' +
                    '<div class="kg-evidence-line">符号类型：<span class="kg-chip">' + escapeHtml(symType) + '</span></div>';
                if (node.file_path) {
                    symHtml += '<div class="kg-evidence-line">文件路径：<code style="font-size:11px;background:#f1f5f9;padding:2px 4px;border-radius:3px;">' + escapeHtml(node.file_path) + '</code></div>';
                }
                if (node.line_range) {
                    symHtml += '<div class="kg-evidence-line">行号范围：L' + (node.line_range.start || '?') + ' ~ L' + (node.line_range.end || '?') + '</div>';
                }
                symHtml += '</div>';
                var wrapper2 = document.createElement('div');
                wrapper2.innerHTML = symHtml;
                drawerBody2.appendChild(wrapper2.firstChild);
            }
        }
    }


    // ════════════════════════════════════════════════
    // §3 Loading / Error / Schema
    // ════════════════════════════════════════════════
    var _KG_LOAD_STEPS = [
        { label: '回忆知识结构',   color: '#3B82F6', bg: 'rgba(59,130,246,.08)' },
        { label: '发现隐藏关联',   color: '#8B5CF6', bg: 'rgba(139,92,246,.08)' },
        { label: '构建认知地图',   color: '#F59E0B', bg: 'rgba(245,158,11,.08)' },
        { label: '绘制知识星图',   color: '#10B981', bg: 'rgba(16,185,129,.08)' }
    ];

    function showKgLoading() {
        var host = document.querySelector('.kg-graph-panel');
        if (!host) return;
        var overlay = document.getElementById('kg-loading-overlay');
        if (!overlay) {
            overlay = document.createElement('div');
            overlay.id = 'kg-loading-overlay';
            overlay.style.cssText = 'position:absolute;inset:0;display:flex;align-items:center;justify-content:center;' +
                'background:rgba(248,250,252,0.94);z-index:999;border-radius:8px;';
            host.appendChild(overlay);
        }
        // 清理 hideKgLoading 的淡出定时器
        if (overlay._hideTimer) { clearTimeout(overlay._hideTimer); overlay._hideTimer = null; }
        overlay.style.opacity = '1';
        overlay.style.transition = '';
        overlay._startTime = Date.now();
        overlay._stepTimes = {};
        overlay._currentStep = 0;

        var stepsHtml = _KG_LOAD_STEPS.map(function(s, i) {
            var isActive = i === 0;
            return '<div class="kg-load-step" data-step="' + i + '" style="display:flex;align-items:center;gap:10px;' +
                'padding:7px 0;transition:opacity .3s ease;">' +
                '<span class="kg-load-step-dot" style="display:inline-block;width:8px;height:8px;border-radius:50%;' +
                'flex-shrink:0;background:' + (isActive ? s.color : '#CBD5E1') + ';' +
                (isActive ? 'box-shadow:0 0 8px ' + s.color + '44;animation:kg-dot-pulse 1.4s ease-in-out infinite;' : '') +
                '"></span>' +
                '<span class="kg-load-step-label" style="font-size:13px;color:' + (isActive ? '#334155' : '#94A3B8') + ';' +
                'flex:1;' + (isActive ? 'font-weight:600;' : '') + '">' + s.label + '</span>' +
                '<span class="kg-load-step-time" style="font-size:11px;color:#94A3B8;font-family:\'Cascadia Mono\',Consolas,monospace;' +
                'min-width:36px;text-align:right;">—</span>' +
                '</div>';
        }).join('');

        overlay.innerHTML =
            '<div style="text-align:center;padding:2rem 2.2rem;background:#fff;' +
            'border:1px solid rgba(59,130,246,.10);border-radius:14px;' +
            'box-shadow:0 4px 24px rgba(0,0,0,.05),0 0 0 1px rgba(59,130,246,.04);max-width:380px;width:90%;">' +
            // 三色脉冲圆点
            '<div style="display:flex;align-items:center;justify-content:center;gap:6px;margin-bottom:.9rem;">' +
            '<span class="kg-think-dot" style="display:inline-block;width:7px;height:7px;border-radius:50%;' +
            'background:#3B82F6;animation:kg-think-pulse 1.4s ease-in-out infinite;"></span>' +
            '<span class="kg-think-dot" style="display:inline-block;width:7px;height:7px;border-radius:50%;' +
            'background:#8B5CF6;animation:kg-think-pulse 1.4s ease-in-out .18s infinite;"></span>' +
            '<span class="kg-think-dot" style="display:inline-block;width:7px;height:7px;border-radius:50%;' +
            'background:#10B981;animation:kg-think-pulse 1.4s ease-in-out .36s infinite;"></span>' +
            '</div>' +
            // 标题
            '<div style="font-size:1.05rem;font-weight:650;color:#1E293B;margin-bottom:1.1rem;letter-spacing:.02em;">' +
            '正在思考' +
            '<span style="animation:kg-think-dots 1.5s steps(4,end) infinite;color:#94A3B8;font-weight:400;">...</span>' +
            '</div>' +
            // 步骤容器
            '<div style="background:#F8FAFC;border:1px solid #E2E8F0;border-radius:10px;padding:6px 14px;">' +
            stepsHtml +
            '</div>' +
            '</div>';

        overlay.style.display = 'flex';
    }

    // 标记步骤完成，激活下一步
    function updateKgLoadingStep(stepIndex) {
        var overlay = document.getElementById('kg-loading-overlay');
        if (!overlay) return;
        var now = Date.now();
        var startTime = overlay._startTime || now;
        overlay._stepTimes = overlay._stepTimes || {};

        // 标记当前步骤完成
        var doneStep = overlay.querySelector('.kg-load-step[data-step="' + stepIndex + '"]');
        if (doneStep) {
            var dot = doneStep.querySelector('.kg-load-step-dot');
            var label = doneStep.querySelector('.kg-load-step-label');
            var time = doneStep.querySelector('.kg-load-step-time');
            var stepDef = _KG_LOAD_STEPS[stepIndex];
            var elapsed = ((now - (overlay._stepTimes[stepIndex - 1] || startTime)) / 1000).toFixed(1);

            if (dot) {
                dot.style.background = '#10B981';
                dot.style.boxShadow = 'none';
                dot.style.animation = 'none';
                dot.textContent = '';
                dot.style.display = 'inline-flex';
                dot.style.alignItems = 'center';
                dot.style.justifyContent = 'center';
                dot.style.color = '#fff';
                dot.style.fontSize = '8px';
                dot.style.fontWeight = '700';
                dot.style.width = '16px';
                dot.style.height = '16px';
                dot.innerHTML = '✓';
            }
            if (label) {
                label.style.color = '#64748B';
                label.style.fontWeight = '400';
            }
            if (time) {
                time.textContent = elapsed + 's';
                time.style.color = '#94A3B8';
            }
            overlay._stepTimes[stepIndex] = now;
        }

        // 激活下一步
        var nextIndex = stepIndex + 1;
        var nextStep = overlay.querySelector('.kg-load-step[data-step="' + nextIndex + '"]');
        if (nextStep) {
            var nextDot = nextStep.querySelector('.kg-load-step-dot');
            var nextLabel = nextStep.querySelector('.kg-load-step-label');
            var nextDef = _KG_LOAD_STEPS[nextIndex];
            if (nextDot) {
                nextDot.style.background = nextDef.color;
                nextDot.style.boxShadow = '0 0 8px ' + nextDef.color + '44';
                nextDot.style.animation = 'kg-dot-pulse 1.4s ease-in-out infinite';
                nextDot.style.width = '8px';
                nextDot.style.height = '8px';
                nextDot.innerHTML = '';
            }
            if (nextLabel) {
                nextLabel.style.color = '#334155';
                nextLabel.style.fontWeight = '600';
            }
            overlay._currentStep = nextIndex;
        }
    }

    function hideKgLoading() {
        var overlay = document.getElementById('kg-loading-overlay');
        if (!overlay) return;
        // 清理之前的定时器
        if (overlay._hideTimer) { clearTimeout(overlay._hideTimer); overlay._hideTimer = null; }
        // 淡出动画
        overlay.style.transition = 'opacity .35s ease';
        overlay.style.opacity = '0';
        overlay._hideTimer = setTimeout(function() {
            overlay.style.display = 'none';
            overlay.style.opacity = '1';
            overlay.style.transition = '';
            overlay._hideTimer = null;
        }, 360);
    }

    function showKgError(message, subMessage) {
        var host = document.querySelector('.kg-graph-panel');
        if (!host) return;
        var overlay = document.getElementById('kg-loading-overlay');
        if (!overlay) {
            overlay = document.createElement('div');
            overlay.id = 'kg-loading-overlay';
            overlay.style.cssText = 'position:absolute;inset:0;display:flex;flex-direction:column;align-items:center;' +
                'justify-content:center;background:rgba(248,250,252,0.95);z-index:999;gap:8px;' +
                'border-radius:8px;';
            host.appendChild(overlay);
        }
        // 清理 hideKgLoading 的淡出定时器，防止竞态覆盖错误态
        if (overlay._hideTimer) { clearTimeout(overlay._hideTimer); overlay._hideTimer = null; }
        overlay.style.display = 'flex';
        overlay.style.opacity = '1';
        overlay.style.transition = '';
        overlay.innerHTML = '<span style="font-size:16px;color:#ef4444">' + escapeHtml(message) + '</span>' +
            '<span style="font-size:13px;color:#64748B">' + escapeHtml(subMessage || '') + '</span>' +
            '<button onclick="location.reload()" style="margin-top:8px;padding:8px 20px;background:#3B82F6;' +
            'color:#fff;border:none;border-radius:6px;cursor:pointer;font-size:13px">重试加载</button>';
    }

    // P1-3 · API 响应 schema 校验：缺失/类型错误时使用默认值，防止静默 undefined 污染
    var _KG_API_SCHEMA = {
        map: { type: 'object', default: { nodes: [], edges: [], clusters: [], lanes: [] } },
        module_index: { type: 'object', default: [] },
        panorama: { type: 'object', default: {} },
        panorama_cube: { type: 'object', default: {} },
        onion_view_model: { type: 'object', default: {} },
        knowledge_cockpit_view_model: { type: 'object', default: {} },
        graph_sources: { type: 'object', default: { sources: [], active_source_id: 'system_kg' } },
        slice_richness_profiles: { type: 'object', default: [] },
        semantic_aggregation_layout: { type: 'object', default: {} },
        semantic_zoom_policy: { type: 'object', default: {} },
        semantic_chain_projection: { type: 'object', default: {} },
        community_drilldown_driver: { type: 'object', default: {} },
        community_governance_queue: { type: 'object', default: {} },
        governance_backlog: { type: 'object', default: {} },
        graph_truth: { type: 'object', default: {} },
        event_projection: { type: 'object', default: {} },
        constraint_report: { type: 'object', default: {} },
        repair_candidate_package: { type: 'object', default: {} },
        repair_event_stream: { type: 'object', default: {} },
        repair_execution_plan: { type: 'object', default: {} },
        repair_governance_bridge: { type: 'object', default: {} },
        self_programming_proposal_package: { type: 'object', default: {} },
        focus: { type: 'object', default: null },
        summary: { type: 'object', default: null },
        freshness: { type: 'object', default: {} },
        pulse: { type: 'object', default: {} },
        meta: { type: 'object', default: {} }
    };

    function _validateKgApiResponse(data) {
        if (!data || typeof data !== 'object') return {};
        var sanitized = {};
        var warned = [];
        Object.keys(_KG_API_SCHEMA).forEach(function(key) {
            var spec = _KG_API_SCHEMA[key];
            var value = data[key];
            var isValid = value !== undefined && value !== null;
            if (isValid && spec.type === 'object' && typeof value !== 'object') isValid = false;
            if (isValid && spec.type === 'array' && !Array.isArray(value)) isValid = false;
            if (isValid) {
                sanitized[key] = value;
            } else {
                sanitized[key] = spec.default;
                warned.push(key);
            }
        });
        // 其余字段原样传递（如 data.map 的嵌套字段）
        Object.keys(data).forEach(function(key) {
            if (!_KG_API_SCHEMA.hasOwnProperty(key)) sanitized[key] = data[key];
        });
        if (warned.length && window.__KG_DEBUG__) {
            console.warn('[KG] API 字段缺失/类型错误: ' + warned.join(', '));
        }
        return sanitized;
    }


    // ── 公共 API ──
    window.KgV2ChipsDrawer = {
    placeKgEngineTip: placeKgEngineTip,
    bindKgEngineTips: bindKgEngineTips,
    chipHtml: chipHtml,
    kgV2NineCanIcon: kgV2NineCanIcon,
    kgV2NineCanCnLabel: kgV2NineCanCnLabel,
    kgV2IronLampHtml: kgV2IronLampHtml,
    kgV2NineCanChips: kgV2NineCanChips,
    kgV2DiagnosisChips: kgV2DiagnosisChips,
    kgV2NodeCardHtml: kgV2NodeCardHtml,
    kgV2HoverSummary: kgV2HoverSummary,
    renderKgDrawer: renderKgDrawer,
    showKgLoading: showKgLoading,
    hideKgLoading: hideKgLoading,
    showKgError: showKgError,
    updateKgLoadingStep: updateKgLoadingStep,
    _validateKgApiResponse: _validateKgApiResponse
    };
})(window);
