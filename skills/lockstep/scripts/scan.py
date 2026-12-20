#!/usr/bin/env python3
"""Scan database migrations for steps that lock tables, break old code or lose data.

Usage:
    python scan.py path/to/Migrations                     # EF Core migrations (.cs)
    python scan.py migration.sql                          # a SQL Server script
    python scan.py Migrations --sizes table-sizes.json    # use real row counts
    python scan.py Migrations --edition standard          # enterprise, standard or azure
    python scan.py Migrations --last 1                    # only the newest migration
    python scan.py Migrations --json                      # for tools and AI agents
    python scan.py Migrations --fail-on risky             # exit 2 if anything is risky (CI)

It only reads files: nothing is built, run or sent anywhere. The operation IDs (LS01 to
LS12) are explained in ../references/sqlserver-locks.md.

Needs Python 3.9 or newer. No other packages.
"""

import argparse
import json
import os
import re
import sys
from pathlib import Path

SKIP_DIRS = {".git", "bin", "obj", "node_modules", ".vs", ".idea", "lockstep-report"}
SIZE_FILES = ("table-sizes.json", "lockstep.json")

RW = "BLOCKS READS AND WRITES"
WRITES = "BLOCKS WRITES"
OLD_CODE = "BREAKS OLD CODE"
FAIL = "CAN FAIL"
LOSS = "LOSES DATA"
SAFE = "SAFE"
SEVERITY = [RW, LOSS, WRITES, OLD_CODE, FAIL, SAFE]

TITLES = {
    "LS01": "Index built offline", "LS02": "Rename", "LS03": "Column made shorter or changed",
    "LS04": "int to bigint", "LS05": "NOT NULL column with a default",
    "LS06": "NOT NULL column without a default", "LS07": "NULL to NOT NULL",
    "LS08": "Drop", "LS09": "Constraint checked against existing rows",
    "LS10": "Large update or delete", "LS11": "Schema and data change in one transaction",
    "LS12": "Nullable column added",
}
ONLINE_EDITIONS = {"enterprise", "developer", "azure"}
INVENTED_DEFAULTS = {"0", "0L", "0m", "0.0", "0d", '""', "''", "false", "string.Empty"}


class ScanError(Exception):
    """A file cannot be read or the options are wrong."""


# ---------------------------------------------------------------- context


class Context:
    """What is known about the database: table sizes, edition and how it is deployed."""

    def __init__(self, sizes=None, edition=None, rolling=None, source=None):
        self.sizes = {name.lower(): rows for name, rows in (sizes or {}).items()}
        self.edition = (edition or "").lower() or None
        self.rolling = rolling
        self.source = source
        self.missing_sizes = set()
        self.needs_edition = False

    def rows(self, table):
        rows = self.sizes.get(bare(table).lower())
        if rows is None:
            self.missing_sizes.add(bare(table))
        return rows

    def time(self, kind, table):
        if kind == "metadata":
            return "milliseconds, plus any wait for locks"
        rows = self.rows(table)
        if rows is None:
            return "grows with the table's size (size not known)"
        if rows < 100_000:
            band = "seconds"
        elif rows < 10_000_000:
            band = "seconds to a few minutes"
        elif rows < 100_000_000:
            band = "minutes, sometimes much longer"
        else:
            band = "can run for hours"
        return f"{band} ({rows:,} rows)"


def load_context(path=None, folder=None, edition=None):
    data, source = {}, None
    candidates = [Path(path)] if path else [Path(folder) / name for name in SIZE_FILES] if folder else []
    for candidate in candidates:
        if candidate.is_file():
            try:
                data = json.loads(candidate.read_text(encoding="utf-8-sig"))
            except (OSError, ValueError) as error:
                raise ScanError(f"Cannot read {candidate}: {error}")
            source = candidate
            break
    else:
        if path:
            raise ScanError(f"Cannot find {path}")
    sizes = {}
    for name, value in (data.get("tables") or {}).items():
        rows = value.get("rows") if isinstance(value, dict) else value
        if isinstance(rows, (int, float)):
            sizes[name] = int(rows)
    deploy = str(data.get("deploy", "")).lower()
    rolling = True if "rolling" in deploy else (False if deploy else None)
    return Context(sizes, edition or data.get("edition"), rolling, source)


# ---------------------------------------------------------------- helpers


def bare(name):
    """[dbo].[Orders] -> Orders"""
    name = name.strip().rstrip(";")
    parts = [p.strip("[]\"`") for p in re.split(r"\.(?![^\[]*\])", name)]
    return parts[-1] if parts else name


def line_of(text, index):
    return text.count("\n", 0, index) + 1


def step(file, line, migration, call, target, rule, effects, time, notes=(), ask=None):
    return {"file": file, "line": line, "migration": migration, "call": call,
            "target": target, "rule": rule, "title": TITLES.get(rule, ""),
            "effects": list(effects), "time": time, "notes": list(notes), "ask": ask}


def parse_sql_type(text):
    """'nvarchar(100)' -> ('nvarchar', 100); 'nvarchar(max)' -> ('nvarchar', inf)."""
    match = re.match(r"\s*\[?(\w+)\]?\s*(?:\(\s*(max|\d+)\s*(?:,\s*\d+\s*)?\))?", text or "", re.I)
    if not match:
        return None, None
    size = match.group(2)
    length = float("inf") if size and size.lower() == "max" else (int(size) if size else None)
    return match.group(1).lower(), length


def compare_types(old, new, old_len=None, new_len=None):
    """Classify a column type change: 'same', 'longer', 'shorter', 'bigint', 'changed'."""
    old_base, old_size = parse_sql_type(old)
    new_base, new_size = parse_sql_type(new)
    old_size = old_len if old_len is not None else old_size
    new_size = new_len if new_len is not None else new_size
    if old_base is None or new_base is None:
        return "unknown"
    if old_base == "int" and new_base == "bigint":
        return "bigint"
    if old_base != new_base:
        return "changed"
    if old_size is None or new_size is None or old_size == new_size:
        return "same"
    return "longer" if new_size > old_size else "shorter"


# ---------------------------------------------------------------- SQL statements


DATA_CHANGE = re.compile(r"^\s*(?:WITH\s.+?\)\s*)?(UPDATE|DELETE)\b", re.I | re.S)


def classify_sql(sql, ctx, where, columns=None, created=()):
    """Classify one SQL statement. Returns (steps, kind) where kind is 'schema', 'data' or None."""
    file, line, migration = where
    text = " ".join(sql.split())
    upper = text.upper()
    columns = columns if columns is not None else {}

    def make(call, target, rule, effects, time, notes=(), ask=None):
        return step(file, line, migration, call, target, rule, effects, time, notes, ask)

    if not text or upper.startswith(("DECLARE ", "SELECT ", "SET NOCOUNT", "PRINT ", "BEGIN TRAN",
                                     "COMMIT", "ROLLBACK", "IF OBJECT_ID", "USE ")):
        return [], None
    if "__EFMIGRATIONSHISTORY" in upper:
        return [], None
    if upper.startswith("SET LOCK_TIMEOUT"):
        return [], "timeout"

    m = re.match(r"CREATE\s+TABLE\s+(\S+)\s*\((.*)\)\s*$", text, re.I)
    if m:
        table = bare(m.group(1))
        for col in re.finditer(r"(?:^|,)\s*\[?(\w+)\]?\s+(\w+(?:\s*\([^)]*\))?)", m.group(2)):
            if col.group(1).upper() not in ("CONSTRAINT", "PRIMARY", "FOREIGN", "INDEX", "UNIQUE"):
                columns[(table.lower(), col.group(1).lower())] = col.group(2)
        return [make("CREATE TABLE", table, None, [SAFE], "milliseconds",
                     ["New table: nobody is using it yet."])], "schema"

    m = re.match(r"CREATE\s+(UNIQUE\s+)?(CLUSTERED\s+|NONCLUSTERED\s+)?INDEX\s+(\S+)\s+ON\s+(\S+)",
                 text, re.I)
    if m:
        unique, clustered, index, table = bool(m.group(1)), bool(m.group(2) and
                                                m.group(2).upper().startswith("CLUSTERED")), \
            bare(m.group(3)), bare(m.group(4))
        online = bool(re.search(r"ONLINE\s*=\s*ON", text, re.I))
        return [index_step(make, f"CREATE INDEX {index}", table, unique, clustered, online,
                           ctx, table.lower() in created)], "schema"

    m = re.match(r"EXEC(?:UTE)?\s+sp_rename\s+N?'([^']+)'\s*,\s*N?'([^']+)'(?:\s*,\s*N?'(\w+)')?",
                 text, re.I)
    if m:
        old, new, kind = m.group(1), m.group(2), (m.group(3) or "OBJECT").upper()
        parts = [p.strip("[]") for p in re.split(r"\]\.\[|\.", old.strip("[]"))]
        if kind == "COLUMN" and len(parts) >= 2:
            table, col = parts[-2], parts[-1]
            if (table.lower(), col.lower()) in columns:
                columns[(table.lower(), new.lower())] = columns.pop((table.lower(), col.lower()))
            return [rename_step(make, "sp_rename", f"{table}.{col} -> {new}", ctx)], "schema"
        return [rename_step(make, "sp_rename", f"{parts[-1]} -> {new}", ctx)], "schema"

    m = re.match(r"ALTER\s+TABLE\s+(\S+)\s+ALTER\s+COLUMN\s+(\S+)\s+(\w+(?:\s*\([^)]*\))?)(.*)$",
                 text, re.I)
    if m:
        table, col, new_type, rest = bare(m.group(1)), bare(m.group(2)), m.group(3), m.group(4)
        key = (table.lower(), col.lower())
        old_type = columns.get(key)
        columns[key] = new_type
        not_null = bool(re.search(r"\bNOT\s+NULL\b", rest, re.I))
        return [alter_step(make, "ALTER COLUMN", table, col, old_type, new_type, None, None,
                           None, not_null, ctx)], "schema"

    m = re.match(r"ALTER\s+TABLE\s+(\S+)\s+(WITH\s+(NO)?CHECK\s+)?ADD\s+(CONSTRAINT\s+\S+\s+)?"
                 r"(FOREIGN\s+KEY|CHECK|PRIMARY\s+KEY|UNIQUE)\b", text, re.I)
    if m:
        table, nocheck, kind = bare(m.group(1)), bool(m.group(3)), m.group(5).upper()
        if table.lower() in created:
            return [make(f"ADD {kind}", table, None, [SAFE], "milliseconds",
                         ["The table is new in this migration."])], "schema"
        if kind.startswith("PRIMARY") or kind == "UNIQUE":
            return [index_step(make, f"ADD {' '.join(kind.split())}", table, True,
                               kind.startswith("PRIMARY"), False, ctx, False)], "schema"
        if nocheck:
            return [make(f"ADD {kind} WITH NOCHECK", table, "LS09", [SAFE],
                         "milliseconds, plus any wait for locks",
                         ["Existing rows are not checked, so SQL Server will not trust it "
                          "for query plans until it is checked."])], "schema"
        return [constraint_step(make, f"ADD {' '.join(kind.split())}", table, ctx)], "schema"

    m = re.match(r"ALTER\s+TABLE\s+(\S+)\s+ADD\s+(\S+)\s+(\w+(?:\s*\([^)]*\))?)(.*)$", text, re.I)
    if m:
        table, col, col_type, rest = bare(m.group(1)), bare(m.group(2)), m.group(3), m.group(4)
        columns[(table.lower(), col.lower())] = col_type
        not_null = bool(re.search(r"\bNOT\s+NULL\b", rest, re.I))
        default = re.search(r"\bDEFAULT\s+(.+?)(?:\s+(?:WITH|CONSTRAINT)\b|$)", rest, re.I)
        return [add_column_step(make, "ADD COLUMN", table, col, not_null,
                                default.group(1) if default else None, ctx,
                                table.lower() in created)], "schema"

    m = re.match(r"ALTER\s+TABLE\s+(\S+)\s+DROP\s+COLUMN\s+(\S+)", text, re.I)
    if m:
        table, col = bare(m.group(1)), bare(m.group(2))
        columns.pop((table.lower(), col.lower()), None)
        return [drop_step(make, "DROP COLUMN", f"{table}.{col}", ctx)], "schema"
    if re.match(r"ALTER\s+TABLE\s+\S+\s+DROP\s+CONSTRAINT", text, re.I) or \
            re.match(r"IF\s+@\w+\s+IS\s+NOT\s+NULL\s+EXEC", text, re.I):
        return [], None
    m = re.match(r"DROP\s+TABLE\s+(?:IF\s+EXISTS\s+)?(\S+)", text, re.I)
    if m:
        return [drop_step(make, "DROP TABLE", bare(m.group(1)), ctx)], "schema"
    m = re.match(r"DROP\s+INDEX\s+(\S+)(?:\s+ON\s+(\S+))?", text, re.I)
    if m:
        return [make("DROP INDEX", bare(m.group(1)), None, [SAFE],
                     "milliseconds, plus any wait for locks",
                     ["Queries that relied on this index will get slower."])], "schema"

    inner = text
    loop = re.match(r"(WHILE|BEGIN|IF)\b", text, re.I)
    if loop:
        found = re.search(r"\b(UPDATE|DELETE)\b", text, re.I)
        if not found:
            return [], None
        inner = text[found.start():]
    m = re.match(r"(UPDATE|DELETE)\s+(TOP\s*\(\s*\d+\s*\)\s+)?(?:FROM\s+)?(\S+)", inner, re.I)
    if m:
        verb, top, table = m.group(1).upper(), bool(m.group(2)), bare(m.group(3))
        if top:
            return [make(f"{verb} in batches", table, None, [SAFE], ctx.time("size", table),
                         ["Batched, so each batch holds its locks only briefly."])], "data"
        notes = ["Row locks escalate to a table lock after about 5,000 rows."]
        if not re.search(r"\bWHERE\b", inner, re.I):
            notes.append("No WHERE clause: every row is touched.")
        return [make(verb, table, "LS10", [RW], ctx.time("size", table), notes)], "data"
    return [], None


def index_step(make, call, table, unique, clustered, online, ctx, new_table):
    notes = []
    if new_table:
        return make(call, table, None, [SAFE], "milliseconds",
                    ["The table is new in this migration, so it is empty."])
    effects = []
    if online:
        if ctx.edition and ctx.edition not in ONLINE_EDITIONS:
            effects.append(FAIL)
            notes.append(f"ONLINE = ON needs Enterprise edition or Azure SQL, not {ctx.edition}.")
            rule = "LS01"
        else:
            rule = None
            effects.append(SAFE)
            notes.append("Online build: only short locks at the start and the end.")
            if not ctx.edition:
                ctx.needs_edition = True
    else:
        rule = "LS01"
        effects.append(RW if clustered else WRITES)
        if not ctx.edition or ctx.edition in ONLINE_EDITIONS:
            notes.append("Add WITH (ONLINE = ON) to keep the table usable while it builds.")
        else:
            notes.append("Standard edition cannot build indexes online: run it at a quiet time.")
    if unique:
        effects.append(FAIL)
        notes.append("Fails if existing rows have duplicate values.")
    return make(call, table, rule, effects, ctx.time("index", table), notes)


def rename_step(make, call, target, ctx):
    notes = ["The old app version still uses the old name until it is replaced.",
             "Views, procedures and reports that use the old name break too."]
    if ctx.rolling is False:
        notes[0] = "Old and new app versions do not run together here, but views and reports may."
    return make(call, target, "LS02", [OLD_CODE], "milliseconds, plus any wait for locks", notes)


def drop_step(make, call, target, ctx):
    return make(call, target, "LS08", [OLD_CODE, LOSS], "milliseconds, plus any wait for locks",
                ["Only safe once no running code uses it. Keep a backup."])


def constraint_step(make, call, table, ctx):
    return make(call, table, "LS09", [WRITES, FAIL], ctx.time("size", table),
                ["Every existing row is checked while the table is locked.",
                 "Fails if any existing row breaks the rule."])


def alter_step(make, call, table, col, old_type, new_type, old_len, new_len, old_nullable,
               not_null, ctx):
    target = f"{table}.{col}"
    change = compare_types(old_type, new_type, old_len, new_len) if old_type else "unknown"
    if change == "bigint":
        return make(call, target, "LS04", [RW], ctx.time("size", table),
                    ["Every row is rewritten. Indexes and keys on the column must be rebuilt."])
    if change == "shorter":
        return make(call, target, "LS03", [RW, FAIL], ctx.time("size", table),
                    [f"{old_type} to {new_type}: every row is checked.",
                     "Fails if any value is too long."])
    if change == "changed":
        return make(call, target, "LS03", [RW, FAIL], ctx.time("size", table),
                    [f"{old_type} to {new_type}: every row is rewritten.",
                     "Fails, or loses precision, if a value does not convert."])
    if old_nullable and not_null:
        return make(call, target, "LS07", [RW, FAIL], ctx.time("size", table),
                    ["Every row is checked. Fails if any row holds NULL."])
    if change == "unknown":
        return make(call, target, "LS03", [RW, FAIL], ctx.time("size", table),
                    [f"The old type is not in the scanned files. If it gets shorter or changes "
                     f"type, every row is checked or rewritten."],
                    ask=f"What is the current type of {target}?")
    if change == "longer":
        return make(call, target, None, [SAFE], "milliseconds, plus any wait for locks",
                    [f"{old_type} to {new_type}: longer, so metadata only."])
    return make(call, target, None, [SAFE], "milliseconds, plus any wait for locks", [])


def add_column_step(make, call, table, col, not_null, default, ctx, new_table, invented=False):
    target = f"{table}.{col}"
    if new_table:
        return make(call, target, None, [SAFE], "milliseconds", ["The table is new in this migration."])
    if not not_null:
        return make(call, target, "LS12", [SAFE], "milliseconds, plus any wait for locks",
                    ["Metadata only."])
    if default is None:
        return make(call, target, "LS06", [FAIL], "milliseconds",
                    ["SQL Server refuses this if the table has any rows."])
    notes = []
    if invented:
        shown = re.sub(r"(?<=\d)[LlMmDdFf]$", "", default.strip())
        notes.append(f"Every existing row gets {shown}, which may look real but isn't.")
    if re.search(r"NEWID|NEWSEQUENTIALID|RAND\s*\(", default, re.I):
        return make(call, target, "LS05", [RW], ctx.time("size", table),
                    ["The default is not a constant, so every row is written."] + notes)
    if ctx.edition in ONLINE_EDITIONS:
        return make(call, target, "LS05", [SAFE], "milliseconds, plus any wait for locks",
                    [f"Metadata only on {ctx.edition}."] + notes)
    if ctx.edition:
        return make(call, target, "LS05", [RW], ctx.time("size", table),
                    [f"On {ctx.edition} edition the default is written into every row."] + notes)
    ctx.needs_edition = True
    return make(call, target, "LS05", [RW], ctx.time("size", table),
                ["Depends on the edition: metadata only on Enterprise and Azure SQL, "
                 "but every row is written on Standard."] + notes,
                ask="Which SQL Server edition runs in production?")


# ---------------------------------------------------------------- SQL files


def split_sql(text):
    """Yield (statement, offset) pairs, splitting on GO lines and on ; outside quotes."""
    batches, start = [], 0
    for m in re.finditer(r"^[ \t]*GO[ \t]*(?:\r?\n|$)", text, re.I | re.M):
        batches.append((text[start:m.start()], start))
        start = m.end()
    batches.append((text[start:], start))
    for batch, offset in batches:
        current, begin, i, quote = [], None, 0, None
        while i < len(batch):
            ch = batch[i]
            if quote:
                current.append(ch)
                if ch == quote:
                    if i + 1 < len(batch) and batch[i + 1] == quote:
                        current.append(batch[i + 1])
                        i += 1
                    else:
                        quote = None
            elif ch == "-" and batch.startswith("--", i):
                end = batch.find("\n", i)
                i = len(batch) if end == -1 else end
                continue
            elif ch in "'[":
                quote = "'" if ch == "'" else "]"
                if begin is None:
                    begin = i
                current.append(ch)
            elif ch == ";":
                if begin is not None:
                    yield "".join(current), offset + begin
                current, begin = [], None
            else:
                if begin is None and not ch.isspace():
                    begin = i
                current.append(ch)
            i += 1
        if begin is not None and "".join(current).strip():
            yield "".join(current), offset + begin


def scan_sql(path, display, ctx):
    text = read(path)
    steps, columns, created, pending = [], {}, set(), []
    in_tx, tx_schema, timeout = False, False, False
    for statement, offset in split_sql(text):
        flat = " ".join(statement.split()).upper()
        line = line_of(text, offset)
        if flat.startswith("BEGIN TRAN"):
            in_tx, tx_schema = True, False
            continue
        if flat.startswith(("COMMIT", "ROLLBACK")):
            in_tx = False
            continue
        history = re.search(r"__EFMigrationsHistory.*?VALUES\s*\(\s*N?'([^']+)'", statement,
                            re.I | re.S)
        if history:
            for item in pending:
                item["migration"] = history.group(1)
            steps.extend(pending)
            pending, created = [], set()
            continue
        found, kind = classify_sql(statement, ctx, (display, line, None), columns, created)
        if kind == "timeout":
            timeout = True
            continue
        if flat.startswith("CREATE TABLE"):
            m = re.match(r"CREATE\s+TABLE\s+(\S+)", statement.strip(), re.I)
            created.add(bare(m.group(1)).lower())
        if kind == "data" and in_tx and tx_schema:
            for item in found:
                add_ls11(item)
        if kind == "schema" and in_tx:
            tx_schema = True
        pending.extend(found)
    for item in pending:
        item["migration"] = item["migration"] or Path(display).name
    steps.extend(pending)
    return steps, timeout


def add_ls11(item):
    if item["rule"] is None or SAFE in item["effects"]:
        item["effects"] = [RW]
    item["rule"] = item["rule"] or "LS11"
    item["title"] = TITLES[item["rule"]]
    item["notes"].append("Runs in the same transaction as a schema change, so that change's "
                         "lock is held until this finishes (LS11).")


# ---------------------------------------------------------------- C# migrations


def find_close(text, start, open_ch="(", close_ch=")"):
    """Index of the bracket that closes the one at text[start], skipping strings."""
    depth, i = 0, start
    while i < len(text):
        ch = text[i]
        if ch == '"' or (ch == "@" and text.startswith('@"', i)):
            verbatim = ch == "@"
            i += 2 if verbatim else 1
            while i < len(text):
                if verbatim and text[i] == '"':
                    if text.startswith('""', i):
                        i += 2
                        continue
                    break
                if not verbatim and text[i] == "\\":
                    i += 2
                    continue
                if not verbatim and text[i] == '"':
                    break
                i += 1
        elif ch == "'":
            i += 3 if text.startswith("\\", i + 1) else 2
            i = text.find("'", i)
        elif ch == open_ch:
            depth += 1
        elif ch == close_ch:
            depth -= 1
            if depth == 0:
                return i
        i += 1
    raise ScanError("unbalanced brackets")


def split_args(text):
    parts, depth, current, i = [], 0, [], 0
    while i < len(text):
        ch = text[i]
        if ch in "\"@'":
            if ch == "@" and not text.startswith('@"', i):
                current.append(ch)
                i += 1
                continue
            j = find_string_end(text, i)
            current.append(text[i:j + 1])
            i = j + 1
            continue
        if ch in "([{<":
            depth += 1
        elif ch in ")]}>":
            depth -= 1
        if ch == "," and depth == 0:
            parts.append("".join(current).strip())
            current = []
        else:
            current.append(ch)
        i += 1
    if "".join(current).strip():
        parts.append("".join(current).strip())
    return parts


def find_string_end(text, i):
    if text[i] == "'":
        end = text.find("'", i + (3 if text.startswith("\\", i + 1) else 2))
        return end if end != -1 else len(text) - 1
    verbatim = text[i] == "@"
    j = i + (2 if verbatim else 1)
    while j < len(text):
        if verbatim and text[j] == '"':
            if text.startswith('""', j):
                j += 2
                continue
            return j
        if not verbatim and text[j] == "\\":
            j += 2
            continue
        if not verbatim and text[j] == '"':
            return j
        j += 1
    return len(text) - 1


def value(raw):
    raw = raw.strip()
    m = re.match(r'^@"(.*)"$', raw, re.S)
    if m:
        return m.group(1).replace('""', '"')
    m = re.match(r'^"(.*)"$', raw, re.S)
    if m:
        return bytes(m.group(1), "utf-8").decode("unicode_escape")
    if raw in ("true", "false"):
        return raw == "true"
    m = re.match(r"^typeof\((\w+)\)$", raw)
    if m:
        return {"int": "int", "Int32": "int", "long": "long", "Int64": "long"}.get(m.group(1), m.group(1))
    m = re.match(r"^-?\d+[LlMmDdFf]?$", raw)
    if m:
        return int(re.sub(r"[LlMmDdFf]$", "", raw))
    return {"raw": raw}


def parse_call(text, open_at):
    close = find_close(text, open_at)
    named, positional = {}, []
    for part in split_args(text[open_at + 1:close]):
        m = re.match(r"^(\w+)\s*:\s*(.*)$", part, re.S)
        if m and not part.startswith(("@", '"')):
            named[m.group(1)] = m.group(2).strip()
        else:
            positional.append(part)
    annotations, i = {}, close + 1
    while True:
        m = re.match(r"\s*\.\s*(\w+)\s*\(", text[i:])
        if not m:
            break
        inner_open = i + m.end() - 1
        inner_close = find_close(text, inner_open)
        if m.group(1) == "Annotation":
            args = split_args(text[inner_open + 1:inner_close])
            if len(args) >= 2:
                key = value(args[0])
                annotations[key if isinstance(key, str) else args[0]] = value(args[1])
        i = inner_close + 1
    return named, positional, annotations


def up_body(text):
    m = re.search(r"void\s+Up\s*\(\s*MigrationBuilder\s+(\w+)\s*\)", text)
    if not m:
        return None, None, None
    brace = text.find("{", m.end())
    return brace, find_close(text, brace, "{", "}"), m.group(1)


def migration_id(text, path):
    m = re.search(r'\[Migration\("([^"]+)"\)\]', text)
    return m.group(1) if m else Path(path).stem


def scan_cs(path, display, ctx):
    text = read(path)
    start, end, builder = up_body(text)
    if start is None:
        return [], migration_id(text, path)
    migration = migration_id(text, path)
    steps, created, schema_seen, timeout = [], set(), False, False
    drops, adds = [], []
    columns = {}
    pattern = re.compile(rf"\b{re.escape(builder)}\s*\.\s*(\w+)\s*(?:<\s*([\w?]+)\s*>)?\s*\(")
    for m in pattern.finditer(text, start, end):
        call, generic = m.group(1), m.group(2)
        named, positional, annotations = parse_call(text, m.end() - 1)
        line = line_of(text, m.start())

        def arg(key):
            return value(named[key]) if key in named else None

        def make(c, target, rule, effects, time, notes=(), ask=None):
            return step(display, line, migration, c, target, rule, effects, time, notes, ask)

        table = arg("table") or arg("name") or "?"
        table = table if isinstance(table, str) else "?"
        found, kind = [], "schema"
        if call == "CreateTable":
            created.add(str(arg("name")).lower())
            found = [make(call, str(arg("name")), None, [SAFE], "milliseconds",
                          ["New table: nobody is using it yet."])]
        elif call == "CreateIndex":
            online = annotations.get("SqlServer:Online") is True
            clustered = annotations.get("SqlServer:Clustered") is True
            found = [index_step(make, f"{call} {arg('name')}", table, arg("unique") is True,
                                clustered, online, ctx, table.lower() in created)]
        elif call == "AddUniqueConstraint":
            found = [index_step(make, call, table, True, False, False, ctx, table.lower() in created)]
        elif call in ("AddPrimaryKey", "DropPrimaryKey"):
            found = [index_step(make, call, table, call == "AddPrimaryKey", True, False, ctx,
                                table.lower() in created)]
        elif call == "RenameColumn":
            found = [rename_step(make, call, f"{table}.{arg('name')} -> {arg('newName')}", ctx)]
        elif call == "RenameTable":
            found = [rename_step(make, call, f"{arg('name')} -> {arg('newName')}", ctx)]
        elif call == "AlterColumn":
            col = arg("name")
            old_clr, new_clr = arg("oldClrType"), (generic or "").rstrip("?")
            old_type, new_type = arg("oldType"), arg("type")
            if old_clr == "int" and new_clr == "long":
                old_type, new_type = old_type or "int", new_type or "bigint"
            found = [alter_step(make, call, table, col, old_type, new_type,
                                arg("oldMaxLength"), arg("maxLength"), arg("oldNullable") is True,
                                arg("nullable") is False or "nullable" not in named, ctx)]
            if old_type is None and new_type is not None and not isinstance(new_type, dict):
                found[0]["ask"] = found[0]["ask"] or f"What is the current type of {table}.{col}?"
        elif call == "AddColumn":
            col = arg("name")
            nullable = arg("nullable") is True
            default = named.get("defaultValueSql") or named.get("defaultValue")
            invented = "defaultValue" in named and named["defaultValue"].strip() in INVENTED_DEFAULTS \
                or bool(re.match(r"new DateTime\(1,\s*1,\s*1", named.get("defaultValue", "")))
            found = [add_column_step(make, call, table, col, not nullable,
                                     default, ctx, table.lower() in created, invented)]
            adds.append((table, str(col), named.get("type", ""), found[0]))
        elif call == "DropColumn":
            found = [drop_step(make, call, f"{table}.{arg('name')}", ctx)]
            drops.append((table, str(arg("name")), found[0]))
        elif call == "DropTable":
            found = [drop_step(make, call, str(arg("name")), ctx)]
        elif call in ("AddForeignKey", "AddCheckConstraint"):
            if table.lower() in created:
                found = [make(call, table, None, [SAFE], "milliseconds",
                              ["The table is new in this migration."])]
            else:
                found = [constraint_step(make, call, table, ctx)]
        elif call in ("DropIndex", "DropForeignKey", "DropUniqueConstraint", "DropCheckConstraint",
                      "EnsureSchema", "CreateSequence", "AlterSequence"):
            found = [make(call, table, None, [SAFE], "milliseconds, plus any wait for locks",
                          [])]
        elif call == "Sql":
            sql = value(positional[0]) if positional else None
            if not isinstance(sql, str):
                found = [make(call, "?", None, [FAIL], "unknown",
                              ["Could not read this SQL. It is built in code."],
                              ask="What does this SQL do?")]
                kind = None
            else:
                found, kind = [], None
                for statement, offset in split_sql(sql):
                    if " ".join(statement.split()).upper().startswith("SET LOCK_TIMEOUT"):
                        timeout = True
                        continue
                    items, kind_one = classify_sql(statement, ctx, (display, line, migration),
                                                   columns, created)
                    found.extend(items)
                    kind = kind or kind_one
                    if kind_one == "data" and schema_seen and arg("suppressTransaction") is not True:
                        for item in items:
                            add_ls11(item)
                for item in found:
                    item["call"] = f"Sql: {item['call']}"
        else:
            found = [make(call, table, None, [], "unknown",
                          [f"LockStep does not know {call} yet. Check the generated SQL."])]
            kind = None
        if kind == "schema" and not (call == "CreateTable"):
            schema_seen = True
        steps.extend(found)

    for d_table, d_col, d_step in drops:
        matches = [a_col for a_table, a_col, _, _ in adds
                   if a_table.lower() == d_table.lower() and looks_renamed(d_col, a_col)]
        if matches:
            d_step["notes"].append(f"Dropped while {matches[0]} is added in the same migration: if "
                                   f"this was meant as a rename, the data in {d_col} is lost.")
    if timeout:
        for item in steps:
            item["notes"].append("SET LOCK_TIMEOUT is used, so a long wait fails instead of blocking.")
    return steps, migration


def looks_renamed(old, new):
    """True when two column names look like the same column renamed, e.g. Addr and Address."""
    from difflib import SequenceMatcher

    a, b = old.lower(), new.lower()
    if a == b:
        return False
    return a in b or b in a or SequenceMatcher(None, a, b).ratio() >= 0.7


# ---------------------------------------------------------------- files


def read(path):
    try:
        return Path(path).read_text(encoding="utf-8-sig").replace("\r\n", "\n")
    except (OSError, UnicodeDecodeError) as error:
        raise ScanError(f"Cannot read {path}: {error}")


def is_migration_cs(path, text):
    name = path.name
    return (name.endswith(".cs") and not name.endswith((".Designer.cs", "ModelSnapshot.cs"))
            and re.search(r":\s*Migration\b", text) and "MigrationBuilder" in text)


def find_files(paths):
    cs, sql = [], []
    for given in paths:
        given = Path(given)
        if given.is_file():
            (sql if given.suffix.lower() == ".sql" else cs).append(given)
            continue
        if not given.is_dir():
            raise ScanError(f"Cannot find {given}")
        for directory, subdirs, files in os.walk(given):
            subdirs[:] = sorted(d for d in subdirs if d not in SKIP_DIRS and not d.startswith("."))
            for name in sorted(files):
                path = Path(directory) / name
                if path.suffix.lower() == ".sql":
                    sql.append(path)
                elif path.suffix == ".cs":
                    try:
                        text = path.read_text(encoding="utf-8-sig", errors="replace")
                    except OSError:
                        continue
                    if is_migration_cs(path, text):
                        cs.append(path)
    return cs, sql


def display_path(path, base):
    try:
        return Path(path).resolve().relative_to(Path(base).resolve()).as_posix()
    except ValueError:
        return Path(path).as_posix()


def scan(paths, ctx, base=".", last=None, since=None):
    cs_files, sql_files = find_files(paths)
    migrations, skipped = {}, []
    for path in cs_files:
        steps, migration = scan_cs(path, display_path(path, base), ctx)
        migrations.setdefault(migration, {"id": migration, "file": display_path(path, base),
                                          "steps": []})["steps"].extend(steps)
    timeouts = []
    for path in sql_files:
        display = display_path(path, base)
        steps, timeout = scan_sql(path, display, ctx)
        if timeout:
            timeouts.append(display)
        ids = {s["migration"] for s in steps}
        if ids and ids <= set(migrations):
            skipped.append(f"{display} (the same migrations as the .cs files)")
            continue
        for item in steps:
            migrations.setdefault(item["migration"], {"id": item["migration"], "file": display,
                                                      "steps": []})["steps"].append(item)
    ordered = sorted(migrations.values(), key=lambda m: m["id"])
    if since:
        ordered = [m for m in ordered if m["id"] > since]
    if last:
        ordered = ordered[-last:]
    for migration in ordered:
        migration["risky"] = sum(1 for s in migration["steps"] if is_risky(s))
    asks = []
    if ctx.needs_edition and not ctx.edition:
        asks.append("Which SQL Server edition runs in production: Enterprise, Standard or Azure SQL?")
    used = {bare(s["target"].split(".")[0].split(" ->")[0]).lower()
            for m in ordered for s in m["steps"] if s["rule"]}
    missing = sorted(t for t in ctx.missing_sizes if t.lower() in used)
    if missing:
        asks.append(f"Roughly how many rows are in {', '.join(missing)}?")
    if ctx.rolling is None and any(OLD_CODE in s["effects"] for m in ordered for s in m["steps"]):
        asks.append("Do old and new versions of the app run at the same time during a deploy?")
    for migration in ordered:
        for s in migration["steps"]:
            if s["ask"] and s["ask"] not in asks and "edition" not in s["ask"]:
                asks.append(s["ask"])
    return {
        "migrations": ordered,
        "total_steps": sum(len(m["steps"]) for m in ordered),
        "risky_steps": sum(m["risky"] for m in ordered),
        "context": {"sizes_from": str(ctx.source) if ctx.source else None,
                    "edition": ctx.edition, "rolling_deploy": ctx.rolling},
        "skipped": skipped,
        "questions": asks,
    }


def is_risky(item):
    return bool(item["effects"]) and item["effects"] != [SAFE]


def worst(effects):
    for effect in SEVERITY:
        if effect in effects:
            return effect
    return "UNKNOWN"


# ---------------------------------------------------------------- output


def report(result):
    lines = []
    m_count = len(result["migrations"])
    total = result["total_steps"]
    lines.append(f"LockStep scan: {m_count} migration{'s' * (m_count != 1)}, "
                 f"{total} step{'s' * (total != 1)}, {result['risky_steps']} risky")
    ctx = result["context"]
    known = [f"sizes from {ctx['sizes_from']}" if ctx["sizes_from"] else "no table sizes",
             f"edition: {ctx['edition'] or 'not known'}",
             {True: "rolling deploy", False: "not a rolling deploy", None: "deploy: not known"}
             [ctx["rolling_deploy"]]]
    lines.append("Using " + ", ".join(known) + ". Times are rough estimates.")
    for item in result["skipped"]:
        lines.append(f"Skipped {item}.")
    for migration in result["migrations"]:
        lines.append("")
        verdict = "all safe" if not migration["risky"] else f"{migration['risky']} risky"
        lines.append(f"{migration['id']}  ({migration['file']}, {verdict})")
        for s in migration["steps"]:
            label = worst(s["effects"])
            rule = s["rule"] or ""
            lines.append(f"  line {s['line']:<4} {label:<24} {rule:<5} {s['call']} {s['target']}")
            if is_risky(s) or s["notes"]:
                lines.append(f"{'':12}time: {s['time']}")
                extra = [e for e in s["effects"] if e != label and e != SAFE]
                if extra:
                    lines.append(f"{'':12}also: {', '.join(extra)}")
                for note in s["notes"]:
                    lines.append(f"{'':12}{note}")
    if result["questions"]:
        lines.append("")
        lines.append("Answers that would change this report:")
        for question in result["questions"]:
            lines.append(f"  - {question}")
    lines.append("")
    lines.append("What each LS number means: skills/lockstep/references/sqlserver-locks.md")
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Scan migrations for locks and other risks.")
    parser.add_argument("paths", nargs="*", default=["."], help="migration files or folders")
    parser.add_argument("--sizes", help="JSON file of table sizes (default: table-sizes.json "
                                        "in the first folder, if there is one)")
    parser.add_argument("--edition", choices=("enterprise", "standard", "developer", "azure",
                                              "express"), help="SQL Server edition in production")
    parser.add_argument("--last", type=int, help="only the newest N migrations")
    parser.add_argument("--since", help="only migrations after this ID")
    parser.add_argument("--json", action="store_true", help="print the result as JSON")
    parser.add_argument("--fail-on", choices=("risky", "never"), default="never",
                        help="exit with 2 if any step is risky (for CI)")
    args = parser.parse_args(argv)

    try:
        first = Path(args.paths[0])
        folder = first if first.is_dir() else first.parent
        ctx = load_context(args.sizes, None if args.sizes else folder, args.edition)
        result = scan(args.paths, ctx, base=Path.cwd(), last=args.last, since=args.since)
    except ScanError as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(result, indent=2) if args.json else report(result))
    if args.fail_on == "risky" and result["risky_steps"]:
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
