#!/usr/bin/env python3
"""母子仓脉动 repo_pulse · 只读模拟烟测（ADR-0297 验收执行层 + ADR-0377 W2 升格）。

使命：在不触碰任何真实子仓（<外部仓> / OneTakeMVP / LLM_Local…）的前提下，用临时假 git 仓
完整走查「检测 / 正向留痕 / 采集档 / export 契约 / 端口 / 容错 / 告警升级 / 覆盖度」链路。

模式：纯只读模拟 —— 临时目录内 git init 假仓作为观测对象，
monkeypatch `daemon.patrol_impl._checks` 的注册表/异常面/状态面/正向面四个路径常量；
不修改母仓 data/ 下任何真实文件。

用例（18 组）：
  ADR-0297 原语义（无声删除看门狗）
  1. 正常态         —— 零异常报告，但**必须留一条正向行**（W2 契约变更）
  2. 无声删除       —— unlink 未 git rm → silent_delete（repo/repo_id/count/sample/detected_at/guidance）
  2.5 dry 模式      —— 只检测不落盘（dry_plan 断言）
  3. 合法删除       —— git rm 暂存 → 差集排除，不误报
  4. 不可达         —— 路径不存在 → repo_unreachable 跳过不误报
  5. git 失败       —— 非 git 目录 → 三重试后 git_unavailable
  6. 连续 3 周期    —— 心跳 subrepo_integrity_alert + inbox；恢复后计数清零但条目保留
  ADR-0377 W2 新增
  7. 注册表缺失     —— registry_unavailable 开声（不降级为空清单继续跑）
  8. 旧表形状       —— 非 v2 schema → 拒收（禁止两份仓清单无声并存）
  9. 采集档 passive —— 不读 export、不探端口（not_in_tier）
  10. export 缺失   —— tier=light 无 SIQQIS_SUBSTATUS.json → export_missing 且不算异常、不告警
  11. export 新鲜/过期 —— export_ok → 改 mtime 后 export_stale
  12. 端口探测      —— 真 listener=open；死端口=closed；probe=false=not_probed
  13. 覆盖度        —— mother 不被巡逻；ignore 仓不算 gap；缺仓必须出现在 coverage_gap
  ADR-0377 W5 新增（自愿 export 契约）
  14. 白名单投影    —— 白名单内才摄值；白名单外只报键名，值不得进母仓
  15. 仓身份冒充    —— repo_id 与本仓不符 → export_repo_mismatch 且不投影任何值
  16. 缺必填字段    —— 无 pulse_at → export_missing_required 指名缺哪个，值不摄
  17. 长度与条数    —— 超 max_items/max_str_len → 裁剪并标 *_truncated
  18. 写侧参考实现  —— CLI 契约自检：dry-run 不落盘 / 白名单外键拒写 / 不许写到别的仓 / --check 反例必红

退出码：0 = 全 PASS | 1 = 有 FAIL
"""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from daemon.patrol_impl import _checks  # noqa: E402

_PASS: list[str] = []
_FAIL: list[str] = []

SCHEMA = "siqqis_core.repo_registry.v3"
EXPORT_SCHEMA = "siqqis_core.substatus.v1"


def check(name: str, cond: bool, detail: str = "") -> None:
    tag = "[PASS]" if cond else "[FAIL]"
    line = f"  {tag} {name}"
    if detail:
        line += f" — {detail}"
    try:
        print(line)
    except UnicodeEncodeError:
        # 一个乱码字符不该打断整场烟测（四十条断言的成果不能被 print 抹掉）：
        # 按当前控制台编码降级重写，但上面已存的 _PASS/_FAIL 不受影响。
        enc = getattr(sys.stdout, "encoding", "utf-8") or "utf-8"
        print(line.encode(enc, errors="replace").decode(enc, errors="replace"))
    (_PASS if cond else _FAIL).append(name)


def git(cwd: Path, *args: str) -> tuple[int, str]:
    proc = subprocess.run(
        ["git", "-C", str(cwd), *args],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    return proc.returncode, proc.stdout


def make_repo(root: Path, files: list[str]) -> Path:
    """在 root 下建一个含初始 commit 的假 git 仓（供观测，非真实子仓）。"""
    repo = root / "repo"
    repo.mkdir(parents=True)
    git(repo, "init", "-q", "--initial-branch=main")
    git(repo, "config", "user.name", "repo-pulse-test")
    git(repo, "config", "user.email", "repo-pulse@test.local")
    for f in files:
        p = repo / f
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("x", encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "init")
    return repo


def limb(rid: str, path, tier: str = "passive", **kw) -> dict:
    e = {"id": rid, "path": str(path), "role": "limb", "tier": tier, "vcs": "git"}
    e.update(kw)
    return e


def registry(repos: list[dict], ignore=None, export_max_age_hours: float = 24) -> dict:
    # 契约字段与母仓真表 config/repo_registry.json 同形：读侧一旦改成吃硬编默认值，
    # 这里的声明就没人验证了（那正是 W5 要堵的“两侧各判一次”）。
    return {
        "schema": SCHEMA,
        "version": "2.0",
        "export_contract": {"filename": "SIQQIS_SUBSTATUS.json", "schema": EXPORT_SCHEMA,
                            "max_age_hours": export_max_age_hours, "max_bytes": 262144,
                            "required_fields": ["schema", "repo_id", "pulse_at"],
                            "whitelist": ["schema", "repo_id", "pulse_at", "git", "services",
                                          "ports", "tests", "build", "notes"],
                            "max_items": 20, "max_str_len": 120},
        "patrol": {"alert_consecutive": 3},
        "repos": repos,
        "ignore": ignore or [],
    }


def run_once(tmp: Path, registry_data: dict | None, dry: bool = False):
    """monkeypatch 四个路径常量 → 观测 → 返回 (summary, 异常面行, 正向面行, 状态文件)。"""
    reg = tmp / "repo_registry.json"
    if registry_data is not None:
        reg.write_text(json.dumps(registry_data), encoding="utf-8")
    else:
        reg.unlink(missing_ok=True)
    report = tmp / "patrol_30_subrepo_integrity.jsonl"
    state = tmp / "repo_pulse_state.json"
    pulse = tmp / "repo_pulse.jsonl"
    old = (_checks._PULSE_REGISTRY, _checks._PULSE_REPORT, _checks._PULSE_STATE, _checks._PULSE_LOG)
    _checks._PULSE_REGISTRY = reg
    _checks._PULSE_REPORT = report
    _checks._PULSE_STATE = state
    _checks._PULSE_LOG = pulse
    try:
        summary = _checks.repo_pulse(dry_run=dry)
    finally:
        (_checks._PULSE_REGISTRY, _checks._PULSE_REPORT,
         _checks._PULSE_STATE, _checks._PULSE_LOG) = old

    def _rows(p: Path):
        if not p.exists():
            return []
        return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]

    return summary, _rows(report), _rows(pulse), (json.loads(state.read_text(encoding="utf-8"))
                                                  if state.exists() else {})


def entry_of(summary, rid: str) -> dict:
    return next((e for e in summary["repos"] if e.get("repo_id") == rid), {})


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="repo_pulse_smoke_"))
    try:
        print("== repo_pulse 只读模拟烟测（ADR-0297 七组 + ADR-0377 W2 六组）==")

        # ── 1. 正常态：零异常，但必须留正向行 ──
        repo1 = make_repo(tmp / "t1", ["a.txt", "sub/b.txt"])
        reg1 = registry([limb("t1", repo1)])
        s, lines, pulse, st = run_once(tmp, reg1)
        check("正常态-零异常报告", len(lines) == 0 and s["silent_found"] == 0, f"report={len(lines)}")
        check("正常态-零告警", not s["alerts"], str(s["alerts"]))
        check("正常态-正向留痕1行", len(pulse) == 1 and pulse[0]["status"] == "clean"
              and pulse[0].get("observed_at"), json.dumps(pulse, ensure_ascii=False)[:160])
        # W2 契约变更：健康也要进状态面（v1 只装异常仓 → “健康”与“没巡到”同形）
        rec1 = (st.get("repos") or {}).get("t1") or {}
        check("正常态-状态面记健康", rec1.get("status") == "clean"
              and rec1.get("last_observed_at") and rec1.get("last_clean_at"), json.dumps(st, ensure_ascii=False)[:200])

        # ── 2. 无声删除（事故特征） ──
        (repo1 / "a.txt").unlink()
        s, lines, pulse, st = run_once(tmp, reg1)
        rec = next((r for r in lines if r.get("kind") == "silent_delete"), None)
        check("无声删除-检出", s["silent_found"] == 1 and rec is not None,
              f"silent_found={s['silent_found']}")
        check("无声删除-字段齐全", bool(rec) and rec["count"] == 1 and rec["sample"] == ["a.txt"]
              and rec["repo"] == str(repo1) and rec.get("repo_id") == "t1"
              and "detected_at" in rec and "guidance" in rec,
              json.dumps(rec, ensure_ascii=False) if rec else "无记录")
        check("无声删除-状态面计数", (st.get("repos") or {}).get("t1", {}).get("consecutive") == 1,
              json.dumps(st.get("repos"), ensure_ascii=False)[:200])

        # ── 2.5 dry 模式：只检测不落盘 ──
        n_report, n_pulse = len(lines), len(pulse)
        s, lines, pulse, st = run_once(tmp, reg1, dry=True)
        check("dry模式-不落盘", len(lines) == n_report and len(pulse) == n_pulse,
              f"report={len(lines)} pulse={len(pulse)}")
        check("dry模式-dry_plan", s.get("dry_plan", {}).get("reports_would_append") == 1
              and s["dry_plan"].get("pulse_lines_would_append") == 1
              and s["silent_found"] == 1, str(s.get("dry_plan")))
        git(repo1, "restore", "a.txt")

        # ── 3. 合法暂存删除（git rm 未 commit） → 差集排除 ──
        repo3 = make_repo(tmp / "t3", ["keep.txt", "gone.txt"])
        git(repo3, "rm", "-q", "gone.txt")
        s, lines, pulse, st = run_once(tmp, registry([limb("t3", repo3)]))
        check("合法删除-不误报", s["silent_found"] == 0 and entry_of(s, "t3").get("status") == "clean",
              str(entry_of(s, "t3").get("status")))

        # ── 4. 不可达 ──
        s, lines, pulse, st = run_once(tmp, registry([limb("t4", tmp / "no_such_dir")]))
        check("不可达-异常面记录", any(r.get("kind") == "repo_unreachable" for r in lines)
              and s["silent_found"] == 0, json.dumps(lines, ensure_ascii=False)[:200])
        check("不可达-状态面留痕", entry_of(s, "t4").get("status") == "unreachable"
              and (st.get("repos") or {}).get("t4", {}).get("abnormal_streak") == 1,
              json.dumps(st.get("repos"), ensure_ascii=False)[:200])

        # ── 5. git 失败（非 git 目录 → 三重试 → git_unavailable） ──
        plain = tmp / "t5"
        plain.mkdir()
        s, lines, pulse, st = run_once(tmp, registry([limb("t5", plain)]))
        check("git失败-降级记录", any(r.get("kind") == "git_unavailable" for r in lines),
              json.dumps(lines, ensure_ascii=False)[:200])
        check("git失败-不误报silent", s["silent_found"] == 0, f"silent_found={s['silent_found']}")

        # ── 6. 连续 3 周期 → 心跳升级 + inbox；恢复 → 计数清零（条目保留） ──
        repo6 = make_repo(tmp / "t6", ["x.txt", "y.txt"])
        (repo6 / "x.txt").unlink()
        reg6 = registry([limb("t6", repo6)])
        inbox_msgs: list[dict] = []
        import scripts.agent.agent_inbox_utils as _abu
        _orig_write = _abu.write_message
        _abu.write_message = lambda **kw: inbox_msgs.append(kw)
        try:
            run_once(tmp, reg6)
            run_once(tmp, reg6)
            check("连续2周期-未升级", not _checks._state.get("patrol30_heartbeat_alert"),
                  str(_checks._state.get("patrol30_heartbeat_alert")))
            s3, _, _, st3 = run_once(tmp, reg6)
            hb = _checks._state.get("patrol30_heartbeat_alert", {})
            alert = hb.get("subrepo_integrity_alert", {})
            check("连续3周期-心跳升级", str(repo6) in alert, str(alert))
            check("连续3周期-inbox告警", any("无声删除" in m.get("title", "") for m in inbox_msgs),
                  f"inbox={len(inbox_msgs)} 条")
            check("连续3周期-状态计数", st3.get("repos", {}).get("t6", {}).get("consecutive") == 3,
                  json.dumps(st3.get("repos"), ensure_ascii=False)[:200])
            git(repo6, "restore", "x.txt")
            s4, _, _, st4 = run_once(tmp, reg6)
            check("恢复-心跳解除", not _checks._state.get("patrol30_heartbeat_alert"),
                  str(_checks._state.get("patrol30_heartbeat_alert")))
            # W2 契约变更：恢复后条目不删（保留 last_clean_at），只把 consecutive 归零
            check("恢复-计数归零且条目保留",
                  st4.get("repos", {}).get("t6", {}).get("consecutive") == 0
                  and st4.get("repos", {}).get("t6", {}).get("status") == "clean",
                  json.dumps(st4.get("repos"), ensure_ascii=False)[:200])
            check("恢复-状态静默", s4["silent_found"] == 0, f"silent_found={s4['silent_found']}")
        finally:
            _abu.write_message = _orig_write

        # ── 7. 注册表缺失 → 开声（不降级继续跑） ──
        s, lines, pulse, st = run_once(tmp, None)
        check("清单缺失-开声记录", any(r.get("kind") == "registry_unavailable" for r in lines),
              json.dumps(lines, ensure_ascii=False)[:200])
        check("清单缺失-不假装在巡检", s["silent_found"] == 0 and "registry_error" in s
              and "repos_expected" not in s, s.get("registry_error", ""))

        # ── 8. 旧表形状（v1 无 schema）→ 拒收 ──
        s, lines, pulse, st = run_once(tmp, {"repos": [{"path": str(repo1), "vcs": "git"}]})
        check("旧表-拒收", "schema" in str(s.get("registry_error", "")),
              str(s.get("registry_error"))[:160])

        # ── 9. passive 档不读 export 不探端口 ──
        repo9 = make_repo(tmp / "t9", ["f.txt"])
        r9 = registry([limb("t9", repo9, "passive",
                            status_export="SIQQIS_SUBSTATUS.json",
                            endpoints=[{"name": "p", "port": 8099}])])
        s, _, _, _ = run_once(tmp, r9, dry=True)
        sig = entry_of(s, "t9").get("signals", {})
        check("passive-不越档采集", sig.get("export", {}).get("state") == "not_in_tier"
              and sig.get("ports") == "not_in_tier" and sig.get("services") == "not_in_tier",
              json.dumps(sig, ensure_ascii=False)[:200])

        # ── 10. light 档缺 export → export_missing 且不算异常、不告警 ──
        r10 = registry([limb("t10", repo9, "light", status_export="SIQQIS_SUBSTATUS.json")])
        s, lines, pulse, st = run_once(tmp, r10, dry=True)
        e10 = entry_of(s, "t10")
        check("缺export-如实标注不判故障", e10["signals"]["export"]["state"] == "export_missing"
              and e10["status"] == "clean" and s["silent_found"] == 0,
              json.dumps(e10["signals"], ensure_ascii=False)[:160])

        # ── 11. export 新鲜 → ok；自报时刻过期 → stale；时刻不可解 → 退回文件 mtime ──
        def _iso(offset_s: float) -> str:
            # 不能用写死的时刻：否则烟测跑到第二天就“隔了一天”，测试变时炸弹
            return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + offset_s))

        sub = repo9 / "SIQQIS_SUBSTATUS.json"

        def write_sub(rid, pulse_at, **kw):
            doc = {"schema": EXPORT_SCHEMA, "repo_id": rid, "pulse_at": pulse_at}
            doc.update(kw)
            sub.write_text(json.dumps(doc), encoding="utf-8")

        r11 = registry([limb("t11", repo9, "light", status_export="SIQQIS_SUBSTATUS.json")])
        write_sub("t11", _iso(-60), tests={"passed": 30})
        s, _, _, _ = run_once(tmp, r11, dry=True)
        ex = entry_of(s, "t11")["signals"]["export"]
        check("export新鲜-ok", ex["state"] == "export_ok" and "tests" in ex.get("fields", []),
              json.dumps(ex, ensure_ascii=False)[:200])
        check("export只摄白名单字段值",
              (ex.get("substatus") or {}).get("tests") == {"passed": 30},
              json.dumps(ex.get("substatus"), ensure_ascii=False)[:160])
        check("export不把子仓payload摄进母仓", "payload" not in json.dumps(ex), json.dumps(ex)[:160])

        write_sub("t11", _iso(-100 * 3600), tests={"passed": 30})
        s, _, _, _ = run_once(tmp, r11, dry=True)
        ex2 = entry_of(s, "t11")["signals"]["export"]
        check("export过期-stale依据pulse_at",
              ex2["state"] == "export_stale" and ex2.get("age_basis") == "pulse_at"
              and float(ex2.get("self_reported_age_hours") or 0) > 24,
              json.dumps(ex2, ensure_ascii=False)[:200])

        write_sub("t11", "昨天下午", tests={"passed": 30})
        old_t = time.time() - 100 * 3600
        os.utime(sub, (old_t, old_t))
        s, _, _, _ = run_once(tmp, r11, dry=True)
        ex3 = entry_of(s, "t11")["signals"]["export"]
        check("export自报时刻不可解-退回mtime且明说",
              ex3["state"] == "export_stale" and ex3.get("age_basis") == "file_mtime"
              and ex3.get("pulse_at_unparseable") == "昨天下午",
              json.dumps(ex3, ensure_ascii=False)[:220])
        os.remove(sub)

        # ── 11.5 export schema 冒充 → 报错不猜 ──
        sub.write_text(json.dumps({"schema": "siqqis_core.substatus.v999"}), encoding="utf-8")
        r11c = registry([limb("t11c", repo9, "light", status_export="SIQQIS_SUBSTATUS.json")])
        s, _, _, _ = run_once(tmp, r11c, dry=True)
        check("export版本不符-不猜语义",
              entry_of(s, "t11c")["signals"]["export"]["state"] == "export_schema_mismatch",
              json.dumps(entry_of(s, "t11c")["signals"]["export"], ensure_ascii=False)[:160])
        os.remove(sub)

        # ── 12. 端口：开着 ≠ 是这个仓的服务（2026-09-06 实测 8099 被母仓自己占用）──
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        live_port = listener.getsockname()[1]
        try:
            r12 = registry([limb("t12", repo9, "light", status_export="SIQQIS_SUBSTATUS.json",
                                 endpoints=[{"name": "live", "port": live_port},
                                            {"name": "dead", "port": 1},
                                            {"name": "off", "port": live_port, "probe": False}])])
            s, _, _, _ = run_once(tmp, r12, dry=True)
            ports = entry_of(s, "t12")["signals"]["ports"]
            check("端口-归属不明不记成本仓健康",
                  ports.get("live") == "open_but_owned_by:unregistered",
                  json.dumps(ports, ensure_ascii=False))
            check("端口-closed/not_probed 不受归属改动影响",
                  ports.get("dead") == "closed" and ports.get("off") == "not_probed",
                  json.dumps(ports, ensure_ascii=False))
            check("端口-正对照：表里声明了监听者路径就给 open",
                  _checks._pulse_port_owner(live_port, [{"id": "self-host", "path": os.getcwd()}]) == "self-host",
                  repr(_checks._pulse_port_owner(live_port, [{"id": "self-host", "path": os.getcwd()}])))
        finally:
            listener.close()

        # ── 13. 覆盖度：mother 不被巡逻；ignore 不算 gap；缺仓必显 ──
        missing = tmp / "t13_absent"
        regm = registry([
            {"id": "mother-x", "path": str(repo1), "role": "mother", "tier": "full", "vcs": "git"},
            limb("t13a", repo9, "light", status_export="SIQQIS_SUBSTATUS.json"),
            limb("t13b", missing, "passive"),
            limb("t13i", repo1, "passive"),
        ], ignore=[{"path": str(repo1), "reason": "smoke：验证白名单不被误算成 gap"}])
        s, _, _, st = run_once(tmp, regm, dry=True)
        ids = [e.get("repo_id") for e in s["repos"]]
        check("覆盖度-mother不进巡逻列表", "mother-x" not in ids, str(ids))
        check("覆盖度-ignore不算gap",
              entry_of(s, "t13i").get("status") == "ignored" and "t13i" not in (s.get("coverage_gap") or [])
              and s["repos_expected"] == 2, f"expected={s['repos_expected']} gap={s['coverage_gap']}")
        check("覆盖度-缺仓如实为unreachable", entry_of(s, "t13b").get("status") == "unreachable"
              and s["repos_observed"] == 2, f"observed={s['repos_observed']}")
        check("覆盖度-有预算声明", s.get("budget_ms", 0) > 0 and "budget_exceeded" in s,
              f"{s.get('duration_ms')}ms/{s.get('budget_ms')}ms")

        # ── 14. 白名单外键：只报键名，值进不了母仓 ──
        sub = repo9 / "SIQQIS_SUBSTATUS.json"
        sub.write_text(json.dumps({"schema": EXPORT_SCHEMA, "repo_id": "t14", "pulse_at": _iso(-60),
                                   "tests": {"passed": 1},
                                   "source_dump": "整份源码不该过来",
                                   "db_dsn": "postgres://u:p@h/db"}, ensure_ascii=False), encoding="utf-8")
        r14 = registry([limb("t14", repo9, "light", status_export="SIQQIS_SUBSTATUS.json")])
        s, _, _, _ = run_once(tmp, r14, dry=True)
        ex14 = entry_of(s, "t14")["signals"]["export"]
        blob14 = json.dumps(ex14, ensure_ascii=False)
        check("白名单外-只报名字不摄值",
              ex14["state"] == "export_ok" and sorted(ex14.get("extra_fields") or []) == ["db_dsn", "source_dump"]
              and "整份源码不该过来" not in blob14 and "postgres://u:p@h/db" not in blob14,
              blob14[:240])

        # ── 15. 冒充他仓身份 → 不取任何值 ──
        sub.write_text(json.dumps({"schema": EXPORT_SCHEMA, "repo_id": "some-other-repo",
                                   "pulse_at": _iso(-60), "tests": {"passed": 9999}}), encoding="utf-8")
        r15 = registry([limb("t15", repo9, "light", status_export="SIQQIS_SUBSTATUS.json")])
        s, _, _, _ = run_once(tmp, r15, dry=True)
        ex15 = entry_of(s, "t15")["signals"]["export"]
        check("冒充他仓-拒取数据",
              ex15["state"] == "export_repo_mismatch" and "substatus" not in ex15
              and "9999" not in json.dumps(ex15, ensure_ascii=False),
              json.dumps(ex15, ensure_ascii=False)[:220])

        # ── 16. 缺必填 pulse_at → 指名缺哪个，值不摄 ──
        sub.write_text(json.dumps({"schema": EXPORT_SCHEMA, "repo_id": "t16",
                                   "services": [{"name": "svc-不该被摄"}]}, ensure_ascii=False),
                       encoding="utf-8")
        r16 = registry([limb("t16", repo9, "light", status_export="SIQQIS_SUBSTATUS.json")])
        s, _, _, _ = run_once(tmp, r16, dry=True)
        ex16 = entry_of(s, "t16")["signals"]["export"]
        check("缺必填-指名字段且不摄值",
              ex16["state"] == "export_missing_required" and ex16.get("missing_fields") == ["pulse_at"]
              and "substatus" not in ex16
              and "svc-不该被摄" not in json.dumps(ex16, ensure_ascii=False),
              json.dumps(ex16, ensure_ascii=False)[:220])

        # ── 17. 超条数 / 超长度 → 裁剪并标 *_truncated ──
        sub.write_text(json.dumps({"schema": EXPORT_SCHEMA, "repo_id": "t17", "pulse_at": _iso(-60),
                                   "services": [{"svc": i} for i in range(50)],
                                   "notes": "长" * 300}), encoding="utf-8")
        r17 = registry([limb("t17", repo9, "light", status_export="SIQQIS_SUBSTATUS.json")])
        s, _, _, _ = run_once(tmp, r17, dry=True)
        ex17 = entry_of(s, "t17")["signals"]["export"]
        sub17 = ex17.get("substatus") or {}
        check("超量裁剪有标记且不透传母仓",
              ex17["state"] == "export_ok" and len(sub17.get("services") or []) == 20
              and sub17.get("services_truncated") == 30 and len(str(sub17.get("notes"))) == 121,
              f"services={len(sub17.get('services') or [])} trunc={sub17.get('services_truncated')} "
              f"notes={len(str(sub17.get('notes')))}")
        os.remove(sub)

        # ── 18. 写侧参考实现：契约自检（不碰任何真实仓）──
        root_dir = Path(__file__).resolve().parents[2]
        writer = str(root_dir / "scripts" / "governance" / "export_siqqis_core_substatus.py")

        def wrun(*args):
            # 本脚本是读方，就得以 utf-8 与子进程约好（否则子进程跟随控制台 cp936，
            # 这边按 utf-8 解就会得到 U+FFFD —— 同一个 GBK 病灶的另一个方向）
            return subprocess.run([sys.executable, writer, *args], cwd=str(root_dir),
                                  capture_output=True, text=True, encoding="utf-8",
                                  errors="replace", timeout=180, shell=False,
                                  env=dict(os.environ, PYTHONIOENCODING="utf-8"))

        wr1 = wrun("--repo-id", "t18", "--dry-run", "--out", str(tmp / "SIQQIS_SUBSTATUS.json"))
        wrote = (tmp / "SIQQIS_SUBSTATUS.json").is_file()
        check("写侧-dry-run 不落盘", wr1.returncode == 0 and not wrote
              and EXPORT_SCHEMA in (wr1.stdout or ""),
              f"rc={wr1.returncode} wrote={wrote} " + (wr1.stdout or "")[-120:])

        extras = tmp / "extras.json"
        extras.write_text(json.dumps({"services": [{"name": "svc-a", "state": "running"}],
                                      "secrets": "token=abc", "source_dump": "源码",
                                      "repo_id": "覆盖尝试"}, ensure_ascii=False), encoding="utf-8")
        wr2 = wrun("--repo-id", "t18", "--from-json", str(extras), "--out", str(tmp / "SIQQIS_SUBSTATUS.json"))
        doc18 = json.loads((tmp / "SIQQIS_SUBSTATUS.json").read_text(encoding="utf-8")) \
            if (tmp / "SIQQIS_SUBSTATUS.json").is_file() else {}
        check("写侧-白名单外与身份覆盖一律拒",
              wr2.returncode == 0 and "secrets" not in doc18 and "source_dump" not in doc18
              and doc18.get("repo_id") == "t18" and doc18.get("schema") == EXPORT_SCHEMA,
              f"rc={wr2.returncode} keys={sorted(doc18)}")

        outside = root_dir.parent / "__smoke_w5_outside__" / "SIQQIS_SUBSTATUS.json"
        wr3 = wrun("--repo-id", "t18", "--out", str(outside))
        check("写侧-无权写到别的仓",
              wr3.returncode == 2 and not outside.exists(),
              f"rc={wr3.returncode} exists={outside.exists()} " + (wr3.stdout or "")[-120:])

        bad18 = tmp / "bad18.json"
        bad18.write_text(json.dumps({"schema": "siqqis_core.substatus.v99", "repo_id": "t18"}), encoding="utf-8")
        wr4 = wrun("--repo-id", "t18", "--check", "--out", str(bad18))
        check("写侧-契约反例必须红", wr4.returncode == 1 and "schema" in (wr4.stdout or ""),
              f"rc={wr4.returncode} " + (wr4.stdout or "").replace("\n", " | ")[-160:])

        wr5 = wrun("--check", "--out", str(tmp / "SIQQIS_SUBSTATUS.json"))
        # 不给 --repo-id 时从母仓注册表派生身份；派生成的 siqqis_core-mother 与本仓自报 t18 不符
        # → 必须拒。两条一起验：“能派生”与“派生出来就拿来对账”都不是空话。
        check("写侧-母仓派生身份并与自报对账",
              wr5.returncode == 1 and "siqqis_core-mother" in (wr5.stdout or "")
              and "repo_id" in (wr5.stdout or ""),
              f"rc={wr5.returncode} " + (wr5.stdout or "").replace("\n", " | ")[-160:])

        wr6 = wrun("--repo-id", "t18", "--check", "--out", str(tmp / "SIQQIS_SUBSTATUS.json"))
        check("写侧-身份相符时契约通过", wr6.returncode == 0 and "契约符合" in (wr6.stdout or ""),
              f"rc={wr6.returncode} " + (wr6.stdout or "").replace("\n", " | ")[-160:])

    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print(f"\n结果: {len(_PASS)} PASS / {len(_FAIL)} FAIL")
    if _FAIL:
        print("失败项: " + ", ".join(_FAIL))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
