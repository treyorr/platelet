import platelet as pl

orders = pl.scan_parquet("orders/")
shops = pl.scan_csv("shops.csv")
table = orders.join(shops, on="shop")
by_price = table.sort("price")
by_price.write_parquet("out.parquet")
