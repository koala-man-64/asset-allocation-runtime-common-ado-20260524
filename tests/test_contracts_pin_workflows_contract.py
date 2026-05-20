from __future__ import annotations

from pathlib import Path


def repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


def workflow_path(name: str) -> Path:
    return repo_root() / "azure-pipelines" / name


def workflow_text(name: str) -> str:
    return workflow_path(name).read_text(encoding="utf-8")


def test_ci_requires_published_contracts_spec_and_built_metadata_check() -> None:
    text = workflow_text("ci.yml")
    assert (
        "python scripts/verify_pinned_dependency.py --package asset-allocation-contracts --mode published"
        in text
    )
    assert "--distribution-dir artifacts/python" in text
    assert "--mode latest" not in text
    assert "sync-latest" not in text


def test_security_requires_published_contracts_spec() -> None:
    text = workflow_text("security.yml")
    assert (
        "python scripts/verify_pinned_dependency.py --package asset-allocation-contracts --mode published"
        in text
    )
    assert "--mode latest" not in text


def test_security_only_ignores_documented_unfixed_pyjwt_advisory() -> None:
    text = workflow_text("security.yml")

    assert 'PIP_AUDIT_IGNORED_VULNS: "PYSEC-2025-183"' in text
    assert "unfixed PyJWT advisory" in text
    assert "azure-identity -> msal" in text
    assert 'ignore_args+=(--ignore-vuln "${vulnerability_id}")' in text


def test_refresh_workflow_is_removed() -> None:
    assert not workflow_path("refresh-contracts-pin.yml").exists()
