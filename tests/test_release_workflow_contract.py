from __future__ import annotations

import csv
from pathlib import Path


def repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


def release_workflow_text() -> str:
    return (repo_root() / "azure-pipelines" / "release.yml").read_text(encoding="utf-8")


def env_template_keys() -> set[str]:
    keys: set[str] = set()
    for raw_line in (
        (repo_root() / ".env.template").read_text(encoding="utf-8").splitlines()
    ):
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        keys.add(line.split("=", 1)[0].strip())
    return keys


def env_contract_rows() -> list[dict[str, str]]:
    path = repo_root() / "docs" / "ops" / "env-contract.csv"
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def test_release_pipeline_uses_contracts_release_resource() -> None:
    text = release_workflow_text()
    assert "trigger: none" in text
    assert "pr: none" in text
    assert "pipeline: contractsRelease" in text
    assert "source: asset-allocation-contracts-release" in text
    assert "condition: eq(variables['Build.SourceBranch'], 'refs/heads/main')" in text


def test_release_workflow_no_longer_dispatches_github_consumers() -> None:
    text = release_workflow_text()
    assert "repository_dispatch" not in text
    assert "runtime_common_released" not in text
    assert "UI_REPOSITORY" not in text
    assert "asset-allocation-ui" not in text


def test_release_summary_uses_retained_release_artifact() -> None:
    text = release_workflow_text()
    assert "artifact: runtime-common-release" in text


def test_release_retries_recent_failed_dependent_azure_pipelines_after_publish() -> None:
    text = release_workflow_text()
    assert "- stage: RetryDependentPipelines" in text
    assert "dependsOn: Release" in text
    assert "condition: succeeded()" in text
    assert "python scripts/azure_devops/retry_dependent_pipeline_runs.py" in text
    assert "SYSTEM_ACCESSTOKEN: $(System.AccessToken)" in text
    assert "DEPENDENT_PIPELINE_RETRY_FAIL_ON_ERROR: \"false\"" in text
    for pipeline in (
        "asset-allocation-control-plane-ci",
        "asset-allocation-control-plane-security",
        "asset-allocation-control-plane-release",
        "asset-allocation-jobs-quality",
        "asset-allocation-jobs-security",
        "asset-allocation-jobs-release",
    ):
        assert pipeline in text


def test_release_manifest_records_runtime_common_and_contracts_versions() -> None:
    text = release_workflow_text()
    assert (
        'pyproject = tomllib.loads(Path("python/pyproject.toml").read_text(encoding="utf-8"))'
        in text
    )
    assert "asset-allocation-contracts" in text
    assert '"contracts": contracts_version,' in text
    assert '"runtime_common": runtime_common_version,' in text
    assert "hashlib.sha256" in text
    assert '"artifact_hashes": artifact_hashes,' in text
    assert '"run_id": os.environ["BUILD_BUILDID"],' in text


def test_release_workflow_fails_closed_when_registry_versions_cannot_be_verified() -> (
    None
):
    text = release_workflow_text()
    assert "TwineAuthenticate@1" in text
    assert "Azure Artifacts already contains this package version" in text
    assert "--skip-existing" not in text


def test_legacy_github_dispatch_config_is_not_release_retry_surface() -> None:
    keys = env_template_keys()
    assert "CONTROL_PLANE_REPOSITORY" not in keys
    assert "JOBS_REPOSITORY" in keys
    assert "UI_REPOSITORY" not in keys

    legacy_dispatch_rows = {
        row["name"]: row
        for row in env_contract_rows()
        if row["name"] in {"DISPATCH_APP_ID", "DISPATCH_APP_PRIVATE_KEY", "JOBS_REPOSITORY"}
    }
    assert set(legacy_dispatch_rows) == {
        "DISPATCH_APP_ID",
        "DISPATCH_APP_PRIVATE_KEY",
        "JOBS_REPOSITORY",
    }
    assert all("Legacy" in row["notes"] for row in legacy_dispatch_rows.values())
    assert all("runtime_common_released dispatch" not in row["notes"] for row in env_contract_rows())
