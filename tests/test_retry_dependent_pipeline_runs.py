from __future__ import annotations

import importlib.util
import sys
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT_PATH = REPO_ROOT / "scripts" / "azure_devops" / "retry_dependent_pipeline_runs.py"
SPEC = importlib.util.spec_from_file_location("retry_dependent_pipeline_runs", SCRIPT_PATH)
assert SPEC is not None
retry_dependent_pipeline_runs = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = retry_dependent_pipeline_runs
assert SPEC.loader is not None
SPEC.loader.exec_module(retry_dependent_pipeline_runs)


def run(
    build_id: int,
    *,
    result: str,
    status: str = "completed",
    branch: str = "refs/heads/main",
    source_version: str = "abc123",
) -> dict[str, object]:
    return {
        "id": build_id,
        "buildNumber": f"build-{build_id}",
        "queueTime": f"2026-05-21T00:{build_id:02d}:00Z",
        "result": result,
        "sourceBranch": branch,
        "sourceVersion": source_version,
        "status": status,
    }


def select(runs: list[dict[str, object]]) -> list[object]:
    return retry_dependent_pipeline_runs.select_retry_candidates(
        runs,
        pipeline_name="asset-allocation-jobs-release",
        definition_id=12,
        allowed_branches={"refs/heads/main"},
        max_candidates=1,
    )


def test_selects_latest_failed_main_run_for_retry() -> None:
    candidates = select([run(1, result="succeeded"), run(2, result="failed")])

    assert len(candidates) == 1
    assert candidates[0].build_id == 2
    assert candidates[0].source_branch == "refs/heads/main"
    assert candidates[0].source_version == "abc123"


def test_skips_failed_run_when_newer_main_run_already_succeeded() -> None:
    candidates = select([run(1, result="failed"), run(2, result="succeeded")])

    assert candidates == []


def test_skips_failed_run_when_newer_main_run_is_active() -> None:
    candidates = select(
        [
            run(1, result="failed"),
            run(2, result="", status="inProgress"),
        ]
    )

    assert candidates == []


def test_ignores_failed_runs_from_unconfigured_branches() -> None:
    candidates = select([run(1, result="failed", branch="refs/heads/feature/package-pin")])

    assert candidates == []
