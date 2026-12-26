# -*- coding: utf-8 -*-
"""落点存在性的三态判型（ADR-0380 W2）。

为什么要有这个模块
──────────────────
`if not path.exists(): return` 是本波审计抓出的核心病形（`DECLARATION_IMPL_RUNTIME_AUDIT_20260909.md`
§10A.5 / §10A.6）：实测 `_checks.py` 内 11 处、`daemon/ci.py` 内 2 处同形。它把三件
完全不同的事压成同一个静默形状 ——

  ① 这产物搬去肢体仓了      → 正常，母仓本就不该巡；
  ② 母仓自己域里的东西不见了 → 事故，必须出声；
  ③ 它设计上就是空的（首轮/无任务）→ 正常，但"正常"是需要理由和被追溯的判断。

15 天 48925 行 daemon.log 对这批巡逻**零留痕**，就是因为 ①②③ 在观测面上长成同一个样。

为什么放这里而不是留在 patrol 里
────────────────────────────────
巡逻、CI、后台任务清理三条链都要这个判据。放 `patrol_impl/_checks.py` 会让 `daemon/ci.py`
反向依赖巡逻内部（W2d 一度就是这么写的，属层次倒置）。判据本身与"谁在用"无关，故独立成模块。

口径
───
归属只认 `config/repo_registry.json` 的 `owns_domains` / `explicitly_not_owned`
（经 `utils.repo_identity` 解析），本模块不另立一张表 —— 另立就是第二份账，必腐。
"""
from __future__ import annotations

from . import logger

# 进程内去重：同一条巡逻反复缺失只告一次警，避免每 240 cycles 刷爆收件箱。
# 这是"降噪"，不是"降级"：ERROR 日志每轮都记，入箱告警才去重。
_ALERTED: set = set()
_NORMAL_LOGGED: set = set()


def domain_gate(path, *, label: str) -> bool:
    """True = 落点在，可以继续；False = 本轮不该跑，**且已经把理由说出来**。

    绝不静默：属肢体域记 INFO（可追溯回一条注册表域声明），母仓自己域里缺文件
    则 ERROR + 一次性入箱告警。
    """
    from pathlib import Path as _P

    p = _P(str(path))
    if p.exists():
        return True
    try:
        from utils.repo_identity import foreign_domain_reason

        reason = foreign_domain_reason(p)
    except Exception as e:  # noqa: BLE001 - 解析器本身坏了必须响，不能退化成「不属己」
        logger.error("%s 域归属解析失败(%s)，按事故处理: %s", label, type(e).__name__, p)
        return False
    if reason.startswith("not_owned:"):
        logger.info("%s 跳过：%s 属肢体域 %s，母仓不巡（源=config/repo_registry.json owns_domains）",
                    label, p, reason)
        return False
    logger.error("%s 落点缺失且无人声明归属 → 按事故出声: %s", label, p)
    if label not in _ALERTED:
        _ALERTED.add(label)
        try:
            from scripts.agent.agent_inbox_utils import write_message

            write_message(
                source="presence_domain_gate",
                title=f"{label} 的落点消失了",
                body=f"路径 {p} 不在母仓，也没有任何仓声明归属它。",
                priority="important",
                action_required="确认是被误删还是未登记域归属（补 config/repo_registry.json owns_domains）",
                dedup_key=f"presence_domain_gate_{label}",
            )
        except Exception as e:  # noqa: BLE001 - 告警通道坏了不能连带把事故也吞掉
            logger.error("%s 域门告警写入失败: %s", label, e)
    return False


def missing_is_normal(path, *, label: str, why: str) -> bool:
    """True = 落点在；False = 不在，且这是**被声明过的正常空态**。

    为什么"正常"也要出声：把某个缺失判成正常，是一个会过期的判断。今天 `data/task_graph`
    不存在确实等于没任务；三个月后它若因一次迁移而消失，这句"正常"就成了新的静默。
    所以理由必填（空理由直接 raise，不给橡皮图章留位置）、首次命中必记 INFO，
    让人能追到"是谁、凭什么说它正常"。
    """
    from pathlib import Path as _P

    p = _P(str(path))
    if p.exists():
        return True
    if not (why or "").strip():
        raise ValueError(f"{label}: missing_is_normal 必须给出理由；给不出就该走 domain_gate 出声")
    if label not in _NORMAL_LOGGED:
        _NORMAL_LOGGED.add(label)
        logger.info("%s: %s 不存在 → 按已声明的正常空态处理：%s", label, p, why)
    return False
