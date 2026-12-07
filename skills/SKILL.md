---
name: postgres-doctor
description: Deterministic PostgreSQL migration and SQL health check closed loop for coding agents.
---

# Postgres Doctor Skill

Run deterministic diagnostics on PostgreSQL migrations and SQL queries before opening a PR or finalizing schema changes.

## Scan -> Fix -> Re-check Loop

1. **Run Baseline Scan**:
   ```bash
   postgres-doctor scan . --format json
   ```
2. **Fix Only Reported Findings**:
   - Address `error` and `warning` rules (`PG001` missing `CONCURRENTLY`, `PG002` unsafe `NOT NULL` column add, `PG101` `SELECT *`, `PG201` missing RLS check).
   - Never mass-refactor unrelated SQL or migration history files that were not flagged.
3. **Re-verify Score**:
   Re-run `postgres-doctor scan` until `score >= 80` (or project target `--min-score`).
