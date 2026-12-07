# Privacy & Offline Guarantee

Postgres Doctor is designed for environments where the database schema *is* the
crown jewel.

- **Zero database connections.** No DSN, no `psql`, no wire protocol client. The
  tool reads `.sql` files from disk and nothing else. `--explain` is not a
  database feature; it prints rule documentation.
- **Zero telemetry.** No analytics, no crash reporting, no usage pings, no
  version check. The only network egress in the whole project is `pip install`
  and GitHub Actions fetching their own actions.
- **Zero outbound requests at runtime.** No HTTP client is imported anywhere in
  `src/`. A scan on an air-gapped machine behaves identically.
- **No credential material is read.** Discovery skips dot-directories, virtual
  environments, `node_modules` and VCS metadata; it never looks for `.env`,
  `pgpass`, SSH keys or cloud credentials.
- **No symlink traversal.** Directory walks do not follow links, so a malicious
  symlink in a repository cannot make the scanner read files outside the tree.
- **Bounded input.** Files above 4 MB are skipped and reported in
  `skipped_files`, so a pathological file cannot exhaust memory.
- **Safe Agent loop.** Structured JSON output lets a local coding agent repair
  flagged lines without shipping schemas to a third-party SaaS scanner.

## What is written to disk

| Path | When | Content |
| --- | --- | --- |
| `--output FILE` | only if you pass it | the rendered report |
| `.pgdoctor.toml` | only on `postgres-doctor init` | your configuration |

Nothing else. No cache directory, no state file, no temp files.

## What appears in CI logs

The report contains file paths, line/column numbers, rule ids and the trimmed
source line (`Finding.snippet`). If a migration file contains secrets inside a
literal, that one line may appear in the log — the same exposure as `git diff`
in a CI log. Use `--format json --output report.json` plus an artifact upload
instead of echoing the report if your migration files embed sensitive literals.
