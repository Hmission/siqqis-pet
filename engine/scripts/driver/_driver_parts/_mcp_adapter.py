# ─────────────────────────────────────────────────────────
# WindowsMCPAdapter: Windows MCP Server UI 操控
# ─────────────────────────────────────────────────────────
_WIN_MCP_EXE = PROJECT_ROOT / "tools" / "windows-mcp" / "Sbroenne.WindowsMcp.exe"


class WindowsMCPAdapter:
    """Windows MCP Server 适配器 — 语义 UI 操控。

    通过 stdio JSON-RPC 2.0 调用 Sbroenne.WindowsMcp.exe，
    使用 Windows UI Automation API 控制桌面应用（按名称而非坐标）。
    """

    def __init__(self):
        self._proc: Optional[subprocess.Popen] = None
        self._req_id = 0
        self._init_failed = False

    @property
    def available(self) -> bool:
        return _WIN_MCP_EXE.exists() and not self._init_failed

    def _ensure_running(self) -> bool:
        if self._init_failed:
            return False
        if self._proc and self._proc.poll() is None:
            return True
        if not _WIN_MCP_EXE.exists():
            return False
        try:
            self._proc = subprocess.Popen(
                [str(_WIN_MCP_EXE)],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                cwd=str(PROJECT_ROOT),
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
            init_msg = {
                "jsonrpc": "2.0",
                "method": "initialize",
                "id": 0,
                "params": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "clientInfo": {"name": "siqqis", "version": "1.0"},
                },
            }
            self._send(init_msg)
            resp = self._recv(timeout=3.0)
            if resp and "result" in resp:
                self._send({"jsonrpc": "2.0", "method": "notifications/initialized"})
                return True
            self._kill_proc()
            self._init_failed = True
            return False
        except Exception as e:
            logger.error("WindowsMCP start failed: %s", e)
            self._kill_proc()
            self._init_failed = True
            return False

    def _kill_proc(self):
        if self._proc:
            try:
                self._proc.kill()
            except Exception:
                pass
            self._proc = None

    def _send(self, obj: Dict):
        if not self._proc or not self._proc.stdin:
            return
        data = json.dumps(obj)
        msg = f"Content-Length: {len(data.encode())}\r\n\r\n{data}"
        self._proc.stdin.write(msg.encode())
        self._proc.stdin.flush()

    def _recv(self, timeout: float = 10.0) -> Optional[Dict]:
        if not self._proc or not self._proc.stdout:
            return None
        import select

        if os.name == "nt":
            import threading

            result: List[Optional[str]] = [None]

            def _reader():
                try:
                    header = b""
                    while b"\r\n\r\n" not in header:
                        ch = self._proc.stdout.read(1)  # type: ignore
                        if not ch:
                            return
                        header += ch
                    length = int(header.split(b"Content-Length: ")[1].split(b"\r\n")[0])
                    body = self._proc.stdout.read(length)  # type: ignore
                    result[0] = body.decode()
                except Exception:
                    pass

            t = threading.Thread(target=_reader, daemon=True)
            t.start()
            t.join(timeout=timeout)
            if result[0]:
                return json.loads(result[0])
            return None
        else:
            ready, _, _ = select.select([self._proc.stdout], [], [], timeout)
            if not ready:
                return None
            header = b""
            while b"\r\n\r\n" not in header:
                header += self._proc.stdout.read(1)  # type: ignore
            length = int(header.split(b"Content-Length: ")[1].split(b"\r\n")[0])
            body = self._proc.stdout.read(length)  # type: ignore
            return json.loads(body.decode())

    def _call_tool(self, tool_name: str, args: Dict) -> Dict[str, Any]:
        if not self._ensure_running():
            return {"ok": False, "error": "Windows MCP Server not available"}
        self._req_id += 1
        req = {
            "jsonrpc": "2.0",
            "method": "tools/call",
            "id": self._req_id,
            "params": {"name": tool_name, "arguments": args},
        }
        self._send(req)
        resp = self._recv(timeout=15)
        if not resp:
            return {"ok": False, "error": "timeout waiting for Windows MCP response"}
        if "error" in resp:
            return {"ok": False, "error": resp["error"].get("message", str(resp["error"]))}
        content = resp.get("result", {}).get("content", [])
        text = "\n".join(c.get("text", "") for c in content if c.get("type") == "text")
        return {"ok": True, "result": text}

    def find_window(self, title_contains: str) -> Dict[str, Any]:
        return self._call_tool("window_management", {"command": "find", "query": title_contains})

    def activate_window(self, title_contains: str) -> Dict[str, Any]:
        return self._call_tool("window_management", {"command": "activate", "query": title_contains})

    def click_element(self, window_title: str, element_name: str) -> Dict[str, Any]:
        return self._call_tool("ui_click", {"window": window_title, "element": element_name})

    def type_text(self, window_title: str, element_name: str, text: str) -> Dict[str, Any]:
        return self._call_tool("ui_type", {"window": window_title, "element": element_name, "text": text})

    def send_keys(self, keys: str) -> Dict[str, Any]:
        return self._call_tool("keyboard_control", {"keys": keys})

    def screenshot(self, window_title: str = "") -> Dict[str, Any]:
        args: Dict[str, Any] = {"command": "capture"}
        if window_title:
            args["window"] = window_title
        return self._call_tool("screenshot_control", args)

    def close(self):
        if self._proc:
            try:
                self._proc.terminate()
                self._proc.wait(timeout=5)
            except Exception:
                pass
            self._proc = None


# ─────────────────────────────────────────────────────────
# VSCodeAutoAdapter: 通过 Windows MCP 深度控制 Cursor 编辑器
# ─────────────────────────────────────────────────────────
class VSCodeAutoAdapter:
    """通过 Windows MCP Server 的 UI Automation 控制 Cursor 编辑器内部。

    依赖 WindowsMCPAdapter，实现快捷键操作/命令面板/Terminal 控制。
    """

    def __init__(self, win_mcp: WindowsMCPAdapter):
        self._mcp = win_mcp

    @property
    def available(self) -> bool:
        return self._mcp.available

    def _activate_cursor(self) -> Dict[str, Any]:
        return self._mcp.activate_window("Cursor")

    def open_command_palette(self) -> Dict[str, Any]:
        act = self._activate_cursor()
        if not act["ok"]:
            return act
        return self._mcp.send_keys("ctrl+shift+p")

    def execute_command(self, command_id: str) -> Dict[str, Any]:
        """打开命令面板并执行指定命令。"""
        self.open_command_palette()
        time.sleep(0.5)
        self._mcp.send_keys(command_id)
        time.sleep(0.3)
        return self._mcp.send_keys("enter")

    def toggle_terminal(self) -> Dict[str, Any]:
        self._activate_cursor()
        return self._mcp.send_keys("ctrl+`")

    def run_in_terminal(self, command: str) -> Dict[str, Any]:
        self.toggle_terminal()
        time.sleep(0.5)
        self._mcp.send_keys(command)
        return self._mcp.send_keys("enter")

    def save_file(self) -> Dict[str, Any]:
        self._activate_cursor()
        return self._mcp.send_keys("ctrl+s")

    def open_chat(self) -> Dict[str, Any]:
        """打开 Cursor Chat 面板。"""
        self._activate_cursor()
        return self._mcp.send_keys("ctrl+l")

    def screenshot(self) -> Dict[str, Any]:
        return self._mcp.screenshot("Cursor")


# ─────────────────────────────────────────────────────────
# CursorDriver: 统一驱动入口
# ─────────────────────────────────────────────────────────
# CursorDriver 主体实现见 _driver_main.py（由 __init__.py exec 加载）
