# pandas and scikit-learn

Platelet has no dependencies. pandas, PyArrow, NumPy and scikit-learn stay in the environment that needs them. Tables move through Apache Arrow, and `import platelet` imports none of those libraries. Only `to_numpy()` imports NumPy.

## Install

```sh
uv add platelet
uv add pandas pyarrow          # pandas 3
uv add scikit-learn numpy      # scikit-learn
```

`pip install` works the same way. pandas 3 needs PyArrow for Arrow import and export.

## pandas 3

A pandas 3 frame speaks Arrow, so `pl.from_arrow` takes it. Integer columns that already hold nulls often arrive as floats, because that is how pandas stored them.

```python
import pandas as pd
import platelet as pl

pdf = pd.DataFrame({"city": ["Oslo", "Lima", "Oslo"], "km": [3.5, 12.0, None]})
trips = pl.from_arrow(pdf)
trips.filter(pl.col("km").is_not_null()).to_dicts()
```

```
[{'city': 'Oslo', 'km': 3.5}, {'city': 'Lima', 'km': 12.0}]
```

The other way, pandas 3 reads a Platelet frame with `pd.DataFrame.from_arrow`. The default conversion turns integer nulls into NaN. `types_mapper=pd.ArrowDtype` keeps Apache Arrow types, including null as `<NA>` and NaN as NaN.

```python
import pyarrow as pa

held = pl.DataFrame({"n": [1, None, 3], "x": [1.5, float("nan"), None]})
plain = pd.DataFrame.from_arrow(held)
arrow = pa.table(held).to_pandas(types_mapper=pd.ArrowDtype)
print(plain.dtypes.to_dict())
print(plain["n"].tolist())
print(arrow.dtypes.astype(str).to_dict())
print(arrow["n"].tolist(), arrow["x"].tolist())
```

```
{'n': dtype('float64'), 'x': dtype('float64')}
[1.0, nan, 3.0]
{'n': 'int64[pyarrow]', 'x': 'double[pyarrow]'}
[1, <NA>, 3] [1.5, nan, <NA>]
```

`pyarrow.table(frame).to_pandas()` is the same default conversion. There is no `to_pandas` or `from_pandas` on Platelet.

A Platelet `String` column is Arrow `string_view`. pandas 3.1 can keep that type with `ArrowDtype`, but printing the frame may fail. Cast the column to `string` first if you need to look at it:

```python
table = pa.table(pl.DataFrame({"s": ["x", None]}))
print(table.schema)
print(table.set_column(0, "s", table["s"].cast(pa.string())).to_pandas(types_mapper=pd.ArrowDtype).dtypes.astype(str).to_dict())
```

```
s: string_view
{'s': 'string[pyarrow]'}
```

## scikit-learn

scikit-learn wants a numeric matrix. Select the numeric columns, then `to_numpy()`. Nulls in numbers become NaN. Inside the frame, null and NaN stay distinct; `to_dicts()` keeps that.

```python
import numpy as np

X = pl.DataFrame({"n": [1, None, 3], "x": [1.5, 2.0, float("nan")]}).select("n", "x").to_numpy()
print(X)
print(np.isnan(X).tolist())
```

```
[[1.  1.5]
 [nan 2. ]
 [3.  nan]]
[[False, False], [True, False], [False, True]]
```

Fit after you have handled those NaNs, for example with `sklearn.impute.SimpleImputer`. That step is scikit-learn's, not Platelet's.

<!-- not run: needs scikit-learn -->
```python
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LinearRegression
from sklearn.pipeline import make_pipeline

y = np.array([0.0, 1.0, 2.0])
model = make_pipeline(SimpleImputer(), LinearRegression()).fit(X, y)
print(model.predict(X).round(3))
```
