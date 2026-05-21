# Azure DevOps CI/CD

This repo now uses Azure Pipelines and Azure Artifacts for CI, release, and package consumption.

## Pipelines

- `azure-pipelines/ci.yml`: PR and `main` validation, exact contracts pin verification, ruff, tests, and package build.
- `azure-pipelines/security.yml`: PR, `main`, and weekly dependency audit.
- `azure-pipelines/release.yml`: CI-triggered release to `prod-package-release`, with a non-triggering contracts release resource gate and a best-effort retry sweep for recent failed downstream Azure Pipelines runs.

## Package Feed

Internal Python dependencies resolve from `AdaptiveAssetAllocation/asset-allocation-packages` through `PipAuthenticate@1`. Runtime-common publishes to the same feed with `TwineAuthenticate@1`.

Do not use GitHub package secrets (`PYTHON_PUBLISH_USERNAME`, `PYTHON_PUBLISH_PASSWORD`, `PYTHON_PACKAGE_INDEX_URL`, or GitHub App dispatch secrets) for Azure DevOps.

Release is driven only by the `asset-allocation-runtime-common-ci` pipeline resource after successful `main` CI. The `asset-allocation-contracts-release` resource remains available to pin the upstream release train but uses `trigger: none`.

After a successful publish, release queues retries for recent failed `main` runs in the configured runtime-common consumer pipelines: control-plane CI/security/release and jobs quality/security/release. The retry step uses `$(System.AccessToken)` and must not use GitHub package or dispatch secrets.

## Package Prerequisites

Runtime-common depends on `asset-allocation-contracts`. CI, security, and release now start with a visible `ContractsPrerequisite` stage that uses `PipAuthenticate@1` and the pinned dependency check to verify the contracts package is available from Azure Artifacts before dependent work starts.

This prerequisite is a read-only package availability preflight. It does not publish packages, deploy resources, approve environments, or trigger release. Release remains driven only by `asset-allocation-runtime-common-ci`; `asset-allocation-contracts-release` stays a non-triggering upstream gate.

## Release Manifest

The release artifact `runtime-common-release` includes `release-manifest.json`, wheel, and sdist. The manifest records source SHA, Azure build ID, artifact hashes, runtime-common version, and the pinned contracts version.
