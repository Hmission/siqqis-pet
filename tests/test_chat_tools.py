"""单发行包对话工具链边界测试：白名单 / 确认 / 审计 / 缺源诚实 / 意图。"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
ENGINE = ROOT / "engine"
for _p in (str(ENGINE), str(ENGINE / "siqqis_core" / "src")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from siqqis_core.services.siqqis import chat_tools  # noqa: E402


class ChatToolsBoundaryTests(unittest.TestCase):
    def test_tool_specs_are_whitelist_only(self):
        specs = chat_tools.tool_specs()
        names = {s["function"]["name"] for s in specs}
        self.assertIn("system_status", names)
        self.assertIn("remember", names)
        self.assertIn("firewall_action", names)
        for bad in ("shell", "exec", "run_command", "read_file", "write_file", "http_request"):
            self.assertNotIn(bad, names)
        for spec in specs:
            self.assertEqual(spec["type"], "function")
            self.assertTrue(spec["function"]["description"])

    def test_write_tool_requires_confirmation(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.dict(os.environ, {"SIQQIS_MEMORY_DB": str(Path(tmp) / "mem.db")}):
                res = chat_tools.execute_tool("remember", {"content": "不应直接写入"})
                self.assertFalse(res["ok"])
                self.assertEqual(res["error"], "confirmation_required")
                from database.bridges import memory_bridge

                self.assertEqual(memory_bridge.stats()["total"], 0)

    def test_confirmed_write_executes_and_audits(self):
        with tempfile.TemporaryDirectory() as tmp:
            audit = Path(tmp) / "actions.jsonl"
            with mock.patch.dict(os.environ, {"SIQQIS_MEMORY_DB": str(Path(tmp) / "mem.db")}), \
                    mock.patch.object(chat_tools, "AUDIT_LOG", audit):
                pending = {
                    "session_id": "s1", "tool": "remember",
                    "args": {"content": "偏好中文", "title": "偏好"},
                    "summary": chat_tools.action_summary("remember", {"content": "偏好中文", "title": "偏好"}),
                }
                res = chat_tools.execute_confirmed_action(pending)
                self.assertTrue(res["ok"], res)
                self.assertIn("偏好中文", res["entry"]["content"])
                rows = [json.loads(line) for line in audit.read_text(encoding="utf-8").splitlines() if line.strip()]
                self.assertEqual(len(rows), 1)
                self.assertEqual(rows[0]["tool"], "remember")
                self.assertTrue(rows[0]["confirmed"])
                self.assertTrue(rows[0]["ok"])
                self.assertEqual(rows[0]["session_id"], "s1")

    def test_memory_pending_is_gone_and_session_tools_registered(self):
        self.assertFalse(hasattr(chat_tools, "stage_pending"))
        self.assertFalse(hasattr(chat_tools, "get_pending"))
        self.assertFalse(hasattr(chat_tools, "pop_pending"))
        names = {s["function"]["name"] for s in chat_tools.tool_specs()}
        self.assertIn("session_search", names)
        self.assertIn("session_handoff", names)
        self.assertEqual(chat_tools.detect_action("导出交接摘要")["tool"], "session_handoff")
        hits = [x["tool"] for x in chat_tools.detect_read_tools("搜索历史会话")]
        self.assertIn("session_search", hits)

    def test_detection_actions_and_read_intents(self):
        cases = [
            ("部署防壁", "firewall_action", {"action": "deploy"}),
            ("全面部署", "firewall_action", {"action": "deploy_full"}),
            ("拆除防壁", "firewall_action", {"action": "teardown"}),
            ("紧急关闭", "firewall_action", {"action": "master_off"}),
            ("恢复默认", "firewall_action", {"action": "reset_defaults"}),
            ("开启蜜罐", "firewall_action", {"action": "set_weapon", "weapon": "honeytrap", "enabled": True}),
            ("运行治理检查", "run_governance_check", {}),
            ("重建知识图谱", "kg_rebuild", {}),
            ("项目脉动", "repo_pulse", {}),
            ("记住：我偏好中文回答", "remember", {"content": "我偏好中文回答"}),
            ("记住项目 proj1: 用 pytest 跑测试", "remember", {"scope": "project", "project_id": "proj1"}),
            ("修改记忆 mem-1: 新内容", "update_memory", {"id": "mem-1", "content": "新内容"}),
            ("删除记忆 mem-1", "forget_memory", {"id": "mem-1"}),
            ("全部已读", "outbox_ack", {"all": True}),
            ("接受建议 sug-1", "evolution_decide", {"suggestion_id": "sug-1", "decision": "accept"}),
            ("移除项目 proj-x", "remove_project", {"id": "proj-x"}),
            ("添加项目 D:/work/demo", "register_project", {"path": "D:/work/demo"}),
        ]
        for text, tool, subset in cases:
            act = chat_tools.detect_action(text)
            self.assertIsNotNone(act, text)
            self.assertEqual(act["tool"], tool, text)
            for k, v in subset.items():
                self.assertEqual(act["args"].get(k), v, f"{text}:{k}")

        self.assertEqual(chat_tools.detect_read_tools("查看系统状态")[0]["tool"], "system_status")
        self.assertIn("governance_status", [x["tool"] for x in chat_tools.detect_read_tools("治理评分多少")])
        self.assertIn("firewall_status", [x["tool"] for x in chat_tools.detect_read_tools("防壁状态")])
        self.assertEqual(chat_tools.detect_read_tools("待办有哪些")[0]["tool"], "todos_status")
        self.assertEqual(chat_tools.detect_read_tools("成长情况")[0]["tool"], "growth_status")
        self.assertEqual(chat_tools.detect_read_tools("邮件未读")[0]["tool"], "outbox_status")
        self.assertEqual(chat_tools.detect_read_tools("你能做什么")[0]["tool"], "capabilities_status")
        self.assertTrue(chat_tools.is_confirmation("确认"))
        self.assertTrue(chat_tools.is_confirmation("✅确认执行"))
        self.assertTrue(chat_tools.is_cancel("取消"))
        self.assertIsNone(chat_tools.detect_action("取消"))

    def test_action_summary_is_user_facing(self):
        self.assertIn("部署", chat_tools.action_summary("firewall_action", {"action": "deploy"}))
        pending = {"tool": "remember", "args": {"content": "abc"}, "summary": chat_tools.action_summary("remember", {"content": "abc"})}
        self.assertIn("写入用户记忆", chat_tools.pending_confirmation_text(pending))

    def test_snapshot_and_render_degrade_honestly(self):
        snap = {
            "schema": "siqqis.chat.system_snapshot.v1",
            "generated_at": "2026-01-01T00:00:00Z",
            "local_time": "2026-01-01T08:00:00+08:00",
            "host": {"available": False, "reason": "probe_down"},
            "governance": {"available": False, "reason": "missing"},
            "scheduler": {"available": False, "reason": "missing"},
            "firewall": {"available": False, "reason": "missing"},
            "knowledge": {"available": False, "reason": "missing"},
            "projects": {"available": True, "counts": {}},
            "outbox": {"available": True, "counts": {}},
        }
        text = chat_tools.render_system_context(snap)
        self.assertIn("实时系统上下文", text)
        self.assertIn("未知", text)
        self.assertLessEqual(len(text), chat_tools.CONTEXT_MAX_CHARS)

    def test_session_tools_registered_and_status(self):
        names = {s["function"]["name"] for s in chat_tools.tool_specs()}
        for name in ("session_status", "usage_status", "session_plan", "session_compact",
                     "session_close", "session_rename", "session_archive"):
            self.assertIn(name, names)
        self.assertEqual(chat_tools.detect_action("整理上下文")["tool"], "session_compact")
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.dict(os.environ, {"SIQQIS_CHAT_DB": str(Path(tmp) / "chat.db")}):
                from siqqis_core.services.siqqis import chat_session_store as store

                sid = store.create_session()["id"]
                store.replace_todos(sid, ["核对治理告警"])
                res = chat_tools.execute_tool("session_status", {"session_id": sid})
                self.assertTrue(res["ok"])
                self.assertEqual(res["session"]["id"], sid)
                self.assertEqual(len(res["todos"]), 1)
                usage = chat_tools.execute_tool("usage_status", {"session_id": sid})
                self.assertTrue(usage["ok"])
                self.assertIn("usage", usage)
                denied = chat_tools.execute_tool("session_plan", {"session_id": sid, "items": []})
                self.assertFalse(denied["ok"])
                self.assertEqual(denied["error"], "confirmation_required")

    def test_session_search_and_handoff_tools(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.dict(os.environ, {"SIQQIS_CHAT_DB": str(Path(tmp) / "chat.db")}):
                from siqqis_core.services.siqqis import chat_session_store as store

                sid = store.create_session(title="治理复盘")["id"]
                other = store.create_session(title="另一个")["id"]
                store.add_message(sid, "user", "记住：复盘要精简")
                store.add_message(sid, "assistant", "好的")
                res = chat_tools.execute_tool("session_search", {"q": "治理"})
                self.assertTrue(res["ok"])
                self.assertEqual(res["total"], 1)
                self.assertEqual(res["sessions"][0]["id"], sid)
                handoff = chat_tools.execute_tool("session_handoff", {"session_id": sid}, confirmed=True)
                self.assertTrue(handoff["ok"], handoff)
                self.assertTrue(handoff["handoff"])
                self.assertIn("复盘", handoff["handoff_text"])
                self.assertIsNotNone(store.get_session(sid)["closed_at"])
                self.assertIn("closed", [e["event"] for e in store.list_session_events(sid)])
                self.assertIsNotNone(store.get_session(other))

    def test_memory_search_tool_with_temp_db(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.dict(os.environ, {"SIQQIS_MEMORY_DB": str(Path(tmp) / "mem.db")}):
                from database.bridges import memory_bridge

                memory_bridge.add_memory(scope="user", content="回答用中文", title="偏好")
                res = chat_tools.execute_tool("memory_search", {"q": "中文"})
                self.assertTrue(res["ok"])
                self.assertEqual(res["count"], 1)
                self.assertEqual(res["items"][0]["title"], "偏好")


if __name__ == "__main__":
    unittest.main()
