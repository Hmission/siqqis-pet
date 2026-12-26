"""治理健康检查主流程：run_check(quick/full) 预算编排与检查调度，governance_health_check 拆分片段。
"""

def run_check(mode: str = "full") -> Dict[str, Any]:
    """
    执行治理检查。

    Args:
        mode: "quick" 或 "full"

    Returns:
        结构化报告。
    """
    if mode not in {"quick", "full"}:
        raise ValueError(f"unsupported governance health mode: {mode}")
    policy = load_policy()
    start = time.time()
    budgets = _governance_health_budgets(policy)

    results = []

    per_check_seconds = _per_check_budget_seconds(mode, budgets)
    quick_audit = [
        {
            "check": name,
            "classification": meta.get("heavy", "unknown"),
            # ADR-0402 U3：quick_safe 以声明为准（形态门），不再一律 true
            "quick_safe": bool(meta.get("quick_safe", True)) and not (name == "agent_sovereignty" and mode == "full"),
        }
        for name, _fn, meta in _quick_check_specs(mode)
    ]
    quick_audit.append(
        {
            "check": "daemon_code_freshness",
            "classification": "ttl_cached_probe",
            "quick_safe": True,
        }
    )

    original_subprocess_run = subprocess.run
    if mode == "quick" and _block_subprocess_run_in_quick(policy):

        def _blocked_quick_subprocess_run(*_args, **_kwargs):
            raise RuntimeError("subprocess.run is forbidden in governance quick mode")

        subprocess.run = _blocked_quick_subprocess_run  # type: ignore[assignment]
    try:
        # quick 模式：只跑最快的检查；full 复用同一基础面，但 agent_sovereignty 走完整检查。
        for check_name, check_fn, _meta in _quick_check_specs(mode):
            results.append(
                _run_check_with_budget(
                    name=check_name,
                    fn=check_fn,
                    policy=policy,
                    budget_seconds=per_check_seconds,
                )
            )
        # 第十班 §15.1：daemon 字节码新鲜度 —— 30s TTL 缓存下 quick 开销 < 0.1s
        # （首次 cache-miss ~1.4s；但一分钟内连续调用只实测一次）
        results.append(
            _run_check_with_budget(
                name="daemon_code_freshness",
                fn=lambda _policy: _daemon_code_freshness_result(),
                policy=policy,
                budget_seconds=per_check_seconds,
            )
        )
    finally:
        subprocess.run = original_subprocess_run  # type: ignore[assignment]

    if mode == "full":
        # full 模式额外检查
        results.append(check_index_staleness(policy))
        results.append(check_import_graph(policy))  # P5 断链哨兵（新增断链即败）
        # B6: 专工提示词装配一致性 + 钩子接线漂移（两者同属「器官接了神经没」）
        results.append(check_prompt_assembly_b6(policy))
        results.append(check_ssot_freshness(policy))
        results.append(check_doc_registration(policy))
        # U6: 治理仪表盘新增指标
        results.append(check_dformat_coverage(policy))
        results.append(check_console_log_hygiene(policy))
        # GOV-711: manifest 与 711 能力覆盖
        results.append(check_manifest_711(policy))
        # SIQQIS_CORE-711-1: 711 成熟度量化评分（可选）
        results.append(check_711_maturity_score(policy))
        # SIQQIS_CORE-711-2: 解耦度量（契约/反向依赖/行数合规/门面/MCP）
        results.append(check_decoupling_metrics(policy))
        # SIQQIS_CORE-MANIFEST-3: pitfall 知识库覆盖率（可选）
        results.append(check_pitfall_coverage(policy))
        # ADR-0408 B1：module_knowledge_clarity 退役出健康面——指标输入（module_registry
        # chain_ids）全空，永远 UNEVALUATED；module_knowledge_sop.py 保留为按需工具。
        # Wave 43.5: 反馈系统 + 规则版本 + 规则冲突
        results.append(check_feedback_system(policy))
        results.append(check_rule_versions(policy))
        results.append(check_rule_conflicts(policy))
        # 2026-09-07 母/业务仓分域：pin_registry / node_doc_coverage 原属
        # 「Phase 6 引脚 SSOT」与「R5 节点文档覆盖率」两个巡检项，实际监测对象是
        # 业务仓 OneTake VACE 的 agents/agent_registry 原子节点（分镜/角色/配音/合成等
        # 135+ 生产节点），非 SIQQIS_CORE 母仓系统智能体。内核反向 import 这些业务注册器既污染
        # daemon 启动日志（大量 `Registered agent node: xxx`），又把业务面新鲜度混进母仓
        # 治理分。删除本项监测；业务面如需 SSOT 由 OneTake 仓自治。函数体已同步删除。
        # Wave D: 9D Memory Bus 健康检查
        results.append(check_memory_bus_health())
        # Wave 66: 统一评估面补齐
        results.append(check_thinking_audit(policy))
        results.append(check_runtime_contract(policy))
        results.append(check_evaluation_surface_matrix(policy))
        results.append(check_task_handle_contract(policy))
        results.append(check_main_bridge_index_sampling(policy))
        # Heart-beat blind spot fix: 九链 + 跨链桥分数巡检
        results.append(check_monitoring_blind_spots(policy))
        results.append(check_nine_chain_scores(policy))
        results.append(check_cross_chain_bridge_health(policy))
        # 2026-04-19 销账副产物：本地 vs env 两份 system_state.json 分裂预警（EXP-GOV-010 同族）
        results.append(check_state_file_split(policy))
        # 破无明：full 读取缓存摘要；重扫三层引擎属于慢任务，不放在健康巡检主路径。
        results.append(check_unknown_unknowns_cached(policy))
        # 第十班 §15.1：daemon_code_freshness 已移到 quick 模式（上方），这里不再重复
        # 第十一班 §16.1：writer_id 覆盖率探针（固化 L14-01 元教训为代码级治理）
        try:
            from scripts.governance.writer_id_coverage_probe import writer_id_coverage

            results.append(writer_id_coverage())
        except Exception as _exc:  # noqa: BLE001 - 治理探针自身出错不能阻塞主检查
            results.append(
                {
                    "check": "writer_id_coverage",
                    "status": "error",
                    "message": f"probe failed: {_exc!r}"[:200],
                }
            )
        # 第十二班 §17.1：AST legacy pattern 守卫（固化 L15-04 元教训；当前全项目 0 命中）
        try:
            from scripts.governance.ast_legacy_pattern_probe import ast_legacy_scan

            results.append(ast_legacy_scan())
        except Exception as _exc:  # noqa: BLE001
            results.append(
                {
                    "check": "ast_legacy_patterns",
                    "status": "error",
                    "message": f"probe failed: {_exc!r}"[:200],
                }
            )
        # W12（2026-11-24）：指南针注册表完整性——离线静态，校验**真表**
        results.append(check_compass_registry(policy))
        # W12：线上路由 ⊆ 能力清单（需在线；不可达如实 skip）
        results.append(check_routes_subset(policy))
        # W12：声明类闸归位断言（归位不可回退）
        results.append(check_declaration_gate_placement(policy))
        # W9: cross_validator 文档路径/API端点漂移检测（读缓存报告）
        results.append(check_cross_validator(policy))

    # ADR-0406 R1：skip 必须自报病因（未声明 = 仪器缺陷 → warn），并把
    # missing / unmeasured 从"跳过"里分出来，进缺口清单（不判红、但绝不静默）。
    results, skip_triage = normalize_skip_triage(results)

    duration = round(time.time() - start, 2)
    score = compute_governance_score(results)
    total_budget_seconds = (
        float(budgets["quick_total_seconds"]) if mode == "quick" else float(budgets["full_total_seconds"])
    )

    report = {
        "mode": mode,
        "timestamp": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "duration_seconds": duration,
        "budget_seconds": total_budget_seconds,
        "budget_exceeded": duration > total_budget_seconds,
        "budget_policy": budgets,
        "quick_audit": quick_audit,
        "governance_score": score,
        "total_checks": len(results),
        "passed": sum(1 for r in results if r.get("status") == "pass"),
        "failed": sum(1 for r in results if r.get("status") == "fail"),
        "errors": sum(1 for r in results if r.get("status") == "error"),
        "skip_breakdown": skip_triage["skip_breakdown"],
        "capability_gaps": skip_triage["capability_gaps"],
        "measurement_gaps": skip_triage["measurement_gaps"],
        "checks": results,
    }

    # 仓身份与观测作用域（ADR-0377 W3）：仓身份由 utils/repo_identity 从连仓唯一真源派生
    # （不硬编、也不往链日志里再存一份“路径→仓”映射）；作用域只认 policy 声明，
    # 未声明一律 unclassified——缺信息就让它露出来，拿默认值糊平等于造一个看不见的假兜底。
    from utils.repo_identity import self_repo_id

    _scope_decl = (policy or {}).get("check_scope") or {}
    _mother_only = {k: v for k, v in (_scope_decl.get("mother_only") or {}).items() if not k.startswith("_")}
    _cross_repo = {k: v for k, v in (_scope_decl.get("cross_repo") or {}).items() if not k.startswith("_")}
    for _r in results:
        _n = str(_r.get("check") or "")
        _r["scope"] = "mother_only" if _n in _mother_only else (
            "cross_repo" if _n in _cross_repo else "unclassified")
    _actual = {str(_r.get("check") or "") for _r in results}
    report["repo_id"] = self_repo_id()
    report["scope_coverage"] = {
        "declared": len(_actual) - sum(1 for _r in results if _r.get("scope") == "unclassified"),
        "unclassified": sum(1 for _r in results if _r.get("scope") == "unclassified"),
        # 声明表里的名字必须是真检查项；拼错/陈旧名字在此自报（调研阶段就曾把
        # cross_chain_bridge 错记成 cross_chain_bridge_health，假锚点比没锚点更坑）
        "declared_but_not_run": sorted(({*_mother_only, *_cross_repo} - _actual) - {""}),
    }

    report["yellow_lights"] = classify_yellow_lights(results)

    # 思考框架星图接线：治理健康红灯自动推荐 gate_diagnosis 节点
    # 锚: docs/sop/THINKING_FRAMEWORK_PROGRAMMATIC_WIRING_SOP.md §B
    if report["failed"] > 0 or report["errors"] > 0:
        report["recommended_framework_node"] = "gate_diagnosis"
        report["framework_hint"] = (
            "红灯先读门禁定义 · 问它担心什么 · " "python scripts/thinking/think_tool.py show gate_diagnosis"
        )
        fail_context = " ".join(
            str(item.get("detail", "")) for item in results if item.get("status") in {"fail", "error"}
        )
        report["recommended_framework_nodes"] = (
            suggest_for_context(fail_context, top_n=2) if fail_context.strip() else []
        )
        report["framework_advisory"] = {
            "mode": "advisory",
            "hardening_ready": False,
            "note": "仅建议不阻断；误报稳定后再升级硬门",
        }

    # 保存最新结果（PG 通过 bridge，JSON 缓存直写供 king_console 读取）
    # 2026-09-06 评分体检（ADR-0376）：治理面（governance_checks 表 + 热根 JSON 缓存）
    # 也只接受 full：旧行为 quick 经 storage 作为第二写方再写一次 latest_check.json，
    # 使局部改文件名仍无法消除双源（受控实验证：仅改文件名时 quick 仍覆写）。
    if mode == "full":
        storage.save_governance_check(report)
    # 2026-09-06 评分体检（ADR-0376）：单一真源——`latest_check.json` 只允许
    # full 全检写（治理分/黄灯统计都是全检口径的产物）。旧行为 quick/full 轮流覆写
    # 同一文件同一字段 → gate 读到最后写的那次（quick=66）而收件箱写的是 full=71，
    # 且 task_planner 「治理分 <80 阻高风险任务」与 drift-lock 会被模式抖动误触。
    # quick 现在只写独立产物 `latest_quick_check.json`（快检自窥，不污染大盘）。
    _cache_name = "latest_check.json" if mode == "full" else "latest_quick_check.json"
    _cache = DATA_ROOT / "governance" / _cache_name
    _cache.parent.mkdir(parents=True, exist_ok=True)
    _payload = json.dumps(report, ensure_ascii=False, indent=2, default=str)

    # [C1 concurrent-writer + C9/C9b race-overwrite 治理 · 第七班]
    # 互斥锁保护 "write + readback-verify" 原子周期：别的 writer 不能在我读回前覆写。
    # 三种结局：
    #   (a) 拿到锁 → write + verify → verified=true（健康）
    #   (b) 拿到锁 → write + verify → verified=false（仍有极端竞争，或磁盘问题）
    #   (c) 锁超时 → 不阻塞主流程 + 记 C9c_lock_timeout 告警 + 降级（放弃本次写）
    # 见 PSEUDO_STABILITY_GOVERNANCE_SSOT §3.2 C9/C9b，SESSION_TECH_DEBT_LEDGER §10~§12
    # 第十班 §15.2：底层 "O_BINARY + fsync" 写入抽到 utils/atomic_json_write，
    # 但 **mutex 由 caller 外包**（readback verify 必须和 write 在同一把锁内，否则
    # 会出现 "A 写→A 释锁→B 抢锁写→A readback 读到 B 的字节" 真 race）。
    # L14-03 反向教训：公共模块把 mutex 与 write 绑死，会破坏 "write+verify 同一原子周期" 语义。
    import hashlib
    import os
    from utils.atomic_json_write import atomic_write_bytes
    from utils.file_mutex import file_mutex, FileMutexTimeout

    _expected_sha = hashlib.sha1(_payload.encode("utf-8")).hexdigest()
    _now_iso = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    # 锁路径必须落**本地磁盘**（非 NAS/SMB）——Windows `msvcrt.locking()` 对网络盘
    # 语义不保证（SMB redirector 可能忽略或绕过 byte-range lock），只有本地磁盘
    # 才能对 same-host 多 python 进程强互斥。见 utils/file_mutex.py 的平台注记。
    # 多进程按 target 路径 sha 哈希成锁名，保证同一 target 只有唯一锁。
    # 2026-09-06 评分体检（ADR-0376）修 off-by-one：本文件从 scripts/governance/
    # 拆入 _health_parts/ 后深度 +1，三个产物（锁/写方 trace/幻影告警）始终落在
    # `scripts/data/.locks` 与 `scripts/logs/governance/`，仓根真路径下永远找不到
    # （＝「孤证文件」事故族的又一例：产物存因路错而「查无此人」）。
    _project_root = Path(__file__).resolve().parents[3]
    _lock_dir = _project_root / "data" / ".locks"
    _lock_dir.mkdir(parents=True, exist_ok=True)
    _lock_tag = hashlib.sha1(str(_cache).encode("utf-8")).hexdigest()[:12]
    _lock_path = _lock_dir / f"latest_check_{_lock_tag}.lock"
    # 同上 off-by-one 收口：写方 trace 与幻影告警必须落**仓根** logs/governance/，
    # 否则取证时会在真路径下「查无此人」，把本来存在的证据链读成孤证。
    _writer_trace = _project_root / "logs" / "governance" / "latest_check_writers.jsonl"
    _phantom_alert = _project_root / "logs" / "governance" / "phantom_write_alerts.jsonl"
    _writer_trace.parent.mkdir(parents=True, exist_ok=True)
    _phantom_alert.parent.mkdir(parents=True, exist_ok=True)

    # 第八班 §13.3：加 process_create_time 防 Windows pid 复用（psutil 可选；缺失时
    # 字段为 null 不阻断主流程，保持向后兼容）
    try:
        import psutil as _psutil

        _proc_ct = _psutil.Process(os.getpid()).create_time()
    except Exception:
        _proc_ct = None

    _trace = {
        "at": _now_iso,
        "writer_id": os.getenv("SIQQIS_WRITER_ID", "manual_unknown_entry"),
        "pid": os.getpid(),
        "process_create_time": _proc_ct,
        "mode": mode,
        "score": score,
        "sha1": _expected_sha,
        "path": str(_cache),
        # 仓身份：写方属于哪个仓（派生自注册表，ADR-0377 W3）。多仓纳管后，“谁写的”
        # 不再能默认等于“母仓”；派生不出来就写 null，不给一个看着合理的默认身份。
        "repo_id": report.get("repo_id"),
    }

    # 第十班 §15.2：底层 "O_BINARY + fsync" 抽到 atomic_write_bytes（无锁写入），
    # mutex 由 caller 显式外包以保证 write + readback verify 在**同一把锁内**原子化。
    # 语义 1:1 恢复 v1.6 行为：
    #   - 锁超时 → C9c_lock_timeout（不写 latest_check）
    #   - 拿到锁 → 无锁写 → 锁内 readback → verified 状态入 trace
    #   - sha 不等 → C9b_race_overwrite（拿着锁还不等 = 磁盘/FS 异常，不是并发 race）
    try:
        with file_mutex(_lock_path, timeout=5.0):
            _write_meta = atomic_write_bytes(
                _cache,
                _payload.encode("utf-8"),
                mutex_lock_path=None,  # caller 已持锁，不再重入
                strategy="inplace_binary",
                fsync=True,
            )
            try:
                _actual_sha = hashlib.sha1(_cache.read_bytes()).hexdigest()
                _verified = _actual_sha == _expected_sha
                _trace["verified"] = _verified
                _trace["readback_sha1"] = _actual_sha
            except Exception as _rb_exc:
                _trace["verified"] = False
                _trace["readback_sha1"] = None
                _trace["verify_error"] = str(_rb_exc)[:120]
            _trace["lock"] = "held"
            _trace["write_sha1_declared"] = _write_meta.get("sha1")
    except FileMutexTimeout as _lte:
        _trace["verified"] = None
        _trace["readback_sha1"] = None
        _trace["lock"] = "timeout"
        _trace["lock_timeout_s"] = 5.0
        try:
            with _phantom_alert.open("a", encoding="utf-8") as _pfp:
                _pfp.write(
                    json.dumps(
                        {
                            **_trace,
                            "category": "C9c_lock_timeout",
                            "severity": "warn",
                            "gap": "file_mutex acquire timeout 5s — peer writer held lock; this run's latest_check.json write SKIPPED (degraded)",
                            "detail": str(_lte)[:180],
                        },
                        ensure_ascii=False,
                    )
                    + "\n"
                )
        except OSError:
            pass

        try:
            import os as _os_lt_audit

            _lt_audit_dir = BASE_DIR / "logs" / "structured"
            _lt_audit_dir.mkdir(parents=True, exist_ok=True)
            _lt_day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
            _lt_audit_path = _lt_audit_dir / f"lock_timeout-{_lt_day}.jsonl"
            _lt_event = {
                "ts": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
                "event": "lock_timeout",
                "category": "C9c_lock_timeout",
                "probe": "governance_health_check.writer_trace",
                "writer_id": _trace.get("writer_id"),
                "pid": _trace.get("pid"),
                "process_create_time": _trace.get("process_create_time"),
                "mode": _trace.get("mode"),
                "score": _trace.get("score"),
                "lock_path": str(_lock_path),
                "target_path": str(_cache),
                "timeout_s": 5.0,
                "detail": str(_lte)[:180],
            }
            _lt_bin = getattr(_os_lt_audit, "O_BINARY", 0)
            _lt_fh = _os_lt_audit.open(
                str(_lt_audit_path),
                _os_lt_audit.O_WRONLY | _os_lt_audit.O_CREAT | _os_lt_audit.O_APPEND | _lt_bin,
                0o644,
            )
            try:
                _os_lt_audit.write(
                    _lt_fh,
                    (json.dumps(_lt_event, ensure_ascii=False) + "\n").encode("utf-8"),
                )
            finally:
                _os_lt_audit.close(_lt_fh)
        except Exception:
            pass

    # 追踪日志（所有分支都写，含 lock 状态字段供下游区分）
    try:
        with _writer_trace.open("a", encoding="utf-8") as _fp:
            _fp.write(json.dumps(_trace, ensure_ascii=False) + "\n")
    except OSError:
        pass

    # C9b 活体警报：拿到锁但 readback 仍不一致（锁守护失效 / 磁盘异常 / FS race 残余）
    # v1.3 名: C9b_race_overwrite（与 PSEUDO_STABILITY_GOVERNANCE_SSOT §3.2 对齐）
    if _trace.get("lock") == "held" and _trace.get("verified") is False:
        try:
            with _phantom_alert.open("a", encoding="utf-8") as _pfp:
                _pfp.write(
                    json.dumps(
                        {
                            **_trace,
                            "category": "C9b_race_overwrite",
                            "severity": "warn",
                            "gap": "declared-sha != readback-sha despite file_mutex — possible FS race / write truncation / disk issue",
                        },
                        ensure_ascii=False,
                    )
                    + "\n"
                )
        except OSError:
            pass

    try:
        from scripts.governance.anomaly_pattern_sink import append_anomalies_from_governance_report

        append_anomalies_from_governance_report(report)
    except Exception:
        pass

    # 治理自愈：对可自动修复项执行修复（log_health / uncommitted_changes / 停滞追踪文件）
    try:
        from scripts.governance.governance_auto_remediate import remediate

        remediate()
    except Exception:
        pass

    # 双写 PostgreSQL (gov.governance_scores) + TTL 清理
    try:
        from utils.env_bootstrap import bootstrap as _bs

        _bs()
        from database.storage_bridge import _get_conn, _is_db

        if _is_db():
            files_scanned = next((c.get("scanned", 0) for c in results if c.get("check") == "file_lines"), 0)
            _c = _get_conn()
            try:
                _c.execute(
                    "INSERT INTO gov.governance_scores (score, dimensions, files_scanned, uncommitted) "
                    "VALUES (%s, %s, %s, %s)",
                    (
                        score,
                        json.dumps(results, default=str),
                        files_scanned,
                        next((c.get("count", 0) for c in results if c.get("check") == "uncommitted_changes"), 0),
                    ),
                )
                # W6.6: 链路检查结果写入 gov.chain_health
                chain_checks = [
                    r
                    for r in results
                    if r.get("check", "").startswith("chain_") or r.get("check") == "pipeline_monitor_health"
                ]
                for chk in chain_checks:
                    _c.execute(
                        "INSERT INTO gov.chain_health (check_name, status, details) " "VALUES (%s, %s, %s::jsonb)",
                        (chk.get("check"), chk.get("status"), json.dumps(chk, ensure_ascii=False, default=str)),
                    )
                _c.execute("SELECT gov.cleanup_expired()")
                _c.commit()
            finally:
                _c.close()
    except Exception:
        pass

    # CL-NNN / LY-NNN 指南针自描述输出 (2026-06-09)
    try:
        from scripts.hooks.compass_6d import emit_cluster, emit_layer

        _gov = report.get("governance_score", 100)
        _oversized = report.get("files_over_limit") or []
        _block = [f for f in _oversized if f.get("level") == "block"]

        # CL: 大文件集群告警
        if len(_block) >= 3:
            _block_files = [f.get("path", "?") for f in _block[:5]]
            emit_cluster(
                cluster_id="oversized_files",
                member_count=len(_block),
                cohesion=max(0.1, 1.0 - len(_block) * 0.1),
                changed_files=_block_files,
            )

        # LY: 治理分低于阈值时输出层面变更
        if isinstance(_gov, (int, float)) and _gov < 70:
            emit_layer(
                scope="governance",
                changed_layers=["health_check", "files_over_limit", "chain_health"],
                navigation="运行 governance_health_check 查看详情并逐项修复",
            )
    except Exception:
        pass  # 指南针不能成为健康检查的 SPOF

    return report


def run_regression_check() -> Dict[str, Any]:
    """Run heavy governance regression outside quick health."""
    start = time.time()
    policy = load_policy()
    if not SOVEREIGNTY_SPEC.exists():
        return {
            "mode": "regression",
            "timestamp": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "duration_seconds": 0.0,
            "status": "fail",
            "checks": [
                {
                    "check": "agent_sovereignty_regression",
                    "status": "fail",
                    "detail": "主权验收规范文档缺失",
                }
            ],
        }
    passed_steps, failures, step_results = _run_governance_subprocess_steps(
        check_name="agent_sovereignty_regression",
        commands=_agent_sovereignty_commands(),
        verbose=True,
    )
    status = "fail" if failures else "pass"
    duration = round(time.time() - start, 2)
    check = {
        "check": "agent_sovereignty_regression",
        "status": status,
        "passed_steps": passed_steps,
        "failures": failures[:5],
        "step_results": step_results,
        "spec": _display_path(SOVEREIGNTY_SPEC),
    }
    return {
        "mode": "regression",
        "timestamp": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "duration_seconds": duration,
        "status": status,
        "budget_policy": _governance_health_budgets(policy),
        "total_checks": 1,
        "passed": 1 if status == "pass" else 0,
        "failed": 1 if status == "fail" else 0,
        "checks": [check],
    }


def build_system_state(report: Dict) -> Dict[str, Any]:
    """从检查报告生成 system_state.json 内容。

    2026-09-06 评分体检（ADR-0376）单一真源：`governance_score` / `last_governance_check` /
    `check_mode` / 黄灯统计是 **full 全检口径**产物，quick 不得覆写（只写
    `governance_score_quick` 供 return 自检参考）；权威字段由 `write_system_state`
    白名单保留。事实类字段（未提交数/超限文件/端口健康 …）两模式都可刷新。
    """
    mode = report.get("mode", "")
    is_authoritative = mode == "full"
    state: Dict[str, Any] = {}
    if is_authoritative:
        state["governance_score"] = report.get("governance_score", 0)
        state["last_governance_check"] = report.get("timestamp", "")
        state["check_mode"] = mode
    else:
        state["governance_score_quick"] = report.get("governance_score", 0)
        state["governance_score_quick_at"] = report.get("timestamp", "")
        state["quick_total_checks"] = report.get("total_checks", 0)
    yl = report.get("yellow_lights") or {}
    if isinstance(yl, dict) and is_authoritative:
        state["yellow_blocking_count"] = int(yl.get("blocking_count", 0) or 0)
        state["yellow_observational_count"] = int(yl.get("observational_count", 0) or 0)
        state["yellow_strategy"] = yl.get("strategy", "")

    for check in report.get("checks", []):
        name = check.get("check", "")
        if name == "file_lines":
            state["files_over_limit"] = check.get("violations", [])[:5]
            state["files_scanned"] = check.get("scanned", 0)
        elif name == "session_memory":
            mem_violations = check.get("violations", [])
            state["session_memory_status"] = {v["file"]: v["lines"] for v in mem_violations} if mem_violations else "ok"
        elif name == "uncommitted_changes":
            state["uncommitted_changes"] = check.get("count", 0)
            state["git_commit_due"] = check.get("git_commit_due", False)
            wg = check.get("workspace_growth") or {}
            if isinstance(wg, dict):
                state["workspace_growth_status"] = {
                    "healthy_growth_count": int(wg.get("healthy_growth_count", 0) or 0),
                    "needs_owner_count": int(wg.get("needs_owner_count", 0) or 0),
                    "runtime_metabolism_count": int(wg.get("runtime_metabolism_count", 0) or 0),
                    "contamination_count": int(wg.get("contamination_count", 0) or 0),
                    "oldest_unowned_hours": float(wg.get("oldest_unowned_hours", 0.0) or 0.0),
                    "action_hint": wg.get("action_hint", ""),
                }
        elif name == "test_server_health":
            state["test_server_healthy"] = check.get("healthy", False)
        elif name == "index_staleness":
            state["index_stale"] = check.get("stale_files", [])
        elif name == "doc_registration":
            state["unregistered_docs"] = check.get("total_unregistered", 0)
        elif name == "dformat_coverage":
            state["dformat_coverage_pct"] = check.get("coverage_pct", 0)
            state["oversized_docs_count"] = check.get("oversized_count", 0)
        elif name == "console_log_hygiene":
            state["logging_ratio_pct"] = check.get("logging_ratio_pct", 0)
            state["print_count"] = check.get("print_count", 0)
        elif name == "log_health":
            state["log_alerts"] = check.get("violations", [])[:5]
            state["log_alerts_count"] = len(check.get("violations", []))
        elif name == "db_health":
            state["db_backend"] = check.get("details", {}).get("backend", check.get("message", ""))
            state["db_healthy"] = check.get("status") == "pass"
        # 2026-09-07 母/业务仓分域：pin_registry state 写入随函数一并移除（业务仓面）。
        elif name == "chain_execution_stability":
            state["execution_stability_status"] = check.get("status", "unknown")
            state["execution_stability_blocked_count"] = check.get("blocked_count", 0)
            state["execution_stability_drift_count"] = check.get("drift_count", 0)
            state["embodied_rollout_enabled"] = check.get("rollout_enabled", False)
            state["embodied_rollout_phase"] = check.get("rollout_phase", "disabled")
            state["embodied_missing_core"] = check.get("embodied_missing_core", 0)
            state["embodied_feedback_recent_count"] = check.get("feedback_recent_count", 0)
            state["embodied_rollback_required"] = check.get("rollback_required", False)
            state["embodied_rollback_reasons"] = check.get("rollback_reasons", [])
        elif name == "supervision_alerts_stream":
            state["supervision_alerts_status"] = check.get("status", "")
            state["supervision_alerts_lines_7d"] = check.get("lines_7d", 0)
            state["supervision_alerts_lines_total"] = check.get("lines_total", 0)
        elif name == "governance_telemetry_freshness":
            state["governance_telemetry_status"] = check.get("status", "")
            state["governance_telemetry_worst_days"] = check.get("worst_age_days", 0)
        elif name == "plan_digest_index":
            state["plan_digest_index_status"] = check.get("status", "")
            dc = check.get("digestion_counts")
            if isinstance(dc, dict):
                state["plan_digest_counts"] = dc
        elif name == "main_bridge_index_sampling":
            state["main_bridge_index_status"] = check.get("status", "")
            state["main_bridge_index_live_missing"] = check.get("live_missing_indices", [])
            snapshot = check.get("snapshot")
            if isinstance(snapshot, dict):
                state["main_bridge_index_snapshot"] = snapshot

    return state


def append_metrics(report: Dict):
    """追加度量到历史文件。

    2026-09-06 评分体检（ADR-0376）：历史上本流文件混合 quick(66)/full(71) 两种分数
    且不带模式标签 → 「治理分趋势」不具可比性。现补 `mode` 字段，下游必须按 mode 分流。
    """
    metrics = {
        "ts": report.get("timestamp", ""),
        "mode": report.get("mode", ""),
        "score": report.get("governance_score", 0),
        "passed": report.get("passed", 0),
        "failed": report.get("failed", 0),
    }
    # 从 checks 提取关键数字
    for check in report.get("checks", []):
        name = check.get("check", "")
        if name == "file_lines":
            metrics["files_over_limit"] = len(check.get("violations", []))
        elif name == "uncommitted_changes":
            metrics["uncommitted"] = check.get("count", 0)
        elif name == "session_memory":
            violations = check.get("violations", [])
            metrics["session_memory_max_lines"] = max((v["lines"] for v in violations), default=0)
        elif name == "log_health":
            metrics["log_violations"] = len(check.get("violations", []))
            metrics["log_alerts_written"] = check.get("alerts_written", 0)
        # 2026-09-07 母/业务仓分域：pin_registry metrics 写入随函数一并移除（业务仓面）。
        elif name == "chain_execution_stability":
            metrics["execution_stability_blocked_count"] = check.get("blocked_count", 0)
            metrics["execution_stability_drift_count"] = check.get("drift_count", 0)
            metrics["execution_stability_missing_core"] = check.get("missing_core", 0)
            mcr = check.get("missing_core_reasons") or []
            if mcr:
                metrics["execution_stability_missing_core_reasons"] = "|".join(str(x) for x in mcr[:6])[:240]
            metrics["embodied_missing_core"] = check.get("embodied_missing_core", 0)
            metrics["embodied_feedback_recent_count"] = check.get("feedback_recent_count", 0)
            metrics["embodied_rollback_required"] = int(bool(check.get("rollback_required", False)))
        elif name == "plan_digest_index":
            metrics["plan_digest_index_status"] = check.get("status", "")
            dc = check.get("digestion_counts") or {}
            if isinstance(dc, dict):
                metrics["plan_digest_now"] = int(dc.get("digest_now", 0) or 0)
                metrics["plan_digest_gated"] = int(dc.get("digest_gated", 0) or 0)
                metrics["plan_digest_deferred"] = int(dc.get("digest_deferred", 0) or 0)

    storage.append_metrics(metrics)

    try:
        from utils.reward_signal import record_reward_signal, read_reward_signal_tail

        prev_score = None
        prev_records = read_reward_signal_tail(max_lines=3)
        for rec in reversed(prev_records):
            ps = rec.get("governance_score")
            if ps is not None:
                prev_score = int(ps)
                break
        maturity_avg = None
        try:
            import json as _json

            _m_path = Path(__file__).resolve().parent.parent / "data" / "governance" / "711_maturity_scores.json"
            if _m_path.exists():
                _m_data = _json.loads(_m_path.read_text(encoding="utf-8"))
                maturity_avg = float(_m_data.get("average_pct", 0) or 0)
        except Exception:
            pass
        record_reward_signal(
            governance_score=int(report.get("governance_score", 0) or 0),
            governance_score_prev=prev_score,
            maturity_711_avg_pct=maturity_avg,
            source="governance_health_check",
            trigger="periodic",
        )
    except Exception:
        pass


# =============================================================
# CLI
# =============================================================


@binds(agent="lao-gui", pipeline="governance_health_check", kg_node="governance_health")
def main():
    parser = argparse.ArgumentParser(description="治理健康检查")
    parser.add_argument("--quick", action="store_true", help="快检模式")
    parser.add_argument("--full", action="store_true", help="全检模式（默认）")
    parser.add_argument("--regression", action="store_true", help="重回归模式（pytest/search 等慢检查）")
    parser.add_argument("--json", action="store_true", help="JSON 格式输出")
    parser.add_argument(
        "--no-pulse-refresh",
        action="store_true",
        help="跳过 execution_stability 脉搏刷新（测试用）",
    )
    args = parser.parse_args()

    if args.regression:
        report = run_regression_check()
        if args.json:
            print(json.dumps(report, ensure_ascii=False, indent=2))
        else:
            print(json.dumps(report, ensure_ascii=False, indent=2))
        sys.exit(0 if report.get("status") == "pass" else 1)

    mode = "quick" if args.quick else "full"
    report = run_check(mode=mode)

    sys.path.insert(0, str(BASE_DIR))
    from scripts.agent.agent_inbox_utils import write_system_state

    state = build_system_state(report)
    write_system_state(state)

    append_metrics(report)

    nas_synced = _sync_latest_check_to_nas()
    if not args.no_pulse_refresh:
        pulse_result = _refresh_execution_stability_pulse(report.get("governance_score"))
    else:
        pulse_result = {"ok": False, "skipped": True}

    if args.json:
        report["_pulse_refresh"] = pulse_result
        report["_latest_check_nas_synced"] = nas_synced
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(format_text_report(report))
        if pulse_result.get("ok"):
            p = pulse_result.get("pulse") or {}
            print(
                f"\n🫀 执行稳定性脉搏已刷新："
                f"v={p.get('v')} c={p.get('c')} t={p.get('t')} g={p.get('g')} "
                f"body={p.get('body_feeling', '')} "
                f"mirrors={len(pulse_result.get('mirror_paths') or [])}"
            )
        if nas_synced:
            print("📦 latest_check.json 已同步到 NAS 数据根")

    sys.exit(0)


if __name__ == "__main__":
    main()
