# ─────────────────────────────────────────────────────────
class StepReporter:
    """将执行步骤写入 data/execution/current.json，供前端轮询。"""

    def __init__(
        self,
        task_id: str,
        agent_id: str = "",
        agent_name: str = "",
        total_steps: int = 0,
        target_files: Optional[List[str]] = None,
    ):
        EXECUTION_DIR.mkdir(parents=True, exist_ok=True)
        self._state = {
            "active": True,
            "task_id": task_id,
            "agent_id": agent_id,
            "agent_name": agent_name,
            "total_steps": total_steps,
            "current_step": 0,
            "steps": [],
            "target_files": list(target_files or []),
            "started_at": datetime.now(timezone.utc).isoformat(),
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
        self._flush()

    def begin_step(self, desc: str, idx: Optional[int] = None):
        step_idx = idx if idx is not None else len(self._state["steps"]) + 1
        self._state["steps"].append(
            {
                "idx": step_idx,
                "desc": desc,
                "status": "running",
                "diff": None,
                "started_at": datetime.now(timezone.utc).isoformat(),
            }
        )
        self._state["current_step"] = step_idx
        self._flush()

    def finish_step(self, diff: Optional[str] = None, status: str = "done", error: Optional[str] = None):
        if self._state["steps"]:
            step = self._state["steps"][-1]
            step["status"] = status
            step["diff"] = diff
            if error:
                step["error"] = error
            step["finished_at"] = datetime.now(timezone.utc).isoformat()
        self._flush()

    def set_total(self, total: int):
        self._state["total_steps"] = total
        self._flush()

    def set_target_files(self, target_files: Optional[List[str]]):
        self._state["target_files"] = list(target_files or [])
        self._flush()

    def set_execution_surface(self, fields: Optional[Dict[str, Any]] = None):
        """合并 8099 执行面板扩展字段（宿主、无头输出等），写入 current.json。"""
        if not fields:
            return
        for key, val in fields.items():
            if val is not None:
                self._state[key] = val
        self._flush()

    def finish_task(self, status: str = "success", summary: str = ""):
        self._state["active"] = False
        self._state["final_status"] = status
        self._state["summary"] = summary
        self._state["finished_at"] = datetime.now(timezone.utc).isoformat()
        self._flush()
        self._archive()

    def _flush(self):
        self._state["updated_at"] = datetime.now(timezone.utc).isoformat()
        try:
            EXECUTION_STATE_FILE.write_text(json.dumps(self._state, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception as e:
            logger.error("StepReporter flush failed: %s", e)

    def _archive(self):
        EXECUTION_HISTORY_DIR.mkdir(parents=True, exist_ok=True)
        dst = EXECUTION_HISTORY_DIR / f"{self._state['task_id']}.json"
        try:
            dst.write_text(json.dumps(self._state, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception as e:
            logger.error("StepReporter archive failed: %s", e)


# ─────────────────────────────────────────────────────────
# CursorCLIAdapter: Cursor CLI 双通道适配器
