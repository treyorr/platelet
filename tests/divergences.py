"""Every deliberate difference from Polars 2.2.0, once. A difference that isn't here is a bug.

Cases refer to entries by key, and state the exact platelet result they expect. The suite fails on an
entry no case uses, on a case that names no entry, and on an entry whose difference no longer exists.
AMBIGUITIES, below, lists the places where Polars differs from itself.
"""

from typing import NamedTuple


class Divergence(NamedTuple):
    polars: str
    platelet: str
    why: str


DIVERGENCES = {
    "counts-are-int64": Divergence(
        "len, count, n_unique, len_chars and integer ranks are UInt32, so pl.len() - 1 on an empty frame is 4294967295",
        "they are Int64",
        "subtracting from a count is common, and must not wrap",
    ),
    "integers-are-int64": Divergence(
        "a Python integer on its own, as in lit(1) or then(1).otherwise(0), is Int32",
        "it is Int64",
        "that is its type in DataFrame({...}) too",
    ),
    "bool-sum-is-int64": Divergence(
        "the sum of a Boolean is UInt32",
        "it is Int64",
        "it is a count",
    ),
    "sums-are-64-bit": Divergence(
        "Int32 and UInt32 sums keep their width; UInt8 and UInt16 sums become Int64",
        "sums, cumulative ones too, are Int64 for signed types and UInt64 for unsigned types",
        "a 32-bit total overflows on ordinary data",
    ),
    "overflow-raises": Divergence(
        "integer + - * //, negation, abs and sums wrap",
        "they raise OverflowError at collect",
        "no silent wrong numbers",
    ),
    "comparing-with-None-raises": Divergence(
        "a comparison with None is null, so a filter silently drops every row",
        "TypeMismatchError, with a hint to use is_null()",
        "whoever writes == None means is_null()",
    ),
    "integer-means-are-exact": Divergence(
        "the mean of integers adds them up as Float64, so [2**62, 1, -2**62] has mean 0.0",
        "it divides the exact total, which gives 0.333...",
        "no silent wrong numbers",
    ),
    "temporal-averages-are-exact": Divergence(
        "mean and median of Date, Datetime and Duration go through Float64 and are truncated towards 1970",
        "they are exact, and rounded down to a microsecond",
        "these are integers, and rounding shouldn't change direction in 1970",
    ),
    "nan-is-largest": Divergence(
        "max and cum_max skip NaN, although NaN sorts and compares above infinity, and rolling_min returns it",
        "max, cum_max and rolling_max return NaN when there is one, and minimums only if there is nothing else",
        "one rule everywhere: max agrees with the last row of a sort",
    ),
    "quantile-is-linear": Divergence(
        "quantile() takes the nearest value by default",
        "it interpolates linearly, as median does",
        "median() and quantile(0.5) must agree",
    ),
    "strings-are-values": Divergence(
        'then("big") and otherwise("big") look for a column called big',
        "a bare string is a column only where columns are selected; elsewhere it is a value",
        "the most common Polars question on Stack Overflow",
    ),
    "missing-column-suggests-lit": Divergence(
        'with_columns(x="big") and select("big") say that there is no column called big',
        'the message also suggests pl.lit("big")',
        "a bare string there is a column, as in Polars, but often meant as a value",
    ),
    "no-lists": Divergence(
        "a bare column in agg gives a List",
        "TypeMismatchError",
        "platelet has no list type",
    ),
    "times-are-microseconds": Divergence(
        "timestamps in milliseconds or nanoseconds keep their unit",
        "they become microseconds, and raise CastError if that would lose something",
        "there is one Datetime type",
    ),
    "date-inference": Divergence(
        "without a format, to_date takes the one that fits the first value, and reads 24-02-29 as 24 February 2029",
        "every value may begin with the year or the day, and the year has four digits",
        "a guess that depends on the first row, or reads one date as another, is a silent wrong number",
    ),
    "to_datetime-leap-seconds": Divergence(
        'to_datetime reads "03:04:60" as 03:05:00',
        "CastError",
        "a time that isn't the one written is a silent wrong number",
    ),
    "csv-big-integers": Divergence(
        "CSV integers beyond Int64 are read as Int128",
        "UInt64 if every value of the column fits, else String",
        "platelet has no 128-bit integers",
    ),
    "csv-leading-zeros": Divergence(
        "a CSV column of 01234 is Int64",
        "it is String; and if a later value has leading zeros after the samples had none, or a column whose type schema_overrides gives has one, ParseError",
        "postcodes and account numbers would lose their zeros",
    ),
    "csv-dates-are-iso": Divergence(
        "with schema_overrides, a CSV Date may be 2024-1-2, 2024/01/02 or 02-01-2024, a time with an offset is moved to UTC even in a column without "
        "a zone, one without an offset is taken for UTC in a column with that zone, and 03:04:60 is 03:05:00",
        "a ParseError: a date is 2024-01-02, a time in UTC has Z or an offset, and one without a zone has none",
        "a guess about the order of a date's numbers or about a time zone reads one moment as another",
    ),
    "json-nested-is-text": Divergence(
        "objects and arrays in JSON become Struct and List",
        "they are String, with their text as it is written",
        "platelet has no nested types, and the text keeps all of them",
    ),
    "json-mixed-is-text": Divergence(
        "a column of JSON values of several kinds fails, becomes Int64, or is text in which numbers are written again",
        "it is String, and what isn't a string keeps its text: 1.50 stays 1.50",
        "no value changes without being asked, whatever the order of the rows",
    ),
    "json-null-columns": Divergence(
        "a key whose values are all null gives a column of type Null",
        "String",
        "platelet has no Null type",
    ),
    "json-big-integers": Divergence(
        "whole numbers beyond Int64 give Int128",
        "UInt64 if they all fit and none is negative, else String, or Float64 if a float is in the same column",
        "platelet has no Int128",
    ),
    "json-byte-order-mark": Divergence(
        "scan_ndjson fails on a byte order mark",
        "it is skipped, as in CSV files",
        "editors on Windows write one",
    ),
    "json-overrides-add-columns": Divergence(
        "schema_overrides with a key that no looked-at row has fails",
        "it adds the column",
        "a key that only later rows have is otherwise an error without a way out short of reading every row",
    ),
    "json-late-keys": Divergence(
        "scan_ndjson drops the values of a key that the first 100 rows don't have",
        "ParseError, whichever columns are read",
        "data must not be lost without a word",
    ),
    "overrides-name-columns": Divergence(
        "schema_overrides ignores a name that no column has",
        "ColumnNotFoundError",
        "a type for a misspelt column must not be dropped silently",
    ),
    "csv-samples": Divergence(
        "types come from the first 100 rows of a CSV file, so a later value of another type fails the query",
        "they come from 100 rows at each of nine places in the file",
        "the first rows often don't show what a column holds",
    ),
    "csv-misplaced-quotes": Divergence(
        'the CSV value "x"y"z" is read as xyz, ""x"" as x, and "x" as x with a carriage return between it and the comma',
        "ParseError",
        "it isn't CSV, and may be a sign that rows are torn",
    ),
    "csv-compressed": Divergence(
        "gzip, zlib and zstd files are decompressed, and xz, bzip2 and zip files are read as text",
        "a ParseError that says what the file is, and how to read it through an open file",
        "Python decompresses, and the bytes of an archive aren't a table",
    ),
    "csv-not-text": Divergence(
        "UTF-16 reads as text with zero bytes in it, and a column's name that isn't UTF-8 gets U+FFFD",
        "a ParseError that names encoding=",
        "no silent wrong names or values",
    ),
    "csv-skipped-quotes": Divergence(
        "a quote in the middle of a line that skip_rows leaves out hides newlines, so the header and rows are left out with it",
        "only a sound quoted value goes over several lines there",
        "no row is lost without a word",
    ),
    "csv-cr-line-ends": Divergence(
        "a file whose lines end in a carriage return alone gives a header of the whole file, and no rows",
        "ParseError",
        "it is no table with those columns",
    ),
    "csv-dropped-quotes": Divergence(
        "with truncate_ragged_lines, a quote out of place in a field that is dropped may take the rows after it along",
        "ParseError",
        "no row is lost without a word",
    ),
    "csv-decimal-dots": Divergence(
        "with decimal_comma and schema_overrides, 1.234 is read as 1.234",
        "ParseError: such a number has no dots",
        "where commas are decimal, a dot groups thousands",
    ),
    "csv-quote-char": Divergence(
        "quote_char may be the separator or a line end, and then nothing is quoted",
        "ValueError",
        "it is a mistake in the call",
    ),
    "csv-quotes-in-names": Divergence(
        'a doubled quote in a column\'s name stays doubled: "c""d" is called c""d',
        'the name is c"d',
        "values are read that way, and write_csv writes names that way",
    ),
    "csv-carriage-returns": Divergence(
        "a carriage return at the end of any CSV value is dropped",
        "only one that ends a line is",
        "no silent change of a value",
    ),
    "strict-types": Divergence(
        "Booleans act as numbers, numbers turn into strings in when/then, coalesce and fill_null, "
        "and a Date compares with a Datetime",
        "TypeMismatchError: nothing converts to or from String, Boolean or temporal types without cast()",
        "an implicit conversion hides a mistake in the query",
    ),
    "no-int128": Divergence(
        "UInt64 with a signed type gives Int128",
        "TypeMismatchError",
        "no type in platelet holds both",
    ),
    "exact-int-float-compare": Divergence(
        "the integer is rounded to Float64 first, so 2**53 + 1 == 2.0**53",
        "the comparison is exact",
        "no silent wrong numbers",
    ),
    "literals-must-fit": Divergence(
        "a literal that doesn't fit widens the column",
        "TypeMismatchError",
        "a literal takes the type of the column beside it, so a column's type never depends on a value",
    ),
    "concat-widens": Divergence(
        "concat raises on Int32 with Int64",
        "integers of different widths widen, as in every other operation",
        "one widening rule",
    ),
    "join-drops-right-keys": Divergence(
        "an inner or left join drops the right keys only if every key on both sides is a plain column",
        "it drops each right key that is a plain column",
        "what happens to one key shouldn't depend on another",
    ),
    "join-keys-may-aggregate": Divergence(
        "a join key that is more than an operation on each row is an error",
        "any expression with a value for each row is a key",
        "with_columns() would compute it before the join, and so does this",
    ),
    "join-order-with-a-constant-key": Divergence(
        "if every column that is read from the left side repeats one value, as after lit() or max(), the pairs are in the order of the right side, even with maintain_order='left_right'",
        "they are in the order of the left side, as in every other join",
        "how a key was computed, or which columns are used later, can't change the order of the rows",
    ),
    "join-float-widths": Divergence(
        "Float32 keys join with Float64 keys",
        "TypeMismatchError",
        "0.1 as Float32 isn't 0.1 as Float64, so the join would quietly find almost nothing",
    ),
    "errors-at-the-call": Divergence(
        "a wrong name or type raises at collect()",
        "it raises in the method that was called wrongly",
        "the traceback points at the user's line",
    ),
    "error-classes": Divergence(
        "InvalidOperationError, SchemaError, ComputeError, DuplicateError and others",
        "the classes of DESIGN.md section 4, with a message that names the column",
        "a class says what kind of mistake it was",
    ),
    "partitions-beyond-int64": Divergence(
        "a partition such as id=9223372036854775808 makes an Int128",
        "it makes a UInt64, or a String if that is too small too",
        "platelet has no Int128",
    ),
    "partition-dates-are-iso": Divergence(
        "day=2024-1-1, day=01-02-2024 and day=2024%2F01%2F02 are dates",
        "only day=2024-01-02 is one, and the others are texts",
        "01-02-2024 is a guess at which number is the month",
    ),
    "partitions-must-agree": Divergence(
        "a file without the partitions of the others is an error, but if it is the first one, the partitions of all are dropped",
        "it is a ParseError wherever it is",
        "a column shouldn't vanish because of a file's name",
    ),
    "hive_schema-is-checked": Divergence(
        "hive_schema must name all partitions, and may name others that don't exist",
        "those that it doesn't name are inferred, and a name that is no partition is a ColumnNotFoundError",
        "a type for one column is what one wants to give, and a typing error must not pass",
    ),
    "hidden-files-are-skipped": Divergence(
        "a folder's files are read whatever their names",
        "names that begin with _ or . are skipped",
        "Spark, Delta and Hadoop leave files such as _SUCCESS, _delta_log and .part.crc there, as Hive and Arrow know",
    ),
    "to-dict-gives-lists": Divergence(
        "to_dict() returns Series",
        "it returns lists",
        "platelet has no Series",
    ),
}


class Ambiguity(NamedTuple):
    streaming: str
    in_memory: str
    platelet: str
    why: str


# Where Polars' two engines disagree. A case that names an entry
# states platelet's answer itself. Any other disagreement fails as an ambiguous reference.
AMBIGUITIES = {
    "large-temporal-averages": Ambiguity(
        "a mean is off by a microsecond once the sum passes 2**53, and not the same in every run",
        "sums as Float64, so off by a microsecond too, but not always the same way",
        "the exact average, rounded down to a microsecond",
        "it has one right answer",
    ),
    "mean-of-three-integers": Ambiguity(
        "the mean of [2**62, 1, -2**62] is 0.0 in most runs and 0.333... in a few, depending on how the rows are split",
        "0.0",
        "0.333...",
        "see integer-means-are-exact",
    ),
    "sign-of-a-zero-minimum": Ambiguity(
        "min and max of zeros of both signs are -0.0 and 0.0",
        "the same in most runs, but on long columns the minimum is sometimes 0.0",
        "-0.0 and 0.0, whatever the row order",
        "-0.0 sorts first",
    ),
    "negative-zero-among-keys": Ambiguity(
        "group_by shows a zero key as 0.0 if there are several keys, and for one key as either zero: -0.0 at 20 rows where 0.0 came first",
        "it shows the first value seen in short columns, and -0.0 at 1,023 rows where 0.0 came first",
        "the first value seen",
        "one rule for any number of keys and rows",
    ),
    "unselected-cast-in-agg": Ambiguity(
        "a cast in agg can't fail on a value that when/then doesn't select, as both engines have it in select",
        "it raises InvalidOperationError",
        "it can't fail",
        "when/then is how one guards an operation",
    ),
}
