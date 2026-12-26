# ============================================================
# Course Open Platform Domain (PostgreSQL only)
# ============================================================
"""课程开放平台数据面：Provider/Course/Version/Review/Entitlement 五域读写。

_storage_parts 装配片段（exec 注入），依赖 _common_bridge 预置的公共 import/symbol。
"""

class _CourseOpenPlatformBridge:
    """课程开放平台数据面：Provider/Course/Version/Review/Entitlement."""

    _schema_ready = False

    def _require_db(self) -> None:
        if not _is_db():
            raise RuntimeError("CourseOpenPlatformBridge 需要 STORAGE_BACKEND=postgres 与 DATABASE_URL")

    @staticmethod
    def _now_iso() -> str:
        return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")

    def _ensure_schema(self) -> None:
        self._require_db()
        if self._schema_ready:
            return
        migration_dir = (
            Path(__file__).resolve().parent
            / "migrations"
            / "versions"
        )
        conn = _get_conn()
        try:
            for sql_path in sorted(migration_dir.glob("*_course_*.sql")):
                sql = sql_path.read_text(encoding="utf-8")
                for statement in sql.split(";"):
                    statement = statement.strip()
                    if statement:
                        conn.execute(statement)
            conn.commit()
            self._schema_ready = True
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    @staticmethod
    def _loads(value: Any, default: Any = None) -> Any:
        if value in (None, ""):
            return [] if default is None else default
        parsed = _json_parse(value)
        return parsed if parsed is not None else ([] if default is None else default)

    @staticmethod
    def _provider_row(row: Dict[str, Any]) -> Dict[str, Any]:
        item = dict(row)
        item["vertical_profiles"] = _CourseOpenPlatformBridge._loads(item.get("vertical_profiles"))
        return item

    @staticmethod
    def _course_row(row: Dict[str, Any]) -> Dict[str, Any]:
        return dict(row)

    @staticmethod
    def _package_row(row: Dict[str, Any]) -> Dict[str, Any]:
        item = dict(row)
        item["course_ids"] = _CourseOpenPlatformBridge._loads(item.get("course_ids"))
        return item

    @staticmethod
    def _version_row(row: Dict[str, Any]) -> Dict[str, Any]:
        item = dict(row)
        item["asset_refs"] = _CourseOpenPlatformBridge._loads(item.get("asset_refs"))
        return item

    @staticmethod
    def _plain_row(row: Dict[str, Any]) -> Dict[str, Any]:
        return dict(row)

    @staticmethod
    def _developer_app_row(row: Dict[str, Any]) -> Dict[str, Any]:
        item = dict(row)
        item["scopes"] = _CourseOpenPlatformBridge._loads(item.get("scopes"))
        return item

    @staticmethod
    def _runtime_row(row: Dict[str, Any]) -> Dict[str, Any]:
        item = dict(row)
        item["config"] = _CourseOpenPlatformBridge._loads(item.get("config"), {})
        return item

    @staticmethod
    def _learning_row(row: Dict[str, Any]) -> Dict[str, Any]:
        return dict(row)

    @staticmethod
    def _onboarding_row(row: Dict[str, Any]) -> Dict[str, Any]:
        item = dict(row)
        item["desired_profiles"] = _CourseOpenPlatformBridge._loads(item.get("desired_profiles"))
        return item

    @staticmethod
    def _console_user_row(row: Dict[str, Any]) -> Dict[str, Any]:
        item = dict(row)
        item["menu_items"] = _CourseOpenPlatformBridge._loads(item.get("menu_items"))
        return item

    @staticmethod
    def _asset_manifest_row(row: Dict[str, Any]) -> Dict[str, Any]:
        item = dict(row)
        item["asset_metadata"] = _CourseOpenPlatformBridge._loads(item.get("asset_metadata"), {})
        return item

    @staticmethod
    def _payment_provider_config_row(row: Dict[str, Any]) -> Dict[str, Any]:
        item = dict(row)
        item["priority"] = int(item.get("priority") or 100)
        return item

    def _seed_publication_events(self, conn, courses: List[Dict[str, Any]], versions: List[Dict[str, Any]]) -> None:
        version_by_course = {
            item.get("course_id"): item.get("version_id")
            for item in versions
            if item.get("status") == "approved"
        }
        for course in courses:
            if course.get("review_status") != "published":
                continue
            course_id = course.get("course_id", "")
            version_id = course.get("published_version_id") or version_by_course.get(course_id) or ""
            if not version_id:
                continue
            published_at = course.get("published_at") or self._now_iso()
            published_by = course.get("published_by") or "platform_seed"
            conn.execute(
                """
                UPDATE course_catalog
                SET published_version_id = %s, published_at = %s, published_by = %s
                WHERE course_id = %s
                """,
                (version_id, published_at, published_by, course_id),
            )
            conn.execute(
                """
                INSERT INTO course_publication_events (
                    event_id, course_id, version_id, action, actor_id, notes, created_at
                ) VALUES (%s,%s,%s,%s,%s,%s,%s)
                ON CONFLICT (event_id) DO NOTHING
                """,
                (
                    f"pub-seed-{course_id}",
                    course_id,
                    version_id,
                    "published",
                    published_by,
                    "seed publication event",
                    published_at,
                ),
            )

    def _seed_launch_gate(
        self,
        conn,
        developer_apps: List[Dict[str, Any]],
        runtime_configs: List[Dict[str, Any]],
        launch_events: List[Dict[str, Any]],
    ) -> None:
        for row in developer_apps:
            conn.execute(
                """
                INSERT INTO developer_apps (
                    app_id, provider_id, display_name, status, auth_type,
                    launch_base_url, scopes, created_at
                ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
                ON CONFLICT (app_id) DO NOTHING
                """,
                (
                    row["app_id"],
                    row.get("provider_id", ""),
                    row.get("display_name", ""),
                    row.get("status", "pending"),
                    row.get("auth_type", "mock_lti_1_3"),
                    row.get("launch_base_url", ""),
                    json.dumps(row.get("scopes", []), ensure_ascii=False),
                    row.get("created_at") or self._now_iso(),
                ),
            )
        for row in runtime_configs:
            conn.execute(
                """
                INSERT INTO course_runtime_configs (
                    runtime_id, course_id, app_id, runtime_type, launch_url,
                    status, config, created_at
                ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
                ON CONFLICT (runtime_id) DO NOTHING
                """,
                (
                    row["runtime_id"],
                    row.get("course_id", ""),
                    row.get("app_id", ""),
                    row.get("runtime_type", ""),
                    row.get("launch_url", ""),
                    row.get("status", "active"),
                    json.dumps(row.get("config", {}), ensure_ascii=False),
                    row.get("created_at") or self._now_iso(),
                ),
            )
        for row in launch_events:
            self._insert_launch_event(conn, row, on_conflict="DO NOTHING")

    def _seed_provider_console(
        self,
        conn,
        onboarding_requests: List[Dict[str, Any]],
        console_users: List[Dict[str, Any]],
    ) -> None:
        for row in onboarding_requests:
            self._insert_provider_onboarding_request(conn, row, on_conflict="DO NOTHING")
        for row in console_users:
            self._insert_provider_console_user(conn, row, on_conflict="DO NOTHING")

    def _seed_payment_provider_configs(self, conn, payment_provider_configs: List[Dict[str, Any]]) -> None:
        for row in payment_provider_configs:
            self._insert_payment_provider_config(conn, row, on_conflict="DO NOTHING")

    def _seed_course_providers(self, conn, providers: List[Dict[str, Any]]) -> None:
        """Ensure course provider seed rows exist before dependent seed rows."""
        for row in providers:
            conn.execute(
                """
                INSERT INTO course_providers (
                    provider_id, tenant_id, display_name, legal_name, status,
                    compliance_level, vertical_profiles, created_at
                ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
                ON CONFLICT (provider_id) DO NOTHING
                """,
                (
                    row["provider_id"],
                    row.get("tenant_id", ""),
                    row.get("display_name", ""),
                    row.get("legal_name", ""),
                    row.get("status", "pending"),
                    row.get("compliance_level", "normal"),
                    json.dumps(row.get("vertical_profiles") or [], ensure_ascii=False),
                    row.get("created_at") or self._now_iso(),
                ),
            )

    def _seed_courses(self, conn, courses: List[Dict[str, Any]]) -> None:
        """Upsert courses so that new seed courses are reflected in DB without replacing existing data."""
        for row in courses:
            conn.execute(
                """
                INSERT INTO course_catalog (
                    course_id, provider_id, title, vertical_profile, age_band,
                    runtime, review_status, entitlement_scope, created_at
                ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)
                ON CONFLICT (course_id) DO NOTHING
                """,
                (
                    row["course_id"],
                    row.get("provider_id", ""),
                    row.get("title", ""),
                    row.get("vertical_profile", ""),
                    row.get("age_band", ""),
                    row.get("runtime", ""),
                    row.get("review_status", "draft"),
                    row.get("entitlement_scope", "course"),
                    row.get("created_at") or self._now_iso(),
                ),
            )

    def seed_if_empty(
        self,
        providers: List[Dict[str, Any]],
        courses: List[Dict[str, Any]],
        packages: List[Dict[str, Any]],
        versions: List[Dict[str, Any]],
        review_records: List[Dict[str, Any]],
        entitlements: List[Dict[str, Any]],
        developer_apps: Optional[List[Dict[str, Any]]] = None,
        runtime_configs: Optional[List[Dict[str, Any]]] = None,
        launch_events: Optional[List[Dict[str, Any]]] = None,
        onboarding_requests: Optional[List[Dict[str, Any]]] = None,
        console_users: Optional[List[Dict[str, Any]]] = None,
        payment_provider_configs: Optional[List[Dict[str, Any]]] = None,
    ) -> None:
        """幂等播种，只在表为空时写入初始合同样例。"""
        self._require_db()
        self._ensure_schema()
        conn = _get_conn()
        try:
            if conn.execute("SELECT COUNT(*) AS cnt FROM course_providers").fetchone()["cnt"] > 0:
                self._seed_course_providers(conn, providers)
                self._seed_courses(conn, courses)
                self._seed_publication_events(conn, courses, versions)
                self._seed_launch_gate(conn, developer_apps or [], runtime_configs or [], launch_events or [])
                self._seed_provider_console(conn, onboarding_requests or [], console_users or [])
                self._seed_payment_provider_configs(conn, payment_provider_configs or [])
                conn.commit()
                return
            self._seed_course_providers(conn, providers)
            for row in courses:
                conn.execute(
                    """
                    INSERT INTO course_catalog (
                        course_id, provider_id, title, vertical_profile, age_band,
                        runtime, review_status, entitlement_scope, created_at
                    ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)
                    ON CONFLICT (course_id) DO NOTHING
                    """,
                    (
                        row["course_id"],
                        row.get("provider_id", ""),
                        row.get("title", ""),
                        row.get("vertical_profile", ""),
                        row.get("age_band", ""),
                        row.get("runtime", ""),
                        row.get("review_status", "draft"),
                        row.get("entitlement_scope", "course"),
                        row.get("created_at") or self._now_iso(),
                    ),
                )
            for row in packages:
                conn.execute(
                    """
                    INSERT INTO course_packages (
                        package_id, title, course_ids, status, created_at
                    ) VALUES (%s,%s,%s,%s,%s)
                    ON CONFLICT (package_id) DO NOTHING
                    """,
                    (
                        row["package_id"],
                        row.get("title", ""),
                        json.dumps(row.get("course_ids", []), ensure_ascii=False),
                        row.get("status", "draft"),
                        row.get("created_at") or self._now_iso(),
                    ),
                )
            for row in versions:
                conn.execute(
                    """
                    INSERT INTO course_versions (
                        version_id, course_id, version_no, submitted_by, status,
                        change_summary, asset_refs, created_at
                    ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
                    ON CONFLICT (version_id) DO NOTHING
                    """,
                    (
                        row["version_id"],
                        row.get("course_id", ""),
                        int(row.get("version_no") or 1),
                        row.get("submitted_by", ""),
                        row.get("status", "submitted"),
                        row.get("change_summary", ""),
                        json.dumps(row.get("asset_refs", []), ensure_ascii=False),
                        row.get("created_at") or self._now_iso(),
                    ),
                )
            for row in review_records:
                conn.execute(
                    """
                    INSERT INTO course_review_records (
                        review_id, course_id, version_id, reviewer_id, decision,
                        notes, created_at
                    ) VALUES (%s,%s,%s,%s,%s,%s,%s)
                    ON CONFLICT (review_id) DO NOTHING
                    """,
                    (
                        row["review_id"],
                        row.get("course_id", ""),
                        row.get("version_id", ""),
                        row.get("reviewer_id", ""),
                        row.get("decision", ""),
                        row.get("notes", ""),
                        row.get("created_at") or self._now_iso(),
                    ),
                )
            for row in entitlements:
                self._insert_entitlement(conn, row, on_conflict="DO NOTHING")
            self._seed_publication_events(conn, courses, versions)
            self._seed_launch_gate(conn, developer_apps or [], runtime_configs or [], launch_events or [])
            self._seed_provider_console(conn, onboarding_requests or [], console_users or [])
            self._seed_payment_provider_configs(conn, payment_provider_configs or [])
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def list_providers(self) -> List[Dict[str, Any]]:
        self._require_db()
        self._ensure_schema()
        conn = _get_conn()
        try:
            rows = conn.execute("SELECT * FROM course_providers ORDER BY provider_id").fetchall()
            return [self._provider_row(r) for r in rows]
        finally:
            conn.close()

    def create_provider(self, row: Dict[str, Any]) -> Dict[str, Any]:
        self._require_db()
        self._ensure_schema()
        conn = _get_conn()
        try:
            conn.execute(
                """
                INSERT INTO course_providers (
                    provider_id, tenant_id, display_name, legal_name, status,
                    compliance_level, vertical_profiles, created_at
                ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
                ON CONFLICT (provider_id) DO UPDATE SET
                    tenant_id = EXCLUDED.tenant_id,
                    display_name = EXCLUDED.display_name,
                    legal_name = EXCLUDED.legal_name,
                    status = EXCLUDED.status,
                    compliance_level = EXCLUDED.compliance_level,
                    vertical_profiles = EXCLUDED.vertical_profiles
                """,
                (
                    row["provider_id"],
                    row.get("tenant_id", ""),
                    row.get("display_name", ""),
                    row.get("legal_name", ""),
                    row.get("status", "active"),
                    row.get("compliance_level", "standard"),
                    json.dumps(row.get("vertical_profiles") or [], ensure_ascii=False),
                    row.get("created_at") or self._now_iso(),
                ),
            )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
        return next((item for item in self.list_providers() if item["provider_id"] == row["provider_id"]), dict(row))

    def list_courses(self) -> List[Dict[str, Any]]:
        self._require_db()
        self._ensure_schema()
        conn = _get_conn()
        try:
            rows = conn.execute("SELECT * FROM course_catalog ORDER BY course_id").fetchall()
            return [self._course_row(r) for r in rows]
        finally:
            conn.close()

    def create_course(self, row: Dict[str, Any]) -> Dict[str, Any]:
        self._require_db()
        self._ensure_schema()
        conn = _get_conn()
        try:
            conn.execute(
                """
                INSERT INTO course_catalog (
                    course_id, provider_id, title, vertical_profile, age_band,
                    runtime, review_status, entitlement_scope, created_at
                ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)
                """,
                (
                    row["course_id"],
                    row["provider_id"],
                    row.get("title", ""),
                    row.get("vertical_profile", ""),
                    row.get("age_band", ""),
                    row.get("runtime", ""),
                    row.get("review_status", "draft"),
                    row.get("entitlement_scope", "course"),
                    row.get("created_at") or self._now_iso(),
                ),
            )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
        course = self.get_course(row["course_id"])
        return course if course else dict(row)

    def list_packages(self) -> List[Dict[str, Any]]:
        self._require_db()
        self._ensure_schema()
        conn = _get_conn()
        try:
            rows = conn.execute("SELECT * FROM course_packages ORDER BY package_id").fetchall()
            return [self._package_row(r) for r in rows]
        finally:
            conn.close()

    def get_course(self, course_id: str) -> Optional[Dict[str, Any]]:
        self._require_db()
        self._ensure_schema()
        conn = _get_conn()
        try:
            row = conn.execute("SELECT * FROM course_catalog WHERE course_id = %s", (course_id,)).fetchone()
            return self._course_row(row) if row else None
        finally:
            conn.close()

    def list_versions(self, course_id: Optional[str] = None) -> List[Dict[str, Any]]:
        self._require_db()
        self._ensure_schema()
        conn = _get_conn()
        try:
            if course_id:
                rows = conn.execute(
                    "SELECT * FROM course_versions WHERE course_id = %s ORDER BY version_no, created_at",
                    (course_id,),
                ).fetchall()
            else:
                rows = conn.execute("SELECT * FROM course_versions ORDER BY course_id, version_no").fetchall()
            return [self._version_row(r) for r in rows]
        finally:
            conn.close()

    def create_version(self, row: Dict[str, Any]) -> Dict[str, Any]:
        self._require_db()
        self._ensure_schema()
        conn = _get_conn()
        try:
            conn.execute(
                """
                INSERT INTO course_versions (
                    version_id, course_id, version_no, submitted_by, status,
                    change_summary, asset_refs, created_at
                ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
                """,
                (
                    row["version_id"],
                    row["course_id"],
                    int(row.get("version_no") or 1),
                    row.get("submitted_by", ""),
                    row.get("status", "submitted"),
                    row.get("change_summary", ""),
                    json.dumps(row.get("asset_refs", []), ensure_ascii=False),
                    row.get("created_at") or self._now_iso(),
                ),
            )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
        return self.list_versions(row["course_id"])[-1]

    def list_review_records(self, course_id: Optional[str] = None) -> List[Dict[str, Any]]:
        self._require_db()
        self._ensure_schema()
        conn = _get_conn()
        try:
            if course_id:
                rows = conn.execute(
                    "SELECT * FROM course_review_records WHERE course_id = %s ORDER BY created_at",
                    (course_id,),
                ).fetchall()
            else:
                rows = conn.execute("SELECT * FROM course_review_records ORDER BY created_at").fetchall()
            return [self._plain_row(r) for r in rows]
        finally:
            conn.close()

    def create_review_record(self, row: Dict[str, Any]) -> Dict[str, Any]:
        self._require_db()
        self._ensure_schema()
        conn = _get_conn()
        try:
            conn.execute(
                """
                INSERT INTO course_review_records (
                    review_id, course_id, version_id, reviewer_id, decision, notes, created_at
                ) VALUES (%s,%s,%s,%s,%s,%s,%s)
                """,
                (
                    row["review_id"],
                    row["course_id"],
                    row["version_id"],
                    row.get("reviewer_id", ""),
                    row.get("decision", ""),
                    row.get("notes", ""),
                    row.get("created_at") or self._now_iso(),
                ),
            )
            conn.execute(
                "UPDATE course_versions SET status = %s WHERE version_id = %s",
                (row.get("decision", ""), row["version_id"]),
            )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
        return self.list_review_records(row["course_id"])[-1]

    def list_entitlements(
        self,
        subject_type: Optional[str] = None,
        subject_id: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        self._require_db()
        self._ensure_schema()
        clauses: List[str] = []
        params: List[Any] = []
        if subject_type:
            clauses.append("subject_type = %s")
            params.append(subject_type)
        if subject_id:
            clauses.append("subject_id = %s")
            params.append(subject_id)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        conn = _get_conn()
        try:
            rows = conn.execute(
                f"SELECT * FROM course_entitlements {where} ORDER BY created_at, entitlement_id",
                tuple(params),
            ).fetchall()
            return [self._plain_row(r) for r in rows]
        finally:
            conn.close()

    def _insert_entitlement(self, conn, row: Dict[str, Any], *, on_conflict: str = "") -> None:
        conflict_sql = f"ON CONFLICT (entitlement_id) {on_conflict}" if on_conflict else ""
        conn.execute(
            f"""
            INSERT INTO course_entitlements (
                entitlement_id, subject_type, subject_id, target_type, target_id,
                source, valid_from, valid_until, status, source_ref, source_status,
                provider_id, amount_cents, currency, created_at
            ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
            {conflict_sql}
            """,
            (
                row["entitlement_id"],
                row.get("subject_type", ""),
                row.get("subject_id", ""),
                row.get("target_type", ""),
                row.get("target_id", ""),
                row.get("source", "platform_grant"),
                row.get("valid_from", ""),
                row.get("valid_until", ""),
                row.get("status", "active"),
                row.get("source_ref", ""),
                row.get("source_status", ""),
                row.get("provider_id", ""),
                int(row.get("amount_cents") or 0),
                row.get("currency", "CNY"),
                row.get("created_at") or self._now_iso(),
            ),
        )

    def create_entitlement(self, row: Dict[str, Any]) -> Dict[str, Any]:
        self._require_db()
        self._ensure_schema()
        conn = _get_conn()
        try:
            self._insert_entitlement(conn, row)
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
        matches = [item for item in self.list_entitlements(row["subject_type"], row["subject_id"]) if item["entitlement_id"] == row["entitlement_id"]]
        return matches[0] if matches else dict(row)

    def update_entitlement(self, entitlement_id: str, row: Dict[str, Any]) -> Dict[str, Any]:
        self._require_db()
        self._ensure_schema()
        conn = _get_conn()
        try:
            existing = conn.execute(
                "SELECT * FROM course_entitlements WHERE entitlement_id = %s",
                (entitlement_id,),
            ).fetchone()
            if not existing:
                raise ValueError("ENTITLEMENT_NOT_FOUND")
            conn.execute(
                """
                UPDATE course_entitlements
                SET status = %s,
                    source_status = %s,
                    source_ref = %s
                WHERE entitlement_id = %s
                """,
                (
                    row.get("status", existing.get("status", "active")),
                    row.get("source_status", existing.get("source_status", "")),
                    row.get("source_ref", existing.get("source_ref", "")),
                    entitlement_id,
                ),
            )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
        matches = [item for item in self.list_entitlements() if item["entitlement_id"] == entitlement_id]
        return matches[0] if matches else {"entitlement_id": entitlement_id, **row}

    def create_provider_settlement_event(self, row: Dict[str, Any]) -> Dict[str, Any]:
        self._require_db()
        self._ensure_schema()
        conn = _get_conn()
        try:
            conn.execute(
                """
                INSERT INTO course_provider_settlement_events (
                    settlement_event_id, provider_id, course_id, entitlement_id,
                    subject_type, subject_id, event_type, order_id, payment_id,
                    amount_cents, currency, status, source_ref, notes, settlement_batch_id, created_at
                ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                """,
                (
                    row["settlement_event_id"],
                    row.get("provider_id", ""),
                    row.get("course_id", ""),
                    row.get("entitlement_id", ""),
                    row.get("subject_type", ""),
                    row.get("subject_id", ""),
                    row.get("event_type", ""),
                    row.get("order_id", ""),
                    row.get("payment_id", ""),
                    int(row.get("amount_cents") or 0),
                    row.get("currency", "CNY"),
                    row.get("status", "pending_settlement"),
                    row.get("source_ref", ""),
                    row.get("notes", ""),
                    row.get("settlement_batch_id", ""),
                    row.get("created_at") or self._now_iso(),
                ),
            )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
        matches = [
            item
            for item in self.list_provider_settlement_events(row.get("provider_id", ""))
            if item["settlement_event_id"] == row["settlement_event_id"]
        ]
        return matches[0] if matches else dict(row)

    def list_provider_settlement_events(self, provider_id: Optional[str] = None) -> List[Dict[str, Any]]:
        self._require_db()
        self._ensure_schema()
        clauses = []
        params = []
        if provider_id:
            clauses.append("provider_id = %s")
            params.append(provider_id)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        conn = _get_conn()
        try:
            rows = conn.execute(
                f"SELECT * FROM course_provider_settlement_events {where} ORDER BY created_at, settlement_event_id",
                tuple(params),
            ).fetchall()
            return [self._plain_row(r) for r in rows]
        finally:
            conn.close()

    def create_provider_settlement_batch(self, row: Dict[str, Any]) -> Dict[str, Any]:
        self._require_db()
        self._ensure_schema()
        conn = _get_conn()
        try:
            existing = conn.execute(
                "SELECT * FROM course_provider_settlement_batches WHERE batch_id = %s",
                (row["batch_id"],),
            ).fetchone()
            if existing:
                return self._plain_row(existing)
            conn.execute(
                """
                INSERT INTO course_provider_settlement_batches (
                    batch_id, provider_id, event_ids, event_count, gross_amount_cents,
                    refund_amount_cents, net_amount_cents, currency, status, reviewed_by,
                    reviewed_at, review_notes, export_format, export_payload_hash,
                    notes, created_at, updated_at
                ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                """,
                (
                    row["batch_id"],
                    row.get("provider_id", ""),
                    row.get("event_ids", "[]"),
                    int(row.get("event_count") or 0),
                    int(row.get("gross_amount_cents") or 0),
                    int(row.get("refund_amount_cents") or 0),
                    int(row.get("net_amount_cents") or 0),
                    row.get("currency", "CNY"),
                    row.get("status", "pending_review"),
                    row.get("reviewed_by", ""),
                    row.get("reviewed_at", ""),
                    row.get("review_notes", ""),
                    row.get("export_format", ""),
                    row.get("export_payload_hash", ""),
                    row.get("notes", ""),
                    row.get("created_at") or self._now_iso(),
                    row.get("updated_at") or self._now_iso(),
                ),
            )
            for event_id in row.get("event_id_list") or []:
                conn.execute(
                    """
                    UPDATE course_provider_settlement_events
                    SET settlement_batch_id = %s
                    WHERE settlement_event_id = %s
                    """,
                    (row["batch_id"], event_id),
                )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
        matches = [item for item in self.list_provider_settlement_batches(row.get("provider_id", "")) if item["batch_id"] == row["batch_id"]]
        return matches[0] if matches else dict(row)

    def list_provider_settlement_batches(self, provider_id: Optional[str] = None) -> List[Dict[str, Any]]:
        self._require_db()
        self._ensure_schema()
        clauses = []
        params = []
        if provider_id:
            clauses.append("provider_id = %s")
            params.append(provider_id)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        conn = _get_conn()
        try:
            rows = conn.execute(
                f"SELECT * FROM course_provider_settlement_batches {where} ORDER BY created_at, batch_id",
                tuple(params),
            ).fetchall()
            return [self._plain_row(r) for r in rows]
        finally:
            conn.close()

    def update_provider_settlement_batch(self, batch_id: str, row: Dict[str, Any]) -> Dict[str, Any]:
        self._require_db()
        self._ensure_schema()
        conn = _get_conn()
        try:
            existing = conn.execute(
                "SELECT * FROM course_provider_settlement_batches WHERE batch_id = %s",
                (batch_id,),
            ).fetchone()
            if not existing:
                raise ValueError("SETTLEMENT_BATCH_NOT_FOUND")
            conn.execute(
                """
                UPDATE course_provider_settlement_batches
                SET status = %s,
                    reviewed_by = %s,
                    reviewed_at = %s,
                    review_notes = %s,
                    export_format = %s,
                    export_payload_hash = %s,
                    payout_status = %s,
                    payout_ref = %s,
                    payout_failure_reason = %s,
                    payout_retry_advisory = %s,
                    paid_at = %s,
                    updated_at = %s
                WHERE batch_id = %s
                """,
                (
                    row.get("status", existing.get("status", "pending_review")),
                    row.get("reviewed_by", existing.get("reviewed_by", "")),
                    row.get("reviewed_at", existing.get("reviewed_at", "")),
                    row.get("review_notes", existing.get("review_notes", "")),
                    row.get("export_format", existing.get("export_format", "")),
                    row.get("export_payload_hash", existing.get("export_payload_hash", "")),
                    row.get("payout_status", existing.get("payout_status", "")),
                    row.get("payout_ref", existing.get("payout_ref", "")),
                    row.get("payout_failure_reason", existing.get("payout_failure_reason", "")),
                    row.get("payout_retry_advisory", existing.get("payout_retry_advisory", "")),
                    row.get("paid_at", existing.get("paid_at", "")),
                    row.get("updated_at") or self._now_iso(),
                    batch_id,
                ),
            )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
        matches = [item for item in self.list_provider_settlement_batches() if item["batch_id"] == batch_id]
        return matches[0] if matches else {"batch_id": batch_id, **row}

    def create_settlement_payout_receipt(self, row: Dict[str, Any]) -> Dict[str, Any]:
        self._require_db()
        self._ensure_schema()
        conn = _get_conn()
        try:
            existing = conn.execute(
                """
                SELECT * FROM course_settlement_payout_receipts
                WHERE provider_id = %s AND payout_event_id = %s
                """,
                (row.get("provider_id", ""), row.get("payout_event_id", "")),
            ).fetchone()
            if existing:
                return self._plain_row(existing)
            conn.execute(
                """
                INSERT INTO course_settlement_payout_receipts (
                    receipt_id, provider_id, batch_id, payout_event_id, payout_status,
                    payout_ref, amount_cents, currency, failure_reason, retry_advisory,
                    raw_payload_hash, created_at
                ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                """,
                (
                    row["receipt_id"],
                    row.get("provider_id", ""),
                    row.get("batch_id", ""),
                    row.get("payout_event_id", ""),
                    row.get("payout_status", ""),
                    row.get("payout_ref", ""),
                    int(row.get("amount_cents") or 0),
                    row.get("currency", "CNY"),
                    row.get("failure_reason", ""),
                    row.get("retry_advisory", ""),
                    row.get("raw_payload_hash", ""),
                    row.get("created_at") or self._now_iso(),
                ),
            )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
        matches = [
            item
            for item in self.list_settlement_payout_receipts(row.get("provider_id", ""))
            if item["receipt_id"] == row["receipt_id"]
        ]
        return matches[0] if matches else dict(row)

    def list_settlement_payout_receipts(self, provider_id: Optional[str] = None) -> List[Dict[str, Any]]:
        self._require_db()
        self._ensure_schema()
        clauses = []
        params = []
        if provider_id:
            clauses.append("provider_id = %s")
            params.append(provider_id)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        conn = _get_conn()
        try:
            rows = conn.execute(
                f"SELECT * FROM course_settlement_payout_receipts {where} ORDER BY created_at, receipt_id",
                tuple(params),
            ).fetchall()
            return [self._plain_row(r) for r in rows]
        finally:
            conn.close()

    def upsert_provider_tax_profile(self, row: Dict[str, Any]) -> Dict[str, Any]:
        self._require_db()
        self._ensure_schema()
        conn = _get_conn()
        try:
            conn.execute(
                """
                INSERT INTO course_provider_tax_profiles (
                    tax_profile_id, provider_id, invoice_title, tax_id, bank_name,
                    bank_account, registered_address, contact_phone, status,
                    submitted_by, reviewed_by, reviewed_at, review_notes, created_at, updated_at
                ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                ON CONFLICT (tax_profile_id) DO UPDATE SET
                    invoice_title = EXCLUDED.invoice_title,
                    tax_id = EXCLUDED.tax_id,
                    bank_name = EXCLUDED.bank_name,
                    bank_account = EXCLUDED.bank_account,
                    registered_address = EXCLUDED.registered_address,
                    contact_phone = EXCLUDED.contact_phone,
                    status = EXCLUDED.status,
                    submitted_by = EXCLUDED.submitted_by,
                    reviewed_by = EXCLUDED.reviewed_by,
                    reviewed_at = EXCLUDED.reviewed_at,
                    review_notes = EXCLUDED.review_notes,
                    updated_at = EXCLUDED.updated_at
                """,
                (
                    row["tax_profile_id"],
                    row.get("provider_id", ""),
                    row.get("invoice_title", ""),
                    row.get("tax_id", ""),
                    row.get("bank_name", ""),
                    row.get("bank_account", ""),
                    row.get("registered_address", ""),
                    row.get("contact_phone", ""),
                    row.get("status", "submitted"),
                    row.get("submitted_by", ""),
                    row.get("reviewed_by", ""),
                    row.get("reviewed_at", ""),
                    row.get("review_notes", ""),
                    row.get("created_at") or self._now_iso(),
                    row.get("updated_at") or self._now_iso(),
                ),
            )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
        matches = [item for item in self.list_provider_tax_profiles(row.get("provider_id", "")) if item["tax_profile_id"] == row["tax_profile_id"]]
        return matches[0] if matches else dict(row)

    def list_provider_tax_profiles(self, provider_id: Optional[str] = None) -> List[Dict[str, Any]]:
        self._require_db()
        self._ensure_schema()
        clauses = []
        params = []
        if provider_id:
            clauses.append("provider_id = %s")
            params.append(provider_id)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        conn = _get_conn()
        try:
            rows = conn.execute(
                f"SELECT * FROM course_provider_tax_profiles {where} ORDER BY provider_id, updated_at, tax_profile_id",
                tuple(params),
            ).fetchall()
            return [self._plain_row(r) for r in rows]
        finally:
            conn.close()

    def create_settlement_invoice_request(self, row: Dict[str, Any]) -> Dict[str, Any]:
        self._require_db()
        self._ensure_schema()
        conn = _get_conn()
        try:
            existing = conn.execute(
                "SELECT * FROM course_settlement_invoice_requests WHERE invoice_request_id = %s",
                (row["invoice_request_id"],),
            ).fetchone()
            if existing:
                return self._plain_row(existing)
            conn.execute(
                """
                INSERT INTO course_settlement_invoice_requests (
                    invoice_request_id, provider_id, batch_id, tax_profile_id, invoice_type,
                    amount_cents, currency, status, requested_by, reviewed_by, reviewed_at,
                    review_notes, notes, created_at, updated_at
                ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                """,
                (
                    row["invoice_request_id"],
                    row.get("provider_id", ""),
                    row.get("batch_id", ""),
                    row.get("tax_profile_id", ""),
                    row.get("invoice_type", "general_vat"),
                    int(row.get("amount_cents") or 0),
                    row.get("currency", "CNY"),
                    row.get("status", "submitted"),
                    row.get("requested_by", ""),
                    row.get("reviewed_by", ""),
                    row.get("reviewed_at", ""),
                    row.get("review_notes", ""),
                    row.get("notes", ""),
                    row.get("created_at") or self._now_iso(),
                    row.get("updated_at") or self._now_iso(),
                ),
            )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
        matches = [item for item in self.list_settlement_invoice_requests(row.get("provider_id", "")) if item["invoice_request_id"] == row["invoice_request_id"]]
        return matches[0] if matches else dict(row)

    def update_settlement_invoice_request(self, invoice_request_id: str, row: Dict[str, Any]) -> Dict[str, Any]:
        self._require_db()
        self._ensure_schema()
        conn = _get_conn()
        try:
            existing = conn.execute(
                "SELECT * FROM course_settlement_invoice_requests WHERE invoice_request_id = %s",
                (invoice_request_id,),
            ).fetchone()
            if not existing:
                raise ValueError("INVOICE_REQUEST_NOT_FOUND")
            conn.execute(
                """
                UPDATE course_settlement_invoice_requests
                SET status = %s,
                    reviewed_by = %s,
                    reviewed_at = %s,
                    review_notes = %s,
                    updated_at = %s
                WHERE invoice_request_id = %s
                """,
                (
                    row.get("status", existing.get("status", "submitted")),
                    row.get("reviewed_by", existing.get("reviewed_by", "")),
                    row.get("reviewed_at", existing.get("reviewed_at", "")),
                    row.get("review_notes", existing.get("review_notes", "")),
                    row.get("updated_at") or self._now_iso(),
                    invoice_request_id,
                ),
            )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
        matches = [item for item in self.list_settlement_invoice_requests() if item["invoice_request_id"] == invoice_request_id]
        return matches[0] if matches else {"invoice_request_id": invoice_request_id, **row}

    def list_settlement_invoice_requests(
        self,
        provider_id: Optional[str] = None,
        batch_id: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        self._require_db()
        self._ensure_schema()
        clauses = []
        params = []
        if provider_id:
            clauses.append("provider_id = %s")
            params.append(provider_id)
        if batch_id:
            clauses.append("batch_id = %s")
            params.append(batch_id)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        conn = _get_conn()
        try:
            rows = conn.execute(
                f"SELECT * FROM course_settlement_invoice_requests {where} ORDER BY created_at, invoice_request_id",
                tuple(params),
            ).fetchall()
            return [self._plain_row(r) for r in rows]
        finally:
            conn.close()

    def create_settlement_invoice_attachment(self, row: Dict[str, Any]) -> Dict[str, Any]:
        self._require_db()
        self._ensure_schema()
        conn = _get_conn()
        try:
            existing = conn.execute(
                "SELECT * FROM course_settlement_invoice_attachments WHERE attachment_id = %s",
                (row["attachment_id"],),
            ).fetchone()
            if existing:
                return self._plain_row(existing)
            conn.execute(
                """
                INSERT INTO course_settlement_invoice_attachments (
                    attachment_id, provider_id, invoice_request_id, attachment_type,
                    uri, checksum, status, raw_payload_hash, created_at
                ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)
                """,
                (
                    row["attachment_id"],
                    row.get("provider_id", ""),
                    row.get("invoice_request_id", ""),
                    row.get("attachment_type", ""),
                    row.get("uri", ""),
                    row.get("checksum", ""),
                    row.get("status", "active"),
                    row.get("raw_payload_hash", ""),
                    row.get("created_at") or self._now_iso(),
                ),
            )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
        matches = [item for item in self.list_settlement_invoice_attachments(row.get("provider_id", "")) if item["attachment_id"] == row["attachment_id"]]
        return matches[0] if matches else dict(row)

    def list_settlement_invoice_attachments(
        self,
        provider_id: Optional[str] = None,
        invoice_request_id: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        self._require_db()
        self._ensure_schema()
        clauses = []
        params = []
        if provider_id:
            clauses.append("provider_id = %s")
            params.append(provider_id)
        if invoice_request_id:
            clauses.append("invoice_request_id = %s")
            params.append(invoice_request_id)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        conn = _get_conn()
        try:
            rows = conn.execute(
                f"SELECT * FROM course_settlement_invoice_attachments {where} ORDER BY created_at, attachment_id",
                tuple(params),
            ).fetchall()
            return [self._plain_row(r) for r in rows]
        finally:
            conn.close()

    def create_payment_webhook_receipt(self, row: Dict[str, Any]) -> Dict[str, Any]:
        self._require_db()
        self._ensure_schema()
        conn = _get_conn()
        try:
            existing = conn.execute(
                """
                SELECT * FROM course_payment_webhook_receipts
                WHERE provider_id = %s AND webhook_event_id = %s
                """,
                (row.get("provider_id", ""), row.get("webhook_event_id", "")),
            ).fetchone()
            if existing:
                return self._plain_row(existing)
            conn.execute(
                """
                INSERT INTO course_payment_webhook_receipts (
                    receipt_id, provider_id, adapter_id, webhook_event_id, event_type,
                    course_id, subject_type, subject_id, order_id, payment_id,
                    amount_cents, currency, signature_status, processing_status,
                    signature_version, failure_reason, raw_payload_hash, commerce_event_id,
                    created_at
                ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                """,
                (
                    row["receipt_id"],
                    row.get("provider_id", ""),
                    row.get("adapter_id", ""),
                    row.get("webhook_event_id", ""),
                    row.get("event_type", ""),
                    row.get("course_id", ""),
                    row.get("subject_type", ""),
                    row.get("subject_id", ""),
                    row.get("order_id", ""),
                    row.get("payment_id", ""),
                    int(row.get("amount_cents") or 0),
                    row.get("currency", "CNY"),
                    row.get("signature_status", ""),
                    row.get("processing_status", ""),
                    row.get("signature_version", ""),
                    row.get("failure_reason", ""),
                    row.get("raw_payload_hash", ""),
                    row.get("commerce_event_id", ""),
                    row.get("created_at") or self._now_iso(),
                ),
            )
            conn.execute(
                """
                INSERT INTO course_payment_webhook_idempotency (
                    idempotency_key, provider_id, webhook_event_id, receipt_id,
                    processing_status, created_at
                ) VALUES (%s,%s,%s,%s,%s,%s)
                ON CONFLICT (idempotency_key) DO NOTHING
                """,
                (
                    row.get("idempotency_key", ""),
                    row.get("provider_id", ""),
                    row.get("webhook_event_id", ""),
                    row["receipt_id"],
                    row.get("processing_status", ""),
                    row.get("created_at") or self._now_iso(),
                ),
            )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
        matches = [
            item
            for item in self.list_payment_webhook_receipts(row.get("provider_id", ""))
            if item["receipt_id"] == row["receipt_id"]
        ]
        return matches[0] if matches else dict(row)

    def update_payment_webhook_receipt(self, receipt_id: str, row: Dict[str, Any]) -> Dict[str, Any]:
        self._require_db()
        self._ensure_schema()
        conn = _get_conn()
        try:
            existing = conn.execute(
                "SELECT * FROM course_payment_webhook_receipts WHERE receipt_id = %s",
                (receipt_id,),
            ).fetchone()
            if not existing:
                raise ValueError("PAYMENT_WEBHOOK_RECEIPT_NOT_FOUND")
            conn.execute(
                """
                UPDATE course_payment_webhook_receipts
                SET processing_status = %s,
                    failure_reason = %s,
                    commerce_event_id = %s
                WHERE receipt_id = %s
                """,
                (
                    row.get("processing_status", existing.get("processing_status", "")),
                    row.get("failure_reason", existing.get("failure_reason", "")),
                    row.get("commerce_event_id", existing.get("commerce_event_id", "")),
                    receipt_id,
                ),
            )
            conn.execute(
                """
                UPDATE course_payment_webhook_idempotency
                SET processing_status = %s
                WHERE receipt_id = %s
                """,
                (row.get("processing_status", existing.get("processing_status", "")), receipt_id),
            )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
        matches = [item for item in self.list_payment_webhook_receipts() if item["receipt_id"] == receipt_id]
        return matches[0] if matches else {"receipt_id": receipt_id, **row}

    def list_payment_webhook_receipts(self, provider_id: Optional[str] = None) -> List[Dict[str, Any]]:
        self._require_db()
        self._ensure_schema()
        clauses = []
        params = []
        if provider_id:
            clauses.append("provider_id = %s")
            params.append(provider_id)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        conn = _get_conn()
        try:
            rows = conn.execute(
                f"SELECT * FROM course_payment_webhook_receipts {where} ORDER BY created_at, receipt_id",
                tuple(params),
            ).fetchall()
            return [self._plain_row(r) for r in rows]
        finally:
            conn.close()

    def _insert_payment_provider_config(self, conn, row: Dict[str, Any], *, on_conflict: str = "DO UPDATE") -> None:
        if on_conflict == "DO NOTHING":
            conflict_clause = "DO NOTHING"
        else:
            conflict_clause = """
            DO UPDATE SET
                channel_name = EXCLUDED.channel_name,
                status = EXCLUDED.status,
                priority = EXCLUDED.priority,
                secret_version = EXCLUDED.secret_version,
                secret_current = EXCLUDED.secret_current,
                secret_previous = EXCLUDED.secret_previous,
                rotation_started_at = EXCLUDED.rotation_started_at,
                rotation_expires_at = EXCLUDED.rotation_expires_at,
                signature_algorithm = EXCLUDED.signature_algorithm,
                updated_at = EXCLUDED.updated_at
            """
        conn.execute(
            f"""
            INSERT INTO course_payment_provider_configs (
                config_id, provider_id, adapter_id, channel_name, status, priority,
                secret_version, secret_current, secret_previous, rotation_started_at,
                rotation_expires_at, signature_algorithm, created_at, updated_at
            ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
            ON CONFLICT (config_id) {conflict_clause}
            """,
            (
                row["config_id"],
                row.get("provider_id", ""),
                row.get("adapter_id", ""),
                row.get("channel_name", ""),
                row.get("status", "active"),
                int(row.get("priority") or 100),
                row.get("secret_version", "v1"),
                row.get("secret_current", ""),
                row.get("secret_previous", ""),
                row.get("rotation_started_at", ""),
                row.get("rotation_expires_at", ""),
                row.get("signature_algorithm", "sha256_canonical_plus_secret"),
                row.get("created_at") or self._now_iso(),
                row.get("updated_at") or self._now_iso(),
            ),
        )

    def list_payment_provider_configs(self, provider_id: Optional[str] = None) -> List[Dict[str, Any]]:
        self._require_db()
        self._ensure_schema()
        clauses = []
        params = []
        if provider_id:
            clauses.append("provider_id = %s")
            params.append(provider_id)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        conn = _get_conn()
        try:
            rows = conn.execute(
                f"SELECT * FROM course_payment_provider_configs {where} ORDER BY provider_id, priority, adapter_id, config_id",
                tuple(params),
            ).fetchall()
            return [self._payment_provider_config_row(r) for r in rows]
        finally:
            conn.close()

    def upsert_payment_provider_config(self, row: Dict[str, Any]) -> Dict[str, Any]:
        self._require_db()
        self._ensure_schema()
        conn = _get_conn()
        try:
            self._insert_payment_provider_config(conn, row)
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
        matches = [item for item in self.list_payment_provider_configs(row.get("provider_id", "")) if item["config_id"] == row["config_id"]]
        return matches[0] if matches else dict(row)

    def rotate_payment_provider_secret(self, config_id: str, row: Dict[str, Any]) -> Dict[str, Any]:
        self._require_db()
        self._ensure_schema()
        conn = _get_conn()
        try:
            existing = conn.execute(
                "SELECT * FROM course_payment_provider_configs WHERE config_id = %s",
                (config_id,),
            ).fetchone()
            if not existing:
                raise ValueError("PAYMENT_PROVIDER_CONFIG_NOT_FOUND")
            conn.execute(
                """
                UPDATE course_payment_provider_configs
                SET secret_previous = secret_current,
                    secret_current = %s,
                    secret_version = %s,
                    rotation_started_at = %s,
                    rotation_expires_at = %s,
                    updated_at = %s
                WHERE config_id = %s
                """,
                (
                    row.get("secret_current", ""),
                    row.get("secret_version", existing.get("secret_version", "")),
                    row.get("rotation_started_at", ""),
                    row.get("rotation_expires_at", ""),
                    row.get("updated_at") or self._now_iso(),
                    config_id,
                ),
            )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
        matches = [item for item in self.list_payment_provider_configs() if item["config_id"] == config_id]
        return matches[0] if matches else {"config_id": config_id, **row}

    def publish_course_version(self, row: Dict[str, Any]) -> Dict[str, Any]:
        self._require_db()
        self._ensure_schema()
        conn = _get_conn()
        try:
            version = conn.execute(
                "SELECT * FROM course_versions WHERE course_id = %s AND version_id = %s",
                (row["course_id"], row["version_id"]),
            ).fetchone()
            if not version:
                raise ValueError("VERSION_NOT_FOUND")
            if version["status"] != "approved":
                raise ValueError("VERSION_NOT_APPROVED")
            event_id = row["event_id"]
            published_at = row.get("created_at") or self._now_iso()
            actor_id = row.get("actor_id", "")
            conn.execute(
                """
                UPDATE course_catalog
                SET review_status = 'published',
                    published_version_id = %s,
                    published_at = %s,
                    published_by = %s
                WHERE course_id = %s
                """,
                (row["version_id"], published_at, actor_id, row["course_id"]),
            )
            conn.execute(
                """
                INSERT INTO course_publication_events (
                    event_id, course_id, version_id, action, actor_id, notes, created_at
                ) VALUES (%s,%s,%s,%s,%s,%s,%s)
                """,
                (
                    event_id,
                    row["course_id"],
                    row["version_id"],
                    row.get("action", "published"),
                    actor_id,
                    row.get("notes", ""),
                    published_at,
                ),
            )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
        return self.list_publication_events(row["course_id"])[-1]

    def list_publication_events(self, course_id: Optional[str] = None) -> List[Dict[str, Any]]:
        self._require_db()
        self._ensure_schema()
        conn = _get_conn()
        try:
            if course_id:
                rows = conn.execute(
                    "SELECT * FROM course_publication_events WHERE course_id = %s ORDER BY created_at, event_id",
                    (course_id,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM course_publication_events ORDER BY created_at, event_id"
                ).fetchall()
            return [self._plain_row(r) for r in rows]
        finally:
            conn.close()

    def list_developer_apps(self) -> List[Dict[str, Any]]:
        self._require_db()
        self._ensure_schema()
        conn = _get_conn()
        try:
            rows = conn.execute("SELECT * FROM developer_apps ORDER BY app_id").fetchall()
            return [self._developer_app_row(r) for r in rows]
        finally:
            conn.close()

    def list_runtime_configs(self, course_id: Optional[str] = None) -> List[Dict[str, Any]]:
        self._require_db()
        self._ensure_schema()
        conn = _get_conn()
        try:
            if course_id:
                rows = conn.execute(
                    "SELECT * FROM course_runtime_configs WHERE course_id = %s ORDER BY created_at, runtime_id",
                    (course_id,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM course_runtime_configs ORDER BY course_id, created_at, runtime_id"
                ).fetchall()
            return [self._runtime_row(r) for r in rows]
        finally:
            conn.close()

    def _insert_launch_event(self, conn, row: Dict[str, Any], *, on_conflict: str = "") -> None:
        conflict_sql = f"ON CONFLICT (launch_event_id) {on_conflict}" if on_conflict else ""
        conn.execute(
            f"""
            INSERT INTO course_launch_events (
                launch_event_id, course_id, runtime_id, subject_type, subject_id,
                actor_id, allowed, reason, launch_session_id, launch_url,
                launch_payload_hash, signature_status, created_at
            ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
            {conflict_sql}
            """,
            (
                row["launch_event_id"],
                row.get("course_id", ""),
                row.get("runtime_id", ""),
                row.get("subject_type", ""),
                row.get("subject_id", ""),
                row.get("actor_id", ""),
                bool(row.get("allowed", False)),
                row.get("reason", ""),
                row.get("launch_session_id", ""),
                row.get("launch_url", ""),
                row.get("launch_payload_hash", ""),
                row.get("signature_status", ""),
                row.get("created_at") or self._now_iso(),
            ),
        )

    def create_launch_event(self, row: Dict[str, Any]) -> Dict[str, Any]:
        self._require_db()
        self._ensure_schema()
        conn = _get_conn()
        try:
            self._insert_launch_event(conn, row)
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
        matches = [item for item in self.list_launch_events(row["course_id"]) if item["launch_event_id"] == row["launch_event_id"]]
        return matches[0] if matches else dict(row)

    def list_launch_events(self, course_id: Optional[str] = None) -> List[Dict[str, Any]]:
        self._require_db()
        self._ensure_schema()
        conn = _get_conn()
        try:
            if course_id:
                rows = conn.execute(
                    "SELECT * FROM course_launch_events WHERE course_id = %s ORDER BY created_at, launch_event_id",
                    (course_id,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM course_launch_events ORDER BY created_at, launch_event_id"
                ).fetchall()
            return [self._plain_row(r) for r in rows]
        finally:
            conn.close()

    def create_asset_manifest(self, row: Dict[str, Any]) -> Dict[str, Any]:
        self._require_db()
        self._ensure_schema()
        conn = _get_conn()
        try:
            conn.execute(
                """
                INSERT INTO course_asset_manifests (
                    asset_id, course_id, version_id, provider_id, asset_type,
                    uri, checksum, status, asset_metadata, submitted_by,
                    created_at, updated_at
                ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                """,
                (
                    row["asset_id"],
                    row.get("course_id", ""),
                    row.get("version_id", ""),
                    row.get("provider_id", ""),
                    row.get("asset_type", "lesson_manifest"),
                    row.get("uri", ""),
                    row.get("checksum", ""),
                    row.get("status", "pending_review"),
                    json.dumps(row.get("asset_metadata", {}), ensure_ascii=False),
                    row.get("submitted_by", ""),
                    row.get("created_at") or self._now_iso(),
                    row.get("updated_at") or row.get("created_at") or self._now_iso(),
                ),
            )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
        matches = [item for item in self.list_asset_manifests(row["course_id"]) if item["asset_id"] == row["asset_id"]]
        return matches[0] if matches else dict(row)

    def list_asset_manifests(
        self,
        course_id: Optional[str] = None,
        provider_id: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        self._require_db()
        self._ensure_schema()
        conn = _get_conn()
        try:
            clauses = []
            params = []
            if course_id:
                clauses.append("course_id = %s")
                params.append(course_id)
            if provider_id:
                clauses.append("provider_id = %s")
                params.append(provider_id)
            where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
            rows = conn.execute(
                f"""
                SELECT * FROM course_asset_manifests
                {where_sql}
                ORDER BY created_at, asset_id
                """,
                tuple(params),
            ).fetchall()
            return [self._asset_manifest_row(r) for r in rows]
        finally:
            conn.close()

    def update_asset_manifest_status(self, asset_id: str, row: Dict[str, Any]) -> Dict[str, Any]:
        self._require_db()
        self._ensure_schema()
        conn = _get_conn()
        try:
            existing = conn.execute(
                "SELECT * FROM course_asset_manifests WHERE asset_id = %s",
                (asset_id,),
            ).fetchone()
            if not existing:
                raise ValueError("ASSET_NOT_FOUND")
            metadata = self._loads(existing.get("asset_metadata"), {})
            metadata.update(row.get("asset_metadata") or {})
            conn.execute(
                """
                UPDATE course_asset_manifests
                SET status = %s,
                    asset_metadata = %s,
                    updated_at = %s
                WHERE asset_id = %s
                """,
                (
                    row.get("status", existing.get("status", "pending_review")),
                    json.dumps(metadata, ensure_ascii=False),
                    row.get("updated_at") or self._now_iso(),
                    asset_id,
                ),
            )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
        matches = [item for item in self.list_asset_manifests() if item["asset_id"] == asset_id]
        return matches[0] if matches else {"asset_id": asset_id, **row}

    def get_launch_event_by_session(self, launch_session_id: str) -> Optional[Dict[str, Any]]:
        self._require_db()
        self._ensure_schema()
        conn = _get_conn()
        try:
            row = conn.execute(
                "SELECT * FROM course_launch_events WHERE launch_session_id = %s AND allowed = TRUE",
                (launch_session_id,),
            ).fetchone()
            return self._plain_row(row) if row else None
        finally:
            conn.close()

    def create_learning_event(self, row: Dict[str, Any]) -> Dict[str, Any]:
        self._require_db()
        self._ensure_schema()
        conn = _get_conn()
        try:
            existing = conn.execute(
                "SELECT * FROM course_learning_events WHERE event_id = %s",
                (row["event_id"],),
            ).fetchone()
            if existing:
                return self._learning_row(existing)
            conn.execute(
                """
                INSERT INTO course_learning_events (
                    event_id, course_id, launch_session_id, subject_type, subject_id,
                    actor_id, verb, object_type, object_id, score, progress,
                    source_runtime, trusted_source, status, occurred_at,
                    standard_protocol, statement_id, raw_statement_hash, ingest_status,
                    ingest_notes, created_at
                ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                """,
                (
                    row["event_id"],
                    row["course_id"],
                    row.get("launch_session_id", ""),
                    row.get("subject_type", ""),
                    row.get("subject_id", ""),
                    row.get("actor_id", ""),
                    row.get("verb", ""),
                    row.get("object_type", ""),
                    row.get("object_id", ""),
                    row.get("score"),
                    row.get("progress"),
                    row.get("source_runtime", ""),
                    bool(row.get("trusted_source", False)),
                    row.get("status", "active"),
                    row.get("occurred_at", ""),
                    row.get("standard_protocol", ""),
                    row.get("statement_id", ""),
                    row.get("raw_statement_hash", ""),
                    row.get("ingest_status", ""),
                    row.get("ingest_notes", ""),
                    row.get("created_at") or self._now_iso(),
                ),
            )
            progress_value = row.get("progress")
            if row.get("verb") == "completed":
                progress_value = 1.0
            progress_value = max(0.0, min(float(progress_value or 0), 1.0))
            progress_id = f"progress-{row['course_id']}-{row.get('subject_type', '')}-{row.get('subject_id', '')}"
            conn.execute(
                """
                INSERT INTO course_learning_progress (
                    progress_id, course_id, subject_type, subject_id, progress, score,
                    last_event_id, last_verb, updated_at
                ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)
                ON CONFLICT (course_id, subject_type, subject_id)
                DO UPDATE SET
                    progress = GREATEST(course_learning_progress.progress, EXCLUDED.progress),
                    score = COALESCE(EXCLUDED.score, course_learning_progress.score),
                    last_event_id = EXCLUDED.last_event_id,
                    last_verb = EXCLUDED.last_verb,
                    updated_at = EXCLUDED.updated_at
                """,
                (
                    progress_id,
                    row["course_id"],
                    row.get("subject_type", ""),
                    row.get("subject_id", ""),
                    progress_value,
                    row.get("score"),
                    row["event_id"],
                    row.get("verb", ""),
                    row.get("occurred_at") or self._now_iso(),
                ),
            )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
        matches = [item for item in self.list_learning_events(row["course_id"]) if item["event_id"] == row["event_id"]]
        return matches[0] if matches else dict(row)

    def list_learning_events(self, course_id: Optional[str] = None) -> List[Dict[str, Any]]:
        self._require_db()
        self._ensure_schema()
        conn = _get_conn()
        try:
            if course_id:
                rows = conn.execute(
                    "SELECT * FROM course_learning_events WHERE course_id = %s ORDER BY occurred_at, event_id",
                    (course_id,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM course_learning_events ORDER BY occurred_at, event_id"
                ).fetchall()
            return [self._learning_row(r) for r in rows]
        finally:
            conn.close()

    def list_learning_progress(self, course_id: Optional[str] = None) -> List[Dict[str, Any]]:
        self._require_db()
        self._ensure_schema()
        conn = _get_conn()
        try:
            if course_id:
                rows = conn.execute(
                    "SELECT * FROM course_learning_progress WHERE course_id = %s ORDER BY subject_type, subject_id",
                    (course_id,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM course_learning_progress ORDER BY course_id, subject_type, subject_id"
                ).fetchall()
            return [self._learning_row(r) for r in rows]
        finally:
            conn.close()

    def _insert_provider_onboarding_request(self, conn, row: Dict[str, Any], *, on_conflict: str = "") -> None:
        conflict_sql = f"ON CONFLICT (request_id) {on_conflict}" if on_conflict else ""
        conn.execute(
            f"""
            INSERT INTO provider_onboarding_requests (
                request_id, provider_id, display_name, legal_name, contact_email,
                desired_profiles, status, notes, submitted_at, updated_at
            ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
            {conflict_sql}
            """,
            (
                row["request_id"],
                row.get("provider_id", ""),
                row.get("display_name", ""),
                row.get("legal_name", ""),
                row.get("contact_email", ""),
                json.dumps(row.get("desired_profiles", []), ensure_ascii=False),
                row.get("status", "submitted"),
                row.get("notes", ""),
                row.get("submitted_at") or self._now_iso(),
                row.get("updated_at") or row.get("submitted_at") or self._now_iso(),
            ),
        )

    def create_provider_onboarding_request(self, row: Dict[str, Any]) -> Dict[str, Any]:
        self._require_db()
        self._ensure_schema()
        conn = _get_conn()
        try:
            existing = conn.execute(
                "SELECT * FROM provider_onboarding_requests WHERE request_id = %s",
                (row["request_id"],),
            ).fetchone()
            if existing:
                return self._onboarding_row(existing)
            self._insert_provider_onboarding_request(conn, row)
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
        matches = [item for item in self.list_provider_onboarding_requests() if item["request_id"] == row["request_id"]]
        return matches[0] if matches else dict(row)

    def update_provider_onboarding_request(self, request_id: str, row: Dict[str, Any]) -> Dict[str, Any]:
        self._require_db()
        self._ensure_schema()
        conn = _get_conn()
        try:
            existing = conn.execute(
                "SELECT * FROM provider_onboarding_requests WHERE request_id = %s",
                (request_id,),
            ).fetchone()
            if not existing:
                raise ValueError("PROVIDER_ONBOARDING_REQUEST_NOT_FOUND")
            conn.execute(
                """
                UPDATE provider_onboarding_requests
                SET provider_id=%s, status=%s, notes=%s, updated_at=%s
                WHERE request_id=%s
                """,
                (
                    row.get("provider_id", existing["provider_id"]),
                    row.get("status", existing["status"]),
                    row.get("notes", existing["notes"]),
                    row.get("updated_at") or self._now_iso(),
                    request_id,
                ),
            )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
        return next((item for item in self.list_provider_onboarding_requests() if item["request_id"] == request_id), dict(row))

    def list_provider_onboarding_requests(self, status: Optional[str] = None) -> List[Dict[str, Any]]:
        self._require_db()
        self._ensure_schema()
        conn = _get_conn()
        try:
            if status:
                rows = conn.execute(
                    "SELECT * FROM provider_onboarding_requests WHERE status = %s ORDER BY submitted_at, request_id",
                    (status,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM provider_onboarding_requests ORDER BY submitted_at, request_id"
                ).fetchall()
            return [self._onboarding_row(r) for r in rows]
        finally:
            conn.close()

    def _insert_provider_console_user(self, conn, row: Dict[str, Any], *, on_conflict: str = "") -> None:
        conflict_sql = f"ON CONFLICT (console_user_id) {on_conflict}" if on_conflict else ""
        conn.execute(
            f"""
            INSERT INTO provider_console_users (
                console_user_id, actor_id, provider_id, role, status,
                menu_items, created_at, updated_at
            ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
            {conflict_sql}
            """,
            (
                row["console_user_id"],
                row.get("actor_id", ""),
                row.get("provider_id", ""),
                row.get("role", "viewer"),
                row.get("status", "active"),
                json.dumps(row.get("menu_items", []), ensure_ascii=False),
                row.get("created_at") or self._now_iso(),
                row.get("updated_at") or row.get("created_at") or self._now_iso(),
            ),
        )

    def list_provider_console_users(
        self,
        actor_id: Optional[str] = None,
        provider_id: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        self._require_db()
        self._ensure_schema()
        clauses: List[str] = []
        params: List[Any] = []
        if actor_id:
            clauses.append("actor_id = %s")
            params.append(actor_id)
        if provider_id:
            clauses.append("provider_id = %s")
            params.append(provider_id)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        conn = _get_conn()
        try:
            rows = conn.execute(
                f"SELECT * FROM provider_console_users {where} ORDER BY provider_id, actor_id",
                tuple(params),
            ).fetchall()
            return [self._console_user_row(r) for r in rows]
        finally:
            conn.close()

    def upsert_provider_console_user(self, row: Dict[str, Any]) -> Dict[str, Any]:
        self._require_db()
        self._ensure_schema()
        conn = _get_conn()
        try:
            self._insert_provider_console_user(conn, row, on_conflict="DO UPDATE SET role=EXCLUDED.role, status=EXCLUDED.status, menu_items=EXCLUDED.menu_items, updated_at=EXCLUDED.updated_at")
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
        users = self.list_provider_console_users(row.get("actor_id"), row.get("provider_id"))
        return users[0] if users else dict(row)

    def create_school_course_request(self, row: Dict[str, Any]) -> Dict[str, Any]:
        self._require_db()
        self._ensure_schema()
        conn = _get_conn()
        try:
            existing = conn.execute(
                "SELECT * FROM course_school_course_requests WHERE request_id = %s",
                (row["request_id"],),
            ).fetchone()
            if existing:
                return self._plain_row(existing)
            conn.execute(
                """
                INSERT INTO course_school_course_requests (
                    request_id, school_id, course_id, provider_id, requested_by,
                    subject_type, subject_id, status, reason, review_notes,
                    reviewed_by, entitlement_id, submitted_at, updated_at
                ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                """,
                (
                    row["request_id"],
                    row.get("school_id", ""),
                    row.get("course_id", ""),
                    row.get("provider_id", ""),
                    row.get("requested_by", ""),
                    row.get("subject_type", "tenant"),
                    row.get("subject_id", ""),
                    row.get("status", "submitted"),
                    row.get("reason", ""),
                    row.get("review_notes", ""),
                    row.get("reviewed_by", ""),
                    row.get("entitlement_id", ""),
                    row.get("submitted_at") or self._now_iso(),
                    row.get("updated_at") or self._now_iso(),
                ),
            )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
        return next((item for item in self.list_school_course_requests() if item["request_id"] == row["request_id"]), dict(row))

    def update_school_course_request(self, request_id: str, row: Dict[str, Any]) -> Dict[str, Any]:
        self._require_db()
        self._ensure_schema()
        conn = _get_conn()
        try:
            existing = conn.execute(
                "SELECT * FROM course_school_course_requests WHERE request_id = %s",
                (request_id,),
            ).fetchone()
            if not existing:
                raise ValueError("SCHOOL_COURSE_REQUEST_NOT_FOUND")
            conn.execute(
                """
                UPDATE course_school_course_requests
                SET status=%s, review_notes=%s, reviewed_by=%s, entitlement_id=%s, updated_at=%s
                WHERE request_id=%s
                """,
                (
                    row.get("status", existing["status"]),
                    row.get("review_notes", existing["review_notes"]),
                    row.get("reviewed_by", existing["reviewed_by"]),
                    row.get("entitlement_id", existing["entitlement_id"]),
                    row.get("updated_at") or self._now_iso(),
                    request_id,
                ),
            )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
        return next((item for item in self.list_school_course_requests() if item["request_id"] == request_id), dict(row))

    def list_school_course_requests(
        self,
        school_id: Optional[str] = None,
        status: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        self._require_db()
        self._ensure_schema()
        clauses: List[str] = []
        params: List[Any] = []
        if school_id:
            clauses.append("school_id = %s")
            params.append(school_id)
        if status:
            clauses.append("status = %s")
            params.append(status)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        conn = _get_conn()
        try:
            rows = conn.execute(
                f"SELECT * FROM course_school_course_requests {where} ORDER BY submitted_at, request_id",
                tuple(params),
            ).fetchall()
            return [self._plain_row(r) for r in rows]
        finally:
            conn.close()

    def create_course_support_request(self, row: Dict[str, Any]) -> Dict[str, Any]:
        self._require_db()
        self._ensure_schema()
        conn = _get_conn()
        try:
            existing = conn.execute(
                "SELECT * FROM course_support_requests WHERE support_request_id = %s",
                (row["support_request_id"],),
            ).fetchone()
            if existing:
                return self._plain_row(existing)
            conn.execute(
                """
                INSERT INTO course_support_requests (
                    support_request_id, requester_role, requester_id, related_type, related_id,
                    title, description, status, priority, assigned_to, resolution_notes,
                    submitted_at, updated_at
                ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                """,
                (
                    row["support_request_id"],
                    row.get("requester_role", ""),
                    row.get("requester_id", ""),
                    row.get("related_type", ""),
                    row.get("related_id", ""),
                    row.get("title", ""),
                    row.get("description", ""),
                    row.get("status", "submitted"),
                    row.get("priority", "normal"),
                    row.get("assigned_to", ""),
                    row.get("resolution_notes", ""),
                    row.get("submitted_at") or self._now_iso(),
                    row.get("updated_at") or self._now_iso(),
                ),
            )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
        return next((item for item in self.list_course_support_requests() if item["support_request_id"] == row["support_request_id"]), dict(row))

    def update_course_support_request(self, support_request_id: str, row: Dict[str, Any]) -> Dict[str, Any]:
        self._require_db()
        self._ensure_schema()
        conn = _get_conn()
        try:
            existing = conn.execute(
                "SELECT * FROM course_support_requests WHERE support_request_id = %s",
                (support_request_id,),
            ).fetchone()
            if not existing:
                raise ValueError("COURSE_SUPPORT_REQUEST_NOT_FOUND")
            conn.execute(
                """
                UPDATE course_support_requests
                SET status=%s, assigned_to=%s, resolution_notes=%s, updated_at=%s
                WHERE support_request_id=%s
                """,
                (
                    row.get("status", existing["status"]),
                    row.get("assigned_to", existing["assigned_to"]),
                    row.get("resolution_notes", existing["resolution_notes"]),
                    row.get("updated_at") or self._now_iso(),
                    support_request_id,
                ),
            )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
        return next((item for item in self.list_course_support_requests() if item["support_request_id"] == support_request_id), dict(row))

    def list_course_support_requests(
        self,
        requester_role: Optional[str] = None,
        requester_id: Optional[str] = None,
        status: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        self._require_db()
        self._ensure_schema()
        clauses: List[str] = []
        params: List[Any] = []
        if requester_role:
            clauses.append("requester_role = %s")
            params.append(requester_role)
        if requester_id:
            clauses.append("requester_id = %s")
            params.append(requester_id)
        if status:
            clauses.append("status = %s")
            params.append(status)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        conn = _get_conn()
        try:
            rows = conn.execute(
                f"SELECT * FROM course_support_requests {where} ORDER BY submitted_at, support_request_id",
                tuple(params),
            ).fetchall()
            return [self._plain_row(r) for r in rows]
        finally:
            conn.close()

    # ── Teacher Training domain (in-memory fallback for local dev) ─────────
    def list_training_courses(self) -> List[Dict[str, Any]]:
        from services.course_open_platform_seed_data import _TRAINING_COURSES
        return list(_TRAINING_COURSES)

    def list_training_enrollments(self, actor_id: Optional[str] = None) -> List[Dict[str, Any]]:
        from services.course_open_platform_seed_data import _TRAINING_ENROLLMENTS
        rows = list(_TRAINING_ENROLLMENTS)
        if actor_id:
            rows = [r for r in rows if r.get("actor_id") == actor_id]
        return rows

    def create_training_enrollment(self, row: Dict[str, Any]) -> Dict[str, Any]:
        from services.course_open_platform_seed_data import _TRAINING_ENROLLMENTS
        import uuid as _uuid
        training_course_id = row.get("training_course_id", "")
        actor_id = row.get("actor_id", "")
        for existing in _TRAINING_ENROLLMENTS:
            if existing.get("training_course_id") == training_course_id and existing.get("actor_id") == actor_id:
                return dict(existing)
        import datetime as _dt
        record = {
            "enrollment_id": "enr-" + _uuid.uuid4().hex[:12],
            "training_course_id": training_course_id,
            "actor_id": actor_id,
            "status": "in_progress",
            "enrolled_at": _dt.datetime.utcnow().isoformat() + "Z",
            "completed_at": None,
        }
        _TRAINING_ENROLLMENTS.append(record)
        return dict(record)

    def complete_training_enrollment(self, enrollment_id: str) -> Dict[str, Any]:
        from services.course_open_platform_seed_data import _TRAINING_ENROLLMENTS, _TRAINING_COMPLETIONS
        import datetime as _dt
        for enr in _TRAINING_ENROLLMENTS:
            if enr.get("enrollment_id") == enrollment_id:
                enr["status"] = "completed"
                enr["completed_at"] = _dt.datetime.utcnow().isoformat() + "Z"
                _TRAINING_COMPLETIONS.append(dict(enr))
                return dict(enr)
        raise ValueError("TRAINING_ENROLLMENT_NOT_FOUND")

    def list_training_completions(self, actor_id: Optional[str] = None) -> List[Dict[str, Any]]:
        from services.course_open_platform_seed_data import _TRAINING_COMPLETIONS
        rows = list(_TRAINING_COMPLETIONS)
        if actor_id:
            rows = [r for r in rows if r.get("actor_id") == actor_id]
        return rows

    # ── Certificate domain (in-memory fallback for local dev) ─────────────
    def list_certificate_templates(self) -> List[Dict[str, Any]]:
        from services.course_open_platform_seed_data import _CERTIFICATE_TEMPLATES
        return list(_CERTIFICATE_TEMPLATES)

    def list_certificate_issuances(self, actor_id: Optional[str] = None) -> List[Dict[str, Any]]:
        from services.course_open_platform_seed_data import _CERTIFICATE_ISSUANCES
        rows = list(_CERTIFICATE_ISSUANCES)
        if actor_id:
            rows = [r for r in rows if r.get("actor_id") == actor_id]
        return rows

    def issue_certificate(self, row: Dict[str, Any]) -> Dict[str, Any]:
        from services.course_open_platform_seed_data import _CERTIFICATE_ISSUANCES, _CERTIFICATE_TEMPLATES
        import uuid as _uuid
        import datetime as _dt
        template_id = row.get("template_id", "")
        actor_id = row.get("actor_id", "")
        for existing in _CERTIFICATE_ISSUANCES:
            if existing.get("template_id") == template_id and existing.get("actor_id") == actor_id:
                return dict(existing)
        template = next((t for t in _CERTIFICATE_TEMPLATES if t.get("template_id") == template_id), {})
        record = {
            "issuance_id": "cert-" + _uuid.uuid4().hex[:12],
            "template_id": template_id,
            "actor_id": actor_id,
            "title": template.get("title", ""),
            "issuer_name": template.get("issuer_name", "OneTake 教育科技平台"),
            "badge_url": template.get("badge_url", ""),
            "issued_at": _dt.datetime.utcnow().isoformat() + "Z",
            "valid_until": None,
            "status": "active",
        }
        _CERTIFICATE_ISSUANCES.append(record)
        return dict(record)

    def verify_certificate(self, issuance_id: str) -> Dict[str, Any]:
        from services.course_open_platform_seed_data import _CERTIFICATE_ISSUANCES
        for cert in _CERTIFICATE_ISSUANCES:
            if cert.get("issuance_id") == issuance_id:
                return {"valid": cert.get("status") == "active", "certificate": dict(cert)}
        return {"valid": False, "certificate": None}
