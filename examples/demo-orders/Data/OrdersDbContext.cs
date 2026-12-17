using DemoOrders.Models;
using Microsoft.EntityFrameworkCore;

namespace DemoOrders.Data;

public class OrdersDbContext : DbContext
{
    public OrdersDbContext(DbContextOptions<OrdersDbContext> options) : base(options) { }

    public DbSet<Customer> Customers => Set<Customer>();
    public DbSet<Order> Orders => Set<Order>();

    protected override void OnModelCreating(ModelBuilder modelBuilder)
    {
        modelBuilder.Entity<Customer>(c =>
        {
            c.Property(x => x.Name).HasMaxLength(200).IsRequired();
            c.Property(x => x.Email).HasMaxLength(100).IsRequired();
        });

        modelBuilder.Entity<Order>(o =>
        {
            o.Property(x => x.Status).HasMaxLength(20).IsRequired();
            o.Property(x => x.Total).HasPrecision(18, 2);
            o.Property(x => x.Currency).HasMaxLength(3).IsRequired().HasDefaultValue("GBP");
            o.Property(x => x.ShippingAddress).HasMaxLength(400);
            o.HasIndex(x => x.Status);
            o.HasOne(x => x.Customer).WithMany(c => c.Orders).HasForeignKey(x => x.CustomerId);
        });
    }
}
