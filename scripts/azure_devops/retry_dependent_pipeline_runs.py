from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any


FAILED_RESULTS = {"canceled", "failed", "partiallySucceeded"}
ACTIVE_STATUSES = {"cancelling", "inProgress", "notStarted", "postponed"}


@dataclass(frozen=True)
class PipelineDefinition:
    id: int
    name: str


@dataclass(frozen=True)
class RetryCandidate:
    pipeline_name: str
    definition_id: int
    build_id: int
    build_number: str
    source_branch: str
    source_version: str | None
    result: str


class AzureDevOpsClient:
    def __init__(self, *, organization_url: str, project: str, token: str) -> None:
        self._base_url = (
            f"{organization_url.rstrip('/')}/{urllib.parse.quote(project, safe='')}"
        )
        self._token = token

    def get_definition_by_name(self, name: str) -> PipelineDefinition | None:
        payload = self._request(
            "GET",
            "/_apis/build/definitions",
            {
                "api-version": "7.1",
                "name": name,
            },
        )
        matches = [
            item
            for item in payload.get("value", [])
            if item.get("name") == name and item.get("id") is not None
        ]
        if not matches:
            return None
        if len(matches) > 1:
            raise RuntimeError(f"Pipeline name {name!r} matched more than one build definition.")
        return PipelineDefinition(id=int(matches[0]["id"]), name=str(matches[0]["name"]))

    def list_recent_builds(
        self,
        *,
        definition_id: int,
        min_time: datetime,
    ) -> list[dict[str, Any]]:
        payload = self._request(
            "GET",
            "/_apis/build/builds",
            {
                "api-version": "7.1",
                "definitions": str(definition_id),
                "minTime": _format_azure_time(min_time),
                "queryOrder": "queueTimeDescending",
                "$top": "100",
            },
        )
        return list(payload.get("value", []))

    def queue_build(
        self,
        *,
        definition_id: int,
        source_branch: str,
        source_version: str | None,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {
            "definition": {"id": definition_id},
            "sourceBranch": source_branch,
        }
        if source_version:
            body["sourceVersion"] = source_version
        return self._request(
            "POST",
            "/_apis/build/builds",
            {"api-version": "7.1"},
            body=body,
        )

    def _request(
        self,
        method: str,
        path: str,
        query: dict[str, str],
        *,
        body: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        url = f"{self._base_url}{path}?{urllib.parse.urlencode(query)}"
        data = None if body is None else json.dumps(body).encode("utf-8")
        headers = {
            "Accept": "application/json",
            "Authorization": f"Bearer {self._token}",
        }
        if body is not None:
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                raw = response.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:500]
            raise RuntimeError(f"Azure DevOps API request failed with HTTP {exc.code}: {detail}") from exc
        if not raw:
            return {}
        return json.loads(raw)


def select_retry_candidates(
    runs: list[dict[str, Any]],
    *,
    pipeline_name: str,
    definition_id: int,
    allowed_branches: set[str],
    max_candidates: int,
) -> list[RetryCandidate]:
    runs_by_branch: dict[str, list[dict[str, Any]]] = {}
    for run in runs:
        source_branch = str(run.get("sourceBranch") or "")
        if allowed_branches and source_branch not in allowed_branches:
            continue
        runs_by_branch.setdefault(source_branch, []).append(run)

    candidates: list[RetryCandidate] = []
    for source_branch, branch_runs in runs_by_branch.items():
        latest = max(branch_runs, key=_run_sort_time)
        status = str(latest.get("status") or "")
        result = str(latest.get("result") or "")
        if status in ACTIVE_STATUSES:
            continue
        if status == "completed" and result in FAILED_RESULTS:
            candidates.append(
                RetryCandidate(
                    pipeline_name=pipeline_name,
                    definition_id=definition_id,
                    build_id=int(latest["id"]),
                    build_number=str(latest.get("buildNumber") or latest["id"]),
                    source_branch=source_branch,
                    source_version=_optional_str(latest.get("sourceVersion")),
                    result=result,
                )
            )

    candidates.sort(key=lambda item: item.build_id, reverse=True)
    return candidates[: max(0, max_candidates)]


def build_argument_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Queue best-effort retries for recent failed Azure Pipelines runs that may "
            "have depended on the runtime-common package release."
        )
    )
    parser.add_argument(
        "--organization-url",
        default=os.environ.get("SYSTEM_COLLECTIONURI", ""),
        help="Azure DevOps organization URL. Defaults to SYSTEM_COLLECTIONURI.",
    )
    parser.add_argument(
        "--project",
        default=os.environ.get("SYSTEM_TEAMPROJECT", ""),
        help="Azure DevOps project. Defaults to SYSTEM_TEAMPROJECT.",
    )
    parser.add_argument(
        "--token",
        default=os.environ.get("SYSTEM_ACCESSTOKEN", ""),
        help="Azure DevOps OAuth token. Defaults to SYSTEM_ACCESSTOKEN.",
    )
    parser.add_argument(
        "--pipeline",
        action="append",
        dest="pipelines",
        help="Dependent pipeline definition name. Can be supplied more than once.",
    )
    parser.add_argument(
        "--branch",
        action="append",
        dest="branches",
        help="Source branch to retry. Defaults to DEPENDENT_PIPELINE_RETRY_BRANCHES or refs/heads/main.",
    )
    parser.add_argument(
        "--lookback-hours",
        type=float,
        default=float(os.environ.get("DEPENDENT_PIPELINE_RETRY_LOOKBACK_HOURS", "24")),
    )
    parser.add_argument(
        "--max-per-pipeline",
        type=int,
        default=int(os.environ.get("DEPENDENT_PIPELINE_RETRY_MAX_PER_PIPELINE", "1")),
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        default=_env_flag("DEPENDENT_PIPELINE_RETRY_DRY_RUN", default=False),
        help="Print retry candidates without queueing new runs.",
    )
    parser.add_argument(
        "--fail-on-error",
        action="store_true",
        default=_env_flag("DEPENDENT_PIPELINE_RETRY_FAIL_ON_ERROR", default=False),
        help="Exit non-zero when Azure DevOps lookup or queueing fails.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_argument_parser().parse_args(argv)
    pipelines = args.pipelines or _csv_values(os.environ.get("DEPENDENT_PIPELINES_TO_RETRY", ""))
    branches = set(args.branches or _csv_values(os.environ.get("DEPENDENT_PIPELINE_RETRY_BRANCHES", "")))
    if not branches:
        branches = {"refs/heads/main"}

    missing = [
        name
        for name, value in {
            "SYSTEM_COLLECTIONURI": args.organization_url,
            "SYSTEM_TEAMPROJECT": args.project,
            "SYSTEM_ACCESSTOKEN": args.token,
        }.items()
        if not value or value.startswith("$(")
    ]
    if not pipelines:
        return _finish_with_warning(
            "No dependent pipelines were configured for retry.",
            fail_on_error=args.fail_on_error,
        )
    if missing and not args.dry_run:
        return _finish_with_warning(
            f"Cannot retry dependent pipelines because required Azure DevOps context is missing: {', '.join(missing)}.",
            fail_on_error=args.fail_on_error,
        )

    min_time = datetime.now(UTC) - timedelta(hours=max(0.0, args.lookback_hours))
    client = AzureDevOpsClient(
        organization_url=args.organization_url,
        project=args.project,
        token=args.token,
    )

    queued = 0
    failures: list[str] = []
    for pipeline_name in pipelines:
        try:
            definition = client.get_definition_by_name(pipeline_name)
            if definition is None:
                _warning(f"Dependent pipeline {pipeline_name!r} was not found.")
                continue
            runs = client.list_recent_builds(definition_id=definition.id, min_time=min_time)
            candidates = select_retry_candidates(
                runs,
                pipeline_name=definition.name,
                definition_id=definition.id,
                allowed_branches=branches,
                max_candidates=args.max_per_pipeline,
            )
            if not candidates:
                print(f"No recent failed run to retry for {definition.name}.")
                continue
            for candidate in candidates:
                print(
                    "Retry candidate: "
                    f"pipeline={candidate.pipeline_name} build={candidate.build_number} "
                    f"branch={candidate.source_branch} result={candidate.result}"
                )
                if args.dry_run:
                    continue
                queued_run = client.queue_build(
                    definition_id=candidate.definition_id,
                    source_branch=candidate.source_branch,
                    source_version=candidate.source_version,
                )
                queued += 1
                print(
                    "Queued retry: "
                    f"pipeline={candidate.pipeline_name} "
                    f"failed_build={candidate.build_number} "
                    f"queued_build={queued_run.get('buildNumber') or queued_run.get('id')}"
                )
        except Exception as exc:
            message = f"{pipeline_name}: {exc}"
            failures.append(message)
            _warning(message)

    if failures and args.fail_on_error:
        return 1
    if args.dry_run:
        print("Dry run completed; no dependent pipeline retries were queued.")
    else:
        print(f"Dependent pipeline retry sweep completed; queued_runs={queued}.")
    return 0


def _csv_values(raw: str) -> list[str]:
    values: list[str] = []
    for chunk in raw.replace("\n", ",").split(","):
        value = chunk.strip()
        if value:
            values.append(value)
    return values


def _env_flag(name: str, *, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "y", "on"}


def _finish_with_warning(message: str, *, fail_on_error: bool) -> int:
    _warning(message)
    return 1 if fail_on_error else 0


def _format_azure_time(value: datetime) -> str:
    return value.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def _optional_str(value: object) -> str | None:
    return None if value in (None, "") else str(value)


def _run_sort_time(run: dict[str, Any]) -> datetime:
    for field in ("queueTime", "startTime", "finishTime"):
        value = run.get(field)
        if value:
            return _parse_azure_time(str(value))
    return datetime.min.replace(tzinfo=UTC)


def _parse_azure_time(value: str) -> datetime:
    normalized = value.replace("Z", "+00:00")
    return datetime.fromisoformat(normalized).astimezone(UTC)


def _warning(message: str) -> None:
    if os.environ.get("TF_BUILD"):
        print(f"##vso[task.logissue type=warning]{message}")
    else:
        print(f"WARNING: {message}", file=sys.stderr)


if __name__ == "__main__":
    raise SystemExit(main())
