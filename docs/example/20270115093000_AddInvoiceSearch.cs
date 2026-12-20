using Microsoft.EntityFrameworkCore.Migrations;

#nullable disable

namespace Billing.Migrations
{
    // A made-up migration for the README example. It is not part of the demo app.
    [Migration("20270115093000_AddInvoiceSearch")]
    public partial class AddInvoiceSearch : Migration
    {
        protected override void Up(MigrationBuilder migrationBuilder)
        {
            migrationBuilder.AddColumn<string>(
                name: "SearchText",
                table: "Invoices",
                type: "nvarchar(400)",
                maxLength: 400,
                nullable: true);

            migrationBuilder.RenameColumn(
                name: "Ref",
                table: "Invoices",
                newName: "CustomerRef");

            migrationBuilder.CreateIndex(
                name: "IX_Invoices_CustomerRef",
                table: "Invoices",
                column: "CustomerRef");

            migrationBuilder.AlterColumn<string>(
                name: "Notes",
                table: "Invoices",
                type: "nvarchar(500)",
                maxLength: 500,
                nullable: true,
                oldClrType: typeof(string),
                oldType: "nvarchar(max)",
                oldNullable: true);

            migrationBuilder.AddColumn<string>(
                name: "Region",
                table: "Invoices",
                type: "nvarchar(10)",
                maxLength: 10,
                nullable: false,
                defaultValue: "UK");

            migrationBuilder.DropColumn(
                name: "LegacyCode",
                table: "Invoices");

            migrationBuilder.Sql("UPDATE [Invoices] SET [SearchText] = [CustomerRef] + ' ' + [Title];");
        }

        protected override void Down(MigrationBuilder migrationBuilder)
        {
        }
    }
}
