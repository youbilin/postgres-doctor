# Privacy & Offline Static Analysis Guarantee

- **Zero Database Connections**: `postgres-doctor` analyzes SQL migrations and query files statically on disk; it never asks for production database credentials in its default mode.
- **Zero Telemetry**: No analytics, crash reporting, or outbound network requests.
- **Safe Agent Loop**: Structured JSON output enables local coding agents to fix flagged lines cleanly without sending schemas to external third-party SaaS scanners.
