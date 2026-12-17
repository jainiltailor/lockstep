# LockStep

**See what your database migration will lock before it runs.**

LockStep is an agent skill for Claude Code and other agents that read `SKILL.md`.
Point it at an EF Core migration or a SQL script and it tells you which tables get
locked, roughly for how long, and what could break or lose data, with the exact line
for each finding.

> Work in progress. Being built in public, one step a day.
> SQL Server and EF Core first.

## Licence

[MIT](LICENSE)
