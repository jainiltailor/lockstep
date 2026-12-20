# LockStep

[![CI](https://github.com/jainiltailor/lockstep/actions/workflows/ci.yml/badge.svg)](https://github.com/jainiltailor/lockstep/actions/workflows/ci.yml)
[![Licence: MIT](https://img.shields.io/badge/licence-MIT-blue.svg)](LICENSE)
[![Security: B — Skills Directory](https://www.skillsdirectory.com/api/skills/jainiltailor-lockstep/badge)](https://www.skillsdirectory.com/skills/jainiltailor-lockstep)

See what your database migration will lock before it runs.

![A LockStep card for the migration AddInvoiceSearch: it locks the Invoices table completely for minutes or longer. Six of seven steps are risky and one can lose data. Each step is shown as a bar on a scale from milliseconds to hours.](docs/example-card.svg)

The migration passed review. It ran fine on your laptop, where the table has 200 rows. In
production the table has 12 million, the index builds offline, the new `NOT NULL` column
rewrites every row, and checkout stops working for ten minutes while the app version that
is still running looks for a column that has just been renamed.

LockStep is an AI skill for EF Core and SQL Server. It reads your migration and tells you,
for each step:

1. **What it blocks:** reads and writes, writes only, or nothing
2. **Roughly how long for,** from your real table sizes, shown as a range, never a made-up exact number
3. **What else can go wrong:** fails on existing data, breaks the app version still running, or loses data
4. **A safer way to do it,** and on request a rewritten migration, checked again before you see it

It works in Claude Code, Codex, Cursor, GitHub Copilot, Gemini CLI and other agents, in
any AI chat, and its scanner runs on its own with no AI at all, including in CI.

## Install

LockStep uses the open [Agent Skills](https://agentskills.io) format (`SKILL.md`), so the
same files work in Claude Code, Codex, Cursor, GitHub Copilot, Gemini CLI and many other
AI agents.

**Any agent, one command.** With [Node.js](https://nodejs.org) installed:

```bash
npx skills add jainiltailor/lockstep
```

It asks which of your agents to install it for. Add `-g` to make it available in every project.

**By hand.** Copy the `skills/lockstep` folder into your agent's skills folder, then restart the agent:

| Agent | Skills folder |
|---|---|
| Claude Code | `~/.claude/skills/` |
| Codex | `~/.codex/skills/` |
| Cursor | `~/.cursor/skills/` |
| Gemini CLI | `~/.gemini/skills/` |
| GitHub Copilot | `~/.copilot/skills/` |

For example, for Claude Code on macOS or Linux:

```bash
git clone https://github.com/jainiltailor/lockstep.git
mkdir -p ~/.claude/skills
cp -r lockstep/skills/lockstep ~/.claude/skills/
```

On Windows, in PowerShell:

```powershell
git clone https://github.com/jainiltailor/lockstep.git
New-Item -ItemType Directory -Force "$HOME\.claude\skills" | Out-Null
Copy-Item -Recurse -Force lockstep\skills\lockstep "$HOME\.claude\skills\"
```

**Claude apps.** Download `lockstep-skill.zip` from the
[latest release](https://github.com/jainiltailor/lockstep/releases/latest) and add it as a
skill in Claude's settings.

No agent? LockStep also works [in any AI chat](#use-it-in-any-ai-chat) and
[without AI](#use-it-without-ai).

## Use it

Open your project in your coding agent and type:

```text
/lockstep
```

It checks the migrations that are new on your branch, or the newest one. Name one to check
it instead, for example `/lockstep AddInvoiceSearch`.

If a fact would change the answer, it asks first, at most three questions, each with a
strict default:

```text
LockStep: 3 facts would change this

1. Roughly how many rows are in Invoices? I'll assume over 10 million.
2. Which SQL Server edition runs in production? I'll assume Standard, the stricter case.
3. Do old and new app versions run at the same time during a deploy? I'll assume yes.

Reply with answers, or go to use these defaults.
```

Then you get the report:

> **LockStep: AddInvoiceSearch**
>
> **Verdict:** Not safe during busy hours: locks Invoices completely for minutes or longer
> **Based on:** Invoices 12M rows (table-sizes.json), Standard edition (you), rolling deploy (you)
>
> | Line | Step | Effect | Rough time | LS |
> |---|---|---|---|---|
> | 13 | AddColumn Invoices.SearchText | Safe | a moment | LS12 |
> | 20 | RenameColumn Invoices.Ref to CustomerRef | Breaks old code | a moment | LS02 |
> | 25 | CreateIndex IX_Invoices_CustomerRef | Blocks writes | minutes or longer | LS01 |
> | 30 | AlterColumn Invoices.Notes | Locks table, can fail | minutes or longer | LS03 |
> | 40 | AddColumn Invoices.Region | Locks table | minutes or longer | LS05 |
> | 48 | DropColumn Invoices.LegacyCode | Loses data | a moment | LS08 |
> | 52 | UPDATE Invoices | Locks table | minutes or longer | LS10 |

followed by what happens if you run it now, a safer way for each risky step, and what was
assumed. The report is saved in `lockstep-report/report.md` and the card above in
`lockstep-report/card.svg`.

Say **"write the safer version"** and it writes new migrations in `lockstep-report/safer/`:
online index builds, batched backfills outside the transaction, and renames split across
releases. It scans them again to show every step is now safe, and tells you in which order
to deploy them. Your original migration is never changed.

## Use it in any AI chat

No skills support? [PROMPT.md](PROMPT.md) is the whole skill in one file. Paste it into
ChatGPT, Gemini, Copilot, Claude or any other AI chat, or upload it, then paste your
migration and ask: "Is this migration safe to run in production?"

The chat works through each step by hand. For the scanner's exact view, run it yourself
with the command-line tool below and paste the result back. `python lockstep.py prompt`
prints the same file.

## Use it without AI

Download this repository (**Code**, then **Download ZIP**), unzip it, and run it with
Python 3.9 or newer. Nothing to install.

```bash
python lockstep.py scan path/to/Migrations                  # EF Core migrations
python lockstep.py scan deploy.sql                          # a SQL Server script
python lockstep.py scan Migrations --sizes table-sizes.json --edition standard
python lockstep.py scan Migrations --json > scan.json
python lockstep.py card scan.json -o card.svg               # draw the card
```

The scanner only reads files: it never builds your project, never connects to a database
and never sends anything anywhere. Use `python3` if `python` is not found.

### In CI

`--fail-on risky` exits with code 2 when any step is risky, so a pull request that adds a
dangerous migration fails its checks. For GitHub Actions:

```yaml
- uses: actions/checkout@v4
  with:
    repository: jainiltailor/lockstep
    path: .lockstep
- name: Check new migrations
  run: python .lockstep/lockstep.py scan src/Data/Migrations --last 1 --sizes table-sizes.json --fail-on risky
```

### Table sizes

Times depend on table sizes, and LockStep never guesses them. Put a `table-sizes.json` next
to your migrations, or pass `--sizes`:

```json
{
  "edition": "standard",
  "tables": {
    "Invoices": { "rows": 12000000 },
    "Customers": { "rows": 250000 }
  },
  "deploy": "rolling: two app versions overlap for a few minutes"
}
```

Rough counts are enough. `SELECT COUNT_BIG(*) FROM Invoices` or the row counts in
SQL Server Management Studio will do.

## What it checks

Twelve operations, each explained in [sqlserver-locks.md](skills/lockstep/references/sqlserver-locks.md)
with what it locks, how long, and a safer way:

| ID | Operation | Usual effect |
|---|---|---|
| LS01 | Index built without `ONLINE = ON` | Blocks writes (clustered: locks the table) |
| LS02 | Rename a column or table | Breaks the app version still running |
| LS03 | Make a column shorter, or change its type | Locks the table, can fail |
| LS04 | `int` to `bigint` | Locks the table while every row is rewritten |
| LS05 | `NOT NULL` column with a default | Safe on Enterprise and Azure SQL, locks the table on Standard |
| LS06 | `NOT NULL` column without a default | Fails if the table has rows |
| LS07 | `NULL` to `NOT NULL` | Locks the table, can fail |
| LS08 | Drop a column or table | Loses data, breaks old code |
| LS09 | Foreign key or check constraint on existing rows | Blocks writes, can fail |
| LS10 | Large update or delete in one statement | Escalates to a table lock |
| LS11 | Schema change and data change in one transaction | Holds the schema lock for the whole update |
| LS12 | Nullable column added | Safe |

It also catches what EF Core does quietly: a rename it didn't detect (so the column is
dropped and its data lost), defaults it invents for new `NOT NULL` columns (`0`,
`0001-01-01`), and the transaction it wraps around every migration. See
[ef-core-patterns.md](skills/lockstep/references/ef-core-patterns.md).

## Safe by design

- **It never connects to a database.** No `database update`, no `Migrate()`, no `sqlcmd`,
  not even against a local copy.
- **It writes only to `lockstep-report/`.** Your migrations, model and code are not touched
  unless you ask after reading the report.
- **It never calls a step safe because a fact was missing.** Unknown sizes, editions and
  deploy styles default to the stricter case, and the report lists every assumption.
- **The scanner is plain Python** with no packages and no network access.

## Try it on the demo

[examples/demo-orders](examples/demo-orders) is a small EF Core 8 app with a 40-million-row
`Orders` table and four migrations written the way they often are in real projects. Some
are safe, some are not. Open that folder in your agent and run `/lockstep` to see what it
finds. The answers are deliberately not written down anywhere in this repo.

## FAQ

**Does it work with PostgreSQL or MySQL?**
Not yet. Locks and timings differ a lot between databases, and LockStep's are SQL Server's.
It will say so if you point it at something else.

**Does it work without EF Core?**
Yes. It reads plain SQL Server scripts too, such as migrations for Flyway or DbUp, or SQL
written by hand. With EF Core, it reads either the `.cs` migrations or the script from
`dotnet ef migrations script`.

**How accurate are the times?**
They are rough ranges from row counts, such as "seconds to a few minutes". Real times
depend on hardware, row width and load, so treat them as a warning level, not a promise.
The card and report always say what they are based on.

**Azure SQL?**
Yes. Azure SQL has the Enterprise features that matter here, such as online index builds.
Set `"edition": "azure"`.

**Does my code leave my computer?**
The scanner sends nothing anywhere. In an agent or chat, your migration goes wherever that
AI already sends your code, exactly as when you use it normally.

## Contributing

Real results are the most useful contribution, especially a step LockStep got wrong. See
[CONTRIBUTING.md](CONTRIBUTING.md) and the
[result template](https://github.com/jainiltailor/lockstep/issues/new?template=result.md).

## Licence

[MIT](LICENSE)
