"""治理健康检查实现集：各 check_* 函数（import 断链/文件行数等），governance_health_check 拆分片段。
"""

def check_import_graph(policy: Dict) -> Dict:
    """P5 断链哨兵（2026-09-05）：全仓 import 图谱扫描，新增断链即败。
    基线 config/import_graph_baseline.json（当前存量=0）；存量递减原则。
    背景：母子仓选择性拷贝曾积 97 断链靠临床报错发现，见 MOTHER_REPO_LINK_AUDIT_20260905。"""
    import importlib.util as _iu
    from pathlib import Path as _P
    _spec = _iu.spec_from_file_location("import_graph_audit", _P(__file__).resolve().parents[2] / "diag" / "import_graph_audit.py")
    _mod = _iu.module_from_spec(_spec)
    _spec.loader.exec_module(_mod)
    try:
        broken = _mod.scan_broken()
    except Exception as e:
        return {"check": "import_graph", "status": "skip", "skip_kind": "missing",
                "message": f"审计器不可用: {e}"}
    baseline = _mod.load_baseline()
    new = sorted(m for m in broken if m not in baseline)
    if new:
        sample = [{"module": m, "files": broken[m]["files"][:2], "top_level": broken[m]["top_level"]} for m in new[:8]]
        return {
            "check": "import_graph",
            "status": "fail",
            "message": f"新增 import 断链 {len(new)} 个（迁移拔器官/改地址错位，见 P5 审计工具头注）",
            "new_broken": sample,
        }
    return {"check": "import_graph", "status": "pass", "broken_total": len(broken), "baseline_total": len(baseline)}


def check_file_lines(policy: Dict) -> Dict:
    """检查文件行数。"""
    rule = policy.get("rules", {}).get("file_max_lines", {})
    warn = rule.get("warn_threshold", 2000)
    block = rule.get("block_threshold", 3000)
    extensions = rule.get("scan_extensions", [".py", ".js", ".html", ".css"])
    excludes = list(dict.fromkeys([*rule.get("exclude_patterns", []), *DEFAULT_FILE_LINE_EXCLUDES]))

    violations = []
    scanned = 0

    for ext in extensions:
        for filepath in BASE_DIR.rglob(f"*{ext}"):
            # 排除
            rel = filepath.relative_to(BASE_DIR).as_posix()
            if _matches_exclude(rel, excludes):
                continue
            # 跳过隐藏目录和常见排除
            parts = filepath.relative_to(BASE_DIR).parts
            if any(p.startswith(".") and p != ".cursor" for p in parts):
                continue
            if "node_modules" in parts or "__pycache__" in parts:
                continue

            scanned += 1
            try:
                with open(filepath, "r", encoding="utf-8", errors="ignore") as f:
                    line_count = sum(1 for _ in f)
                if line_count > warn:
                    violations.append(
                        {
                            "path": rel,
                            "lines": line_count,
                            "level": "debt" if line_count > block else "warn",
                        }
                    )
            except OSError:
                pass

    # 行数债务不记为 health fail，只 warn，与 pre-commit advisory 策略一致
    return {
        "check": "file_lines",
        "status": "warn" if violations else "pass",
        "scanned": scanned,
        "violations": sorted(violations, key=lambda v: -v["lines"]),
    }


def check_session_memory(policy: Dict) -> Dict:
    """检查短记忆文件行数。"""
    rule = policy.get("rules", {}).get("session_memory_max_lines", {})
    warn = rule.get("warn_threshold", 200)
    scan_dir = BASE_DIR / rule.get("scan_dir", "docs/_cursor_session")

    violations = []
    if scan_dir.exists():
        for f in scan_dir.glob("*.md"):
            if f.name.startswith("_") or f.name == "README.md" or "_archive" in f.name:
                continue
            try:
                with open(f, "r", encoding="utf-8", errors="replace") as fh:
                    lines = sum(1 for _ in fh)
                if lines > warn:
                    violations.append({"file": f.name, "lines": lines, "limit": warn})
            except OSError:
                pass

    return {
        "check": "session_memory",
        "status": "fail" if violations else "pass",
        "violations": violations,
    }


def check_uncommitted_changes(policy: Dict) -> Dict:
    """工作区生长治理检查（替代单纯按未提交数量 fail）。"""
    metrics = collect_uncommitted_changes_metrics(policy, cwd=BASE_DIR)
    if not metrics["ok"]:
        return {
            "check": "uncommitted_changes",
            "status": "error",
            "message": metrics.get("message") or "git not available",
        }
    warn = metrics["warn_threshold"]
    count = metrics["count"]
    growth_rule = policy.get("rules", {}).get("workspace_growth", {})
    needs_owner_warn = int(growth_rule.get("needs_owner_warn_threshold", 8))
    unowned_age_warn_hours = float(growth_rule.get("unowned_age_warn_hours", 24))

    try:
        growth = scan_workspace_growth(write_ledger=True)
    except Exception as e:
        fallback_entries = [
            {"status": " M", "path": p} for p in metrics.get("tracked_files", []) if isinstance(p, str) and p.strip()
        ]
        growth = classify_workspace_growth(fallback_entries)
        growth["action_hint"] = f"{growth.get('action_hint', '')} (fallback)"
        fallback_message = f"workspace_growth_scanner_unavailable: {e}"

    contamination = int(growth.get("contamination_count", 0) or 0)
    needs_owner = int(growth.get("needs_owner_count", 0) or 0)
    oldest_unowned = float(growth.get("oldest_unowned_hours", 0.0) or 0.0)

    if contamination > 0:
        status = "fail"
        reason = "contamination_detected"
    elif needs_owner > needs_owner_warn or oldest_unowned > unowned_age_warn_hours:
        status = "warn"
        reason = "needs_owner_or_aged_unowned"
    else:
        status = "pass"
        reason = "healthy_growth_or_runtime_metabolism"

    result = {
        "check": "uncommitted_changes",
        "status": status,
        "count": count,
        "raw_count": metrics["raw_count"],
        "ignored_count": metrics["ignored_count"],
        "threshold": warn,
        "git_commit_due": metrics["git_commit_due"],
        "commit_threshold": metrics["commit_threshold"],
        "reason": reason,
        "workspace_growth": {
            "healthy_growth_count": growth.get("healthy_growth_count", 0),
            "needs_owner_count": needs_owner,
            "runtime_metabolism_count": growth.get("runtime_metabolism_count", 0),
            "contamination_count": contamination,
            "oldest_unowned_hours": oldest_unowned,
            "action_hint": growth.get("action_hint", ""),
        },
        "workspace_growth_thresholds": {
            "needs_owner_warn_threshold": needs_owner_warn,
            "unowned_age_warn_hours": unowned_age_warn_hours,
        },
    }
    if "fallback_message" in locals():
        result["workspace_growth_fallback"] = True
        result["message"] = fallback_message
    return result


def check_index_staleness(policy: Dict) -> Dict:
    """检查 INDEX.md 是否过时。"""
    rule = policy.get("rules", {}).get("index_staleness_hours", {})
    warn_hours = rule.get("warn_threshold", 72)
    targets = rule.get("targets", ["docs/INDEX.md"])

    stale = []
    now = datetime.now(timezone.utc)

    for target in targets:
        filepath = BASE_DIR / target
        if filepath.exists():
            mtime = datetime.fromtimestamp(filepath.stat().st_mtime, tz=timezone.utc)
            hours_ago = (now - mtime).total_seconds() / 3600
            if hours_ago > warn_hours:
                stale.append(
                    {
                        "file": target,
                        "hours_since_update": round(hours_ago, 1),
                        "threshold_hours": warn_hours,
                    }
                )

    return {
        "check": "index_staleness",
        "status": "fail" if stale else "pass",
        "stale_files": stale,
    }


def check_ssot_freshness(policy: Dict) -> Dict:
    """检查 SSOT 文档是否过时（保鲜检查）。"""
    rule = policy.get("rules", {}).get("ssot_staleness_hours", {})
    warn_hours = rule.get("warn_threshold", 168)
    targets = rule.get("targets", [])

    stale = []
    now = datetime.now(timezone.utc)

    for target in targets:
        filepath = BASE_DIR / target
        if filepath.exists():
            mtime = datetime.fromtimestamp(filepath.stat().st_mtime, tz=timezone.utc)
            hours_ago = (now - mtime).total_seconds() / 3600
            if hours_ago > warn_hours:
                stale.append(
                    {
                        "file": target,
                        "hours_since_update": round(hours_ago, 1),
                        "threshold_hours": warn_hours,
                    }
                )

    return {
        "check": "ssot_freshness",
        "status": "fail" if stale else "pass",
        "stale_files": stale,
    }


def check_doc_registration(policy: Dict) -> Dict:
    """检查 docs/ 下 .md 文件是否在文档索引真相源（data/doc_index.json）登记。

    v2（第四班 C10 根治，2026-04-17）：
    - 真相源切换：`data/doc_index.json`（机读、无歧义 path 字段）取代 `docs/INDEX.md`（投影、gitignored、filename 子串搜索）
    - Fallback：真相源缺失时回退 INDEX.md，保持向后兼容
    - 精度提升：原 `filename in text` 可能误判（A.md 名字出现在其它文件正文里会被算登记）
    """
    rule = policy.get("rules", {}).get("doc_registration_check", {})
    excludes = rule.get("exclude_patterns", [])

    # 真相源优先
    doc_index_path = DATA_ROOT / "doc_index.json"
    registered_paths: set[str] = set()
    truth_source = None
    truth_source_read_error = ""
    if doc_index_path.exists():
        try:
            entries = json.loads(doc_index_path.read_text(encoding="utf-8"))
            if isinstance(entries, list):
                for ent in entries:
                    if isinstance(ent, dict) and isinstance(ent.get("path"), str):
                        registered_paths.add(ent["path"])
                truth_source = (
                    str(doc_index_path.relative_to(BASE_DIR)).replace("\\", "/")
                    if doc_index_path.is_relative_to(BASE_DIR)
                    else str(doc_index_path)
                )
        except (OSError, json.JSONDecodeError) as exc:
            # 2026-09-09 血证：不干净重启把 doc_index.json 写成 1.3MB 全 NUL，这里
            # 一把吞掉 → 回退投影 → 检查照常出结果 → 治理面全程无感（伪稳定）。
            # 回退保留（向后兼容），但「读到了却解析失败」必须与「文件不存在」分开留痕。
            registered_paths = set()
            truth_source_read_error = f"{type(exc).__name__}: {str(exc)[:120]}"

    # Fallback：真相源不可用 → 回退 INDEX.md 投影（原逻辑，保留向后兼容）
    # noqa: C10 (intentional fallback projection read — 真相源 data/doc_index.json 不可用时才执行)
    index_content: str = ""
    if not registered_paths:
        # noqa: C10 (fallback)
        index_path = BASE_DIR / "docs" / "INDEX.md"
        if not index_path.exists():
            return {
                "check": "doc_registration",
                "status": "error",
                "message": "doc_index.json not found and INDEX.md missing",
            }
        try:
            # noqa: C10 (fallback)
            with open(index_path, "r", encoding="utf-8") as f:
                index_content = f.read()
            truth_source = "docs/INDEX.md (fallback projection)"
            if truth_source_read_error:
                # 损坏 ≠ 缺失：投影是文件名子串匹配（见本函数 v2 注释），结果本就偏弱，
                # 靠它顶替烂掉的真相源时必须让读的人一眼看出这是在用什么算。
                truth_source += f" [truth_source CORRUPT: {truth_source_read_error}]"
        except OSError as exc:
            return {"check": "doc_registration", "status": "error", "message": f"failed to read INDEX.md: {exc}"}

    unregistered = []
    docs_dir = BASE_DIR / "docs"

    for md_file in docs_dir.rglob("*.md"):
        rel = md_file.relative_to(BASE_DIR).as_posix()
        if _matches_exclude(rel, excludes):
            continue
        if md_file.name in ("INDEX.md", "DOC_MANAGEMENT.md", "CURSOR_DOC_USAGE.md", "DOC_MANAGEMENT_PLANNING.md"):
            continue

        if registered_paths:
            if rel not in registered_paths:
                unregistered.append(rel)
        else:
            if md_file.name not in index_content:
                unregistered.append(rel)

    return {
        "check": "doc_registration",
        "status": "fail" if unregistered else "pass",
        "truth_source": truth_source,
        "truth_source_read_error": truth_source_read_error,
        "unregistered": unregistered[:10],
        "total_unregistered": len(unregistered),
    }


def check_test_server_health(policy: Dict) -> Dict:
    """检查测试服务器是否在运行。

    W8-1: probe timeout 从硬编码 5s 抬到默认 15s，并支持 policy
    ``health_ping_interval_seconds.probe_timeout_sec`` 覆盖。
    5s 超时在多窗口并行（agent-longrun / 别窗口 commit 突发）负载尖峰
    时偶发 false negative（PATROL live 探针也印证过，详见 W6-3 retro）。
    15s 是 PATROL 现行 SIQQIS_NIGHTLY_LIVE_TIMEOUT 的默认值，两处对齐
    避免"同一 /health/ready endpoint 治理视角 5s fail、PATROL 视角 15s
    pass"的感知撕裂。
    """
    rule = policy.get("rules", {}).get("health_ping_interval_seconds", {})
    url = rule.get("target_url", "http://localhost:8001/health/ready")
    timeout_sec = rule.get("probe_timeout_sec", 15)

    # 2026-09-06 评分体检（ADR-0376）：未部署≠故障。
    # 8001 属 OneTake 产品仓主服务（deployed_services.json 已声明 deployed=false，
    # 且仓内无 start_production_server.py），母仓形态下事 失败是形态必然，
    # 却每轮扣治理分→ 与 R2 五 worker / PATROL-28 同族。未登记时保守照探（宁吵勿默）。
    try:
        from utils.deployed_services import service_deployed as _svc_deployed

        _deployed = _svc_deployed("main_service_8001", default=True)
    except Exception:
        _deployed = True
    if not _deployed:
        return {
            "check": "test_server_health",
            "status": "skip",
            "skip_kind": "not_applicable",
            "url": url,
            "healthy": None,
            "reason": "未部署（deployed_services.main_service_8001.deployed=false）→ 不计入治理分",
        }

    try:
        import urllib.request

        req = urllib.request.Request(url, method="GET")
        with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
            healthy = resp.status == 200
    except Exception:
        healthy = False

    return {
        "check": "test_server_health",
        "status": "pass" if healthy else "fail",
        "url": url,
        "healthy": healthy,
        "probe_timeout_sec": timeout_sec,
    }


# =============================================================
# U6: 治理仪表盘新增检查项
# =============================================================


def check_dformat_coverage(policy: Dict) -> Dict:
    """检查 D-FORMAT 标记覆盖率。"""
    docs_dir = BASE_DIR / "docs"
    cursor_dir = BASE_DIR / ".cursor"
    skip_dirs = {".worktrees", "backups", "__pycache__", ".git", "node_modules"}

    total = 0
    marked = 0
    oversized = []  # >300 行未拆分
    unmarked_sample = []

    for scan_dir in [docs_dir, cursor_dir]:
        if not scan_dir.exists():
            continue
        for ext in ("*.md", "*.mdc"):
            for f in scan_dir.rglob(ext):
                if any(p in skip_dirs for p in f.relative_to(BASE_DIR).parts):
                    continue
                total += 1
                try:
                    text = f.read_text(encoding="utf-8", errors="replace")
                    has_marker = text_has_dformat_version_marker(text)
                    if has_marker:
                        marked += 1
                    else:
                        if len(unmarked_sample) < 5:
                            unmarked_sample.append(f.relative_to(BASE_DIR).as_posix())
                    lines = len(text.splitlines())
                    if lines > 300:
                        oversized.append(
                            {
                                "file": f.relative_to(BASE_DIR).as_posix(),
                                "lines": lines,
                                "has_dformat": has_marker,
                            }
                        )
                except Exception:
                    continue

    pct = round(marked / total * 100, 1) if total > 0 else 0
    # 阈值: 覆盖率 < 50% 为 fail
    status = "pass" if pct >= 50 else "fail"

    return {
        "check": "dformat_coverage",
        "status": status,
        "total_files": total,
        "marked": marked,
        "coverage_pct": pct,
        "oversized_count": len(oversized),
        "oversized_top5": sorted(oversized, key=lambda x: -x["lines"])[:5],
        "unmarked_sample": unmarked_sample,
    }


def check_console_log_hygiene(policy: Dict) -> Dict:
    """检查控制台日志卫生（print vs logging 比例）。"""
    import re

    api_dir = BASE_DIR / "api"
    services_dir = BASE_DIR / "services"

    print_count = 0
    logging_count = 0

    for scan_dir in [api_dir, services_dir]:
        if not scan_dir.exists():
            continue
        for py_file in scan_dir.rglob("*.py"):
            try:
                lines = py_file.read_text(encoding="utf-8", errors="replace").splitlines()
                for i, line in enumerate(lines, 1):
                    stripped = line.strip()
                    if stripped.startswith("print(") or stripped.startswith("print ("):
                        print_count += 1
                    elif "logger." in stripped or "logging." in stripped:
                        logging_count += 1
            except Exception:
                continue

    total = print_count + logging_count
    logging_ratio = round(logging_count / total * 100, 1) if total > 0 else 0
    # 阈值: logging 比例 < 70% 为 fail
    status = "pass" if logging_ratio >= 70 else "fail"

    return {
        "check": "console_log_hygiene",
        "status": status,
        "print_count": print_count,
        "logging_count": logging_count,
        "logging_ratio_pct": logging_ratio,
    }


# =============================================================
# U7: 日志健康检查 + 独立告警日志
# =============================================================


def check_log_health(policy: Dict) -> Dict:
    """检查日志文件健康状态：大小超限、增长异常、长时间未写入。"""
    rule = policy.get("rules", {}).get("log_health", {})
    max_mb = rule.get("max_file_mb", 50)
    warn_mb = rule.get("warn_file_mb", 20)
    stale_hours = rule.get("stale_hours", 24)
    scan_dirs = rule.get("scan_dirs", ["logs"])
    scan_data_dirs = rule.get("scan_data_dirs", [])
    exclude_pats = rule.get("exclude_patterns", [])
    server_max_mb = float(rule.get("server_jsonl_max_mb", 100))
    server_warn_mb = float(rule.get("server_jsonl_warn_mb", 50))
    stdout_globs = [str(g) for g in (rule.get("stdout_log_glob") or [])]
    stdout_max_mb = float(rule.get("stdout_log_max_mb", 100))
    stdout_warn_mb = float(rule.get("stdout_log_warn_mb", 60))
    stale_exempt_dated = bool(rule.get("dated_jsonl_stale_exempt", True))

    now = datetime.now(timezone.utc)
    violations = []
    alerts = []
    scanned = 0
    server_jsonl_sizes: List[Dict[str, Any]] = []

    # 收集所有待检查文件
    targets: List[Path] = []
    for d in scan_dirs + scan_data_dirs:
        dir_path = BASE_DIR / d
        if dir_path.exists():
            for f in dir_path.rglob("*"):
                if f.is_file() and (f.suffix in (".log", ".jsonl")):
                    rel = f.relative_to(BASE_DIR).as_posix()
                    if not _matches_exclude(rel, exclude_pats):
                        targets.append(f)

    import fnmatch as _fnmatch
    import re as _re

    def _is_logs_server_jsonl(path: Path) -> bool:
        try:
            rel = path.relative_to(BASE_DIR).as_posix()
        except ValueError:
            return False
        return path.suffix == ".jsonl" and rel.startswith("logs/") and path.name.startswith("server_")

    def _is_stdout_dated_log(path: Path) -> bool:
        """W34：siqqis_core_boot 日切 stdout 日志（siqqis_core_admin_8888*/king_daemon_stdout*）。

        单进程生命周期≈单日量（60MB+）会常态超 50MB 全局阈值——按专门档（默认 100/60）判；
        实际治理由日切 + log_governance 活文件保护承担。
        """
        try:
            rel = path.relative_to(BASE_DIR).as_posix()
        except ValueError:
            return False
        if path.suffix != ".log" or not stdout_globs:
            return False
        return any(_fnmatch.fnmatch(rel, g) for g in stdout_globs)

    for f in targets:
        scanned += 1
        rel = f.relative_to(BASE_DIR).as_posix()
        try:
            stat = f.stat()
            size_mb = round(stat.st_size / (1024 * 1024), 2)
            mtime = datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc)
            hours_since = (now - mtime).total_seconds() / 3600

            is_server = _is_logs_server_jsonl(f)
            is_stdout_dated = _is_stdout_dated_log(f)
            if is_server:
                server_jsonl_sizes.append({"file": rel, "size_mb": size_mb})
                eff_max = float(server_max_mb)
                eff_warn = float(server_warn_mb)
            elif is_stdout_dated:
                eff_max = stdout_max_mb
                eff_warn = stdout_warn_mb
            else:
                eff_max = float(max_mb)
                eff_warn = float(warn_mb)
            if eff_warn >= eff_max:
                eff_warn = max(1.0, round(eff_max * 0.5, 2))

            # 大小检查（server_*.jsonl 与 log_governance RETENTION_POLICY 对齐，避免 50MB 误杀 100MB 上限）
            if size_mb > eff_max:
                v = {
                    "file": rel,
                    "size_mb": size_mb,
                    "level": "block",
                    "reason": ("over_max_server_jsonl" if is_server else
                               "over_max_stdout_dated" if is_stdout_dated else "over_max"),
                    "threshold_mb": eff_max,
                }
                violations.append(v)
                alerts.append(
                    _make_alert(
                        ("size_block_server_jsonl" if is_server else
                         "size_block_stdout_dated" if is_stdout_dated else "size_block"),
                        rel,
                        size_mb,
                        eff_max,
                        f"日志文件 {rel} 大小 {size_mb}MB 超过阈值 {eff_max}MB",
                    )
                )
            elif size_mb > eff_warn:
                v = {
                    "file": rel,
                    "size_mb": size_mb,
                    "level": "warn",
                    "reason": ("over_warn_server_jsonl" if is_server else
                               "over_warn_stdout_dated" if is_stdout_dated else "over_warn"),
                    "threshold_mb": eff_max,
                }
                violations.append(v)
                alerts.append(
                    _make_alert(
                        ("size_warn_server_jsonl" if is_server else
                         "size_warn_stdout_dated" if is_stdout_dated else "size_warn"),
                        rel,
                        size_mb,
                        eff_warn,
                        f"日志文件 {rel} 大小 {size_mb}MB 超过告警线 {eff_warn}MB（上限 {eff_max}MB）",
                    )
                )

            # ORDER-OBSERVABILITY-WRITER-003 · kind-aware stale 判定
            # 走 WRITER_REGISTRY：event_driven/on_demand 豁免；periodic 用 3× 容忍；
            # heartbeat 用 2× 严格；其余走 policy.stale_hours（=default）。
            # ORDER-OBSERVABILITY-WRITER-004 · 叠加 probe 动态证据：
            # stale+dead=error · stale+alive=info · stale+unknown/na=warn
            is_dated = bool(_re.search(r"\d{4}-\d{2}-\d{2}", f.name))
            if f.suffix == ".jsonl" and size_mb > 0 and not (stale_exempt_dated and is_dated):
                effective_threshold = get_stale_threshold_hours(rel, float(stale_hours))
                kind_obj = get_writer_kind(rel)
                kind_str = kind_obj.value if kind_obj is not None else None

                if effective_threshold is not None and hours_since > effective_threshold:
                    # ORDER-004 · probe 查 owner 存活性（cache 30s · 扫全系统 ~1s）
                    probe_report = _probe_writer(rel)
                    probe_status = probe_report.get("probe_status", _PROBE_UNKNOWN)
                    level = _level_for_stale(probe_status)

                    v = {
                        "file": rel,
                        "hours_stale": round(hours_since, 1),
                        "level": level,
                        "reason": "stale",
                        "writer_kind": kind_str,
                        "stale_threshold_hours": round(effective_threshold, 2),
                        "probe_status": probe_status,
                    }
                    violations.append(v)
                    msg_bits: List[str] = []
                    if kind_str:
                        msg_bits.append(f"writer_kind={kind_str}")
                    msg_bits.append(f"阈值 {effective_threshold}h")
                    msg_bits.append(f"probe={probe_status}")
                    msg_suffix = "（" + " · ".join(msg_bits) + "）"
                    alerts.append(
                        _make_alert(
                            "stale",
                            rel,
                            size_mb,
                            0,
                            f"日志文件 {rel} 已 {round(hours_since, 1)}h 无更新{msg_suffix}",
                            writer_kind=kind_str,
                            probe_status=probe_status,
                        )
                    )
        except OSError:
            continue

    server_jsonl_sizes.sort(key=lambda x: x["size_mb"], reverse=True)
    server_total_mb = round(sum(x["size_mb"] for x in server_jsonl_sizes), 2)

    # 写入独立告警日志（仅有新告警时追加）
    if alerts:
        _write_alerts(alerts)

    return {
        "check": "log_health",
        "status": "fail" if any(v["level"] == "block" for v in violations) else ("warn" if violations else "pass"),
        "scanned": scanned,
        "violations": violations,
        "alerts_written": len(alerts),
        "server_jsonl": {
            "files_count": len(server_jsonl_sizes),
            "total_mb": server_total_mb,
            "largest": server_jsonl_sizes[:5],
            "max_mb_policy": server_max_mb,
            "warn_mb_policy": server_warn_mb,
            "glob": rule.get("server_jsonl_glob", "logs/server_*.jsonl"),
            "rotation_ref": rule.get("rotation_ref", "scripts/governance/log_governance.py"),
        },
    }


def _make_alert(
    alert_type: str,
    file: str,
    size_mb: float,
    threshold_mb: float,
    message: str,
    writer_kind: Optional[str] = None,
    probe_status: Optional[str] = None,
) -> Dict:
    """ORDER-OBSERVABILITY-WRITER-003: 新增 writer_kind 可选字段，
    让下游（vitals ultrasound、前端分色）能按写手行为模型分类展示。

    ORDER-OBSERVABILITY-WRITER-004: 新增 probe_status（alive/dead/unknown/n/a）
    让下游能基于"静态契约 + 动态证据"双维度展示（dead_writers_count 等）。
    """
    out: Dict = {
        "timestamp": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "alert_type": alert_type,
        "file": file,
        "size_mb": size_mb,
        "threshold_mb": threshold_mb,
        "message": message,
    }
    if writer_kind:
        out["writer_kind"] = writer_kind
    if probe_status:
        out["probe_status"] = probe_status
    return out


def _write_alerts(alerts: List[Dict]):
    """追加告警到独立告警日志。"""
    try:
        for a in alerts:
            storage.append_log_alert(a)
    except OSError as e:
        print(f"[WARN] 写入告警日志失败: {e}", file=sys.stderr)


# =============================================================
# U8: 数据库健康检查
# =============================================================


def check_db_health(policy: Dict) -> Dict:
    """检查数据库健康状态。"""
    try:
        from database.storage_bridge import storage

        health = storage.health_check()
        passed = health.get("status") == "healthy"
        return {
            "check": "db_health",
            "status": "pass" if passed else "fail",
            "message": f"DB backend={health.get('backend')}, status={health.get('status')}",
            "details": health.get("checks", {}),
        }
    except Exception as e:
        return {
            "check": "db_health",
            "status": "fail",
            "message": f"DB health check failed: {e}",
        }


def check_disk_health(policy: Dict) -> Dict:
    """检查 C 盘磁盘使用率，超过阈值时发出预警。

    只做巡检扫描，不执行任何清理操作。
    清理必须由大王手动触发：powershell -File scripts/maintenance/disk_clean.ps1 -Execute
    """
    import shutil as _shutil

    try:
        usage = _shutil.disk_usage("C:\\")
        used_pct = round(usage.used / usage.total * 100, 1)
        free_gb = round(usage.free / 1e9, 1)
        used_gb = round(usage.used / 1e9, 1)

        if used_pct >= 85:
            status = "fail"
            msg = f"C盘使用率 {used_pct}%，剩余 {free_gb} GB —— 磁盘告警！请执行: disk_clean.ps1 -Execute"
        elif used_pct >= 80:
            status = "warn"
            msg = f"C盘使用率 {used_pct}%，剩余 {free_gb} GB —— 空间偏紧，建议清理缓存"
        else:
            status = "pass"
            msg = f"C盘使用率 {used_pct}%，剩余 {free_gb} GB —— 正常"

        return {
            "check": "disk_health",
            "status": status,
            "used_pct": used_pct,
            "used_gb": used_gb,
            "free_gb": free_gb,
            "message": msg,
            "clean_command": "powershell -ExecutionPolicy Bypass -File scripts/maintenance/disk_clean.ps1 -Execute",
        }
    except Exception as e:
        return {
            "check": "disk_health",
            "status": "error",
            "message": f"磁盘检查失败: {e}",
        }


def _agent_sovereignty_commands() -> List[Tuple[str, List[str], int]]:
    return [
        (
            "ownership_tests",
            # W6-2c drift fix: agent_router ownership 测试已被拆成子目录
            # （tests/platform/agent_router/test_ownership_*.py 共 70 条，W2-A 拆分），
            # 老文件 test_agent_router_ownership.py 只剩 docstring → pytest exit=5
            # → agent_sovereignty 长期 fail。指向新目录，让 70 条都跑起来。
            [sys.executable, "-m", "pytest", "tests/platform/agent_router"],
            240,
        ),
        ("pitfall_storage_tests", [sys.executable, "-m", "pytest", "tests/platform/test_pitfall_storage.py"], 30),
        ("pitfall_search", [sys.executable, "scripts/search/project_search.py", "--pitfall", "主权"], 30),
        ("handoff_chain", [sys.executable, "scripts/search/project_search.py", "--chain", "handoff"], 30),
        ("activation_chain", [sys.executable, "scripts/search/project_search.py", "--chain", "activation"], 30),
    ]


def _run_governance_subprocess_steps(
    *,
    check_name: str,
    commands: List[Tuple[str, List[str], int]],
    verbose: bool = False,
) -> Tuple[List[str], List[Dict[str, Any]], List[Dict[str, Any]]]:
    passed_steps: List[str] = []
    failures: List[Dict[str, Any]] = []
    step_results: List[Dict[str, Any]] = []
    # 子进程强制 UTF-8 stdout，防 Windows cp1252 编码中文 pitfall 结果崩溃
    _sub_env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}
    for name, cmd, timeout_seconds in commands:
        step_start = time.time()
        if verbose:
            print(f"[{check_name}] step_start {name} timeout={timeout_seconds}s", file=sys.stderr, flush=True)
        try:
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                cwd=str(BASE_DIR),
                env=_sub_env,
                timeout=timeout_seconds,
                creationflags=_NO_WINDOW,
            )
        except (subprocess.SubprocessError, FileNotFoundError) as e:
            duration_ms = int((time.time() - step_start) * 1000)
            failures.append({"step": name, "reason": f"subprocess_error: {str(e)[:120]}", "duration_ms": duration_ms})
            step_results.append({"step": name, "status": "fail", "duration_ms": duration_ms})
            if verbose:
                print(
                    f"[{check_name}] step_end {name} status=fail duration_ms={duration_ms}", file=sys.stderr, flush=True
                )
            continue

        duration_ms = int((time.time() - step_start) * 1000)
        output = ((result.stdout or "") + (result.stderr or "")).strip()
        if result.returncode != 0:
            failures.append(
                {
                    "step": name,
                    "reason": f"exit={result.returncode}",
                    "sample": output[:160],
                    "duration_ms": duration_ms,
                }
            )
            step_results.append({"step": name, "status": "fail", "duration_ms": duration_ms})
            if verbose:
                print(
                    f"[{check_name}] step_end {name} status=fail duration_ms={duration_ms}", file=sys.stderr, flush=True
                )
            continue
        if name not in {"ownership_tests", "pitfall_storage_tests"} and "(no " in output:
            failures.append(
                {"step": name, "reason": "search_empty", "sample": output[:160], "duration_ms": duration_ms}
            )
            step_results.append({"step": name, "status": "fail", "duration_ms": duration_ms})
            if verbose:
                print(
                    f"[{check_name}] step_end {name} status=fail duration_ms={duration_ms}", file=sys.stderr, flush=True
                )
            continue
        passed_steps.append(name)
        step_results.append({"step": name, "status": "pass", "duration_ms": duration_ms})
        if verbose:
            print(f"[{check_name}] step_end {name} status=pass duration_ms={duration_ms}", file=sys.stderr, flush=True)
    return passed_steps, failures, step_results


def check_prompt_assembly_b6(policy: Dict) -> Dict:
    """B6 专工提示词装配一致性 + 执法接线检查（2026-09-14）。

    背景：复盘发现该类故障运行时无感（专工静默借用他人身份与权限），
    而当时的守卫**没接任何执法点**——有器官无神经。本项同时守两件：
      (a) 三面等势与装配一致性（guard --fast）；
      (b) Git 实际执行的 .git/hooks/pre-commit 与规范件 .githooks 是否一致（漂移则新检查静默失效）。
    SSOT: docs/platform/SIQQIS_SPECIALIST_PROMPT_ASSEMBLY_SSOT.md
    """
    import subprocess as _sp
    import sys as _sys
    from pathlib import Path as _P

    root = _P(__file__).resolve().parents[3]
    guard = root / "scripts" / "governance" / "prompt_assembly_consistency.py"
    installer = root / "scripts" / "governance" / "install_git_hooks.py"

    if not guard.is_file():
        return {"check": "prompt_assembly_b6", "status": "fail",
                "message": f"守卫缺失: {guard.relative_to(root)}"}

    reasons = []
    detail: Dict = {}

    try:
        g = _sp.run([_sys.executable, str(guard), "--fast"], cwd=str(root),
                     capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=90)
        detail["guard_rc"] = g.returncode
        if g.returncode != 0:
            bad = [l.strip()[:120] for l in (g.stdout or "").splitlines() if l.strip().startswith("❌")]
            reasons.append("装配一致性快检判红")
            detail["guard_failures"] = bad[:6]
    except Exception as e:
        reasons.append(f"守卫执行异常: {type(e).__name__}: {e}")
        detail["guard_rc"] = None

    if installer.is_file():
        try:
            c = _sp.run([_sys.executable, str(installer), "--check"], cwd=str(root),
                        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
            detail["hooks_rc"] = c.returncode
            if c.returncode != 0:
                drift = [l.strip()[:110] for l in (c.stdout or "").splitlines() if "漂移" in l]
                reasons.append("Git 钩子漂移：.githooks 新加的检查不会生效")
                detail["hooks_drift"] = drift[:5]
        except Exception as e:
            reasons.append(f"钩子漂移自检异常: {type(e).__name__}: {e}")
    else:
        reasons.append(f"钩子安装器缺失: {installer.relative_to(root)}")

    if reasons:
        return {"check": "prompt_assembly_b6", "status": "fail",
                "message": "；".join(reasons), "detail": detail}
    return {"check": "prompt_assembly_b6", "status": "pass", "detail": detail}


def check_agent_sovereignty(policy: Dict) -> Dict:
    """主权专项巡检：验证主权断言、回归测试与可检索性。"""
    if not SOVEREIGNTY_SPEC.exists():
        return {
            "check": "agent_sovereignty",
            "status": "fail",
            "detail": "主权验收规范文档缺失",
        }

    verbose = bool(os.environ.get("SIQQIS_GOVERNANCE_HEALTH_PROGRESS"))
    passed_steps, failures, step_results = _run_governance_subprocess_steps(
        check_name="agent_sovereignty",
        commands=_agent_sovereignty_commands(),
        verbose=verbose,
    )

    if failures:
        return {
            "check": "agent_sovereignty",
            "status": "fail",
            "detail": f"主权巡检失败 {len(failures)} 项",
            "passed_steps": passed_steps,
            "failures": failures[:5],
            "step_results": step_results,
            "spec": _display_path(SOVEREIGNTY_SPEC),
        }

    return {
        "check": "agent_sovereignty",
        "status": "pass",
        "detail": "主权断言、专项回归、可检索性全部通过",
        "passed_steps": passed_steps,
        "step_results": step_results,
        "spec": _display_path(SOVEREIGNTY_SPEC),
    }


def check_agent_sovereignty_quick(policy: Dict) -> Dict:
    """Quick-mode sovereignty probe.

    Full sovereignty verification runs pytest/search subprocesses and can take
    minutes on busy worktrees. Quick health must stay bounded and observable, so
    it checks the SSOT presence and leaves full regression to full mode.
    """
    if not SOVEREIGNTY_SPEC.exists():
        return {
            "check": "agent_sovereignty",
            "status": "fail",
            "detail": "主权验收规范文档缺失",
            "quick_probe": True,
        }
    return {
        "check": "agent_sovereignty",
        "status": "pass",
        "detail": "quick 主权探针通过；完整专项回归留给 full 模式",
        "quick_probe": True,
        "spec": _display_path(SOVEREIGNTY_SPEC),
    }


# =============================================================
# 辅助
# =============================================================


def check_monitoring_blind_spots(policy: dict) -> dict:
    """R1节点注册契约：检测 genome 中 health=None 的节点（监控盲区）。

    通过调用运行中的服务 /api/siqqis/genome 获取实时 blind 标记，
    避免在命令行上下文中直接导入 API 模块引起路径/数据不一致。
    """
    try:
        # 2026-09-06 评分体检（ADR-0376）：本检查原先探 http://localhost:8000/api/siqqis/genome
        # ——8000 端口已退役（ADR-0195 + pre-commit 硬门禁），而母仓管理面在 8888，
        # 导致该检查永远 OSError → status=skip → 【本来应该拓监控盲区的检查自己瞎了】。
        # 正解：不再走 HTTP，改进程内直调 genome（PATROL-12 已示范同进程路径）。
        genome = build_capability_genome()
        nodes = genome.get("nodes", []) or []
        # out_of_scope（器官不在母仓形态）不算监控盲区；只有「在形却无探针」才是盲区。
        blind_nodes = [
            str(n.get("id"))
            for n in nodes
            if isinstance(n, dict) and n.get("blind") and not n.get("out_of_scope")
        ]
        out_of_scope_nodes = [str(n.get("id")) for n in nodes if isinstance(n, dict) and n.get("out_of_scope")]
        threshold = policy.get("rules", {}).get("monitoring_blind_spots", {}).get("warn_threshold", 5)
        status = "fail" if len(blind_nodes) > threshold else "pass"
        return {
            "check": "monitoring_blind_spots",
            "status": status,
            "blind_count": len(blind_nodes),
            "blind_nodes": blind_nodes,
            "out_of_scope_count": len(out_of_scope_nodes),
            "out_of_scope_nodes": out_of_scope_nodes,
            "threshold": threshold,
            "source": "in-process build_capability_genome",
            "message": (
                f"{len(blind_nodes)} 个在形节点缺少健康探针（阈值 {threshold}）"
                if blind_nodes
                else "所有在形节点均有健康探针"
            ),
        }
    except Exception as e:
        return {"check": "monitoring_blind_spots", "status": "error", "message": str(e)[:100]}


def compute_governance_score(results: List[Dict]) -> int:
    """根据检查结果计算治理健康评分（0~100）。pass=1, warn=0.5, fail=0, skip=不计入。"""
    if not results:
        return 0
    scored = [r for r in results if r.get("status") != "skip"]
    total = len(scored)
    if total == 0:
        return 0
    score = 0.0
    for r in scored:
        st = r.get("status", "fail")
        if st == "pass":
            score += 1.0
        elif st == "warn":
            score += 0.5
    return round(score / total * 100)


def check_uncommitted_changes_quick(policy: Dict) -> Dict:
    """ADR-0402 U3 形态门：uncommitted_changes 需 git subprocess，与 quick 禁 subprocess 形态不符。

    旧实现标 quick_safe=true 却在 quick 里调 subprocess → 恒 error（等于没跑还拉低分）。
    正解：quick 报 skip（不计入分母）+ 明示形态原因，完整 git 度量留给 full。不兜底不冒充。
    """
    return {
        "check": "uncommitted_changes",
        "status": "skip",
        "skip_kind": "not_applicable",
        "detail": "quick 形态不符：需 git subprocess，留给 full 模式",
        "quick_probe": True,
    }


def classify_yellow_lights(results: List[Dict[str, Any]]) -> Dict[str, Any]:
    """
    将 warn 分为阻断型与观察型，避免非阻断黄灯持续抢占主线。
    """
    blocking_warn_checks = {
        "log_health",
        "db_health",
        "agent_sovereignty",
        "chain_execution_stability",
        "monitoring_blind_spots",
        "cross_chain_bridge",
        "nine_chain_scores",
        "state_file_split",
    }
    blocking: List[Dict[str, Any]] = []
    observational: List[Dict[str, Any]] = []

    for item in results:
        if item.get("status") != "warn":
            continue
        row = {
            "check": item.get("check"),
            "message": item.get("message", ""),
        }
        if item.get("check") in blocking_warn_checks:
            blocking.append(row)
        else:
            observational.append(row)

    return {
        "blocking_count": len(blocking),
        "observational_count": len(observational),
        "blocking": blocking[:8],
        "observational": observational[:12],
        "strategy": ("blocking_first" if blocking else "observation_only"),
    }


# =============================================================
# GOV-711: manifest 与 711 能力覆盖检查
# =============================================================


def check_manifest_711(policy: Dict) -> Dict:
    """检查核心模块 manifest 覆盖率和 711 能力完整性。"""
    import glob as _glob
    import ast as _ast

    core_modules = ["database", "agents", "pipeline", "api", "core", "quality_control", "services", "utils"]
    required_711 = [
        "self_describe",
        "self_verify",
        "self_diagnose",
        "self_heal",
        "self_evolve",
        "self_organize",
        "self_program",
        "human_in_loop",
        "party_guidance",
    ]

    # 扫描已有 manifest
    existing = set()
    manifest_data = {}
    for pattern in ["**/manifest.py"]:
        for mf in _glob.glob(pattern, recursive=True):
            mod_dir = os.path.dirname(mf).replace("\\", "/")
            existing.add(mod_dir)
            try:
                with open(mf, "r", encoding="utf-8") as f:
                    tree = _ast.parse(f.read())
                for node in _ast.walk(tree):
                    if isinstance(node, _ast.Assign):
                        for t in node.targets:
                            if isinstance(t, _ast.Name) and t.id == "MANIFEST":
                                manifest_data[mod_dir] = _ast.literal_eval(node.value)
            except Exception:
                pass

    missing = [m for m in core_modules if m not in existing]
    covered = [m for m in core_modules if m in existing]

    # 711 能力统计
    total_711_score = 0
    total_711_max = 0
    violations = []
    for mod, data in manifest_data.items():
        caps = data.get("capabilities_711", {})
        score = sum(1 for k in required_711 if caps.get(k) is True)
        total_711_score += score
        total_711_max += len(required_711)
        if not caps.get("human_in_loop"):
            violations.append({"module": mod, "issue": "human_in_loop=False"})

    coverage_pct = round(len(covered) / len(core_modules) * 100) if core_modules else 0
    ok = coverage_pct >= 50  # 当前阈值：50% 覆盖即通过

    return {
        "check": "manifest_711",
        "status": "pass" if ok else "fail",
        "manifest_coverage": f"{len(covered)}/{len(core_modules)} ({coverage_pct}%)",
        "missing_modules": missing,
        "covered_modules": covered,
        "capabilities_score": f"{total_711_score}/{total_711_max}" if total_711_max else "N/A",
        "violations": violations,
    }


def check_711_maturity_score(policy: Dict) -> Dict:
    """SIQQIS_CORE-711-1: 运行 711 成熟度评分，集成到治理健康检查。"""
    try:
        import subprocess as _sp

        _sp.run(
            [sys.executable, str(BASE_DIR / "scripts" / "calc_711_maturity.py"), "--json"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
            cwd=str(BASE_DIR),
            creationflags=_NO_WINDOW,
        )
        score_file = DATA_ROOT / "governance" / "711_maturity_scores.json"
        if score_file.exists():
            data = json.loads(score_file.read_text(encoding="utf-8"))
            avg = data.get("average_percentage", 0)
            ok = avg >= 50  # 平均成熟度 ≥50% 即通过
            return {
                "check": "711_maturity_score",
                "status": "pass" if ok else "fail",
                "average_pct": avg,
                "module_count": data.get("module_count", 0),
                "rating_distribution": data.get("rating_distribution", {}),
            }
        else:
            return {"check": "711_maturity_score", "status": "error", "detail": "score file not generated"}
    except Exception as e:
        return {"check": "711_maturity_score", "status": "error", "detail": str(e)[:200]}


def check_decoupling_metrics(policy: Dict) -> Dict:
    """SIQQIS_CORE-711-2: 运行解耦度量检查，作为 711 评分的补充维度。"""
    try:
        import subprocess as _sp

        _sp.run(
            [sys.executable, str(BASE_DIR / "scripts" / "governance" / "check_decoupling_metrics.py")],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
            cwd=str(BASE_DIR),
            creationflags=_NO_WINDOW,
        )
        metrics_file = DATA_ROOT / "governance" / "decoupling_metrics.json"
        if metrics_file.exists():
            data = json.loads(metrics_file.read_text(encoding="utf-8"))
            score = data.get("overall_decoupling_score", 0)
            ok = score >= 60  # 综合解耦分 ≥60 即通过
            m = data.get("metrics", {})
            return {
                "check": "decoupling_metrics",
                "status": "pass" if ok else "fail",
                "overall_score": score,
                "contract_coverage": m.get("contract_coverage", {}).get("score", 0),
                "reverse_deps_violations": m.get("reverse_dependencies", {}).get("violations", 0),
                "file_compliance": m.get("file_compliance", {}).get("score", 0),
                "facade_coverage": m.get("facade_coverage", {}).get("score", 0),
                "mcp_coverage": m.get("mcp_coverage", {}).get("score", 0),
            }
        else:
            return {"check": "decoupling_metrics", "status": "error", "detail": "metrics file not generated"}
    except Exception as e:
        return {"check": "decoupling_metrics", "status": "error", "detail": str(e)[:200]}


# W3 链路维度检查：check_chain_completeness / check_chain_continuity
# 实现见 governance_health_chain_checks.py




def check_pitfall_coverage(policy: Dict) -> Dict:
    """SIQQIS_CORE-MANIFEST-3: 检查各模块 manifest 的 pitfall 知识库覆盖率。"""
    import glob as _glob
    import ast as _ast

    core_modules = ["database", "agents", "pipeline", "api", "core", "quality_control", "services", "utils"]
    with_pitfalls = 0
    total_pitfalls = 0
    empty_modules = []

    for mod in core_modules:
        mf = os.path.join(str(BASE_DIR), mod, "manifest.py")
        if not os.path.exists(mf):
            continue
        try:
            with open(mf, "r", encoding="utf-8") as f:
                tree = _ast.parse(f.read())
            for node in _ast.walk(tree):
                if isinstance(node, _ast.Assign):
                    for t in node.targets:
                        if isinstance(t, _ast.Name) and t.id == "MANIFEST":
                            data = _ast.literal_eval(node.value)
                            gov = data.get("governance", {})
                            pitfalls = gov.get("known_pitfalls", [])
                            total_pitfalls += len(pitfalls)
                            if pitfalls:
                                with_pitfalls += 1
                            else:
                                empty_modules.append(mod)
        except Exception:
            empty_modules.append(mod)

    coverage_pct = round(with_pitfalls / len(core_modules) * 100) if core_modules else 0
    ok = coverage_pct >= 50  # 50% 模块有 pitfall 即通过
    return {
        "check": "pitfall_coverage",
        "status": "pass" if ok else "fail",
        "coverage": f"{with_pitfalls}/{len(core_modules)} ({coverage_pct}%)",
        "total_pitfalls": total_pitfalls,
        "empty_modules": empty_modules,
    }


# =============================================================
# Wave 43.5: 反馈系统 + 规则版本 + 规则冲突
# =============================================================


def check_feedback_system(policy: Dict) -> Dict:
    """检查反馈系统是否正常运行。"""
    try:
        from siqqis_core.data_service import SiqqisCoreDataService

        svc = SiqqisCoreDataService()
        stats = svc.get_feedback_stats(days=1)
        total = stats.get("total", 0)
        detail = f"24h 内 {total} 条反馈"
        if total == 0:
            detail += "（无新反馈，可能断连但不扣分）"
        return {
            "check": "feedback_system",
            "status": "pass",
            "detail": detail,
            "total_24h": total,
        }
    except Exception as e:
        return {
            "check": "feedback_system",
            "status": "fail",
            "detail": f"反馈系统不可用: {str(e)[:120]}",
        }


def check_rule_versions(policy: Dict) -> Dict:
    """检查规则文件版本标记覆盖率。

    .mdc 规则须使用与 proposal_workflow 一致的 HTML 注释：
    `<!-- RULE_VERSION:x.y.z -->`（YAML 行 RULE_VERSION 已弃用）。
    """
    import re

    rules_dir = BASE_DIR / ".cursor" / "rules"
    skills_dir = BASE_DIR / ".cursor" / "skills"

    mdc_total = 0
    mdc_covered = 0
    skill_total = 0
    skill_covered = 0

    # 与 siqqis_core/src/siqqis_core/scripts/proposal_workflow.py _RULE_VERSION_RE 对齐
    mdc_rule_version_html = re.compile(r"<!--\s*RULE_VERSION:[\d.]+\s*-->")
    skill_version_pat = re.compile(r'version\s*:\s*["\']?[\d.]+["\']?', re.I)

    if rules_dir.exists():
        for f in rules_dir.glob("*.mdc"):
            mdc_total += 1
            try:
                text = f.read_text(encoding="utf-8", errors="replace")[:2000]
                if mdc_rule_version_html.search(text):
                    mdc_covered += 1
            except OSError:
                pass

    if skills_dir.exists():
        for skill_dir in skills_dir.iterdir():
            if not skill_dir.is_dir():
                continue
            skill_md = skill_dir / "SKILL.md"
            if skill_md.exists():
                skill_total += 1
                try:
                    text = skill_md.read_text(encoding="utf-8", errors="replace")[:800]
                    if skill_version_pat.search(text):
                        skill_covered += 1
                except OSError:
                    pass

    total = mdc_total + skill_total
    covered = mdc_covered + skill_covered
    pct = round(covered / total * 100, 1) if total > 0 else 100
    status = "pass" if pct >= 100 else "warn"

    return {
        "check": "rule_versions",
        "status": status,
        "detail": f"mdc {mdc_covered}/{mdc_total}, skill {skill_covered}/{skill_total}",
        "coverage_pct": pct,
    }


# 2026-09-07 母/业务仓分域：曾在此处的 check_node_doc_coverage / check_pin_registry
# 已删除——两项监测的对象（data/node_registry.json 与 agents/agent_registry 引脚集）
# 属业务仓 OneTake VACE 生产智能体（135 个分镜/角色/配音/合成等原子节点），
# 不属 SIQQIS_CORE 母仓系统智能体。内核反向 import 业务注册器会污染 daemon 启动日志且
# 将业务面新鲜度混入母仓治理分，因此从 52 项全检中移除。如业务仓需自行 SSOT 回归，
# 请在 OneTake 仓内开展，不回流母仓。


def check_nine_chain_scores(policy: dict) -> dict:
    """检查九链（intelligence/trust/cognitive/governance/evolution/business/observable/dev/infra）健康分数。

    数据来源：与 /api/siqqis/evolution/history 同源（进程内 genome + evolution_history_metrics_from_genome）。

    2026-09-06 评分体检（ADR-0376）三态判型落地：
      - 真低分（在形且有数据、分数 < 阈值）→ weak_chains → fail
      - 断供 / 全器官不在形（score=None）→ na_chains → fail（缺数据要响，不得沉默也不得给高分）
      - 覆盖不足（有分但「在形有数」成员占比 < min_representative_coverage）→ warn
    注意：`warn_threshold` 本身未动（仍为策略卡里的 60）——改的是「什幺样本不该拿一个代表分数」。
    """
    nine_rule = policy.get("rules", {}).get("nine_chain_scores", {}) or {}
    threshold = nine_rule.get("warn_threshold", 60)
    exempt = set(str(x) for x in (nine_rule.get("exempt_chains") or []) if x)
    try:
        min_cov = float(nine_rule.get("min_representative_coverage", 0.5) or 0)
    except (TypeError, ValueError):
        min_cov = 0.5
    try:
        genome = build_capability_genome()
        chain_maturity = evolution_history_metrics_from_genome(genome)["chain_maturity"]
        weak_chains: List[Dict] = []
        na_chains: List[Dict] = []
        low_cov_chains: List[Dict] = []
        representative = 0
        for chain_name, chain_data in chain_maturity.items():
            if not isinstance(chain_data, dict):
                continue
            if chain_name in exempt:
                continue
            score = chain_data.get("score")
            cov = chain_data.get("coverage")
            entry = {
                "chain": chain_name,
                "score": score,
                "coverage": cov,
                "n_scored": chain_data.get("n_scored"),
                "n_members": chain_data.get("n_members"),
                "n_out_of_scope": chain_data.get("n_out_of_scope"),
                "n_blind": chain_data.get("n_blind"),
            }
            if score is None:
                entry["reason"] = str(chain_data.get("na_reason") or chain_data.get("alert") or "无实数据")
                na_chains.append(entry)
                continue
            if isinstance(cov, (int, float)) and cov < min_cov:
                entry["reason"] = f"在形器官得数率 {cov:.0%} < {min_cov:.0%}（分数不具代表性）"
                low_cov_chains.append(entry)
                continue
            representative += 1
            if score < threshold:
                weak_chains.append(entry)

        parts: List[str] = []
        if weak_chains:
            parts.append(
                f"{len(weak_chains)} chains below {threshold}%: "
                + ", ".join(f"{c['chain']}={c['score']}" for c in weak_chains[:3])
            )
        if na_chains:
            parts.append("断供/不在形: " + ", ".join(f"{c['chain']}({c.get('n_scored')}/{c.get('n_members')})" for c in na_chains[:3]))
        if low_cov_chains:
            parts.append(
                "覆盖不足不代表: "
                + ", ".join(
                    f"{c['chain']}={c['score']}(cov {c['coverage']:.0%})" if isinstance(c.get("coverage"), (int, float)) else f"{c['chain']}"
                    for c in low_cov_chains[:3]
                )
            )

        if weak_chains or na_chains:
            return {
                "check": "nine_chain_scores",
                "status": "fail",
                "threshold": threshold,
                "weak_chains": weak_chains,
                "na_chains": na_chains,
                "low_coverage_chains": low_cov_chains,
                "message": "; ".join(parts)[:300],
            }
        if low_cov_chains:
            return {
                "check": "nine_chain_scores",
                "status": "warn",
                "threshold": threshold,
                "weak_chains": [],
                "na_chains": [],
                "low_coverage_chains": low_cov_chains,
                "message": "; ".join(parts)[:300],
            }
        return {
            "check": "nine_chain_scores",
            "status": "pass",
            "threshold": threshold,
            "chain_count": representative,
            "weak_chains": [],
            "na_chains": [],
            "low_coverage_chains": [],
        }
    except Exception as e:
        return {"check": "nine_chain_scores", "status": "error", "message": str(e)[:100]}


_PENDING_NODE_STATUSES = ("vision", "planned")


def _is_pending_node(node: dict) -> bool:
    """ADR-0408 A2：未建成的节点（vision/planned）不算"坏了"——桥判 pending，不判 fail。"""
    return str((node or {}).get("status") or "").strip().lower() in _PENDING_NODE_STATUSES


def check_cross_chain_bridge_health(policy: dict) -> dict:
    """检查跨链桥（genome cross_links）健康度。

    数据来源：进程内 build_capability_genome；评分与 siqqis_core bridge_health_score 一致。
    """
    threshold = policy.get("rules", {}).get("cross_chain_bridge", {}).get("warn_threshold", 60)
    try:
        data = build_capability_genome()

        nodes = data.get("nodes", [])
        links = data.get("links", [])
        node_map = {n["id"]: n for n in nodes if isinstance(n, dict) and n.get("id")}

        cross_links = [l for l in links if isinstance(l, dict) and l.get("cross")]
        weak_bridges = []
        skipped_bridges = []
        for link in cross_links:
            src = link.get("source", "")
            tgt = link.get("target", "")
            src_node = node_map.get(src) or {}
            tgt_node = node_map.get(tgt) or {}
            h_src = src_node.get("health")
            h_tgt = tgt_node.get("health")
            # 2026-09-06 评分体检（ADR-0376）：旧版只判 health is None，但 genome 组装期
            # 已把 None 熘成 0.5 → 该保护从未触发（skipped_bridges 恒空、死码）。
            # 现 genome 真保留 None，同时补上「器官不在母仓形态」的跳判依据。
            if src_node.get("out_of_scope") or tgt_node.get("out_of_scope"):
                _who = src if src_node.get("out_of_scope") else tgt
                skipped_bridges.append(
                    {"bridge": f"{src}→{tgt}", "skipped": True, "reason": "out_of_scope", "node": _who}
                )
                continue
            # ADR-0408 A2：一端是 vision/planned（未建成）→ pending_integration，不判 fail。
            _pending_id = src if _is_pending_node(src_node) else (tgt if _is_pending_node(tgt_node) else "")
            if _pending_id:
                skipped_bridges.append(
                    {
                        "bridge": f"{src}→{tgt}",
                        "skipped": True,
                        "reason": "pending_integration",
                        "node": _pending_id,
                    }
                )
                continue
            if h_src is None or h_tgt is None:
                skipped_bridges.append(
                    {
                        "bridge": f"{src}→{tgt}",
                        "skipped": True,
                        "reason": "pending_integration",
                    }
                )
                continue
            health = bridge_health_score(link, src_node, tgt_node)
            if health < threshold:
                name = f"{src}→{tgt}"
                weak_bridges.append({"bridge": name, "health": health})

        if weak_bridges:
            return {
                "check": "cross_chain_bridge",
                "status": "fail",
                "threshold": threshold,
                "weak_bridges": weak_bridges,
                "skipped_bridges": skipped_bridges,
                "message": f"{len(weak_bridges)} bridges below {threshold}%",
            }
        return {
            "check": "cross_chain_bridge",
            "status": "pass",
            "threshold": threshold,
            "bridge_count": len(cross_links),
            "skipped_bridges": skipped_bridges,
        }
    except Exception as e:
        return {"check": "cross_chain_bridge", "status": "error", "message": str(e)[:100]}


def _check_dimension(path_or_dir, is_dir: bool, fresh_hours: float, max_mb: float = 50) -> dict:
    """单维度 4 指标：exists, fresh, size, format。"""
    result = {"exists": False, "fresh": False, "size": "n/a", "format": "n/a"}
    now = time.time()

    if not path_or_dir.exists():
        return result
    result["exists"] = True

    if is_dir:
        files = [f for f in path_or_dir.rglob("*") if f.is_file()] if path_or_dir.is_dir() else []
        result["size"] = "ok" if files else "empty"
        latest_mtime = max((f.stat().st_mtime for f in files), default=0)
        result["fresh"] = (now - latest_mtime) / 3600 <= fresh_hours if latest_mtime else False
        result["format"] = "dir"
        return result

    stat = path_or_dir.stat()
    result["size"] = (
        "ok" if 0 < stat.st_size <= max_mb * 1024 * 1024 else ("empty" if stat.st_size == 0 else "oversized")
    )
    result["fresh"] = (now - stat.st_mtime) / 3600 <= fresh_hours

    if path_or_dir.suffix in (".json", ".jsonl"):
        try:
            text = path_or_dir.read_text(encoding="utf-8")
            if path_or_dir.suffix == ".json":
                json.loads(text)
            else:
                for line in text.strip().splitlines()[:3]:
                    if line.strip():
                        json.loads(line)
            result["format"] = "ok"
        except Exception:
            result["format"] = "parse_error"
    else:
        result["format"] = "skip"
    return result


def check_memory_bus_health() -> dict:
    return _runtime_check_memory_bus_health(BASE_DIR, _check_dimension)


def check_execution_stability_health(policy: Dict) -> Dict:
    return _runtime_check_execution_stability_health(
        policy,
        base_dir=BASE_DIR,
        embodied_rollout_rule=_embodied_rollout_rule,
        extract_embodied_posture=_extract_embodied_posture,
        missing_embodied_fields=_missing_embodied_fields,
        recent_feedback_count=_recent_feedback_count,
        compress_embodied_rollout_view=_compress_embodied_rollout_view,
    )


def check_host_sandbox_health(policy: Dict) -> Dict:
    """ADR-0389 · 宿主(Codex Windows)沙箱 helper 健康（warning 级，纯观测）。

    判据单一真源：Codex 日志库近窗 ERROR "setup refresh had errors"
    （实证修正：setup_error.json 不可靠，见
    docs/platform/POSTMORTEM_CODEX_SANDBOX_HELPER_SETUP_REFRESH_20260919.md）。
    非 Codex 宿主 / 无日志库 → skip（不误伤他宿主）。
    """
    import os as _os
    from pathlib import Path as _P

    home = _os.environ.get("CODEX_HOME") or _os.path.expanduser("~/.codex")
    if not _P(home).is_dir():
        return {"check": "host_sandbox_health", "status": "skip", "skip_kind": "not_applicable",
                "message": "非 Codex 宿主，不适用"}
    import importlib.util as _iu
    _spec = _iu.spec_from_file_location(
        "health_probes", BASE_DIR / "scripts" / "agent" / "health_probes.py")
    _mod = _iu.module_from_spec(_spec)
    try:
        _spec.loader.exec_module(_mod)
        healthy = _mod.probe_codex_sandbox_health(codex_home=home)
    except Exception as exc:
        return {"check": "host_sandbox_health", "status": "skip", "skip_kind": "missing",
                "message": f"探针不可用: {exc}"}
    if healthy is None:
        return {"check": "host_sandbox_health", "status": "skip", "skip_kind": "missing",
                "message": "宿主沙箱证据不足（UNKNOWN）：日志缺失、不可读或探针异常"}
    if healthy is True:
        return {"check": "host_sandbox_health", "status": "pass",
                "message": "宿主沙箱 helper 正常"}
    if healthy is False:
        return {"check": "host_sandbox_health", "status": "warn",
                "message": "宿主(Codex)沙箱 helper 近窗故障：exec/hook 子进程可能不可用（setup refresh had errors）"}
    return {"check": "host_sandbox_health", "status": "skip", "skip_kind": "missing",
            "message": f"宿主沙箱探针返回非布尔值（UNKNOWN）: {type(healthy).__name__}"}


def _has_actionable_execution_drift(pkt: Dict[str, Any]) -> bool:
    return _runtime_has_actionable_execution_drift(pkt)


def _load_recent_execution_stability_records(limit: int = 10) -> Tuple[List[Dict[str, Any]], str]:
    return _runtime_load_recent_execution_stability_records(BASE_DIR, limit=limit)


def check_thinking_audit(policy: Dict) -> Dict:
    return _runtime_check_thinking_audit(policy)


def check_runtime_contract(policy: Dict) -> Dict:
    return _runtime_check_runtime_contract(policy)


def check_supervision_alerts_stream(policy: Dict) -> Dict:
    """
    长短链 S6 / 獬豸：督查告警 JSONL 流存在性与近 7 日条数（只读，不创建文件）。
    缺失时 warn，引导运行 scripts/governance/ensure_supervision_alerts_stream.py。
    """
    path = RESULTS_DIR / "supervision_alerts.jsonl"
    if not path.exists():
        return {
            "check": "supervision_alerts_stream",
            "status": "warn",
            "message": "supervision_alerts.jsonl 缺失；运行 python scripts/governance/ensure_supervision_alerts_stream.py",
            "path": _display_path(path),
            "lines_total": 0,
            "lines_7d": 0,
        }
    try:
        raw = path.read_text(encoding="utf-8", errors="replace")
        lines = [ln.strip() for ln in raw.splitlines() if ln.strip()]
        cutoff = datetime.now(timezone.utc) - timedelta(days=7)
        recent = 0
        for ln in lines:
            try:
                obj = json.loads(ln)
            except json.JSONDecodeError:
                continue
            ts = _parse_iso_utc(obj.get("ts"))
            if ts and ts >= cutoff:
                recent += 1
        return {
            "check": "supervision_alerts_stream",
            "status": "pass",
            "message": f"lines={len(lines)} recent_7d={recent}",
            "path": _display_path(path),
            "lines_total": len(lines),
            "lines_7d": recent,
        }
    except OSError as exc:
        return {
            "check": "supervision_alerts_stream",
            "status": "error",
            "message": str(exc)[:120],
            "path": _display_path(path),
            "lines_total": 0,
            "lines_7d": 0,
        }


def check_governance_telemetry_freshness(policy: Dict) -> Dict:
    """
    长短链可计量：thinking_quality.json / cursor_health.json 的 last_updated 是否过旧。
    仅 warn，避免无 return 工作流时评分断崖式 fail。
    """
    rules = (policy.get("rules") or {}).get("governance_telemetry") or {}
    max_age_days = int(rules.get("max_age_days", 21) or 21)
    now = datetime.now(timezone.utc)
    files = {
        "thinking_quality": RESULTS_DIR / "thinking_quality.json",
        "cursor_health": RESULTS_DIR / "cursor_health.json",
    }
    stale: List[str] = []
    missing: List[str] = []
    worst_days = 0.0
    for name, fpath in files.items():
        if not fpath.exists():
            missing.append(name)
            continue
        try:
            data = json.loads(fpath.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            stale.append(f"{name}(unreadable)")
            continue
        lu = _parse_iso_utc(data.get("last_updated"))
        if not lu:
            stale.append(f"{name}(no_last_updated)")
            continue
        days = (now - lu).total_seconds() / 86400.0
        worst_days = max(worst_days, days)
        if days > max_age_days:
            stale.append(f"{name}({int(days)}d)")

    if missing:
        status = "warn"
        msg = f"缺失: {','.join(missing)}；质检钩子未落盘或目录未初始化"
    elif stale:
        status = "warn"
        msg = f"last_updated 过旧或异常: {'; '.join(stale)}"
    else:
        status = "pass"
        msg = f"telemetry fresh (worst ~{worst_days:.0f}d under {max_age_days}d)"

    return {
        "check": "governance_telemetry_freshness",
        "status": status,
        "message": msg,
        "max_age_days": max_age_days,
        "worst_age_days": round(worst_days, 2),
        "missing": missing,
        "stale": stale,
    }


def _state_file_split_candidates() -> tuple[Path, Optional[Path]]:
    """返回 (local_anchor, env_path_or_None) —— 用于 state.json 分裂体检。

    解析规则（与 `agent_inbox_utils.resolve_newest_system_state_path` 同构）:
      - local_anchor: 固定 BASE_DIR / data / agent_inbox / system_state.json（不走 env）
      - env_path   : 走 get_agent_inbox_root() / system_state.json
      - 若 env 解析失败或与 local 重合（env 未 set），env_path = None，代表"无分裂可测"
    """
    local = BASE_DIR / "data" / "agent_inbox" / "system_state.json"
    try:
        from utils.storage_roots import get_agent_inbox_root

        env_p = get_agent_inbox_root() / "system_state.json"
        try:
            if env_p.resolve() == local.resolve():
                return local, None
        except OSError:
            if str(env_p) == str(local):
                return local, None
        return local, env_p
    except Exception:
        return local, None


def check_state_file_split(policy: Dict) -> Dict:
    """监测本地 vs env 驱动两份 system_state.json 的 updated_at 分裂程度。

    背景（2026-04-19 daemon 重启销账期间浮面 · EXP-GOV-010 同族）:
      主服务/daemon 进程的 SIQQIS_DATA_PATH env 可能不同步 —— 写入端分别落在本地和 NAS，
      两份文件会渐行渐远。read_system_state_newest() 虽已做读侧 mtime 择新，
      但 writer 继续分叉会让 "旧的那份" 越来越陈旧，给后期 daemon 切换回 env
      遗留"突然回退到几小时前状态"的隐雷。本检查只在差距 > 阈值时 warn，
      让运维有机会在分裂扩大前触发一次一致化（通常是 env 同步 + 一次全写）。

    策略:
      rules.state_file_split.max_diff_minutes 默认 10 分钟。
    """
    rules = (policy.get("rules") or {}).get("state_file_split") or {}
    max_diff_minutes = int(rules.get("max_diff_minutes", 10) or 10)

    local_path, env_path = _state_file_split_candidates()

    if env_path is None:
        return {
            "check": "state_file_split",
            "status": "pass",
            "message": "env 未分叉（本地锚点==env 路径），state.json 单一写读路径",
            "paths_merged": True,
            "max_diff_minutes": max_diff_minutes,
        }

    local_exists = local_path.exists()
    env_exists = env_path.exists()

    if not local_exists and not env_exists:
        return {
            "check": "state_file_split",
            "status": "pass",
            "message": "两端 state.json 均不存在（冷启动/尚未落盘）",
            "max_diff_minutes": max_diff_minutes,
        }
    if not (local_exists and env_exists):
        return {
            "check": "state_file_split",
            "status": "pass",
            "message": f"只有 {'local' if local_exists else 'env'} 一端存在，无分裂",
            "only_side": "local" if local_exists else "env",
            "max_diff_minutes": max_diff_minutes,
        }

    def _read_updated_at(p: Path):
        try:
            return _parse_iso_utc(json.loads(p.read_text(encoding="utf-8")).get("updated_at"))
        except (OSError, json.JSONDecodeError, ValueError):
            return None

    local_ts = _read_updated_at(local_path)
    env_ts = _read_updated_at(env_path)

    if not local_ts or not env_ts:
        return {
            "check": "state_file_split",
            "status": "warn",
            "message": "两端 updated_at 无法解析，疑似写入破损",
            "local_updated_at_ok": bool(local_ts),
            "env_updated_at_ok": bool(env_ts),
            "max_diff_minutes": max_diff_minutes,
        }

    diff_seconds = abs((local_ts - env_ts).total_seconds())
    diff_minutes = diff_seconds / 60.0

    if diff_minutes > max_diff_minutes:
        status = "warn"
        msg = (
            f"本地 vs env 两份 system_state.json 分裂 {diff_minutes:.1f} 分钟 "
            f"（阈值 {max_diff_minutes} 分钟）· 检查主服务/daemon 进程 SIQQIS_DATA_PATH env 是否同步"
        )
    else:
        status = "pass"
        msg = f"两端 updated_at 对齐（差 {diff_minutes:.1f} 分钟 ≤ {max_diff_minutes} 分钟）"

    return {
        "check": "state_file_split",
        "status": status,
        "message": msg,
        "diff_minutes": round(diff_minutes, 2),
        "max_diff_minutes": max_diff_minutes,
        "local_updated_at": local_ts.isoformat(),
        "env_updated_at": env_ts.isoformat(),
    }


def check_rule_conflicts(policy: Dict) -> Dict:
    return _runtime_check_rule_conflicts(BASE_DIR, _NO_WINDOW)


_DEFAULT_HEALTH_BUDGETS = {
    "quick_total_seconds": 15.0,
    "quick_per_check_seconds": 1.5,
    "full_total_seconds": 120.0,
    "full_per_check_seconds": 30.0,
    "forbid_subprocess_in_quick": True,
    "escape_hatch_env": "SIQQIS_GOVERNANCE_QUICK_ALLOW_HEAVY",
}


def _per_check_budget_seconds(mode: str, budgets: Dict[str, Any]) -> float:
    """按档位取单条检查预算。

    原实现在 full 档也套用 quick 的 1.5s：实测 `declared_path_resolvable` 2.3s、
    `dead_cli_facade` 5.5s、`shared_artifact_sinks` 8.0s 三条**内容判 pass**，
    却因超尺被 `_run_check_with_budget` 降成 warn——拿快检的尺子量深检，
    把「跑得慢」当「有问题」报（同文件 `_FULL_ONLY_CHECKS` 注释已承认这个坑，
    只把它们从 quick 摘出去，没换 full 的尺子）。
    full 档给 30s 上限：真慢到那个量级照样降，慢的信号不消音。
    """
    key = "quick_per_check_seconds" if mode == "quick" else "full_per_check_seconds"
    return float(budgets.get(key) or _DEFAULT_HEALTH_BUDGETS[key])


def _governance_health_budgets(policy: Dict[str, Any]) -> Dict[str, Any]:
    configured = policy.get("governance_health_check", {}).get("budgets", {})
    budgets = dict(_DEFAULT_HEALTH_BUDGETS)
    if isinstance(configured, dict):
        budgets.update(configured)
    for key in (
        "quick_total_seconds",
        "quick_per_check_seconds",
        "full_total_seconds",
        "full_per_check_seconds",
    ):
        try:
            budgets[key] = float(budgets.get(key) or _DEFAULT_HEALTH_BUDGETS[key])
        except Exception:
            budgets[key] = _DEFAULT_HEALTH_BUDGETS[key]
    budgets["forbid_subprocess_in_quick"] = bool(budgets.get("forbid_subprocess_in_quick", True))
    budgets["escape_hatch_env"] = str(budgets.get("escape_hatch_env") or _DEFAULT_HEALTH_BUDGETS["escape_hatch_env"])
    return budgets


def check_orphan_growth(policy: Dict) -> Dict:
    """v2.0 GAP-3: orphan_anchors 增长率告警（>5%/周 = warn）。"""
    try:
        from scripts.governance.orphan_trend_tracker import check_regression
        result = check_regression(threshold_pct=5.0)
    except Exception as exc:
        return {"check": "orphan_growth", "status": "skip", "skip_kind": "missing",
                "detail": f"orphan_trend_tracker import failed: {exc!r}"}
    current = result.get("current")
    if current is None:
        return {"check": "orphan_growth", "status": "skip", "skip_kind": "unmeasured",
                "detail": "manifest 不可读或无趋势数据"}
    if result["regressed"]:
        return {"check": "orphan_growth", "status": "warn", "current": current,
                "historical_min": result["historical_min"], "delta": result["delta"],
                "delta_pct": result["delta_pct"], "detail": result["message"]}
    return {"check": "orphan_growth", "status": "pass", "current": current,
            "historical_min": result.get("historical_min"),
            "delta": result.get("delta", 0), "delta_pct": result.get("delta_pct", 0.0),
            "detail": result["message"]}


def check_orphan_classification_freshness(policy: Dict) -> Dict:
    """v2.0 GAP-5: orphan 分类数据老化探针（>30天 = warn）。

    使用 BASE_DIR/data（本地路径）而非 DATA_ROOT（可能指向 NAS），
    与 orphan_classifier.py 写入路径保持一致。
    """
    cls_file = BASE_DIR / "data" / "governance" / "orphan_classification.json"
    if not cls_file.exists():
        return {"check": "orphan_classification_freshness", "status": "warn",
                "detail": "orphan_classification.json 不存在，建议运行: "
                          "python scripts/governance/orphan_classifier.py"}
    mtime = cls_file.stat().st_mtime
    age_days = (time.time() - mtime) / 86400
    threshold_days = 30
    if age_days > threshold_days:
        return {"check": "orphan_classification_freshness", "status": "warn",
                "age_days": round(age_days, 1), "threshold_days": threshold_days,
                "detail": f"orphan 分类数据已 {age_days:.0f} 天未更新，"
                          f"建议运行: python scripts/governance/orphan_classifier.py"}
    return {"check": "orphan_classification_freshness", "status": "pass",
            "age_days": round(age_days, 1),
            "detail": f"orphan 分类数据 {age_days:.0f} 天前更新，新鲜度正常"}


def _run_check_with_budget(
    *,
    name: str,
    fn: Callable[[Dict], Dict],
    policy: Dict,
    budget_seconds: float,
) -> Dict[str, Any]:
    started = time.time()
    try:
        result = fn(policy)
    except Exception as exc:
        result = {
            "check": name,
            "status": "error",
            "detail": f"check raised: {exc!r}"[:200],
        }
    if not isinstance(result, dict):
        result = {"check": name, "status": "error", "detail": "check returned non-dict"}
    result.setdefault("check", name)
    duration_ms = int((time.time() - started) * 1000)
    budget_ms = int(float(budget_seconds) * 1000)
    result["duration_ms"] = duration_ms
    result["budget_ms"] = budget_ms
    if duration_ms > budget_ms:
        result["budget_exceeded"] = True
        result["timed_out"] = True
        result.setdefault("budget_detail", f"duration_ms={duration_ms} > budget_ms={budget_ms}")
        if result.get("status") == "pass":
            result["status"] = "warn"
    else:
        result["budget_exceeded"] = False
    # ── SSOT Fix Anchor 注入（GOVERNANCE_FIX_SSOT_ROUTING.md · T2.1）──
    if name in _FIX_ANCHOR_ROUTING:
        anchor = _FIX_ANCHOR_ROUTING[name]
        result.setdefault("fix_anchor_primary", anchor.get("fix_anchor_primary", ""))
        result.setdefault("fix_anchor_secondary", anchor.get("fix_anchor_secondary", ""))
        result.setdefault("fix_anchor_layer", anchor.get("fix_anchor_layer", ""))
    return result


def check_funnel_memory_efficiency(policy: Dict) -> Dict[str, Any]:
    """漏斗记忆分层效率检查 — 监控 alwaysApply 规则膨胀与 token 效率。

    复用 scripts/experiments/funnel_memory_efficiency.py 的发现逻辑，
    将漏斗三策略效率量化纳入治理健康检查。
    """
    try:
        from scripts.experiments.funnel_memory_efficiency import (
            discover_rules,
            discover_skills,
            _count_tokens,
        )
    except ImportError as exc:
        return {
            "check": "funnel_memory_efficiency",
            "status": "skip",
            "skip_kind": "missing",
            "reason": f"import failed: {exc}",
        }

    rule_cfg = policy.get("rules", {}).get("funnel_memory", {})
    max_always = rule_cfg.get("max_always_apply_rules", 20)
    min_efficiency = rule_cfg.get("min_efficiency_ratio", 0.3)

    rules = discover_rules()
    skills = discover_skills()
    always_rules = [r for r in rules if r["always_apply"]]
    conditional_rules = [r for r in rules if not r["always_apply"]]

    tokenizer = None  # 治理快检不用 tiktoken，走字符估算
    all_content = "\n".join(r["content"] for r in rules) + "\n".join(s["content"] for s in skills)
    always_content = "\n".join(r["content"] for r in always_rules) if always_rules else ""

    tokens_a = _count_tokens(all_content, tokenizer) if all_content else 0
    tokens_c = _count_tokens(always_content, tokenizer) if always_content else 0
    efficiency = round(1 - tokens_c / tokens_a, 3) if tokens_a > 0 else 0

    issues: list[str] = []
    if len(always_rules) > max_always:
        issues.append(f"alwaysApply rules={len(always_rules)} > {max_always}")
    if tokens_a > 0 and tokens_c / tokens_a > 0.7:
        issues.append(f"alwaysApply tokens占比={tokens_c}/{tokens_a} > 70%")
    if efficiency < min_efficiency and tokens_a > 0:
        issues.append(f"funnel效率={efficiency} < {min_efficiency}")

    status = "fail" if len(issues) > 1 else "warn" if issues else "pass"
    return {
        "check": "funnel_memory_efficiency",
        "status": status,
        "rules_total": len(rules),
        "always_apply_count": len(always_rules),
        "conditional_count": len(conditional_rules),
        "skills_total": len(skills),
        "tokens_full_load": tokens_a,
        "tokens_always_only": tokens_c,
        "efficiency_ratio": efficiency,
        "issues": issues,
    }



def _scan_dead_cli_facades(repo_root) -> dict:
    """扫「facade 无 `__main__`，但它转发的 body 有」的死入口（ADR-0380 P3 / §10A.7）。

    判据边界很关键：病形不是"facade 缺 `__main__`"，而是"**它的 body 有 CLI 分支却被
    搬空了**"。实测 44 个薄 facade 里只有 3 个属此病，其余 41 个的 body 本就不可执行 ——
    按前者扫会误伤 41 处，然后守卫要么天天红、要么被调松成橡皮图章。

    走 AST 不走 grep：`__name__` 这个词也会出现在注释和文档里（本函数的注释就是）。
    """
    import ast as _ast
    import subprocess as _sp

    try:
        out = _sp.run(["git", "ls-files", "*.py"], cwd=str(repo_root),
                      capture_output=True, timeout=30)
        files = [x for x in out.stdout.decode("utf-8", "replace").splitlines() if x.strip()]
    except Exception as exc:  # noqa: BLE001
        return {"check": "dead_cli_facade", "status": "error",
                "detail": f"git ls-files failed: {exc!r}"[:180]}

    def _has_main(tree):
        for n in _ast.walk(tree):
            if (isinstance(n, _ast.If) and isinstance(n.test, _ast.Compare)
                    and isinstance(n.test.left, _ast.Name) and n.test.left.id == "__name__"):
                return True
        return False

    def _parse(rel):
        p = repo_root / rel
        try:
            src = p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return None, None
        if len(src.splitlines()) > 40:
            return None, None
        try:
            return _ast.parse(src), src
        except SyntaxError:
            return None, None

    dead, scanned, unparsable = [], 0, []
    for rel in files:
        tree, src = _parse(rel)
        if tree is None:
            if (repo_root / rel).exists():
                try:
                    _ast.parse((repo_root / rel).read_text(encoding="utf-8", errors="replace"))
                except SyntaxError:
                    unparsable.append(rel)
            continue
        stars = [n.module for n in _ast.walk(tree)
                 if isinstance(n, _ast.ImportFrom) and n.module
                 and any(a.name == "*" for a in n.names)]
        if not stars:
            continue
        scanned += 1
        if _has_main(tree):
            continue
        for mod in stars:
            parts = mod.split(".")
            cands = [repo_root.joinpath(*parts) / "_body.py",
                     repo_root.joinpath(*parts[:-1] + [parts[-1] + "_body.py"])]
            hit = None
            for c in cands:
                if not c.exists():
                    continue
                try:
                    if _has_main(_ast.parse(c.read_text(encoding="utf-8", errors="replace"))):
                        hit = c
                        break
                except (OSError, SyntaxError):
                    continue
            if hit:
                dead.append({"facade": rel, "body": str(hit.relative_to(repo_root))})
                break

    if dead:
        return {"check": "dead_cli_facade", "status": "fail",
                "detail": f"{len(dead)} 个 facade 的可执行入口是死的（import * 搬不走 __name__）："
                          + "; ".join(f"{d['facade']}←{d['body']}" for d in dead)[:600],
                "count": len(dead), "scanned_facades": scanned}
    return {"check": "dead_cli_facade", "status": "pass",
            "detail": f"{scanned} 个模式A facade 的 CLI 入口都在位；body 无 __main__ 的不计入",
            "count": 0, "scanned_facades": scanned,
            "unparsable": sorted(unparsable)[:8]}


def check_dead_cli_facade(policy: Dict) -> Dict[str, Any]:
    """52 项全检条目：facade 死入口（ADR-0380 P3）。"""
    del policy
    from pathlib import Path as _P

    root = _P(__file__).resolve().parents[3]
    return _scan_dead_cli_facades(root)


# ── ADR-0380 W4 · 共享产物落盘纪律（多写者必共锁 · SSOT 不断链）────────────────
# 写形态刻意不含裸 ".replace()"：str 也有 replace，会把全仓字符串替换都判成写者；
# 只认 os./shutil. 前缀的双参目的地位（原子重命名是该产物的真写形态）。
_SINK_WRITE_METHODS = {"write_text", "write_bytes"}
_SINK_WRITE_HELPERS = {"atomic_write_json", "atomic_write_bytes"}
_SINK_ATOMIC_MODULE_NAMES = {"os", "shutil", "pathlib"}
_SINK_ATOMIC_RENAME_TO = {"replace", "rename", "move", "copy", "copyfile"}
_SINK_OPEN_WRITE_MODES = "wax"
# 预筛集：_sink_write_kind 能认的全部形态名（少一个就会静默漏写者）
_SINK_WRITE_NAMES = frozenset(_SINK_WRITE_METHODS) | frozenset(_SINK_WRITE_HELPERS) \
    | frozenset(_SINK_ATOMIC_RENAME_TO) | frozenset({"open"})


def _sink_denotes(node, aliases, basename):
    """该表达式是否**指称**目标产物（名字相等或直接字面量，不做子串猜）。"""
    import ast as _ast

    if node is None:
        return False
    if isinstance(node, _ast.Name) and node.id in aliases:
        return True
    return _sink_has_basename_literal(node, basename)


def _sink_open_writes(n, aliases, basename):
    """`open(<sink>, "w")` / `Path.open(<sink>, mode="a")` —— 旧口径整类不认。

    实测血证：全仓 10+ 个本地 `_write_json(path, ...)` 包装器都是这个形状，
    只认 write_text/atomic_write_json 会让这些产物永远量出「0 写者」。
    """
    import ast as _ast

    if isinstance(n.func, _ast.Name):
        if n.func.id != "open":
            return False
    elif isinstance(n.func, _ast.Attribute):
        if n.func.attr != "open":
            return False
    else:
        return False
    if not n.args:
        return False
    mode = None
    if len(n.args) >= 2 and isinstance(n.args[1], _ast.Constant) \
            and isinstance(n.args[1].value, str):
        mode = n.args[1].value
    for kw in n.keywords or []:
        if kw.arg == "mode" and isinstance(kw.value, _ast.Constant) \
                and isinstance(kw.value.value, str):
            mode = kw.value.value
    if not mode or mode[0] not in _SINK_OPEN_WRITE_MODES:
        return False
    return _sink_denotes(n.args[0], aliases, basename)


def _sink_write_kind(n, aliases, basename):
    """n 是否构成对产物的写；返回产物所在位（-1=接收者，>=0=实参序号），否则 None。"""
    import ast as _ast

    fn = n.func
    if isinstance(fn, _ast.Attribute) and fn.attr in _SINK_WRITE_METHODS:
        return -1 if _sink_denotes(fn.value, aliases, basename) else None
    name = getattr(fn, "attr", None) or (fn.id if isinstance(fn, _ast.Name) else None)
    if not name:
        return None
    if name in _SINK_WRITE_HELPERS:
        return 0 if _sink_denotes(n.args[0] if n.args else None, aliases, basename) else None
    if name in _SINK_ATOMIC_RENAME_TO and len(n.args) >= 2 \
            and isinstance(fn, _ast.Attribute) and isinstance(fn.value, _ast.Name) \
            and fn.value.id in _SINK_ATOMIC_MODULE_NAMES:
        # os.replace(src, dst) / shutil.move(src, dst)：目的地才是被写的那个文件
        return 1 if _sink_denotes(n.args[1], aliases, basename) else None
    if name in ("replace", "rename") and len(n.args) == 1 \
            and isinstance(fn, _ast.Attribute):
        # `Path.rename(dst)` / `Path.replace(dst)`：单参目的地 = 被覆盖方。
        # 刻意要求 len(args)==1：`str.replace(a, b)` 是双参，进不来。
        # （doc_index.json 的真落盘口就是 `_tmp.rename(path)`，旧口径看不见）
        return 0 if _sink_denotes(n.args[0], aliases, basename) else None
    if _sink_open_writes(n, aliases, basename):
        return 0
    return None


def _sink_local_wrappers(tree):
    """本文件内「把入参当路径去写」的函数 → {函数名: {参数序号}}（含包装器间的传递）。

    这是 2026-09-09 实测出的判据假阴性根修：doc_index.json 唯一的落盘口是
    `build_all_indexes_impl/_body.py::_write_json(DOC_INDEX_PATH, ...)`，旧口径量出 0 写者，
    而「0 写者」在当时会被当成 pass —— 看不见被当成不存在（同 P4 病灶）。

    口径边界（诚实声明）：只解析**同文件**函数体；跨文件包装器（如
    `runtime_contract.write_runtime_json(path, ...)`）不在此列，量到 0 由本函数的
    「0 写者一律 fail」规则兜住，不假装清单完整。
    """
    import ast as _ast

    funcs = [x for x in _ast.walk(tree)
             if isinstance(x, (_ast.FunctionDef, _ast.AsyncFunctionDef))]
    out: dict[str, set[int]] = {}
    for _round in range(3):
        grew = False
        for fn in funcs:
            params = [a.arg for a in list(fn.args.posonlyargs) + list(fn.args.args)
                      + list(fn.args.kwonlyargs)]
            got = out.get(fn.name, set())
            for pi, pname in enumerate(params):
                if pi in got:
                    continue
                loc = {pname}
                for m in _ast.walk(fn):
                    if not isinstance(m, _ast.Call):
                        continue
                    if _sink_write_kind(m, loc, None) is not None:
                        got.add(pi)
                        grew = True
                        break
                    tgt = getattr(m.func, "attr", None) or (
                        m.func.id if isinstance(m.func, _ast.Name) else None)
                    wp = out.get(tgt or "")
                    if wp and any(_sink_denotes(m.args[i], loc, None)
                                  for i in wp if i < len(m.args)):
                        got.add(pi)
                        grew = True
                        break
            if got:
                out[fn.name] = got
        if not grew:
            break
    return out


def _sink_tracked_py(root):
    import subprocess as _sp

    out = _sp.run(["git", "ls-files", "-z", "--", "*.py"], capture_output=True,
                  cwd=str(root)).stdout.decode("utf-8", "replace")
    return [x for x in out.split("\0") if x]


def _sink_parse(root, rel):
    import ast as _ast
    import io as _io

    try:
        src = _io.open(root / rel, encoding="utf-8", errors="replace").read().replace("\r\n", "\n")
        return _ast.parse(src), src
    except (SyntaxError, OSError, ValueError):
        return None, ""


def _sink_has_basename_literal(node, basename):
    """表达式里是否直接出现该产物文件名（常量或 f-string 片段）。"""
    import ast as _ast

    if not basename:
        return False
    for c in _ast.walk(node):
        if isinstance(c, _ast.Constant) and isinstance(c.value, str) and basename in c.value:
            return True
        if isinstance(c, _ast.JoinedStr):
            for v in c.values:
                if isinstance(v, _ast.Constant) and isinstance(v.value, str) and basename in v.value:
                    return True
    return False


def _sink_names_in(node):
    """表达式里出现的标识符名集合（结构位，不做子串匹配）。"""
    import ast as _ast

    return {n.id for n in _ast.walk(node) if isinstance(n, _ast.Name)}


def _sink_direct_aliases(tree, basename, module_level_only=False):
    """产物别名的两种口径：

    · module_level_only=True  → 只认模块级赋值（`OUTBOX_FILE = KING_DIR / "..."` 这类常量约定），
      用于**跨文件**传播：测试夹具里的 `fake = tmp / "outbox_to_user.json"` 绝不能升成全局名；
    · module_level_only=False → 允许任意层级，只用于**本文件内**的别名推导。
    """
    import ast as _ast

    names = set()
    body = tree.body if module_level_only else _ast.walk(tree)
    for n in body:
        if isinstance(n, _ast.Assign) and n.value and _sink_has_basename_literal(n.value, basename):
            if isinstance(n.value, (_ast.List, _ast.Tuple, _ast.Set, _ast.Dict)):
                # 「提及清单」（如 _INDEXES_UNDER_GOVERNANCE = ["data/doc_index.json", …]）
                # 不是路径对象，永远不可能成为写者；把它种进跨文件别名宇宙
                # 只会多出假阳与无谓解析（本判据此前一半耗时来自这里）。
                # 真集合走 `_sink_alias_seed` 的 append 规则接住（_targets 就是那条路）。
                continue
            names.update(tg.id for tg in n.targets if isinstance(tg, _ast.Name))
        elif isinstance(n, _ast.AnnAssign) and n.value and isinstance(n.target, _ast.Name) \
                and _sink_has_basename_literal(n.value, basename):
            if isinstance(n.value, (_ast.List, _ast.Tuple, _ast.Set, _ast.Dict)):
                continue
            names.add(n.target.id)
    return names


def _sink_imported_aliases(tree, global_alias):
    """本文件从别处 import 进来的产物常量（daemon/governance.py 就是这个形状）。"""
    import ast as _ast

    got = set()
    for n in _ast.walk(tree):
        if isinstance(n, _ast.ImportFrom):
            for al in n.names:
                nm = al.asname or al.name
                if nm in global_alias:
                    got.add(nm)
    return got


def _sink_own_nodes(scope_node):
    """本作用域自己的节点（不下钻嵌套函数/lambda）——别名证据属于哪一层就在哪层用。"""
    import ast as _ast

    out = []
    stack = [n for n in (getattr(scope_node, "body", []) or [])
             if not isinstance(n, (_ast.FunctionDef, _ast.AsyncFunctionDef, _ast.Lambda))]
    while stack:
        n = stack.pop()
        out.append(n)
        for ch in _ast.iter_child_nodes(n):
            if isinstance(ch, (_ast.FunctionDef, _ast.AsyncFunctionDef, _ast.Lambda)):
                continue
            stack.append(ch)
    return out


def _sink_alias_seed(nodes, basename, known):
    """在一批节点里按**赋值证据**取别名：赋值 / append-extend 集合 / for 目标。

    三条规则都按名字相等传播（不靠变量名猜语义）。
    """
    import ast as _ast

    alias = set()
    for n in nodes:
        if isinstance(n, _ast.Assign) and n.value and _sink_has_basename_literal(n.value, basename):
            alias.update(t.id for t in n.targets if isinstance(t, _ast.Name))
        elif isinstance(n, _ast.AnnAssign) and n.value and isinstance(n.target, _ast.Name) \
                and _sink_has_basename_literal(n.value, basename):
            alias.add(n.target.id)
    alias |= set(known)
    for _round in range(4):
        grew = False
        for n in nodes:
            if isinstance(n, _ast.Call) and isinstance(n.func, _ast.Attribute) \
                    and n.func.attr in ("append", "extend") and n.args \
                    and isinstance(n.func.value, _ast.Name):
                coll = n.func.value.id
                arg = n.args[0]
                reach = _sink_has_basename_literal(arg, basename) or bool(
                    _sink_names_in(arg) & alias)
                if coll and coll not in alias and reach:
                    alias.add(coll)
                    grew = True
            elif isinstance(n, _ast.For) and isinstance(n.target, _ast.Name):
                it = n.iter
                reach = _sink_has_basename_literal(it, basename) or bool(_sink_names_in(it) & alias)
                if reach and n.target.id not in alias:
                    alias.add(n.target.id)
                    grew = True
        if not grew:
            break
    return alias


def _sink_module_assigned_names(tree):
    """模块级被**赋值**（Assign/AnnAssign）绑定的全部名字。

    为何必需（2026-09-09 实测假阳）：跨文件按“名字相等”认别名时，
    `decoy_serve_drill.py` 自己定义了 `STATE_FILE = data/firewall/decoy_linkage/state.json`，
    与 `post_commit_refresh_uncommitted.py` 的同名常量（指 system_state.json）相撞
    → 把诱饵状态文件点成了 system_state.json 的写者。**本文件的赋值证据必须赢过别处的同名**。

    ImportFrom 绑定的名字不算“自己赋值”—— `from daemon import OUTBOX_FILE` 正是合法的
    跨文件口径，不能一并屏蔽掉。产物指称由 `_sink_build_scope_aliases` 的 '<module>' 层给出，
    两者相减即得“本文件已另作他用的名字”。
    """
    import ast as _ast

    assigned: set[str] = set()
    for n in getattr(tree, "body", []) or []:
        if isinstance(n, _ast.Assign):
            assigned |= {t.id for t in n.targets if isinstance(t, _ast.Name)}
        elif isinstance(n, _ast.AnnAssign) and isinstance(n.target, _ast.Name):
            assigned.add(n.target.id)
    return assigned


def _sink_scope_nodes(tree):
    """{作用域名: 本层节点}（与产物无关 → 可跨产物复用，这是本判据的主要开销所在）。"""
    import ast as _ast

    maps = {"<module>": _sink_own_nodes(tree)}
    for n in _ast.walk(tree):
        if isinstance(n, (_ast.FunctionDef, _ast.AsyncFunctionDef)):
            maps.setdefault(n.name, []).extend(_sink_own_nodes(n))
    return maps


def _sink_build_scope_aliases(tree, basename, nodes_map=None):
    """分作用域建别名：{函数名或 '<module>': 该层可用的别名集}。

    为何必须分作用域（2026-09-09 实测假阳）：`_common_bridge.py` 里
    `save_doc_index` 写 `p = root / "doc_index.json"`，`save_chain_map` 写
    `p = root / "chain_map.json"` —— 同名不同物。把它们并成一个集合，
    `open(p, "w")` 会把链图保存函数点成 doc_index 的写者。

    保留跨层传播：模块级集合名（如 `_targets`）是真全局，必须能传到函数内部的
    `for x in _targets` —— 否则会把 `_ko_direct_write` 这类真写者弄丢。
    """
    nodes_map = nodes_map if nodes_map is not None else _sink_scope_nodes(tree)
    scopes = {"<module>": _sink_alias_seed(nodes_map["<module>"], basename, set())}
    for name, nodes in nodes_map.items():
        if name != "<module>":
            scopes[name] = _sink_alias_seed(nodes, basename, scopes["<module>"])
    return scopes


def _sink_mutex_local_names(tree):
    """本文件里 `file_mutex` 的**本地名**（含 `import X as Y` 改名的情况）。

    只认字面名会把 `from utils.file_mutex import file_mutex as _ko_file_mutex` 判成
    "没加锁" —— v4 就栽在这里（它抓到的是**检测器的瞎**，不是写者的错）。
    """
    import ast as _ast

    names = set()
    for n in _ast.walk(tree):
        if isinstance(n, _ast.ImportFrom) and (n.module or "").endswith("file_mutex"):
            for al in n.names:
                if al.name == "file_mutex":
                    names.add(al.asname or al.name)
        elif isinstance(n, _ast.Import):
            for al in n.names:
                if al.name.endswith("file_mutex"):
                    names.add(al.asname or al.name.split(".")[-1])
    names.add("file_mutex")
    return names


def _sink_write_points(tree, global_alias, basename, scope_aliases, mutex_names=frozenset({"file_mutex"}),
                       wrappers=None):
    """返回 [(函数名, 行号, 是否在锁内)]。

    写形态全部走结构位：接收者/实参 Name 必须**等于**当前作用域可用的别名，
    或由本地包装器的已知可写参数位接住（`_write_json(DOC_INDEX_PATH, ...)` 就属这一类）。
    别名按**写点所在作用域**取，不拿全文件大杂烩（同名不同物会造成假阳）。
    """
    import ast as _ast

    wrappers = wrappers or {}
    scope_aliases = scope_aliases or {}
    funcs = [n for n in _ast.walk(tree)
             if isinstance(n, (_ast.FunctionDef, _ast.AsyncFunctionDef))]

    def _owner_of(lineno):
        best = None
        for n in funcs:
            if n.lineno <= lineno <= getattr(n, "end_lineno", n.lineno):
                if best is None or n.lineno > best.lineno:
                    best = n
        return best

    mutex_cache: dict[int, list] = {}

    def _mutex_spans_of(scope):
        key = id(scope)
        if key not in mutex_cache:
            spans = []
            for m in _ast.walk(scope):
                if isinstance(m, _ast.With):
                    for it in m.items:
                        ce = it.context_expr
                        if isinstance(ce, _ast.Call):
                            nm = getattr(ce.func, "id", None) or getattr(ce.func, "attr", None)
                            if nm in mutex_names:
                                spans.append((min(x.lineno for x in m.body), m.end_lineno))
            mutex_cache[key] = spans
        return mutex_cache[key]

    hits = []
    for n in _ast.walk(tree):
        if not isinstance(n, _ast.Call):
            continue
        callee = getattr(n.func, "attr", None) or (
            n.func.id if isinstance(n.func, _ast.Name) else None)
        # 廉价预筛：名字既不可能是写形态、也不是已知包装器 → 不必进去算别名
        # （不预筛会把 _owner/别名运算乘到全文件每个调用上，全检跑不动）
        if callee not in _SINK_WRITE_NAMES and callee not in wrappers:
            continue
        fn = _owner_of(n.lineno)
        scope = fn if fn is not None else tree
        key = fn.name if fn is not None else "<module>"
        aliases = set(global_alias) | scope_aliases.get(key, set())
        if _sink_write_kind(n, aliases, basename) is None:
            wpos = wrappers.get(callee) or set()
            via_wrapper = any(_sink_denotes(n.args[i], aliases, basename)
                              for i in wpos if i < len(n.args))
            if not via_wrapper:
                continue
        spans = _mutex_spans_of(scope)
        hits.append((key, n.lineno, any(a <= n.lineno <= b for a, b in spans)))
    return hits


def _scan_shared_artifact_sinks(root):
    """实测写者并与 SSOT 声明对账；返回 52 项全检的标准条目。"""
    import ast as _ast
    import re as _re
    from pathlib import Path as _P

    from utils.writer_liveness import SHARED_ARTIFACT_SINKS

    root = _P(str(root))
    files = _sink_tracked_py(root)
    texts = {}
    for rel in files:
        try:
            texts[rel] = (root / rel).read_text(encoding="utf-8", errors="replace")
        except OSError:
            texts[rel] = ""

    problems, pending, notes = [], [], []
    n_artifacts = n_writers = 0
    measured_by_artifact: dict[str, list] = {}
    seen_basenames: dict[str, str] = {}
    # 多产物共用一次解析：每个产物重新 parse 1473 个文件会把全检拖到秒级以上
    tree_cache: dict[str, object] = {}
    wrapper_cache: dict[str, dict] = {}
    assigned_cache: dict[str, set] = {}
    nodes_cache: dict[str, dict] = {}

    def _tree_of(rel):
        t = tree_cache.get(rel)
        if t is None:
            t, _src = _sink_parse(root, rel)
            if t is not None:
                tree_cache[rel] = t
        return t

    def _wrappers_of(rel):
        w = wrapper_cache.get(rel)
        if w is None:
            t = _tree_of(rel)
            w = _sink_local_wrappers(t) if t is not None else {}
            wrapper_cache[rel] = w
        return w

    def _assigned_of(rel):
        """本文件模块级赋值绑定的名字（与产物无关，可跨产物复用）。"""
        a = assigned_cache.get(rel)
        if a is None:
            t = _tree_of(rel)
            a = _sink_module_assigned_names(t) if t is not None else set()
            assigned_cache[rel] = a
        return a

    def _nodes_of(rel):
        """作用域→节点表（与产物无关）：本判据最贵的一步，只算一次。"""
        m = nodes_cache.get(rel)
        if m is None:
            t = _tree_of(rel)
            m = _sink_scope_nodes(t) if t is not None else {"<module>": []}
            nodes_cache[rel] = m
        return m

    for rel_path, spec in SHARED_ARTIFACT_SINKS.items():
        n_artifacts += 1
        basename = str(spec.get("basename") or _P(rel_path).name)
        if basename in seen_basenames:
            # 判据按文件名收写者 → 同名异目录产物同时登记会互相污染（彼此把对方的
            # 写者报成“未登记写者”）。这是台账结构错，当场响比日后当成判据误报好。
            problems.append(
                f"{basename}: 被多个产物键登记（与 {seen_basenames[basename]} 同名）→ "
                "basename 口径下无法区分，要么合一条要么改名")
        seen_basenames[basename] = rel_path
        declared = {str(x) for x in (spec.get("writers") or [])}
        holders = {str(k): str(v) for k, v in (spec.get("lock_holders") or {}).items()}
        baseline = {str(x) for x in (spec.get("unlocked_baseline") or [])}

        # 写者宇宙：排除测试夹具与 IDE hook 沙箱（**显式回传口径**，不是悄悄少扫）
        def _in_scope(rel2):
            r2 = rel2.replace("\\", "/")
            return not (r2.startswith("tests/") or r2.startswith(".qoder/")
                        or "/tests/" in r2)

        excluded = sum(1 for r2 in texts if not _in_scope(r2))
        global_alias, parsed = set(), {}
        for rel, body in texts.items():
            if basename not in body or not _in_scope(rel):
                continue
            tree = _tree_of(rel)
            if tree is None:
                notes.append(f"{rel} 解析失败（显式列出，不混进『没有』）")
                continue
            parsed[rel] = tree
            # 跨文件只认模块级常量名 —— 这是 v2 假阳性的根修正
            global_alias |= _sink_direct_aliases(tree, basename, module_level_only=True)

        # 第 2 轮：合成**一条**交替正则做词边界预筛（逐个正则 ×1473 文件 = 24s，不可接受）
        rx = _re.compile(r"\b(" + "|".join(_re.escape(a) for a in sorted(global_alias)) + r")\b") \
            if global_alias else None
        for rel, body in texts.items():
            if rel in parsed or not body or not _in_scope(rel) or rx is None:
                continue
            if rx.search(body):
                tree = _tree_of(rel)
                if tree is not None:
                    parsed[rel] = tree

        measured = {}
        for rel, tree in parsed.items():
            # 别名分两层：
            #  · 跨文件/模块级常量（OUTBOX_FILE 这类）+ 本文件 import 进来的同名常量；
            #  · 本作域局部传播：For 目标与 append 引用住在那里
            #    （`for outbox_file in (_OUTBOX_FILE, _LOCAL_OUTBOX_FILE)` /
            #      `_targets.append(root / "outbox_to_user.json")`）。
            # 不能再并成一个全文件大集合：同名不同物会把邻居函数点成假写者。
            scopes = _sink_build_scope_aliases(tree, basename, _nodes_of(rel))
            own = scopes.get("<module>", set())
            # 本文件自己给同名变量赋过值 → 屏蔽外来同名（但本文件自己指产物的除外）
            shadow = _assigned_of(rel) - own
            base_glo = (global_alias - shadow) | own
            glo = base_glo | _sink_imported_aliases(tree, base_glo)
            for fn_name, ln, in_lock in _sink_write_points(
                    tree, glo, basename, scopes,
                    _sink_mutex_local_names(tree), _wrappers_of(rel)):
                wid = f"{rel}::{fn_name}"
                if wid.endswith("_checks.py::_sink_write_points"):
                    continue        # 扫描器自己的源码不算写者
                measured.setdefault(wid, []).append(in_lock)
        measured_by_artifact[basename] = sorted(measured)
        n_writers += len(measured)
        if not measured:
            # 「看不见」不得同形于「正常」：要么写者清单是编的，要么判据对这个产物失明
            # （两者都必须修）。旧口径下本例输出 pass —— 而 doc_index.json 实际有写者。
            problems.append(
                f"{basename}: 实测 0 写者（SSOT 声明 {len(declared)} 个）→ "
                "声明与实现脱节或判据失明（写形态不在已认识的四类里），不接受")
            notes.append(f"{basename}: 已认识的写形态 = write_text/write_bytes、"
                         "atomic_write_json/bytes、open(...,'w')、os./shutil. 目的地位，"
                         "以及由这些形态构成的同文件包装器")

        for wid in sorted(declared - set(measured)):
            problems.append(f"{basename}: 登记的写者已不存在（声明与实现脱节）→ {wid}")
        for wid in sorted(set(measured) - declared):
            problems.append(f"{basename}: 出现未登记写者 → {wid}（须先登记进 SHARED_ARTIFACT_SINKS）")
        for wid, locks in sorted(measured.items()):
            if any(locks):
                continue
            holder = holders.get(wid)
            if holder:
                f2 = wid.split("::")[0]
                tree2 = _tree_of(f2)
                ok = tree2 is not None and any(
                    isinstance(m, (_ast.FunctionDef, _ast.AsyncFunctionDef)) and m.name == holder
                    for m in _ast.walk(tree2))
                if not ok:
                    problems.append(f"{basename}: {wid} 声明的锁持有者 {holder}() 不存在")
                continue
            if len(measured) < 2:
                # 「必共锁」是并发语义：只有一个写者时无人与它抢，不得拿它凑告警。
                # 旧口径把单写者也报成“多写者未共锁”，既措辞假阳性，又会逼着把存量拉进基线凑绿。
                continue
            if wid in baseline:
                pending.append(wid)
            else:
                problems.append(f"{basename}: 多写者未共锁 → {wid}")

    return {
        "check": "shared_artifact_sinks",
        "status": "fail" if problems else "pass",
        "detail": ("；".join(problems[:6]) if problems else
                   f"写者清单与锁口径一致（待收编 {len(pending)}）"),
        "count": len(problems),
        "artifacts": n_artifacts,
        "writers_measured": n_writers,
        "pending_convergence": len(pending),
        "pending_writers": pending,
        "scanned_files": len(files),
        "out_of_scope_files": excluded,
        "measured_writers": measured_by_artifact,
        "notes": notes[:5],
    }


def check_shared_artifact_sinks(policy: Dict) -> Dict[str, Any]:
    """52 项全检条目：共享产物的多写者必须收敛到同一把锁（ADR-0380 W4）。"""
    del policy
    from pathlib import Path as _P

    return _scan_shared_artifact_sinks(_P(__file__).resolve().parents[3])


# ── ADR-0380 W4c · 第 5 判据维：文档点名的代码路径必须可解析 ──────────────
# 口径全部来自实测（报告 §10A.10(d)），不是拍脑袋：
#  · 形态门：token 首段必须是母仓真实顶层目录（否则“提及清单/示例/占位符”会混进来）；
#  · 四态分判：PRESENT / DRIFTED / MOVED_TO_LIMB / NEVER_LANDED，
#    其中**只有 NEVER_LANDED 计违规**（同既有判型：“只有 NEVER_LANDED 才是真欠账”）；
#  · 子仓只做路径存在性探测，不读正文（ADR-0297 §2.5 只读黑盒边界）；
#  · 子仓索引超预算 → 该维出 skip 而非 pass（“没探到”不得同形于“不存在”）。

_DECL_CODE_EXTS = (".py", ".ps1", ".sh", ".ts", ".tsx", ".js", ".jsx", ".html",
                   ".json", ".jsonl", ".yaml", ".yml", ".sql", ".j2", ".jinja2")
_DECL_SKIP_DIRS = frozenset({".git", "node_modules", "__pycache__", "dist", ".venv",
                             "venv", "build", ".next", ".turbo", "coverage",
                             "playwright-report", "data", "_hot_data", "logs", "tmp"})
# 历史文档允许描述已消失的路径 → 只扫“不是 superseded/archived”的文档
_DECL_HISTORICAL_STATUS = frozenset({"superseded", "archived", "deprecated", "retired"})
# ADR-0408 A3 同族：计划类文档声明的是**未来路径**，不是"现存契约"。
# 血证：并发窗口的在途计划 `docs/superpowers/plans/2026-11-24-siqqis-naming-landing.md`
# 自述"待执行、不是已实施记录"，其配置/测试尚未创建 → 被判成死声明连坐全窗。
_DECL_PLANNING_TYPES = frozenset({"plan", "planning", "roadmap", "proposal"})
_DECL_PLANNING_PREFIXES = ("docs/superpowers/plans/",)


def _decl_is_planning_doc(rel: str, fm: dict) -> bool:
    """计划类文档（路径约定或 frontmatter type）→ 不参与"现存路径必须存在"判定。"""
    if str(rel or "").replace("\\", "/").startswith(_DECL_PLANNING_PREFIXES):
        return True
    return str((fm or {}).get("type") or "").strip().lower() in _DECL_PLANNING_TYPES
_DECL_LIMB_BUDGET_S = 60.0
_DECL_MAX_DEPTH = 8


def _decl_norm(tok, top_dirs):
    """反引号 token → 归一的仓内相对路径；不合形态门则返回 None。

    形态门实测依据（抽 546 个“NEVER_LANDED”噪声样本眼验）：
    `data/chain_logs/{trace_id}.jsonl`（占位符）、`.ts/.tsx`（扩展名清单不是路径）、
    `api/foo.py`（示例名）、`events_data/YYYY-MM-DD.jsonl`（日期模板）、
    `Documents/maya/scripts/…`（外部路径尾部）均不是“母仓代码路径声明”。
    """
    import re as _re

    t = str(tok or "").strip().strip("`").replace("\\", "/").strip()
    if not t or " " in t or "\t" in t:
        return None
    if _re.search(r"[{}<>*?]", t):
        return None
    if t.startswith("http") or t.startswith("//") or t.startswith("/"):
        return None
    if _re.match(r"^[A-Za-z]:", t):
        return None
    t = _re.sub(r"#L?\d+(?:-\d+)?$", "", t)
    t = _re.sub(r":\d+(?:-\d+)?$", "", t)
    if "::" in t:
        t = t.split("::", 1)[0]
    if t.startswith("./"):
        t = t[2:]
    if "/" not in t or not t.endswith(_DECL_CODE_EXTS):
        return None
    segs = t.split("/")
    if segs[0] not in top_dirs:
        return None
    for seg in segs[:-1]:
        if _re.match(r"^(yyyy[-_/]?mm[-_/]?dd|yyyy[-_/]?mm)$", seg, _re.I):
            return None
    for seg in segs:
        if _re.match(r"^(xxx+|foo|bar|baz|yyy|sample|example|placeholder|todo)$", seg, _re.I):
            return None
    # ADR-0408 A3 同族：单字母文件名（如 scripts/x.py）是教学占位符，不是"活声明"。
    _stem = segs[-1].rsplit(".", 1)[0]
    if len(_stem) == 1 and _stem.isalpha():
        return None
    return t


def _decl_git_files(root, *args):
    import subprocess as _sp

    out = _sp.run(["git", "-c", "core.quotePath=false", "ls-files", "-z", *args],
                  capture_output=True, cwd=str(root)).stdout
    return [x.replace("\\", "/") for x in out.decode("utf-8", "replace").split("\0") if x]


def _decl_front_matter(body):
    """只取顶部 `---` 之间的**一层** `key: value`（文档宇宙靠它定 status）。"""
    import re as _re

    m = _re.match(r"\ufeff?---\n(.*?)\n---", body, _re.S)
    if not m:
        return {}
    fm = {}
    for line in m.group(1).splitlines():
        if ":" not in line or line[:1] in (" ", "\t", "-"):
            continue
        k, v = line.split(":", 1)
        fm.setdefault(k.strip(), v.strip().strip('"').strip("'"))
    return fm


def _decl_limb_roots():
    """[(repo_id, Path)] —— 存活的肢体仓。

    不在本文件另读一份连仓注册表：路径→仓身份已由 `utils/repo_identity.py` 单一实现
    （`test_embodied_aggregation_has_no_limb_dependency` 就是为防止聚合面直接拿
    注册表把别人的仓喂进具身分数，本窗实测被它拦下 → 归位而不是加豁免）。
    读不到时返回 None（不是 []）—— 区分“确实没有肢体”与“判不了”。
    """
    from pathlib import Path as _P

    try:
        from utils.repo_identity import is_limb, registry_paths
    except Exception:  # noqa: BLE001
        return None
    out = []
    for rid, p in (registry_paths() or {}).items():
        if not p or not is_limb(str(rid)):
            continue
        q = _P(str(p).replace("\\", "/"))
        if q.exists():
            out.append((str(rid), q))
    return out


def _decl_external_tails(body: str) -> set:
    """文档里 http(s) 链接指向的路径后缀（≥2 段），供外链引用豁免比对。

    血证（2026-10-20 W4.2）：`docs/research/2026-10-19-siqqis_core-embodiment/rsi-primary-research.md`
    正文用反引号写 `utils/gl_utils.py`，出处是同文的
    `https://github.com/facebookresearch/HyperAgents/blob/main/utils/gl_utils.py` ——
    那是**外部仓的文件**，不是母仓该落地却没落地的声明。哨兵按形态门收 token 时分不出
    「外部引用」与「内部声明」，把一个正确的调研文档判成死声明（fail）。
    只取 ≥2 段的后缀：裸文件名（`gl_utils.py`）太宽，会顺手放过真正的漏落地声明。
    """
    import re as _re

    tails: set = set()
    for url in _re.findall(r"https?://[^\s)\]\"'<>]+", body):
        seg = url.split("#", 1)[0].split("?", 1)[0]
        parts = [p for p in seg.split("/") if p]
        # parts[0]=host，其后是路径段；owner/repo/blob/ref/a/b.py → 取 ref 之后的组合
        for start in range(1, len(parts) - 1):
            tails.add("/".join(parts[start:]))
    return tails


def _scan_declared_paths(root, baseline=None):
    """实测文档点名的代码路径，返回 52 项全检标准条目。

    基线短路顺序很关键：先查基线再探测。否则存量 283 个死路径会让每次全检
    都重建一遗子仓索引（实测 3.3s）；短路后稳态只花读 md + 内存判定的量。
    """
    import os as _os
    import re as _re
    import time as _time
    from pathlib import Path as _P

    root = _P(str(root))
    baseline = baseline or {}
    known = {str(x) for x in (baseline.get("never_landed") or [])}
    waived = {str(k) for k in (baseline.get("waived_docs") or [])}

    tracked = set(_decl_git_files(root)) | set(_decl_git_files(root, "--others", "--exclude-standard"))
    base_index: Dict[str, set] = {}
    top_dirs = set()
    for f in tracked:
        base_index.setdefault(_P(f).name, set()).add(f)
        if "/" in f:
            top_dirs.add(f.split("/", 1)[0])

    mds = sorted(set(_decl_git_files(root, "docs/**/*.md")) | set(_decl_git_files(root, "*.md")))
    inline = _re.compile(r"`([^`\n]+)`")

    tokens: Dict[str, str] = {}
    ext_proof: Dict[str, str] = {}   # token → 提供外部出处的文档（豁免可审计，不当消音器）
    docs_scanned = docs_waived = 0
    for m in mds:
        try:
            body = (root / m).read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        fm = _decl_front_matter(body)
        if str(fm.get("status", "")).strip().lower() in _DECL_HISTORICAL_STATUS:
            continue
        if _decl_is_planning_doc(m, fm):
            continue
        if m in waived:
            docs_waived += 1
            continue
        docs_scanned += 1
        ext_tails = _decl_external_tails(body)
        for raw in inline.findall(body):
            t = _decl_norm(raw, top_dirs)
            if not t:
                continue
            tokens.setdefault(t, m)
            if t in ext_tails:
                ext_proof.setdefault(t, m)

    limbs = _decl_limb_roots()
    if limbs is None:
        return {"check": "declared_path_resolvable", "status": "error",
                "detail": "连仓身份模块不可用 → 无法区分『肢体仓有』与『全无』，"
                          "不接受降级判案（硬把它们当欠账会重犯 PATROL-30）",
                "count": 1}

    limb_index: Dict[str, set] = {}
    limb_blind: list = []

    def _limb_names(rid, rp):
        if rid in limb_index:
            return limb_index[rid]
        t0 = _time.time()
        idx = set()
        for cur, dirs, files in _os.walk(str(rp)):
            if _time.time() - t0 > _DECL_LIMB_BUDGET_S:
                limb_blind.append(rid)
                break
            rel = _P(cur).relative_to(rp)
            if len(rel.parts) > _DECL_MAX_DEPTH:
                dirs[:] = []
                continue
            dirs[:] = [d for d in dirs if d not in _DECL_SKIP_DIRS and not d.startswith(".")]
            idx.update(files)
        limb_index[rid] = idx
        return idx

    new_bad, drifted, moved = [], [], 0
    resolved = 0
    external_exempt = []
    for t in sorted(tokens):
        if t in known:
            continue
        # 外链豁免（W4.2 · 判据三修先例 C7/C11/C6 同族）：证据链里存在外部出处
        # （某活文档把它写成 https://…/utils/gl_utils.py）时，这个名字属于别人的仓，
        # 不是「母仓该落地却没落地」的声明。台账/规划文档转述这条误报也不再自捅一遍。
        # 出处文档随报告回传，豁免可点名复核，不是悄悄少扫。
        if t in ext_proof:
            external_exempt.append(f"{t} ← {ext_proof[t]}")
            resolved += 1
            continue
        if t in tracked or (root / t).exists():
            resolved += 1
            continue
        # W31：data/ 为运行时写域（链日志/快照等易失产物）——文档点名属合法引用（如审计证据），
        # 不计入 new_bad（否则每次都冒新轮转文件名 → 打地鼠）。
        if t.startswith("data/"):
            resolved += 1
            continue
        if base_index.get(_P(t).name):
            drifted.append(t)
            continue
        hit_limb = None
        for rid, rp in limbs:
            if (rp / t).exists():
                hit_limb = rid
                break
            if _P(t).name in _limb_names(rid, rp):
                hit_limb = rid
                break
        if hit_limb:
            moved += 1
        else:
            new_bad.append(t)

    stale_fixed = sorted(x for x in known if (root / x).exists() or x in tracked)

    if limb_blind:
        return {"check": "declared_path_resolvable", "status": "skip", "skip_kind": "unmeasured",
                "detail": f"肢体仓索引超 {_DECL_LIMB_BUDGET_S:.0f}s 未完成：{limb_blind}"
                          " → 本轮无法区分『肢体仓有』与『全无』，不拿没探到当不存在",
                "count": 0, "limb_blind": limb_blind}

    return {
        "check": "declared_path_resolvable",
        "status": "fail" if new_bad else "pass",
        "detail": (
            "文档点名了母仓/肢体仓都找不到的代码路径（新建未落地或路径编错）："
            + "、".join(new_bad[:5]) if new_bad else
            f"活文档点名的代码路径全部可解析（肢体仓命中 {moved} · 基线存量 {len(known)}）"),
        "count": len(new_bad),
        "new_never_landed": new_bad,
        "docs_scanned": docs_scanned,
        "docs_waived": docs_waived,
        "external_cited_exempt": len(external_exempt),
        "external_cited_samples": external_exempt[:5],
        "drifted_new": len(drifted),
        "moved_to_limb": moved,
        "baseline_stale_fixable": len(stale_fixed),
        "notes": ([f"可销账存量（路径已重新存在，应从基线划掉）: {x}" for x in stale_fixed[:3]]
                  + [f"新增口径陈旧（同名但路径漂了，修法是改文档不是改代码）: {x}"
                     for x in drifted[:3]]),
    }


def check_declared_path_resolvable(policy: Dict, baseline_path: Any = None) -> Dict[str, Any]:
    """52 项全检条目：文档点名的代码路径必须可解析，存量基线只锁增量（ADR-0380 W4c）。

    `baseline_path` 仅供测试把基线指向不存在/损坏位置（全检调用只传 policy）；
    没有这个入口，“基线缺失→error”那条路径只能靠改共享真源文件来验，不可接受。
    """
    del policy
    import json as _json
    from pathlib import Path as _P

    root = _P(__file__).resolve().parents[3]
    if baseline_path:
        bpath = _P(str(baseline_path))
    else:
        bpath = root / "config" / "declared_path_baseline.json"
    if not bpath.exists():
        return {"check": "declared_path_resolvable", "status": "error",
                "detail": f"基线不存在: {bpath} → 没有存量基线就无法区分『新增死声明』与"
                          "『历史欠账』；首红会连坐其余并发会话，故直接拒运行",
                "count": 1}
    try:
        baseline = _json.loads(bpath.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return {"check": "declared_path_resolvable", "status": "error",
                "detail": f"基线不可读（{type(exc).__name__}: {str(exc)[:120]}）→ 不拿读不到当无违规",
                "count": 1}
    return _scan_declared_paths(root, baseline)


# 这三条都靠 `git ls-files` 取宇宙，且实测耗时无一符合 quick 档约束：
#  · quick 档 `forbid_subprocess_in_quick=true` 会把 subprocess.run 换成抛错
#    （实测：挂在 quick 时每次快检都记一条 error，而单测全绿 —— 「在清单里」≠「跑得动」）；
#  · quick 单条预算 1.5s，实测 shared_artifact_sinks 4.78s / declared_path_resolvable 2.91s，
#    超预算会被 `_run_check_with_budget` 把 pass 降成 warn（把「跑得慢」当「有问题」报）。
# 故只上 full 档；full 档的单条尺子由 `full_per_check_seconds` 给（2026-10-21 修：
# 此前 full 也复用 quick 的 1.5s，dead_cli_facade / shared_artifact_sinks /
# declared_path_resolvable 三条内容判 pass 却常年被降成 warn。那条注释原说
# `_health_main.py` / `governance_policy.json` 被他窗占着只能在本文件收口；
# 本次改前先 `git status` 复核两文件干净，才动了调度与策略卡）。
_FULL_ONLY_CHECKS = frozenset({"dead_cli_facade", "shared_artifact_sinks",
                               "declared_path_resolvable"})


def _quick_check_specs(mode: str) -> List[Tuple[str, Callable[[Dict], Dict], Dict[str, Any]]]:
    specs = [
        ("file_lines", check_file_lines, {"heavy": "rglob_py_js_html_css_bounded_by_excludes"}),
        ("session_memory", check_session_memory, {"heavy": "docs_cursor_session_scan"}),
        ("uncommitted_changes", check_uncommitted_changes_quick, {"heavy": "git_status_like_metrics", "quick_safe": False}),
        ("test_server_health", check_test_server_health, {"heavy": "http_ready_probe_timeout_policy"}),
        ("log_health", check_log_health, {"heavy": "bounded_log_jsonl_scan"}),
        ("db_health", check_db_health, {"heavy": "storage_health_probe"}),
        ("disk_health", check_disk_health, {"heavy": "disk_usage_probe"}),
        (
            "agent_sovereignty",
            check_agent_sovereignty_quick,
            {"heavy": "ssot_probe_regression_runs_pytest"},
        ),
        ("chain_completeness", check_chain_completeness, {"heavy": "chain_map_json_docs_scan"}),
        ("chain_continuity", check_chain_continuity, {"heavy": "chain_log_sampling"}),
        ("execution_stability", check_execution_stability_health, {"heavy": "runtime_support_no_subprocess"}),
        ("host_sandbox_health", check_host_sandbox_health, {"heavy": "codex_log_db_recency_probe"}),
        ("supervision_alerts_stream", check_supervision_alerts_stream, {"heavy": "jsonl_freshness_probe"}),
        ("governance_telemetry_freshness", check_governance_telemetry_freshness, {"heavy": "telemetry_mtime_probe"}),
        ("plan_digest_index", check_plan_digest_index, {"heavy": "plan_digest_probe"}),
        ("engine_codex_health", check_engine_codex_health, {"heavy": "codex_doc_index_probe"}),
        ("confidence_calibration", check_confidence_calibration, {"heavy": "calibration_state_probe"}),
        # ── v2.0 orphan 治理闭环（GAP-3 + GAP-5）──
        ("orphan_growth", check_orphan_growth, {"heavy": "orphan_trend_jsonl_probe"}),
        ("orphan_classification_freshness", check_orphan_classification_freshness, {"heavy": "mtime_probe"}),
        # ── 漏斗记忆效率监控（B3）──
        ("funnel_memory_efficiency", check_funnel_memory_efficiency, {"heavy": "mdc_skill_glob_scan"}),
        # ── ADR-0380 W3 · facade 死入口（P3：可导入 ≠ 可执行）──
        ("dead_cli_facade", check_dead_cli_facade, {"heavy": "ast_scan_tracked_py_facades"}),
        # ── ADR-0380 W4 · 共享产物落盘纪律（P4：多写者必共锁 · SSOT 不断链）──
        ("shared_artifact_sinks", check_shared_artifact_sinks,
         {"heavy": "ast_scan_tracked_py_shared_artifacts"}),
        # ── ADR-0380 W4c · 第 5 判据维（P1 整类：文档声明 → 代码存在）──
        ("declared_path_resolvable", check_declared_path_resolvable,
         {"heavy": "md_inline_path_extract_plus_limb_existence_probe"}),
    ]
    if str(mode or "").strip().lower() == "full":
        return specs
    return [s for s in specs if s[0] not in _FULL_ONLY_CHECKS]


def _daemon_code_freshness_result() -> Dict[str, Any]:
    try:
        from scripts.governance.daemon_code_freshness_probe import daemon_freshness as _daemon_freshness_quick

        return _daemon_freshness_quick(use_cache=True)
    except Exception as _exc_fq:
        return {
            "check": "daemon_code_freshness",
            "status": "skip",
            "skip_kind": "missing",
            "reason": f"probe import failed: {_exc_fq}",
        }


def check_unknown_unknowns_cached(policy: Dict) -> Dict[str, Any]:
    """Read cached unknown-unknowns summary for bounded full health."""
    del policy
    summary_path = DATA_ROOT / "governance" / "unknown_unknowns_summary.json"
    if not summary_path.exists():
        return {
            "check": "unknown_unknowns",
            "status": "warn",
            "detail": "cached summary missing; run regression/full-heavy probe separately",
            "cached": True,
        }
    try:
        data = json.loads(summary_path.read_text(encoding="utf-8"))
    except Exception as exc:
        return {
            "check": "unknown_unknowns",
            "status": "error",
            "detail": f"cached summary unreadable: {exc!r}"[:200],
            "cached": True,
        }
    total = int(data.get("total_issues") or data.get("total") or 0)
    status = "fail" if total > 500 else "warn" if total > 100 else "pass"
    return {
        "check": "unknown_unknowns",
        "status": status,
        "detail": f"cached: 漂移={data.get('drift_issues', 0)} 孤儿={data.get('orphan_issues', 0)} 盲区={data.get('blind_spot_issues', 0)}",
        "total": total,
        "ignorance_index": data.get("ignorance_index"),
        "cached": True,
        "source": _display_path(summary_path),
    }


_DECLARATION_GATE_WIRING = (
    # (闸, 宿主文件, 必含标记) —— 「归位不可回退」：谁把接线删了，这里就红。
    ("compass_registry", "scripts/governance/_health_parts/_health_main.py", "check_compass_registry(policy)"),
    ("routes_subset", "scripts/governance/_health_parts/_health_main.py", "check_routes_subset(policy)"),
    ("observability_surface", ".githooks/pre-commit", "observability_surface_check"),
    ("repo_registration", "daemon/patrol_impl/_checks.py", "repo_registration_audit"),
)


def check_declaration_gate_placement(policy: Dict) -> Dict[str, Any]:
    """52 项·声明类：**归位断言**——声明类闸必须留在它该在的执行面，且不许被删。

    背景（2026-11-24）：8 个声明类判据里有 6 个不在 52 项全检、2 个完全没人调度；
    根因不是"没有执行面"，而是"判据没归位、归了也没人守"。本项把归位写成可机检：
    离线静态闸 → 全检/提交面；在线闸 → 全检（服务在跑时判）。删接线即红。
    """
    del policy
    missing: List[str] = []
    for gate, host, marker in _DECLARATION_GATE_WIRING:
        p = BASE_DIR / host
        try:
            text = p.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            missing.append(f"{gate}: 宿主不可读 {host}（{type(exc).__name__}）")
            continue
        if marker not in text:
            missing.append(f"{gate}: {host} 中找不到接线标记 {marker!r}（被删或改名）")
    if missing:
        return {"check": "declaration_gate_placement", "status": "fail",
                "message": "；".join(missing)[:400], "missing": missing}
    return {"check": "declaration_gate_placement", "status": "pass",
            "message": f"{len(_DECLARATION_GATE_WIRING)} 个声明类闸均归位"}


def check_routes_subset(policy: Dict) -> Dict[str, Any]:
    """52 项·声明类：线上路由 ⊆ 能力清单（**需在线**；不可达如实 skip，不计分）。

    为什么进全检而不是提交面：判据依赖线上 openapi，服务没跑时只能 skip——
    塞进 pre-commit 会永远空转（黑名单 #6）。全检在服务在跑时判，才是它能看见对象的面。
    基线住校验器模块（唯一真源），超基线即红；**抬基线＝掩盖新表面**，不许。
    """
    del policy
    try:
        from scripts.governance.check_routes_subset_of_capabilities import (
            DEFAULT_URLS,
            UNDECLARED_BASELINE,
            _declared_endpoints,
            _is_declared,
            _live_routes,
        )

        declared = _declared_endpoints()
        if not declared:
            return {"check": "routes_subset", "status": "fail",
                    "message": "能力清单导出端点为空 → 判据空转，不得报绿"}
        live, used = None, ""
        for url in DEFAULT_URLS:
            live = _live_routes(url)
            if live is not None:
                used = url
                break
        if live is None:
            return {"check": "routes_subset", "status": "skip", "skip_kind": "not_applicable",
                    "message": f"线上 openapi 不可达（试过 {len(DEFAULT_URLS)} 个地址）→ 本轮不计分"}
        undeclared = [r for r in live if not _is_declared(r, declared)]
    except Exception as exc:  # noqa: BLE001 — 判据自身炸了也要红
        return {"check": "routes_subset", "status": "error",
                "message": f"{type(exc).__name__}: {exc}"}
    if len(undeclared) > UNDECLARED_BASELINE:
        return {"check": "routes_subset", "status": "fail",
                "message": f"未声明路由 {len(undeclared)} > 基线 {UNDECLARED_BASELINE}（源={used}）—— 新表面未入册",
                "undeclared_sample": undeclared[:10]}
    return {"check": "routes_subset", "status": "pass",
            "message": f"线上 {len(live)} 条 / 未声明 {len(undeclared)} ≤ 基线 {UNDECLARED_BASELINE}"}


def check_compass_registry(policy: Dict) -> Dict[str, Any]:
    """52 项·声明类：指南针注册表完整性（**离线静态，校验真表**）。

    为什么进全检：该项此前只活在 pytest，且夹具用 tmp_path 合成表 →
    真账坏了无人知（2026-11-24 实测：8 处状态值非法 + 13 条死指针，全烂在账上而套件是绿的）。
    「声明源必须有人校验，且量具必须看见真对象」——本项就是这条规则的落点。
    """
    del policy
    try:
        from scripts.hooks.validate_compass_registry import (
            check_file_pointers,
            check_status,
            check_uniqueness,
            parse_registry,
        )

        entries = parse_registry()
        if not entries:
            return {"check": "compass_registry", "status": "fail",
                    "message": "注册表解析为空 → INPUT_BAD（不得报绿）"}
        errors = check_uniqueness(entries) + check_file_pointers(entries) + check_status(entries)
    except SystemExit as exc:
        return {"check": "compass_registry", "status": "fail",
                "message": f"校验器 INPUT_BAD（rc={exc.code}）"}
    except Exception as exc:  # noqa: BLE001 — 校验器自身炸了也要红，不许静默
        return {"check": "compass_registry", "status": "error",
                "message": f"{type(exc).__name__}: {exc}"}
    if errors:
        return {"check": "compass_registry", "status": "fail",
                "message": "；".join(errors[:6])[:400],
                "total_errors": len(errors), "errors_sample": errors[:15]}
    return {"check": "compass_registry", "status": "pass",
            "message": f"entries={len(entries)} 全部通过（唯一性/指针/状态）"}


def check_cross_validator(policy: Dict) -> Dict[str, Any]:
    """W9: 交叉验真 — 文档路径/API端点漂移检测（读缓存报告）。"""
    del policy
    # 从本地 data/ 读取，DAATA_ROOT 有时会指向 _hot_data 路径
    local_report = BASE_DIR / "data" / "governance" / "cross_validation_report.json"
    alt_report = DATA_ROOT / "governance" / "cross_validation_report.json"
    # 取两者中较新的
    if local_report.exists() and alt_report.exists():
        report_path = local_report if local_report.stat().st_mtime >= alt_report.stat().st_mtime else alt_report
    elif local_report.exists():
        report_path = local_report
    elif alt_report.exists():
        report_path = alt_report
    else:
        return {
            "check": "cross_validator",
            "status": "skip",
            "skip_kind": "unmeasured",
            "detail": "cross_validation_report.json 不存在（本检查只读缓存，不现扫）；请跑 scripts/governance/cross_validator.py --json",
        }
    try:
        data = json.loads(report_path.read_text(encoding="utf-8"))
    except Exception as exc:
        return {
            "check": "cross_validator",
            "status": "error",
            "detail": f"report unreadable: {exc!r}"[:200],
        }
    path_active = 0
    api_active = 0
    path_baselined = path_foreign = api_baselined = 0
    sub_statuses = []
    for c in data.get("checks", []):
        if c.get("check") == "path_references":
            path_active = int(c.get("missing_count", 0))
            path_baselined = int(c.get("missing_baselined_count", 0))
            path_foreign = int(c.get("missing_foreign_count", 0))
        elif c.get("check") == "api_references":
            # 2026-09-17 W3-a：对齐报告实际键名（原写 api_endpoints → 永不命中 → API 恒 0 失真读数）
            api_active = int(c.get("unregistered_count", 0))
            api_baselined = int(c.get("unregistered_baselined_count", 0))
        sub_statuses.append(c.get("status", "pass"))
    total_active = path_active + api_active
    total_drift = int(data.get("total_drift_issues", 0))
    # 本检查读的是缓存报告（cross_validator.py 手工/定期产出），数字不代表“刚刚重扫过”。
    # 不把年龄说出来，下游就会把几小时前的旧值当现值（实测本行曾在 22h 缓存上报 total_drift=228）。
    report_age_h = None
    try:
        report_age_h = round((time.time() - report_path.stat().st_mtime) / 3600.0, 1)
    except Exception:
        pass
    # 2026-10-20 W4.4：原文案无论报告多新都写「非现扫，需跑 cross_validator.py 刷新」，
    # 刚重扫过 6 分钟也照样自称缓存——把「本检查只读产物」与「产物已过期」混成一句。
    # 只改说法不改判据：年龄如实报，不再暗示需要刷新。
    age_note = "" if report_age_h is None else f" | 报告产物 {report_age_h}h 前由 cross_validator.py 生成（本检查读产物、不现扫）"
    # 地位：所有子检通过且总分>0时 pass；有warn但无fail时 warn；有fail或活跃漂移时 fail
    has_fail = any(s == "fail" for s in sub_statuses) or total_active > 0
    has_warn = any(s == "warn" for s in sub_statuses)
    # 产物版本对账：这份 JSON 可能是**别的进程**写的（实测 <外部仓> 的 8100 发行包实例
    # 与本仓共写同一数据根，其码停在 2026-07-09，每十几分钟把产物覆盖回"无外域分账、无存量基线"
    # 的旧形状，本读方照旧判据把已归零的漂移读回 184 → 治理分 84/85 反复）。
    # 旧版判据的产物不许给现版判红：降为 warn 并点名来历，判不了就不判（同"不拿没探到当不存在"）。
    try:
        from scripts.governance.cross_validator import _JUDGE_MARKER as _cur_marker
    except Exception:  # noqa: BLE001 - 拿不到本版标记就不做版本对账，如实记 unavailable
        _cur_marker = ""
    report_marker = str(data.get("judge_marker") or "")
    judge_check = "match" if (_cur_marker and report_marker == _cur_marker) else (
        "unavailable" if not _cur_marker else "mismatch")
    if judge_check == "mismatch" and has_fail:
        has_fail = False
        has_warn = True
    if has_fail:
        status = "fail"
    elif has_warn:
        status = "warn"
    else:
        status = "pass"
    stale_note = ""
    if judge_check == "mismatch":
        stale_note = (f" | 产物判据版本={report_marker or '无标记'}≠现版={_cur_marker}，"
                      f"写方={((data.get('writer') or {}).get('repo_root') or '未知')} → 旧版产物不判红，"
                      "需该进程换代或隔离数据根")
    elif judge_check == "unavailable":
        stale_note = " | 本版判据标记取不到，未做产物版本对账"
    return {
        "check": "cross_validator",
        "status": status,
        # 增量数后面必须把"为什么不是 0 就没事"说清：存量基线与外域各自点名，
        # 否则 0 会被下游读成"文档零死引用"（那是假健康）。
        "detail": (
            f"PATH={path_active}（存量基线 {path_baselined} · 外域 {path_foreign}）"
            f" API={api_active}（存量基线 {api_baselined}） total_drift={total_drift}{age_note}{stale_note}"
        ),
        "path_active": path_active,
        "api_active": api_active,
        "path_baselined": path_baselined,
        "path_foreign": path_foreign,
        "api_baselined": api_baselined,
        "judge_marker": report_marker,
        "judge_check": judge_check,
        "total_drift": total_drift,
        "report_age_hours": report_age_h,
        "source": _display_path(report_path),
    }


def _block_subprocess_run_in_quick(policy: Dict[str, Any]) -> bool:
    budgets = _governance_health_budgets(policy)
    if not budgets.get("forbid_subprocess_in_quick"):
        return False
    escape_hatch = str(budgets.get("escape_hatch_env") or "")
    return not (escape_hatch and os.environ.get(escape_hatch))
