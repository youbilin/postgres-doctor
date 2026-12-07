"""Generate docs/RULES.md from the rule registry (single source of truth)."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from postgres_doctor.rules import CATEGORIES, RULE_METAS  # noqa: E402

GROUPS = (
    (
        "lock",
        "Lock safety and migration safety",
        "These are the rules that prevent a migration from taking an `ACCESS EXCLUSIVE`/`SHARE` lock on a production table.",
    ),
    (
        "query",
        "Query and index hygiene",
        "Rules that keep queries able to use indexes and predictable under load.",
    ),
    (
        "security",
        "Row level security and hardening",
        "Rules that keep a multi-tenant database actually multi-tenant.",
    ),
)


def render_document() -> str:
    out = [
        "# Rules reference",
        "",
        f"postgres-doctor ships **{len(RULE_METAS)} deterministic rules**. Every rule id is stable; "
        "`postgres-doctor explain <ID>` prints the same text.",
        "",
        "Penalties are applied per file with diminishing returns (1st and 2nd hit full, 3rd 50%, "
        "4th 25%, then 10%) and capped per rule per file, so one noisy pattern cannot zero the score.",
        "",
    ]

    for category, title, blurb in GROUPS:
        metas = sorted(CATEGORIES[category], key=lambda item: item.id)
        out.append(f"## {title}")
        out.append("")
        out.append(blurb)
        out.append("")
        out.append("| ID | Severity | Penalty | Cap/file | Rule |")
        out.append("| --- | --- | --- | --- | --- |")
        for meta in metas:
            out.append(f"| `{meta.id}` | {meta.severity} | -{meta.penalty} | -{meta.effective_cap} | {meta.title} |")
        out.append("")
        for meta in metas:
            out.append(f"### `{meta.id}` — {meta.title}")
            out.append("")
            out.append(f"**Severity** `{meta.severity}` · **Penalty** -{meta.penalty} (cap -{meta.effective_cap} per file)")
            out.append("")
            out.append(f"**Why** — {meta.summary}")
            out.append("")
            out.append(f"**Fix** — {meta.fix}")
            out.append("")

    return "\n".join(out)


def main() -> int:
    target = ROOT / "docs" / "RULES.md"
    check_only = "--check" in sys.argv[1:]
    rendered = render_document()
    if check_only:
        existing = target.read_text(encoding="utf-8") if target.is_file() else ""
        if existing != rendered:
            print(f"{target} is stale; run: python tools/generate_rules_doc.py", file=sys.stderr)
            return 1
        print(f"{target} is up to date ({len(RULE_METAS)} rules)")
        return 0
    target.write_text(rendered, encoding="utf-8", newline="\n")
    print(f"wrote {target} ({len(RULE_METAS)} rules)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
