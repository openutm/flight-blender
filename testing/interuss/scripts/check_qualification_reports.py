#!/usr/bin/env python3
"""Fail a qualification run if any requested suite lacks a successful report.

The qualifier can exit zero without passing its checks. Use its aggregate verdict,
not the raw count of failed checks (which can include informational findings).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from report_to_summary import _walk_checks, _walk_scenarios


def report_problem(path: Path) -> str | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        suite = data["report"]["test_suite"]
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return f"missing or invalid qualification report: {exc}"

    if not isinstance(suite, dict) or not suite.get("start_time") or not suite.get("end_time"):
        return "qualification report is incomplete"
    if suite.get("successful") is not True:
        return "qualification result is not PASS"

    try:
        passed: list = []
        failed: list = []
        scenarios: list = []
        _walk_checks(suite, passed, failed)
        _walk_scenarios(suite, scenarios)
    except (TypeError, AttributeError) as exc:
        return f"invalid qualification report structure: {exc}"
    if not scenarios or not passed:
        return "qualification report contains no executed passing checks"
    if any(scenario["execution_error"] for scenario in scenarios):
        return "qualification report contains a scenario execution error"
    return None


def main(paths: list[str]) -> int:
    if not paths:
        print("No requested qualification reports", file=sys.stderr)
        return 1
    status = 0
    for name in paths:
        path = Path(name)
        problem = report_problem(path)
        if problem:
            print(f"FAIL: {path}: {problem}", file=sys.stderr)
            status = 1
        else:
            print(f"PASS: {path}")
    return status


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
