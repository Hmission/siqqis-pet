"""cross_validator 漂移过滤测试：运行时产物快照路径与 legacy 文档别名解析。
"""
from __future__ import annotations

from scripts.governance.cross_validator import _LEGACY_DOC_ALIASES, _is_runtime_artifact


def test_adr_diagnostic_scripts_are_snapshot_paths():
    assert _is_runtime_artifact("scripts/agent/_adr717_s1p_sample.py")
    assert _is_runtime_artifact("scripts/agent/_adr76_diagnose.py")


def test_relative_import_fixture_paths_are_snapshot_paths():
    assert _is_runtime_artifact("a/b/c/d.py")
    assert _is_runtime_artifact("a/b/c/__init__.py")


def test_real_agent_paths_remain_active_drift_candidates():
    assert not _is_runtime_artifact("scripts/agent/project_search.py")


def test_user_role_adr_legacy_test_paths_resolve_to_wave_guards():
    assert (
        _LEGACY_DOC_ALIASES["tests/auth/test_no_direct_user_role_read_in_business.py"]
        == "tests/auth/test_wave_c1_no_direct_user_role_read.py"
    )
    assert (
        _LEGACY_DOC_ALIASES["tests/api/test_admin_users_list_returns_tenant_roles.py"]
        == "tests/auth/test_wave_c2_tenant_roles_response.py"
    )
    assert (
        _LEGACY_DOC_ALIASES["tests/auth/test_json_backend_memberships.py"]
        == "tests/auth/test_wave_c5_json_memberships.py"
    )
