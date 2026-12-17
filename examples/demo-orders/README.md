# Demo: orders database

A small EF Core 8 project for trying LockStep on. It has a `Customers` table and an
`Orders` table, and four migrations written the way they often are in real projects.

Some of the migrations are safe to run on a busy production database. Some are not.
Finding out which, and why, is LockStep's job, so the answers are not written down here.

## What's in it

| Path | What it is |
|---|---|
| `Migrations/` | Four EF Core migrations and the model snapshot |
| `sql/migrations.sql` | The SQL those migrations produce (`dotnet ef migrations script`) |
| `table-sizes.json` | How big each table is in "production", and how the app is deployed |
| `Models/`, `Data/` | The entities and the `DbContext` |

You don't need .NET installed to try LockStep here: it can read the `.cs` migrations and
the `.sql` script as text. If you do have the .NET 8 SDK and want to regenerate the
script:

```bash
cd examples/demo-orders
dotnet tool install --global dotnet-ef   # once
dotnet ef migrations script -o sql/migrations.sql
```

Nothing here connects to a database.

## Trying LockStep on it

Once the skill exists (later this week), open this folder in Claude Code and run:

```
/lockstep
```

Please don't fix the migrations in this folder. They are meant to stay risky.
