# What packages may use of each other

`needs`: `F` = `{ std.sys.Fs }`, `T` = `{ std.tasks.Tasks }`, `C` = `{ base.Caller }`. `!` = `fails { base.Error }` unless another error is named. Types without a package are from `base`.

## base

```
enum Type { Boolean Int8 Int16 Int32 Int64 UInt8 UInt16 UInt32 UInt64 Float32 Float64 String Date Datetime Duration Other }
enum Kind { Int UInt Float Text }                       how values of a type look in flight
const TYPES: [Type; 16]                                 by number
Type.number() -> u64   .name() -> str   .width() -> u64   .kind() -> Kind       width: bytes at rest, 0 for Boolean
struct Field { name: str, ty: Type, note: str }         note: time zone of a Datetime, or what an Other is
Field.of(name, ty) -> Field   Field.shown() -> str      shown: the type as errors write it
check_names(fields: [Field], place: str) needs C !      refuses duplicates
enum Literal { Null Bool(bool) Int(i64) Huge(str) Float(f64) Text(str) Bytes(Vec<u8>) Date(i64) Datetime{us, zone} Duration(i64) Other(str) }
enum Compare { Eq Ne Lt Le Gt Ge }
struct Bound { column: u64, op: Compare, value: Literal }                       every row of the result satisfies it
canonical(x: u64) -> u64                                the bits of a float, the same for all floats that are equal

struct Error { class: str, text: str, errno: i32 = 0, path: Vec<u8> = [] }       class: a Python class in _errors.py
os_error(errno, path: [u8]) -> Error                    Python makes the text
stopped() -> Error                                      after Caller.stopped()
unsupported(text) -> Error   mismatch(text) -> Error   broken(text) -> Error    broken: our own bug

struct Column { ty: Type, rows: u64, nulls: u64, data: Vec<u8>, heap: Vec<u8>, valid: Vec<u8> }  at rest, in Arrow's layout; other fields private
struct Block { rows: u64, cols: Vec<Column> }   struct Table { fields: Vec<Field>, blocks: Vec<Block> }
Column.new(ty) -> Column                                empty, to append to
Column.sized(ty, rows) -> Column                        zeros or empty strings, to put into
Column.nulls_of(ty, rows) -> Column                     all rows null
Column.reserve(mut c, n)                                room for n rows in all
Column.append(mut c, l: Lane, mut r: Register)          the rows of a lane that count; r is scratch
Column.put(mut c, xs: [u64], at: [u32])                 values in flight to rows `at`, narrowed; not text
Column.of_words(ty, xs: [u64]) -> Column                a column of words, as they are in flight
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
struct Lane { ty, rows, kept, held: Held, sel: [u64], valid: [u64], width, bytes: [u8], words: [u64], views: [View], heap: [u8], codes: [u32], dict: u64 }
enum Held { Plain Words Views Bits Codes }              one column of a batch, not decoded yet
Lane.load(mut r: Register)                              the rows that count, dense and widened, with null flags
Lane.load_nulls(mut r)   .load_codes(mut r)   .load_bits(mut r)                 only the null flags; the codes; a Boolean as a bitmap
Lane.is_direct_words() -> bool   .is_direct_views()     the values of all rows are in l.words or l.views, and the flags in l.valid: no need to load.
                                                        Whoever then doesn't load must not read the register either
struct Register { rows, words: Vec<u64>, views: Vec<View>, codes: Vec<u32>, heap: Vec<u8>, valid: Vec<u64>, nulls: bool }       buffers in flight, reused
Register.new() -> Register   .flags() -> [u64]          flags: empty when nothing is null
Register.lane(ty) -> Lane                               the values in words or views
Register.bits() -> Lane                                 the bitmap in words, as Booleans
Register.plain(ty, width, bytes, heap) -> Lane          values at rest elsewhere, with r's rows and null flags
Register.coded(ty, words, views, heap, dict) -> Lane    r's codes into a dictionary; a new dictionary, a new dict > 0

struct Refused { errno: i32 }
open_file(path: [u8]) -> i32 needs F !                  a number that is valid until close_file(fd)
close_file(fd: i32) needs F                             failures are ignored
struct Source { fd: i32, bytes: [u8] }                  an open number, or bytes in memory
const MEMORY = -2   const CLOSED = -1
Source.closed() -> Source   Source.of(bytes: [u8]) -> Source from { bytes }
file_size(s: Source) -> u64 needs F fails { Refused }
read_file(s: Source, at, n, mut to: Bytes) -> u64 needs F fails { Refused }    appends; fewer than n only at the end
show_path(path: [u8]) -> str                            for messages
const WRITE = 2097152                                   most bytes of one write
linear struct NewFile { fd, temp, to, path }            private; written beside the file it will replace
NewFile.create(path: [u8]) -> NewFile needs F !         all or none:
create_all(paths: [Vec<u8>]) -> Vec<NewFile> needs F !
NewFile.write_at(f, at, bytes: [u8]) needs F !          by any number of workers
NewFile.place(move f) needs F !   NewFile.drop(move f) needs F
linear struct Closed { file: NewFile, done: Result<(), Error> }                 what `Press.finish` leaves
settle(move files: Vec<Closed>, move bad: Option<Error>) needs F !              places all, the last one first, or drops all if anything failed
push_float(mut to: Bytes, x, small: bool, mut raw: str)                         as Polars writes numbers; small: a Float32
civil(day: i64) -> (i64, u64, u64)                      year, month, day of days from 1970
day_of(y, m, d) -> i64   month_days(y, m) -> i64        the other way, and how long a month is
iso_date(t: [u8]) -> Option<i64>                        a date as `push_date` writes it
struct Unfit {}                                         the text isn't a value of the type
natural(d: [u8], from, to) -> u64 fails { Unfit }       the whole number in digits; long_natural, eight, all_digits: its parts
iso_time(t: [u8]) -> Option<Moment>                     ISO 8601. Moment { us, zoned, offset }: as shown, and how far ahead of UTC it says it is
fraction(t: [u8], at) -> Option<(i64, u64)>             up to nine digits of a second, as microseconds, and where they end
push_date(mut to: Bytes, day: i64)                     2024-01-02
push_time(mut to: Bytes, us: i64, between: u8)         with 03:04:05.000000 after `between`
cell_size(ty: Type) -> u64                              a cell of text for `spell`
struct Slow { to, raw }   Slow.new() -> Slow            private; rare values as text
spell(ty, words: [u64], between: u8, zone: str, mut out: [u8], mut lens: [u8], mut slow: Slow)  values as text cells

words(n) -> u64   low_bits(n) -> u64   count_bits(bits) -> u64   set_bits(mut bits, from, n)
has(bits: [u64], i) -> bool                             true for an empty bitmap
read_bits(src: [u8], from, n, mut out: [u64]) -> u64    bitmap at rest to one that starts at bit 0; answers how many are set
shift_bits(src: [u64], from, n, mut out: [u64]) -> u64  the same from a bitmap of words
put_bits(bits: [u64], n, at, mut out: [u64])            writes n bits at `at`
append_bits(mut to: Vec<u8>, at, bits: [u64], n)        and back to bytes
compact<T, R: Rows<T>>(src: R, n, sel: [u64], mut out: [T]) -> u64               the selected rows; out has 64 to spare
compact_bits(bits, n, sel, mut out) -> u64              the selected bits; answers how many are set
narrow(mut sel, hits)                                   keeps those of the selected rows whose bit in hits, which has one for each, is set
gather<T>(dict: [T], codes: [u32], mut out: [T])        dictionary lookup; out is as long as codes
append<T>(mut v: Vec<T>, xs: [T])   grow<T>(mut v: Vec<T>, n, zero: T)           grow loses the contents
trait Rows<T> { at(r, i) -> T }                         Words Codes Views Bytes8 Bytes16 Signed4 Signed2 Signed1 Plain4 Plain2 Plain1 Float4

struct View { a: u64, b: u64 }   const NO_VIEW INLINE MAX_HEAP SLACK             text, as Arrow's Utf8View
view_at(b: [u8], off, len) -> View                      12 bytes must be readable from off on
view_of_text(s: str) -> (View, Vec<u8>)
View.bytes() -> [u8; 16]                                text of at most INLINE bytes, then zeros
View.len() .at() .hash(heap, seed: Seed) .same(xh, y, yh) .less(xh, y, yh) .keep(from, mut to) -> View   .moved(at) -> View   .word(heap, at) -> u64   .text(heap) -> str

const UNIT = 262144   struct Unit { group: u64, from: u64, rows: u64 }
const BLOCK = 131072                                    the most rows in a block that we make: half a unit
enum Grain { Full, Coarse, Fine }                       how an input is cut
unit_rows(rows, grain) -> u64                           rows a unit should have at most
cut(groups: [u64], edges: [Vec<u64>], most: u64) -> Vec<Unit>                   rows of each group, cut above `most`
even_edges(rows, most) -> Vec<u64>                      every `most` rows

struct Seed { a, b }   Seed.of(raw: u64) -> Seed        for hashes of user data; .key() -> std.crypto.SipKey for std.SecureMap
shareable service Caller { seed() -> Seed  stopped() -> bool  listens() -> bool  clock() -> u64  peak() -> u64
                           budget() -> u64  room() -> u64  spilled() -> u64  use(b: Buffer, how: Use) }
                                                        ask stopped() before every batch: Ctrl-C, the memory limit; peak: most bytes in use since last asked;
                                                        budget: how many should be in use at most; room: how many something may have that is read in no order;
                                                        spilled: how many went to disk since last asked
enum Buffer { Bytes([u8]), Rows([u32]), Words([u64]), Views([View]) }           a whole list, except for Soon
enum Use { Rests, Wakes, Apart, Soon }                  nobody writes to it any more; somebody will after all; it is read in pieces; this part of one is next
rest(b: Buffer) needs C                                 what a worker hands over must rest, or it can never go to disk. Writing to it after that is lost:
                                                        a build with PLATELET_STRICT_REST=1 traps
scattered(b: Buffer) needs C                            rests, and is read in pieces
Column.rest(c)   Block.rest(b)   needs C                all of its lists
hands(bytes) -> u64 needs T, C                          how many workers may run that need so many bytes each. Queue.width_for(q, bytes) is the same for a queue
layer Alone(raw)                                        a Caller for tests
struct Queue                                             numbers for workers
Queue.of(n) -> Queue   .grab() -> Option<u64> needs C   .over() -> bool needs C   .take() -> Option<u64> needs C   .width() -> u64 needs T
Lot.new<T>() -> Lot<T>   .put(q: Queue, i, move r: Result<T, Error>)   .spoil(q, i, move e: Error)   .add(move x: T)      what one worker made
in_order<T>(move lots: Vec<Lot<T>>) -> Vec<T> needs C ! by number, or the failure with the lowest number

trait Sink<W, P> {                                      W: what a worker reuses. P: what a unit leaves
    start(s) -> W
    open(s, mut w, unit: u64)
    take(s, mut w, lanes: [Lane], n, expected) !        n > 0 rows count in each lane; expected: a guess for the whole unit
    close(s, mut w) -> P !                              the unit ends
    finished(s, p: P, tell: (Buffer) -> ())             names the lists of what `close` made, which then rest
    rest(s, mut w) -> Option<P>                         default .None; what a worker kept once it gets no more units
}
struct Keep { types: Vec<Type>, most: u64 }             implements Sink<KeepWorker, Vec<Block>>: a frame, in blocks of at most so many rows
struct Fork<S> { good: S, bad: Vec<S>, width, rules, errors }                    implements Sink<ForkWorker<W>, Forked<P>> for any sink S
                                                        lanes: those for `good`, `reasons` more for `bad`, then the rules, which are Booleans.
                                                        A row that breaks one of the first `errors` rules goes to `bad`
Fork.none<S>(move good: S) -> Fork<S>                   no rules, and all rows to one sink
struct Forked<P> { good: P, bad: Vec<P>, counts: Vec<u64> }                      counts: rows, failed, then one for each rule. const TOLD = 2
added(counts: [Vec<u64>]) -> Vec<u64>                   of all units

struct Line<T> { waiting, next }                        private; things by number
Line.new<T>() -> Line<T>   .enter(mut l, door: Channel<(u64, T)>)   .take(mut l) -> Option<T>   .full(l, i, room) -> bool   .passed(l) -> u64
linear struct Press { file, door, places, due, writers, behind, open }          private; a file that workers write at once
Press.new(move file: NewFile, move head: Vec<u8>) -> Press
Press.expect(p, n)   .met(p)   .idle(p) -> bool   .put(p, i, move parts: Vec<Vec<u8>>)   .behind(p) -> bool   .full(p, i, room) -> bool
Press.write(p, failed: bool) -> bool needs F !
Press.finish(move p, failed: bool, foot: ([u64]) -> Vec<u8>) -> Closed needs F
pour<W, P, S: Sink<W, P>>(t: TableView, sink: S) -> Vec<P> needs T, C !           the parts of a table that is in memory
                                                        kept for rows/lookup_tests.blood: moving it there would duplicate the worker, queue and sink
                                                        machinery, and losing it would weaken the concurrent order coverage
```

### A source

`TableScan` and `TableCursor` in base, `Scan` and `Cursor` in parquet and csv. `needs F` and `!` only where files are read.

```
Scan.open(src: Source, path: [u8]) -> Scan needs F !                     reads what the schema needs
Scan.fields(s) -> Vec<Field>
Scan.project(mut s, columns: [u64], valued: [bool], bounds: [Bound]) -> u64     what to read; cuts units; lanes and bounds are numbered by `columns`;
                                                        a lane that isn't `valued` only has to say which rows are null; answers how many rows (parquet)
Scan.looks(s, unit) -> bool                             whether the unit is worth opening (parquet)
Scan.cut(mut s, src, unit, share: bool) needs F, T, C ! cuts units (parquet)
Scan.units(s) -> u64   Scan.rows(s, unit) -> u64        rows: exact or a guess, but the same on every run
Scan.shares_pages(s) -> bool                            whether units share pages (parquet)
Scan.open_pages(s, src, mut o: Opened, columns: [bool], from, to, marks: [Vec<u64>]) needs F, T, C !   parquet
Cursor.new() -> Cursor
Cursor.enter(mut c, s: Scan)
Cursor.open(mut c, s: Scan, unit)
Cursor.next(mut c, s, src: Source) -> u64 needs F !     rows of the next batch, at most BATCH; 0 at the end of the unit
Cursor.load(mut c, s, src: Source, i) needs F !         makes lane i ready, once per batch; columns not loaded are passed over
Cursor.lane(c, s, i) -> Lane from { c, s }              all rows of the batch
TableScan.of(shelves: [Shelf], spots: Vec<Spot>, rows, grain: Grain, valued: [bool]) -> TableScan from { shelves, spots, valued }
Shelf.of(l: Layout, width, cols: [ColumnView], picked: bool, picks: [u32]) -> Shelf from { l, cols, picks }
Layout.of(rows: [u64]) -> Layout                        where blocks of so many rows begin
const NOWHERE = 4294967295                              a null pick in a picked shelf
struct Spot { shelf, column }                           one for each lane
```

```
TableScan.save(s, lanes: [u64], rows) -> Option<Vec<Block>> needs T, C !         the first rows of these lanes, without batches; nothing if a
                                                        block would get more than MAX_HEAP of text, which Keep splits
locate(s: Shelf, picks: [u32], mut r: Register)         picks rows of a shelf into r
find(s: Shelf, rows: [u32], mut r: Register)            the same for rows of what the shelf shows, so through its picks
fetch(s: Shelf, column, from: Register, mut r: Register)                gathers one column of the picked rows
fetched(s: Shelf, column, r: Register) -> Lane from { s, r }            what fetch made, as a lane
```

A shelf is a table in memory, block by block. If it is `picked`, row i is its row `picks[i]`, or null for `NOWHERE`. A scan reads
shelves side by side, so the columns of a sorted frame, or of both sides of a join, are gathered only when a step needs them.

## parquet

```
enum Codec { None, Snappy, Gzip, Zstd, Lz4 }
Codec.of(name: str) -> Codec fails { base.Error }       by Polars' names for compression
struct Encoder                                           opaque; made by Write.encoder
struct Scan                                              opaque; Scan.open as above
struct Opened { starts, pages, dicts }                  private; pages opened ahead of workers
Opened.of(s: Scan) -> Opened
struct Cursor                                            opaque; Cursor as above
struct Write { fields, codec, seed }                    private
Write.new(fields: [base.Field], codec: Codec) -> Write needs C
Write.encoder(s) -> Encoder
linear struct Press { out, front, ... }                 private; the file and its ordered parts
Press.new(move file: base.NewFile, s: Write) -> Press needs T
Press.begin(d, n)   .full(d, i) -> bool   .idle(d) -> bool   .give(d, i, move blocks: Vec<base.Block>)
Press.work(d, failed: bool, mut e: Encoder) -> Result<bool, (u64, base.Error)> needs F
Press.finish(move d, s: Write, failed: bool) -> base.Closed needs F
Scan.skip_all(mut s)                                    skips every row group, after project
```

## platelet.csv

```
struct Options { separator: str, quote: str, has_header: bool, skip_rows: u64, decimal_comma: bool, cut: bool, nulls: Vec<str> }
                                                        separator: one byte, not the quote or a newline; quote: one byte or empty
struct Scan                                              opaque
Scan.open(src: base.Source, path: [u8], o: Options) -> Scan needs F, C !        infers the types from samples
Scan.project(mut s, columns: [u64], valued: [bool])     nothing to skip rows by
declare(mut files: Vec<Scan>, types: [Field]) needs C ! the types of these columns, in place of inferred ones; some file has to have each
copy_texts(mut files: Vec<Scan>, judged: [Field], mark: str) needs C
                                                        appends the text of these columns as `{mark}t0`, ..; a value of one of
                                                        them that doesn't fit its type is then null and not an error
Scan.fields(s) -> Vec<Field>   Scan.units(s) -> u64   Scan.rows(s, unit) -> u64
agree(mut files: Vec<Scan>, to: [Vec<u64>])             gives files the same columns, of the types that hold what any of them shows; column i of the
                                                        result is to[k][i] in file k, which lacks it if that is none of its columns
Scan.seen(s) -> Vec<Field>                              the columns as this file alone shows them; Other "Null" if all sampled values are empty
struct Cursor                                            opaque; Cursor as above, but next/load take only c, s, src (and i); lane is from { c }
                                                        Cursor.open keeps `s` so every source has the same cursor shape; csv reads nothing of it
struct Write { fields, sep, header, awkward }           private
Write.new(fields: [base.Field], separator: str, header: bool) -> Write fails { base.Error }
Write.head(s) -> Vec<u8>                                the header row, if asked for
Write implements base.Sink<WriteWorker, Vec<Vec<u8>>>
```

`Write` is a `base.Sink`; parquet's `Write` and `Press` are driven by `exec/write.blood`'s own ordered press.

## platelet.json

```
struct Options { array: bool, infer: Option<u64> }      array: one array or one object, else a line each; infer: rows to look at
                                                        at least, None: all
struct Scan                                             opaque
Scan.open(src: base.Source, path: [u8], o: Options) -> Scan needs F, C !        samples, unless infer is None
Scan.assume(src, path, o) -> Scan needs F, C !          no samples, for a query, whose plan has the columns
look_all(mut files: Vec<Scan>, sources: [base.Source]) needs F, T, C !          keys and types from every row; opens a closed source by path
unite(mut files, overrides: [Field]) -> Vec<Field> needs C !                    one list of columns for all files, which each then has
Scan.adopt(mut s, fields: [Field], overrides: [Field])  the columns of a plan; overrides: whose types errors say the caller gave
Scan.fields(s) -> Vec<Field>
Scan.seen(s, overrides: [Field]) -> Vec<Field>          as csv's: what this file alone shows, asked before unite
Scan.project(mut s, columns: [u64])                     cuts units; nothing to skip rows by
Scan.units(s) -> u64   Scan.rows(s, unit) -> u64
struct Cursor                                           opaque; new, enter, open, next, load, lane as csv's
```

A text lane's heap is the worker's copy of the file, in which `load` undoes escapes, so a column is loaded once a batch.

## rows

```
pub trait Key                                           u64 for one key that isn't text, else View. Several keys are packed into one text.
                                                        hash slow_hash nearest alike same same_ref tag keep blank dict loaded key_slice direct_assign rises store pack_spill unpack_into put_words words views number of_number

enum Fold { Rows Count SumI SumU SumF MinI MaxI MinU MaxU MinF MaxF First Last MinS MaxS FirstS LastS Moments }
struct Cell { fold: Fold, source: u64 }                 source: a lane
enum Made { Key(u64) Cell(u64) Sum(u64) Seen{cell,count} MeanI{cell,count} MeanF{cell,count} MeanT{cell,count} One(u64) Row Spread{cell,ddof,root} }
struct Out { name: str, ty: Type, made: Made }
struct Catalog<K>                                       opaque; known key values shared between sides
Catalog.of<K: Key + Copy>(sides: [Held<K>]) -> Catalog<K> needs C !
Catalog.count<K>(c: Catalog<K>) -> u64
struct Group<K>                                         private
Group.new<K: Key + Copy>(move types: Vec<Type>, lanes, cells: [Cell], move outs: Vec<Out>, input, range: Option<Slots>, catalog: [Catalog<K>]) -> Group<K> from { catalog } needs C
                                                        types: of the keys; lanes: behind the keys
Group.hashed(keys, lanes, cells, move outs, input, none: [Catalog<u64>]) -> Hashing from { none } needs C
Group<K> implements Sink<GroupWorker<K>, Part<K>>       the first lanes are the keys; without any, all rows are one group
struct GroupWorker<K>                                   opaque
finish<K: Key + Copy>(s: Group<K>, move parts: Vec<Part<K>>, mut alike: Vec<Alike>) -> Vec<Block> needs T, C !   groups in first-seen order
struct Hashing { to: Group<u64>, keys: u64 }            implements Sink<HashingWorker, Part<u64>>: groups by a hash of the keys
struct Alike { a: u32, b: u32 }                         two rows with the same hash
struct Same {}                                          implements Sink<SameWorker, bool>: the first half of the lanes equals the second
seem_repeated<K: Key + Copy + Storable>(sides: [Held<K>]) -> bool needs C
different(g: Grouping, stacks: [Stack], numbers: [u32]) -> Vec<Block> needs T, C !

struct By { ty: Type, down: bool, last: bool }          last: nulls go last
struct Pile { by: Vec<By>, different: bool }            implements Sink<PileWorker, Vec<Stack>>: the keys of a sort, one lane each. More lanes stay as they are
struct Stack                                            opaque; sorted keys of a unit
struct Carried { ty: Type, lane: u64 }                  a lane that moves with the keys
order(by: [By], stacks: [Stack], carried: [Carried], wanted: bool) -> Order needs T, C !   the rows in order, for a shelf to pick; lanes after the keys move along
struct Order { rows: Vec<u32>, blocks: Vec<Block> }     blocks: the carried columns, in the new order
struct Course { g: Grouping, by: [By], stacks: [Stack] }   the rows of each group in the order of the first keys of `stacks`, or as they lie

struct Slots { low: u64, span: u64 }                    a dense range of keys: slot for a key in it
struct NumberSlots { range: Slots }                     implements Sink<SlotWorker, Slotted>
number_slots(s: NumberSlots, parts: [Slotted]) -> Ids needs T, C !

struct Number<K>                                        opaque
Number.new<K: Key + Copy>(keys, input) -> Number<K> needs C                    implements Sink<NumberWorker<K>, Numbered<K>>: the lanes are keys, of a table without tests
struct Numbered<K>                                      opaque
struct Ids { ids: Vec<u32>, firsts: Vec<u32>, starts: Vec<u32> }               the group of each row, where each group was first, and where each begins once rows are sorted by it
number<K: Key + Copy>(s: Number<K>, parts: [Numbered<K>]) -> Ids needs T, C !
enum Stays { First, Last, Alone }
distinct<K: Key + Copy>(s: Number<K>, parts: [Numbered<K>], stays: Stays) -> Vec<u32> needs T, C !   the first or last row of each group, or those that are alone
struct Grouping { ids: [u32], starts: [u32], rows: u64 }                       what `number` answered; without starts, all rows are one group

struct Front { by: By, only: bool, most: u64, bound: u64 }                     implements Sink<FrontWorker, Ahead>: rows among the first `most` of a sort
struct Ahead { rows: Vec<u32>, best: Vec<u64> }
struct Pack { low: u64, high: u64, at: u64, bits: u64, null: u64, flag: bool, last: bool }
struct Packed { by: Vec<By>, pack: Vec<Pack>, most: u64, bound: u64 } implements Sink<PackedWorker, PackedAhead>: the same, with numeric keys packed into one word
struct PackedAhead { rows: Vec<u32>, best: Vec<u64>, low: Vec<u64>, high: Vec<u64> }
pack_plan(by: [By], low: [u64], high: [u64]) -> Vec<Pack>                 bits of each numeric key from the sample's range
mark_ahead(lane, by: By, bound, n, mut w: Seeker, mut out: Vec<u64>)      which rows of a batch come no later than bound
struct Middle { low: u64, high: u64 }                   implements Sink<ZoneWorker, Zones>: how many quantiles are below, at and between two words
struct Zones                                            opaque
Zones.join(move parts: Vec<Zones>, low, high) -> Zones   .count(z) -> u64   .at(z, rank) -> Option<u64>   .between(z, q, from, to) -> Option<u64>
enum Ties { Average, Min, Max, Dense, Ordinal }
rank(ties: Ties, keys: [By], g: Grouping, stacks: [Stack]) -> Vec<Block> needs T, C ! requires keys.len() > 0
quantile(q, by: By, to: Type, g: Grouping, stacks: [Stack]) -> Vec<Block> needs T, C !
enum Folding { Sum, Mean, Min, Max }   struct Around { size, ahead, least }
blank(rows: u64) -> Vec<Stack>
folded(how: Folding, reach: Around, from: Type, to: Type, c: Course) -> Option<Vec<Block>> needs T, C !
enum Pick { Shift(i64), First, Last, Before(u64), After(u64) }
picked(how: Pick, c: Course) -> Vec<u32> needs T, C !

enum Need { Rows, Once, Known }
struct Hold<K> { types: Vec<Type>, nulls_equal: bool, need: Need, blank: K }
Hold.new<K: Key + Copy>(types: [Type], nulls_equal: bool, need: Need) -> Hold<K>
Hold<K> implements Sink<HoldWorker<K>, Held<K>>         one side's keys, a lane each
struct Held<K>                                          opaque
const TOP = 9223372036854775808
struct Lookup<K>                                        opaque; an index
lookup<K: Key + Copy + Storable>(s: Hold<K>, move sides: Vec<Held<K>>, asks: u64, most: u64) -> Lookup<K> needs T, C !
                                                        asks: how many keys will be looked up. An index of more than `most` bytes isn't made, and `is_far`
parted<K: Key + Copy + Storable>(s: Hold<K>, how, move right: Vec<Held<K>>, move left: Vec<Held<K>>) -> (Pairs, bool) needs T, C !
                                                        the pairs without an index of everything, and whether no key on the right has two rows
Lookup.once<K>(ix) -> bool   .is_far<K>(ix) -> bool   .density<K>(ix) -> f64   .only_marks<K>(ix) -> bool
struct Seeker { loaded, hits }                          private scratch
Seeker.new() -> Seeker
seek_rows<K: Key + Copy>(ix, types, nulls_equal, lanes, n, mut w: Seeker, mut out: Vec<u32>)
mark_rows<K: Key + Copy>(ix, types, nulls_equal, lanes, n, mut w: Seeker, mut out: Vec<u64>)
seek_fused(ix: Lookup<u64>, ranges: [(u64, u64)], lanes, n, mut w: Seeker, mut out: Vec<u32>)              several integers that the index has as one; ranges: the least and the span of each
struct Spans { signed: Vec<bool> }                      implements Sink<HoldWorker<u64>, Vec<(u64, u64)>>
enum How { Inner, Left, Full, Semi, Anti }
struct Probe<K> { types: Vec<Type>, nulls_equal: bool, how: How, index: [Lookup<K>] }   implements Sink<ProbeWorker, Met>: the other side
struct Met                                              opaque; one unit's matches
pairs<K: Key + Copy>(how, ix: Lookup<K>, move parts: Vec<Met>) -> Pairs needs T, C !   the rows of the side that probes in order, then those of the index
cross(left: u64, right: u64) -> Pairs needs T, C !      every row with every row
struct Pairs { rows: u64, left: Option<Vec<u32>>, right: Option<Vec<u32>> }    lists for shelves to pick; no list: all rows, or for Semi and Anti, none
struct Turn<K>                                          opaque; a join of many small right sides in one pass
struct Caught                                           opaque
Turn.new<K>(types, nulls_equal, how, right: u64, index: [Lookup<K>]) -> Turn<K> from { index }
Turn<K> implements Sink<TurnWorker, Caught>
const TURNS = 67108864
turned(how: How, left: u64, right: u64, move units: Vec<Caught>) -> Pairs needs T, C !
```

## scalar

```
struct Arg { ty, words: [u64], views: [View], heap: [u8], valid: [u64], same: bool }                   n rows in flight; same: all are equal
enum Function { Add Subtract Multiply Divide FloorDivide Modulo Negate Abs Round(u64) Compare(Compare) And Or Not BitAnd BitOr BitNot IsNull IsNan When
                Convert{from,to,strict,zoned} Days ScaleBy IsIn(Set) Concat Contains(Within) StartsWith(Vec<u8>) EndsWith(Vec<u8>)
                Replace{find:Pattern,with:str,all:bool} Slice{from:i64,len:u64} Lower Upper Strip(Option<Vec<u32>>) LenChars ToDate(Option<Vec<u8>>) Part(Part) Truncate(Every) Broken(Vec<str>) }
run(f: Function, ty: Type, args: [Arg], n, mut out: Register, mut bad: Bad) !    the result has type ty
struct Bad { any: bool, bits: Vec<u64> }                the rows where a function has no result. Bad.new() .clear(n) .join(rows, n)
choose_bad(args: [Arg], of: [[u64]], n, mut bad)        for When: which of its arguments' bad rows count
enum Within { Chain(Vec<Vec<u8>>), Regex(regex.Matcher) }                     made by Within.of(text, literal)
enum Pattern { Plain(Vec<u8>), Regex(regex.Matcher) }   made by Pattern.of(text, literal, with)
Set { words, views, heap }   Set.of_text(texts: [str]) -> Set
Part { Year Month Day Hour Weekday }   Every { months, us, base }
Every.of(text) -> Every !   date_format(format, times: bool) -> Vec<u8> !   Pattern.of(text, literal: bool, with: str) -> Pattern !   Within.of(text, literal: bool) -> Within !
can_convert(from: Type, to: Type) -> bool   limits(ty: Type) -> (u64, u64)       which casts there are; the least and greatest integer
write_value(ty: Type, zoned: bool, x: u64, mut t: str)                          a value as a cast to String writes it
const DAY = 86400000000
```

A function checks no types: `exec` does, and converts the arguments first. Rows where it fails aren't errors yet, because the row may
be filtered out later in the batch, or `when` may choose another branch.

## exec

```
struct Given { handle: u64, fields: Vec<Field>, rows: Vec<u64>, at: u64, full: u64 }    a frame; its columns are cols[at..], and it keeps `full` rows alive
scan(source: [u8], given: [Given], cols: [ColumnView]) -> Vec<u8> needs F, T, C !  the Schema of the files of one node, encoded. With a null
                                                        option instead how they differ: the union, then each file, each as a u32 length
                                                        and a name (empty for the union), and a u32 length and a Schema. An Other
                                                        without a note in the union is a column that no type holds
frames(plan: [u8]) -> Vec<u64> !                        the handles in a plan
frames_of(source: [u8]) -> Vec<u64> !                   the handles of one source node
check(schema: [u8], step: [u8]) -> Vec<u8> needs F, T, C !      the schema after a step; reads no file and starts no worker
explain(plan: [u8], given: [Given], cols: [ColumnView]) -> str needs F, T, C !  how it would run; reads no file either
analyze(plan: [u8], given: [Given], cols: [ColumnView]) -> str needs F, T, C !  how it ran, with counts
collect(plan: [u8], given: [Given], cols: [ColumnView]) -> Made needs F, T, C !
struct Made { fields: Vec<Field>, rel: Rel, tables: Vec<Table>, counts: Vec<u64> }      a result, whose columns lie in `tables` or are still those of a frame.
                                                        counts: of `Forked`, if the plan divides rows, else empty
struct Rel { rows: u64, parts: Vec<Part>, cols: Vec<Spot> }   struct Part { width: u64, rows: Vec<u64>, pieces: Vec<Piece>, picked: Option<u64> }
struct Piece { owner: u64, at: u64, from: u64 }          owner GIVEN: cols[at], else column at % width of block at / width of tables[owner]
const GIVEN = 18446744073709551615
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
shared   replaces repeated steps over a source with a `shared` source and `share` steps
Flow     a source (rows in memory or a File), a program, the tests its rows must pass, and what each column of the frame is made of
settle   runs a flow and leaves one that reads what came out
resolve  replaces the parts of an expression that need all rows (aggregates, windows) by columns
apply    one step of a plan, on a flow; what `resolve` found out is forgotten when the next begins
Stage    the operations one run needs, in order   Machine   one worker's buffers for them   Filter   tests that need no buffers
```

## _engine, for Python

```
scan(source: bytes) -> bytes   check(schema: bytes, step: bytes) -> bytes   analyze(plan: bytes) -> str
collect(plan: bytes) -> Frame, or (Frame, counts: bytes) if the plan divides rows: UInt64, little-endian
explain(plan: bytes) -> str
from_arrow(capsule) -> Frame                            takes an "arrow_array_stream" capsule
from_batch(schema, array) -> Frame                      takes the capsules of __arrow_c_array__
arrow_schema(schema: bytes) -> capsule                  width(capsule) -> int       the columns of an "arrow_schema" capsule
from_lists(schema: bytes, columns: list, rows: int) -> Frame                     columns are lists, or bytes of values, which stay where they are
set_limit(bytes or None) -> bool                        the memory limit for large buffers, or None; answers whether this build can enforce one
in_use() -> int                                         bytes the engine holds
Frame.handle: int   Frame.schema() -> bytes   Frame.stream() -> capsule   len(Frame)
Frame.values(column, from, n) -> list                   dates, times and durations are whole numbers, both ways
```

## Names in plans

What Python writes and `exec/functions.blood` answers. Arguments are nodes; what follows `;` are options, which are literals.
`x..` repeats. A name that isn't built yet fails with `UnsupportedError`.

```
sources   scan_parquet(files..; union, folders.., schema, told)   frame(; handle)
          scan_csv(files..; separator, has_header, types, judged, mark, quote, skip_rows, decimal_comma, cut, union, null_texts.., schema, told)
          scan_ndjson(files..; rows, types, schema)     scan_json the same. rows: how many to look at at least, or null for all
          shared(; place, schema)                       internal, written by shared.blood
          a file is a path as Bytes, or the handle of a frame of one UInt8 column that has its bytes. For CSV it may be
          named(handle, path): bytes that Python read and decoded, which errors call by the path.
          folders: names of the columns that folders tell, for `scan`, which then lets files disagree about them.
          union is true, or left out: the files may differ in their columns. A null in its place asks `scan` how they differ.
          schema is Bytes; told is the handle of a frame with a row for each file, whose columns the scan has too.
          types: a schema of the columns whose types aren't to be inferred. judged, mark: the columns for `copy_texts`, and the names of their texts.
          Returned frame handles come from `frames(plan)`.

steps     filter(predicate..)                 select(expr..)                 with_columns(expr..)
          group_by(key.., aggregate..; key count)
          sort(key..; descending.., nulls_last..)                            one Bool per key, twice
          unique(column..; keep)              no columns: all of them. keep: first last none
          slice(; offset, length or null)     tail(; n)                      head(n) is slice(0, n)
          drop(column..)                      rename(; old, new, ..)
          concat(plan..)                      rows of this frame, then of the others
          join(plan, left key.., right key..; how, suffix, nulls_equal, validate)
                                              how: inner left full semi anti cross. validate: m:m 1:m m:1 1:1
          share(; place)                        internal, written by shared.blood
          write_parquet(; path, compression)                                 the last step, and only in collect does it write;
          write_csv(; path, separator, include_header)                       the frame that comes back has no rows
          split(rule column.., errors column, warnings column, (column, its text)..; error count, pair count)
                                              also the last step: the good rows, then the bad ones, with all columns of both: the good ones have null
                                              reasons and texts, the bad ones null in place of each column that has a text. The first rules are errors
          write_parquet and write_csv take the same columns, and as more options the path for bad rows, the number of errors and the number of pairs.
                                              The bad rows have each text in place of its column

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

`among` exists only in the engine (not written by Python yet). There is no `prod`.
