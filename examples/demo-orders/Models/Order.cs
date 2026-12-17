namespace DemoOrders.Models;

public class Order
{
    public int Id { get; set; }
    public int CustomerId { get; set; }
    public Customer? Customer { get; set; }

    public string Status { get; set; } = "Placed";
    public decimal Total { get; set; }
    public long TotalPence { get; set; }
    public string Currency { get; set; } = "GBP";

    public string? ShippingAddress { get; set; }
    public string? Notes { get; set; }

    public DateTime PlacedAt { get; set; }
    public DateTime? ShippedAt { get; set; }
}
