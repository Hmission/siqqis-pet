# ─────────────────────────────────────────────────────────
class CursorCLIAdapter:
    """Cursor CLI 双通道适配器。

    通道 1: cursor (IDE CLI) — 打开文件/diff/状态，无需额外认证
    通道 2: agent (Agent CLI) — 非交互执行/模型选择/JSON输出，需 agent login

    实测可用性矩阵 (Cursor 2.5.20+, Windows):
        cursor --goto file:line       ✅
        cursor -d file1 file2         ✅
        cursor -s / --status          ✅
        cursor --chat                 ✅
        cursor --add-mcp json         ✅
        agent -p + --trust + workspace ⚠️ 需 agent login；无 --mode 时可能长时间无输出
        agent -p --mode ask           ✅ 只读烟测较稳（见 Wave H0）
        agent --output-format json    ⚠️ 需认证
    """

    def __init__(self):
        self._cursor_path = self._find_exe("cursor")
        self._agent_path = self._find_exe("agent")
        self._agent_authed: Optional[bool] = None

    @staticmethod
    def _find_exe(name: str) -> Optional[str]:
        found = shutil.which(name)
        if found:
            return found
        if name == "cursor":
            for p in [
                os.path.expandvars(r"%LOCALAPPDATA%\Programs\cursor\resources\app\bin\cursor.cmd"),
                os.path.expandvars(r"%LOCALAPPDATA%\Programs\cursor\Cursor.exe"),
            ]:
                if Path(p).exists():
                    return p
        elif name == "agent":
            p = os.path.expandvars(r"%LOCALAPPDATA%\cursor-agent\agent.cmd")
            if Path(p).exists():
                return p
        return None

    @property
    def available(self) -> bool:
        return self._cursor_path is not None

    @property
    def agent_available(self) -> bool:
        return self._agent_path is not None

    def check_agent_auth(self) -> bool:
        if self._agent_authed is not None:
            return self._agent_authed
        if not self._agent_path:
            self._agent_authed = False
            return False
        r = self._run_cmd([self._agent_path, "status"], timeout=10)
        self._agent_authed = r["ok"] and "Not logged in" not in r.get("stdout", "")
        return self._agent_authed

    def open_file(
        self, filepath: str, line: Optional[int] = None, reporter: Optional[StepReporter] = None
    ) -> Dict[str, Any]:
        if not self._cursor_path:
            return {"ok": False, "error": "Cursor CLI not found"}
        target = f"{filepath}:{line}" if line else filepath
        if reporter:
            reporter.begin_step(f"打开文件: {filepath}" + (f" L{line}" if line else ""))
        result = self._run_cmd([self._cursor_path, "--goto", target, "--reuse-window"])
        if reporter:
            reporter.finish_step(status="done" if result["ok"] else "failed")
        return result

    @staticmethod
    def _summarize_stream_json_stdout(stdout: str) -> Dict[str, Any]:
        """解析 ``--output-format stream-json`` 行式 JSON，生成尾部文本与事件摘要（限长）。"""
        raw = stdout or ""
        lines = raw.splitlines()
        tail = "\n".join(lines[-48:])[-8000:]
        events: List[Dict[str, Any]] = []
        for line in lines:
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(obj, dict):
                continue
            slim: Dict[str, Any] = {"t": str(obj.get("type", ""))[:48]}
            sub = obj.get("subtype")
            if sub is not None:
                slim["s"] = str(sub)[:72]
            events.append(slim)
        return {"tail": tail, "events": events[-60:]}

    @staticmethod
    def _flush_headless_progress(
        reporter: StepReporter,
        stdout_acc: str,
        stderr_acc: str,
        fmt: str,
    ) -> None:
        """无头运行中写入 current.json，供 /api/execution/status 轮询。"""
        surface: Dict[str, Any] = {
            "execution_host": "headless",
            "headless_running": True,
        }
        if stderr_acc.strip():
            surface["headless_stderr"] = stderr_acc[-4000:]
        if fmt == "stream-json" and stdout_acc.strip():
            summ = CursorCLIAdapter._summarize_stream_json_stdout(stdout_acc)
            surface["headless_stream_tail"] = summ["tail"][-12000:]
            surface["headless_stream_events"] = summ["events"][-80:]
        elif stdout_acc.strip():
            surface["headless_stdout"] = stdout_acc[-8000:]
        reporter.set_execution_surface(surface)

    def run_agent_print(
        self,
        prompt: str,
        workspace: Optional[Path] = None,
        *,
        output_format: str = "text",
        mode: Optional[str] = None,
        model: Optional[str] = None,
        trust: bool = True,
        force: bool = False,
        timeout_sec: Optional[int] = None,
        extra_args: Optional[List[str]] = None,
        reporter: Optional[StepReporter] = None,
    ) -> Dict[str, Any]:
        """无头执行 `agent -p`：捕获 stdout/stderr/退出码，超时杀进程。

        传入 ``reporter`` 时使用 ``Popen`` 流式读取并周期性刷新 ``current.json``，
        便于 8099 前端轮询看到尾部输出（仍受 agent 内部速度限制）。

        ``stream-json`` 时额外填充 ``headless_stream_tail`` / ``headless_stream_events``。

        环境变量：``SIQQIS_AGENT_CLI_TIMEOUT_SEC`` 默认 300（秒）。
        """
        if not self._agent_path:
            return {"ok": False, "error": "agent CLI not found", "execution_host": "headless"}
        ws = (workspace or PROJECT_ROOT).resolve()
        if not ws.is_dir():
            return {"ok": False, "error": f"workspace not a directory: {ws}", "execution_host": "headless"}
        timeout = timeout_sec
        if timeout is None:
            try:
                timeout = int(os.environ.get("SIQQIS_AGENT_CLI_TIMEOUT_SEC", "300"))
            except ValueError:
                timeout = 300
        cmd: List[str] = [self._agent_path, "-p"]
        if trust:
            cmd.append("--trust")
        cmd.extend(["--workspace", str(ws)])
        cmd.extend(["--output-format", output_format])
        if mode:
            cmd.extend(["--mode", mode])
        if model:
            cmd.extend(["--model", model])
        if force:
            cmd.append("--force")
        if extra_args:
            cmd.extend(list(extra_args))
        cmd.append(prompt)
        fmt = (output_format or "text").strip().lower()

        if reporter is None:
            return self._run_agent_print_blocking(cmd, ws, timeout, fmt)

        return self._run_agent_print_streaming(cmd, ws, timeout, fmt, reporter)

    def _run_agent_print_blocking(
        self,
        cmd: List[str],
        ws: Path,
        timeout: int,
        fmt: str,
    ) -> Dict[str, Any]:
        kwargs: Dict[str, Any] = {
            "capture_output": True,
            "text": True,
            "timeout": timeout,
            "cwd": str(ws),
        }
        if os.name == "nt":
            kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
        try:
            proc = subprocess.run(cmd, **kwargs)
            out: Dict[str, Any] = {
                "ok": proc.returncode == 0,
                "returncode": proc.returncode,
                "stdout": proc.stdout or "",
                "stderr": proc.stderr or "",
                "execution_host": "headless",
                "timeout_sec": timeout,
                "output_format_used": fmt,
            }
            if fmt == "stream-json" and proc.stdout:
                summ = self._summarize_stream_json_stdout(proc.stdout)
                out["headless_stream_tail"] = summ["tail"]
                out["headless_stream_events"] = summ["events"]
            return out
        except subprocess.TimeoutExpired as e:
            so = (e.stdout or "") if e.stdout else ""
            se = (e.stderr or "") if e.stderr else ""
            tout: Dict[str, Any] = {
                "ok": False,
                "error": f"timeout after {timeout}s",
                "returncode": None,
                "stdout": so,
                "stderr": se,
                "execution_host": "headless",
                "timeout_sec": timeout,
                "output_format_used": fmt,
            }
            if fmt == "stream-json" and so:
                summ = self._summarize_stream_json_stdout(so)
                tout["headless_stream_tail"] = summ["tail"]
                tout["headless_stream_events"] = summ["events"]
            return tout
        except FileNotFoundError:
            return {"ok": False, "error": f"executable not found: {cmd[0]}", "execution_host": "headless"}
        except Exception as e:
            return {"ok": False, "error": str(e), "execution_host": "headless"}

    def _run_agent_print_streaming(
        self,
        cmd: List[str],
        ws: Path,
        timeout: int,
        fmt: str,
        reporter: StepReporter,
    ) -> Dict[str, Any]:
        """Popen + 线程读流，周期性刷新 StepReporter。"""
        popen_kw: Dict[str, Any] = {
            "stdout": subprocess.PIPE,
            "stderr": subprocess.PIPE,
            "text": True,
            "cwd": str(ws),
        }
        if os.name == "nt":
            popen_kw["creationflags"] = subprocess.CREATE_NO_WINDOW
        try:
            proc = subprocess.Popen(cmd, **popen_kw)  # noqa: S603
        except FileNotFoundError:
            return {"ok": False, "error": f"executable not found: {cmd[0]}", "execution_host": "headless"}
        except Exception as e:
            return {"ok": False, "error": str(e), "execution_host": "headless"}

        out_lines: List[str] = []
        err_lines: List[str] = []
        io_lock = threading.Lock()

        def _pump(stream, acc: List[str]) -> None:
            try:
                for line in stream:
                    with io_lock:
                        acc.append(line)
            except Exception:
                pass
            finally:
                try:
                    stream.close()
                except Exception:
                    pass

        assert proc.stdout is not None and proc.stderr is not None
        t_out = threading.Thread(target=_pump, args=(proc.stdout, out_lines), daemon=True)
        t_err = threading.Thread(target=_pump, args=(proc.stderr, err_lines), daemon=True)
        t_out.start()
        t_err.start()

        start = time.monotonic()
        last_flush = start
        timed_out = False
        try:
            while True:
                now = time.monotonic()
                if now - start > timeout:
                    timed_out = True
                    proc.kill()
                    break
                ret = proc.poll()
                if now - last_flush >= 0.35:
                    with io_lock:
                        so = "".join(out_lines)
                        se = "".join(err_lines)
                    self._flush_headless_progress(reporter, so, se, fmt)
                    last_flush = now
                if ret is not None:
                    break
                time.sleep(0.1)
        finally:
            if proc.poll() is None:
                try:
                    proc.wait(timeout=2)
                except Exception:
                    pass
            t_out.join(timeout=120)
            t_err.join(timeout=120)

        with io_lock:
            so_full = "".join(out_lines)
            se_full = "".join(err_lines)
        rc = proc.returncode
        if timed_out:
            tout: Dict[str, Any] = {
                "ok": False,
                "error": f"timeout after {timeout}s",
                "returncode": None,
                "stdout": so_full,
                "stderr": se_full,
                "execution_host": "headless",
                "timeout_sec": timeout,
                "output_format_used": fmt,
            }
            if fmt == "stream-json" and so_full:
                summ = self._summarize_stream_json_stdout(so_full)
                tout["headless_stream_tail"] = summ["tail"]
                tout["headless_stream_events"] = summ["events"]
            self._flush_headless_progress(reporter, so_full, se_full, fmt)
            return tout

        out: Dict[str, Any] = {
            "ok": (rc == 0),
            "returncode": rc,
            "stdout": so_full,
            "stderr": se_full,
            "execution_host": "headless",
            "timeout_sec": timeout,
            "output_format_used": fmt,
        }
        if fmt == "stream-json" and so_full:
            summ = self._summarize_stream_json_stdout(so_full)
            out["headless_stream_tail"] = summ["tail"]
            out["headless_stream_events"] = summ["events"]
        self._flush_headless_progress(reporter, so_full, se_full, fmt)
        return out

    def execute_agent_command(
        self,
        prompt: str,
        scope: Optional[List[str]] = None,
        model: str = "claude-opus-4-6",
        reporter: Optional[StepReporter] = None,
        yolo: bool = False,
        vscode: Optional["VSCodeAutoAdapter"] = None,
    ) -> Dict[str, Any]:
        """执行开发任务：默认仍走 IDE；无头请用 ``run_agent_print`` 或 ``forward(..., execution_host='headless')``。"""
        if reporter:
            reporter.begin_step(f"Agent 执行: {prompt[:60]}...")
        full_prompt = (f"[scope: {', '.join(scope)}] {prompt}") if scope else prompt
        return self._execute_via_ide(full_prompt, reporter, vscode=vscode)

    def _execute_via_ide(
        self, prompt: str, reporter: Optional[StepReporter] = None, vscode: Optional["VSCodeAutoAdapter"] = None
    ) -> Dict[str, Any]:
        """IDE 模式：打开 Cursor → 用 MCP 自动粘贴到 Agent Chat。"""
        if not self._cursor_path:
            if reporter:
                reporter.finish_step(status="failed", error="Cursor IDE not found")
            return {"ok": False, "error": "Cursor IDE not found"}

        prompt_file = PROJECT_ROOT / ".tmp_cursor_prompt.md"
        prompt_file.write_text(prompt, encoding="utf-8")
        try:
            subprocess.Popen(
                [self._cursor_path, "--reuse-window", str(PROJECT_ROOT)],
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
        except Exception as e:
            logger.warning("Failed to launch Cursor: %s", e)
        time.sleep(1)

        auto_pasted = False
        mcp_ok = vscode and vscode.available
        if mcp_ok:
            try:
                subprocess.run(["clip.exe"], input=prompt.encode("utf-16le"), check=True, timeout=5)
                r = vscode.open_chat()
                if not r.get("ok"):
                    raise RuntimeError(f"open_chat failed: {r.get('error')}")
                time.sleep(1)
                r = vscode._mcp.send_keys("ctrl+v")
                if not r.get("ok"):
                    raise RuntimeError(f"paste failed: {r.get('error')}")
                time.sleep(0.5)
                r = vscode._mcp.send_keys("enter")
                if not r.get("ok"):
                    raise RuntimeError(f"enter failed: {r.get('error')}")
                auto_pasted = True
                logger.info("[ide] auto-paste success")
            except Exception as e:
                logger.info("[ide] MCP auto-paste unavailable: %s", e)

        if auto_pasted:
            result = {
                "ok": True,
                "mode": "ide_auto",
                "message": "任务已自动粘贴到 Cursor Agent Chat 并提交。",
                "prompt_preview": prompt[:200],
                "handoff": {
                    "target_host": "cursor",
                    "handoff_type": "auto_submit",
                    "control_mode": "delegated_auto",
                    "fallback_level": "none",
                    "status": "submitted",
                },
            }
            if reporter:
                reporter.finish_step(status="done", diff=f"[自动提交] {prompt[:200]}")
        else:
            result = {
                "ok": True,
                "mode": "ide_handoff",
                "message": "任务已写入 .tmp_cursor_prompt.md，请手动粘贴到 Cursor Agent Chat。",
                "prompt_file": str(prompt_file),
                "prompt_preview": prompt[:200],
                "handoff": {
                    "target_host": "cursor",
                    "handoff_type": "manual_handoff",
                    "control_mode": "manual_handoff",
                    "fallback_level": "manual",
                    "status": "pending_operator",
                    "prompt_file": str(prompt_file),
                },
            }
            if reporter:
                reporter.finish_step(status="done", diff=f"[手动模式] 任务已准备:\n{prompt[:200]}")
        return result

    def diff_file(self, filepath: str, reporter: Optional[StepReporter] = None) -> Dict[str, Any]:
        if reporter:
            reporter.begin_step(f"获取 diff: {filepath}")
        result = self._run_cmd(["git", "diff", "--", filepath])
        if reporter:
            reporter.finish_step(diff=result.get("stdout", "")[:2000])
        return result

    def focus_cursor(self, filepath: str = "", line: int = 0) -> Dict[str, Any]:
        """聚焦 Cursor 窗口到指定文件行（"接管"功能）。"""
        if not self._cursor_path:
            return {"ok": False, "error": "Cursor CLI not found"}
        args = [self._cursor_path]
        if filepath:
            target = f"{filepath}:{line}" if line else filepath
            args.extend(["--goto", target])
        args.append("--reuse-window")
        return self._run_cmd(args)

    def get_cursor_status(self) -> Dict[str, Any]:
        if not self._cursor_path:
            return {"ok": False, "error": "Cursor CLI not found"}
        return self._run_cmd([self._cursor_path, "--status"], timeout=15)

    @staticmethod
    def _extract_diff_from_output(output: str) -> str:
        lines = output.split("\n")
        diff_lines = []
        in_diff = False
        for line in lines:
            if line.startswith("+++") or line.startswith("---") or line.startswith("diff --git"):
                in_diff = True
            if in_diff:
                diff_lines.append(line)
                if not line.startswith(("+", "-", "@", "diff", " ")) and line.strip():
                    in_diff = False
        return "\n".join(diff_lines) if diff_lines else ""

    @staticmethod
    def _run_cmd(cmd: List[str], timeout: int = 60) -> Dict[str, Any]:
        try:
            kwargs: Dict[str, Any] = {
                "capture_output": True,
                "text": True,
                "timeout": timeout,
                "cwd": str(PROJECT_ROOT),
            }
            if os.name == "nt":
                kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
            proc = subprocess.run(cmd, **kwargs)
            return {
                "ok": proc.returncode in (0, -1),
                "returncode": proc.returncode,
                "stdout": proc.stdout,
                "stderr": proc.stderr,
            }
        except subprocess.TimeoutExpired:
            return {"ok": False, "error": f"timeout after {timeout}s"}
        except FileNotFoundError:
            return {"ok": False, "error": f"executable not found: {cmd[0]}"}
        except Exception as e:
            return {"ok": False, "error": str(e)}
