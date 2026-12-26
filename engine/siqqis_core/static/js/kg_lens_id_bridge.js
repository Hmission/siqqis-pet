/**
 * kg_lens_id_bridge.js
 * ADR-0128 · vanilla JS ↔ deck.gl 七镜头 ID 桥接层（单一 SSOT）
 *
 * 本文件是所有读写 lens ID 的唯一桥接入口，负责：
 * - vanilla ID（orbit2d/structure/path/evidence/timeline/impact/sphere3d）
 *   与 deck.gl ID（panorama/face-focus/node-focus/semantic-chain/governance/evolution/ninecan）
 *   的双向映射
 * - localStorage.kgLensPreference 读写（向后兼容旧格式）
 *
 * 约束：
 *   - 本文件不承担任何渲染逻辑
 *   - 新增 lens 必须同步更新映射表 + ADR-0128 版本号
 *   - 禁止在本文件外直接读写 localStorage.kgLensPreference
 */
(function (global) {
    'use strict';

    // ── 映射表 v1 ──────────────────────────────────────────────────────────────
    var VANILLA_TO_DECK = {
        'orbit2d':    'panorama',
        'structure':  'face-focus',
        'path':       'semantic-chain',
        'evidence':   'governance',
        'timeline':   'evolution',
        'impact':     'node-focus',
        'sphere3d':   'ninecan'
    };

    var DECK_TO_VANILLA = {};
    Object.keys(VANILLA_TO_DECK).forEach(function (v) {
        DECK_TO_VANILLA[VANILLA_TO_DECK[v]] = v;
    });

    var VALID_VANILLA_IDS = Object.keys(VANILLA_TO_DECK);
    var STORAGE_KEY = 'kgLensPreference';  // ADR-0080 §5

    // ── 核心 API ───────────────────────────────────────────────────────────────

    function vanillaToDeck(vanillaId) {
        return VANILLA_TO_DECK[vanillaId] || 'panorama';
    }

    function deckToVanilla(deckId) {
        return DECK_TO_VANILLA[deckId] || 'orbit2d';
    }

    /**
     * 从 localStorage 读取并规范化为 vanilla ID
     * @param {string|null} faceId 当前切面 ID（面感知偏好）
     * @returns {string} vanilla lens ID
     */
    function loadPreference(faceId) {
        try {
            var raw = localStorage.getItem(STORAGE_KEY);
            if (!raw) return 'orbit2d';

            // 尝试 JSON 格式（v2：{ face_id, lens }）
            var parsed;
            try { parsed = JSON.parse(raw); } catch (e) { parsed = null; }

            if (parsed && typeof parsed === 'object') {
                var lens = parsed.lens || '';
                if (faceId && parsed.face_id === faceId && VALID_VANILLA_IDS.indexOf(lens) >= 0) {
                    return lens;
                }
                // deck.gl ID 迁移（一次性）
                if (DECK_TO_VANILLA[lens]) {
                    var migrated = DECK_TO_VANILLA[lens];
                    savePreference(migrated, faceId || parsed.face_id || null);
                    return migrated;
                }
                if (VALID_VANILLA_IDS.indexOf(lens) >= 0) return lens;
            }

            // 旧格式：纯字符串 vanilla ID
            if (typeof raw === 'string' && VALID_VANILLA_IDS.indexOf(raw) >= 0) return raw;

            // 旧格式：纯字符串 deck.gl ID（迁移）
            if (typeof raw === 'string' && DECK_TO_VANILLA[raw]) {
                var migrated2 = DECK_TO_VANILLA[raw];
                savePreference(migrated2, faceId || null);
                return migrated2;
            }
        } catch (e) {}
        return 'orbit2d';
    }

    /**
     * 以 vanilla ID 写入 localStorage（同步写入 deck 等价 ID 供 TypeScript 层消费）
     * @param {string} vanillaId
     * @param {string|null} faceId
     */
    function savePreference(vanillaId, faceId) {
        if (VALID_VANILLA_IDS.indexOf(vanillaId) < 0) return;
        try {
            var payload = faceId
                ? { face_id: faceId, lens: vanillaId, deck_lens: vanillaToDeck(vanillaId) }
                : { lens: vanillaId, deck_lens: vanillaToDeck(vanillaId) };
            localStorage.setItem(STORAGE_KEY, JSON.stringify(payload));
        } catch (e) {}
    }

    // ── 公开 API ───────────────────────────────────────────────────────────────
    global.KgLensIdBridge = {
        vanillaToDeck: vanillaToDeck,
        deckToVanilla: deckToVanilla,
        loadPreference: loadPreference,
        savePreference: savePreference,
        VALID_VANILLA_IDS: VALID_VANILLA_IDS,
        VANILLA_TO_DECK: VANILLA_TO_DECK,
        DECK_TO_VANILLA: DECK_TO_VANILLA
    };

}(typeof window !== 'undefined' ? window : this));
