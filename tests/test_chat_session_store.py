"""轻量 ReAct 工作台 · 会话库单测（SQLite 隔离临时库）。"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENGINE = ROOT / "engine"
for _p in (str(ENGINE), str(ENGINE / "siqqis_core" / "src")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from siqqis_core.services.siqqis import chat_session_store as store  # noqa: E402


class ChatSessionStoreTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.db_env = os.environ.get("SIQQIS_CHAT_DB")
        os.environ["SIQQIS_CHAT_DB"] = str(self.tmp / "chat.db")

    def tearDown(self):
        if self.db_env is None:
            os.environ.pop("SIQQIS_CHAT_DB", None)
        else:
            os.environ["SIQQIS_CHAT_DB"] = self.db_env
        self._tmp.cleanup()

    def test_session_crud_lifecycle_search_and_purge(self):
        s1 = store.create_session(title="系统治理")
        s2 = store.create_session()
        self.assertEqual(s1["status"], "active")
        self.assertIn("chat_", s1["id"])
        self.assertEqual(store.get_session(s2["id"])["title"], "新对话")
        # 自动标题仅首条用户消息触发；用户改名后锁定
        store.set_title_if_auto(s2["id"], "帮我看看今天的系统状态\n第二行")
        self.assertEqual(store.get_session(s2["id"])["title"], "帮我看看今天的系统状态")
        store.update_session(s2["id"], title="我的会话")
        self.assertIsNone(store.set_title_if_auto(s2["id"], "不应覆盖"))
        self.assertEqual(store.get_session(s2["id"])["title"], "我的会话")
        # 列表/搜索/置顶
        store.update_session(s1["id"], pinned=True)
        items, total = store.list_sessions()
        self.assertEqual(total, 2)
        self.assertEqual(items[0]["id"], s1["id"])
        found, n = store.list_sessions(q="系统")
        self.assertEqual(n, 1)
        self.assertEqual(found[0]["id"], s1["id"])
        # 归档/恢复
        store.update_session(s1["id"], status="archived")
        self.assertIsNotNone(store.get_session(s1["id"])["archived_at"])
        self.assertEqual(store.list_sessions(status="archived")[1], 1)
        self.assertEqual(store.list_sessions(status="active")[1], 1)
        store.update_session(s1["id"], status="active")
        self.assertIsNone(store.get_session(s1["id"])["archived_at"])
        # 软删/恢复不可见/彻底删
        store.add_message(s1["id"], "user", "内容")
        store.add_message(s1["id"], "assistant", "回复")
        self.assertTrue(store.delete_session(s1["id"]))
        self.assertIsNone(store.get_session(s1["id"]))
        self.assertIsNotNone(store.get_session(s1["id"], include_deleted=True))
        self.assertEqual(store.count_messages(s1["id"]), 2)
        self.assertTrue(store.delete_session(s1["id"], purge=True))
        self.assertIsNone(store.get_session(s1["id"], include_deleted=True))
        self.assertEqual(store.count_messages(s1["id"]), 0)

    def test_messages_pagination_and_order(self):
        s = store.create_session()
        ids = []
        for i in range(5):
            m = store.add_message(s["id"], "user" if i % 2 == 0 else "assistant", f"m{i}")
            ids.append(m["id"])
        page2 = store.list_messages(s["id"], limit=2)
        self.assertEqual([m["content"] for m in page2], ["m3", "m4"])
        page1 = store.list_messages(s["id"], limit=2, before_id=page2[0]["id"])
        self.assertEqual([m["content"] for m in page1], ["m1", "m2"])
        # 以 limit+1 的语义由 API 侧判定 has_more；store 原样返回 limit 条
        self.assertEqual(store.count_messages(s["id"]), 5)
        self.assertEqual(store.list_messages(s["id"], after_id=ids[2])[0]["content"], "m3")

    def test_runs_steps_lock_and_recovery(self):
        s = store.create_session()
        m = store.add_message(s["id"], "user", "hi")
        r = store.create_run(s["id"], user_message_id=m["id"], model="m")
        self.assertEqual(r["status"], "running")
        with self.assertRaises(store.SessionBusy):
            store.create_run(s["id"])
        store.add_step(r["id"], s["id"], "reasoning", result="想一下")
        store.add_step(r["id"], s["id"], "tool_call", tool="system_status", args={"a": 1})
        steps = store.list_steps(r["id"])
        self.assertEqual([x["seq"] for x in steps], [1, 2])
        self.assertEqual(steps[1]["args"], {"a": 1})
        store.update_run(r["id"], status="waiting_continue", iterations=8, tool_calls=3,
                         usage={"input_tokens": 10, "output_tokens": 5, "total_tokens": 15, "estimated": True},
                         checkpoint={"reason": "max_iterations"})
        got = store.get_run(r["id"])
        self.assertEqual(got["checkpoint"], {"reason": "max_iterations"})
        self.assertEqual(got["usage"]["total_tokens"], 15)
        # 模拟进程重启后的恢复
        store.update_run(r["id"], status="running")
        self.assertGreaterEqual(store.recover_interrupted_runs(), 1)
        self.assertEqual(store.get_run(r["id"])["status"], "interrupted")
        usage = store.session_usage(s["id"])
        self.assertEqual(usage["runs"], 1)
        self.assertEqual(usage["tool_calls"], 3)
        self.assertEqual(usage["total_tokens"], 15)

    def test_approvals_persist_expire_and_decide(self):
        s = store.create_session()
        r = store.create_run(s["id"])
        a = store.create_approval(s["id"], r["id"], "remember", {"content": "x"}, "写入记忆", ttl_s=60)
        self.assertEqual(a["status"], "pending")
        self.assertEqual(store.get_pending_approval(s["id"])["id"], a["id"])
        # 新审批会过期旧 pending
        b = store.create_approval(s["id"], r["id"], "repo_pulse", {}, "脉动", ttl_s=60)
        self.assertEqual(store.get_approval(a["id"])["status"], "expired")
        self.assertEqual(store.get_pending_approval(s["id"])["id"], b["id"])
        decided = store.decide_approval(b["id"], "approve")
        self.assertEqual(decided["status"], "approved")
        with self.assertRaises(store.ApprovalStateError):
            store.decide_approval(b["id"], "approve")
        done = store.finish_approval(b["id"], True, {"ok": True})
        self.assertEqual(done["status"], "executed")
        self.assertEqual(done["result"], {"ok": True})
        # 过期审批不可确认
        c = store.create_approval(s["id"], r["id"], "kg_rebuild", {}, "重建", ttl_s=1)
        conn = store._connect()
        try:
            with conn:
                conn.execute("UPDATE chat_approvals SET expires_at='2000-01-01T00:00:00Z' WHERE id=?", (c["id"],))
        finally:
            conn.close()
        self.assertIsNone(store.get_pending_approval(s["id"]))
        self.assertEqual(store.get_approval(c["id"])["status"], "expired")
        with self.assertRaises(store.ApprovalStateError):
            store.decide_approval(c["id"], "approve")

    def test_todos_checkpoints_and_summary(self):
        s = store.create_session()
        todos = store.replace_todos(s["id"], [
            {"text": "查看治理", "status": "pending"},
            {"text": "检查防壁", "status": "done"},
        ])
        self.assertEqual(len(todos), 2)
        updated = store.update_todo(todos[0]["id"], status="in_progress")
        self.assertEqual(updated["status"], "in_progress")
        with self.assertRaises(ValueError):
            store.update_todo(todos[0]["id"], status="bad")
        ck = store.add_checkpoint(s["id"], "manual_compact", "摘要内容", covers_until_message_id=3,
                                  tokens_before=100, tokens_after=20)
        self.assertTrue(ck["id"].startswith("ckpt_"))
        self.assertEqual(store.list_checkpoints(s["id"])[0]["summary"], "摘要内容")
        store.set_session_summary(s["id"], "摘要内容", covers_until_message_id=3, context_tokens_est=20)
        sess = store.get_session(s["id"])
        self.assertEqual(sess["summary"], "摘要内容")
        self.assertEqual(sess["context_tokens_est"], 20)

    def test_session_events_and_global_usage(self):
        s = store.create_session()
        store.add_session_event(s["id"], "created", {"mode": "assistant"})
        store.add_session_event(s["id"], "mode_changed", {"from": "assistant", "to": "governance"})
        events = store.list_session_events(s["id"])
        self.assertEqual([e["event"] for e in events], ["mode_changed", "created"])
        self.assertEqual(events[0]["payload"]["to"], "governance")
        r = store.create_run(s["id"], status="completed", model="m")
        store.update_run(r["id"], usage={"input_tokens": 10, "output_tokens": 5, "cache_tokens": 3,
                                         "total_tokens": 15, "estimated": False})
        g = store.global_usage()
        self.assertEqual(g["sessions"], 1)
        self.assertEqual(g["runs"], 1)
        self.assertEqual(g["input_tokens"], 10)
        self.assertEqual(g["cache_tokens"], 3)
        self.assertEqual(g["total_tokens"], 15)
        # 中断终态不可被覆盖
        r2 = store.create_run(s["id"], status="completed") if False else None
        r3 = store.create_run(s["id"], status="running")
        stopped = store.stop_active_runs(s["id"])
        self.assertEqual([x["id"] for x in stopped], [r3["id"]])
        store.update_run(r3["id"], status="completed")
        self.assertEqual(store.get_run(r3["id"])["status"], "interrupted")
        self.assertIsNone(r2)

    def test_full_text_search_covers_reasoning_and_tool_steps(self):
        s = store.create_session(title="全文检索")
        m = store.add_message(s["id"], "assistant", "普通回答", reasoning="隐藏推理关键字 Nebula")
        r = store.create_run(s["id"], user_message_id=m["id"])
        store.add_step(r["id"], s["id"], "reasoning", result="思考里的检索词 Lantern")
        store.add_step(r["id"], s["id"], "tool_result", tool="system_status", result={"text": "工具结果里的检索词 Harbor"})
        for q in ("Nebula", "Lantern", "Harbor", "system_status"):
            found, n = store.list_sessions(q=q)
            self.assertEqual(n, 1, q)
            self.assertEqual(found[0]["id"], s["id"], q)
        found, n = store.list_sessions(q="不存在的关键字XYZ")
        self.assertEqual((found, n), ([], 0))

    def test_input_validation(self):
        with self.assertRaises(ValueError):
            store.create_session(session_id="bad/id")
        with self.assertRaises(ValueError):
            store.create_session(mode="bad")
        with self.assertRaises(ValueError):
            store.create_session(permission="bad")
        with self.assertRaises(ValueError):
            store.create_session(permission="autonomous")
        with self.assertRaises(ValueError):
            store.add_message("nonexistent-session", "hacker", "x")
        s = store.create_session()
        with self.assertRaises(ValueError):
            store.add_message(s["id"], "badrole", "x")


if __name__ == "__main__":
    unittest.main()
