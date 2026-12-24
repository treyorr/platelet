# What packages may use of each other

`needs`: `F` = `{ std.sys.Fs }`, `T` = `{ std.tasks.Tasks }`, `C` = `{ base.Caller }`. `!` = `fails { base.Error }`. Types without a package are from `base`.

## base

```
enum Type { Boolean Int8 Int16 Int32 Int64 UInt8 UInt16 UInt32 UInt64 Float32 Float64 String Date Datetime Duration Other }
enum Kind { Int UInt Float Text }                       how values of a type look in flight
const TYPES: [Type; 16]                                 by number
Type.number() -> u64   .name() -> str   .width() -> u64   .kind() -> Kind       width: bytes at rest, 0 for Boolean
struct Field { name: str, ty: Type, note: str }         note: time zone of a Datetime, or what an Other is
Field.of(name, ty) -> Field   Field.shown() -> str      shown: the type as errors write it
check_names(fields: [Field], place: str) needs C !            refuses duplicates
enum Literal { Null Bool(bool) Int(i64) Huge(str) Float(f64) Text(str) Bytes(Vec<u8>) Date(i64) Datetime{us, zone} Duration(i64) Other(str) }
enum Compare { Eq Ne Lt Le Gt Ge }
struct Bound { column: u64, op: Compare, value: Literal }                       every row of the result satisfies it

struct Error { class: str, text: str, errno: i32 = 0, path: Vec<u8> = [] }       class: a Python class in _errors.py
os_error(errno, path: [u8]) -> Error                    Python makes the text
stopped() -> Error                                      after Caller.stopped()
unsupported(text) -> Error   mismatch(text) -> Error   broken(text) -> Error    broken: our own bug

struct Column { ty, rows, nulls, data: Vec<u8>, heap: Vec<u8>, valid: Vec<u8> }  at rest, in Arrow's layout
struct Block { rows, cols: Vec<Column> }   struct Table { fields: Vec<Field>, blocks: Vec<Block> }
Column.new(ty) -> Column                                empty, to append to
Column.sized(ty, rows) -> Column                        zeros or empty strings, to put into
Column.append(mut c, l: Lane, mut r: Register)          the rows of a lane that count; r is scratch
Column.put(mut c, xs: [u64], at: [u32])                 values in flight to rows `at`, narrowed; not text
Column.put_word(mut c, at, x)                           one value, 8-byte types only
Column.put_text(mut c, at, v: View, from: [u8])         one text, copied out of the heap `from`
Column.put_view(mut c, at, v: View)                     one text that is in c.heap already
Column.set_null(mut c, at)                              after the put, once per row
struct ColumnView { ty, rows, data: [u8], heap: [u8], valid: [u8], shift }       borrowed, ours or foreign
struct TableView { width, rows: Vec<u64>, cols: Vec<ColumnView> }                columns block by block
Column.view() -> ColumnView   Table.view() -> TableView

const BATCH = 16384   const ROOM = BATCH + 64           ROOM: what a buffer needs to take a batch from `compact`
struct Lane { ty, rows, kept, sel: [u64], valid: [u64], held: Held, width, bytes: [u8], words: [u64], views: [View], heap: [u8], codes: [u32], dict: u64 }
enum Held { Plain Words Views Bits Codes }              one column of a batch, not decoded yet
Lane.load(mut r: Register)                              the rows that count, dense and widened, with null flags
Lane.load_nulls(mut r)   Lane.load_codes(mut r)         only the null flags; only the codes
struct Register { rows, words, views, codes, heap, valid, nulls: bool }          buffers in flight, reused
Register.new() -> Register   .flags() -> [u64]          flags: empty when nothing is null
Register.lane(ty) -> Lane                               the values in words or views
Register.bits() -> Lane                                 the bitmap in words, as Booleans
Register.plain(ty, width, bytes, heap) -> Lane          values at rest elsewhere, with r's rows and null flags
Register.coded(ty, words, views, heap, dict) -> Lane    r's codes into a dictionary; a new dictionary, a new dict > 0

open_file(path: [u8]) -> i32 needs F !                  a number that is valid until close_file(fd)
file_size(fd) -> u64 needs F fails { Refused }
read_file(fd, at, n, mut to: Bytes) -> u64 needs F fails { Refused }             appends; fewer than n only at the end
struct Refused { errno: i32 }   show_path(path: [u8]) -> str                     for os_error; for messages
NewFile.create(path: [u8]) -> NewFile needs F !         linear; written beside the file it will replace
NewFile.write(f, bytes: [u8]) needs F !                 then one of the two:
NewFile.place(move f) needs F !   NewFile.drop(move f) needs F
push_float(mut to: Bytes, x, small: bool, mut raw: str)                          as Polars writes numbers; small: a Float32
push_date(mut to, day: i64)   push_time(mut to, us: i64, between: u8)            2024-01-02, and with 03:04:05.000000 after `between`

words(n) -> u64   low_bits(n) -> u64   count_bits(bits) -> u64   set_bits(mut bits, from, n)
has(bits: [u64], i) -> bool                             true for an empty bitmap
read_bits(src: [u8], from, n, mut out: [u64]) -> u64    bitmap at rest to one that starts at bit 0; answers how many are set
append_bits(mut to: Vec<u8>, at, bits: [u64], n)        and back
compact<T, R: Rows<T>>(src: R, n, sel: [u64], mut out: [T]) -> u64               the selected rows; out has 64 to spare
compact_bits(bits, n, sel, mut out) -> u64              the selected bits; answers how many are set
gather<T>(dict: [T], codes: [u32], mut out: [T])        dictionary lookup
append<T>(mut v: Vec<T>, xs: [T])   grow<T>(mut v: Vec<T>, n, zero: T)           grow loses the contents
trait Rows<T> { at(r, i) -> T }                         Words Codes Views Bytes8 Bytes16 Signed4 Signed2 Signed1 Plain4 Plain2 Plain1 Float4

struct View { a: u64, b: u64 }   const NO_VIEW INLINE MAX_HEAP SLACK             text, as Arrow's Utf8View
view_at(b: [u8], off, len) -> View                      12 bytes must be readable from off on
view_of_text(s: str) -> (View, Vec<u8>)
View.bytes() -> [u8; 16]                                text of at most INLINE bytes, then zeros
View.len() .at() .hash(heap, seed: Seed) .same(xh, y, yh) .less(xh, y, yh) .keep(from, mut to) -> View   .text(heap) -> str

const UNIT = 262144   struct Unit { group, from, rows }
cut(groups: [u64], edges: [Vec<u64>]) -> Vec<Unit>      rows of each group, and where to cut those above UNIT
even_edges(rows) -> Vec<u64>                            every UNIT rows
struct Seed { a, b }   Seed.of(raw: u64) -> Seed        for hashes of user data; .key() -> std.crypto.SipKey for std.SecureMap
service Caller { seed() -> Seed  stopped() -> bool  listens() -> bool }          ask stopped() before every batch
layer Alone(raw)                                        a Caller for tests
Queue.of(n) -> Queue   .take() -> Option<u64> needs C   .width() -> u64 needs T          numbers for workers; how many to start
Lot.new<T>() -> Lot<T>   .put(q: Queue, i, move r: Result<T, Error>)             what one worker made
in_order<T>(move lots: Vec<Lot<T>>) -> Vec<T> needs C ! by number, or the failure with the lowest number
```

### A source

`TableScan` and `TableCursor` in base, `Scan` and `Cursor` in parquet and csv. `needs F` and `!` only where files are read.

```
Scan.open(path: [u8]) -> Scan needs F !                 reads what the schema needs
Scan.none() -> Scan                                     a scan of nothing
Scan.close(move s) needs F
Scan.fields() -> Vec<Field>
Scan.project(mut s, columns: [u64], bounds: [Bound]) needs F, T, C !             what to read; cuts units; lanes and bounds are numbered by `columns`
Scan.units() -> u64   Scan.rows(unit) -> u64            rows: exact or a guess, but the same on every run
Scan.cursor() -> Cursor                                 one per worker
Cursor.open(mut c, s: Scan, unit)
Cursor.next(mut c, s) -> u64 needs F !                  rows of the next batch, at most BATCH; 0 at the end of the unit
Cursor.load(mut c, s, i) needs F !                      makes lane i ready, once per batch; columns not loaded are passed over
Cursor.lane(c, s, i) -> Lane from { c, s }              all rows of the batch
TableScan.new(t: TableView, columns: [u64]) -> TableScan from { t }             in place of open and project
```

### A sink

```
trait Sink<W, P> {                                      W: what a worker reuses. P: what a unit leaves
    start(s) -> W
    open(s, mut w)                                      a unit begins
    take(s, mut w, lanes: [Lane], n, expected) !        n > 0 rows count in each lane; expected: a guess for the whole unit
    close(s, mut w) -> P !                              the unit ends
}
struct Keep { types: Vec<Type> }                        implements Sink<KeepWorker, Vec<Block>>: a frame
```

What becomes of the parts, in unit order, is a function of the sink's own: `rows.finish`, or `Write.finish`, which writes a file.

```
pour<W, P, S>(t: TableView, sink: S) -> Vec<P> needs T, C !                      the parts of a table that is in memory
```

## parquet

```
Scan   Cursor                                           the source
Codec.of(name: str) -> Codec !                          by Polars' names for compression
Write.new(fields: [Field], codec: Codec) -> Write needs C                        implements Sink<WriteWorker, Vec<Part>>
Write.finish(s, move file: NewFile, move parts: Vec<Vec<Part>>) needs F, T, C !
```

## platelet.csv

```
Scan   Cursor                                           the source, but for two functions:
Scan.open(path: [u8], o: Options) -> Scan needs F, C !  infers the types from samples
Scan.project(mut s, columns: [u64])                     nothing to skip rows by
struct Options { separator: str, has_header: bool, nulls: Vec<str> }             separator: one byte, no quote or newline
Write.new(fields: [Field], separator: str, header: bool) -> Write !              implements Sink<WriteWorker, Vec<u8>>
Write.finish(s, move file: NewFile, move parts: Vec<Vec<u8>>) needs F, C !
```

## rows

```
enum Fold { Rows Count SumI SumF MinI MaxI MinF MaxF }  struct Cell { fold: Fold, source: u64 }   source: a lane
enum Made { Key Cell(u64) Sum(u64) Seen{cell, count} MeanI{cell, count} MeanF{cell, count} }      how an output is made of cells
struct Out { name: str, ty: Type, made: Made }
trait Key                                               u64 and View
Group.new<K: Key>(key: str, lanes: u64, cells: [Cell], move outs: Vec<Out>, input: u64) -> Group<K> needs C
Group<K> implements Sink<GroupWorker<K>, Part<K>>       lane 0 is the key
finish<K>(s: Group<K>, move parts: Vec<Part<K>>) -> Vec<Block> needs T, C !         groups in first-seen order
```

## scalar

Nothing yet. A kernel takes slices or lanes in flight and null flags, and leaves values and null flags in a `Register`.
Rows where it failed go to a bitmap, and `exec` decides whether they count.

## exec

```
scan(source: [u8]) -> Schema needs F, C !                  the schema of a file; source is one node
check(schema: [u8], step: [u8]) -> Vec<u8> needs C !            the schema after a step
frames(plan: [u8]) -> Vec<u64> !                        the handles in a plan
explain(plan: [u8]) -> str needs C !                    how it would run
collect(plan: [u8], given: [Given], cols: [ColumnView]) -> Table needs F, T, C !
struct Given { handle, fields: Vec<Field>, rows: Vec<u64>, at }                  a frame; its columns are cols[at..]
struct Schema { grouped: bool, fields: Vec<Field> }     .encode() -> Vec<u8>   Schema.decode(b: [u8]) -> Schema !
```

The bytes of plans and schemas: `exec/decode.blood`. The names of functions: `exec/functions.blood`.

## _engine, for Python

```
scan(source: bytes) -> bytes   check(schema: bytes, step: bytes) -> bytes   collect(plan: bytes) -> Frame
from_arrow(capsule) -> Frame                            takes an "arrow_array_stream" capsule
from_lists(schema: bytes, columns: list, rows: int) -> Frame                     columns are lists, or bytes of values
explain(plan: bytes) -> str
Frame.handle: int   Frame.schema() -> bytes   Frame.stream() -> capsule   len(Frame)
Frame.values(column, from, n) -> list                   dates, times and durations are whole numbers, both ways
```

## Names in plans

What Python writes and `exec/functions.blood` answers. Arguments are nodes; what follows `;` are options, which are literals.
`x..` repeats. A name that isn't built yet fails with `UnsupportedError`.

```
sources   scan_parquet(; path)   frame(; handle)   scan_csv(; path, separator, has_header, null_values.. )

steps     filter(predicate..)                 select(expr..)                 with_columns(expr..)
          group_by(key.., aggregate..; number of keys)
          sort(key..; descending.., nulls_last..)                            one Bool per key, twice
          unique(column..; keep)              no columns: all of them. keep: first last none
          slice(; offset, length or null)     tail(; n)                      head(n) is slice(0, n)
          drop(column..)                      rename(; old, new, ..)
          concat(plan..)                      rows of this frame, then of the others
          join(plan, left key.., right key..; how, suffix, nulls_equal, validate)
                                              how: inner left full semi anti cross. validate: m:m 1:m m:1 1:1

          write_parquet(; path, compression)                                 the last step, and only in collect does it write;
          write_csv(; path, separator, include_header)                       the frame that comes back has no rows

naming    alias(x; name)
number    add sub mul truediv floordiv mod (x, y)   neg(x)   abs(x)   round(x; decimals)   clip(x, low or null, high or null)
compare   eq ne lt le gt ge (x, y)   is_between(x, low, high; closed)   is_in(x; value..)     closed: both left right none
logic     and or (x, y)   not(x)
missing   is_null(x)   is_not_null(x)   is_nan(x)   fill_null(x, y)   fill_nan(x, y)   coalesce(x..)
choice    when(condition, value, .., otherwise)     as many pairs as there are branches; otherwise is a null value if absent
type      cast(x; type name, strict, time zone or empty)
reduce    len()   count sum mean min max n_unique median first last (x)   std var (x; ddof)   quantile(x; q)
window    over(x, key..)   shift(x, fill or null; n)   cum_sum(x)   rank(x; method, descending)
text      str.contains(x; pattern, literal)   str.starts_with str.ends_with (x; text)
          str.replace str.replace_all (x; pattern, value, literal)   str.slice(x; offset, length or null)
          str.to_lowercase str.to_uppercase str.len_chars (x)   str.strip_chars(x; characters or null)
          str.to_date(x; format or null)
time      dt.year dt.month dt.day dt.hour dt.weekday (x)   dt.truncate(x; every)
```
