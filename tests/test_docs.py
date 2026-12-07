"""Documentation and metadata stay in sync with the code.

The rules table in README, the generated docs/RULES.md and the ``RuleMeta``
registry are three places that silently drift apart. This test makes drift a
build failure.
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

from postgres_doctor import __version__
from postgres_doctor.rules import RULE_IDS, RULE_METAS

ROOT = Path(__file__).resolve().parent.parent


class TestDocsSync(unittest.TestCase):
    def test_rule_ids_are_unique_and_ordered(self) -> None:
        self.assertEqual(len(RULE_IDS), len(set(RULE_IDS)))
        grouped = {
            "lock": [rid for rid in RULE_IDS if rid.startswith("PG0")],
            "query": [rid for rid in RULE_IDS if rid.startswith("PG1")],
            "security": [rid for rid in RULE_IDS if rid.startswith("PG2")],
        }
        for category, ids in grouped.items():
            for rid in ids:
                expected = {"lock": "lock", "query": "query", "security": "security"}[category]
                self.assertEqual(RULE_METAS[rid].category, expected, f"{rid} in the wrong category")
        self.assertEqual(sum(len(ids) for ids in grouped.values()), len(RULE_IDS))

    def test_every_rule_has_complete_metadata(self) -> None:
        for rid, meta in RULE_METAS.items():
            with self.subTest(rule=rid):
                self.assertEqual(rid, meta.id)
                self.assertIn(meta.severity, {"error", "warning", "info"})
                self.assertGreater(meta.penalty, 0)
                self.assertGreaterEqual(meta.effective_cap, meta.penalty)
                self.assertTrue(meta.title)
                self.assertGreater(len(meta.summary), 20)
                self.assertGreater(len(meta.fix), 10)
                self.assertIn(meta.category, {"lock", "query", "security"})

    def test_rules_reference_lists_every_rule(self) -> None:
        text = (ROOT / "docs" / "RULES.md").read_text(encoding="utf-8")
        for rid in RULE_IDS:
            self.assertIn(f"`{rid}`", text, f"{rid} missing from docs/RULES.md")
        self.assertIn(f"**{len(RULE_IDS)} deterministic rules**", text)

    def test_rules_reference_has_no_stale_rules(self) -> None:
        text = (ROOT / "docs" / "RULES.md").read_text(encoding="utf-8")
        documented = set(re.findall(r"`(PG\d{3})`", text))
        self.assertEqual(documented - set(RULE_IDS), set())

    def test_readme_lists_every_rule(self) -> None:
        text = (ROOT / "README.md").read_text(encoding="utf-8")
        for rid in RULE_IDS:
            self.assertIn(f"`{rid}`", text, f"{rid} missing from README")

    def test_version_is_consistent(self) -> None:
        pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
        self.assertIn(f'version = "{__version__}"', pyproject)
        changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
        self.assertIn(f"## [{__version__}]", changelog)

    def test_action_inputs_are_used_by_the_action(self) -> None:
        """Every declared input must actually be wired into a step."""
        action = (ROOT / "action.yml").read_text(encoding="utf-8")
        block = action[action.index("inputs:"): action.index("outputs:")]
        declared = re.findall(r"^  ([a-z][a-z-]*):\n    description:", block, re.MULTILINE)
        self.assertIn("path", declared)
        self.assertIn("min-score", declared)
        for name in declared:
            self.assertIn(f"inputs.{name}", action, f"input '{name}' is declared but never used")

    def test_action_gate_reads_step_outputs_not_a_stale_env_file(self) -> None:
        """A later composite step has no $GITHUB_OUTPUT; it must use steps.<id>.outputs."""
        action = (ROOT / "action.yml").read_text(encoding="utf-8")
        gate = action[action.index("- name: Enforce the score gate"):]
        self.assertIn("steps.scan.outputs.exit_code", gate)
        self.assertNotIn('"$GITHUB_OUTPUT"', gate)
        self.assertIn("exit_code=$status", action)

    def test_workflows_reference_the_local_action_correctly(self) -> None:
        gate = (ROOT / ".github" / "workflows" / "pr-gate.yml").read_text(encoding="utf-8")
        self.assertIn("uses: ./", gate)
        self.assertNotIn("continue-on-error: true", gate)
        self.assertIn("fetch-depth: 0", gate)

    def test_readme_sample_output_matches_the_real_cli(self) -> None:
        """The console block in the README must be real output, not a mock-up."""
        import io
        import re as _re
        from contextlib import redirect_stdout

        from postgres_doctor.cli import main

        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        block = _re.search(r"```console\n\$ postgres-doctor scan demo/unsafe\n(.*?)```", readme, _re.S)
        self.assertIsNotNone(block, "README is missing the demo console block")

        buffer = io.StringIO()
        with redirect_stdout(buffer):
            main(["scan", "demo/unsafe", "--min-score", "80", "--no-color"])
        produced = buffer.getvalue()

        # Compare the load-bearing lines rather than pixel-perfect layout.
        for line in block.group(1).splitlines():
            stripped = line.strip()
            if not stripped:
                continue
            self.assertIn(stripped, produced, f"README shows a line the CLI does not print: {stripped!r}")

    def test_generate_rules_doc_is_a_fixed_point(self) -> None:
        """Re-running the generator must reproduce docs/RULES.md byte for byte."""
        from tools.generate_rules_doc import render_document

        self.assertEqual(render_document(), (ROOT / "docs" / "RULES.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
