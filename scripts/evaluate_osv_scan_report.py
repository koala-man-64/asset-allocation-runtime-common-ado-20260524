from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class Finding:
    source: str
    package: str
    score: float
    ids: tuple[str, ...]


def _score(value: Any) -> float:
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


def _vulnerability_scores(vulnerability: dict[str, Any]) -> list[float]:
    scores: list[float] = []
    severity = vulnerability.get("severity")

    if isinstance(severity, list):
        for entry in severity:
            if isinstance(entry, dict):
                scores.append(_score(entry.get("score")))
    elif isinstance(severity, dict):
        scores.append(_score(severity.get("score")))

    return [score for score in scores if score > 0]


def _scores_by_advisory_id(vulnerabilities: list[Any]) -> dict[str, float]:
    scores_by_id: dict[str, float] = {}
    for vulnerability in vulnerabilities:
        if not isinstance(vulnerability, dict):
            continue

        max_score = max(_vulnerability_scores(vulnerability), default=0.0)
        if max_score <= 0:
            continue

        aliases = vulnerability.get("aliases") or []
        if not isinstance(aliases, list):
            aliases = []

        advisory_ids = [vulnerability.get("id"), *aliases]
        for advisory_id in advisory_ids:
            if advisory_id:
                scores_by_id[str(advisory_id)] = max(
                    max_score, scores_by_id.get(str(advisory_id), 0.0)
                )

    return scores_by_id


def high_or_critical_findings(
    report: dict[str, Any], fail_severity: float
) -> list[Finding]:
    findings: list[Finding] = []

    for result in report.get("results", []):
        if not isinstance(result, dict):
            continue

        source_info = (
            result.get("source") if isinstance(result.get("source"), dict) else {}
        )
        source = str(source_info.get("path") or "<unknown>")

        for package_entry in result.get("packages", []):
            if not isinstance(package_entry, dict):
                continue

            package_info = (
                package_entry.get("package")
                if isinstance(package_entry.get("package"), dict)
                else {}
            )
            package_name = str(package_info.get("name") or "<unknown>")
            package_version = str(package_info.get("version") or "<unknown>")
            scores_by_id = _scores_by_advisory_id(
                package_entry.get("vulnerabilities") or []
            )

            for group in package_entry.get("groups", []):
                if not isinstance(group, dict):
                    continue

                ids = group.get("ids") or []
                if not isinstance(ids, list):
                    ids = []

                score = max(
                    _score(group.get("max_severity")),
                    *(scores_by_id.get(str(advisory_id), 0.0) for advisory_id in ids),
                )
                if score < fail_severity:
                    continue

                findings.append(
                    Finding(
                        source=source,
                        package=f"{package_name}@{package_version}",
                        score=score,
                        ids=tuple(str(advisory_id) for advisory_id in ids),
                    )
                )

    return findings


def evaluate(report_path: Path, fail_severity: float, scan_exit_code: int) -> int:
    if scan_exit_code not in (0, 1):
        return scan_exit_code

    if not report_path.exists():
        raise SystemExit(f"OSV-Scanner did not produce a JSON report: {report_path}")

    report = json.loads(report_path.read_text(encoding="utf-8"))
    findings = high_or_critical_findings(report, fail_severity=fail_severity)
    if findings:
        print(
            f"Dependency vulnerabilities at or above CVSS {fail_severity:.1f} detected:"
        )
        for finding in findings:
            advisory_ids = ", ".join(finding.ids) or "unknown"
            print(
                f"- {finding.package} in {finding.source} "
                f"(max severity {finding.score:.1f}; ids: {advisory_ids})"
            )
        return 1

    print(
        f"No dependency vulnerabilities at or above CVSS {fail_severity:.1f} detected by OSV-Scanner."
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Fail only when OSV JSON contains high severity findings."
    )
    parser.add_argument("report", type=Path)
    parser.add_argument("--fail-severity", type=float, default=7.0)
    parser.add_argument("--scan-exit-code", type=int, default=0)
    args = parser.parse_args(argv)
    return evaluate(
        args.report,
        fail_severity=args.fail_severity,
        scan_exit_code=args.scan_exit_code,
    )


if __name__ == "__main__":
    raise SystemExit(main())
