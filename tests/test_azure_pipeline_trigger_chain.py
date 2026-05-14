from __future__ import annotations

from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
MAIN_PIPELINE_TRIGGER = (
    "      trigger:\n        branches:\n          include:\n            - main"
)


def read(path: str) -> str:
    return (REPO_ROOT / path).read_text(encoding="utf-8")


def pipeline_resource_block(text: str, alias: str) -> str:
    marker = f"    - pipeline: {alias}\n"
    start = text.index(marker)
    next_resource = text.find("\n    - pipeline:", start + len(marker))
    next_section = text.find("\nstages:", start + len(marker))
    candidates = [idx for idx in (next_resource, next_section) if idx != -1]
    end = min(candidates) if candidates else len(text)
    return text[start:end]


def test_release_is_triggered_by_runtime_common_ci_only() -> None:
    release = read("azure-pipelines/release.yml")

    assert "\ntrigger: none\npr: none\n" in release
    assert release.count(MAIN_PIPELINE_TRIGGER) == 1
    assert "source: asset-allocation-runtime-common-ci" in pipeline_resource_block(
        release, "runtimeCommonCi"
    )
    assert MAIN_PIPELINE_TRIGGER in pipeline_resource_block(release, "runtimeCommonCi")


def test_contracts_release_resource_is_not_a_trigger() -> None:
    release = read("azure-pipelines/release.yml")
    contracts = pipeline_resource_block(release, "contractsRelease")

    assert "source: asset-allocation-contracts-release" in contracts
    assert "      trigger: none" in contracts


def test_runtime_common_has_no_deploy_pipeline() -> None:
    assert not (REPO_ROOT / "azure-pipelines" / "deploy-prod.yml").exists()


def test_contracts_prerequisite_stage_precedes_dependent_workflows() -> None:
    workflows = {
        "azure-pipelines/ci.yml": "Validate",
        "azure-pipelines/security.yml": "Security",
        "azure-pipelines/release.yml": "Release",
    }

    for path, dependent_stage in workflows.items():
        text = read(path)
        assert "- stage: ContractsPrerequisite" in text
        assert f"- stage: {dependent_stage}" in text
        assert "dependsOn: ContractsPrerequisite" in text
        assert (
            "python scripts/verify_pinned_dependency.py --package asset-allocation-contracts --mode published"
            in text
        )
        assert text.index("- stage: ContractsPrerequisite") < text.index(f"- stage: {dependent_stage}")
