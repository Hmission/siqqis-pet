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
});