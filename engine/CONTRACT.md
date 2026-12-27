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
Column.put_cell(mut c, at, x)                           one value of any type but text, narrowed
Column.put_text(mut c, at, v: View, from: [u8])         one text, copied out of the heap `from`
Column.put_view(mut c, at, v: View)                     one text that is in c.heap already
Column.set_null(mut c, at)                              after the put, once per row
struct ColumnView { ty, rows, data: [u8], words: [u64], views: [View], heap: [u8], valid: [u8], shift }       borrowed, ours or foreign
                                                        words, views: data once more, if ffi could make such a slice; else empty
struct TableView { width, rows: Vec<u64>, cols: Vec<ColumnView> }                columns block by block
Column.view() -> ColumnView   Table.view() -> TableView

const BATCH = 16384   const ROOM = BATCH + 64           ROOM: what a buffer needs to take a batch from `compact`
struct Lane { ty, rows, kept, sel: [u64], valid: [u64], held: Held, width, bytes: [u8], words: [u64], views: [View], heap: [u8], codes: [u32], dict: u64 }
enum Held { Plain Words Views Bits Codes }              one column of a batch, not decoded yet
Lane.load(mut r: Register)                              the rows that count, dense and widened, with null flags
Lane.load_nulls(mut r)   .load_codes(mut r)   .load_bits(mut r)                 only the null flags; the codes; a Boolean as a bitmap
Lane.is_direct_words() -> bool   .is_direct_views()     the values of all rows are in l.words or l.views, and the flags in l.valid: no need to load.
                                                        Whoever then doesn't load must not read the register either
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
create_all(paths: [Vec<u8>]) -> Vec<NewFile> needs F !  all or none
NewFile.write_at(f, at, bytes: [u8]) needs F !          by any number of workers
NewFile.place(move f) needs F !   NewFile.drop(move f) needs F
struct Closed { file: NewFile, done: Result<(), Error> }                         linear; what `Press.finish` leaves, of this package and of parquet
settle(move files: Vec<Closed>, move bad: Option<Error>) needs F !               places all, the last one first, or drops all if anything failed
push_float(mut to: Bytes, x, small: bool, mut raw: str)                          as Polars writes numbers; small: a Float32
push_date(mut to, day: i64)   push_time(mut to, us: i64, between: u8)            2024-01-02, and with 03:04:05.000000 after `between`
day_of(y, m, d) -> i64   month_days(y, m) -> i64        the calendar
iso_date(t: [u8]) -> Option<i64>                        a date as `push_date` writes it
iso_time(t: [u8]) -> Option<Moment>                     ISO 8601. Moment { us, zoned, offset }: as shown, and how far ahead of UTC it says it is
fraction(t: [u8], at) -> Option<(i64, u64)>             up to nine digits of a second, as microseconds, and where they end

words(n) -> u64   low_bits(n) -> u64   count_bits(bits) -> u64   set_bits(mut bits, from, n)
has(bits: [u64], i) -> bool                             true for an empty bitmap
read_bits(src: [u8], from, n, mut out: [u64]) -> u64    bitmap at rest to one that starts at bit 0; answers how many are set
append_bits(mut to: Vec<u8>, at, bits: [u64], n)        and back
compact<T, R: Rows<T>>(src: R, n, sel: [u64], mut out: [T]) -> u64               the selected rows; out has 64 to spare
compact_bits(bits, n, sel, mut out) -> u64              the selected bits; answers how many are set
narrow(mut sel, hits)                                   keeps those of the selected rows whose bit in hits, which has one for each, is set
gather<T>(dict: [T], codes: [u32], mut out: [T])        dictionary lookup
append<T>(mut v: Vec<T>, xs: [T])   grow<T>(mut v: Vec<T>, n, zero: T)           grow loses the contents
trait Rows<T> { at(r, i) -> T }                         Words Codes Views Bytes8 Bytes16 Signed4 Signed2 Signed1 Plain4 Plain2 Plain1 Float4

struct View { a: u64, b: u64 }   const NO_VIEW INLINE MAX_HEAP SLACK             text, as Arrow's Utf8View
view_at(b: [u8], off, len) -> View                      12 bytes must be readable from off on
view_of_text(s: str) -> (View, Vec<u8>)
View.bytes() -> [u8; 16]                                text of at most INLINE bytes, then zeros
View.len() .at() .hash(heap, seed: Seed) .same(xh, y, yh) .less(xh, y, yh) .keep(from, mut to) -> View   .moved(at) -> View   .text(heap) -> str
canonical(x: u64) -> u64                                the bits of a float, the same for all floats that are equal

const UNIT = 262144   struct Unit { group, from, rows }
const BLOCK = 131072                                    the most rows in a block that we make: half a unit
cut(groups: [u64], edges: [Vec<u64>]) -> Vec<Unit>      rows of each group, and where to cut those above UNIT
even_edges(rows) -> Vec<u64>                            every UNIT rows
struct Seed { a, b }   Seed.of(raw: u64) -> Seed        for hashes of user data; .key() -> std.crypto.SipKey for std.SecureMap
service Caller { seed() -> Seed  stopped() -> bool  listens() -> bool }          ask stopped() before every batch: Ctrl-C, the memory limit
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
Scan.project(mut s, columns: [u64], valued: [bool], bounds: [Bound]) needs F, T, C !    what to read; cuts units; lanes and bounds are numbered by `columns`;
                                                        a lane that isn't `valued` only has to say which rows are null
Scan.units() -> u64   Scan.rows(unit) -> u64            rows: exact or a guess, but the same on every run
Scan.cursor() -> Cursor                                 one per worker
Cursor.open(mut c, s: Scan, unit)
Cursor.next(mut c, s) -> u64 needs F !                  rows of the next batch, at most BATCH; 0 at the end of the unit
Cursor.load(mut c, s, i) needs F !                      makes lane i ready, once per batch; columns not loaded are passed over
Cursor.lane(c, s, i) -> Lane from { c, s }              all rows of the batch
TableScan.of(shelves: [Shelf], spots: Vec<Spot>, rows) -> TableScan from { shelves }                in place of open and project
Shelf.of(l: Layout, width, cols: [ColumnView], picked: bool, picks: [u32]) -> Shelf from { l, cols, picks }
Layout.of(rows: [u64]) -> Layout                        where blocks of so many rows begin
struct Spot { shelf, column }                           one for each lane
```

```
TableScan.save(s, lanes: [u64], rows) -> Option<Vec<Block>> needs T, C !         the first rows of these lanes, without batches; nothing if a
                                                        block would get more than MAX_HEAP of text, which Keep splits
Column.reserve(mut c, n)                                room for n rows in all
```

A shelf is a table in memory, block by block. If it is `picked`, row i is its row `picks[i]`, or null for `NOWHERE`. A scan reads
shelves side by side, so the columns of a sorted frame, or of both sides of a join, are gathered only when a step needs them.

### A sink

```
trait Sink<W, P> {                                      W: what a worker reuses. P: what a unit leaves
    start(s) -> W
    open(s, mut w)                                      a unit begins
    take(s, mut w, lanes: [Lane], n, expected) !        n > 0 rows count in each lane; expected: a guess for the whole unit
    close(s, mut w) -> P !                              the unit ends
}
struct Keep { types: Vec<Type>, most: u64 }             implements Sink<KeepWorker, Vec<Block>>: a frame, in blocks of at most so many rows
```

```
struct Fork<S> { good: S, bad: Vec<S>, width, rules, errors }                    implements Sink<ForkWorker<W>, Forked<P>> for any sink S
                                                        lanes: the `width` of `good`, those of `bad`, then the rules, which are Booleans.
                                                        A row that breaks one of the first `errors` rules goes to `bad`
Fork.none<S>(move good: S) -> Fork<S>                   no rules, and all rows to one sink
struct Forked<P> { good: P, bad: Vec<P>, counts: Vec<u64> }                      counts: rows, failed, then one for each rule. const TOLD = 2
added(counts: [Vec<u64>]) -> Vec<u64>                   of all units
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
Scan.project(mut s, columns: [u64], valued: [bool])     nothing to skip rows by
declare(mut files: [Scan], types: [Field]) needs C !    the types of these columns, in place of inferred ones
copy_texts(mut files: [Scan], judged: [Field], mark: str) needs C
                                                        appends the text of these columns as `{mark}t0`, ..; a value of one of
                                                        them that doesn't fit its type is then null and not an error
struct Options { separator: str, has_header: bool, nulls: Vec<str> }             separator: one byte, no quote or newline
Write.new(fields: [Field], separator: str, header: bool) -> Write !              implements Sink<WriteWorker, Vec<u8>>
Write.finish(s, move file: NewFile, move parts: Vec<Vec<u8>>) needs F, C !
```

## rows

```
enum Fold { Rows Count SumI .. LastS Moments }          what is kept of a group   struct Cell { fold: Fold, source: u64 }   source: a lane
enum Made { .. }                                        how an output is made of keys and cells: rows/group.blood
struct Out { name: str, ty: Type, made: Made }
trait Key                                               u64 for one key that isn't text, else View. Several keys are packed into one text
struct Keyed                                            from key lanes to the group of each row: .open(), .load(lanes, n, whole), .assign<K>(..)
Group.new<K: Key>(move types: Vec<Type>, lanes, cells: [Cell], move outs: Vec<Out>, input) -> Group<K> needs C       types: of the keys
Group<K> implements Sink<GroupWorker<K>, Part<K>>       the first lanes are the keys; without any, all rows are one group
finish<K>(s: Group<K>, move parts: Vec<Part<K>>) -> Vec<Block> needs T, C !         groups in first-seen order

struct By { ty: Type, down: bool, last: bool }          last: nulls go last
struct Pile { by: Vec<By> }                             implements Sink<PileWorker, Vec<Stack>>: the keys of a sort, one lane each. More lanes stay as they are
order(by: [By], stacks: [Stack], carried: [Type]) -> Order needs T, C !          the rows in order, for a shelf to pick; lanes after the keys move along
struct Order { rows: Vec<u32>, blocks: Vec<Block> }     blocks: the carried columns, in the new order

Number.new<K: Key>(keys, input) -> Number<K> needs C    implements Sink<NumberWorker<K>, Numbered<K>>: the lanes are keys, of a table without tests
number<K>(s, parts: [Numbered<K>]) -> Ids needs T, C !  the group of each row, in first-seen order, and where each group begins once rows are sorted by it
distinct<K>(s, parts: [Numbered<K>], stays: Stays) -> Vec<u32> needs T, C !      the first or last row of each group, or those that are alone
struct Grouping { ids: [u32], starts: [u32], rows }     what `number` answered; without starts, all rows are one group
Course { g: Grouping, by: [By], stacks: [Stack] }           the rows of each group in the order of the first keys of `stacks`, or as they lie
picked(how: Pick, c: Course) -> Vec<u32> needs T, C !       the row that each takes its value from, or NOWHERE. Pick: Shift First Last Before After
rank(ties, keys: [By], g, stacks: [Stack])   folded(how: Folding, reach: Around, from: Type, to: Type, c: Course)   quantile(q, by, to: Type, g, stacks) -> blocks of one column

Hold.new<K: Key>(types: [Type], nulls_equal: bool) -> Hold<K>                    implements Sink<HoldWorker<K>, Held<K>>: one side's keys, a lane each
lookup<K>(s: Hold<K>, sides: [Held<K>], lists: bool) -> Lookup<K> needs T, C !   the index; without lists, only whether a key is there
Lookup.once(ix) -> bool                                 whether no key has two rows
enum How { Inner Left Full Semi Anti }
struct Probe<K> { types, nulls_equal, how: How, index: [Lookup<K>] }             implements Sink<ProbeWorker, Met>: the other side; one index
pairs<K>(how, ix: Lookup<K>, move parts: Vec<Met>) -> Pairs needs T, C !         the rows of the side that probes in order, then those of the index
cross(left: u64, right: u64) -> Pairs needs T, C !      every row with every row
struct Pairs { rows, left: Option<Vec<u32>>, right: Option<Vec<u32>> }           lists for shelves to pick; no list: all rows, or for Semi and Anti, none
```

## scalar

```
struct Arg { ty, words: [u64], views: [View], heap: [u8], valid: [u64], same: bool }                   n rows in flight; same: all are equal
enum Function { Add .. Truncate(Every) }                what to compute, with what doesn't change from row to row
run(f: Function, ty: Type, args: [Arg], n, mut out: Register, mut bad: Bad) !    the result has type ty
struct Bad { any: bool, bits: Vec<u64> }                the rows where a function has no result. Bad.new() .clear(n) .join(rows, n)
choose_bad(args: [Arg], of: [[u64]], n, mut bad)        for When: which of its arguments' bad rows count
can_convert(from: Type, to: Type) -> bool   limits(ty: Type) -> (u64, u64)       which casts there are; the least and greatest integer
write_value(ty, zoned: bool, x: u64, mut t: str)        a value as a cast to String writes it
Pattern.of(text, literal: bool, with: str) -> Pattern ! Set.of_text(texts: [str]) -> Set   Every.of(text) -> Every !   date_format(text, times: bool) -> Vec<u8> !
```

A function checks no types: `exec` does, and converts the arguments first. Rows where it fails aren't errors yet, because the row may
be filtered out later in the batch, or `when` may choose another branch.

## exec

```
scan(source: [u8]) -> Schema needs F, C !                  the schema of a file; source is one node
check(schema: [u8], step: [u8]) -> Vec<u8> needs F, T, C !      the schema after a step; reads no file and starts no worker
frames(plan: [u8]) -> Vec<u64> !                        the handles in a plan
explain(plan: [u8], given: [Given], cols: [ColumnView]) -> str needs F, T, C !      how it would run; reads no file either
collect(plan: [u8], given: [Given], cols: [ColumnView]) -> Made needs F, T, C !
struct Given { handle, fields: Vec<Field>, rows: Vec<u64>, at, full }            a frame; its columns are cols[at..], and it keeps `full` rows alive
struct Made { fields: Vec<Field>, rel: Rel, tables: Vec<Table>, counts: Vec<u64> }                   a result, whose columns lie in `tables` or are still those of a frame.
                                                        counts: of `Forked`, if the plan divides rows, else empty
struct Rel { rows, parts: Vec<Part>, cols: Vec<Spot> }   struct Part { width, rows: Vec<u64>, pieces: Vec<Piece> }
struct Piece { owner, at, from }                        owner GIVEN: cols[at], else column at % width of block at / width of tables[owner]
frame_of(given: [Given], at) -> u64                     which frame cols[at] is from
struct Schema { grouped: bool, fields: Vec<Field> }     .encode() -> Vec<u8>   Schema.decode(b: [u8]) -> Schema !
```

The bytes of plans and schemas: `exec/decode.blood`. The names of functions: `exec/functions.blood`. From the inside out:

```
Store    the tables a query holds and the lists of rows picked from them
Rel      rows made of parts of those tables, side by side
Program  expressions over the columns of an input, each operation once
early    a plan with its filters moved to where rows come from
lighten  tests one side of a join for the keys of the other
Paths    what the folders of a scan's files say, one row for each file; tests on it alone choose the files before they are opened
arrange  that for a plan and all in it, with marks around what it has twice
Flow     a source (rows in memory or a File), a program, the tests its rows must pass, and what each column of the frame is made of
settle   runs a flow and leaves one that reads what came out
resolve  replaces the parts of an expression that need all rows (aggregates, windows) by columns
apply    one step of a plan, on a flow; what `resolve` found out is forgotten when the next begins
Stage    the operations one run needs, in order   Machine   one worker's buffers for them   Filter   tests that need no buffers
```

## _engine, for Python

```
scan(source: bytes) -> bytes   check(schema: bytes, step: bytes) -> bytes   collect(plan: bytes) -> Frame, or (Frame, counts: bytes) if the plan divides rows: UInt64, little-endian
from_arrow(capsule) -> Frame                            takes an "arrow_array_stream" capsule
from_batch(schema, array) -> Frame                      takes the capsules of __arrow_c_array__
arrow_schema(schema: bytes) -> capsule                  width(capsule) -> int       the columns of an "arrow_schema" capsule
from_lists(schema: bytes, columns: list, rows: int) -> Frame                     columns are lists, or bytes of values, which stay where they are
explain(plan: bytes) -> str
Frame.handle: int   Frame.schema() -> bytes   Frame.stream() -> capsule   len(Frame)
Frame.values(column, from, n) -> list                   dates, times and durations are whole numbers, both ways
```

## Names in plans

What Python writes and `exec/functions.blood` answers. Arguments are nodes; what follows `;` are options, which are literals.
`x..` repeats. A name that isn't built yet fails with `UnsupportedError`.

```
sources   scan_parquet(files.. )   frame(; handle)   scan_csv(files.. ; separator, has_header, types, judged, mark, null_values.. )      a file is a path as Bytes, or
          the handle of a frame of one UInt8 column that has its bytes. `types`: a schema as bytes,
          of the columns whose types aren't to be inferred. `judged`, `mark`: the columns for `copy_texts`. Then the schema, and for
          scan_parquet the handle of a frame with a row for each file, whose columns the scan has too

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
          split(rule column.., errors column, warnings column, (column, its text)..; number of errors, number of pairs)
                                              also the last step: the good rows, then the bad ones, with all columns of both:
                                              the good ones have null reasons and texts, the bad ones null in place of each
                                              column that has a text. The first rules are errors
          write_parquet and write_csv take the same columns, and as more options the path for bad rows, the number of errors and the number of pairs;
                                              the bad rows have each text in place of its column

naming    alias(x; name)
rules     broken(rule..; name..)               the names of the rules that are false, with "; " in between, or null
number    add sub mul truediv floordiv mod (x, y)   neg(x)   abs(x)   round(x; decimals)   clip(x, low or null, high or null)
compare   eq ne lt le gt ge (x, y)   is_between(x, low, high; closed)   is_in(x; value..)     closed: both left right none
logic     and or (x, y)   not(x)
missing   is_null(x)   is_not_null(x)   is_nan(x)   fill_null(x, y)   fill_nan(x, y)   coalesce(x..)
choice    when(condition, value, .., otherwise)     as many pairs as there are branches; otherwise is a null value if absent
type      cast(x; type name, strict, time zone or empty)
reduce    len()   count sum mean min max n_unique median first last (x)   std var (x; ddof)   quantile(x; q)
many      filter(x, condition)     only inside an aggregate   unique(x)     only as all of a select
window    over(x, key.., order..; how many order, descending, nulls last)   shift(x, fill or null; n)   rank(x; method, descending)
          cum_sum cum_min cum_max (x)   rolling_sum rolling_mean rolling_min rolling_max (x; size, least, center)
          forward_fill backward_fill (x; limit or null)
text      str.contains(x; pattern, literal)   str.starts_with str.ends_with (x; text)
          str.replace str.replace_all (x; pattern, value, literal)   str.slice(x; offset, length or null)
          str.to_lowercase str.to_uppercase str.len_chars (x)   str.strip_chars(x; characters or null)
          str.to_date str.to_datetime (x; format or null, strict)
time      dt.year dt.month dt.day dt.hour dt.weekday (x)   dt.truncate(x; every)
```
