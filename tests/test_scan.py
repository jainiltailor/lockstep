"""The scanner: each operation in references/sqlserver-locks.md, from C# and from SQL.

These tests use small made-up migrations, not the demo app, so the demo stays a fair test.
"""

import json
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

from tests import ROOT

import scan

RW, WRITES, OLD, FAIL, LOSS, SAFE = (scan.RW, scan.WRITES, scan.OLD_CODE, scan.FAIL,
                                     scan.LOSS, scan.SAFE)


def migration(body, name="20270101000000_Test"):
    return textwrap.dedent(f"""\
        using Microsoft.EntityFrameworkCore.Migrations;

        namespace Shop.Migrations
        {{
            [Migration("{name}")]
            public partial class Test : Migration
            {{
                protected override void Up(MigrationBuilder migrationBuilder)
                {{
        {textwrap.indent(textwrap.dedent(body), " " * 12)}
                }}

                protected override void Down(MigrationBuilder migrationBuilder)
                {{
                    migrationBuilder.DropTable(name: "Ignored");
                }}
            }}
        }}
        """)


def folder(files):
    base = Path(tempfile.mkdtemp())
    for name, text in files.items():
        path = base / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return base


def run(files, sizes=None, edition=None, rolling=None, **options):
    base = folder(files)
    ctx = scan.Context(sizes or {}, edition, rolling)
    return scan.scan([base], ctx, base=base, **options)


def steps(result):
    return [s for m in result["migrations"] for s in m["steps"]]


def only(result):
    found = steps(result)
    assert len(found) == 1, found
    return found[0]


class CSharpTests(unittest.TestCase):
    def cs(self, body, **kw):
        return run({"Migrations/20270101000000_Test.cs": migration(body)}, **kw)

    def test_offline_index_blocks_writes(self):
        s = only(self.cs('migrationBuilder.CreateIndex(name: "IX_T_A", table: "T", column: "A");',
                         sizes={"T": 5_000_000}))
        self.assertEqual((s["rule"], s["effects"]), ("LS01", [WRITES]))
        self.assertIn("5,000,000 rows", s["time"])
        self.assertEqual(s["line"], 10)

    def test_online_index_is_safe_and_fails_on_standard(self):
        body = '''migrationBuilder.CreateIndex(name: "IX_T_A", table: "T", column: "A")
            .Annotation("SqlServer:Online", true);'''
        self.assertEqual(only(self.cs(body, edition="enterprise"))["effects"], [SAFE])
        self.assertEqual(only(self.cs(body, edition="standard"))["effects"], [FAIL])

    def test_unique_index_can_fail(self):
        s = only(self.cs('migrationBuilder.CreateIndex(name: "IX", table: "T", column: "A", '
                         'unique: true);'))
        self.assertEqual(s["effects"], [WRITES, FAIL])

    def test_index_on_a_new_table_is_safe(self):
        result = self.cs('''migrationBuilder.CreateTable(name: "T", columns: table => new
            {
                Id = table.Column<int>(type: "int", nullable: false)
            });
            migrationBuilder.CreateIndex(name: "IX", table: "T", column: "Id");''')
        self.assertEqual([s["effects"] for s in steps(result)], [[SAFE], [SAFE]])

    def test_rename_breaks_old_code(self):
        s = only(self.cs('migrationBuilder.RenameColumn(name: "A", table: "T", newName: "B");'))
        self.assertEqual((s["rule"], s["effects"], s["target"]), ("LS02", [OLD], "T.A -> B"))

    def test_shorter_column(self):
        s = only(self.cs('''migrationBuilder.AlterColumn<string>(name: "Email", table: "T",
            type: "nvarchar(50)", maxLength: 50, nullable: false, oldClrType: typeof(string),
            oldType: "nvarchar(200)", oldMaxLength: 200);'''))
        self.assertEqual((s["rule"], s["effects"]), ("LS03", [RW, FAIL]))

    def test_longer_column_is_safe(self):
        s = only(self.cs('''migrationBuilder.AlterColumn<string>(name: "Email", table: "T",
            type: "nvarchar(400)", nullable: false, oldClrType: typeof(string),
            oldType: "nvarchar(200)");'''))
        self.assertEqual((s["rule"], s["effects"]), (None, [SAFE]))

    def test_int_to_bigint(self):
        s = only(self.cs('''migrationBuilder.AlterColumn<long>(name: "Id", table: "T",
            type: "bigint", nullable: false, oldClrType: typeof(int), oldType: "int");'''))
        self.assertEqual(s["rule"], "LS04")

    def test_null_to_not_null(self):
        s = only(self.cs('''migrationBuilder.AlterColumn<string>(name: "A", table: "T",
            type: "nvarchar(20)", nullable: false, oldClrType: typeof(string),
            oldType: "nvarchar(20)", oldNullable: true);'''))
        self.assertEqual((s["rule"], s["effects"]), ("LS07", [RW, FAIL]))

    def test_nullable_column_is_safe(self):
        s = only(self.cs('migrationBuilder.AddColumn<string>(name: "N", table: "T", '
                         'type: "nvarchar(max)", nullable: true);'))
        self.assertEqual((s["rule"], s["effects"]), ("LS12", [SAFE]))

    def test_not_null_with_default_depends_on_edition(self):
        body = ('migrationBuilder.AddColumn<string>(name: "C", table: "T", type: "nvarchar(3)", '
                'nullable: false, defaultValue: "GBP");')
        self.assertEqual(only(self.cs(body, edition="azure"))["effects"], [SAFE])
        self.assertEqual(only(self.cs(body, edition="standard"))["effects"], [RW])
        unknown = self.cs(body)
        self.assertEqual(only(unknown)["effects"], [RW])
        self.assertTrue(any("edition" in q for q in unknown["questions"]))

    def test_invented_default_is_called_out(self):
        s = only(self.cs('migrationBuilder.AddColumn<long>(name: "P", table: "T", type: "bigint", '
                         'nullable: false, defaultValue: 0L);', edition="enterprise"))
        self.assertTrue(any("gets 0," in note for note in s["notes"]))

    def test_drop_and_add_looks_like_a_lost_rename(self):
        result = self.cs('''migrationBuilder.DropColumn(name: "Addr", table: "T");
            migrationBuilder.AddColumn<string>(name: "Address", table: "T", nullable: true);''')
        dropped = steps(result)[0]
        self.assertEqual((dropped["rule"], dropped["effects"]), ("LS08", [OLD, LOSS]))
        self.assertTrue(any("rename" in note for note in dropped["notes"]))

    def test_unrelated_drop_and_add_is_not_called_a_rename(self):
        result = self.cs('''migrationBuilder.DropColumn(name: "LegacyCode", table: "T");
            migrationBuilder.AddColumn<string>(name: "Region", table: "T", nullable: true);''')
        self.assertFalse(any("rename" in note for note in steps(result)[0]["notes"]))

    def test_foreign_key_on_an_existing_table(self):
        s = only(self.cs('''migrationBuilder.AddForeignKey(name: "FK", table: "T", column: "U",
            principalTable: "Users", principalColumn: "Id");'''))
        self.assertEqual((s["rule"], s["effects"]), ("LS09", [WRITES, FAIL]))

    def test_update_after_schema_change_holds_the_lock(self):
        result = self.cs('''migrationBuilder.AddColumn<int>(name: "N", table: "T", nullable: true);
            migrationBuilder.Sql("UPDATE [T] SET [N] = 1;");''')
        update = steps(result)[1]
        self.assertEqual((update["rule"], update["effects"]), ("LS10", [RW]))
        self.assertTrue(any("LS11" in note for note in update["notes"]))

    def test_update_outside_the_transaction(self):
        result = self.cs('''migrationBuilder.AddColumn<int>(name: "N", table: "T", nullable: true);
            migrationBuilder.Sql("UPDATE [T] SET [N] = 1 WHERE [N] IS NULL", suppressTransaction: true);''')
        update = steps(result)[1]
        self.assertEqual(update["rule"], "LS10")
        self.assertFalse(any("LS11" in note for note in update["notes"]))

    def test_batched_update_is_safe(self):
        s = only(self.cs('''migrationBuilder.Sql(@"
            WHILE 1 = 1
            BEGIN
                UPDATE TOP (5000) [T] SET [N] = 1 WHERE [N] IS NULL;
                IF @@ROWCOUNT = 0 BREAK;
            END", suppressTransaction: true);'''))
        self.assertEqual(s["effects"], [SAFE])

    def test_unknown_call_is_reported_not_guessed(self):
        s = only(self.cs('migrationBuilder.SomethingNew(name: "X");'))
        self.assertEqual(s["effects"], [])
        self.assertIn("does not know", s["notes"][0])

    def test_snapshot_and_designer_files_are_ignored(self):
        body = 'migrationBuilder.RenameColumn(name: "A", table: "T", newName: "B");'
        result = run({"M/20270101000000_Test.cs": migration(body),
                      "M/20270101000000_Test.Designer.cs": migration(body),
                      "M/ShopModelSnapshot.cs": migration(body)})
        self.assertEqual(len(steps(result)), 1)


class SqlTests(unittest.TestCase):
    def sql(self, text, **kw):
        return run({"deploy.sql": textwrap.dedent(text)}, **kw)

    def test_operations_from_sql(self):
        result = self.sql("""\
            CREATE TABLE [T] ([Id] int NOT NULL, [Email] nvarchar(200) NOT NULL);
            GO
            INSERT INTO [__EFMigrationsHistory] ([MigrationId], [ProductVersion])
            VALUES (N'20270101_Create', N'8.0.11');
            GO
            CREATE INDEX [IX_T_Email] ON [T] ([Email]);
            GO
            CREATE INDEX [IX_T_Id] ON [T] ([Id]) WITH (ONLINE = ON);
            GO
            EXEC sp_rename N'[T].[Email]', N'Mail', N'COLUMN';
            GO
            ALTER TABLE [T] ALTER COLUMN [Mail] nvarchar(50) NOT NULL;
            GO
            ALTER TABLE [T] ADD [Note] nvarchar(max) NULL;
            GO
            ALTER TABLE [T] DROP COLUMN [Note];
            GO
            """, edition="enterprise")
        found = [(s["rule"], scan.worst(s["effects"])) for s in steps(result)]
        self.assertEqual(found, [(None, SAFE), ("LS01", WRITES), (None, SAFE), ("LS02", OLD),
                                 ("LS03", RW), ("LS12", SAFE), ("LS08", LOSS)])

    def test_transaction_holds_schema_lock_through_update(self):
        result = self.sql("""\
            BEGIN TRANSACTION;
            ALTER TABLE [T] ADD [N] int NULL;
            UPDATE [T] SET [N] = 1;
            COMMIT;
            """)
        update = steps(result)[1]
        self.assertEqual(update["rule"], "LS10")
        self.assertTrue(any("LS11" in note for note in update["notes"]))
        self.assertTrue(any("No WHERE" in note for note in update["notes"]))

    def test_semicolons_inside_strings(self):
        result = self.sql("""\
            DECLARE @v sysname;
            IF @v IS NOT NULL EXEC(N'ALTER TABLE [T] DROP CONSTRAINT [' + @v + '];');
            ALTER TABLE [T] ALTER COLUMN [A] nvarchar(20) NOT NULL;
            """)
        s = only(result)
        self.assertEqual((s["rule"], s["line"]), ("LS03", 3))
        self.assertIsNotNone(s["ask"])

    def test_constraint_with_nocheck(self):
        result = self.sql("ALTER TABLE [T] WITH NOCHECK ADD CONSTRAINT [CK] CHECK ([A] > 0);\n")
        self.assertEqual(only(result)["effects"], [SAFE])


class ScanBehaviourTests(unittest.TestCase):
    def test_sql_script_of_the_same_migrations_is_skipped(self):
        body = 'migrationBuilder.RenameColumn(name: "A", table: "T", newName: "B");'
        result = run({"Migrations/20270101000000_Test.cs": migration(body),
                      "sql/all.sql": "EXEC sp_rename N'[T].[A]', N'B', N'COLUMN';\nGO\n"
                                     "INSERT INTO [__EFMigrationsHistory] ([MigrationId]) "
                                     "VALUES (N'20270101000000_Test');\n"})
        self.assertEqual(len(steps(result)), 1)
        self.assertEqual(len(result["skipped"]), 1)

    def test_last_keeps_the_newest(self):
        files = {f"M/2027010{n}000000_M{n}.cs": migration(
            'migrationBuilder.DropColumn(name: "A", table: "T");', f"2027010{n}000000_M{n}")
            for n in (1, 2, 3)}
        result = run(files, last=1)
        self.assertEqual([m["id"] for m in result["migrations"]], ["20270103000000_M3"])

    def test_size_bands(self):
        ctx = scan.Context({"Small": 5_000, "Big": 250_000_000})
        self.assertTrue(ctx.time("size", "Small").startswith("seconds"))
        self.assertTrue(ctx.time("size", "[dbo].[Big]").startswith("can run for hours"))
        self.assertIn("not known", ctx.time("size", "Other"))

    def test_asks_for_missing_sizes_and_deploy(self):
        result = run({"M/20270101000000_Test.cs": migration(
            'migrationBuilder.RenameColumn(name: "A", table: "Orders", newName: "B");\n'
            'migrationBuilder.CreateIndex(name: "IX", table: "Orders", column: "B");')})
        text = " ".join(result["questions"])
        self.assertIn("Orders", text)
        self.assertIn("same time", text)


class CommandLineTests(unittest.TestCase):
    def cli(self, *args, cwd=None):
        return subprocess.run([sys.executable, str(ROOT / "lockstep.py"), *map(str, args)],
                              capture_output=True, text=True, encoding="utf-8", cwd=cwd)

    def project(self):
        return folder({
            "Migrations/20270101000000_Test.cs": migration(
                'migrationBuilder.CreateIndex(name: "IX", table: "Orders", column: "A");'),
            "table-sizes.json": json.dumps({"tables": {"Orders": {"rows": 2_000_000}},
                                            "edition": "standard", "deploy": "rolling"}),
        })

    def test_text_report(self):
        result = self.cli("scan", ".", cwd=self.project())
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("1 migration, 1 step, 1 risky", result.stdout)
        self.assertIn("2,000,000 rows", result.stdout)
        self.assertIn("edition: standard", result.stdout)
        self.assertIn("Migrations/20270101000000_Test.cs", result.stdout)

    def test_json_and_fail_on(self):
        base = self.project()
        data = json.loads(self.cli("scan", base, "--json").stdout)
        self.assertEqual(data["risky_steps"], 1)
        self.assertEqual(self.cli("scan", base, "--fail-on", "risky").returncode, 2)

    def test_errors_and_help(self):
        self.assertEqual(self.cli("scan", "no-such-folder").returncode, 1)
        self.assertEqual(self.cli("nope").returncode, 1)
        self.assertIn("scan", self.cli("--help").stdout)


if __name__ == "__main__":
    unittest.main()
