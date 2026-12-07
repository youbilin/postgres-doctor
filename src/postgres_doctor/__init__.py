"""Deterministic, offline PostgreSQL migration and SQL safety doctor."""

from postgres_doctor.config import Config, load_config
from postgres_doctor.models import DiagnosisReport, Finding
from postgres_doctor.rules import RULE_IDS, RULE_METAS
from postgres_doctor.scanner import analyze_text, scan_path, scan_sql_text

__version__ = "0.2.0"

__all__ = [
    "__version__",
    "Config",
    "DiagnosisReport",
    "Finding",
    "RULE_IDS",
    "RULE_METAS",
    "analyze_text",
    "load_config",
    "scan_path",
    "scan_sql_text",
]
