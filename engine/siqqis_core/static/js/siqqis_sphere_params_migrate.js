/**
 * 中心球材质：localStorage → PUT /api/siqqis/sphere-params（仅在后端尚无持久化时上传）。
 * 由 settings_siqqis.html 拆分；保持不受强缓存影响时可单独 bump 模板 query。
 */
(function () {
    var SK = 'siqqis_sun_params';
    var API = (window.API_BASE || '') + '/api/siqqis/sphere-params';
    var local = null;
    try {
        local = JSON.parse(localStorage.getItem(SK));
    } catch (e) {}
    if (local) {
        fetch(API)
            .then(function (r) {
                return r.json();
            })
            .then(function (d) {
                if (d && d.ok && !d.params) {
                    fetch(API, {
                        method: 'PUT',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify({ params: local }),
                    });
                }
            })
            .catch(function () {});
    }
})();
