# EF Core migrations on SQL Server

What each `migrationBuilder` call turns into, which operation in
[sqlserver-locks.md](sqlserver-locks.md) it is, and the EF Core way to make it safer.
Written for EF Core 8 and later with the SQL Server provider. If a project uses another
version, check the generated SQL, which is the final word.

## See the SQL before it runs

The C# describes intent. The SQL is what locks the table. Generate it without touching a
database:

```bash
dotnet ef migrations script <from> <to> -o migration.sql   # one range of migrations
dotnet ef migrations script --idempotent -o all.sql        # everything, safe to rerun
```

Read the SQL whenever it is available. When it is not, the tables below say what the C#
produces.

## How EF Core applies migrations

- **One transaction per migration.** On SQL Server, EF Core wraps each migration in a
  transaction, so every lock a migration takes is held until its last statement finishes
  (LS11). The generated script shows this as `BEGIN TRANSACTION` ... `COMMIT`.
- **`suppressTransaction: true`** on `migrationBuilder.Sql(...)` runs that statement
  outside the transaction. Use it for batched backfills and for anything that must not hold
  the schema lock.
- **`Database.Migrate()` at startup** means the first instance of the new version applies
  the migration while instances of the old version are still serving traffic. That is the
  rolling-deploy case where BREAKS OLD CODE matters most. Find out how the project applies
  migrations: at startup, with `dotnet ef database update`, with a migration bundle, or
  with a SQL script run by a person.

## Calls and what they become

| Call | SQL | Operation |
|---|---|---|
| `CreateTable` | `CREATE TABLE` | SAFE (new table, nobody uses it yet) |
| `CreateIndex` | `CREATE INDEX` | LS01, unless it is on a table created in the same migration |
| `CreateIndex(..., unique: true)` | `CREATE UNIQUE INDEX` | LS01, and CAN FAIL on duplicates |
| `RenameColumn` | `EXEC sp_rename N'[T].[Old]', N'New', N'COLUMN'` | LS02 |
| `RenameTable` | `EXEC sp_rename N'[Old]', N'New'` | LS02 |
| `AlterColumn` | `ALTER TABLE ... ALTER COLUMN ...` | See below |
| `AddColumn` (`nullable: true`) | `ALTER TABLE ... ADD ... NULL` | LS12 |
| `AddColumn` (`nullable: false`) | `ALTER TABLE ... ADD ... NOT NULL DEFAULT ...` | LS05 |
| `DropColumn` / `DropTable` | `ALTER TABLE ... DROP COLUMN` / `DROP TABLE` | LS08 |
| `AddForeignKey` | `ALTER TABLE ... ADD CONSTRAINT ... FOREIGN KEY` | LS09 |
| `AddCheckConstraint` | `ALTER TABLE ... ADD CONSTRAINT ... CHECK` | LS09 |
| `AddPrimaryKey` / `DropPrimaryKey` | Rebuilds the table's clustered index | LS01 (clustered) |
| `Sql("UPDATE ...")` / `Sql("DELETE ...")` | The statement as written | LS10, and LS11 if a schema change comes before it in the same migration |

### AlterColumn

Compare the new values with the `old...` ones:

| What changed | Operation |
|---|---|
| `maxLength` smaller than `oldMaxLength` | LS03 |
| `maxLength` larger, same type | Usually metadata only: SAFE |
| `type` different from `oldType` (other than a longer length) | LS03 |
| `int` to `bigint` (`oldClrType: typeof(int)`, `type: "bigint"`) | LS04 |
| `oldNullable: true` to `nullable: false` | LS07 |
| `oldNullable: false` to `nullable: true` | SAFE |

EF Core may also drop and recreate indexes or default constraints on the column as part
of an `AlterColumn`. The generated SQL shows them. Count each recreated index as LS01.

## Things EF Core does that are easy to miss

- **Rename seen as drop and add.** If a property was renamed but EF Core did not detect it,
  the migration has `DropColumn` and `AddColumn` instead of `RenameColumn`. That is LS08:
  the old column's data is deleted. Look for a drop and an add on the same table with
  similar names and the same type.
- **Defaults it invents.** A `NOT NULL` column added without a default in the model still
  gets one in the migration: `0`, `""`, `false` or `0001-01-01`. The migration succeeds,
  but every existing row now holds a value that looks real and isn't. Say so.
- **Index for every foreign key.** `AddForeignKey` usually comes with a `CreateIndex` on the
  same column. Check both.

## Making it safer in EF Core

| Problem | In the model | In the migration |
|---|---|---|
| LS01 offline index | `.HasIndex(x => x.Col).IsCreatedOnline()` | `.Annotation("SqlServer:Online", true)` on `CreateIndex` |
| LS10, LS11 big update in the transaction | | Move it to its own migration and use `migrationBuilder.Sql(batchedSql, suppressTransaction: true)` |
| LS02 rename | Add the new property, keep the old one for a release | Expand and contract across several migrations |
| LS05 on Standard edition | Make the property nullable first | `AddColumn` with `nullable: true`, fill in batches, then `AlterColumn` |
| Lock queue | | `migrationBuilder.Sql("SET LOCK_TIMEOUT 5000;")` before the change |

A batched backfill in a migration looks like this:

```csharp
migrationBuilder.Sql(@"
DECLARE @rows int = 1;
WHILE @rows > 0
BEGIN
    UPDATE TOP (5000) [Invoices]
    SET [Region] = N'UK'
    WHERE [Region] IS NULL;
    SET @rows = @@ROWCOUNT;
END", suppressTransaction: true);
```

Change the `WHERE` so that a row is skipped once it is done. Otherwise the loop never ends.

## What the scanner reads

The scanner reads migration `.cs` files as text, without building them. For each call it
picks up these arguments: `name`, `table`, `column`, `newName`, `type`, `oldType`,
`oldClrType`, `nullable`, `oldNullable`, `maxLength`, `oldMaxLength`, `defaultValue`,
`defaultValueSql`, `unique`, `suppressTransaction`, and an `.Annotation("SqlServer:Online",
true)` after `CreateIndex`. Anything it cannot read, such as values built in code, it
reports as "could not read" rather than guessing.
