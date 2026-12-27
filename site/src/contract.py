import platelet as pl

price = pl.col("price")
orders = pl.Contract(
    {"id": pl.Int64, "price": pl.Float64},
    errors={"price must be > 0": price > 0},
)
raw = pl.scan_csv("orders.csv")
good, bad, counts = raw.split(orders)
