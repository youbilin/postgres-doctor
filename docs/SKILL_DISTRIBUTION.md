# Distributing the skill

`skills/SKILL.md` follows the portable skill convention: YAML front matter with
`name` and `description`, then plain Markdown instructions. That is enough for
`npx skills add`, Claude Code plugins and Cursor rules.

## `npx skills add`

```bash
npx skills add youbilin/postgres-doctor
```

The installer reads `skills/SKILL.md`, copies it into the target agent's skill
directory and registers the `name`. Requirements kept deliberately minimal so the
file stays installable everywhere:

- single file, no scripts, no assets
- front matter limited to `name` and `description`
- every command in the body is a real `postgres-doctor` invocation

## Cursor

`.cursor/rules/postgres-doctor.mdc` ships in the repository root. Cursor picks it
up automatically for `**/*.sql` and migration directories. It carries the same
"fix only reported lines, never rewrite applied migrations" contract in a shorter
form.

## Claude Code

Add the repository as a plugin source and the `skills/` directory is discovered:

```text
/plugin marketplace add youbilin/postgres-doctor
/plugin install postgres-doctor@youbilin/postgres-doctor
```

Then `postgres-doctor` becomes an invocable skill inside the agent.

## Codex / generic agents

Point the agent at `skills/SKILL.md` directly, or paste it into the system
prompt. The only hard requirement is that the agent can run the CLI:

```bash
pip install postgres-doctor
postgres-doctor scan . --format json
```

## Keeping the copies honest

The three surfaces (Claude skill, Cursor rule, README section) all derive from
the same rule table. `tests/test_docs.py` fails the build when `RuleMeta`, README
or `docs/RULES.md` disagree, so a new rule cannot be added without documenting it
everywhere.
