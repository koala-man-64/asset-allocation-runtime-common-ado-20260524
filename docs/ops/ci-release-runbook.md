# CI and Release Runbook

## CI

- `ci.yml` is the required gate for PRs and `main`.
- CI must install the package from the repo itself and run tests without any sibling checkout.
- CI also verifies the package can build a wheel and sdist.
- CI verifies that `python/pyproject.toml` pins `asset-allocation-contracts` exactly, that the pinned version resolves from the configured package index, and that the built wheel and sdist metadata declare the same exact pin.

- `security.yml` also verifies that the declared exact contracts pin in `python/pyproject.toml` resolves before running `pip-audit`.
- The security audit currently carries one explicit temporary exception: `PYSEC-2025-183` / `CVE-2025-45768` for transitive `PyJWT` via `azure-identity -> msal`. As of 2026-05-20, `PyJWT 2.12.1` is the latest published release and the advisory has no fixed version. Remove the exception as soon as a fixed `PyJWT` release is available and the strict audit passes without `--ignore-vuln`.

## Release

- `release.yml` is an Azure pipeline triggered by successful `asset-allocation-runtime-common-ci` runs on `main`.
- It publishes the committed runtime-common package version to Azure Artifacts and writes `artifacts/release-manifest.json`.
- The `asset-allocation-contracts-release` pipeline resource is a non-triggering gate; it preserves the contracts -> runtime-common release train without starting runtime-common release by itself.
- After the package publish stage succeeds, the release runs a best-effort Azure DevOps retry sweep for recent failed downstream `main` pipeline runs that may have been blocked on the runtime-common package becoming available.
- Consumer repos should validate any repinned runtime-common version through their normal CI and release checks before production rollout.

### Azure DevOps configuration

The release pipeline requires these Azure DevOps resources:

- Pipeline resource: `asset-allocation-runtime-common-ci`
- Non-triggering pipeline resource: `asset-allocation-contracts-release`
- Feed: `AdaptiveAssetAllocation/asset-allocation-packages`
- Environment: `prod-package-release`
- OAuth token access for the release job and build-service queue permission on these dependent pipelines:
  `asset-allocation-control-plane-ci`, `asset-allocation-control-plane-security`, `asset-allocation-control-plane-release`, `asset-allocation-jobs-quality`, `asset-allocation-jobs-security`, and `asset-allocation-jobs-release`

This repo tracks the expected configuration in `docs/ops/env-contract.csv` and `.env.template`.

#### Prerequisites

- Azure CLI with the Azure DevOps extension installed
- `az devops configure --defaults organization=https://dev.azure.com/rdprokes project=AdaptiveAssetAllocation`
- Pipeline definitions created through the control-plane bootstrap/finalize scripts
- Feed and environment permissions authorized for the release pipeline

#### Local setup flow

Preview Azure DevOps and Key Vault synchronization:

```powershell
.\scripts\sync-all-to-azure-devops.ps1 -DryRun
```

Apply the documented variable and secret synchronization:

```powershell
.\scripts\sync-all-to-azure-devops.ps1
```

Use `-DryRun` to preview actions without changing Azure DevOps or Key Vault settings.

### Release flow

Merge the versioned runtime-common change to `main`. CI validates the exact contracts pin, package build, wheel and sdist metadata, ruff, and tests. A successful `asset-allocation-runtime-common-ci` run triggers `asset-allocation-runtime-common-release`; release re-runs validation, publishes to Azure Artifacts, records SHA256 hashes for every wheel and sdist in `artifacts/release-manifest.json`, then queues one retry per configured dependent pipeline when its latest recent `main` run is failed, canceled, or partially succeeded.

The retry sweep is best-effort by default so a downstream queue-permission issue does not turn a successfully published runtime-common package into a failed upstream release. To make retry failures block the release job, set `DEPENDENT_PIPELINE_RETRY_FAIL_ON_ERROR` to `true`.

### Local release metadata preview

`scripts/prepare-release.ps1` remains the tracked-file updater for release metadata. Use it locally to preview or prepare the version metadata change before the PR that will trigger release after merge.

Preview the next version locally without writing files:

```powershell
.\scripts\prepare-release.ps1 -Version 0.1.1 -DryRun
```

Apply the version bump locally:

```powershell
.\scripts\prepare-release.ps1 -Version 0.1.1
```

It does not create commits, create tags, run Azure Pipelines, touch generated packaging output, or edit downstream repos.

After a local dry-run or debug run, discard or keep the file changes intentionally before opening the release metadata PR. The normal operator flow is to merge the prepared metadata to `main`, let CI trigger release, and let consumer repos validate downstream adoption through their own CI/release checks.

## Consumer Expectations

- Control-plane and jobs install `asset-allocation-runtime-common==<version>`.
- Consumer release manifests must include the runtime-common version they built against.
- No consumer should fetch runtime-common source by path during CI or release.
