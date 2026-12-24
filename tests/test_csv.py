"""CSV files that are larger than what one worker reads, damaged, or can't be compared case by case with Polars."""

import csv
import os
import random
import subprocess
import sys

import polars
import pyarrow as pa
import pytest

from compare import compare, normalise, to_table
from harness import import_platelet

pl = import_platelet()


def read(path, **options):
    return to_table(pl.read_csv(path, **options).collect())


def same_as_polars(path, **options):
    compare(normalise(polars.read_csv(path, **options).to_arrow()), read(path, **options))


@pytest.mark.parametrize("ends", ["\n", "\r\n"])
def test_quotes_across_the_cuts(tmp_path, ends):
    """10 MB in which a fifth of the bytes that look like a line's end aren't one, wherever the file is cut."""
    rng = random.Random(3)
    texts = ["plain", "", "a,b", 'say "hi"', "two\nlines", "\n\n", '"', ",\n,", "é日本👍" * 9, "x" * 300, '"\n"', " "]
    rows = [[i, rng.choice(texts), rng.choice(["", rng.random()]), rng.choice(texts)] for i in range(200_000)]
    path = tmp_path / "quotes.csv"
    with open(path, "w", newline="") as f:
        writer = csv.writer(f, lineterminator=ends)
        writer.writerow(["i", "s", "x", "t"])
        writer.writerows(rows)
    assert path.stat().st_size > 5 * 2**21
    got = read(path)
    assert got["i"].to_pylist() == [r[0] for r in rows]
    assert got["x"].to_pylist() == [None if r[2] == "" else r[2] for r in rows]
    # Python's writer puts no quotes around an empty text, so it comes back as null.
    for name, k in (("s", 1), ("t", 3)):
        assert got[name].to_pylist() == [r[k] or None for r in rows]


def test_rows_longer_than_a_unit(tmp_path):
    path = tmp_path / "long.csv"
    long = ("line, with a comma\n" * 160_000, "y" * 5_000_000, "z\n")
    path.write_text("a,b\n" + "".join(f'{i},"{t}"\n' for i, t in enumerate(long * 2)) + "9,end\n")
    got = read(path)
    assert got["a"].to_pylist() == [*range(6), 9]
    assert got["b"].to_pylist() == [*long * 2, "end"]


def test_rows_of_every_shape_in_a_large_file(tmp_path):
    """Short rows and blank lines take another path than whole ones."""
    rng = random.Random(5)
    lines = ["1,2.5,x", "7", "", "3,4", ",,", "123456789,1e3,yy", '5,,"q,q"', '"6","0.25",""']
    path = tmp_path / "ragged.csv"
    path.write_text("a,b,c\n" + "\n".join(rng.choice(lines) if i // 20_000 % 2 else lines[0] for i in range(700_000)))
    same_as_polars(path)


def test_types_come_from_all_over_the_file(tmp_path):
    path = tmp_path / "late.csv"
    path.write_text("a,b,c\n" + "1,1,true\n" * 100_000 + "2.5,x,\n" * 100_000)
    assert [str(t) for t in pl.read_csv(path).schema.values()] == ["Float64", "String", "Boolean"]


def test_an_error_names_the_row_wherever_it_is(tmp_path):
    path = tmp_path / "late.csv"
    good = '1,"two\nlines"\n' * 400_000
    path.write_text("a,b\n" + good + "oops,x\n" + good + "worse,x\n" + "1,x\n" * 100_000)
    for threads in ("1", "3", "10"):
        code = "import sys\nsys.path.insert(0, sys.argv[2])\nfrom harness import import_platelet\npl = import_platelet()\ntry: pl.read_csv(sys.argv[1]).collect()\nexcept pl.ParseError as e: print(e)"
        done = subprocess.run([sys.executable, "-c", code, str(path), os.path.dirname(__file__)], capture_output=True, text=True, env={**os.environ, "BLOOD_THREADS": threads})
        assert "row 400002" in done.stdout and "`oops`" in done.stdout, done


def test_a_file_that_changed_is_noticed(tmp_path):
    path = tmp_path / "changes.csv"
    path.write_text("a\n1\n")
    frame = pl.read_csv(path)
    path.write_text("a\nx\n")
    with pytest.raises(pl.ParseError, match="changed after it was scanned"):
        frame.collect()


@pytest.mark.parametrize("separator", ["", ";;", "é", '"', "\n", "\r"])
def test_separators_that_cannot_be(tmp_path, separator):
    (tmp_path / "x.csv").write_text("a\n1\n")
    with pytest.raises(ValueError, match="separator"):
        pl.read_csv(tmp_path / "x.csv", separator=separator)


PIECES = [",", "\n", '"', '""', "\r\n", "1", "-", "0", "1.5", "e5", "true", "x", "é", " ", "\r", ",,", '"a"', '"a,\n"', "nan", "9" * 19, b"\xff", b"\x00"]

FUZZ = """
import random, sys
sys.path.insert(0, sys.argv[1])
from harness import import_platelet
pl = import_platelet()
from compare import to_table
from test_csv import PIECES
rng = random.Random(int(sys.argv[2]))
path = sys.argv[3]
read = 0
for _ in range(int(sys.argv[4])):
    content = b"".join(p if isinstance(p, bytes) else p.encode() for p in rng.choices(PIECES, k=rng.randrange(1, 40)))
    header = rng.random() < 0.7
    if header:
        content = b"a,b,c\\n" + content
    with open(path, "wb") as f:
        f.write(content)
    try:
        got = to_table(pl.read_csv(path, has_header=header).collect())
    except (pl.ParseError, pl.DuplicateColumnError):
        continue
    read += 1
print(read)
"""


def test_any_bytes_give_a_frame_or_a_typed_error(tmp_path):
    runs = [subprocess.Popen([sys.executable, "-c", FUZZ, os.path.dirname(__file__), str(seed), str(tmp_path / f"{seed}.csv"), "1500"],
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) for seed in range(3)]
    for run in runs:
        out, err = run.communicate()
        assert run.returncode == 0, err
        assert int(out) > 100
