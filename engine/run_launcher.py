"""
⛔ DEPRECATED — 此启动器已于 2026-06 废弃。
当前唯一桌面启动器为 Tauri 版本：operations/launcher_tauri/
数据源 SSOT：data/port_service_map.json → Bridge API (:8092) → Tauri GUI

历史归档：原为 Tkinter 桌面程序，仅管理 dev(8000)/prod(8001)。
已拆分为 27 个 NSSM 微服务 + 非 NSSM 组件，此文件不再适用。
禁止修改此文件。如需调整启动器行为，请编辑 port_service_map.json。
"""
import os
import tkinter as tk
import time
from pathlib import Path
from typing import Optional
from tkinter import ttk, scrolledtext, messagebox

# 确保在项目根目录。打包成 exe 时 exe 所在目录即项目根
import sys
from pathlib import Path as P
_root = P(sys.executable).resolve().parent if getattr(sys, "frozen", False) else P(__file__).resolve().parent
if str(_root) not in sys.path:
    sys.path.insert(0, str(_root))

from operations.launcher.process_manager import get_manager, TASKS


def _tail_lines(path: str, lines: int = 300) -> list:
    p = Path(path)
    if not p.exists():
        return []
    try:
        with open(p, "r", encoding="utf-8", errors="replace") as f:
            content = f.read()
    except Exception:
        return []
    return content.splitlines()[-lines:]


# 与网站一致的主色（见 docs/operations/LAUNCHER_MANAGEMENT_BACKEND_DESIGN.md）
COLOR_HEADER = "#713eff"
COLOR_BG = "#f0f2f5"
COLOR_CARD = "#ffffff"
COLOR_RUNNING = "#52c41a"
COLOR_TEXT = "#262626"
COLOR_TEXT_SEC = "#8c8c8c"
FONT_UI = ("Microsoft YaHei UI", 10)
FONT_TITLE = ("Microsoft YaHei UI", 16, "bold")
FONT_LOG = ("Consolas", 10)


def _load_header_logo(win: tk.Tk) -> Optional[tk.PhotoImage]:
    """若存在 PNG 则加载为顶栏 Logo；否则返回 None，用文字占位。"""
    base = _root / "human_review" / "web_ui" / "static" / "images"
    for name in ("zensign-logo.png", "logo.png", "favicon.png"):
        p = base / name
        if p.exists():
            try:
                img = tk.PhotoImage(file=str(p))
                # 缩放到合适高度（约 36px）
                w, h = img.width(), img.height()
                if h > 40:
                    scale = 36 / h
                    img = img.subsample(max(1, int(1 / scale)), max(1, int(1 / scale)))
                return img
            except Exception:
                pass
    try:
        from PIL import Image, ImageTk
        ico = base / "favicon.ico"
        if ico.exists():
            img = Image.open(ico)
            try:
                resample = Image.Resampling.LANCZOS
            except AttributeError:
                resample = Image.ANTIALIAS
            img = img.resize((36, 36), resample)
            if img.mode != "RGBA":
                img = img.convert("RGBA")
            return ImageTk.PhotoImage(img)
    except Exception:
        pass
    return None


class LauncherApp:
    def __init__(self):
        self.win = tk.Tk()
        self.win.title("OneTake 启动器")
        self.win.minsize(800, 560)
        self.win.geometry("960x680")
        self.win.configure(bg=COLOR_BG)
        # 窗口图标
        _ico = _root / "human_review" / "web_ui" / "static" / "images" / "favicon.ico"
        if _ico.exists():
            try:
                self.win.iconbitmap(str(_ico))
            except Exception:
                pass
        self.manager = get_manager()
        self._logo_img = None
        self._build_style()
        self._build_ui()
        self._refresh_status()

    def _build_style(self):
        style = ttk.Style()
        style.theme_use("vista" if sys.platform == "win32" else "clam")
        style.configure(".", font=FONT_UI, background=COLOR_BG)
        style.configure("TFrame", background=COLOR_BG)
        style.configure("TLabel", background=COLOR_BG, foreground=COLOR_TEXT)
        style.configure("TLabelFrame", background=COLOR_BG, font=("Microsoft YaHei UI", 11, "bold"))
        style.configure("TLabelFrame.Label", background=COLOR_BG, foreground=COLOR_TEXT)
        style.configure("TButton", padding=(12, 8), font=FONT_UI)
        style.map("TButton", background=[("active", "#e8e0ff")])

    def _build_ui(self):
        # 顶栏：主色 + Logo + 标题
        header = tk.Frame(self.win, bg=COLOR_HEADER, height=56)
        header.pack(fill=tk.X)
        header.pack_propagate(False)
        # Logo（有图用图，无图用文字占位）
        self._logo_img = _load_header_logo(self.win)
        if self._logo_img:
            tk.Label(header, image=self._logo_img, bg=COLOR_HEADER).pack(side=tk.LEFT, padx=(20, 12), pady=10)
        else:
            tk.Label(
                header, text="◆", bg=COLOR_HEADER, fg="#e8e0ff",
                font=("Segoe UI Symbol", 20),
            ).pack(side=tk.LEFT, padx=(20, 8), pady=10)
        tk.Label(
            header, text="OneTake 启动器",
            bg=COLOR_HEADER, fg="white", font=FONT_TITLE,
        ).pack(side=tk.LEFT, pady=10)

        main = ttk.Frame(self.win, padding=20)
        main.pack(fill=tk.BOTH, expand=True)

        # 状态区：两列卡片式
        status_frame = ttk.LabelFrame(main, text="运行状态", padding=12)
        status_frame.pack(fill=tk.X, pady=(0, 16))
        row_status = ttk.Frame(status_frame)
        row_status.pack(fill=tk.X)
        self.status_labels = {}
        for i, task in enumerate(("dev", "prod")):
            port = TASKS[task]["port"]
            name = "开发环境" if task == "dev" else "生产环境"
            cell = ttk.Frame(row_status)
            cell.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 24) if i == 0 else (0, 0))
            ttk.Label(cell, text=f"{name} (端口 {port})", font=("Microsoft YaHei UI", 10, "bold")).pack(anchor=tk.W)
            lb = ttk.Label(cell, text="未运行", foreground=COLOR_TEXT_SEC)
            lb.pack(anchor=tk.W)
            self.status_labels[task] = lb

        phase_frame = ttk.LabelFrame(main, text="启动历史与实时模块", padding=12)
        phase_frame.pack(fill=tk.X, pady=(0, 16))
        phase_row = ttk.Frame(phase_frame)
        phase_row.pack(fill=tk.X, pady=(0, 8))
        self.phase_labels = {}
        for i, task in enumerate(("dev", "prod")):
            name = "开发链路" if task == "dev" else "生产链路"
            cell = ttk.Frame(phase_row)
            cell.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 24) if i == 0 else (0, 0))
            ttk.Label(cell, text=name, font=("Microsoft YaHei UI", 10, "bold")).pack(anchor=tk.W)
            lb = ttk.Label(cell, text="启动历史阶段: unknown", foreground=COLOR_TEXT_SEC)
            lb.pack(anchor=tk.W)
            self.phase_labels[task] = lb

        module_row = ttk.Frame(phase_frame)
        module_row.pack(fill=tk.X)
        self.module_labels = {}
        for i, (module, title) in enumerate(
            (
                ("daemon_8099", "Daemon"),
                ("video_worker", "Video Worker"),
                ("background_scheduler", "Scheduler"),
                ("health_monitor", "Health Monitor"),
                ("startup_recovery", "Startup Recovery"),
            )
        ):
            cell = ttk.Frame(module_row)
            cell.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 12) if i < 4 else (0, 0))
            ttk.Label(cell, text=title, font=("Microsoft YaHei UI", 10, "bold")).pack(anchor=tk.W)
            lb = ttk.Label(cell, text="状态: unknown", foreground=COLOR_TEXT_SEC)
            lb.pack(anchor=tk.W)
            self.module_labels[module] = lb

        # 操作区：两行按钮，更清晰
        btn_frame = ttk.Frame(main)
        btn_frame.pack(fill=tk.X, pady=(0, 16))
        row1 = ttk.Frame(btn_frame)
        row1.pack(fill=tk.X, pady=(0, 8))
        ttk.Button(row1, text="启动开发 (8000)", command=lambda: self._run("dev")).pack(side=tk.LEFT, padx=(0, 8))
        ttk.Button(row1, text="停止开发", command=lambda: self._stop("dev")).pack(side=tk.LEFT, padx=(0, 8))
        ttk.Button(row1, text="重启开发", command=lambda: self._restart("dev")).pack(side=tk.LEFT, padx=(0, 16))
        ttk.Separator(row1, orient=tk.VERTICAL).pack(side=tk.LEFT, fill=tk.Y, padx=8)
        ttk.Button(row1, text="启动生产 (8001)", command=lambda: self._run("prod")).pack(side=tk.LEFT, padx=(0, 8))
        ttk.Button(row1, text="停止生产", command=lambda: self._stop("prod")).pack(side=tk.LEFT, padx=(0, 8))
        ttk.Button(row1, text="重启生产", command=lambda: self._restart("prod")).pack(side=tk.LEFT, padx=(0, 16))
        ttk.Separator(row1, orient=tk.VERTICAL).pack(side=tk.LEFT, fill=tk.Y, padx=8)
        ttk.Button(row1, text="刷新状态", command=self._refresh_status).pack(side=tk.LEFT)

        # 日志区：加大面积、清晰边框
        log_frame = ttk.LabelFrame(main, text="日志（最近 300 行）", padding=10)
        log_frame.pack(fill=tk.BOTH, expand=True)
        log_toolbar = ttk.Frame(log_frame)
        log_toolbar.pack(fill=tk.X, pady=(0, 8))
        self.log_task = tk.StringVar(value="dev")
        ttk.Label(log_toolbar, text="选择环境：").pack(side=tk.LEFT, padx=(0, 6))
        ttk.Combobox(log_toolbar, textvariable=self.log_task, values=["dev", "prod"], state="readonly", width=8).pack(side=tk.LEFT, padx=(0, 12))
        ttk.Button(log_toolbar, text="刷新日志", command=self._refresh_log).pack(side=tk.LEFT)
        self.log_text = scrolledtext.ScrolledText(
            log_frame, wrap=tk.WORD, font=FONT_LOG,
            height=22, padx=10, pady=10,
            bg=COLOR_CARD, fg=COLOR_TEXT, insertbackground=COLOR_TEXT,
            relief=tk.FLAT, borderwidth=0,
        )
        self.log_text.pack(fill=tk.BOTH, expand=True)

    def _refresh_status(self):
        st = self.manager.status()
        for task, lb in self.status_labels.items():
            s = st.get(task, {})
            if s.get("running"):
                pid = s.get("pid")
                text = f"● 运行中 (PID {pid})" if pid else f"● 运行中 (端口 {s.get('port', '')} 已监听)"
                lb.config(text=text, foreground=COLOR_RUNNING)
            else:
                lb.config(text="○ 未运行", foreground=COLOR_TEXT_SEC)
        for task, lb in self.phase_labels.items():
            startup = (st.get("startup") or {}).get(task, {})
            phase = startup.get("current_phase") or "unknown"
            phase_rank = int(startup.get("phase_rank") or 0)
            color = COLOR_RUNNING if phase_rank >= 2 else COLOR_TEXT_SEC
            lb.config(text=f"启动历史阶段: {phase}", foreground=color)
        for module, lb in self.module_labels.items():
            module_status = (st.get("modules") or {}).get(module, {})
            state = module_status.get("state") or module_status.get("status") or "unknown"
            color = COLOR_RUNNING if state in {"running", "online"} else COLOR_TEXT_SEC
            lb.config(text=f"状态: {state}", foreground=color)

    def _run(self, task: str):
        ok, msg = self.manager.run(task)
        if ok:
            messagebox.showinfo("启动", msg)
            self._refresh_status()
            self.log_task.set(task)
            self._refresh_log()
        else:
            messagebox.showerror("启动失败", msg)

    def _stop(self, task: str):
        ok, msg = self.manager.stop(task)
        if ok:
            messagebox.showinfo("停止", msg)
            self._refresh_status()
            self._refresh_log()
        else:
            messagebox.showerror("停止失败", msg)

    def _restart(self, task: str):
        name = "开发" if task == "dev" else "生产"
        self.win.config(cursor="watch")
        self.win.update()
        try:
            self.manager.stop(task)
            time.sleep(1.5)
            ok, msg = self.manager.run(task)
            self._refresh_status()
            self.log_task.set(task)
            self._refresh_log()
            if ok:
                messagebox.showinfo("重启", f"{name}环境已重启。{msg}")
            else:
                messagebox.showerror("重启失败", msg)
        finally:
            self.win.config(cursor="")

    def _refresh_log(self):
        task = self.log_task.get()
        path = self.manager.get_log_path(task)
        self.log_text.delete("1.0", tk.END)
        if path:
            for line in _tail_lines(path, 300):
                self.log_text.insert(tk.END, line + "\n")
        else:
            self.log_text.insert(tk.END, f"暂无 {task} 的日志。\n")

    def run(self):
        self._refresh_log()
        self.win.mainloop()


def _acquire_launcher_singleton() -> None:
    """
    Launcher 单实例锁（见 .cursor/rules/port-keepalive-sop.mdc §P4_LAUNCHER_LOCK）。

    多 launcher 并存时，每个 launcher 都会对 8000/8001 做 ensure_port_available →
    互相 taskkill /F /T 循环。只保留 1 个 launcher 即可消除此循环。
    """
    if os.getenv("SIQQIS_SKIP_LAUNCHER_SINGLETON", "").strip().lower() in {"1", "true", "yes", "on"}:
        return
    try:
        from utils.single_instance import acquire_named_lock
    except Exception:
        return
    lock = acquire_named_lock("onetake-launcher")
    if lock.acquired:
        # 持有引用到进程结束；依附到 tkinter root 之前先放到模块级
        globals()["_LAUNCHER_LOCK"] = lock
        return

    owner_hint = f"PID {lock.owner_pid}" if lock.owner_pid else "未知 PID"
    message = (
        "检测到另一个 OneTake 启动器已在运行 "
        f"({owner_hint})。\n\n"
        "重复开启 launcher 会触发 8000/8001 互杀重启循环。\n"
        "请切回已打开的 launcher 窗口；或关闭它后再重开。"
    )
    try:
        import tkinter as _tk
        from tkinter import messagebox as _mb
        _r = _tk.Tk()
        _r.withdraw()
        _mb.showerror("OneTake 启动器已在运行", message)
        _r.destroy()
    except Exception:
        print(f"[launcher] {message}")
    sys.exit(2)


if __name__ == "__main__":
    _acquire_launcher_singleton()
    LauncherApp().run()
