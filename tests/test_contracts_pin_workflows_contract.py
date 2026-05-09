from __future__ import annotations

from pathlib import Path


def repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


def workflow_path(name: str) -> Path:
    return repo_root() / ".github" / "workflows" / name


def workflow_text(name: str) -> str:
    return workflow_path(name).read_text(encoding="utf-8")


def azure_pipeline_text(name: str) -> str:
    return (repo_root() / "azure-pipelines" / name).read_text(encoding="utf-8")


def test_ci_requires_published_contracts_spec_and_built_metadata_check() -> None:
    text = workflow_text("ci.yml")
    assert (
        "Verify contracts dependency spec resolves from published stable versions"
        in text
    )
    assert (
        "python scripts/verify_pinned_dependency.py --package asset-allocation-contracts --mode published"
        in text
    )
    assert "Verify built distributions pin contracts exactly" in text
    assert "--distribution-dir artifacts/python" in text
    assert "--mode latest" not in text
    assert "sync-latest" not in text


def test_security_requires_published_contracts_spec() -> None:
    text = workflow_text("security.yml")
    assert (
        "Verify contracts dependency spec resolves from published stable versions"
        in text
    )
    assert (
        "python scripts/verify_pinned_dependency.py --package asset-allocation-contracts --mode published"
        in text
    )
    assert "--mode latest" not in text


def test_security_workflows_gate_osv_by_high_severity_json_report() -> None:
    github_text = workflow_text("security.yml")
    azure_text = azure_pipeline_text("security.yml")

    for text in (github_text, azure_text):
        assert "OSV_SCANNER_VERSION: v2.3.5" in text
        assert 'SECURITY_FAIL_SEVERITY: "7.0"' in text
        assert "osv-scanner_SHA256SUMS" in text
        assert "--format json > artifacts/osv-scan-runtime.json" in text
        assert (
            "scripts/evaluate_osv_scan_report.py artifacts/osv-scan-runtime.json"
            in text
        )
        assert "pip-audit --strict" not in text


def test_refresh_workflow_is_removed() -> None:
    assert not workflow_path("refresh-contracts-pin.yml").exists()
