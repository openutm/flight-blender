"""Synthetic regression tests for the qualification verdict gate."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).with_name("check_qualification_reports.py")


def report(successful=True, *, execution_error=None, checks=True):
    step = {
        "passed_checks": [{"name": "passing check"}] if checks else [],
        # Informational findings must not override a suite's official PASS.
        "failed_checks": [{"name": "informational finding", "severity": "Note"}],
    }
    return {
        "report": {
            "test_suite": {
                "successful": successful,
                "start_time": "2030-01-01T10:00:00Z",
                "end_time": "2030-01-01T10:05:00Z",
                "actions": [{"test_scenario": {"name": "Synthetic scenario", "cases": [{"steps": [step]}], "execution_error": execution_error}}],
            }
        }
    }


def write(tmp_path, name, data):
    path = tmp_path / name
    path.write_text(json.dumps(data))
    return path


def run(*paths):
    return subprocess.run([sys.executable, str(SCRIPT), *map(str, paths)], capture_output=True, text=True, check=False)


def test_passing_report_with_informational_note(tmp_path):
    assert run(write(tmp_path, "passing.json", report())).returncode == 0


@pytest.mark.parametrize("successful", [False, None, "true", 1])
def test_explicit_aggregate_pass_required(tmp_path, successful):
    assert run(write(tmp_path, "failed.json", report(successful))).returncode == 1


def test_all_requested_reports_required(tmp_path):
    passed = write(tmp_path, "passing.json", report())
    failed = write(tmp_path, "failed.json", report(False))
    outcome = run(passed, failed)
    assert outcome.returncode == 1
    assert "PASS:" in outcome.stdout and "FAIL:" in outcome.stderr
    assert run(passed, tmp_path / "missing.json").returncode == 1
    assert run().returncode == 1


def test_invalid_incomplete_or_empty_report_fails(tmp_path):
    invalid = tmp_path / "invalid.json"
    invalid.write_text("not JSON")
    incomplete = report()
    del incomplete["report"]["test_suite"]["end_time"]
    for path in (invalid, write(tmp_path, "incomplete.json", incomplete), write(tmp_path, "empty.json", report(checks=False))):
        assert run(path).returncode == 1


def test_execution_error_fails_even_with_pass_flag(tmp_path):
    assert run(write(tmp_path, "error.json", report(execution_error={"message": "synthetic failure"}))).returncode == 1
