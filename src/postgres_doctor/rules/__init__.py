"""Rule registry for deterministic PostgreSQL static checks."""

from collections.abc import Callable

from postgres_doctor.models import Finding
from postgres_doctor.rules.index_hygiene import check_index_hygiene
from postgres_doctor.rules.lock_safety import check_lock_safety
from postgres_doctor.rules.rls_security import check_rls_security

RuleChecker = Callable[[str, str], list[Finding]]

ALL_RULES: tuple[RuleChecker, ...] = (
    check_lock_safety,
    check_index_hygiene,
    check_rls_security,
)

__all__ = ["ALL_RULES", "RuleChecker"]
