/**
 * 硅炁 HUD 标题渐隐与全屏按钮（F11）。
 * 由 settings_siqqis.html 拆分。
 */
(function () {
    setTimeout(function () {
        var hud = document.getElementById('dws-hud-title');
        var tip = document.getElementById('genome-tooltip');
        if (hud) hud.classList.add('faded');
        if (tip) tip.classList.add('faded');
    }, 4000);

    var fsBtn = document.getElementById('dws-fs-btn');
    var fsTarget = document.getElementById('dws-fullscreen');
    function toggleFS() {
        if (!document.fullscreenElement) {
            (fsTarget || document.documentElement).requestFullscreen().catch(function () {});
            fsBtn.textContent = '⛶';
            fsBtn.title = '退出全屏 (F11)';
        } else {
            document.exitFullscreen();
            fsBtn.textContent = '⛶';
            fsBtn.title = '全屏切换 (F11)';
        }
    }
    if (fsBtn) fsBtn.addEventListener('click', toggleFS);
    document.addEventListener('keydown', function (e) {
        if (e.key === 'F11') {
            e.preventDefault();
            toggleFS();
        }
    });
})();
