using DemoOrders.Data;
using Microsoft.EntityFrameworkCore.Infrastructure;
using Microsoft.EntityFrameworkCore.Migrations;

#nullable disable

namespace DemoOrders.Migrations
{
    [DbContext(typeof(OrdersDbContext))]
    [Migration("20260402083000_AddCurrencyAndTotalPence")]
    public partial class AddCurrencyAndTotalPence : Migration
    {
        protected override void Up(MigrationBuilder migrationBuilder)
        {
            migrationBuilder.AddColumn<string>(
                name: "Currency",
                table: "Orders",
                type: "nvarchar(3)",
                maxLength: 3,
                nullable: false,
                defaultValue: "GBP");

            migrationBuilder.AddColumn<long>(
                name: "TotalPence",
                table: "Orders",
                type: "bigint",
                nullable: false,
                defaultValue: 0L);

            migrationBuilder.Sql("UPDATE [Orders] SET [TotalPence] = CAST([Total] * 100 AS bigint);");
        }

        protected override void Down(MigrationBuilder migrationBuilder)
        {
            migrationBuilder.DropColumn(name: "TotalPence", table: "Orders");
            migrationBuilder.DropColumn(name: "Currency", table: "Orders");
        }
    }
}
