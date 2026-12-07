"""Rule registry: the single source of truth for every deterministic check."""

from __future__ import annotations

from collections.abc import Callable, Iterator

from postgres_doctor.models import Finding
from postgres_doctor.rules.base import FileContext, RuleMeta
from postgres_doctor.rules.index_hygiene import QUERY_RULES, check_index_hygiene
from postgres_doctor.rules.lock_safety import DDL_LOCK_RULES, check_lock_safety
from postgres_doctor.rules.rls_security import SECURITY_RULES, check_rls_security

Checker = Callable[[FileContext], Iterator[Finding]]


class RegisteredRule:
    """A rule function plus the metadata for every rule id it can emit."""

    __slots__ = ("check", "metas", "name")

    def __init__(self, name: str, check: Checker, metas: tuple[RuleMeta, ...]) -> None:
        self.name = name
        self.check = check
        self.metas = metas

    @property
    def ids(self) -> tuple[str, ...]:
        return tuple(meta.id for meta in self.metas)

    def __repr__(self) -> str:  # pragma: no cover - debug helper
        return f"RegisteredRule({self.name}, {len(self.metas)} rules)"


REGISTRY: tuple[RegisteredRule, ...] = (
    RegisteredRule("lock-safety", check_lock_safety, DDL_LOCK_RULES),
    RegisteredRule("query-hygiene", check_index_hygiene, QUERY_RULES),
    RegisteredRule("rls-security", check_rls_security, SECURITY_RULES),
)

ALL_RULES: tuple[RegisteredRule, ...] = REGISTRY

RULE_METAS: dict[str, RuleMeta] = {meta.id: meta for rule in REGISTRY for meta in rule.metas}

RULE_IDS: tuple[str, ...] = tuple(RULE_METAS)

CATEGORIES: dict[str, tuple[RuleMeta, ...]] = {
    "lock": DDL_LOCK_RULES,
    "query": QUERY_RULES,
    "security": SECURITY_RULES,
}


def get_rule(rule_id: str) -> RuleMeta | None:
    return RULE_METAS.get(rule_id.upper())


__all__ = [
    "ALL_RULES",
    "CATEGORIES",
    "REGISTRY",
    "RULE_IDS",
    "RULE_METAS",
    "RegisteredRule",
    "get_rule",
]
