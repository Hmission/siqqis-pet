const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("siqqisShell", {
  setIgnoreMouseEvents(ignore) {
    ipcRenderer.send("siqqis:ignore-mouse", Boolean(ignore));
  },
  // 顶部三点拖窗：起点交给主进程，之后它按光标增量 setPosition（见 main.js）。
  dragStart() {
    ipcRenderer.send("siqqis:drag-start");
  },
  dragEnd() {
    ipcRenderer.send("siqqis:drag-end");
  },
  // 面板缩放（四边 + 四角把手）：edge 指出拖的是哪条边，主进程按起始框保对边不动。
  panelScaleStart(edge) {
    ipcRenderer.send("siqqis:panel-scale-start", String(edge || "left"));
  },
  panelScaleEnd() {
    ipcRenderer.send("siqqis:panel-scale-end");
  },
  // Ctrl+滚轮微调：页面算好目标 scale 后直接设置（锁定态主进程会拒绝）。
  panelScaleSet(scale) {
    ipcRenderer.send("siqqis:panel-scale-set", Number(scale));
  },
  // 锁定 = 位置/尺寸/鼠标穿透三合一；解锁唯一入口是托盘右键菜单。
  panelLock(locked) {
    ipcRenderer.send("siqqis:panel-lock", Boolean(locked));
  },
  panelStateGet() {
    return ipcRenderer.invoke("siqqis:panel-state-get");
  },
  onPanelScale(cb) {
    ipcRenderer.on("siqqis:panel-scale", (_event, scale) => cb(scale));
  },
  onPanelLocked(cb) {
    ipcRenderer.on("siqqis:panel-locked", (_event, locked) => cb(locked));
  },
});
