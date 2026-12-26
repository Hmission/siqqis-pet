class CursorDriver:
    """Cursor IDE 统一驱动。

    使用方式:
        driver = CursorDriver()
        result = driver.dispatch({
            "action": "agent_execute",
            "prompt": "修改 api/settings_router.py 第42行",
            "scope": ["api/"],
            "model": "claude-opus-4-6",
            "agent_id": "ye-xiao",
            "agent_name": "夜枭",
            "risk_level": "low",
        })
    """

    # 高风险操作列表
    HIGH_RISK_PATTERNS = [
        "store",
        "database",
        "db",
        "schema",
        "migration",
        "permission",
        "auth",
        "delete",
        "drop",
        "remove",
        "api contract",
        "breaking change",
    ]

    def __init__(self):
        self.cli = CursorCLIAdapter()
        self.mcp = WindowsMCPAdapter()
        self.vscode = VSCodeAutoAdapter(self.mcp)
        self.forwarder = PromptForwarder()

    @staticmethod
    def _task_execution_host(task: Dict[str, Any]) -> str:
        h = task.get("execution_host")
        if isinstance(h, str) and h.strip().lower() in SUPPORTED_EXECUTION_HOSTS:
            return h.strip().lower()
        env_h = (os.environ.get("SIQQIS_EXECUTION_HOST_DEFAULT") or "").strip().lower()
        if env_h in SUPPORTED_EXECUTION_HOSTS:
            return env_h
        return "ide"

    @staticmethod
    def _task_ops_degrade_flag(task: Dict[str, Any]) -> Optional[bool]:
        v = task.get("ops_degrade_to_cursor")
        if v is None:
            return None
        return bool(v)

    @staticmethod
    def _merge_conversation_resume_args(task: Dict[str, Any]) -> Dict[str, Any]:
        """conversation_id → headless_options.extra_args 追加 ``--resume``（若尚未指定）。"""
        t = dict(task)
        cid = t.get("conversation_id")
        if not cid:
            return t
        if CursorDriver._task_execution_host(t) == CURSOR_SDK_LOCAL_HOST:
            ho = dict(t.get("headless_options") or {})
            ho.setdefault("conversation_id", str(cid))
            if "sdk_agent_id" not in ho:
                candidate = str(t.get("agent_id") or "").strip()
                try:
                    from scripts.agent.agent_router_registry import AGENT_REGISTRY

                    if candidate in AGENT_REGISTRY:
                        ho["sdk_agent_id"] = candidate
                except Exception:
                    pass
            t["headless_options"] = ho
            return t
        ho = dict(t.get("headless_options") or {})
        xargs = list(ho.get("extra_args") or [])
        flat = " ".join(str(x) for x in xargs)
        if "--resume" not in flat and "--continue" not in flat:
            xargs.extend(["--resume", str(cid)])
        ho["extra_args"] = xargs
        t["headless_options"] = ho
        return t

    @staticmethod
    def _execution_surface_for_panel(result: Dict[str, Any], task: Dict[str, Any]) -> Dict[str, Any]:
        """供 8099 执行卡片展示：宿主、无头输出、回退标记等。"""
        surface: Dict[str, Any] = {}
        if isinstance(task.get("entry_contract"), dict):
            surface["entry_contract"] = task["entry_contract"]
        if isinstance(task.get("context_packet"), dict):
            surface["context_packet"] = task["context_packet"]
        if isinstance(task.get("host_health"), dict):
            surface["host_health"] = task["host_health"]
        mode = str(result.get("mode") or "")
        eh = result.get("execution_host")
        if eh is None:
            eh = "headless" if mode == "headless" else "ide"
        surface["execution_host"] = eh
        if mode == "headless":
            surface["headless_running"] = False
        if result.get("fallback_from_headless"):
            surface["fallback_from_headless"] = True
        if result.get("fallback_from_sdk"):
            surface["fallback_from_sdk"] = True
        if result.get("headless_error"):
            surface["headless_error"] = str(result.get("headless_error"))[:2000]
        if result.get("sdk_error"):
            surface["sdk_error"] = str(result.get("sdk_error"))[:4000]
        if result.get("sdk_result_status"):
            surface["sdk_result_status"] = str(result.get("sdk_result_status"))[:64]
        if result.get("sdk_agent_id"):
            surface["sdk_agent_id"] = str(result.get("sdk_agent_id"))[:64]
        sdk_tail = result.get("sdk_events_tail")
        if isinstance(sdk_tail, list):
            surface["sdk_events_tail"] = sdk_tail[-40:]
        code = result.get("headless_exit_code")
        if code is not None:
            surface["headless_exit_code"] = code
        out = result.get("stdout")
        if isinstance(out, str) and out.strip():
            cap = 3000 if result.get("headless_stream_events") else 8000
            surface["headless_stdout"] = out[:cap]
        err_out = result.get("stderr")
        if isinstance(err_out, str) and err_out.strip():
            surface["headless_stderr"] = err_out[:4000]
        st = result.get("headless_stream_tail")
        if isinstance(st, str) and st.strip():
            surface["headless_stream_tail"] = st[:12000]
        ev = result.get("headless_stream_events")
        if isinstance(ev, list):
            surface["headless_stream_events"] = ev[:80]
        ofu = result.get("output_format_used")
        if isinstance(ofu, str) and ofu.strip():
            surface["headless_output_format"] = ofu[:32]
        cid = task.get("conversation_id")
        if cid:
            surface["conversation_id"] = str(cid)
        oerr = result.get("ops_llm_errors")
        if isinstance(oerr, list) and oerr:
            surface["ops_llm_errors"] = [str(x) for x in oerr[:12]]
        if result.get("ops_degraded_from_llm"):
            surface["ops_degraded_from_llm"] = True
        if result.get("ops_rule_fallback"):
            surface["ops_rule_fallback"] = True
        return surface

    @staticmethod
    def _reporter_apply_cursor_result(
        reporter: Optional[StepReporter], result: Dict[str, Any], task: Dict[str, Any]
    ) -> None:
        if reporter is None:
            return
        try:
            reporter.set_execution_surface(CursorDriver._execution_surface_for_panel(result, task))
        except Exception as e:
            logger.warning("set_execution_surface failed: %s", e)

    @property
    def status(self) -> Dict[str, Any]:
        data = {
            "cli": {
                "available": self.cli.available,
                "path": self.cli._cursor_path,
                "agent_available": self.cli.agent_available,
                "agent_path": self.cli._agent_path,
                "agent_authenticated": self.cli.check_agent_auth(),
            },
            "mcp": {"available": self.mcp.available},
            "vscode": {"available": self.vscode.available},
            "forwarder": {
                "available": self.forwarder.available,
                "llm_available": self.forwarder.llm_available,
                "llm_candidate_count": len(self.forwarder._collect_llm_candidates()),
                "modes": ["ops_direct", "code_forward", "needs_confirmation"],
                "context_tokens": self.forwarder._context_tokens,
            },
            "cursor_sdk_local": {
                "available": (PROJECT_ROOT / "tools" / "cursor_sdk_runner").is_dir(),
                "bridge": str(PROJECT_ROOT / "scripts" / "agent" / "cursor_sdk_local_bridge.py"),
                "api_key_configured": bool(os.environ.get("CURSOR_API_KEY")),
            },
        }
        data["host_health"] = build_host_health(data)
        return data

    def dispatch(self, task: Dict[str, Any]) -> Dict[str, Any]:
        """分发任务到适配器执行。

        task 结构:
            action: open_file | agent_execute | diff | status
            prompt: 任务描述（agent_execute 用）
            scope: 限定范围列表
            model: 模型指定
            agent_id / agent_name: 当前智能体
            risk_level: low | high（高风险需确认）
            filepath / line: 文件操作用
            execution_host: ide | headless | cursor-sdk-local（默认 ide；仅 code_forward 走非 IDE）
            headless_options: 透传非 IDE 宿主参数（timeout_sec、output_format、mode、sdk_agent_id 等）
            headless_fallback_ide: 无头失败时是否改送 IDE（默认 True）
            conversation_id: 可选，无头时自动追加 agent ``--resume``
        """
        action = task.get("action", "status")
        task_id = task.get("task_id") or str(uuid.uuid4())[:8]

        if action == "status":
            return {"ok": True, "status": self.status, "task_id": task_id}

        reporter = StepReporter(
            task_id=task_id,
            agent_id=task.get("agent_id", ""),
            agent_name=task.get("agent_name", ""),
            total_steps=task.get("total_steps", 1),
            target_files=task.get("scope") or [],
        )
        try:
            runtime_status = self.status
            reporter.set_execution_surface(
                {
                    "host_health": (
                        task.get("host_health")
                        if isinstance(task.get("host_health"), dict)
                        else runtime_status.get("host_health")
                    ),
                    "entry_contract": (
                        task.get("entry_contract") if isinstance(task.get("entry_contract"), dict) else None
                    ),
                    "context_packet": (
                        task.get("context_packet") if isinstance(task.get("context_packet"), dict) else None
                    ),
                }
            )
        except Exception as e:
            logger.warning("set initial execution surface failed: %s", e)

        if action == "open_file":
            result = self.cli.open_file(
                task.get("filepath", ""),
                line=task.get("line"),
                reporter=reporter,
            )
            reporter.finish_task("success" if result["ok"] else "failed")
            return result

        if action == "agent_execute":
            merged = self._merge_conversation_resume_args(dict(task))
            target_files = merged.get("scope") or []
            result = self.forwarder.forward(
                merged.get("prompt", ""),
                target_files,
                vscode=self.vscode,
                cli=self.cli,
                reporter=reporter,
                execution_host=self._task_execution_host(merged),
                headless_options=merged.get("headless_options"),
                headless_fallback_ide=bool(merged.get("headless_fallback_ide", True)),
                ops_degrade_to_cursor=self._task_ops_degrade_flag(merged),
            )
            status = "success" if result["ok"] else "failed"
            if result.get("mode") == "awaiting_confirmation":
                status = "awaiting_confirmation"
            self._reporter_apply_cursor_result(reporter, result, merged)
            reporter.finish_task(status, summary=result.get("message", "")[:100])
            return result

        if action == "confirm_forward":
            fw_task_id = task.get("confirm_task_id", "")
            pending = self.forwarder._pending_confirmations.get(fw_task_id, {})
            reporter.set_target_files(pending.get("target_files") or [])
            result = self.forwarder.confirm_and_forward(fw_task_id, vscode=self.vscode, cli=self.cli, reporter=reporter)
            surface_task = {**task, "conversation_id": task.get("conversation_id") or pending.get("conversation_id")}
            self._reporter_apply_cursor_result(reporter, result, surface_task)
            reporter.finish_task("success" if result["ok"] else "failed", summary=result.get("message", "")[:100])
            return result

        if action == "diff":
            result = self.cli.diff_file(
                task.get("filepath", ""),
                reporter=reporter,
            )
            reporter.finish_task("success")
            return result

        # 管道工专线（也走 forwarder）
        if action == "plumber_execute":
            allowed_scope = ["pipeline/", "workflow_studio/"]
            task_scope = task.get("scope", allowed_scope)
            for s in task_scope:
                if not any(s.startswith(a) for a in allowed_scope):
                    reporter.finish_task("rejected", f"管道工权限不足: {s} 不在允许范围")
                    return {"ok": False, "error": f"scope {s} not allowed for plumber"}

            merged = self._merge_conversation_resume_args(dict(task))
            result = self.forwarder.forward(
                merged.get("prompt", ""),
                task_scope,
                vscode=self.vscode,
                cli=self.cli,
                reporter=reporter,
                execution_host=self._task_execution_host(merged),
                headless_options=merged.get("headless_options"),
                headless_fallback_ide=bool(merged.get("headless_fallback_ide", True)),
                ops_degrade_to_cursor=self._task_ops_degrade_flag(merged),
            )
            self._reporter_apply_cursor_result(reporter, result, merged)
            reporter.finish_task("success" if result["ok"] else "failed", summary=result.get("message", "")[:100])
            return result

        reporter.finish_task("failed", f"unknown action: {action}")
        return {"ok": False, "error": f"unknown action: {action}"}

    def _is_high_risk(self, task: Dict[str, Any]) -> bool:
        prompt = (task.get("prompt", "") + " " + " ".join(task.get("scope") or [])).lower()
        return any(p in prompt for p in self.HIGH_RISK_PATTERNS)

    @staticmethod
    def _write_confirmation_request(task_id: str, task: Dict[str, Any]):
        confirm_file = EXECUTION_DIR / f"confirm_{task_id}.json"
        confirm_file.write_text(
            json.dumps(
                {
                    "task_id": task_id,
                    "task": task,
                    "created_at": datetime.now(timezone.utc).isoformat(),
                    "status": "pending",
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )

    def confirm_task(self, task_id: str) -> Dict[str, Any]:
        """大王确认后执行高风险任务。"""
        confirm_file = EXECUTION_DIR / f"confirm_{task_id}.json"
        if not confirm_file.exists():
            return {"ok": False, "error": f"No pending confirmation: {task_id}"}
        data = json.loads(confirm_file.read_text(encoding="utf-8"))
        task = data["task"]
        task["risk_level"] = "confirmed"
        confirm_file.unlink()
        return self.dispatch(task)

    def reject_task(self, task_id: str) -> Dict[str, Any]:
        """大王拒绝高风险任务。"""
        confirm_file = EXECUTION_DIR / f"confirm_{task_id}.json"
        if confirm_file.exists():
            confirm_file.unlink()
        state = _read_execution_state()
        if state and state.get("task_id") == task_id:
            state["active"] = False
            state["final_status"] = "rejected"
            EXECUTION_STATE_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
        return {"ok": True, "message": "任务已拒绝"}

    def get_execution_status(self) -> Dict[str, Any]:
        return _read_execution_state() or {"active": False}


# ─────────────────────────────────────────────────────────
# 辅助函数
# ─────────────────────────────────────────────────────────
def _read_execution_state() -> Optional[Dict]:
    if EXECUTION_STATE_FILE.exists():
        try:
            return json.loads(EXECUTION_STATE_FILE.read_text(encoding="utf-8"))
        except Exception:
            return None
    return None


# ─────────────────────────────────────────────────────────
# CLI 入口
# ─────────────────────────────────────────────────────────
def main():
    import argparse

    parser = argparse.ArgumentParser(description="Cursor Driver CLI")
    sub = parser.add_subparsers(dest="command")

    sub.add_parser("status", help="查看驱动状态")

    p_exec = sub.add_parser("execute", help="执行 Agent 任务")
    p_exec.add_argument("--prompt", required=True, help="任务描述")
    p_exec.add_argument("--scope", nargs="*", help="限定范围")
    p_exec.add_argument("--model", default="claude-opus-4-6")
    p_exec.add_argument("--agent-id", default="")
    p_exec.add_argument("--agent-name", default="")
    p_exec.add_argument("--headless", action="store_true", help="使用 agent -p 无头（仅 code_forward；默认仍 IDE）")

    p_open = sub.add_parser("open", help="打开文件")
    p_open.add_argument("filepath")
    p_open.add_argument("--line", type=int)

    p_confirm = sub.add_parser("confirm", help="确认高风险任务")
    p_confirm.add_argument("task_id")

    p_reject = sub.add_parser("reject", help="拒绝高风险任务")
    p_reject.add_argument("task_id")

    args = parser.parse_args()
    driver = CursorDriver()

    if args.command == "status":
        print(json.dumps(driver.status, ensure_ascii=False, indent=2))

    elif args.command == "execute":
        payload = {
            "action": "agent_execute",
            "prompt": args.prompt,
            "scope": args.scope,
            "model": args.model,
            "agent_id": args.agent_id,
            "agent_name": args.agent_name,
        }
        if args.headless:
            payload["execution_host"] = "headless"
        result = driver.dispatch(payload)
        print(json.dumps(result, ensure_ascii=False, indent=2))

    elif args.command == "open":
        result = driver.dispatch(
            {
                "action": "open_file",
                "filepath": args.filepath,
                "line": args.line,
            }
        )
        print(json.dumps(result, ensure_ascii=False, indent=2))

    elif args.command == "confirm":
        print(json.dumps(driver.confirm_task(args.task_id), ensure_ascii=False, indent=2))

    elif args.command == "reject":
        print(json.dumps(driver.reject_task(args.task_id), ensure_ascii=False, indent=2))

    else:
        parser.print_help()


if __name__ == "__main__":
    main()
