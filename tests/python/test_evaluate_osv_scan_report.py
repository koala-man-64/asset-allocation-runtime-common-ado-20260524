from __future__ import annotations

import json
from pathlib import Path

from scripts.evaluate_osv_scan_report import evaluate, high_or_critical_findings


def write_report(path: Path, max_severity: str) -> Path:
    payload = {
        "results": [
            {
                "source": {"path": "requirements-runtime.txt"},
                "packages": [
                    {
                        "package": {"name": "urllib3", "version": "1.26.0"},
                        "groups": [
                            {"ids": ["GHSA-test"], "max_severity": max_severity}
                        ],
                    }
                ],
            }
        ]
    }
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def test_low_and_medium_findings_do_not_fail(tmp_path: Path) -> None:
    report = write_report(tmp_path / "osv-scan.json", max_severity="6.9")

    assert evaluate(report, fail_severity=7.0, scan_exit_code=1) == 0


def test_high_findings_fail(tmp_path: Path) -> None:
    report = write_report(tmp_path / "osv-scan.json", max_severity="7.0")

    findings = high_or_critical_findings(
        json.loads(report.read_text(encoding="utf-8")), fail_severity=7.0
    )

    assert len(findings) == 1
    assert findings[0].package == "urllib3@1.26.0"
    assert findings[0].ids == ("GHSA-test",)
    assert evaluate(report, fail_severity=7.0, scan_exit_code=1) == 1


def test_high_findings_can_be_scored_from_vulnerability_severity(
    tmp_path: Path,
) -> None:
    payload = {
        "results": [
            {
                "source": {"path": "requirements-runtime.txt"},
                "packages": [
                    {
                        "package": {"name": "urllib3", "version": "1.26.0"},
                        "vulnerabilities": [
                            {
                                "id": "PYSEC-test",
                                "aliases": ["GHSA-test"],
                                "severity": [{"type": "CVSS_V3", "score": "8.1"}],
                            }
                        ],
                        "groups": [{"ids": ["GHSA-test", "PYSEC-test"]}],
                    }
                ],
            }
        ]
    }
    report = tmp_path / "osv-scan.json"
    report.write_text(json.dumps(payload), encoding="utf-8")

    findings = high_or_critical_findings(payload, fail_severity=7.0)

    assert len(findings) == 1
    assert findings[0].score == 8.1
    assert evaluate(report, fail_severity=7.0, scan_exit_code=1) == 1


def test_scanner_infrastructure_failures_are_preserved(tmp_path: Path) -> None:
    report = write_report(tmp_path / "osv-scan.json", max_severity="0")

    assert evaluate(report, fail_severity=7.0, scan_exit_code=2) == 2
