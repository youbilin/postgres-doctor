"""Corpus benchmark: precision/recall harness over real migration repositories.

The roadmap sets an acceptance bar of "zero crashes, core rules 100% detected,
false-positive rate < 5%". This script makes that measurable and repeatable.

It has two modes:

* ``--self-test`` (default): runs against the bundled fixtures, so CI can assert
  the harness itself works without network access.
* ``--corpus PATH``: scans an external checkout (for example a clone of
  supabase/supabase) and emits a per-rule histogram plus the findings that need
  a human verdict.

Usage::

    python tools/benchmark.py --self-test
    python tools/benchmark.py --corpus /path/to/supabase/migrations --out bench.json
    python tools/benchmark.py --corpus ... --adjudicate 12   # sample N findings

``--adjudicate`` writes a checklist of N randomly sampled findings (deterministic
seed) with file/line/snippet so a reviewer can mark each one true or false. The
false-positive rate then becomes ``false / reviewed``.
"""

from __future__ import annotations

import argparse
import json
import random
import sys
import time
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from postgres_doctor.config import Config  # noqa: E402
from postgres_doctor.models import DiagnosisReport  # noqa: E402
from postgres_doctor.rules import RULE_METAS  # noqa: E402
from postgres_doctor.scanner import scan_path  # noqa: E402


@dataclass
class BenchResult:
    target: str
    files: int
    findings: int
    errors: int
    warnings: int
    infos: int
    seconds: float
    histogram: dict[str, int]
    crashes: list[str]
    skipped: list[str]

    def to_dict(self) -> dict[str, object]:
        return {
            "target": self.target,
            "files": self.files,
            "findings": self.findings,
            "errors": self.errors,
            "warnings": self.warnings,
            "infos": self.infos,
            "seconds": round(self.seconds, 3),
            "findings_per_file": round(self.findings / self.files, 2) if self.files else 0,
            "histogram": self.histogram,
            "crashes": self.crashes,
            "skipped": self.skipped,
        }


def run(target: Path, config: Config) -> tuple[BenchResult, DiagnosisReport]:
    started = time.perf_counter()
    report = scan_path(target, config=config)
    elapsed = time.perf_counter() - started
    histogram = dict(Counter(item.rule_id for item in report.findings).most_common())
    result = BenchResult(
        target=str(target),
        files=report.scanned_files,
        findings=len(report.findings),
        errors=report.error_count,
        warnings=report.warning_count,
        infos=report.info_count,
        seconds=elapsed,
        histogram=histogram,
        crashes=[],
        skipped=report.skipped_files,
    )
    return result, report


def sample_for_review(report: DiagnosisReport, count: int, seed: int = 20261207) -> list[dict[str, object]]:
    findings = list(report.findings)
    if not findings:
        return []
    rng = random.Random(seed)
    picked = findings if len(findings) <= count else rng.sample(findings, count)
    picked.sort(key=lambda item: item.sort_key())
    return [
        {
            "rule": item.rule_id,
            "severity": item.severity,
            "require": f"{item.file}:{item.line}",
            "snippet": item.snippet,
            "message": item.message,
            "verdict": "",  # reviewer fills in "true" or "false"
        }
        for item in picked
    ]


def render_summary(result: BenchResult) -> str:
    lines = [
        f"target:      {result.target}",
        f"files:       {result.files}",
        f"findings:    {result.findings} ({result.errors}E {result.warnings}W {result.infos}I)",
        f"per file:    {result.findings / result.files:.2f}" if result.files else "per file:    n/a",
        f"elapsed:     {result.seconds:.2f}s",
        "",
        "rule histogram:",
    ]
    for rule_id, count in result.histogram.items():
        meta = RULE_METAS.get(rule_id)
        title = meta.title if meta else "?"
        lines.append(f"  {rule_id:6} {count:4}  {title}")
    if result.skipped:
        lines.append("")
        lines.append(f"skipped:     {len(result.skipped)} file(s)")
    return "\n".join(lines)


def self_test() -> int:
    """Assert the harness reproduces the documented fixture scores."""
    safe = scan_path(ROOT / "tests" / "fixtures" / "safe", config=Config(min_score=100))
    unsafe = scan_path(ROOT / "tests" / "fixtures" / "unsafe", config=Config(min_score=90))
    demo_safe = scan_path(ROOT / "demo" / "safe", config=Config(min_score=100))
    demo_unsafe = scan_path(ROOT / "demo" / "unsafe", config=Config(min_score=90))

    checks = [
        ("safe corpus scores 100", safe.score == 100 and not safe.findings),
        ("unsafe corpus fails", unsafe.score < 50 and bool(unsafe.findings)),
        ("demo/safe scores 100", demo_safe.score == 100),
        ("demo/unsafe fails", demo_unsafe.score < 60),
        ("unsafe corpus fires the core lock rules", {"PG001", "PG002"} <= {f.rule_id for f in unsafe.findings}),
    ]
    failed = [name for name, ok in checks if not ok]
    for name, ok in checks:
        print(("PASS " if ok else "FAIL ") + name)
    if failed:
        print(f"\n{len(failed)} check(s) failed", file=sys.stderr)
        return 1

    result, _ = run(ROOT / "tests" / "fixtures" / "unsafe", Config(min_score=90))
    print()
    print(render_summary(result))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Corpus benchmark for postgres-doctor")
    parser.add_argument("--corpus", default=None, help="Path to a SQL corpus to scan")
    parser.add_argument("--out", default=None, help="Write JSON results here")
    parser.add_argument("--adjudicate", type=int, default=0, metavar="N", help="Sample N findings for review")
    parser.add_argument("--self-test", action="store_true", help="Run the bundled fixture checks (default)")
    args = parser.parse_args(argv)

    if args.corpus is None:
        return self_test()

    target = Path(args.corpus)
    if not target.exists():
        print(f"postgres-doctor: corpus not found: {target}", file=sys.stderr)
        return 2

    result, report = run(target, Config(min_score=80))
    print(render_summary(result))

    payload: dict[str, object] = {"result": result.to_dict()}
    if args.adjudicate:
        sample = sample_for_review(report, args.adjudicate)
        payload["review_sample"] = sample
        print()
        print(f"sampled {len(sample)} finding(s) for adjudication")
        for item in sample[:10]:
            print(f"  {item['rule']} {item['require']} :: {str(item['snippet'])[:80]}")

    if args.out:
        Path(args.out).write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"\nwrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
