import platelet as pl

trips = pl.scan_csv("trips.csv")
far = trips.filter(pl.col("km") > 3)
km = pl.col("km").sum()
far.group_by("city").agg(km).collect()
