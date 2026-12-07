"""Deterministic PostgreSQL migration and SQL safety doctor."""

from postgres_doctor.scanner import scan_path

__version__ = "0.1.0"
__all__ = ["__version__", "scan_path"]
