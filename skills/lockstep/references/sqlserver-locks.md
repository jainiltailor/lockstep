# SQL Server: what a migration locks

How SQL Server behaves when a schema change runs against a table that is in use. LockStep
uses this file to decide, for each step of a migration, what it blocks, for roughly how
long, and what else can go wrong.

Everything here is about SQL Server 2016 and later, and Azure SQL. Behaviour that depends
on the edition is marked **Edition**. When the edition matters and is not known, ask.

## The locks that matter

| Lock | Who takes it | Blocks |
|---|---|---|
| Sch-S (schema stability) | Every query, while it compiles and runs | Only Sch-M |
| S (shared) on the table | An offline index build, some checks | Inserts, updates, deletes |
| X (exclusive) on the table | Lock escalation from a large update or delete | Everything except dirty reads |
| Sch-M (schema modification) | Almost every `ALTER TABLE`, `sp_rename`, `DROP` | Everything, including reads |

Two rules explain most migration outages:

1. **A Sch-M lock waits for every query already running on the table, and every new query
   waits behind it.** A change that takes a millisecond can still freeze a table for as
   long as the slowest open query, such as a report that runs for ten minutes. This is the
   *lock queue* problem.
2. **Locks are held until the transaction commits.** If a migration runs inside one
   transaction, the Sch-M lock from its first `ALTER TABLE` is held until its last
   statement finishes, including any slow backfill after it.

## How long each kind of change takes

| Kind | What SQL Server does | Time |
|---|---|---|
| Metadata only | Changes the table's definition, touches no rows | Milliseconds, plus any wait in the lock queue |
| Size of data | Reads or rewrites every row | Grows with the table's size |
| Index build | Reads every row and writes a new index | Grows with the table's size |

LockStep gives times as rough ranges, never exact numbers, because they depend on hardware,
row width and load. Use these bands for size-of-data work and index builds:

| Rows | Rough time |
|---|---|
| Under 100,000 | Seconds |
| 100,000 to 10 million | Seconds to a few minutes |
| 10 million to 100 million | Minutes, sometimes much longer |
| Over 100 million | Can run for hours. Plan it as its own job |

Always say these are estimates, and say what they are based on (the row count and where
it came from).

## Effects

Each finding is labelled with one or more of these effects. The card and the report use
the same words.

| Effect | Meaning |
|---|---|
| BLOCKS READS AND WRITES | Nothing can use the table while it runs (Sch-M held) |
| BLOCKS WRITES | Reads work, inserts, updates and deletes wait |
| BREAKS OLD CODE | The app version still running during the deploy starts failing |
| CAN FAIL | Fails on some existing data, which rolls the migration back |
| LOSES DATA | Data is removed or cut short and cannot be got back from the database |
| SAFE | Metadata only, short lock, and old code keeps working |

## Operations

Each operation has an ID. The scanner reports these IDs, and the skill explains findings
with them.

### LS01: Create an index without ONLINE = ON

- **Locks:** an offline build of a nonclustered index holds an S lock on the table for the
  whole build. A clustered index holds Sch-M.
- **Effects:** BLOCKS WRITES (nonclustered), BLOCKS READS AND WRITES (clustered).
- **Time:** index build, from the row count.
- **Safer:** `CREATE INDEX ... WITH (ONLINE = ON)`. It still takes very short locks at the
  start and the end, so it can still wait in the lock queue. **Edition:** online index
  operations need Enterprise edition (or Developer, or Azure SQL). On Standard edition,
  build the index at a quiet time instead.
- **Also:** a new unique index CAN FAIL if existing rows have duplicates.

### LS02: Rename a column or a table

- **Locks:** `sp_rename` takes Sch-M briefly. Metadata only.
- **Effects:** BREAKS OLD CODE. During a rolling deploy the old app version still uses the
  old name, and every query it sends fails until it is replaced. Views, stored procedures
  and reports that use the old name break too, because `sp_rename` does not update them.
- **Safer:** expand and contract over several releases: add the new column, write to both,
  copy the old data across in batches, switch reads to the new column, then drop the old
  one in a later release.

### LS03: Make a column shorter, or change its type

- **Locks:** Sch-M while SQL Server checks or rewrites every row.
- **Effects:** BLOCKS READS AND WRITES, CAN FAIL (if any value does not fit, for example
  "String or binary data would be truncated"), and LOSES DATA if values are converted to a
  type that cannot hold them exactly.
- **Time:** size of data.
- **Note:** making a variable-length column *longer* (for example `nvarchar(100)` to
  `nvarchar(200)`) is usually metadata only. Shortening it, or changing the type, is not.
- **Safer:** check first (`SELECT COUNT(*) WHERE LEN(col) > 100`), or add a new column,
  copy in batches and swap, as in LS02.

### LS04: Change int to bigint

- **Locks:** Sch-M while every row is rewritten.
- **Effects:** BLOCKS READS AND WRITES. If the column is a key or is indexed, the indexes and
  foreign keys that use it must be dropped and rebuilt as well.
- **Time:** size of data, plus each index rebuild.
- **Safer:** a new `bigint` column filled in batches, then a short switch-over. Start well
  before the `int` runs out of values.

### LS05: Add a NOT NULL column with a default

- **Locks:** Sch-M.
- **Effects and time:** **Edition.** On Enterprise edition and Azure SQL, adding a `NOT NULL`
  column with a constant default is metadata only: SAFE apart from the lock queue. On
  Standard edition, SQL Server writes the default into every row: BLOCKS READS AND WRITES
  for a size-of-data time.
- **Also:** a default that is not a constant (such as `NEWID()`) is always size of data.
- **Safer:** on Standard edition, add the column as `NULL`, fill it in batches, then make it
  `NOT NULL` (which is LS06).

### LS06: Add a NOT NULL column without a default

- **Effects:** CAN FAIL. SQL Server refuses it if the table has any rows.
- **Safer:** add a default (LS05), or add the column as `NULL` first.

### LS07: Change a column from NULL to NOT NULL

- **Locks:** Sch-M while every row is checked.
- **Effects:** BLOCKS READS AND WRITES, CAN FAIL if any row holds `NULL`.
- **Time:** size of data.
- **Safer:** fill the `NULL`s in batches first, and check none are left. Then make the
  change at a quiet time, or add a `CHECK (col IS NOT NULL) WITH NOCHECK` constraint
  instead.

### LS08: Drop a column or a table

- **Locks:** Sch-M briefly. Metadata only: the space is reclaimed later.
- **Effects:** BREAKS OLD CODE if the old app version still reads or writes it. LOSES DATA.
- **Safer:** stop using it in one release, drop it in the next, and keep a backup.

### LS09: Add a foreign key or check constraint to an existing table

- **Locks:** schema locks on the table while every existing row is checked.
- **Effects:** BLOCKS WRITES (often reads too) for a size-of-data time, CAN FAIL if any
  existing row breaks the rule.
- **Safer:** add it `WITH NOCHECK` (fast, but SQL Server will not trust it for query plans),
  check the existing rows separately, then `ALTER TABLE ... WITH CHECK CHECK CONSTRAINT`
  at a quiet time.

### LS10: Update or delete many rows in one statement

- **Locks:** row locks escalate to a table X lock once one statement holds about 5,000
  locks on the table.
- **Effects:** BLOCKS READS AND WRITES once escalated. The transaction log grows with every
  row, and if the statement fails, rolling it back takes about as long again.
- **Time:** size of data.
- **Safer:** run it in batches (for example `UPDATE TOP (5000) ... WHERE new_col IS NULL` in
  a loop), outside the migration's transaction, and after the schema change has been
  committed.

### LS11: Schema change and data change in the same transaction

- **Locks:** the Sch-M lock from the schema change is held until the data change finishes.
- **Effects:** turns a short, safe change into BLOCKS READS AND WRITES for as long as the
  data change takes.
- **Safer:** split them into two migrations, or run the data change outside the
  transaction.

### LS12: Add a nullable column

- **Locks:** Sch-M briefly. Metadata only.
- **Effects:** SAFE, apart from the lock queue.
- **Note:** listed so the report can say why a step is fine, not only why others are not.

## Waiting safely in the lock queue

Every change that takes Sch-M can freeze the table while it waits. Two ways to limit that:

- `SET LOCK_TIMEOUT 5000;` before the change makes it give up after 5 seconds instead of
  blocking everyone. The deploy fails and can be retried, which is better than an outage.
- For online index operations, `WAIT_AT_LOW_PRIORITY (MAX_DURATION = 1 MINUTES,
  ABORT_AFTER_WAIT = SELF)` lets the change wait without blocking others.

Suggest one of these whenever a table is busy, even for SAFE steps.
