"""流水线引擎 · 活知识图谱 V0.1 Builder

契约 / 数据源 / 红线见 docs/platform/PIPELINE_ENGINE_LIVING_KG.md

V0.1 策略（红线 R-0.1）：
    本版本 **不读** 运行时 DB / checkpoint 目录 / execution 目录。
    仅从已固化的 SSOT 文档 + git 元数据合成投影。
    运行时接入留 V0.2（引擎贯通后）。

产物：
    - data/pipeline_engine_living_kg.json        （机器可读）
    - data/pipeline_engine_living_kg_snapshot.md （人类可读 · 大王扫一眼）

用法：
    python scripts/kg/build_pipeline_engine_living_kg.py
    python scripts/kg/build_pipeline_engine_living_kg.py --dry-run  # 只打到 stdout 不写文件
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
DATA_DIR = REPO_ROOT / "data"
DOCS_PLATFORM = REPO_ROOT / "docs" / "platform"
DOCS_WORKFLOW = REPO_ROOT / "docs" / "workflow_studio"

OUT_JSON = DATA_DIR / "pipeline_engine_living_kg.json"
OUT_MD = DATA_DIR / "pipeline_engine_living_kg_snapshot.md"

KG_VERSION = "0.1"
GENERATOR = "scripts/kg/build_pipeline_engine_living_kg.py"


# =====================================================================
# helpers
# =====================================================================
def _git(*args: str) -> str:
    """Run a git command, return stripped stdout or empty string on failure."""
    try:
        result = subprocess.run(
            ["git", *args],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            timeout=10,
            check=False, encoding="utf-8", errors="replace",
        )
        return result.stdout.strip() if result.returncode == 0 else ""
    except Exception:
        return ""


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _read_doc(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except Exception:
        return ""


# =====================================================================
# section builders
# =====================================================================
def build_north_star() -> dict[str, Any]:
    # V0.1: 从大王话语 + 本轮 task_context 手工写入
    # V0.3 再接动态 task_context
    return {
        "mission": "流水线引擎独立 KG · 引擎贯通 · 视频合成出来",
        "deadline": "今夜 T3 窗内",
        "source": "king_words · 2026-04-20 晚 · 不要挤牙膏 · 慢下来",
        "non_negotiables": [
            "先探已有再造新（§7 铁律）",
            "阻断=呼吸 · 人审不是 bug",
            "任意节点冷启动 · 不许从头炒",
            "契约 test 优先于真 e2e",
        ],
    }


def build_engine_state() -> dict[str, Any]:
    head = _git("log", "-1", "--format=%H|%s")
    sha, title = ("", "")
    if head and "|" in head:
        sha, title = head.split("|", 1)

    # Wave 1 commit: 34e3504a refactor(engine): Wave 1 · ControlFlowRouter 抽离
    # Knife12 commit: c98cfc11 qc_result_structure enforce_rules default True
    wave1_line = _git("log", "--all", "--oneline", "--grep=Wave 1", "-1")
    knife12_line = _git("log", "--all", "--oneline", "--grep=Knife12", "-1")

    return {
        "engine_name": "taiji_v1",
        "current_wave": "Route B Wave 1 · ControlFlowRouter 抽离（完成）",
        "latest_commit": {"sha": sha[:10], "title": title},
        "wave1_commit_line": wave1_line,
        "knife12_commit_line": knife12_line,
        "feature_flags": {
            "TAIJI_NEW_CONTROL_ROUTER": "default=0 · contract 102/102 both modes · 2462 baseline 0 regression",
        },
        "knife_family": [
            {"id": "R1", "status": "live", "loc": "retry_node (装饰层重试)"},
            {"id": "R2", "status": "live (impl gap · ATLAS §4 GAP-2)", "loc": "node.error_strategy"},
            {"id": "R3", "status": "live", "loc": "_continue_paused_execution"},
            {"id": "Knife10", "status": "live", "loc": "_fanout_all_failures_are_transient"},
            {
                "id": "Knife11",
                "status": "backlog · Wave 3",
                "loc": "_fanout_all_tasks_paused_for_review (PausedResumeController)",
            },
            {
                "id": "Knife12",
                "status": "live (2026-04-21, c98cfc11)",
                "loc": "qc_result_structure.enforce_rules default=True",
            },
        ],
        "axioms": [
            "阻断=呼吸",
            "A1.1 阻断必发 token · token 必入 review_awakeable_registry（ADR-0041）",
            "A1.2 恢复凭 token O(1) 反查 · 禁 bare-id / endswith 启发式",
            "四层刀正交叠加",
            "任意节点冷启动",
            "checkpoint = 可续跑权威",
            "契约 test 优先于真 e2e",
        ],
    }


def build_concepts() -> list[dict[str, Any]]:
    """可检索概念节点（计划 KPI：living KG 含 awakeable + A1 呼吸公理）。"""
    return [
        {
            "id": "concept:pause_is_breathing_a1",
            "label": "阻断=呼吸 · 太极 A1",
            "truth_sources": [
                "docs/platform/TAIJI_ASYNC_LOOP_TOPOLOGY_ENGINE_OBSERVABILITY_V1.md §一·A1",
            ],
        },
        {
            "id": "concept:awakeable_token_registry",
            "label": "Awakeable Token Registry（review_task_id → 精确 locator）",
            "truth_sources": [
                "docs/adr/ADR-0041-awakeable-token-registry.md",
                "services/review_awakeable_registry.py",
                "docs/review/HUMAN_REVIEW_GATE_ENGINE_SSOT.md",
            ],
        },
        {
            "id": "concept:no_fallback_compatible_layer",
            "label": "无兼容降落伞层 · apply 必 exact_locator · bridge registry miss 硬拒",
            "truth_sources": [
                "docs/adr/ADR-0041-awakeable-token-registry.md",
                "services/workflow_flatten_execution_impl/_execution_body.py",
                "services/workflow_review_session_bridge.py",
            ],
        },
        {
            "id": "concept:sketch_first",
            "label": "设计先行 · 无子系统三件套不动引擎代码",
            "truth_sources": [
                "docs/engine/SOP_DESIGN_FIRST.md",
                "scripts/governance/design_first_gates.py",
            ],
        },
        {
            "id": "concept:contract_before_impl",
            "label": "契约先于实现 · Phase3 红测再 Phase4 实现",
            "truth_sources": [
                "docs/engine/SOP_DESIGN_FIRST.md",
                "AGENTS.md",
            ],
        },
        {
            "id": "concept:test_verifies_invariant",
            "label": "测试验收不变量 · 非硬测刷绿",
            "truth_sources": [
                "docs/engine/SOP_DESIGN_FIRST.md",
                ".cursor/rules/design-first-sop.mdc",
            ],
        },
        {
            "id": "concept:no_sketch_no_code",
            "label": "无 Sketch 无代码 · pre-commit 与 Phase 0 对齐",
            "truth_sources": [
                "docs/engine/SOP_DESIGN_FIRST.md",
                "config/governance_policy.json",
            ],
        },
        {
            "id": "concept:runtime_self_description",
            "label": "运行时自描述 · 拦截点登记 + pointer + Layer1 对账",
            "truth_sources": [
                "docs/engine/INTERCEPT_POINT_REGISTRY.yaml",
                "docs/engine/RUNTIME_SELF_DESCRIPTION_SOP.md",
                "docs/adr/ADR-0042-runtime-self-describing-intercepts.md",
            ],
        },
    ]


def build_pipeline_state() -> dict[str, Any]:
    return {
        "active_families": [
            {
                "family": "0410_clay_cluster",
                "workflow_id": "ca4a4a6c-68ce-4428-8687-306fa1298490",
                "cluster_count": 9,
                "cluster_state": {
                    "C1": {
                        "health": "contract_greenlit_20260421 · real_e2e_not_run",
                        "last_blocker": "GAP-A · qc_result_structure.enforce_rules 默认 False",
                        "last_greenlight": "Knife12 · c98cfc11（契约层）",
                        "last_contract_step": 62,
                        "last_paused_at": "c1.node-37 (human_qc) · 契约描述态 · 磁盘未落",
                        "history_note": "C1 反复卡 3 个月 · Knife12 契约层贯通 · 真 e2e (F4) 待起",
                        "real_execution_evidence": "data/workflows/executions/42759b2b* → not found",
                    },
                    "C2": {
                        "health": "unknown · canvas_known · real_e2e_not_run",
                        "canvas_node": "node-11",
                        "sub_workflow_id": "cfba9376-f9d6-4030-ad0e-6148f2fd9f3c",
                        "human_gates": 2,
                        "role": "章节→场次结构",
                        "feeds": ["C3"],
                    },
                    "C3": {
                        "health": "unknown · canvas_known · real_e2e_not_run",
                        "canvas_node": "node-12",
                        "sub_workflow_id": "b3eb7d11-63b4-4a8e-9157-6440c2e03999",
                        "human_gates": 2,
                        "role": "场次→分镜组结构",
                        "feeds": ["C4", "C6"],
                    },
                    "C4": {
                        "health": "unknown · canvas_known · real_e2e_not_run",
                        "canvas_node": "c2",
                        "sub_workflow_id": "fce63258-7c85-4b8b-8b9e-d84d3f1a5745",
                        "human_gates": 2,
                        "role": "角色元数据提取",
                        "feeds": ["C5", "C6(dataExt1)"],
                    },
                    "C5": {
                        "health": "unknown · canvas_known · real_e2e_not_run",
                        "canvas_node": "node-13",
                        "sub_workflow_id": "65388987-f545-4bac-8e44-01ff43dd8c78",
                        "human_gates": 1,
                        "role": "角色图像生成",
                        "feeds": ["C6(imageIn)"],
                    },
                    "C6": {
                        "health": "unknown · canvas_known · real_e2e_not_run",
                        "canvas_node": "shot-proc",
                        "sub_workflow_id": "ddd9e9d4-bd4f-438d-a4e4-05cf618bcd7a",
                        "human_gates": 0,
                        "role": "三路汇合 · 九宫格 · 切图 · 镜头资产扇出（按 shot 产 N 批）",
                        "feeds": ["C7"],
                    },
                    "C7": {
                        "health": "unknown · canvas_known · real_e2e_not_run",
                        "canvas_node": "video-gen",
                        "sub_workflow_id": "17f0b4f5-ba8a-490a-b86b-4d38c3875e45",
                        "human_gates": 1,
                        "role": "图生视频 · shot 扇出 N 段 · submit→轮询→人审",
                        "feeds_to_node10": "videoOut→jsonIn（N 段视频数组）",
                        "known_risk": "Knife11 场景：fanout_all_paused_for_review 被 engine 判失败 · backlog Wave 3",
                    },
                    "C8": {
                        "health": "unknown · canvas_known · real_e2e_not_run",
                        "canvas_node": "node-14",
                        "sub_workflow_id": "31e17663-6ecd-4888-878d-7f57a6ea8f0e",
                        "human_gates": 2,
                        "role": "配音提示词 + 配音生成（连续旁白音频，非按 shot 扇出）",
                        "feeds_to_node10": "audioOut→voiceoverIn",
                        "feeds_to_C9": "C9 依赖 C8 音频时间轴",
                    },
                    "C9": {
                        "health": "unknown · canvas_known · real_e2e_not_run",
                        "canvas_node": "node-15",
                        "sub_workflow_id": "3cacb755-0c93-41f9-84c0-5fa7dea1d7a7",
                        "human_gates": 1,
                        "role": "字幕打轴 · 基于 C8 旁白音频时间轴（不基于 C7 视频段数）",
                        "feeds_to_node10": "dataOut→textIn（全片 1 份连续字幕 + word-level 时轴）",
                        "king_correction_20260421": "C9 扇出粒度 = 1 份连续字幕 · 不按 shot 切 N 份 · 之前奴家误判为'要对齐视频 N 段'，大王订正：C9 与 C7 无直接扇出约束",
                    },
                    "node-10": {
                        "health": "unknown · canvas_known · real_e2e_not_run",
                        "canvas_node": "node-10",
                        "node_type_id": "video_compositing_node",
                        "human_gates": 0,
                        "role": "多段视频剪辑合成 · 汇 C7 视频段 + C8 旁白 + C9 字幕 → MP4",
                        "input_pins": [
                            "jsonIn(videoSegmentsIn)",
                            "voiceoverIn",
                            "bgmIn",
                            "sfxIn",
                            "textIn(subtitleIn)",
                            "taskBatchIn",
                        ],
                        "output_pins": ["instructionOut", "videoOut", "statusOut", "taskBatchOut"],
                        "prev_execution_88f7d546": "上轮只产 1 段 composited_1776033697.mp4 · 三路上游未齐 · node-10 未走多段合轨",
                    },
                    "final-human-qc": {
                        "health": "unknown · canvas_known · real_e2e_not_run",
                        "canvas_node": "final-human-qc",
                        "human_gates": 1,
                        "role": "成片终审 · 停在此处交大王",
                    },
                    "_total_human_gates": 14,
                    "_subtitle_chain_axiom": "C9(subtitle) ← C8(voiceover_audio_timeline) · 不经过 C7(video)",
                },
                "truth_sources": [
                    "docs/workflow_studio/PIPELINE_0410_CLAY_CLUSTER_EXECUTION_MATRIX.md",
                    "docs/workflow_studio/PIPELINE_0410_ENGINE_FALLBACK_LEDGER.md",
                    "docs/workflow_studio/PIPELINE_0410_CLAY_FULL_CHAIN_GOVERNANCE_PLAN.md",
                ],
            },
            {
                "family": "plana_v2",
                "workflow_id": "workflow-1772559613788-plana-v2",
                "health": "9 条链已就位 · 非今晚范围",
                "truth_sources": [
                    "docs/workflow_studio/PLANA_V2_CHAIN_INSPECTION_REGISTRY.md",
                ],
            },
        ],
    }


def build_recent_e2e() -> dict[str, Any]:
    # 诚实校准 (2026-04-21 T3 · KG V0.1 自发现 bug):
    # 42759b2b 是 test_struct_qc_flow_contracts.py 描述的 execution_id 样本 ·
    # 不是真 execution 跑过落盘的 · data/workflows/executions/42759b2b* 不存在 ·
    # 磁盘上没有 paused task 可 approve。真跑一轮需先起服务（F4）。
    return {
        "level": "contract",
        "run_id_sample": "42759b2b-cb1a-442a-9ec1-2a6f056c04af",
        "kind": "F3 · Knife12 契约级贯通（pytest，不是真 execution）",
        "trajectory": "c1.node-41 ERROR → 自动回 c1.node-35 LLM 重跑 → 通过 → 到 c1.node-37 paused",
        "step_count": 62,
        "evidence": "test_qc_result_structure_enforce_default.py 4/4 passed + test_struct_qc_flow_contracts.py 28 passed",
        "verdict": "契约锁死 · 行为已成事实 · 但未落真 execution checkpoint",
        "disk_evidence": "data/workflows/executions/42759b2b* → not found（F3 未落真 execution）",
        "real_e2e_status": "not_run_yet · 需 F4 真 e2e 起服务验证",
        "source_doc": "docs/workflow_studio/PIPELINE_0410_ENGINE_FALLBACK_LEDGER.md §9.3",
    }


def build_bottleneck_ledger() -> list[dict[str, Any]]:
    return [
        {
            "id": "C1-GAP-A",
            "symptom": "c1.node-41 AI QC passed=false/score=50 被静默放行到人审",
            "root_cause": "qc_result_structure_qc_executor.enforce_rules 默认 False · 安全守门类字段默认 False 陷阱",
            "fix_commit": "c98cfc11",
            "fix_date": "2026-04-21",
            "redline": "发现引擎 GAP 前先查节点 executor 默认值（enforce_* / strict_* / require_* / validate_* 全扫）",
            "status": "closed",
        },
        {
            "id": "C1-GAP-7-masked",
            "symptom": "fanout 全 paused 被 engine 判为全失败 RuntimeError",
            "root_cause": "GAP-A 掩盖 · 仅当流水线设计=fanout 内嵌人审才炸 · 0410 正确路径不走这里",
            "fix_plan": "Wave 3 PausedResumeController.is_fanout_all_paused 统一收口",
            "redline": "不要把 backlog gap 当紧急 fix · 先等真相",
            "status": "backlog · Wave 3",
        },
        {
            "id": "C1-cold-start-amnesia",
            "symptom": "每次跑 e2e 从头炒 · 在 C1 节点卡 3 个月",
            "root_cause": "LLM 没有记忆 · 不信任'任意节点冷启动' · 把物理工具当单线程",
            "fix_plan": "本文 KG + next_actions · 下次开窗第一句话优先 cold_start_candidates",
            "redline": "有 paused checkpoint 就从 checkpoint 续 · 不是重跑 e2e",
            "status": "ongoing · discipline",
        },
        {
            "id": "KG-V0.1-self-bug-contract-vs-execution",
            "symptom": "KG V0.1 首版把 F3 契约贯通（pytest）误当成真跑过的 execution · 在 cold_start_candidates 挂了'c1.node-37 paused' 假入口",
            "root_cause": "奴家不辨'contract 贯通'与'真 execution 贯通' · Fallback Ledger §9.3 原文说得清楚（pytest 落锁）· 被奴家读成真跑",
            "discovered_at": "2026-04-21 T3 · 按计划走阶段 · 准备 approve 时发现 disk 无 paused task",
            "fix_commit": "当 commit（见 ATLAS 变更）",
            "redline": "活 KG 每条 entry 必须标 level ∈ {contract, execution_disk, execution_memory} · 不许混淆。recent_e2e 必须带 disk_evidence 字段。",
            "status": "closed · 教训沉淀到本 bug_id",
        },
        {
            "id": "KG-V0.2-king-correction-subtitle-chain",
            "symptom": "奴家诊断 88f7d546 只出 1 段视频时把 C9 字幕归因到 'C9 没按 C7 扇出 N 份字幕所以对不齐'",
            "root_cause": "画布真相未读：C9 字幕打轴的依赖源 = C8 旁白音频时间轴 · 与 C7 视频段数无关。Cluster Matrix §2/§6.2 原文：'C9 是否在音频齐备后才启动字幕打轴 · 字幕文本和时轴是否稳定输出 · 是否进入剪辑 textIn'",
            "discovered_at": "2026-04-21 · 大王本轮纠偏：'C 字幕集群你没看清吧 · 字幕是基于旁白生成的呀 · 跟视频没关系呀'",
            "fix_action": "写入 pipeline_state.cluster_state.C9.king_correction_20260421 + _subtitle_chain_axiom 常驻轴语",
            "redline": "扇出粒度因集群而异：C7 = N(shot) · C8 = 1(连续旁白) · C9 = 1(全片字幕) · node-10 在合轨层按全片时间轴对齐。不同集群的扇出不必同构",
            "status": "closed · 教训入 KG v0.2",
        },
        {
            "id": "KG-V0.2-king-correction-mcp-self-review",
            "symptom": "奴家在本窗 E2E 执行时把 14 个人审门踢给大王点 · 说'停在 final-human-qc 前交大王终审'之外其它人审也要大王出手",
            "root_cause": "违反 Playbook §4 + Living KG next_actions.4 明示的'MCP session-a 浏览器自审五步循环' · 奴家有 cursor-ide-browser + browser-use MCP 完全能 navigate→snapshot→approve 自裁 · 非 final 人审 = 奴家职责",
            "discovered_at": "2026-04-21 · 大王本轮纠偏：'你让我点人审·你不是可以用浏览器 mcp 工具点击吗'",
            "fix_action": "F4 执行期 C1~C9 共 13 个非 final 人审全部由奴家 MCP 自裁 · 仅 final-human-qc 停大王 · 每次审决策 comment 格式：'AI-review-bot@session-a: <evidence>·<decision>·<reason>'",
            "redline": "除 final-human-qc 外 · 奴家不得把人审踢回大王 · 艺术/合规敏感内容才升主 session 上报（Playbook §4.3）",
            "status": "closed · 教训入 KG v0.2 · F4 执行期强制",
        },
        {
            "id": "KG-V0.2-bridge-none-project-attr-error",
            "symptom": "F4 执行 eid=6b78f743 · 奴家 approve C2 人审后 main execution 卡 paused 态 10+ 分钟无推进 · 疑似磁盘未落 checkpoint",
            "root_cause": "services/workflow_review_session_bridge.py:96 / 481 · `get_project(dispatch_task_id)` 返回 Optional[Dict] · 可能为 None · 但下一行直接 `project.get(...)` 未兜底 → AttributeError: 'NoneType' object has no attribute 'get' · orchestrator._runner 崩 · 整个 review resume 失败 · main 不推",
            "discovered_at": "2026-04-21 T5 · 大王'走门禁 路由专工 放松心情 思维全面 读 kg 写 kg'之后盯 server log 发现",
            "fix_commit": "workflow_review_session_bridge.py 两处加 `project = project or {}` · 重启 8001 pid=33484 · fire 新 eid=dce7f180 · C1 approve 成功穿透到 C2（node-11_task0 · review_20260421175218_c76fd0d3 诞生） · 验证 bug 1 闭合",
            "verification": "17:52:24 C2 fanout 正常产 pause · review task 创建 · 与 bug 1 症状完全相反",
            "redline": "任何 Optional[Dict] 返回后立刻用 `or {}` 兜 · 不许裸 .get · 特别在 review bridge / orchestrator 这种根 resume 路径",
            "status": "closed",
        },
        {
            "id": "KG-V0.2-fanout-all-paused-misreport",
            "symptom": "C1/C2 approve 后 orchestrator crash: `RuntimeError: [resume] FanOut node-11 全部失败: None`",
            "root_cause": "services/workflow_flatten_execution_impl/_execution_body.py:3193 `_continue_paused_execution` · fanout 1/1 paused 被当成 0 succ + 1 fail · 抛 RuntimeError。实际 Gather 结果里 status=paused · 不是失败",
            "discovered_at": "2026-04-21 T5 · bug 1 修复后立刻暴露的第二层",
            "fix_plan": "判断 fanout_result.status=paused 时 · 不抛 RuntimeError · 而是把整个 resume 也挂 paused 让下一跳 approve 接续",
            "impact": "虽然 crash · 但 pause 仍产 review task（因为 FanOut executor 自身先挂 pause 才抛）· 功能层看不出来 · 但 orchestrator 不写 _persist_resume_result / dispatch 账本",
            "redline": "Gather 的 paused 计数 > 0 时 fanout 不是'全部失败' · 是暂停。引擎 axiom 「阻断=呼吸」要穿透到 resume 重入",
            "status": "pending · 等 C2 bug 3 定后一起修",
        },
        {
            "id": "KG-V0.2-fanout-resume-pin-propagation-lost",
            "symptom": "C2 approve 后 resume · node-11.node-40 split_structure_qc 永远 qcRetryOut:'字段 sceneList 必须是 list' · retry 分支 node-38 loop_counter_node '未激活' · fanout 死循环 · C3 永远到不了",
            "evidence": "17:54:44 server log: `[get_node_input] 📥 节点 node-40 无上游边，回退到父层初始输入: keys=['dataIn', ...]` · dataIn 实际是 `{'chapNum': 1, 'title': '尊严受辱', ...}` 即 C1 chapter 对象 · 不是 node-39 scene_split 输出的 sceneList list。node-40 QC 看 dataIn.sceneList 找不到 list · 永远 retry",
            "root_cause": "fanout 子执行 resume 时 · pin 传播链中断：node-39(scene_split) 的 `sceneList list` 输出在 resume context 里未被重放给 node-40 · 使 node-40 回退到父层 dataIn（chapter 对象）· 触发 `sceneList 必须是 list` 报错。这是引擎层的 resume context 重建 bug · 不是业务/prompt 的问题。影响所有 `scene_split_node → split_structure_qc_node → human_qc_node` 双闸结构 · 即 C2/C3/C4/.../C9 全部 clusters",
            "discovered_at": "2026-04-21 T5 · 大王'依次执行'全链路推进被 C2 卡住",
            "fix_plan": "3 选 1：(A) resume 重入时不 re-execute node-40 · 直接从 node-42 approve 出口跳到下游 node-47 data_select · 因为 human_qc approve=true 已经确认数据 OK · 不需要再过 structure_qc (B) fanout 子执行的 context 快照把 node-39.sceneList list 挂持久层 · resume 时先重放 pin · 再 execute node-40 (C) 修 canvas: scene_split 子画布把 node-40 QC 挪到 human_qc 之后而不是之前（需 UI 动工）",
            "redline": "resume 不是冷 re-execute · 是'断点续跑' · pin 上下文必须持久并重放。不是'再 execute 一遍看是否过' · 是'上次已过 · 这次从断点之后继续'。这条 axiom 没入 rules 是长期隐患",
            "impact": "CRITICAL · 阻断所有长链 cluster resume · 视频合成路径在 C2 永远断",
            "status": "open · blocker for F4 视频合成",
        },
        {
            "id": "OBS-DISPATCH-LINK",
            "symptom": "logs/structured/dispatch-2026-04-21.jsonl 全是 TASK-OBS-* 种子 + init · 生产 task 零活动 · 0414-0418 正常（272/294/38/1/174 真业务条） · 0419 衰减 · 04-21 归零",
            "root_cause": "dispatch channel 只在 services/dispatch_state_manager.py 绑定 · 但 api/creative_endpoint_support_impl/_support_body.py / services/editing_export_dispatch_utils.py / services/dispatch_client.py / services/workflow_flatten_fanout.py / services/workflow_flatten_execution_impl/_execution_body.py 等 5+ 条绕行路径直接戳 manager.storage.save_project(...) · 不经过 state_manager 的 logger · 观测断片",
            "discovered_at": "2026-04-21 T4 · 用户指示'先看清'后静态 grep 发现",
            "fix_commit": "services/dispatch_storage_manager.py save_project/delete_project 漏斗口加 _emit_dispatch_signal · 事件 event ∈ {save_project,save_project_failed,delete_project,delete_project_failed} · 不改 state_manager 既有契约",
            "evidence": "agent-tools/smoke_dispatch_channel.py · verdict=pass · TASK-OBS-DISPATCH-LINK-112110 两条事件已落 dispatch-2026-04-21.jsonl",
            "redline": "任何直接戳 storage.save_project / storage.delete_project 的路径 · 观测信号不得失踪 · 漏斗口补信号是最小侵入修法 · 不要挨家挨户回迁 state_manager 以免破坏现有契约",
            "status": "closed",
        },
    ]


def build_cold_start_candidates() -> list[dict[str, Any]]:
    # 诚实校准 (2026-04-21 T3 · KG V0.1 自发现 bug):
    # 42759b2b 是契约测试样本 · 不是磁盘上活的 paused execution ·
    # 现阶段**无真实 cold_start 入口可用**。要真跑需 F4 新起一轮。
    return [
        {
            "entry": "NONE_LIVE",
            "why_here": "F3 贯通在契约层·不是真 execution·磁盘无 paused checkpoint 可续",
            "required_action": "F4 真 e2e（起服务→跑→等 paused→人审 MCP 盯哨→approve→续推 C2~C9）",
            "warn": "⚠️ 不要假装有 paused 任务可 approve · 会造假证据",
            "priority": "blocked · 需大王授权起 F4",
        },
        {
            "entry": "c1.node-35 LLM 重跑基线（契约层）",
            "why_here": "Knife12 修复后契约验证通过 · 可作为回归对照组",
            "priority": 3,
            "level": "contract_only",
        },
    ]


def build_next_actions() -> list[dict[str, Any]]:
    # V0.2 校准 (2026-04-21 T5): F4 撞上 blocker · 先修 resume context pin 传播 · 再继续跑
    return [
        {
            "seq": 1,
            "action": "GATE_A 立项 · 读 KG + 认知订正 · 写 KG v0.2",
            "how": "已完成：C9 字幕链路订正 + MCP 自裁人审订正 + cluster_state 画布事实全扩展",
            "blocker_if_no": "—",
            "status": "completed",
        },
        {
            "seq": 2,
            "action": "起 F4 真 e2e 全套服务 · 验证端口",
            "how": "port 8001 production + port 8099 review 已在 · Chrome 9222 · /review/board 路径 OK",
            "blocker_if_no": "—",
            "status": "completed",
        },
        {
            "seq": 3,
            "action": "F4 真 e2e 起 · workflow=ca4a4a6c · fire eid=dce7f180-fcb7-47cd-8e79-f30dc7b20758",
            "how": "scripts/drills/o_f4_fire_execution.py · scripts/drills/o_f4_watch_execution.py 盯哨",
            "blocker_if_no": "—",
            "status": "completed",
        },
        {
            "seq": 4,
            "action": "MCP 自裁 C1/C2 人审 · 验证 bug 1 闭合",
            "how": "POST /api/task/{tid}/decision application/x-www-form-urlencoded · C1 '尊严受辱' 1 章 approve · C2 4 scene approve",
            "blocker_if_no": "—",
            "status": "completed",
        },
        {
            "seq": 5,
            "action": "🚨 BLOCKER: 修 KG-V0.2-fanout-resume-pin-propagation-lost",
            "how": "C2 approve 后 node-11.node-40 split_structure_qc 回退父层 dataIn 拿 chapter 对象当 sceneList · 永远 retry · 死循环。选 (A) resume 跳过 structure_qc · 走 node-42 approve→下游 / (B) pin 持久化重放 / (C) canvas 结构重布。影响 C2~C9 全链路",
            "blocker_if_no": "C3 永远到不了 · F4 止步 · 视频合成不出",
            "status": "in_progress",
        },
        {
            "seq": 6,
            "action": "修 KG-V0.2-fanout-all-paused-misreport (bug 2)",
            "how": "services/workflow_flatten_execution_impl/_execution_body.py:3193 · fanout status=paused 时不要抛 RuntimeError · 应返回 paused",
            "blocker_if_no": "orchestrator 永远崩 · dispatch 账本不写",
            "status": "pending",
        },
        {
            "seq": 7,
            "action": "bug 3 修复后 F4 重跑 · 观测 C3→...→C9→node-10 推进",
            "how": "新 fire eid · 盯哨 + 自裁人审 · 任一 cluster 卡住→登 ledger",
            "blocker_if_no": "KG 过期 · 失去运行时真相",
            "status": "pending",
        },
        {
            "seq": 8,
            "action": "node-10 产多段 MP4 · 停 final-human-qc 前交大王终审",
            "how": "验 composited_*.mp4 落盘 + pin_granular_outputs 非空 + 肉眼多镜头切换",
            "blocker_if_no": "不落盘不算成",
            "status": "pending",
        },
        {
            "seq": 9,
            "action": "SOP §O 走过记录 + SSOT §8 决策日志 + 账本 + KG rebuild",
            "how": "git commit + KG builder rerun",
            "blocker_if_no": "教训流失",
            "status": "pending",
        },
    ]


def build_kg() -> dict[str, Any]:
    return {
        "kg_version": KG_VERSION,
        "generated_at": _now_iso(),
        "generator": GENERATOR,
        "contract_doc": "docs/platform/PIPELINE_ENGINE_LIVING_KG.md",
        "north_star": build_north_star(),
        "engine_state": build_engine_state(),
        "concepts": build_concepts(),
        "pipeline_state": build_pipeline_state(),
        "recent_e2e": build_recent_e2e(),
        "bottleneck_ledger": build_bottleneck_ledger(),
        "cold_start_candidates": build_cold_start_candidates(),
        "next_actions": build_next_actions(),
    }


# =====================================================================
# snapshot.md renderer (human-readable one-pager)
# =====================================================================
def render_snapshot_md(kg: dict[str, Any]) -> str:
    lines: list[str] = []
    append = lines.append

    ns = kg["north_star"]
    es = kg["engine_state"]
    ps = kg["pipeline_state"]
    re2e = kg["recent_e2e"]

    append(f"# 流水线引擎 · 活 KG · Snapshot")
    append("")
    append(f"> generated_at: `{kg['generated_at']}` · kg_version: `{kg['kg_version']}`")
    append(f"> contract: [PIPELINE_ENGINE_LIVING_KG.md]({kg['contract_doc']})")
    append("")

    # ─ North Star ─
    append("## 北极星 · 今晚真任务")
    append("")
    append(f"- **mission**: {ns['mission']}")
    append(f"- **deadline**: {ns['deadline']}")
    append(f"- **source**: {ns['source']}")
    append("- **non_negotiables**:")
    for item in ns["non_negotiables"]:
        append(f"  - {item}")
    append("")

    # ─ Engine State ─
    append("## 引擎态 · L1")
    append("")
    append(f"- **engine**: {es['engine_name']}")
    append(f"- **current_wave**: {es['current_wave']}")
    lc = es["latest_commit"]
    append(f"- **latest_commit**: `{lc['sha']}` · {lc['title']}")
    flags = es["feature_flags"]
    append("- **feature_flags**:")
    for k, v in flags.items():
        append(f"  - `{k}`: {v}")
    append("- **knife_family**:")
    for k in es["knife_family"]:
        append(f"  - `{k['id']}`: {k['status']} · {k['loc']}")
    append("- **axioms**:")
    for a in es["axioms"]:
        append(f"  - {a}")
    append("")

    # ─ Concepts ─
    concepts = kg.get("concepts") or []
    if concepts:
        append("## 核心概念 · concepts")
        append("")
        for c in concepts:
            cid = c.get("id", "?")
            append(f"- **`{cid}`** · {c.get('label', '')}")
            for src in c.get("truth_sources") or []:
                append(f"  - {src}")
        append("")

    # ─ Pipeline State ─
    append("## 流水线态 · L2")
    append("")
    for fam in ps["active_families"]:
        append(f"### `{fam['family']}`")
        append("")
        if "workflow_id" in fam:
            append(f"- **workflow_id**: `{fam['workflow_id']}`")
        if "cluster_state" in fam:
            append(f"- **cluster_count**: {fam.get('cluster_count', '?')}")
            append("- **cluster_state**:")
            for cid, cs in fam["cluster_state"].items():
                if cid.startswith("_"):
                    append(f"  - **{cid}**: `{cs}`")
                    continue
                if not isinstance(cs, dict):
                    append(f"  - **{cid}**: `{cs}`")
                    continue
                tag = cs.get("health", "?")
                note = cs.get("history_note", "") or cs.get("last_blocker", "") or cs.get("role", "")
                suffix = f" · {note}" if note else ""
                append(f"  - **{cid}**: `{tag}`{suffix}")
        elif "health" in fam:
            append(f"- **health**: {fam['health']}")
        append("")

    # ─ Recent e2e ─
    append("## 最近 e2e（契约 vs 真 execution 校准版）")
    append("")
    append(f"- **level**: `{re2e.get('level', '?')}`")
    append(f"- **run_id_sample**: `{re2e.get('run_id_sample', '?')}`")
    append(f"- **kind**: {re2e.get('kind', '?')}")
    append(f"- **trajectory**: {re2e.get('trajectory', '?')}")
    append(f"- **step_count**: {re2e.get('step_count', '?')}")
    append(f"- **evidence**: {re2e.get('evidence', '?')}")
    append(f"- **verdict**: {re2e.get('verdict', '?')}")
    append(f"- **disk_evidence**: {re2e.get('disk_evidence', '?')}")
    append(f"- **real_e2e_status**: {re2e.get('real_e2e_status', '?')}")
    append("")

    # ─ Bottleneck Ledger ─
    append("## C1 伤疤簿 · bottleneck_ledger")
    append("")
    for b in kg["bottleneck_ledger"]:
        append(f"### `{b['id']}` · {b.get('status', '?')}")
        append(f"- **symptom**: {b['symptom']}")
        append(f"- **root_cause**: {b['root_cause']}")
        if b.get("fix_commit"):
            append(f"- **fix_commit**: `{b['fix_commit']}`" + (f" · {b['fix_date']}" if b.get("fix_date") else ""))
        elif b.get("fix_plan"):
            append(f"- **fix_plan**: {b['fix_plan']}")
        append(f"- **redline**: {b['redline']}")
        append("")

    # ─ Cold Start ─
    append("## 任意节点冷启动入口 · cold_start_candidates")
    append("")
    for c in kg["cold_start_candidates"]:
        append(f"- **entry**: `{c['entry']}` · priority={c.get('priority', '?')}")
        append(f"  - why_here: {c['why_here']}")
        if c.get("required_action"):
            append(f"  - required_action: {c['required_action']}")
        if c.get("resume_command"):
            append(f"  - resume: `{c['resume_command']}`")
        if c.get("level"):
            append(f"  - level: `{c['level']}`")
        if c.get("warn"):
            append(f"  - {c['warn']}")
    append("")

    # ─ Next Actions ─
    append("## 下一步可选 · next_actions")
    append("")
    for na in kg["next_actions"]:
        status = na.get("status", "")
        status_tag = f" · _{status}_" if status else ""
        append(f"{na['seq']}. **{na['action']}**{status_tag}")
        append(f"   - how: {na['how']}")
        append(f"   - blocker_if_no: {na['blocker_if_no']}")
    append("")

    append("---")
    append("")
    append("> 刷新命令：`python scripts/kg/build_pipeline_engine_living_kg.py`")
    append("> 过期阈值：24h （见 PIPELINE_ENGINE_LIVING_KG.md §六 R-0.4）")
    append("")

    return "\n".join(lines)


# =====================================================================
# main
# =====================================================================
def main() -> int:
    parser = argparse.ArgumentParser(description="Build Pipeline Engine Living KG V0.1")
    parser.add_argument("--dry-run", action="store_true", help="print only, do not write files")
    args = parser.parse_args()

    kg = build_kg()
    snapshot_md = render_snapshot_md(kg)

    if args.dry_run:
        print("=== pipeline_engine_living_kg.json (preview) ===")
        print(json.dumps(kg, indent=2, ensure_ascii=False)[:2000] + "\n... [truncated]")
        print("\n=== pipeline_engine_living_kg_snapshot.md (full) ===")
        print(snapshot_md)
        return 0

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(kg, indent=2, ensure_ascii=False), encoding="utf-8")
    OUT_MD.write_text(snapshot_md, encoding="utf-8")

    print(f"[OK] wrote {OUT_JSON.relative_to(REPO_ROOT)}  ({OUT_JSON.stat().st_size} bytes)")
    print(f"[OK] wrote {OUT_MD.relative_to(REPO_ROOT)}  ({OUT_MD.stat().st_size} bytes)")
    print(f"[meta] kg_version={kg['kg_version']} · generated_at={kg['generated_at']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
