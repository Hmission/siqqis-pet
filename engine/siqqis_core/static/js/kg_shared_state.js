/**
 * kg_shared_state.js — KG 页面共享状态桥接 (ADR-0201)
 *
 * 必须在所有 kg_*.js 模块之前加载。
 * 主文件 settings_kg_page.js 在 IIFE 末尾调用 window._kgSharedBridge()
 * 将所有闭包变量以 getter/setter 代理方式注册到 window._kgShared。
 *
 * 提取模块通过 `var S = window._kgShared;` 访问共享状态，
 * 读写自动代理到主文件闭包变量，零拷贝、零不同步。
 */
(function(window) {
    'use strict';

    /**
     * 属性代理注册表。
     * 主文件 IIFE 在初始化完成后调用 window._kgSharedBridge(props)
     * 将每个闭包变量注册为 getter（+可选 setter）代理。
     *
     * @param {Object} props - { varName: { get: fn, set?: fn } | fn }
     *   - fn → 只读 getter
     *   - { get, set } → 可读写代理
     */
    function registerSharedProps(props) {
        var target = window._kgShared;
        if (!target) {
            target = {};
            window._kgShared = target;
        }
        Object.keys(props).forEach(function(key) {
            var desc = props[key];
            if (typeof desc === 'function') {
                Object.defineProperty(target, key, {
                    get: desc,
                    enumerable: true,
                    configurable: true
                });
            } else if (desc && typeof desc.get === 'function') {
                var def = { get: desc.get, enumerable: true, configurable: true };
                if (typeof desc.set === 'function') def.set = desc.set;
                Object.defineProperty(target, key, def);
            }
        });
    }

    // 初始化空壳，主文件调用 bridge 后填充
    window._kgShared = {};
    window._kgSharedBridge = registerSharedProps;

})(window);
