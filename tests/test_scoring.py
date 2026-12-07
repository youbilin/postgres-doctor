"""Scoring engine tests: determinism, diminishing returns and per-rule caps."""

from __future__ import annotations

import unittest

from postgres_doctor.models import Finding
from postgres_doctor.rules import RULE_METAS
from postgres_doctor.scoring import build_report, score_findings


def _finding(rule_id: str, line: int, file: str = "m.sql", penalty: int | None = None) -> Finding:
    meta = RULE_METAS[rule_id]
    return Finding(
        rule_id=rule_id,
        severity=meta.severity,
        file=file,
        line=line,
        column=1,
        message="m",
        suggestion="s",
        penalty=meta.penalty if penalty is None else penalty,
        title=meta.title,
    )


class TestScoring(unittest.TestCase):
    def test_empty_findings_is_100(self) -> None:
        self.assertEqual(score_findings([], RULE_METAS), 100)

    def test_single_error_subtracts_its_penalty(self) -> None:
        self.assertEqual(score_findings([_finding("PG001", 1)], RULE_METAS), 100 - RULE_METAS["PG001"].penalty)

    def test_repeated_hits_get_diminishing_returns(self) -> None:
        penalty = RULE_METAS["PG101"].penalty
        one = score_findings([_finding("PG101", 1)], RULE_METAS)
        two = score_findings([_finding("PG101", 1), _finding("PG101", 2)], RULE_METAS)
        five = score_findings([_finding("PG101", n) for n in range(1, 6)], RULE_METAS)
        # The first two hits count in full, so 2 hits cost exactly 2 penalties.
        self.assertEqual(two, 100 - 2 * penalty)
        # Hits 3..5 are discounted (50%, 25%, 10%), so five hits cost far less than 5 penalties.
        self.assertGreater(five, 100 - 5 * penalty)
        self.assertLess(five, two)

    def test_rule_cap_limits_flooding(self) -> None:
        flood = [_finding("PG101", n) for n in range(1, 200)]
        score = score_findings(flood, RULE_METAS)
        self.assertGreaterEqual(score, 100 - RULE_METAS["PG101"].effective_cap)

    def test_score_never_negative(self) -> None:
        flood = [_finding(rule_id, n) for n, rule_id in enumerate(RULE_METAS, start=1) for _ in range(10)]
        self.assertGreaterEqual(score_findings(flood, RULE_METAS), 0)

    def test_score_is_order_independent(self) -> None:
        findings = [_finding("PG001", 3), _finding("PG101", 9), _finding("PG201", 1)]
        first = score_findings(list(findings), RULE_METAS)
        second = score_findings(list(reversed(findings)), RULE_METAS)
        self.assertEqual(first, second)

    def test_build_report_sorts_and_groups(self) -> None:
        per_file = {
            "b.sql": [_finding("PG101", 5, file="b.sql")],
            "a.sql": [_finding("PG001", 2, file="a.sql"), _finding("PG201", 1, file="a.sql")],
        }
        report = build_report(per_file, min_score=80, metas=RULE_METAS)
        self.assertEqual([item.file for item in report.files], ["a.sql", "b.sql"])
        self.assertEqual(report.scanned_files, 2)
        self.assertEqual(report.files[0].errors, 1)
        self.assertEqual(report.files[0].warnings, 1)
        self.assertFalse(report.passed)

    def test_fail_on_warning_only_fails_on_warnings(self) -> None:
        warning_only = {"a.sql": [_finding("PG101", 1, file="a.sql")]}
        lenient = build_report(warning_only, min_score=80, metas=RULE_METAS)
        strict = build_report(warning_only, min_score=80, metas=RULE_METAS, fail_on_warning=True)
        self.assertTrue(lenient.passed)
        self.assertFalse(strict.passed)

    def test_grade_boundaries(self) -> None:
        from postgres_doctor.models import grade_for

        self.assertEqual([grade_for(s) for s in (100, 90, 89, 80, 79, 70, 69, 60, 59, 0)], ["A", "A", "B", "B", "C", "C", "D", "D", "F", "F"])


if __name__ == "__main__":
    unittest.main()
