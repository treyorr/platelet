# Platelet on AWS Lambda

Platelet is small: about 2 MB to download, 4.5 MB installed, 2 to 3 ms to import, and no dependencies. These were
[measured on macOS arm64](benchmarks.md#size-and-import). It goes straight into a `.zip` deployment package. It needs no layer and no container image.

## Runtime and processor

Use the `python3.12` runtime or a newer one. They run on Amazon Linux 2023, and Platelet needs glibc 2.28 or later.

**Python 3.10 and 3.11 don't work.** Those runtimes run on Amazon Linux 2, which has glibc 2.26. The Platelet wheel doesn't install there.

Both architectures work:

- `arm64`: Graviton2 or later, which has the Armv8.2 dot product that Platelet needs.
- `x86_64`: needs x86-64-v3, which means AVX2.

## Build the package

Fetch the wheel for Lambda's platform, not for your own machine. This is for `arm64` on Python 3.13:

```sh
pip install \
  --platform manylinux_2_28_aarch64 \
  --implementation cp --python-version 3.13 \
  --only-binary=:all: \
  --target package \
  "platelet>=0.7.0"

cp lambda_function.py package/
cd package && zip -r ../function.zip .
```

For `x86_64`, use `--platform manylinux_2_28_x86_64`. Change `--python-version` to match the runtime.

Keep the `>=`: without it, pip can install the empty placeholder 0.0.1a0 where no newer wheel fits.

`boto3` is part of the Python runtime. AWS recommends that you ship your own copy, to control its version.

## An object in memory

Most events touch a few megabytes. Read the object and pass its bytes to `scan_parquet`. Platelet reads them in place, without a copy.

This handler runs when an object arrives in S3. It totals sales for each store and writes the result back.

```python
import tempfile
from urllib.parse import unquote_plus

import boto3
import platelet as pl

s3 = boto3.client("s3")


def handler(event, context):
    record = event["Records"][0]["s3"]
    bucket = record["bucket"]["name"]
    key = unquote_plus(record["object"]["key"])

    data = s3.get_object(Bucket=bucket, Key=key)["Body"].read()
    totals = (
        pl.scan_parquet(data)
        .group_by("store")
        .agg(pl.col("revenue").sum())
        .sort("revenue", descending=True)
        .collect()
    )

    with tempfile.TemporaryDirectory() as folder:
        path = f"{folder}/totals.parquet"
        totals.write_parquet(path)
        s3.upload_file(path, bucket, f"totals/{key}")

    return {"stores": totals.height}
```

`write_parquet` and `write_csv` write to paths only. So write under `/tmp`, which `tempfile` uses on Lambda, and then upload. `/tmp` stays between
calls that reuse an execution environment. `TemporaryDirectory` cleans it up.

Don't let the function write into a place that triggers it again. Limit the S3 trigger to a prefix that doesn't include `totals/`.

## Inputs larger than memory

Download the objects to `/tmp` and scan the paths. A scan of files is read in pieces, so the input doesn't have to fit in memory.

```python
def daily(event, context):
    bucket, prefix = event["bucket"], event["prefix"]
    pages = s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefix)
    keys = [item["Key"] for page in pages for item in page.get("Contents", [])]

    with tempfile.TemporaryDirectory() as folder:
        for number, key in enumerate(keys):
            s3.download_file(bucket, key, f"{folder}/{number:06}.parquet")

        totals = (
            pl.scan_parquet(f"{folder}/*.parquet")
            .group_by("store")
            .agg(pl.len().alias("sales"), pl.col("revenue").sum())
            .sort("store")
            .collect()
        )

    return totals.rows(named=True)
```

The files must have the same columns. If no object matches the prefix, the scan raises `FileNotFoundError`.

`/tmp` holds 512 MB by default, and can be set up to 10,240 MB. The files that you download need room there, and so does what a query
can't hold in memory: sorts, joins and group-bys with very many groups write that to `/tmp`. It may be several times the size of the Parquet files. `explain()` says what each step holds.

## Memory and CPU

Lambda gives a function CPU power in proportion to its memory. At 1,769 MB it has the equivalent of one vCPU. Platelet uses all the threads it is
given, so more memory can also make a query faster. Memory can be set from 128 MB to 10,240 MB. Bytes that you read from S3 count against it, along
with what the query needs. Measure with your own data.

When a function runs out of memory, Lambda stops it without a Python error. To get one, set a limit below the function's memory. For 2,048 MB, set the
environment variable `PLATELET_MEMORY_LIMIT` to `1600000000`. Queries then write to `/tmp` what doesn't fit. One that still needs more raises
`pl.MemoryLimitError`, and the next event finds a process that still works.

## Errors

A bad input raises a typed error, such as `pl.ParseError` for a damaged file. Let it propagate, and Lambda records the invocation as failed. See the
[list of errors](reference.md#errors).
