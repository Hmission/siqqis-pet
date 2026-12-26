"""scoped commit 治理测试：verify_scoped_commit 匹配校验与 stage_allowed_checkpoint 分类。
"""
from scripts.governance import stage_allowed_checkpoint as stage
from scripts.governance import verify_scoped_commit as scoped


def test_verify_scoped_commit_passes_exact_match():
    result = scoped.verify_scoped_commit(
        ["docs/a.md", "scripts/b.py"],
        staged_paths=["scripts/b.py", "docs/a.md"],
    )

    assert result["ok"] is True
    assert result["extra_staged"] == []
    assert result["missing_staged"] == []


def test_verify_scoped_commit_reports_extra_and_missing():
    result = scoped.verify_scoped_commit(
        ["docs/a.md", "scripts/b.py"],
        staged_paths=["docs/a.md", "foreign/c.py"],
    )

    assert result["ok"] is False
    assert result["extra_staged"] == ["foreign/c.py"]
    assert result["missing_staged"] == ["scripts/b.py"]


def test_stage_plan_classifies_foreign_and_runtime(monkeypatch):
    monkeypatch.setattr(
        stage,
        "_parse_porcelain",
        lambda: [
            {"status": " M", "path": "docs/owned.md"},
            {"status": " M", "path": "data/runtime.json"},
            {"status": " M", "path": "docs/foreign.md"},
        ],
    )
    monkeypatch.setattr(stage, "is_runtime_artifact", lambda path: path.startswith("data/"))

    plan = stage.build_plan({"docs/owned.md", "data/runtime.json"})

    assert [item["path"] for item in plan["allowed"]] == ["docs/owned.md"]
    assert [item["path"] for item in plan["blocked"]] == ["data/runtime.json"]
    assert [item["path"] for item in plan["foreign"]] == ["docs/foreign.md"]
    assert plan["counts"] == {"allowed": 1, "blocked": 1, "review": 0, "foreign": 1}


def test_staged_paths_filters_untracked_foreign():
    items = [
        {"status": "M ", "path": "staged.py"},
        {"status": " M", "path": "unstaged.py"},
        {"status": "??", "path": "new.py"},
    ]

    assert stage._staged_paths(items) == ["staged.py"]
