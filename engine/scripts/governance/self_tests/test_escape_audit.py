"""逃生口审计契约测试（只加审计，守卫阻断行为零变化）。

每个测试命名它要抓的生产变更：
- 审计函数抛异常              → 守卫会被拖死（全仓写面死锁）
- 写入覆盖而非追加            → 历史逃生记录丢失
- 缺字段（guard/channel/时刻）→ 事后无法归因是哪条口谁触发
- 失败时静默 return           → 违「不静默放行」，须响亮报 stderr
- 越权改守卫行为或 sys.exit   → 本批只加审计
"""
from __future__ import annotations

import json

from scripts.governance.escape_audit import record_escape


def test_writes_one_line_with_required_fields(tmp_path):
    p = tmp_path / "audit.jsonl"
    ok = record_escape(guard="gate-guard", channel="env:SIQQIS_SKIP_GATE_GUARD",
                       tool="Write", paths=["AGENTS.md"], session="s1", agent="nv-yao",
                       audit_path=p)
    assert ok is True
    rows = [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()]
    assert len(rows) == 1
    for key in ("ts", "guard", "channel", "tool", "paths", "session", "agent"):
        assert key in rows[0]
    assert rows[0]["guard"] == "gate-guard"
    assert rows[0]["paths"] == ["AGENTS.md"]


def test_appends_not_overwrites(tmp_path):
    p = tmp_path / "audit.jsonl"
    record_escape(guard="g", channel="c1", audit_path=p)
    record_escape(guard="g", channel="c2", audit_path=p)
    rows = [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()]
    assert len(rows) == 2
    assert [r["channel"] for r in rows] == ["c1", "c2"]


def test_never_raises_on_unwritable_path(tmp_path):
    ok = record_escape(guard="g", channel="c", audit_path=tmp_path)
    assert ok is False


def test_never_raises_on_bad_arguments(tmp_path):
    p = tmp_path / "audit.jsonl"
    assert record_escape(guard=None, channel=None, tool=None, paths=None,
                         session=None, agent=None, audit_path=p) in (True, False)


def test_failure_is_loud_on_stderr(tmp_path, capsys):
    record_escape(guard="g", channel="c", audit_path=tmp_path)
    captured = capsys.readouterr()
    assert captured.err.strip() != ""


def test_creates_parent_directory(tmp_path):
    p = tmp_path / "deep" / "nested" / "audit.jsonl"
    assert record_escape(guard="g", channel="c", audit_path=p) is True
    assert p.exists()