"""NDJSON and JSON files, against a Python reference for the contract and with the edge cases that don't fit one line."""

import datetime as dt
import io
import json
import os
import random
import subprocess
import sys

import pyarrow as pa
import pytest

from compare import compare, normalise, to_table
from harness import import_platelet

pl = import_platelet()
UTC = dt.timezone.utc

TYPES = {"Boolean": pl.Boolean, "Int64": pl.Int64, "UInt64": pl.UInt64, "Float64": pl.Float64, "String": pl.String}
ARROW = {"Boolean": pa.bool_(), "Int64": pa.int64(), "UInt64": pa.uint64(), "Float64": pa.float64(), "String": pa.string()}


def num(raw, value, whole):
    return ("num", raw, value, whole)


def lit(value, text):
    return ("lit", value, text)


def is_num(value):
    return type(value) is tuple and value[0] == "num"


def is_lit(value):
    return type(value) is tuple and value[0] == "lit"


def first_pairs(pairs):
    out = {}
    for key, value in pairs:
        out.setdefault(key, value)
    return out


def raw_fields(s):
    decoder = json.JSONDecoder()
    ws = " \t\r\n"

    def skip(i):
        while i < len(s) and s[i] in ws:
            i += 1
        return i

    i = skip(0)
    assert s[i] == "{"
    i = skip(i + 1)
    out = {}
    while i < len(s) and s[i] != "}":
        key, i = json.decoder.scanstring(s, i + 1)
        i = skip(i) + 1
        i = skip(i)
        _, end = decoder.raw_decode(s, i)
        out.setdefault(key, s[i:end])
        i = skip(end)
        if i < len(s) and s[i] == ",":
            i = skip(i + 1)
    return out


def expected(text):
    if text.startswith("\ufeff"):
        text = text[1:]
    parsed = []
    for line in text.split("\n"):
        if line.endswith("\r"):
            line = line[:-1]
        if not line.strip(" \t\r"):
            continue
        obj = json.loads(line, object_pairs_hook=first_pairs, parse_int=lambda s: num(s, int(s), True),
                         parse_float=lambda s: num(s, float(s), False))
        parsed.append((obj, raw_fields(line)))
    keys = []
    for obj, _ in parsed:
        for key in obj:
            if key not in keys:
                keys.append(key)
    seen = {key: [] for key in keys}
    for obj, _ in parsed:
        for key in keys:
            if obj.get(key) is not None:
                seen[key].append(obj[key])
    types = {}
    for key in keys:
        values = seen[key]
        if not values:
            types[key] = "String"
        elif all(type(v) is bool for v in values):
            types[key] = "Boolean"
        elif all(is_num(v) for v in values):
            if any(not v[3] for v in values):
                types[key] = "Float64"
            else:
                nums = [v[2] for v in values]
                if all(-(2**63) <= n <= 2**63 - 1 for n in nums):
                    types[key] = "Int64"
                elif all(0 <= n <= 2**64 - 1 for n in nums):
                    types[key] = "UInt64"
                else:
                    types[key] = "String"
        else:
            types[key] = "String"
    rows = []
    for obj, raw in parsed:
        row = []
        for key in keys:
            value, kind = obj.get(key), types[key]
            if value is None:
                out = None
            elif kind == "Boolean":
                out = value
            elif kind in ("Int64", "UInt64"):
                out = value[2]
            elif kind == "Float64":
                out = float(value[2]) if isinstance(value[2], int) else value[2]
            elif isinstance(value, str):
                out = value
            else:
                out = raw.get(key)
            row.append(out)
        rows.append(tuple(row))
    return types, rows


def arrow_table(types, rows):
    return pa.table({name: pa.array([row[i] for row in rows], type=ARROW[ty]) for i, (name, ty) in enumerate(types.items())})


def same_schema(frame, types):
    return {name: str(ty) for name, ty in frame.schema.items()} == dict(types)


def same_value(want, got, kind, raw_json=False):
    if want is None or got is None:
        return want is None and got is None
    if kind == "Float64":
        return repr(want) == repr(got)
    if raw_json and isinstance(want, str) and isinstance(got, str):
        try:
            return json.loads(want) == json.loads(got)
        except json.JSONDecodeError:
            return want == got
    return type(want) is type(got) and want == got


def check_document(got, types, rows, jsonish=()):
    assert same_schema(got, types), (got.schema, types)
    if not jsonish:
        compare(normalise(arrow_table(types, rows)), to_table(got))
        return
    got_rows = got.rows()
    assert len(got_rows) == len(rows)
    names = list(types)
    for want_row, got_row in zip(rows, got_rows):
        for i, name in enumerate(names):
            assert same_value(want_row[i], got_row[i], types[name], name in jsonish), (name, want_row[i], got_row[i])


def check_text(tmp_path, text, types, rows, *, scan=pl.scan_ndjson, name="x.ndjson", **options):
    path = tmp_path / name
    path.write_bytes(text if isinstance(text, bytes) else text.encode())
    got = scan(path, **options).collect()
    check_document(got, types, rows)
    return got


KEY_NAMES = ["a", "b", "id", "x y", 'q"r', "é", "日本", "back\\slash", "ab"]
STRINGS = ["", "hello", "x y", 'q"r', "back\\slash", "line\nbreak", "tab\there", "é日👍", "\u0000\u001f", "a/b", "snowman ☃", "grin 😀", "e\u0301"]
FLOAT_LITERALS = [lit(1.5, "1.50"), lit(-0.0, "-0.0"), lit(1e3, "1e3"), lit(2.5e-3, "2.50e-3"), lit(0.1, "0.1"),
                  lit(1.7976931348623157e308, "1.7976931348623157e308"), lit(5e-324, "5e-324"), lit(42, "42"), lit(2**80, str(2**80))]


def ws(rng):
    return rng.choice(["", " ", " ", "\t", "  ", " \t"])


def quote(text, rng):
    out = ['"']
    for ch in text:
        code = ord(ch)
        if ch == '"':
            out.append('\\"')
        elif ch == "\\":
            out.append("\\\\")
        elif ch == "\n":
            out.append("\\n")
        elif ch == "\t":
            out.append("\\t")
        elif ch == "\r":
            out.append("\\r")
        elif ch == "\b":
            out.append("\\b")
        elif ch == "\f":
            out.append("\\f")
        elif code < 0x20:
            out.append(("\\u%04x" if rng.random() < 0.5 else "\\u%04X") % code)
        elif ch == "/" and rng.random() < 0.5:
            out.append("\\/")
        elif code > 0xffff:
            if rng.random() < 0.6:
                low = code - 0x10000
                out.append("\\u%04x\\u%04x" % (0xD800 + (low >> 10), 0xDC00 + (low & 0x3FF)))
            else:
                out.append(ch)
        elif code > 0x7f and rng.random() < 0.5:
            out.append("\\u%04x" % code)
        elif rng.random() < 0.06:
            out.append("\\u%04x" % code)
        else:
            out.append(ch)
    out.append('"')
    return "".join(out)


def emit(value, rng, depth=0):
    if is_lit(value):
        return value[2]
    if value is None:
        return "null"
    if value is True:
        return "true"
    if value is False:
        return "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return json.dumps(value)
    if isinstance(value, str):
        return quote(value, rng)
    if isinstance(value, dict):
        parts = [quote(str(k), rng) + ws(rng) + ":" + ws(rng) + emit(v, rng, depth + 1) for k, v in value.items()]
        return ws(rng) + "{" + ws(rng) + (ws(rng) + "," + ws(rng)).join(parts) + ws(rng) + "}" + ws(rng)
    if isinstance(value, list):
        parts = [emit(v, rng, depth + 1) for v in value]
        return ws(rng) + "[" + ws(rng) + (ws(rng) + "," + ws(rng)).join(parts) + ws(rng) + "]" + ws(rng)
    raise AssertionError(value)


def plain(value):
    if is_lit(value):
        return value[1]
    if isinstance(value, dict):
        return {key: plain(v) for key, v in value.items()}
    if isinstance(value, list):
        return [plain(v) for v in value]
    return value


def nested_value(rng, depth):
    if depth >= 3 or rng.random() < 0.4:
        return rng.choice([None, True, False, rng.randrange(-1000, 1000), rng.choice(STRINGS), rng.choice(FLOAT_LITERALS)])
    if rng.random() < 0.5:
        return [nested_value(rng, depth + 1) for _ in range(rng.randrange(0, 4))]
    return {rng.choice(["x", "y", "é", 'q"r', "a"]): nested_value(rng, depth + 1) for _ in range(rng.randrange(0, 3))}


def column_value(policy, rng, first):
    def maybe_null(value):
        return value if first or rng.random() > 0.18 else None

    if policy == "bool":
        return maybe_null(True if first else rng.choice([True, False]))
    if policy == "int":
        return maybe_null(-(2**63) if first else rng.choice([-(2**63), -(2**63) + 1, -1, 0, 1, 2**63 - 1, rng.randrange(-(2**63), 2**63)]))
    if policy == "uint":
        return maybe_null(2**63 if first else rng.choice([0, 1, 2**63, 2**64 - 1, rng.randrange(0, 2**64)]))
    if policy == "big":
        return maybe_null(2**64 if first else rng.choice([2**64, -(2**63) - 1, 2**100, -(2**100), 2**64 - 1, rng.randrange(2**64, 1 << 90)]))
    if policy == "float":
        return maybe_null(lit(1.5, "1.50") if first else rng.choice(FLOAT_LITERALS))
    if policy == "str":
        return maybe_null(rng.choice(STRINGS))
    if policy == "nested":
        return maybe_null(nested_value(rng, 0))
    if policy == "nulls":
        return None
    assert policy == "mixed"
    if first:
        return rng.choice(["one", "two", "three"])
    kind = rng.choice(["s", "num", "bool", "nested"])
    if kind == "s":
        return maybe_null(rng.choice(STRINGS))
    if kind == "num":
        return maybe_null(rng.choice(FLOAT_LITERALS + [0, 1, -2, 2**80]))
    if kind == "bool":
        return maybe_null(rng.choice([True, False]))
    return maybe_null(nested_value(rng, 0))


def make_document(seed, count):
    rng = random.Random(seed)
    keys = rng.sample(KEY_NAMES, rng.randrange(1, 7))
    policies = ["bool", "int", "uint", "big", "float", "str", "nested", "mixed", "nulls"]
    chosen = {key: rng.choice(policies) for key in keys}
    jsonish = {key for key in keys if chosen[key] in ("nested", "mixed")}
    lines = []
    objects = []
    for i in range(count):
        present = keys if i < min(count, 5) else [key for key in keys if rng.random() > 0.16]
        rng.shuffle(present)
        row = {key: column_value(chosen[key], rng, i == 0) for key in present}
        objects.append(plain(row))
        lines.append(emit(row, rng))
        if rng.random() < 0.05:
            lines.append(rng.choice(["", " ", "\t", "  \t"]))
    newline = rng.choice(["\n", "\r\n"])
    ndjson = newline.join(lines) + (newline if rng.random() < 0.8 else "")
    compact = json.dumps(objects, separators=(",", ":"))
    pretty = json.dumps(objects, indent=2)
    return ndjson, compact, pretty, jsonish


@pytest.mark.parametrize("seed", range(220))
def test_random_small_documents_match_the_reference(tmp_path, seed):
    ndjson, compact, pretty, jsonish = make_document(seed, 1 + seed % 14)
    types, rows = expected(ndjson)
    got = check_text(tmp_path, ndjson, types, rows)
    assert len(got) == len(rows)
    for name, text in (("compact.json", compact), ("pretty.json", pretty)):
        path = tmp_path / name
        path.write_text(text, encoding="utf-8")
        check_document(pl.scan_json(path).collect(), types, rows, jsonish)


@pytest.mark.parametrize("seed", range(12))
def test_random_large_documents_match_the_reference(tmp_path, seed):
    ndjson, compact, pretty, jsonish = make_document(1000 + seed, 5200 + seed)
    types, rows = expected(ndjson)
    check_text(tmp_path, ndjson, types, rows)
    for name, text in (("compact.json", compact), ("pretty.json", pretty)):
        path = tmp_path / name
        path.write_text(text, encoding="utf-8")
        got = pl.scan_json(path).collect()
        check_document(got, types, rows, jsonish)


@pytest.mark.parametrize("name, text, types, rows", [
    ("booleans", '{"a":true}\n{"a":false}\n{"a":null}\n', {"a": "Boolean"}, [(True,), (False,), (None,)]),
    ("whole numbers", '{"a":1}\n{"a":-2}\n{"a":null}\n', {"a": "Int64"}, [(1,), (-2,), (None,)]),
    ("int limits", f'{{"a":{2**63 - 1}}}\n{{"a":{-(2**63)}}}\n', {"a": "Int64"}, [(2**63 - 1,), (-(2**63),)]),
    ("unsigned", f'{{"a":{2**63}}}\n{{"a":{2**64 - 1}}}\n{{"a":0}}\n', {"a": "UInt64"}, [(2**63,), (2**64 - 1,), (0,)]),
    ("int then float", '{"a": 1}\n{"a": 1.5}\n', {"a": "Float64"}, [(1.0,), (1.5,)]),
    ("exponent", '{"a": 1e3}\n{"a": 1}\n', {"a": "Float64"}, [(1000.0,), (1.0,)]),
    ("float forms", '{"a": 1.50}\n{"a": -0.0}\n{"a": 2E-2}\n', {"a": "Float64"}, [(1.5,), (-0.0,), (0.02,)]),
    ("huge whole with a float", f'{{"a": {2**64}}}\n{{"a": 2.5}}\n', {"a": "Float64"}, [(float(2**64),), (2.5,)]),
    ("huge whole beyond 64 bits with a float", f'{{"a": {2**80 + 1}}}\n{{"a": 2.5}}\n', {"a": "Float64"},
     [(float(2**80 + 1),), (2.5,)]),
    ("beyond unsigned", f'{{"a": {2**64}}}\n{{"a": 1}}\n', {"a": "String"}, [(str(2**64),), ("1",)]),
    ("below signed", f'{{"a": {-(2**63) - 1}}}\n{{"a": 1}}\n', {"a": "String"}, [(str(-(2**63) - 1),), ("1",)]),
    ("negative beside unsigned", f'{{"a": -1}}\n{{"a": {2**63}}}\n', {"a": "String"}, [("-1",), (str(2**63),)]),
    ("strings", '{"a": "x\\ny"}\n{"a": "é日本"}\n{"a": null}\n', {"a": "String"}, [("x\ny",), ("é日本",), (None,)]),
    ("objects keep their text", '{"a": { "x" : 1 , "y" : [ 1 , 2 ] }}\n{"a": [1, 2]}\n',
     {"a": "String"}, [('{ "x" : 1 , "y" : [ 1 , 2 ] }',), ("[1, 2]",)]),
    ("escapes stay in nested text", '{"a": {"s": "\\u00e9"}}\n', {"a": "String"}, [('{"s": "\\u00e9"}',)]),
    ("mixed", '{"a": "x"}\n{"a": 1.50}\n{"a": true}\n{"a": {"x": 1}}\n{"a": [1]}\n{"a": null}\n',
     {"a": "String"}, [("x",), ("1.50",), ("true",), ('{"x": 1}',), ("[1]",), (None,)]),
    ("boolean and number", '{"a": true}\n{"a": 1}\n', {"a": "String"}, [("true",), ("1",)]),
    ("only nulls", '{"a": null}\n{"a": null}\n', {"a": "String"}, [(None,), (None,)]),
    ("dates stay text", '{"a": "2024-01-02"}\n', {"a": "String"}, [("2024-01-02",)]),
    ("a missing key is null", '{"a": 1, "b": "x"}\n{"a": 2}\n{"a": null, "b": null}\n',
     {"a": "Int64", "b": "String"}, [(1, "x"), (2, None), (None, None)]),
    ("column order", '{"b": 1, "a": 2}\n{"c": 3, "a": 4, "b": 5}\n',
     {"b": "Int64", "a": "Int64", "c": "Int64"}, [(1, 2, None), (5, 4, 3)]),
])
def test_types_and_mixtures(tmp_path, name, text, types, rows):
    assert expected(text) == (types, rows)
    check_text(tmp_path, text, types, rows)


@pytest.mark.parametrize("text, types, rows", [
    ('{"a\\u0062": 1}\n', {"ab": "Int64"}, [(1,)]),
    ('{"\\u0061": 1}\n', {"a": "Int64"}, [(1,)]),
    ('{"a\\\\b": 1, "quote\\"key": 2}\n', {"a\\b": "Int64", 'quote"key': "Int64"}, [(1, 2)]),
    ('{"日本": 1}\n{"\\u65e5\\u672c": 2}\n', {"日本": "Int64"}, [(1,), (2,)]),
    ('{"a\\/b": 1}\n', {"a/b": "Int64"}, [(1,)]),
])
def test_escaped_keys(tmp_path, text, types, rows):
    assert expected(text) == (types, rows)
    check_text(tmp_path, text, types, rows)


@pytest.mark.parametrize("text, types, rows", [
    ('{"a": 1, "a": 2}\n{"a": 3}\n', {"a": "Int64"}, [(1,), (3,)]),
    ('{"a\\u0062": 1, "ab": 2}\n', {"ab": "Int64"}, [(1,)]),
    ('{"a": null, "a": 1}\n', {"a": "String"}, [(None,)]),
    ('{"a": 1, "a": "x"}\n', {"a": "Int64"}, [(1,)]),
    ('{"a": "x", "a": 1}\n', {"a": "String"}, [("x",)]),
])
def test_the_first_of_duplicate_keys_counts(tmp_path, text, types, rows):
    assert expected(text) == (types, rows)
    check_text(tmp_path, text, types, rows)


def test_a_file_of_empty_objects_has_rows_and_no_columns():
    got = pl.scan_ndjson(b"{}\n{}\n").collect()
    assert got.schema == {}
    assert got.select(pl.len()).rows() == [(2,)]
    got = pl.scan_json(b"[{}, {}]").collect()
    assert got.schema == {}
    assert got.select(pl.len()).rows() == [(2,)]


def test_empty_objects_among_other_rows(tmp_path):
    check_text(tmp_path, '{"a": 1, "b": "x"}\n{}\n{"a": 2}\n',
               {"a": "Int64", "b": "String"}, [(1, "x"), (None, None), (2, None)])


@pytest.mark.parametrize("source, kind, types, rows", [
    ('\ufeff{"a": 1}\n{"a": 2}\n', "ndjson", {"a": "Int64"}, [(1,), (2,)]),
    ('\ufeff[{"a": 1}, {"a": 2}]', "json", {"a": "Int64"}, [(1,), (2,)]),
    ('{"a": 1}\r\n\r\n{"a": 2}\r\n', "ndjson", {"a": "Int64"}, [(1,), (2,)]),
    ('{"a": 1}\n{"a": 2}', "ndjson", {"a": "Int64"}, [(1,), (2,)]),
    (' \t\r\n\n{"a": 1}\n \t \n{"a": 2}\n\n', "ndjson", {"a": "Int64"}, [(1,), (2,)]),
    ('  { "a" : 1 , "b" : [ 1 , 2 ] }  \n', "ndjson", {"a": "Int64", "b": "String"}, [(1, "[ 1 , 2 ]")]),
    ('  [ \n { "a" : 1 } , \n { "a" : 2 } \n ] \n', "json", {"a": "Int64"}, [(1,), (2,)]),
    ('{"a": 1, "b": "x"}', "json", {"a": "Int64", "b": "String"}, [(1, "x")]),
    ('{\n  "a": 1,\n  "b": "x"\n}\n', "json", {"a": "Int64", "b": "String"}, [(1, "x")]),
])
def test_bom_line_ends_and_white_space(tmp_path, source, kind, types, rows):
    path = tmp_path / ("x.json" if kind == "json" else "x.ndjson")
    path.write_text(source, encoding="utf-8")
    scan = pl.scan_json if kind == "json" else pl.scan_ndjson
    check_document(scan(path).collect(), types, rows)


BAD_LINES = [
    '{"a": 1 "b": 2}',
    '{"a" 1}',
    '{"a": 1',
    '{"a": 1,}',
    '{"a": 1,, "b": 2}',
    '{,"a": 1}',
    '{"a": }',
    '{"a":',
    '{"a": 1} junk',
    '{"a": 1}{"b": 2}',
    '{"a": 1},',
    '{"a": 1}}',
    '{a: 1}',
    "{'a': 1}",
    '{"a": \'x\'}',
    '{"a": "x}',
    '{"a": x}',
    '{"a": tru}',
    '{"a": NaN}',
    '{"a": Infinity}',
    '{"a": -Infinity}',
    '{"a": 01}',
    '{"a": +1}',
    '{"a": .5}',
    '{"a": 1.}',
    r'{"a": "\x"}',
    r'{"a": "\u12"}',
    r'{"a": "\ud800"}',
    r'{"a": "\udc00"}',
    '{"a": "x\tay"}',
    '{"a": "x\x01y"}',
    '{"a": [1, 2}',
    '{"a": [1, 2,]}',
    '{"a": [1 2]}',
    '{"a": {"x": 1,}}',
    '{"a": {"x" 1}}',
    '{"a": 1} // comment',
    '[{"a": 1}]',
    '1',
    '{"a": 1, "b":}',
    '{"a": true false}',
    '{"a": [}',
]


@pytest.mark.parametrize("bad", BAD_LINES)
@pytest.mark.parametrize("where", ["first", "middle", "last"])
def test_a_bad_line_is_a_parse_error_at_its_line(tmp_path, bad, where):
    good = '{"a": 1}\n'
    if where == "first":
        text, line = bad + "\n" + good * 2, 1
    elif where == "middle":
        text, line = good * 2 + bad + "\n" + good, 3
    else:
        text, line = good * 2 + bad + "\n", 3
    path = tmp_path / "x.ndjson"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(pl.ParseError) as caught:
        pl.scan_ndjson(path).collect()
    message = str(caught.value)
    assert "x.ndjson" in message and f"line {line}" in message, message


@pytest.mark.parametrize("bad", ["1", "[1, 2]", "null", '"x"', "true"])
def test_an_ndjson_line_that_is_not_an_object(tmp_path, bad):
    path = tmp_path / "x.ndjson"
    path.write_text('{"a": 1}\n' + bad + "\n", encoding="utf-8")
    with pytest.raises(pl.ParseError) as caught:
        pl.scan_ndjson(path).collect()
    message = str(caught.value)
    assert "x.ndjson" in message and "line 2" in message, message


@pytest.mark.parametrize("bad", ["1", "[1, 2]", "null", '"x"', "true"])
def test_a_json_array_element_that_is_not_an_object(tmp_path, bad):
    path = tmp_path / "x.json"
    path.write_text('[{"a": 1}, ' + bad + "]\n", encoding="utf-8")
    with pytest.raises(pl.ParseError) as caught:
        pl.scan_json(path).collect()
    assert "x.json" in str(caught.value)


def test_a_malformed_json_element_names_its_line_and_object(tmp_path):
    path = tmp_path / "x.json"
    path.write_text('[\n  {"a": 1},\n  {"a": oops}\n]\n', encoding="utf-8")
    with pytest.raises(pl.ParseError) as caught:
        pl.scan_json(path).collect()
    message = str(caught.value)
    assert "x.json, line 3 (object 2), column \"a\":" in message, message
    single = tmp_path / "single.json"
    single.write_text('{"a": oops}\n', encoding="utf-8")
    with pytest.raises(pl.ParseError) as caught:
        pl.scan_json(single).collect()
    message = str(caught.value)
    assert "single.json" in message and "line 1" in message, message


def test_a_json_array_given_to_ndjson_says_which_reader(tmp_path):
    path = tmp_path / "x.ndjson"
    path.write_text('[{"a": 1}]\n', encoding="utf-8")
    with pytest.raises(pl.ParseError) as caught:
        pl.scan_ndjson(path).collect()
    assert "the file is one JSON array: read it with pl.read_json" in str(caught.value)
    path.write_text('{"a": 1}\n[1, 2]\n', encoding="utf-8")
    with pytest.raises(pl.ParseError) as caught:
        pl.scan_ndjson(path).collect()
    assert "the file is one JSON array" not in str(caught.value)


def test_two_objects_in_a_json_file_say_which_reader(tmp_path):
    path = tmp_path / "x.json"
    path.write_text('{"a": 1}\n{"a": 2}\n', encoding="utf-8")
    with pytest.raises(pl.ParseError) as caught:
        pl.scan_json(path).collect()
    assert "one object on each line is NDJSON: read it with pl.read_ndjson" in str(caught.value)


@pytest.mark.parametrize("token", ["NaN", "Infinity", "-Infinity", "01", "+1", ".5", "1.", "tru"])
def test_values_that_are_not_json_are_errors(tmp_path, token):
    path = tmp_path / "x.ndjson"
    path.write_text('{"a": 1, "b": ' + token + '}\n', encoding="utf-8")
    with pytest.raises(pl.ParseError):
        pl.scan_ndjson(path).collect()
    with pytest.raises(pl.ParseError):
        pl.scan_ndjson(path).select("a").collect()


@pytest.mark.parametrize("escape", [r"\x", r"\u12", r"\ud800", r"\udfff", r"\q"])
def test_bad_escapes_are_errors_when_the_column_is_read(tmp_path, escape):
    path = tmp_path / "x.ndjson"
    path.write_text('{"a": 1, "b": "' + escape + '"}\n', encoding="utf-8")
    assert pl.scan_ndjson(path).select("a").collect().rows() == [(1,)]
    with pytest.raises(pl.ParseError):
        pl.scan_ndjson(path).select("b").collect()


@pytest.mark.parametrize("control", ["\t", "\r", "\x00", "\x01", "\x1f"])
def test_control_characters_inside_strings_are_errors(tmp_path, control):
    path = tmp_path / "x.ndjson"
    path.write_text('{"a": "x' + control + 'y"}\n', encoding="utf-8")
    with pytest.raises(pl.ParseError) as caught:
        pl.scan_ndjson(path).collect()
    assert "line 1" in str(caught.value)
    json_path = tmp_path / "x.json"
    json_path.write_text('[{"a": "x' + control + 'y"}]\n', encoding="utf-8")
    with pytest.raises(pl.ParseError):
        pl.scan_json(json_path).collect()


def test_a_raw_newline_inside_a_string_is_an_error(tmp_path):
    path = tmp_path / "x.ndjson"
    path.write_text('{"a": "x\ny"}\n', encoding="utf-8")
    with pytest.raises(pl.ParseError):
        pl.scan_ndjson(path).collect()
    json_path = tmp_path / "x.json"
    json_path.write_text('[{"a": "x\ny"}]\n', encoding="utf-8")
    with pytest.raises(pl.ParseError) as caught:
        pl.scan_json(json_path).collect()
    assert "x.json, line 1" in str(caught.value)


@pytest.mark.parametrize("bad", [b'{"a": "\xff"}\n', b'{"\xff": 1}\n'])
def test_text_that_is_not_utf8_is_an_error(tmp_path, bad):
    path = tmp_path / "x.ndjson"
    path.write_bytes(bad)
    with pytest.raises(pl.ParseError) as caught:
        pl.scan_ndjson(path).collect()
    message = str(caught.value)
    assert "x.ndjson" in message and "line 1" in message, message


def test_text_that_is_not_utf8_is_noticed_when_the_column_is_read(tmp_path):
    path = tmp_path / "x.ndjson"
    path.write_bytes(b'{"a": 1, "b": "\xff"}\n')
    assert pl.scan_ndjson(path).select("a").collect().rows() == [(1,)]
    with pytest.raises(pl.ParseError):
        pl.scan_ndjson(path).select("b").collect()


def test_nested_values_are_checked_to_any_depth(tmp_path):
    depth = 100_000
    good = '{"a": ' + "[" * depth + "0" + "]" * depth + "}\n"
    got = pl.scan_ndjson(good.encode()).collect()
    assert got.schema == {"a": pl.String}
    assert got.rows() == [("[" * depth + "0" + "]" * depth,)]
    bad = '{"a": ' + "[" * depth + "0" + "]" * (depth - 1) + "}\n"
    with pytest.raises(pl.ParseError):
        pl.scan_ndjson(bad.encode()).collect()


OVERRIDE_CASES = [
    (pl.Int8, [("-128", -128), ("127", 127), ("0", 0), ("null", None)],
     ["-129", "128", "1.0", "1e0", '"1"', "true"]),
    (pl.Int16, [("-32768", -32768), ("32767", 32767), ("0", 0), ("null", None)],
     ["-32769", "32768", "1.0", '"1"', "true"]),
    (pl.Int32, [("-2147483648", -(2**31)), ("2147483647", 2**31 - 1), ("0", 0), ("null", None)],
     ["-2147483649", "2147483648", "1.0", '"1"']),
    (pl.Int64, [(str(-(2**63)), -(2**63)), (str(2**63 - 1), 2**63 - 1), ("0", 0), ("null", None)],
     [str(-(2**63) - 1), str(2**63), "1.0", "1e0", '"1"', "false"]),
    (pl.UInt8, [("0", 0), ("255", 255), ("null", None)], ["-1", "256", "1.0", '"1"', "true"]),
    (pl.UInt16, [("0", 0), ("65535", 65535), ("null", None)], ["-1", "65536", "1.0", '"1"']),
    (pl.UInt32, [("0", 0), ("4294967295", 2**32 - 1), ("null", None)], ["-1", "4294967296", "1.0", '"1"']),
    (pl.UInt64, [("0", 0), (str(2**64 - 1), 2**64 - 1), ("null", None)], ["-1", str(2**64), "1.0", '"1"']),
    (pl.Float32, [("1", 1.0), ("1.5", 1.5), ("-2.5", -2.5), ("1e3", 1000.0), ("null", None)],
     ['"1.5"', "true", "{}"]),
    (pl.Float64, [("1", 1.0), ("1.5", 1.5), ("-2.25", -2.25), ("2.5e-3", 0.0025), ("null", None)],
     ['"1.5"', "false", "[1]"]),
    (pl.Boolean, [("true", True), ("false", False), ("null", None)], ["1", "0", '"true"', "{}"]),
    (pl.String, [('"x"', "x"), ('"\\u00e9"', "é"), ("1", "1"), ("1.50", "1.50"), ("true", "true"),
                 ('"null"', "null"), ("null", None), ('{"x": 1}', '{"x": 1}'), ("[1, 2]", "[1, 2]")], []),
    (pl.Date, [('"2024-02-29"', dt.date(2024, 2, 29)), ('"0001-01-01"', dt.date(1, 1, 1)),
               ('"9999-12-31"', dt.date(9999, 12, 31)), ("null", None)],
     ['"2023-02-29"', '"2024-1-2"', '"02.01.2024"', '"2024-01-02 00:00"', '"today"', "20240102", "true"]),
    (pl.Datetime, [('"2024-01-02 03:04:05.5"', dt.datetime(2024, 1, 2, 3, 4, 5, 500000)),
                   ('"2024-01-02T03:04"', dt.datetime(2024, 1, 2, 3, 4)),
                   ('"2024-01-02"', dt.datetime(2024, 1, 2)),
                   ('"2024-01-02T03:04:05.123456789"', dt.datetime(2024, 1, 2, 3, 4, 5, 123456)),
                   ("null", None)],
     ['"2024-01-02 25:00:00"', '"2024-01-02 03:04:05Z"', '"2024-01-02T03:04:05+02:00"', '"03:04:05"', '"2024-01-02T"']),
    (pl.Datetime("us", "UTC"), [('"2024-01-02T03:04:05Z"', dt.datetime(2024, 1, 2, 3, 4, 5, tzinfo=UTC)),
                                ('"2024-01-02 03:04:05+02:00"', dt.datetime(2024, 1, 2, 1, 4, 5, tzinfo=UTC)),
                                ('"2024-01-02T03:04:05.123456-05:30"', dt.datetime(2024, 1, 2, 8, 34, 5, 123456, tzinfo=UTC)),
                                ("null", None)],
     ['"2024-01-02 03:04:05"', '"2024-01-02"', '"2024-01-02T03:04:05+25:00"', "1234"]),
]


@pytest.mark.parametrize("ty, good, bad", OVERRIDE_CASES, ids=[repr(case[0]) for case in OVERRIDE_CASES])
def test_each_override_takes_its_good_values(tmp_path, ty, good, bad):
    text = "".join(f'{{"a": {token}}}\n' for token, _ in good)
    path = tmp_path / "x.ndjson"
    path.write_text(text, encoding="utf-8")
    got = pl.scan_ndjson(path, schema_overrides={"a": ty}).collect()
    assert got.schema == {"a": ty}
    assert got.rows() == [(value,) for _, value in good]


@pytest.mark.parametrize("ty, good, bad", OVERRIDE_CASES, ids=[repr(case[0]) for case in OVERRIDE_CASES])
def test_each_override_refuses_its_bad_values(tmp_path, ty, good, bad):
    path = tmp_path / "x.ndjson"
    for token in bad:
        path.write_text(f'{{"a": {good[0][0]}}}\n{{"a": {token}}}\n', encoding="utf-8")
        with pytest.raises(pl.ParseError) as caught:
            pl.scan_ndjson(path, schema_overrides={"a": ty}).collect()
        message = str(caught.value)
        assert "x.ndjson, line 2, column \"a\":" in message, message
        assert "the type that schema_overrides gives the column" in message, message
        assert "give the column another one" not in message, message


@pytest.mark.parametrize("given, error", [([("a", pl.Int64)], pl.UnsupportedError), ({"a": int}, pl.UnsupportedError),
                                          ({"a": "x"}, TypeError), ({1: pl.Int64}, TypeError), ({"a": pl.Int64.nullable()}, TypeError)])
def test_overrides_that_cannot_be(given, error):
    for scan in (pl.scan_ndjson, pl.scan_json):
        with pytest.raises(error):
            scan(b'{"a": 1}\n', schema_overrides=given)


@pytest.mark.parametrize("ty", [pl.Duration, pl.Datetime("us", "Europe/Paris"), pl.Datetime("us", "America/New_York")])
def test_types_an_override_does_not_take(ty):
    for scan in (pl.scan_ndjson, pl.scan_json):
        with pytest.raises(pl.UnsupportedError):
            scan(b'{"a": 1}\n', schema_overrides={"a": ty}).collect()


def test_an_override_adds_a_key_behind_the_sampled_columns(tmp_path):
    path = tmp_path / "x.ndjson"
    path.write_text('{"a": 1, "b": 2}\n{"a": 3}\n', encoding="utf-8")
    got = pl.scan_ndjson(path, schema_overrides={"z": pl.Int64, "a": pl.String, "y": pl.Boolean, "b": pl.Int64}).collect()
    assert list(got.schema) == ["a", "b", "z", "y"]
    assert got.schema == {"a": pl.String, "b": pl.Int64, "z": pl.Int64, "y": pl.Boolean}
    assert got.rows() == [("1", 2, None, None), ("3", None, None, None)]


def test_a_string_override_takes_any_value_as_text(tmp_path):
    path = tmp_path / "x.ndjson"
    path.write_text('{"a": "x\\ny"}\n{"a": 1.50}\n{"a": false}\n{"a": {"k": [1, 2]}}\n{"a": null}\n', encoding="utf-8")
    got = pl.scan_ndjson(path, schema_overrides={"a": pl.String}).collect()
    assert got.rows() == [("x\ny",), ("1.50",), ("false",), ('{"k": [1, 2]}',), (None,)]


LATE_ROWS = 300_000
FILLER = b'{"a":1}' + b" " * 72 + b"\n"


def write_late(path, late):
    head = b'{"a":1}\n' * LATE_ROWS + late
    filler = (20_000_000 - len(head) + len(FILLER) - 1) // len(FILLER)
    path.write_bytes(head + FILLER * filler)
    return LATE_ROWS + 1, LATE_ROWS + 1 + filler


def test_a_key_that_comes_late(tmp_path):
    path = tmp_path / "x.ndjson"
    late_line, total = write_late(path, b'{"a":2,"b":3}\n')
    with pytest.raises(pl.ParseError) as caught:
        pl.scan_ndjson(path).select("a").collect()
    message = str(caught.value)
    assert message == (
        f'{path}, line {late_line}: the key "b" is not among the columns, which samples of the file gave\n'
        '  schema_overrides={"b": ..} adds it, and infer_schema_length=None looks at every row'
    )
    with pytest.raises(pl.ParseError):
        pl.scan_ndjson(path).collect()
    with pytest.raises(pl.ParseError):
        pl.scan_ndjson(path).select(pl.len()).collect()
    got = pl.scan_ndjson(path, schema_overrides={"b": pl.Int64}).filter(pl.col("b").is_not_null()).collect()
    assert list(got.schema) == ["a", "b"]
    assert got.schema == {"a": pl.Int64, "b": pl.Int64}
    assert got.rows() == [(2, 3)]
    for infer in (None, late_line, 400_000):
        found = pl.scan_ndjson(path, infer_schema_length=infer).filter(pl.col("b").is_not_null()).collect()
        assert found.rows() == [(2, 3)]
    assert pl.scan_ndjson(path, infer_schema_length=None).select(pl.len()).collect().rows() == [(total,)]


def test_a_type_that_comes_late(tmp_path):
    path = tmp_path / "x.ndjson"
    late_line, total = write_late(path, b'{"a":1.5}\n')
    with pytest.raises(pl.ParseError) as caught:
        pl.scan_ndjson(path).collect()
    message = str(caught.value)
    assert message == (
        f'{path}, line {late_line}, column "a": `1.5` is not an Int64, the type that samples of the file showed\n'
        '  give the column another one: schema_overrides={"a": pl.Float64}, or infer_schema_length=None looks at every row'
    )
    with pytest.raises(pl.ParseError):
        pl.scan_ndjson(path).select("a").collect()
    with pytest.raises(pl.ParseError):
        pl.scan_ndjson(path, schema_overrides={"a": pl.Int64}).filter(pl.col("a") > 1).collect()
    assert pl.scan_ndjson(path).select(pl.len()).collect().rows() == [(total,)]
    got = pl.scan_ndjson(path, schema_overrides={"a": pl.Float64}).filter(pl.col("a") > 1).collect()
    assert got.rows() == [(1.5,)]
    for infer in (None, late_line, 400_000):
        found = pl.scan_ndjson(path, infer_schema_length=infer).filter(pl.col("a") > 1).collect()
        assert found.schema == {"a": pl.Float64}
        assert found.rows() == [(1.5,)]


def test_a_late_key_and_type_in_a_json_array(tmp_path):
    rows = '{"a":1},' * (300_000 - 1) + '{"a":2,"b":3}'
    key_path = tmp_path / "key.json"
    key_path.write_text("[" + rows + "]", encoding="utf-8")
    with pytest.raises(pl.ParseError) as caught:
        pl.scan_json(key_path).select("a").collect()
    message = str(caught.value)
    assert "key.json, line 1 (object 300000):" in message
    assert 'the key "b" is not among the columns' in message
    assert pl.scan_json(key_path, schema_overrides={"b": pl.Int64}).filter(pl.col("b").is_not_null()).collect().rows() == [(2, 3)]
    assert pl.scan_json(key_path, infer_schema_length=None).filter(pl.col("b").is_not_null()).collect().rows() == [(2, 3)]
    type_path = tmp_path / "type.json"
    type_path.write_text("[" + '{"a":1},' * (300_000 - 1) + '{"a":1.5}]', encoding="utf-8")
    with pytest.raises(pl.ParseError) as caught:
        pl.scan_json(type_path).collect()
    message = str(caught.value)
    assert "type.json, line 1 (object 300000), column \"a\":" in message and 'the type that samples of the file showed' in message
    assert pl.scan_json(type_path, schema_overrides={"a": pl.Float64}).filter(pl.col("a") > 1).collect().rows() == [(1.5,)]
    assert pl.scan_json(type_path, infer_schema_length=None).filter(pl.col("a") > 1).collect().rows() == [(1.5,)]


@pytest.mark.parametrize("length", [None, 1, 2, 100, 1000, 300_000])
def test_infer_schema_length_accepts_none_and_positive_ints(length, tmp_path):
    path = tmp_path / "x.ndjson"
    path.write_text('{"a": 1}\n{"a": 2, "b": "x"}\n', encoding="utf-8")
    got = pl.scan_ndjson(path, infer_schema_length=length).collect()
    assert got.schema == {"a": pl.Int64, "b": pl.String}
    assert got.rows() == [(1, None), (2, "x")]


@pytest.mark.parametrize("length, error", [(True, TypeError), (False, TypeError), (1.0, TypeError), ("100", TypeError),
                                           ([100], TypeError), (0, ValueError), (-1, ValueError), (-100, ValueError)])
def test_infer_schema_length_refuses_other_values(length, error):
    for scan in (pl.scan_ndjson, pl.scan_json):
        with pytest.raises(error):
            scan(b'{"a": 1}\n', infer_schema_length=length)


@pytest.mark.parametrize("name, empty", [("ndjson", b""), ("ndjson", b"\n \t\r\n"), ("json", b""), ("json", b" \n\t\r\n"),
                                         ("json", b"[]"), ("json", b" \n [ ] \n")])
def test_an_empty_file_alone_has_no_columns_to_read(tmp_path, name, empty):
    path = tmp_path / ("x.json" if name == "json" else "x.ndjson")
    path.write_bytes(empty)
    scan = pl.scan_json if name == "json" else pl.scan_ndjson
    with pytest.raises(pl.ParseError) as caught:
        scan(path).collect()
    assert str(caught.value) == (
        f'{path} has no rows, so nothing tells its columns\n  schema_overrides={{"id": pl.Int64}} names them'
    )


@pytest.mark.parametrize("name, empty", [("ndjson", b""), ("ndjson", b"\n \t\r\n"), ("json", b""), ("json", b"[]")])
def test_an_empty_file_with_an_override_has_columns_and_no_rows(tmp_path, name, empty):
    path = tmp_path / ("x.json" if name == "json" else "x.ndjson")
    path.write_bytes(empty)
    scan = pl.scan_json if name == "json" else pl.scan_ndjson
    got = scan(path, schema_overrides={"id": pl.Int64}).collect()
    assert got.schema == {"id": pl.Int64}
    assert got.rows() == []


def test_empty_files_in_a_set_keep_the_other_files_columns(tmp_path):
    for ext, scan, empty in (("ndjson", pl.scan_ndjson, b""), ("json", pl.scan_json, b"[]")):
        good = tmp_path / f"good.{ext}"
        good.write_text('{"a": 1, "b": "x"}\n' if ext == "ndjson" else '[{"a": 1, "b": "x"}]', encoding="utf-8")
        blank = tmp_path / f"blank.{ext}"
        blank.write_bytes(empty)
        second_empty = tmp_path / f"with.{ext}"
        second_empty.write_bytes(b"" if ext == "ndjson" else b"[]")
        for files in ([blank, good], [good, blank], [blank, good, second_empty]):
            got = scan(files).collect()
            assert got.schema == {"a": pl.Int64, "b": pl.String}
            assert got.rows() == [(1, "x")]


def test_many_files_unite_their_keys_types_and_orders(tmp_path):
    texts = {
        "a": '{"a": 1, "b": "x"}\n{"a": 2}\n',
        "b": '{"c": 2.5, "a": 1.5, "b": true}\n',
        "c": "",
        "d": '{"a": null, "b": null}\n{}\n',
        "e": '{"b": "y", "e": 5}\n' * 5000,
    }
    paths = []
    for name, text in texts.items():
        path = tmp_path / f"{name}.ndjson"
        path.write_text(text, encoding="utf-8")
        paths.append(path)
    types, rows = expected("".join(texts.values()))
    assert list(types) == ["a", "b", "c", "e"]
    assert types == {"a": "Float64", "b": "String", "c": "Float64", "e": "Int64"}
    held = [path.read_bytes() for path in paths]
    for files in (paths, tuple(paths), list(map(str, paths)), held, [held[0], paths[1], held[2], paths[3], held[4]]):
        got = pl.scan_ndjson(files).collect()
        check_document(got, types, rows)


def test_many_json_files_unite_their_keys_types_and_orders(tmp_path):
    texts = {
        "a": '[{"a": 1, "b": "x"}, {"a": 2}]',
        "b": '{"c": 2.5, "a": 1.5, "b": true}',
        "c": "[]",
        "d": '[{"a": null, "b": null}, {}]',
        "e": "[" + ", ".join('{"b": "y", "e": 5}' for _ in range(2000)) + "]",
    }
    paths = []
    for name, text in texts.items():
        path = tmp_path / f"{name}.json"
        path.write_text(text, encoding="utf-8")
        paths.append(path)
    types = {"a": "Float64", "b": "String", "c": "Float64", "e": "Int64"}
    rows = [(1.0, "x", None, None), (2.0, None, None, None), (1.5, "true", 2.5, None), (None, None, None, None),
            (None, None, None, None)] + [(None, "y", None, 5)] * 2000
    got = pl.scan_json(paths).collect()
    check_document(got, types, rows)


def test_mixed_sources_and_overrides(tmp_path):
    (tmp_path / "one.ndjson").write_text('{"a": 1}\n', encoding="utf-8")
    (tmp_path / "two.ndjson").write_text('{"b": 2}\n{"a": 3}\n', encoding="utf-8")
    got = pl.scan_ndjson([tmp_path / "one.ndjson", tmp_path / "two.ndjson"],
                         schema_overrides={"late": pl.Int64, "a": pl.Float64}).collect()
    assert list(got.schema) == ["a", "b", "late"]
    assert got.schema == {"a": pl.Float64, "b": pl.Int64, "late": pl.Int64}
    assert got.rows() == [(1.0, None, None), (None, 2, None), (3.0, None, None)]


def test_wildcards(tmp_path, monkeypatch):
    for name in ("b.ndjson", "a.ndjson", "c.txt", "[x].ndjson", "deep/er/d.ndjson", "10.ndjson", "9.ndjson"):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text('{"n": "' + name + '"}\n', encoding="utf-8")
    (tmp_path / "folder.ndjson").mkdir()
    monkeypatch.chdir(tmp_path)

    def found(source):
        return pl.scan_ndjson(source).to_dict()["n"]

    assert found("*.ndjson") == ["10.ndjson", "9.ndjson", "[x].ndjson", "a.ndjson", "b.ndjson"]
    assert found(tmp_path / "[ab].ndjson") == ["a.ndjson", "b.ndjson"]
    assert found("?.txt") == ["c.txt"]
    assert found("**/*.ndjson") == ["10.ndjson", "9.ndjson", "[x].ndjson", "a.ndjson", "b.ndjson", "deep/er/d.ndjson"]
    assert found("[x].ndjson") == ["[x].ndjson"]
    assert found(["b.ndjson", "[a].ndjson", b'{"n": "held"}\n']) == ["b.ndjson", "a.ndjson", "held"]
    with pytest.raises(FileNotFoundError) as caught:
        pl.scan_ndjson("*.json")
    assert caught.value.filename == "*.json"
    with pytest.raises(IsADirectoryError):
        pl.scan_ndjson("folder.ndjson").collect()


@pytest.mark.parametrize("wrap", [bytes, bytearray, memoryview, io.BytesIO])
def test_files_in_memory(wrap):
    nd = b'{"a": 1, "b": "x"}\n{"a": 2, "b": "y"}\n'
    js = b'[{"a": 1, "b": "x"}, {"a": 2, "b": "y"}]'
    for scan, data in ((pl.scan_ndjson, nd), (pl.scan_json, js)):
        got = scan(wrap(data)).collect()
        assert got.rows() == [(1, "x"), (2, "y")]


def test_open_files_and_string_io(tmp_path):
    nd_path = tmp_path / "x.ndjson"
    nd_path.write_text('{"a": 1, "s": "é"}\n', encoding="utf-8")
    js_path = tmp_path / "x.json"
    js_path.write_text('[{"a": 1, "s": "é"}]', encoding="utf-8")
    with open(nd_path, encoding="utf-8") as text:
        assert pl.scan_ndjson(text).collect().rows() == [(1, "é")]
    with open(nd_path, "rb") as raw:
        assert pl.scan_ndjson(raw).collect().rows() == [(1, "é")]
    with open(js_path, encoding="utf-8") as text:
        assert pl.scan_json(text).collect().rows() == [(1, "é")]
    with open(js_path, "rb") as raw:
        assert pl.scan_json(raw).collect().rows() == [(1, "é")]
    with open(nd_path, encoding="utf-8") as one, open(nd_path, "rb") as two:
        assert pl.scan_ndjson([one, two]).collect().rows() == [(1, "é"), (1, "é")]
    assert pl.scan_ndjson(io.StringIO('{"a": 1}\n')).collect().rows() == [(1,)]
    assert pl.scan_json(io.StringIO('[{"a": 1}]')).collect().rows() == [(1,)]


@pytest.mark.parametrize("source, error, says", [
    ([], ValueError, "empty list"),
    (5, TypeError, "a path, the bytes of a file, an open file, or a list of these"),
    ([["a"]], TypeError, "not a list"),
    (["a\0b"], ValueError, "null byte"),
    ("s3://bucket/key.ndjson", pl.UnsupportedError, "files of this machine"),
])
def test_what_is_not_a_file(source, error, says):
    for scan in (pl.scan_ndjson, pl.scan_json):
        with pytest.raises(error, match=says):
            scan(source)


def test_read_aliases_are_lazy_and_single_objects_are_one_row():
    assert pl.read_ndjson(b'{"a": 1}\n').collect().rows() == [(1,)]
    assert pl.read_json(b'[{"a": 1}]').collect().rows() == [(1,)]
    assert pl.read_json(b'{"a": 1}').collect().rows() == [(1,)]
    assert "ndjson" in pl.read_ndjson(b'{"a": 1}\n').explain()


UNIT = 2**21


def esc_json(text):
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'


def normal_row(i):
    s = f'line1\nline2\\end"{i} [{{'     # brackets in a string that nothing closes, which the depth of a unit mustn't count
    t = "q" * 500 if i % 1000 == 0 else "abcdefghijklmnopqrstuvwxyz0123456789" + str(i)
    v = f"[{i},{i+1}]"
    return s, t, v


def object_bytes(i, s, t, v):
    return b'{"i":' + str(i).encode() + b',"s":' + esc_json(s).encode() + b',"t":' + esc_json(t).encode() + b',"v":' + v.encode() + b"}"


def special_row(i, case, target):
    t = "q" * 500 if i % 1000 == 0 else "abcdefghijklmnopqrstuvwxyz0123456789" + str(i)
    v = f"[{i},{i+1}]"
    p = b'{"i":' + str(i).encode()
    tail = b',"t":' + esc_json(t).encode() + b',"v":' + v.encode() + b"}"
    if case < 5:
        n = case + 1
        pre = p + b',"s":"line '
        run = b"\\" * n
        obj = pre + run + b'n rest"' + tail
        s = "line " + "\\" * (n // 2) + ("\n" if n % 2 else "n") + " rest"
        return obj, len(pre), target - n // 2, s, t, v
    if case == 5:
        s = f"quote {i}"
        pre = p + b',"s":"' + s.encode()
        return pre + b'"' + tail, len(pre), target, s, t, v
    if case == 6:
        s = normal_row(i)[0]
        pre = p + b',"s":' + esc_json(s).encode() + b',"t":' + esc_json(t).encode() + b',"v":'
        return pre + v.encode() + b"}", len(pre), target, s, t, v
    ch = "👍"
    s = f"multi {ch} end"
    pre = p + b',"s":"multi '
    obj = pre + ch.encode() + b' end"' + tail
    return obj, len(pre), target - 1, s, t, v


def make_large(kind, count=200_000):
    buf = bytearray(b"[" if kind == "json" else b"")
    ids, ss, ts, vs = [], [], [], []
    target, case = UNIT, 0
    for i in range(count):
        sep = b"," if kind == "json" and i > 0 else b""
        prefix = len(buf) + len(sep)
        if prefix + 5000 >= target:
            obj, start, desired, s, t, v = special_row(i, case % 8, target)
            pad = desired - (prefix + start)
            assert pad >= 0
            buf.extend(sep)
            buf.extend(b" " * pad)
            buf.extend(obj)
            case += 1
            target += UNIT
        else:
            s, t, v = normal_row(i)
            buf.extend(sep)
            buf.extend(object_bytes(i, s, t, v))
        if kind == "ndjson":
            buf.extend(b"\n")
        ids.append(i)
        ss.append(s)
        ts.append(t)
        vs.append(v)
    if kind == "json":
        buf.extend(b"]")
    assert case >= 8
    return bytes(buf), ids, ss, ts, vs


@pytest.mark.parametrize("kind", ["ndjson", "json"])
def test_large_documents_with_tokens_across_unit_bounds(tmp_path, kind):
    data, ids, ss, ts, vs = make_large(kind)
    assert len(data) > 8 * UNIT
    path = tmp_path / ("x.json" if kind == "json" else "x.ndjson")
    path.write_bytes(data)
    got = (pl.scan_json if kind == "json" else pl.scan_ndjson)(path).collect()
    assert got.schema == {"i": pl.Int64, "s": pl.String, "t": pl.String, "v": pl.String}
    table = to_table(got)
    assert table["i"].to_pylist() == ids
    assert table["s"].to_pylist() == ss
    assert table["t"].to_pylist() == ts
    assert table["v"].to_pylist() == vs


@pytest.mark.parametrize("kind", ["ndjson", "json"])
def test_one_row_of_five_megabytes(tmp_path, kind):
    content = "x" * 5_000_000
    if kind == "ndjson":
        path = tmp_path / "x.ndjson"
        path.write_text('{"a":"' + content + '"}\n', encoding="utf-8")
        got = pl.scan_ndjson(path).collect()
    else:
        path = tmp_path / "x.json"
        path.write_text('[{"a":"' + content + '"}]', encoding="utf-8")
        got = pl.scan_json(path).collect()
    assert got.schema == {"a": pl.String}
    assert got.rows() == [(content,)]


def _truncated_array(size):
    """`[` and seven spaces, then `{"x":1},` until `size` bytes, so the last byte is a comma."""
    data = bytearray(b"[" + b" " * 7)
    chunk = b'{"x":1},'
    while len(data) < size:
        data.extend(chunk)
    return bytes(data[:size])


@pytest.mark.parametrize("size", [UNIT, 2 * UNIT])
@pytest.mark.parametrize("infer", [100, None])
def test_a_truncated_json_array_at_a_unit_boundary_is_an_error(tmp_path, size, infer):
    data = _truncated_array(size)
    assert data[-1:] == b"," and len(data) == size
    path = tmp_path / "cut.json"
    path.write_bytes(data)
    with pytest.raises(pl.ParseError, match="not closed"):
        pl.scan_json(path, infer_schema_length=infer).select(pl.col("x").sum(), pl.len()).collect()


@pytest.mark.parametrize("infer", [100, None])
def test_a_json_file_whose_last_byte_is_an_opening_bracket_is_an_error(tmp_path, infer):
    path = tmp_path / "bracket.json"
    path.write_bytes(b" " * (UNIT - 1) + b"[")
    with pytest.raises(pl.ParseError, match="not closed"):
        pl.scan_json(path, infer_schema_length=infer).collect()


def test_a_json_array_that_ends_on_a_unit_is_read(tmp_path):
    obj = b'{"x":1}'
    data = bytearray(b"[")
    data.extend(b" " * (UNIT - 1 - len(obj) - 1))
    data.extend(obj)
    data.append(ord("]"))
    assert len(data) == UNIT
    path = tmp_path / "exact.json"
    path.write_bytes(data)
    assert pl.scan_json(path).select(pl.col("x").sum(), pl.len()).collect().rows() == [(1, 1)]


def test_a_large_json_object_with_a_trailing_newline(tmp_path):
    content = "x" * 9_000_000
    path = tmp_path / "geo.json"
    path.write_text('{"a":"' + content + '"}\n', encoding="utf-8")
    got = pl.scan_json(path).collect()
    assert got.rows() == [(content,)]
    path.write_text('{"a":"' + content + '"}', encoding="utf-8")
    assert pl.scan_json(path).collect().rows() == [(content,)]


def test_a_json_array_whose_sample_crosses_eight_mebibytes(tmp_path):
    row = '{"a":"' + "y" * 200_000 + '"}'
    path = tmp_path / "wide.json"
    path.write_text("[" + ",".join([row] * 42) + "]\n", encoding="utf-8")
    got = pl.scan_json(path).collect()
    assert got.height == 42 and got.schema == {"a": pl.String}


def test_the_same_result_for_any_number_of_threads(tmp_path):
    objects = []
    for i in range(120_000):
        objects.append(f'{{"k":{i % 50},"x":{(i % 97) / 4},"s":"line\\n{i}"}}')
    nd_path = tmp_path / "big.ndjson"
    js_path = tmp_path / "big.json"
    nd_path.write_text("\n".join(objects) + "\n", encoding="utf-8")
    js_path.write_text("[" + ",".join(objects) + "]", encoding="utf-8")
    code = """
import sys
sys.path.insert(0, sys.argv[1])
from harness import import_platelet
pl = import_platelet()
for path, scan in ((sys.argv[2], pl.scan_ndjson), (sys.argv[3], pl.scan_json)):
    got = scan(path).group_by("k").agg(pl.col("x").sum(), pl.len()).sort("k").collect()
    got.write_csv(sys.argv[4])
    with open(sys.argv[4], "rb") as f:
        sys.stdout.buffer.write(f.read())
"""
    runs = [subprocess.run([sys.executable, "-c", code, os.path.dirname(__file__), str(nd_path), str(js_path),
                            str(tmp_path / f"{n}.csv")], capture_output=True, env={**os.environ, "BLOOD_THREADS": n})
            for n in ("1", "3", "10")]
    assert all(run.returncode == 0 for run in runs), runs[0].stderr
    assert len(runs[0].stdout) > 1000
    assert len({run.stdout for run in runs}) == 1


def query_frame(text):
    types, rows = expected(text)
    names = list(types)
    return pl.DataFrame({name: [row[i] for row in rows] for i, name in enumerate(names)},
                        schema={name: TYPES[types[name]] for name in names})


@pytest.fixture(scope="module")
def query_files(tmp_path_factory):
    folder = tmp_path_factory.mktemp("query")
    left, right = [], []
    for i in range(1200):
        s = None if i % 13 == 0 else f"text {i % 20}" + ("\nline" if i % 5 == 0 else "") + ('"q' if i % 17 == 0 else "")
        left.append({"id": i, "k": i % 7, "x": None if i % 11 == 0 else ((i * 37) % 101) / 4,
                     "s": s, "flag": None if i % 19 == 0 else bool(i % 2)})
    for i in range(0, 1200, 2):
        right.append({"id": i, "tag": f"tag {i % 9}", "y": i % 23})
    files = {}
    for kind, ext in (("ndjson", "ndjson"), ("json", "json")):
        if kind == "ndjson":
            lt = "".join(json.dumps(row, separators=(",", ":")) + "\n" for row in left)
            rt = "".join(json.dumps(row, separators=(",", ":")) + "\n" for row in right)
        else:
            lt = json.dumps(left, separators=(",", ":"))
            rt = json.dumps(right, separators=(",", ":"))
        lp, rp = folder / f"left.{ext}", folder / f"right.{ext}"
        lp.write_text(lt, encoding="utf-8")
        rp.write_text(rt, encoding="utf-8")
        files[kind] = (lp, rp)
        if kind == "ndjson":
            files["left"] = query_frame(lt)
            files["right"] = query_frame(rt)
    return files


QUERIES = {
    "filter": lambda f: f.filter(pl.col("k") == 3).select("id", "x", "s", "flag"),
    "one column": lambda f: f.select("s"),
    "len": lambda f: f.select(pl.len()),
    "group_by": lambda f: f.group_by("k").agg(pl.len(), pl.col("x").sum()).sort("k"),
    "head": lambda f: f.head(23),
}


@pytest.mark.parametrize("kind", ["ndjson", "json"])
@pytest.mark.parametrize("name", list(QUERIES))
def test_queries_on_scans_match_the_parsed_frame(query_files, kind, name):
    left_path, _ = query_files[kind]
    scan = pl.scan_json if kind == "json" else pl.scan_ndjson
    got = QUERIES[name](scan(left_path)).collect()
    want = QUERIES[name](query_files["left"]).collect()
    compare(to_table(want), to_table(got))


@pytest.mark.parametrize("kind", ["ndjson", "json"])
def test_a_join_of_two_scans_matches_the_parsed_frames(query_files, kind):
    left_path, right_path = query_files[kind]
    scan = pl.scan_json if kind == "json" else pl.scan_ndjson
    got = scan(left_path).filter(pl.col("k") < 5).join(scan(right_path), on="id").sort("id").collect()
    want = query_files["left"].filter(pl.col("k") < 5).join(query_files["right"], on="id").sort("id").collect()
    compare(to_table(want), to_table(got))


@pytest.mark.parametrize("kind", ["ndjson", "json"])
def test_write_parquet_round_trip_of_a_json_query(query_files, tmp_path, kind):
    left_path, _ = query_files[kind]
    scan = pl.scan_json if kind == "json" else pl.scan_ndjson
    out = tmp_path / "out.parquet"
    scan(left_path).filter(pl.col("k") == 2).select("id", "x", "s").write_parquet(out)
    got = pl.read_parquet(out).collect()
    want = query_files["left"].filter(pl.col("k") == 2).select("id", "x", "s").collect()
    compare(to_table(want), to_table(got))


PIECES = [b"{", b"}", b"[", b"]", b",", b":", b'"', b"\\", b"\n", b"\r\n", b" ", b"\t", b"1", b"-2", b"0",
          b"1.5", b"e5", b"true", b"false", b"null", b'"a"', b'"b"', b'"\\n"', b'"\\u00e9"', b'"\\\\"', b'{"a":',
          b'{"a": 1}', b'{"a": 1}\n', b'{"a": "x"}\n', b'{"a": [1, 2]}\n', b"[]", b"{}", b"\xff", b"\x00",
          b"\xc3\xa9", b'"\xe6\x97\xa5"', b"NaN", b"Infinity", b"01", b"\xef\xbb\xbf"]

FUZZ = """
import random, sys
sys.path.insert(0, sys.argv[1])
from harness import import_platelet
pl = import_platelet()
from compare import to_table
from test_json import PIECES
rng = random.Random(int(sys.argv[2]))
path = sys.argv[3]
read = 0
ROWS = [b'{"a": 1}', b'{"a": 2, "b": "x"}', b'{"a": true, "b": "y"}', b'{"a": [1, 2], "b": null}']
for _ in range(int(sys.argv[4])):
    mode = rng.random()
    if mode < 0.35:
        content = b"".join(rng.choices(PIECES, k=rng.randrange(1, 35)))
    else:
        rows = [rng.choice(ROWS) for _ in range(rng.randrange(1, 8))]
        if rng.random() < 0.5:
            content = b"\\n".join(rows) + (b"\\n" if rng.random() < 0.8 else b"")
        else:
            content = b"[" + b", ".join(rows) + b"]"
        if mode > 0.8:
            at = rng.randrange(len(content) + 1)
            content = content[:at] + rng.choice(PIECES) + content[at:]
    with open(path, "wb") as f:
        f.write(content)
    for scan in (pl.scan_ndjson, pl.scan_json):
        try:
            got = to_table(scan(path).collect())
        except pl.EngineError:
            raise
        except pl.PlateletError:
            continue
        read += 1
print(read)
"""


def test_any_bytes_give_a_frame_or_a_typed_error(tmp_path):
    runs = [subprocess.Popen([sys.executable, "-c", FUZZ, os.path.dirname(__file__), str(seed),
                              str(tmp_path / f"{seed}.json"), "1200"],
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) for seed in range(3)]
    for run in runs:
        out, err = run.communicate()
        assert run.returncode == 0, err
        assert int(out) > 100


@pytest.mark.parametrize("kind", ["ndjson", "json"])
def test_white_space_before_a_colon(tmp_path, kind):
    """Rows after the first are matched against its keys, which a space before the colon must not defeat."""
    rows = ['{"a":1,"b":2}', '{"a" :3,"b"\t:4}', '{"a"  : 5 ,"b" \t : 6}', '{"b" :7,"a" :8}']
    text = "\n".join(rows) + "\n" if kind == "ndjson" else "[" + ",".join(rows) + "]"
    check_text(tmp_path, text, {"a": "Int64", "b": "Int64"}, [(1, 2), (3, 4), (5, 6), (8, 7)],
               scan=pl.scan_ndjson if kind == "ndjson" else pl.scan_json, name=f"x.{kind}")


@pytest.mark.parametrize("length", [100, None])
def test_wide_rows(tmp_path, length):
    """More values than a batch holds, so that batches have few rows."""
    lines = [json.dumps({f"k{j}": i * j for j in range(2000) if (i + j) % 7 or i < 2}) for i in range(1500)]
    path = tmp_path / "x.ndjson"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    got = pl.scan_ndjson(path, infer_schema_length=length).select("k0", "k3", "k1999").collect()
    want = [tuple(i * j if (i + j) % 7 or i < 2 else None for j in (0, 3, 1999)) for i in range(1500)]
    assert got.rows() == want
    assert len(pl.scan_ndjson(path, infer_schema_length=length).collect().columns) == 2000


def test_long_and_short_rows_take_turns(tmp_path):
    values = [("x" * 400_000 if i % 5 == 0 else str(i)) for i in range(60)]
    text = "".join(f'{{"i":{i},"s":"{v}"}}\n' for i, v in enumerate(values))
    check_text(tmp_path, text, {"i": "Int64", "s": "String"}, list(enumerate(values)))


@pytest.mark.parametrize("kind", ["ndjson", "json"])
def test_a_file_that_changed_after_it_was_scanned(tmp_path, kind):
    path = tmp_path / f"x.{kind}"

    def write(*rows):
        path.write_text("".join(r + "\n" for r in rows) if kind == "ndjson" else "[" + ",".join(rows) + "]", encoding="utf-8")

    write('{"a": 1, "b": "x"}')
    frame = (pl.scan_ndjson if kind == "ndjson" else pl.scan_json)(path)
    write('{"a": 2}', '{"a": 3}')
    assert frame.collect().rows() == [(2, None), (3, None)]
    write()
    assert frame.collect().rows() == []
    for row, says in (('{"a": 1, "c": 2}', 'the key "c"'), ('{"a": "y"}', "is not an Int64")):
        write(row)
        with pytest.raises(pl.ParseError, match=says):
            frame.collect()


def test_many_files_with_few_descriptors(tmp_path):
    for i in range(100):
        (tmp_path / f"{i:03}.ndjson").write_text(f'{{"a": {i}, "k{i % 3}": 1}}\n', encoding="utf-8")
        (tmp_path / f"{i:03}.json").write_text(f'[{{"a": {i}, "k{i % 3}": 1}}]', encoding="utf-8")
    code = """
import os, sys
sys.path.insert(0, sys.argv[1])
from harness import import_platelet
pl = import_platelet()
def limit():  # Windows has no limit on open files to set, and no folder that lists them
    if sys.platform != "win32":
        import resource
        resource.setrlimit(resource.RLIMIT_NOFILE, (100, 100))
def descriptors():
    return 0 if sys.platform == "win32" else len(os.listdir("/dev/fd"))
limit()
before = descriptors()
for scan, ending in ((pl.scan_ndjson, "ndjson"), (pl.scan_json, "json")):
    for length in (100, None):
        f = scan([sys.argv[2] + "/*." + ending] * 2, infer_schema_length=length)
        assert f.columns == ["a", "k0", "k1", "k2"], f.columns
        assert f.select(pl.len(), pl.col("a").sum(), pl.col("k2").sum()).rows() == [(200, 9900, 66)]
    assert pl.schema_diff(sys.argv[2] + "/*." + ending).height == 6
assert descriptors() == before
"""
    run = subprocess.run([sys.executable, "-c", code, os.path.dirname(__file__), str(tmp_path)], capture_output=True, text=True)
    assert run.returncode == 0, run.stderr


@pytest.mark.parametrize("kind", ["ndjson", "json"])
def test_schema_diff(tmp_path, kind):
    texts = [['{"x": 1, "y": null}'], ['{"x": 1.5, "y": "s"}'], ['{"y": "t", "z": true}']]
    paths = []
    for name, rows in zip("abc", texts):
        path = tmp_path / f"{name}.{kind}"
        path.write_text("\n".join(rows) if kind == "ndjson" else "[" + ",".join(rows) + "]", encoding="utf-8")
        paths.append(path)
    a, b, c = map(str, paths)
    assert pl.schema_diff(paths).rows() == [
        ("x", "Int64", "Float64", 1, a), ("x", "Float64", "Float64", 1, b), ("x", None, "Float64", 1, c),
        ("y", "Null", "String", 1, a), ("y", "String", "String", 2, f"{b}, {c}"),
        ("z", None, "Boolean", 2, f"{a}, {b}"), ("z", "Boolean", "Boolean", 1, c)]
    given = pl.schema_diff([p.read_bytes() for p in paths], format=kind, schema_overrides={"x": pl.Float64}, infer_schema_length=None)
    assert [row[1] for row in given.rows() if row[0] == "x"] == ["Float64", None]
    assert pl.schema_diff(a).height == 0
    with pytest.raises(TypeError, match="'separator'"):
        pl.schema_diff(a, separator=",")
    with pytest.raises(ValueError, match="one format"):
        pl.schema_diff([a, tmp_path / "other.csv"])


def test_schema_diff_knows_the_jsonl_ending(tmp_path):
    (tmp_path / "a.jsonl").write_text('{"a": 1}\n', encoding="utf-8")
    (tmp_path / "b.NDJSON").write_text('{"b": 1}\n', encoding="utf-8")
    assert pl.schema_diff([tmp_path / "a.jsonl", tmp_path / "b.NDJSON"]).height == 4


def test_a_contract_judges_the_types_that_the_scan_has(tmp_path):
    path = tmp_path / "x.ndjson"
    path.write_text('{"id": 1, "name": "a"}\n{"id": 2, "name": null}\n{"id": -3, "name": "c"}\n', encoding="utf-8")
    contract = pl.Contract({"id": pl.Int64, "name": pl.String}, errors={"id must be positive": pl.col("id") > 0})
    assert pl.scan_ndjson(path).check(contract).to_dict()["_errors"] == [None, "name must not be null", "id must be positive"]
    good, rejected, told = pl.scan_ndjson(path).split(contract)
    assert good.rows() == [(1, "a")] and rejected.height == 2 and told["rejected"] == 2
    with pytest.raises(pl.TypeMismatchError, match='column "id" is Int64, not Float64') as caught:
        pl.scan_ndjson(path).check(pl.Contract({"id": pl.Float64}))
    assert "CSV" not in str(caught.value)


def test_explain_names_the_source(tmp_path):
    for kind, scan, text in (("ndjson", pl.scan_ndjson, '{"a": 1, "b": 2}\n'), ("json", pl.scan_json, '[{"a": 1, "b": 2}]')):
        path = tmp_path / f"x.{kind}"
        path.write_text(text, encoding="utf-8")
        assert scan(path).select("b").explain().splitlines()[0] == f"scan_{kind} {path}: 1 of 2 columns (b)"


def test_floats_are_rounded_as_python_rounds_them(tmp_path):
    """Around the limit of the digits and powers of ten that are exact in a float, where one division stops being right."""
    rng = random.Random(7)
    texts = ["9007199254740993.0", "18014398509481989.5", "0.1000000000000000055511151231257827", "0.00000000000000000000001234"]
    for _ in range(3000):
        digits = str(rng.randrange(1, 10 ** rng.randrange(12, 22)))
        point = rng.randrange(1, len(digits))
        texts.append(rng.choice(["", "-"]) + digits[:point] + "." + digits[point:])
    path = tmp_path / "x.ndjson"
    path.write_text("".join(f'{{"a": {t}}}\n' for t in texts), encoding="utf-8")
    assert pl.scan_ndjson(path).collect().to_dict()["a"] == [float(t) for t in texts]
