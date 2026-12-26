# ─────────────────────────────────────────────────────────
# PromptForwarder: 双模式任务处理器
#   运维操作（文档/日志/配置/索引） → 副脑直接执行
#   代码变更（.py/.js/.ts/核心逻辑） → 转发 Cursor
#   敏感操作（database/auth/deploy）   → 大王确认 → Cursor
# ─────────────────────────────────────────────────────────
_EXEC_LOG = PROJECT_ROOT / ".cursor_exec_log.jsonl"

LOG_INJECTION = (
    "\n\n---\n"
    "【执行日志要求】每完成一个步骤（读/写/运行命令之前），追加一行到 "
    ".cursor_exec_log.jsonl，格式为 JSON：\n"
    '{"ts":"HH:MM:SS","step":N,"intent":"一句话描述你接下来要做什么","file":"涉及的文件"}\n'
    "仅一句话描述意图，不要详细解释。这是强制要求。\n"
)

_CODE_EXTENSIONS = {".py", ".js", ".ts", ".tsx", ".jsx", ".vue", ".go", ".rs"}

_OPS_SAFE_EXTENSIONS = {
    ".md",
    ".json",
    ".yaml",
    ".yml",
    ".toml",
    ".cfg",
    ".txt",
    ".csv",
    ".html",
    ".css",
    ".mdc",
    ".log",
    ".jsonl",
    ".ini",
    ".xml",
}

_OPS_KEYWORDS = [
    "文档",
    "日志",
    "配置",
    "索引",
    "治理",
    "归档",
    "清理",
    "rotation",
    "readme",
    "doc",
    "log",
    "config",
    "index",
    "governance",
    "archive",
    "clean",
    "rotate",
    "标题",
    "描述",
    "说明",
    "注释",
    "comment",
]


class PromptForwarder:
    """双模式任务处理器。

    运维操作（文档/日志/配置/索引）→ 副脑通过 LLM 直接执行
    代码变更（.py/.js/.ts/核心逻辑）→ 编 prompt + MCP 送 Cursor
    敏感操作（database/auth/deploy）  → 大王确认后由 Cursor 执行
    """

    BLACKLIST_PATHS = [
        "king_agent_daemon.py",
        "api/auth",
        "api/permission",
        "api/security",
        "database/",
        "migrations/",
        "config/encryption",
        "config/master_key",
        ".env",
        "auth_data/",
        "credentials",
        ".git/",
        ".cursor/rules/",
        "server.py",
    ]

    BLACKLIST_OPS = [
        "delete",
        "drop",
        "truncate",
        "remove",
        "migration",
        "schema change",
        "alter table",
        "auth",
        "permission",
        "credential",
        "secret",
        "token",
        "deploy",
        "push",
        "publish",
        "release",
        "rm -rf",
        "format",
        "reset",
    ]

    CONTEXT_LIMIT = 150_000

    # 网关内运维副脑候选顺序（与 config.sub_brain 主 id 合并去重）
    _DEFAULT_GATEWAY_OPS_LLM_IDS = (
        "qwen235b_1777314480908",  # 80b 小脑；旧别名 qwen235b_awq 已废弃（ADR-0071）
        "doubao_1769419634499",
    )

    def __init__(self):
        self._context_tokens = 0
        self._pending_confirmations: Dict[str, Dict] = {}

    def _gateway_ops_config_ids(self) -> List[str]:
        ordered: List[str] = []
        try:
            from config.sub_brain import SUB_BRAIN_CONFIG_ID

            if SUB_BRAIN_CONFIG_ID and str(SUB_BRAIN_CONFIG_ID).strip():
                ordered.append(str(SUB_BRAIN_CONFIG_ID).strip())
        except Exception:
            pass
        for x in self._DEFAULT_GATEWAY_OPS_LLM_IDS:
            if x not in ordered:
                ordered.append(x)
        return ordered

    def _collect_llm_candidates(self) -> List[Dict[str, Any]]:
        """运维直执行可用的 LLM 候选（有序；调用失败时按序 failover）。"""
        out: List[Dict[str, Any]] = []

        ep_env = (os.environ.get("CURSOR_DRIVER_OPS_LLM_ENDPOINT") or "").strip()
        if ep_env:
            base = _normalize_chat_completions_url(ep_env)
            if base:
                model = (os.environ.get("CURSOR_DRIVER_OPS_LLM_MODEL") or "").strip() or _sub_brain_model_fallback()
                key = (os.environ.get("CURSOR_DRIVER_OPS_LLM_API_KEY") or "").strip()
                out.append(
                    {
                        "config_id": "env:CURSOR_DRIVER_OPS_LLM",
                        "endpoint": base,
                        "model": model,
                        "api_key": key or "local",
                    }
                )

        kc = _load_king_console_persisted_llm_candidate()
        if kc:
            out.append(kc)

        try:
            from api_gateway.config import get_config_manager

            cm = get_config_manager()
            for cfg_id in self._gateway_ops_config_ids():
                pc = cm.get_config(cfg_id)
                if not pc:
                    continue
                creds = cm.resolve_credentials(cfg_id)
                key = creds.get("api_key", "")
                is_local = pc.provider_id in ("ollama", "vllm")
                if not key and not is_local:
                    continue
                raw = (creds.get("endpoint") or pc.endpoint or "").strip()
                base = _normalize_chat_completions_url(raw)
                if not base:
                    continue
                model = creds.get("model_id") or pc.default_model or cfg_id
                api_key = key or ("local" if is_local else "")
                out.append(
                    {
                        "config_id": cfg_id,
                        "endpoint": base,
                        "model": model,
                        "api_key": api_key,
                    }
                )
        except Exception as e:
            logger.debug("collect gateway llm candidates failed: %s", e)

        # 同一 endpoint+model+key 去重，保留先出现的（env 优先）
        seen: set = set()
        deduped: List[Dict[str, Any]] = []
        for c in out:
            sig = (c["endpoint"], c["model"], c["api_key"])
            if sig in seen:
                continue
            seen.add(sig)
            deduped.append(c)
        return deduped

    @staticmethod
    def _format_llm_try_error(config_id: str, exc: BaseException) -> str:
        msg = str(exc).strip().replace("\n", " ")
        if len(msg) > 160:
            msg = msg[:157] + "..."
        low = msg.lower()
        if "401" in msg or "unauthorized" in low:
            tag = "401/unauthorized"
        elif "403" in msg or "forbidden" in low:
            tag = "403"
        elif "timeout" in low or "timed out" in low:
            tag = "timeout"
        elif "connection" in low or "refused" in low or "econnrefused" in low:
            tag = "connection"
        elif "404" in msg:
            tag = "404"
        else:
            tag = type(exc).__name__
        return f"{config_id}: {tag}" + (f" ({msg[:80]})" if msg and tag == type(exc).__name__ else "")

    @property
    def available(self) -> bool:
        return True

    @property
    def llm_available(self) -> bool:
        return len(self._collect_llm_candidates()) > 0

    def classify_task(self, prompt: str, target_files: List[str]) -> Dict[str, Any]:
        """三级分类：ops_direct / code_forward / needs_confirmation"""
        blocked_paths = []
        for f in target_files:
            f_norm = f.replace("\\", "/")
            for bp in self.BLACKLIST_PATHS:
                if bp in f_norm:
                    blocked_paths.append((f, bp))

        blocked_ops = []
        prompt_lower = prompt.lower()
        for op in self.BLACKLIST_OPS:
            if op in prompt_lower:
                blocked_ops.append(op)

        if blocked_paths or blocked_ops:
            return {
                "risk": "high",
                "action": "needs_confirmation",
                "blocked_paths": blocked_paths,
                "blocked_ops": blocked_ops,
                "reason": "敏感路径或操作命中黑名单，需大王确认后由 Cursor 执行",
            }

        has_code_file = False
        all_ops_safe = True
        for f in target_files:
            ext = Path(f).suffix.lower()
            if ext in _CODE_EXTENSIONS:
                has_code_file = True
                all_ops_safe = False
            elif ext not in _OPS_SAFE_EXTENSIONS:
                all_ops_safe = False

        is_ops_intent = any(kw in prompt_lower for kw in _OPS_KEYWORDS)

        if not has_code_file and (all_ops_safe or is_ops_intent) and target_files:
            return {"risk": "low", "action": "ops_direct"}

        if not target_files and is_ops_intent:
            return {"risk": "low", "action": "ops_direct"}

        return {"risk": "low", "action": "code_forward"}

    def build_cursor_prompt(self, task: str, scope: Optional[List[str]] = None) -> str:
        parts = []
        if scope:
            parts.append(f"[scope: {', '.join(scope)}]")
        parts.append(task)
        parts.append(LOG_INJECTION)
        return " ".join(parts)

    def forward(
        self,
        prompt: str,
        target_files: List[str],
        vscode: Optional["VSCodeAutoAdapter"] = None,
        cli: Optional["CursorCLIAdapter"] = None,
        reporter: Optional[StepReporter] = None,
        execution_host: str = "ide",
        headless_options: Optional[Dict[str, Any]] = None,
        headless_fallback_ide: bool = True,
        ops_degrade_to_cursor: Optional[bool] = None,
    ) -> Dict[str, Any]:
        """三模式任务处理：运维直执行 / 代码转发 / 敏感确认。

        ``execution_host``：``ide``（默认）、``headless`` 或 ``cursor-sdk-local``。
        仅当分类为 ``code_forward`` 时非 IDE 宿主生效；``needs_confirmation`` 仍走原路径。
        ``headless_fallback_ide``：无头失败（含 CLI 不可用）时是否改送 IDE。
        ``ops_degrade_to_cursor``：副脑 LLM 全失败时是否降级送 Cursor/无头（默认读环境
        ``SIQQIS_OPS_DEGRADE_TO_CURSOR``，未设则为开启）。
        """
        task_info = self.classify_task(prompt, target_files)

        if task_info["action"] == "ops_direct":
            degrad = ops_degrade_to_cursor
            if degrad is None:
                degrad = _ops_degrade_enabled()
            return self._execute_ops(
                prompt,
                target_files,
                reporter,
                vscode=vscode,
                cli=cli,
                execution_host=execution_host,
                headless_options=headless_options,
                headless_fallback_ide=headless_fallback_ide,
                ops_degrade_to_cursor=degrad,
            )

        if task_info["action"] == "needs_confirmation":
            task_id = str(uuid.uuid4())[:8]
            self._pending_confirmations[task_id] = {
                "prompt": prompt,
                "target_files": target_files,
                "risk": task_info,
            }
            if reporter:
                reporter.begin_step("⛔ 敏感操作，等待大王确认")
                reporter.finish_step(status="awaiting_confirmation")
            return {
                "ok": True,
                "mode": "awaiting_confirmation",
                "task_id": task_id,
                "risk": task_info,
                "message": (
                    f"⛔ 黑名单命中，需大王确认：\n"
                    f"路径: {[p for p, _ in task_info.get('blocked_paths', [])]}\n"
                    f"操作: {task_info.get('blocked_ops', [])}\n\n"
                    f"大王回复「确认执行」即可送 Cursor 执行。"
                ),
            }

        cursor_prompt = self.build_cursor_prompt(prompt, target_files)
        if task_info["action"] == "code_forward" and execution_host == "headless":
            return self._forward_via_headless(
                cursor_prompt,
                vscode,
                cli,
                reporter,
                headless_options or {},
                headless_fallback_ide=headless_fallback_ide,
            )
        if task_info["action"] == "code_forward" and execution_host == CURSOR_SDK_LOCAL_HOST:
            return self._forward_via_cursor_sdk_local(
                cursor_prompt,
                target_files,
                vscode,
                reporter,
                headless_options or {},
            )
        return self._send_to_cursor(cursor_prompt, vscode, cli, reporter)

    def _ide_fallback_after_headless(
        self,
        cursor_prompt: str,
        vscode: Optional["VSCodeAutoAdapter"],
        cli: Optional["CursorCLIAdapter"],
        reporter: Optional[StepReporter],
        *,
        headless_error: str,
        headless_stderr: str = "",
    ) -> Dict[str, Any]:
        """无头失败时改送 IDE：会 ``Popen`` 启动 Cursor（--reuse-window）。

        若见「窗口闪一下」：除 agent 内部子进程外，常见即本路径；对照响应里
        ``fallback_from_headless``。调试可设 ``headless_fallback_ide: false`` 或
        关闭副脑降级以免误触 IDE。
        """
        if reporter:
            reporter.begin_step("无头失败，回退 Cursor IDE")
        ide_res = self._send_to_cursor(cursor_prompt, vscode, cli, reporter)
        ide_res["fallback_from_headless"] = True
        ide_res["headless_error"] = headless_error[:2000]
        if headless_stderr:
            ide_res["headless_stderr"] = headless_stderr[:2000]
        ide_res["execution_host"] = "ide"
        return ide_res

    def _forward_via_headless(
        self,
        cursor_prompt: str,
        vscode: Optional["VSCodeAutoAdapter"],
        cli: Optional["CursorCLIAdapter"],
        reporter: Optional[StepReporter],
        opts: Dict[str, Any],
        *,
        headless_fallback_ide: bool = True,
    ) -> Dict[str, Any]:
        if reporter:
            reporter.begin_step("无头 Agent CLI (-p)")
        if not cli or not cli.agent_available:
            if reporter:
                reporter.finish_step(status="failed", error="agent CLI 不可用")
            if headless_fallback_ide and vscode is not None:
                return self._ide_fallback_after_headless(
                    cursor_prompt,
                    vscode,
                    cli,
                    reporter,
                    headless_error=(
                        "agent CLI 未安装或不在 PATH。"
                        "无头由 king_console 子进程调用本机 agent，与 8099 网页登录无关；"
                        "请用运行 8099 的同一用户在终端执行 where.exe agent，"
                        "或确认已安装 Cursor Agent（常见路径 %LOCALAPPDATA%\\cursor-agent\\agent.cmd）。"
                    ),
                )
            return {
                "ok": False,
                "mode": "headless",
                "execution_host": "headless",
                "message": ("agent CLI 未安装或不在 PATH；请用运行 king_console 的用户在终端执行 where.exe agent 排查"),
            }
        if not cli.check_agent_auth():
            if reporter:
                reporter.finish_step(status="failed", error="agent 未登录")
            if headless_fallback_ide and vscode is not None:
                return self._ide_fallback_after_headless(
                    cursor_prompt,
                    vscode,
                    cli,
                    reporter,
                    headless_error=(
                        "agent 未登录或无法验证。"
                        "8099 内无账号登录框；请在运行 8099 的同一台机器打开终端执行 agent login，"
                        "或按 Cursor 官方文档配置环境变量 CURSOR_API_KEY；完成后重启 king_console 再试无头。"
                    ),
                )
            return {
                "ok": False,
                "mode": "headless",
                "execution_host": "headless",
                "message": "agent 未登录；请在终端执行 agent login 或配置 CURSOR_API_KEY（8099 无内嵌登录）",
            }
        ro = dict(opts)
        timeout_sec = ro.pop("timeout_sec", None)
        output_format = str(ro.pop("output_format", "text"))
        mode = ro.pop("mode", None)
        model = ro.pop("model", None)
        trust = bool(ro.pop("trust", True))
        force = bool(ro.pop("force", False))
        extra_args = ro.pop("extra_args", None)
        workspace = ro.pop("workspace", None)
        ws_path = Path(workspace) if workspace else None
        hr = cli.run_agent_print(
            cursor_prompt,
            workspace=ws_path,
            output_format=output_format,
            mode=mode if isinstance(mode, str) else None,
            model=model if isinstance(model, str) else None,
            trust=trust,
            force=force,
            timeout_sec=(
                timeout_sec
                if isinstance(timeout_sec, int)
                else (int(timeout_sec) if isinstance(timeout_sec, float) else None)
            ),
            extra_args=extra_args if isinstance(extra_args, list) else None,
            reporter=reporter,
        )
        summary = (hr.get("stdout") or "")[:2000]
        stream_x: Dict[str, Any] = {}
        if hr.get("headless_stream_tail"):
            stream_x["headless_stream_tail"] = hr["headless_stream_tail"]
        if hr.get("headless_stream_events") is not None:
            stream_x["headless_stream_events"] = hr["headless_stream_events"]
        if hr.get("output_format_used"):
            stream_x["output_format_used"] = hr["output_format_used"]
        if hr.get("ok"):
            if reporter:
                reporter.finish_step(status="done", diff=summary[:500])
            return {
                "ok": True,
                "mode": "headless",
                "execution_host": "headless",
                "message": (summary[:500] or "无头任务已完成"),
                "headless_exit_code": hr.get("returncode", 0),
                "stdout": hr.get("stdout", ""),
                "stderr": (hr.get("stderr") or "")[:4000],
                **stream_x,
            }
        err = hr.get("error") or hr.get("stderr") or "headless failed"
        if reporter:
            reporter.finish_step(status="failed", error=str(err)[:500])
        if headless_fallback_ide and vscode is not None:
            return self._ide_fallback_after_headless(
                cursor_prompt,
                vscode,
                cli,
                reporter,
                headless_error=str(err),
                headless_stderr=(hr.get("stderr") or "")[:2000],
            )
        return {
            "ok": False,
            "mode": "headless",
            "execution_host": "headless",
            "message": str(err),
            "headless_exit_code": hr.get("returncode"),
            "stdout": hr.get("stdout", ""),
            "stderr": (hr.get("stderr") or "")[:4000],
            **stream_x,
        }

    def _forward_via_cursor_sdk_local(
        self,
        cursor_prompt: str,
        target_files: List[str],
        vscode: Optional["VSCodeAutoAdapter"],
        reporter: Optional[StepReporter],
        opts: Dict[str, Any],
    ) -> Dict[str, Any]:
        """通过本地 Cursor SDK bridge 执行低风险 code_forward 任务。"""
        if reporter:
            reporter.begin_step("Cursor SDK 本地执行")

        ro = dict(opts)
        sdk_agent_id = str(
            ro.pop("sdk_agent_id", None)
            or ro.pop("agent_id", None)
            or os.environ.get("SIQQIS_CURSOR_SDK_AGENT_ID")
            or "nv-yao"
        ).strip()
        model = ro.pop("model", None)
        force = bool(ro.pop("force", False))
        workspace = ro.pop("workspace", None)
        claim_paths_raw = ro.pop("claim_paths", None)
        success_raw = ro.pop("success_criteria", None)
        non_goals_raw = ro.pop("non_goals", None)
        conversation_id = str(ro.pop("conversation_id", "") or "").strip()
        sdk_fallback_ide = bool(ro.pop("sdk_fallback_ide", False))

        def _tuple_of_strings(value: Any) -> tuple[str, ...]:
            if isinstance(value, (list, tuple)):
                return tuple(str(x) for x in value if str(x).strip())
            if isinstance(value, str) and value.strip():
                return (value.strip(),)
            return ()

        claim_paths = _tuple_of_strings(claim_paths_raw) or tuple(str(x) for x in target_files if str(x).strip())
        success_criteria = _tuple_of_strings(success_raw) or ("Cursor SDK local host returns a result event",)
        non_goals = _tuple_of_strings(non_goals_raw) or (
            "do not bypass agent_router gate/route/return authority",
            "do not persist Cursor SDK conversation state as SIQQIS_CORE memory",
        )

        try:
            from scripts.agent.cursor_sdk_local_bridge import (
                LocalSdkRunConfig,
                run_local_sdk,
            )

            ws = Path(workspace).resolve() if workspace else PROJECT_ROOT
            events = run_local_sdk(
                LocalSdkRunConfig(
                    agent_id=sdk_agent_id,
                    task=cursor_prompt,
                    cwd=ws,
                    model=model if isinstance(model, str) else None,
                    force=force,
                    success_criteria=success_criteria,
                    non_goals=non_goals,
                    claim_paths=claim_paths,
                )
            )
        except Exception as e:
            err = str(e)
            if reporter:
                reporter.finish_step(status="failed", error=err[:500])
            if sdk_fallback_ide and vscode is not None:
                ide_res = self._send_to_cursor(cursor_prompt, vscode, None, reporter)
                ide_res["fallback_from_sdk"] = True
                ide_res["sdk_error"] = err[:2000]
                ide_res["execution_host"] = "ide"
                return ide_res
            return {
                "ok": False,
                "mode": "cursor_sdk_local",
                "execution_host": CURSOR_SDK_LOCAL_HOST,
                "message": f"Cursor SDK 本地执行失败：{err[:500]}",
                "sdk_error": err[:4000],
                "sdk_agent_id": sdk_agent_id,
                "conversation_id": conversation_id,
            }

        events_tail = events[-40:]
        error_events = [e for e in events if e.get("type") == "error"]
        result_events = [e for e in events if e.get("type") == "result"]
        result_payload = (
            result_events[-1].get("payload")
            if result_events and isinstance(result_events[-1].get("payload"), dict)
            else {}
        )
        result_status = str(result_payload.get("status") or "").strip().lower()
        result_text = str(result_payload.get("result") or "").strip()
        assistant_text = "".join(
            str((e.get("payload") or {}).get("text") or "")
            for e in events
            if e.get("type") == "assistant_delta" and isinstance(e.get("payload"), dict)
        ).strip()
        sdk_error = ""
        if error_events:
            payload = error_events[-1].get("payload")
            if isinstance(payload, dict):
                sdk_error = str(payload.get("message") or payload.get("stderr") or "")
            else:
                sdk_error = str(error_events[-1])
        ok = not error_events and result_status not in {"error", "failed", "cancelled"}
        summary = result_text or assistant_text
        if not summary and events_tail:
            summary = json.dumps(events_tail[-1], ensure_ascii=False)[:1000]
        if reporter:
            reporter.finish_step(
                status="done" if ok else "failed",
                diff=(summary or sdk_error)[:500],
            )
        return {
            "ok": ok,
            "mode": "cursor_sdk_local",
            "execution_host": CURSOR_SDK_LOCAL_HOST,
            "message": (summary[:500] if ok else sdk_error[:500]) or "Cursor SDK 本地执行完成",
            "stdout": summary,
            "stderr": "",
            "sdk_events_tail": events_tail,
            "sdk_error": sdk_error[:4000],
            "sdk_result_status": result_status,
            "sdk_agent_id": sdk_agent_id,
            "conversation_id": conversation_id,
        }

    def _call_llm(self, messages: list) -> Tuple[Optional[str], str, List[str]]:
        """按候选顺序调用副脑 LLM；返回 (content, 摘要错误, 每路尝试错误列表)。"""
        import requests
        import time as _time

        candidates = self._collect_llm_candidates()
        if not candidates:
            return None, "无可用 LLM 候选（检查网关、king_evolution/config.json 或 CURSOR_DRIVER_OPS_LLM_*）", []

        per_try_cap = _ops_llm_per_try_timeout_sec()
        deadline = _time.monotonic() + _ops_llm_total_budget_sec()
        try_errors: List[str] = []

        for cand in candidates:
            remain = deadline - _time.monotonic()
            if remain <= 0:
                try_errors.append("budget: LLM 总时长已用尽（调大 SIQQIS_OPS_LLM_TOTAL_TIMEOUT_SEC）")
                break
            this_timeout = min(float(per_try_cap), max(1.0, remain))

            cfg_id = str(cand.get("config_id") or "?")
            endpoint = cand["endpoint"]
            model = cand.get("model") or _sub_brain_model_fallback()
            api_key = cand.get("api_key") or ""

            headers = {"Content-Type": "application/json"}
            if api_key and api_key != "local":
                headers["Authorization"] = f"Bearer {api_key}"
            body = {
                "model": model,
                "messages": messages,
                "max_tokens": 4096,
                "temperature": 0.3,
            }
            try:
                resp = requests.post(endpoint, json=body, headers=headers, timeout=this_timeout)
                resp.raise_for_status()
                data = resp.json()
                choices = data.get("choices") or []
                if not choices:
                    raise ValueError("empty choices")
                content = choices[0].get("message", {}).get("content")
                if content is None:
                    raise ValueError("no message.content")
                return str(content), "", try_errors
            except Exception as e:
                err_line = self._format_llm_try_error(cfg_id, e)
                try_errors.append(err_line)
                logger.warning("LLM call failed [%s]: %s", cfg_id, e)

        return None, "全部 LLM 候选请求失败或总时长用尽", try_errors

    def _ops_degrade_forward(
        self,
        prompt: str,
        target_files: List[str],
        vscode: Optional["VSCodeAutoAdapter"],
        cli: Optional["CursorCLIAdapter"],
        reporter: Optional[StepReporter],
        execution_host: str,
        headless_options: Optional[Dict[str, Any]],
        headless_fallback_ide: bool,
        *,
        ops_llm_errors: List[str],
    ) -> Dict[str, Any]:
        """副脑全失败时，将同一运维意图降级为 code_forward（IDE 或无头）。"""
        lines = "\n- ".join(ops_llm_errors[:8]) if ops_llm_errors else "(无明细)"
        note = (
            "【运维直执行·副脑 LLM 不可用，已自动降级】\n"
            "副脑尝试摘要：\n- " + lines + "\n\n请仍按运维助手规范处理（优先文档/配置/索引；勿随意改核心代码）：\n\n"
        )
        cursor_prompt = self.build_cursor_prompt(note + prompt, target_files)
        if execution_host == "headless":
            inner = self._forward_via_headless(
                cursor_prompt,
                vscode,
                cli,
                reporter,
                headless_options or {},
                headless_fallback_ide=headless_fallback_ide,
            )
        elif execution_host == CURSOR_SDK_LOCAL_HOST:
            inner = self._forward_via_cursor_sdk_local(
                cursor_prompt,
                target_files,
                vscode,
                reporter,
                headless_options or {},
            )
        else:
            inner = self._send_to_cursor(cursor_prompt, vscode, cli, reporter)
        out = dict(inner)
        out["ops_degraded_from_llm"] = True
        out["ops_llm_errors"] = list(ops_llm_errors)
        base_mode = str(out.get("mode") or "unknown")
        out["mode"] = f"ops_degraded_{base_mode}"
        if not out.get("message"):
            out["message"] = "副脑不可用，已降级送 Cursor/无头执行同一运维意图。" f"（原模式 {base_mode}）"
        return out

    def _execute_ops(
        self,
        prompt: str,
        target_files: List[str],
        reporter: Optional[StepReporter] = None,
        vscode: Optional["VSCodeAutoAdapter"] = None,
        cli: Optional["CursorCLIAdapter"] = None,
        execution_host: str = "ide",
        headless_options: Optional[Dict[str, Any]] = None,
        headless_fallback_ide: bool = True,
        ops_degrade_to_cursor: bool = True,
    ) -> Dict[str, Any]:
        """副脑直接执行运维操作（文档/日志/配置/索引等）。"""
        if reporter:
            reporter.begin_step(f"🔧 运维直执行: {prompt[:50]}...")

        system_msg = (
            "你是 OneTakeMVP 项目的运维助手。\n"
            "你的任务是直接执行运维操作（文档编辑、日志治理、配置调整、索引更新等）。\n"
            "输出格式必须是 JSON（用 ```json 包裹），包含:\n"
            '- "actions": [{action}, ...] 数组，每个 action 是:\n'
            '  {"type":"write_file","path":"相对路径","content":"完整内容"}\n'
            '  {"type":"append_file","path":"相对路径","content":"追加内容"}\n'
            '  {"type":"run_command","command":"shell命令"}\n'
            '  {"type":"report","message":"执行报告"}\n'
            "如果任务不需要文件修改（只需查询/报告），只输出 report 类型。\n"
            "安全约束：绝不修改 .py/.js/.ts 代码文件。\n"
        )

        file_contexts = []
        for f in target_files[:5]:
            fp = PROJECT_ROOT / f
            if fp.exists() and fp.stat().st_size < 50000:
                try:
                    content = fp.read_text(encoding="utf-8")[:3000]
                    file_contexts.append(f"--- {f} ---\n{content}")
                except Exception:
                    pass

        user_msg = prompt
        if file_contexts:
            user_msg += "\n\n当前文件内容:\n" + "\n".join(file_contexts)

        llm_result, _llm_summary, try_errors = self._call_llm(
            [
                {"role": "system", "content": system_msg},
                {"role": "user", "content": user_msg},
            ]
        )

        if not llm_result:
            detail = "; ".join(try_errors) if try_errors else _llm_summary
            if reporter:
                reporter.finish_step(
                    status="llm_failed",
                    error=detail[:800] if detail else None,
                )
            if _ops_rule_fallback_enabled() and _prompt_suggests_rule_fallback(prompt):
                digest = _build_ops_rule_readonly_digest()
                if len(digest) > 80:
                    if reporter:
                        reporter.begin_step("📋 无 LLM：规则只读摘要（git，非模型）")
                        reporter.finish_step(status="done", diff=digest[:2000])
                    return {
                        "ok": True,
                        "mode": "ops_rule_fallback",
                        "message": (digest + "\n\n---\n以上仅为只读摘要；自动改文件需副脑可用或转发 Cursor。"),
                        "ops_llm_errors": try_errors or [detail],
                        "ops_rule_fallback": True,
                    }
            if ops_degrade_to_cursor:
                return self._ops_degrade_forward(
                    prompt,
                    target_files,
                    vscode,
                    cli,
                    reporter,
                    execution_host,
                    headless_options,
                    headless_fallback_ide,
                    ops_llm_errors=try_errors or [detail],
                )
            return {
                "ok": False,
                "mode": "ops_llm_failed",
                "message": ("LLM 不可用，运维操作无法直执行。可手动处理或转发 Cursor。" f"\n\n详情：{detail}"),
                "ops_llm_errors": try_errors or [detail],
            }

        import json as _json

        actions_raw = llm_result
        if "```json" in actions_raw:
            actions_raw = actions_raw.split("```json")[1].split("```")[0]
        elif "```" in actions_raw:
            actions_raw = actions_raw.split("```")[1].split("```")[0]

        try:
            parsed = _json.loads(actions_raw)
            actions = parsed.get("actions", []) if isinstance(parsed, dict) else parsed
        except _json.JSONDecodeError:
            if reporter:
                reporter.finish_step(status="parse_failed")
            return {
                "ok": True,
                "mode": "ops_report",
                "message": llm_result,
            }

        results = []
        for act in actions:
            act_type = act.get("type", "")
            if act_type == "write_file":
                path = act.get("path", "")
                if not path:
                    continue
                fp = PROJECT_ROOT / path
                ext = fp.suffix.lower()
                if ext in _CODE_EXTENSIONS:
                    results.append({"path": path, "status": "skipped", "reason": "代码文件不允许直接修改"})
                    continue
                try:
                    fp.parent.mkdir(parents=True, exist_ok=True)
                    fp.write_text(act["content"], encoding="utf-8")
                    results.append({"path": path, "status": "written"})
                except Exception as e:
                    results.append({"path": path, "status": "error", "error": str(e)})

            elif act_type == "append_file":
                path = act.get("path", "")
                if not path:
                    continue
                fp = PROJECT_ROOT / path
                ext = fp.suffix.lower()
                if ext in _CODE_EXTENSIONS:
                    results.append({"path": path, "status": "skipped", "reason": "代码文件不允许直接修改"})
                    continue
                try:
                    fp.parent.mkdir(parents=True, exist_ok=True)
                    with open(fp, "a", encoding="utf-8") as fh:
                        fh.write(act["content"])
                    results.append({"path": path, "status": "appended"})
                except Exception as e:
                    results.append({"path": path, "status": "error", "error": str(e)})

            elif act_type == "run_command":
                cmd = act.get("command", "")
                if not cmd:
                    continue
                danger_cmds = ["rm -rf", "del /s", "format", "drop table"]
                if any(d in cmd.lower() for d in danger_cmds):
                    results.append({"command": cmd, "status": "blocked", "reason": "危险命令被拦截"})
                    continue
                try:
                    r = subprocess.run(
                        cmd, shell=True, capture_output=True, text=True, timeout=30, cwd=str(PROJECT_ROOT)
, encoding="utf-8", errors="replace"                    )
                    results.append(
                        {"command": cmd, "status": "executed", "exit_code": r.returncode, "stdout": r.stdout[:500]}
                    )
                except Exception as e:
                    results.append({"command": cmd, "status": "error", "error": str(e)})

            elif act_type == "report":
                results.append({"type": "report", "message": act.get("message", "")})

        if reporter:
            reporter.finish_step(status="ops_completed")

        return {
            "ok": True,
            "mode": "ops_direct",
            "actions_count": len(results),
            "results": results,
            "llm_raw": llm_result[:500],
        }

    def confirm_and_forward(
        self,
        task_id: str,
        vscode: Optional["VSCodeAutoAdapter"] = None,
        cli: Optional["CursorCLIAdapter"] = None,
        reporter: Optional[StepReporter] = None,
    ) -> Dict[str, Any]:
        """大王确认后，执行被拦截的高风险任务。"""
        pending = self._pending_confirmations.pop(task_id, None)
        if not pending:
            return {"ok": False, "error": f"未找到待确认任务: {task_id}"}
        cursor_prompt = self.build_cursor_prompt(pending["prompt"], pending["target_files"])
        return self._send_to_cursor(cursor_prompt, vscode, cli, reporter)

    @staticmethod
    def _strip_injection(text: str) -> str:
        """去掉 LOG_INJECTION 部分，只留任务描述。"""
        idx = text.find("\n\n---\n【执行日志要求】")
        return text[:idx].strip() if idx >= 0 else text.strip()

    def _send_to_cursor(
        self,
        prompt: str,
        vscode: Optional["VSCodeAutoAdapter"] = None,
        cli: Optional["CursorCLIAdapter"] = None,
        reporter: Optional[StepReporter] = None,
    ) -> Dict[str, Any]:
        task_desc = self._strip_injection(prompt)
        if reporter:
            reporter.begin_step(f"送 Cursor: {task_desc[:60]}")

        _EXEC_LOG.parent.mkdir(parents=True, exist_ok=True)
        if not _EXEC_LOG.exists():
            _EXEC_LOG.write_text("", encoding="utf-8")

        need_new_chat = self._context_tokens >= self.CONTEXT_LIMIT
        est_tokens = len(prompt) * 1.3
        self._context_tokens += int(est_tokens)

        prompt_file = PROJECT_ROOT / ".tmp_cursor_prompt.md"
        prompt_file.write_text(prompt, encoding="utf-8")

        if cli and cli._cursor_path:
            try:
                subprocess.Popen(
                    [cli._cursor_path, "--reuse-window", str(PROJECT_ROOT)],
                    creationflags=(subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0),
                )
            except Exception as e:
                logger.warning("Failed to launch Cursor: %s", e)
            time.sleep(1)

        auto_pasted = False
        mcp_ok = vscode and vscode.available
        if mcp_ok:
            try:
                subprocess.run(["clip.exe"], input=prompt.encode("utf-16le"), check=True, timeout=5)
                shortcut = "ctrl+shift+l" if need_new_chat else "ctrl+l"
                r = vscode._mcp.send_keys(shortcut)
                if not r.get("ok"):
                    raise RuntimeError(f"open_chat failed: {r.get('error')}")
                if need_new_chat:
                    self._context_tokens = int(est_tokens)
                time.sleep(1.5)
                r = vscode._mcp.send_keys("ctrl+v")
                if not r.get("ok"):
                    raise RuntimeError(f"paste failed: {r.get('error')}")
                time.sleep(0.5)
                r = vscode._mcp.send_keys("enter")
                if not r.get("ok"):
                    raise RuntimeError(f"enter failed: {r.get('error')}")
                auto_pasted = True
                logger.info(
                    "[forwarder] auto-paste success (new_chat=%s, ctx=%dk)", need_new_chat, self._context_tokens // 1000
                )
            except Exception as e:
                logger.info("[forwarder] MCP auto-paste unavailable: %s", e)

        if auto_pasted:
            result = {
                "ok": True,
                "mode": "forwarded_auto",
                "message": "任务已自动送达 Cursor Agent Chat。",
                "prompt_preview": task_desc[:200],
                "context_tokens": self._context_tokens,
                "new_chat": need_new_chat,
                "handoff": {
                    "target_host": "cursor",
                    "handoff_type": "auto_submit",
                    "control_mode": "delegated_auto",
                    "fallback_level": "none",
                    "status": "submitted",
                },
            }
            if reporter:
                reporter.finish_step(status="done", diff=f"[已送达] {task_desc[:200]}")
        else:
            result = {
                "ok": True,
                "mode": "forwarded_manual",
                "message": "任务已写入 .tmp_cursor_prompt.md，请手动粘贴到 Cursor。",
                "prompt_file": str(prompt_file),
                "prompt_preview": task_desc[:200],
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
                reporter.finish_step(status="done", diff=f"[手动模式] {task_desc[:200]}")
        return result
