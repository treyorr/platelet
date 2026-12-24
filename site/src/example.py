import platelet as pl

trips = pl.DataFrame({
    "city": ["Oslo", "Lima", "Oslo", "Rome"],
    "km": [3.5, 12.0, 8.1, None],
})

print(
    trips.filter(pl.col("km") > 3)
    .group_by("city")
    .agg(
        pl.len().alias("trips"),
        pl.col("km").sum(),
    )
    .sort("km", descending=True)
    .collect()
)
