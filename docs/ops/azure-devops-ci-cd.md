# Azure DevOps CI/CD

This repo now uses Azure Pipelines and Azure Artifacts for CI, release, and package consumption.

## Pipelines

- `azure-pipelines/ci.yml`: PR and `main` validation, exact contracts pin verification, ruff, tests, and package build.
- `azure-pipelines/security.yml`: PR, `main`, and weekly dependency audit.
- `azure-pipelines/release.yml`: CI-triggered release to `prod-package-release`, with a non-triggering contracts release resource gate.

## Package Feed

Internal Python dependencies resolve from `AdaptiveAssetAllocation/asset-allocation-packages` through `PipAuthenticate@1`. Runtime-common publishes to the same feed with `TwineAuthenticate@1`.

Do not use GitHub package secrets (`PYTHON_PUBLISH_USERNAME`, `PYTHON_PUBLISH_PASSWORD`, `PYTHON_PACKAGE_INDEX_URL`, or GitHub App dispatch secrets) for Azure DevOps.

Release is driven only by the `asset-allocation-runtime-common-ci` pipeline resource after successful `main` CI. The `asset-allocation-contracts-release` resource remains available to pin the upstream release train but uses `trigger: none`.

## Release Manifest

The release artifact `runtime-common-release` includes `release-manifest.json`, wheel, and sdist. The manifest records source SHA, Azure build ID, artifact hashes, runtime-common version, and the pinned contracts version.
