import psutil, os

me = os.getpid()
rows = []
for p in psutil.process_iter(["pid", "name", "cmdline", "create_time", "memory_info"]):
    try:
        name = (p.info.get("name") or "").lower()
        if name not in ("python.exe", "pythonw.exe"):
            continue
        if p.info["pid"] == me:
            continue
        cmd = " ".join(p.info.get("cmdline") or [])
        if any(
            k in cmd for k in ("cursor_user_data", "cursor_main_db", "archive.py", "slim.py", "probe.py", "Cursor清理")
        ):
            mb = p.info["memory_info"].rss / 1048576
            rows.append((p.info["pid"], mb, cmd[:240]))
    except Exception:
        continue
for pid, mb, cmd in rows:
    print(f"PID={pid}  RSS={mb:.0f}MB  {cmd}")
print(f"\ntotal={len(rows)} cleanup-related python procs")
