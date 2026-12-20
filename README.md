# LockStep

**See what your database migration will lock before it runs.**

LockStep is an agent skill for Claude Code, Codex, Cursor, GitHub Copilot, Gemini CLI and
other agents that read `SKILL.md`. Point it at an EF Core migration or a SQL Server script
and it tells you which tables get locked, roughly for how long, and what could break or
lose data, with the exact line for each step.

> Pre-release, built in public one step a day. SQL Server and EF Core first.

## Try it

Install the skill by copying `skills/lockstep` into your agent's skills folder (for Claude
Code, `~/.claude/skills/`), then in your project:

```text
/lockstep
```

It checks the newest migration, asks at most three questions (table sizes, SQL Server
edition, how you deploy), and writes its report to `lockstep-report/`.

## Without AI

The scanner runs on its own with Python 3.9 or newer and nothing to install:

```bash
python lockstep.py scan path/to/Migrations
python lockstep.py scan migration.sql --sizes table-sizes.json --edition standard
python lockstep.py scan path/to/Migrations --last 1 --fail-on risky   # for CI
```

It only reads files. Nothing is built, run or sent anywhere. What each `LS` number means is
in [sqlserver-locks.md](skills/lockstep/references/sqlserver-locks.md).

There's a demo project in [examples/demo-orders](examples/demo-orders) to try it on.

## Licence

[MIT](LICENSE)
