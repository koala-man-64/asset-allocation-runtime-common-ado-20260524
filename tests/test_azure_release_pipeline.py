from __future__ import annotations

from pathlib import Path


def test_azure_release_manifest_uses_deployment_job_definition_id() -> None:
    release = (Path(__file__).resolve().parents[1] / "azure-pipelines" / "release.yml").read_text(
        encoding="utf-8"
    )

    assert 'os.environ.get("SYSTEM_DEFINITIONID") or os.environ.get("BUILD_DEFINITIONID")' in release
    assert '"pipeline_definition_id": pipeline_definition_id,' in release
