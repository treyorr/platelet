"""Contracts on CSV files, whose values are text: one that isn't of the declared type rejects its row, and the rejected rows keep it as it was."""

import csv
import datetime as dt
import io
import json
import os
import random
import subprocess
import sys

import polars
import pytest

from compare import compare, normalise, to_table
from harness import import_platelet

pl = import_platelet()
SRC = os.path.dirname(os.path.dirname(pl.__file__))
UTC = dt.timezone.utc

# For each type: texts that are values of it with what they are, and texts that aren't. None and "" are null.
TYPES = {
    pl.Int8: ([("-128", -128), ("127", 127), ("+5", 5), (" 7", 7), ('"3"', 3), ("-0", 0)], ["128", "-129", "007", "1.0", "1e2", "5 ", "x", "N/A"]),
    pl.Int16: ([("-32768", -32768), ("32767", 32767)], ["32768", "-32769"]),
    pl.Int32: ([("-2147483648", -(2**31)), ("2147483647", 2**31 - 1)], ["2147483648"]),
    pl.Int64: ([(str(-(2**63)), -(2**63)), (str(2**63 - 1), 2**63 - 1), ("12345678901", 12345678901)], [str(2**63), "1_000", "0x10", "+-1", "--1"]),
    pl.UInt8: ([("0", 0), ("255", 255), ("+1", 1)], ["256", "-1", "-0"]),
    pl.UInt16: ([("65535", 65535)], ["65536"]),
    pl.UInt32: ([("4294967295", 2**32 - 1)], ["4294967296"]),
    pl.UInt64: ([(str(2**64 - 1), 2**64 - 1)], [str(2**64), "-1"]),
    pl.Float32: ([("1.5", 1.5), ("-inf", float("-inf")), ("16777217", 16777216.0), ("1e39", float("inf"))], ['"1,5"', "one", "007"]),
    pl.Float64: ([("9", 9.0), (".5", 0.5), ("1.", 1.0), ("+1.5", 1.5), (" 2.5", 2.5), ("inf", float("inf")), ("007.5", 7.5), ('"4"', 4.0)],
                 ["N/A", "1.5 ", "1.2.3", "007", "$4", "e5"]),
    pl.Boolean: ([("true", True), ("FALSE", False), ('"True"', True)], ["1", "0", "yes", " true"]),
    pl.Date: ([("2024-02-29", dt.date(2024, 2, 29)), ("0001-01-01", dt.date(1, 1, 1))], ["2023-02-29", "2024-1-2", "02.01.2024", "2024-01-02 00:00", "today"]),
    pl.Datetime: ([("2024-01-02 03:04:05.5", dt.datetime(2024, 1, 2, 3, 4, 5, 500000)), ("2024-01-02T03:04", dt.datetime(2024, 1, 2, 3, 4)),
                   ("2024-01-02", dt.datetime(2024, 1, 2))], ["2024-01-02 25:00:00", "2024-01-02 03:04:05Z", "03:04:05", "2024-01-02T"]),
    pl.Datetime("us", "UTC"): ([("2024-01-02T03:04:05Z", dt.datetime(2024, 1, 2, 3, 4, 5, tzinfo=UTC)),
                                ("2024-01-02 03:04:05+02:00", dt.datetime(2024, 1, 2, 1, 4, 5, tzinfo=UTC))], ["2024-01-02 03:04:05", "2024-01-02"]),
}


def shown(text):
    """A field without its quotes, as a text column has it."""
    return text[1:-1] if text.startswith('"') else text


@pytest.mark.parametrize("ty", TYPES, ids=repr)
def test_each_type(tmp_path, ty):
    good, bad = TYPES[ty]
    empty = ["", '""']
    fields = [t for t, _ in good] + bad + empty
    data = ("n,x\n" + "".join(f"{i},{t}\n" for i, t in enumerate(fields))).encode()
    contract = pl.Contract({"n": pl.Int64, "x": ty.nullable()})
    f = pl.scan_csv(data)
    values = [v for _, v in good] + [None] * (len(bad) + len(empty))
    checked = f.check(contract).collect()
    assert checked.schema == {"n": pl.Int64, "x": ty, "_errors": pl.String, "_warnings": pl.String}
    assert [r[1] for r in checked.rows()] == values
    reason = f"x must be {ty!r}"
    assert [r[2] for r in checked.rows()] == [None] * len(good) + [reason] * len(bad) + [None] * len(empty)

    def agrees(split):
        a, b, counts = split
        a, b = a.collect(), b.collect()
        assert a.schema == {"n": pl.Int64, "x": ty} and b.schema == {"n": pl.String, "x": pl.String, "_errors": pl.String, "_warnings": pl.String}
        assert a.rows() == [(i, v) for i, v in enumerate(values) if not len(good) <= i < len(good) + len(bad)]
        assert b.rows() == [(str(len(good) + i), shown(t), reason, None) for i, t in enumerate(bad)]
        assert counts == {"rows": len(fields), "good": len(fields) - len(bad), "rejected": len(bad), "errors": {
            "n must be Int64": 0, reason: len(bad), "n must not be null": 0}, "warnings": {}}

    agrees(f.split(contract))
    for end in ("csv", "parquet"):
        agrees(f.split(contract, good=tmp_path / f"good.{end}", rejected=tmp_path / f"rejected.{end}"))


def test_a_null_is_told_by_the_text():
    data = b'a,b\n1,NA\n2,""\n3,\n4,x\n5,-\n'
    c = pl.Contract({"a": pl.Int64, "b": pl.Float64}, errors={"b must be positive": pl.col("b") > 0})
    good, rejected, counts = pl.scan_csv(data, null_values=["NA", "-"]).split(c)
    assert rejected.rows() == [("1", None, "b must not be null", None), ("2", None, "b must not be null", None),
                               ("3", None, "b must not be null", None), ("4", "x", "b must be Float64", None), ("5", None, "b must not be null", None)]
    assert counts["errors"] == {"a must be Int64": 0, "b must be Float64": 1, "a must not be null": 0, "b must not be null": 4, "b must be positive": 0}


def test_other_rules_see_a_null():
    c = pl.Contract({"a": pl.Float64.nullable(), "b": pl.Float64}, errors={"a below b": pl.col("a") < pl.col("b")},
                    warnings={"a is there": pl.col("a").is_not_null()})
    good, rejected, counts = pl.scan_csv(b"a,b\nx,1\n2,1\n,1\n").split(c)
    assert rejected.rows() == [("x", "1", "a must be Float64", "a is there"), ("2", "1", "a below b", None)]
    assert good.rows() == [(None, 1.0)] and counts["warnings"] == {"a is there": 2}


def test_text_is_read_as_text_and_other_columns_as_they_are():
    data = b"zip,price,other\n007,5,1\n1e5,6,2\n"
    good, rejected, _ = pl.scan_csv(data).split(pl.Contract({"zip": pl.String, "price": pl.Float64}))
    assert good.schema == {"zip": pl.String, "price": pl.Float64, "other": pl.String} and good.rows() == [("007", 5.0, "1"), ("1e5", 6.0, "2")]
    assert rejected.schema == {"zip": pl.String, "price": pl.String, "other": pl.String, "_errors": pl.String, "_warnings": pl.String}
    # The contract is the truth, whatever scan_csv was told.
    given = pl.scan_csv(data, schema_overrides={"price": pl.String, "other": pl.Float64})
    assert given.split(pl.Contract({"price": pl.Int64})).good.schema == {"zip": pl.String, "price": pl.Int64, "other": pl.String}


def test_columns_of_the_contract_must_be_there():
    with pytest.raises(pl.ColumnNotFoundError, match='column "b"'):
        pl.scan_csv(b"a\n1\n").split(pl.Contract({"a": pl.Int64, "b": pl.Int64}))
    with pytest.raises(pl.UnsupportedError, match="Duration"):
        pl.scan_csv(b"a\n1\n").check(pl.Contract({"a": pl.Duration}))
    with pytest.raises(pl.DuplicateColumnError):
        pl.scan_csv(b"a,_errors\n1,2\n").split(pl.Contract({"a": pl.Int64}))


def test_names_that_a_type_rule_has():
    """A column may be called what a text copy would be, and a user's own rule what a null rule would be: it stays theirs, and sees the null."""
    with pytest.raises(ValueError, match="two rules"):
        pl.Contract({"a": pl.Int64}, errors={"a must be Int64": pl.col("a") > 0})
    c = pl.Contract({"a": pl.Int64.nullable(), "__t0": pl.String}, errors={"a must not be null": pl.col("a").is_not_null()})
    _, rejected, counts = pl.scan_csv(b"a,__t0,__t1\n,x,y\nq,x,y\n").split(c)
    assert rejected.rows() == [(None, "x", "y", "a must not be null", None), ("q", "x", "y", "a must be Int64; a must not be null", None)]


def test_a_frame_that_is_more_than_a_scan_has_the_types_it_has(tmp_path):
    c = pl.Contract({"a": pl.Float64})
    f = pl.scan_csv(b"a\n1\n2\n")
    for more in (f.filter(pl.col("a") > 1), f.head(), f.select("a")):
        with pytest.raises(pl.TypeMismatchError, match="right on scan_csv, then transform the good rows"):
            more.check(c)
    assert f.lazy().split(c).counts["good"] == 2
    assert pl.scan_csv(b"a\n1\nx\n", schema_overrides={"a": pl.String}).filter(pl.col("a") == "1").check(pl.Contract({"a": pl.String})).rows() == [("1", None, None)]
    # A frame from somewhere else has its types, and no rule about them.
    pl.DataFrame({"a": [1.0]}).write_parquet(tmp_path / "a.parquet")
    assert pl.scan_parquet(tmp_path / "a.parquet").split(c).counts["errors"] == {"a must not be null": 0}
    with pytest.raises(pl.TypeMismatchError) as told:
        pl.DataFrame({"a": [1]}).check(c)
    assert "scan_csv" not in str(told.value)


def test_a_check_goes_on_like_any_frame():
    c = pl.Contract({"a": pl.Int64, "b": pl.String})
    marked = pl.scan_csv(b"a,b\n1,x\ny,z\n3,w\n").check(c)
    assert marked.filter(pl.col("_errors").is_null()).select("a").rows() == [(1,), (3,)]
    assert marked.group_by("_errors").len().rows() == [(None, 2), ("a must be Int64", 1)]
    assert marked.filter(pl.col("a") > 1).rows() == [(3, "w", None, None)]
    assert marked.select(pl.col("a").sum()).rows() == [(4,)]
    assert marked.select("a", "b").rows() == [(1, "x"), (None, "z"), (3, "w")]
    assert marked.check(pl.Contract({"a": pl.Int64.nullable()}, reasons=("why", "beware"))).rows()[1] == (None, "z", "a must be Int64", None, None, None)


def lines(rows, seed, bad):
    """CSV lines of numbers, text and days, and which of them have a value that isn't of its type."""
    rng = random.Random(seed)
    made, broken = [], []
    for i in range(rows):
        row = [str(i), f"{rng.random() * 100:.2f}", str(rng.randrange(-100, 100)), rng.choice(["Oslo", "Rome", "00", ""]) or "x",
               str(dt.date(2024, 1, 1) + dt.timedelta(rng.randrange(400))), rng.choice(["true", "false"])]
        wrong = bad(i, rng)
        if wrong:
            column = rng.choice([1, 2, 4, 5])
            row[column] = rng.choice(["N/A", "12,5", "?", "-"]) if column != 2 else rng.choice(["1.5", "many"])
            row[column] = f'"{row[column]}"' if "," in row[column] else row[column]
        made.append(",".join(row) + "\n")
        broken.append(wrong)
    return made, broken


NAMES = "id,price,units,city,day,paid\n"
ORDERS = {"id": pl.Int64, "price": pl.Float64, "units": pl.Int32, "city": pl.String, "day": pl.Date, "paid": pl.Boolean}
THEIRS = {"id": polars.Int64, "price": polars.Float64, "units": polars.Int32, "city": polars.String, "day": polars.Date, "paid": polars.Boolean}


@pytest.mark.parametrize("rows, bad", [(50, "first"), (5000, "some"), (100_000, "beyond the sample"), (30_000, "every"), (30_000, "none")])
def test_the_good_rows_are_those_that_polars_reads(tmp_path, rows, bad):
    which = {"first": lambda i, r: i < 10, "some": lambda i, r: r.random() < 0.01, "beyond the sample": lambda i, r: i > 60_000 and r.random() < 0.01,
             "every": lambda i, r: True, "none": lambda i, r: False}[bad]
    made, broken = lines(rows, rows, which)
    (tmp_path / "orders.csv").write_text(NAMES + "".join(made))
    clean = NAMES + "".join(x for x, b in zip(made, broken) if not b)
    want = normalise(polars.read_csv(io.BytesIO(clean.encode()), schema_overrides=THEIRS).to_arrow())
    c = pl.Contract(ORDERS)
    for source in (tmp_path / "orders.csv", (NAMES + "".join(made)).encode()):
        good, rejected, counts = pl.scan_csv(source).split(c)
        compare(want, to_table(good))
        wrong = [x.rstrip("\n") for x, b in zip(made, broken) if b]
        assert counts["rows"] == rows and counts["rejected"] == len(wrong) == len(rejected.rows()) and counts["good"] == rows - len(wrong)
        assert sum(counts["errors"].values()) == len(wrong)
        text = [list(row[:6]) for row in rejected.rows()]
        assert text == [next(csv.reader([x])) for x in wrong]
    done = pl.scan_csv(tmp_path / "orders.csv").split(c, good=tmp_path / "g.csv", rejected=tmp_path / "r.csv")
    assert done.counts == counts
    compare(want, to_table(done.good.collect()))
    assert done.rejected.collect().rows() == rejected.rows() and done.rejected.schema == rejected.schema and done.good.schema == good.schema


def test_several_files(tmp_path):
    (tmp_path / "1.csv").write_text("a,b\n1,x\nN/A,y\n")
    (tmp_path / "2.csv").write_text("b,a\nz,3\nw,4.5\n")
    good, rejected, counts = pl.scan_csv(tmp_path / "*.csv").split(pl.Contract({"a": pl.Int64, "b": pl.String}))
    assert good.rows() == [(1, "x"), (3, "z")] and [r[:2] for r in rejected.rows()] == [("N/A", "y"), ("4.5", "w")] and counts["rows"] == 4
    assert pl.scan_csv([tmp_path / "2.csv", tmp_path / "1.csv"]).split(pl.Contract({"a": pl.Int64})).good.rows() == [("z", 3), ("x", 1)]


SCRIPT = """
import sys, json, hashlib
sys.path.insert(0, {src!r}); sys.path.insert(0, {tests!r})
import platelet as pl
from test_csv_contracts import ORDERS
path, out = sys.argv[1:]
c = pl.Contract(ORDERS)
good, rejected, counts = pl.scan_csv(path).split(c)
told = pl.scan_csv(path).split(c, good=out + "g.csv", rejected=out + "r.csv").counts
print(json.dumps([counts, told, hashlib.sha256(repr((good.rows(), rejected.rows(), pl.scan_csv(path).check(c).rows())).encode()).hexdigest(),
                  [hashlib.sha256(open(out + x + ".csv", "rb").read()).hexdigest() for x in "gr"]]))
"""


def test_the_same_for_any_number_of_threads(tmp_path):
    made, _ = lines(200_000, 1, lambda i, r: r.random() < 0.01)
    (tmp_path / "in.csv").write_text(NAMES + "".join(made))
    assert (tmp_path / "in.csv").stat().st_size > 3 * 2**21
    script = SCRIPT.format(src=SRC, tests=os.path.dirname(__file__))
    seen = set()
    for threads in ("1", "10"):
        done = subprocess.run([sys.executable, "-c", script, str(tmp_path / "in.csv"), str(tmp_path / "out")], capture_output=True, text=True,
                              env={**os.environ, "BLOOD_THREADS": threads})
        assert done.returncode == 0, done.stderr
        seen.add(done.stdout)
    assert len(seen) == 1
    assert json.loads(seen.pop())[0]["rows"] == 200_000


def _sample_windows(size, start):
    """The CSV sampler reads 64 KiB from the start, then eight 16 KiB places."""
    windows = [(0, min(65536, size))]
    for i in range(1, 9):
        at = size - 16384 if i == 8 else start + (size - start) // 8 * i
        windows.append((at, min(at + 16384, size)))
    return windows


def _csv_with_unsampled_dirty_extra():
    """Integers in every sample window, and N/A only in a gap the sampler does not read."""
    header = b"id,price,qty\n"
    rows = [f"{i},1.0,{i}\n".encode() for i in range(1, 20_001)]
    data = header + b"".join(rows)
    windows = _sample_windows(len(data), len(header))
    dirty = None
    at = len(header)
    for i, row in enumerate(rows):
        end = at + len(row)
        if all(end <= lo or at >= hi for lo, hi in windows):
            dirty = i
            break
        at = end
    assert dirty is not None, "the fixture never left a sample window"
    rows[dirty] = f"{dirty + 1},1.0,N/A\n".encode()
    return header + b"".join(rows), dirty + 1


def test_an_undeclared_column_does_not_stop_the_job():
    """A later value that the sample didn't show is text, not a ParseError, unless the column is declared."""
    data, dirty = _csv_with_unsampled_dirty_extra()
    c = pl.Contract({"id": pl.Int64, "price": pl.Float64})
    good, rejected, counts = pl.scan_csv(data).split(c)
    assert counts["rejected"] == 0 and counts["good"] == 20_000
    assert good.schema == {"id": pl.Int64, "price": pl.Float64, "qty": pl.String}
    assert good.rows()[dirty - 1] == (dirty, 1.0, "N/A")
    assert rejected.rows() == []
    checked = pl.scan_csv(data).check(c).collect()
    assert checked.schema["qty"] == pl.String and checked.rows()[dirty - 1][2] == "N/A"
    declared = pl.Contract({"id": pl.Int64, "price": pl.Float64, "qty": pl.Int64.nullable()})
    _, bad, told = pl.scan_csv(data).split(declared)
    assert told["rejected"] == 1 and bad.rows() == [(str(dirty), "1.0", "N/A", "qty must be Int64", None)]


def test_messy_csv_under_a_contract():
    bom = b"\xef\xbb\xbfid,price\n1,9.5\n2,N/A\n"
    good, rejected, counts = pl.scan_csv(bom).split(pl.Contract({"id": pl.Int64, "price": pl.Float64}))
    assert good.rows() == [(1, 9.5)] and rejected.rows() == [("2", "N/A", "price must be Float64", None)] and counts["rejected"] == 1

    quoted = b'id,price,note\n1,9.5,"a,b"\n2,"12,5",\n3,,"c,d"\n'
    c = pl.Contract({"id": pl.Int64, "price": pl.Float64, "note": pl.String.nullable()})
    good, rejected, _ = pl.scan_csv(quoted).split(c)
    assert good.rows() == [(1, 9.5, "a,b")]
    assert rejected.rows() == [("2", "12,5", None, "price must be Float64", None), ("3", None, "c,d", "price must not be null", None)]

    good, rejected, _ = pl.scan_csv(b"id,price\n 1, 2.5\n2,1.5 \n3, \n").split(pl.Contract({"id": pl.Int64, "price": pl.Float64}))
    assert good.rows() == [(1, 2.5)]
    assert rejected.rows() == [("2", "1.5 ", "price must be Float64", None), ("3", " ", "price must be Float64", None)]

    good, rejected, _ = pl.scan_csv(b"a,b\n1,2\n3\n").split(pl.Contract({"a": pl.Int64, "b": pl.Int64}))
    assert good.rows() == [(1, 2)] and rejected.rows() == [("3", None, "b must not be null", None)]

    good, rejected, _ = pl.scan_csv(b"1;9.5\n2;N/A\n", separator=";", has_header=False).split(
        pl.Contract({"column_0": pl.Int64, "column_1": pl.Float64}))
    assert good.rows() == [(1, 9.5)] and rejected.rows() == [("2", "N/A", "column_1 must be Float64", None)]

    with pytest.raises(pl.ParseError, match="UTF-8|not UTF-8|utf"):
        pl.scan_csv(b"id,price\n1,9.5\n2,\xff\n").split(pl.Contract({"id": pl.Int64, "price": pl.Float64}))
    with pytest.raises(pl.ParseError, match="UTF-8|not UTF-8|utf"):
        pl.scan_csv(b"id,price\n1,9.5\n2,\xff\n").check(pl.Contract({"id": pl.Int64, "price": pl.Float64})).collect()
    with pytest.raises(pl.ParseError, match="UTF-8|not UTF-8|utf"):
        pl.scan_csv(b"id,price\n1,9.5\n2,\xff\n").check(pl.Contract({"id": pl.Int64, "price": pl.Float64.nullable()})).collect()
    with pytest.raises(pl.ParseError):
        pl.scan_csv(b"id,price\n1,9.5\n2,1.0,extra\n").split(pl.Contract({"id": pl.Int64, "price": pl.Float64}))


def test_quarantine_files_keep_the_original_text(tmp_path):
    c = pl.Contract({"id": pl.Int64, "price": pl.Float64})
    data = b'id,price,note\n1,9.5,ok\n2,N/A,"a,b"\n3,,\n'
    done = pl.scan_csv(data).split(c, good=tmp_path / "good.csv", rejected=tmp_path / "rejected.csv")
    assert done.counts["rejected"] == 2
    assert (tmp_path / "rejected.csv").read_text() == (
        "id,price,note,_errors,_warnings\n2,N/A,\"a,b\",price must be Float64,\n3,,,price must not be null,\n")
    assert done.rejected.schema == {"id": pl.String, "price": pl.String, "note": pl.String, "_errors": pl.String, "_warnings": pl.String}
    assert done.good.rows() == [(1, 9.5, "ok")]
    # A later reader of the CSV guesses types again; the frames that split returns already have them.
    guessed = pl.scan_csv(tmp_path / "rejected.csv")
    assert guessed.schema["price"] == pl.String

    empty = pl.scan_csv(b"id,price\n1,9.5\n").split(c, good=tmp_path / "all.csv", rejected=tmp_path / "none.csv")
    assert empty.counts["rejected"] == 0 and (tmp_path / "none.csv").read_text() == "id,price,_errors,_warnings\n"
    parquet = pl.scan_csv(data).split(c, good=tmp_path / "good.parquet", rejected=tmp_path / "rejected.parquet")
    assert parquet.rejected.schema["price"] == pl.String and parquet.rejected.rows()[0][:2] == ("2", "N/A")


def test_more_steps_than_a_scan_are_judged_by_the_types_they_have(tmp_path):
    c = pl.Contract({"a": pl.Float64})
    f = pl.scan_csv(b"a\n1\n2\n")
    for more in (f.with_columns(b=pl.lit(1)), f.drop("a"), f.rename({"a": "b"}), f.sort("a"), f.collect()):
        with pytest.raises((pl.TypeMismatchError, pl.ColumnNotFoundError)):
            more.check(c)
    with pytest.raises(pl.ParseError, match="N/A"):
        pl.scan_csv(b"a\n1.5\nN/A\n", schema_overrides={"a": pl.Float64}).filter(pl.col("a") > 0).split(c)
    assert not os.listdir(tmp_path)


@pytest.mark.parametrize("suffix", ["parquet", "csv", None])
def test_a_contract_on_a_file_of_another_dialect(tmp_path, suffix):
    """The options hold when the file is read again for the contract, and a rejected row keeps its text as it was."""
    path = tmp_path / "eu.csv"
    path.write_bytes("Bericht\n\nid;preis;maß\n1;1,5;5\" Rohr\n2;1.234,5;x;rest\n3;;y\nx;2,0;z\n".encode("cp1252"))
    frame = pl.scan_csv(path, separator=";", skip_rows=2, decimal_comma=True, quote_char=None, truncate_ragged_lines=True, encoding="cp1252")
    contract = pl.Contract({"id": pl.Int64, "preis": pl.Float64.nullable()})
    checked = frame.check(contract).collect()
    assert checked.select("_errors").to_dict()["_errors"] == [None, "preis must be Float64", None, "id must be Int64"]
    names = () if suffix is None else (tmp_path / f"good.{suffix}", tmp_path / f"bad.{suffix}")
    split = frame.split(contract, **dict(zip(("good", "rejected"), names)))
    assert split.good.collect().rows() == [(1, 1.5, '5" Rohr'), (3, None, "y")]
    assert [r[:3] for r in split.rejected.collect().rows()] == [("2", "1.234,5", "x"), ("x", "2,0", "z")]
