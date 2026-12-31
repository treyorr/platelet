"""Plant known bugs in copies of the engine, one at a time, and see whether the suite notices.

    python tests/mutate.py [--only NAME,...] [--shard I/N] [-j N] [--tree DIR] [--check]

Run it by hand before a milestone. It exits with 1 if a bug survives, or if a bug can't be planted: the
code moved on, so its entry below must too. --check only looks whether every bug can still be planted.
--shard I/N tries every Nth bug starting at I, so several machines can split the list.
"""

import argparse
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import NamedTuple

TESTS = Path(__file__).parent
ROOT = TESTS.parent
WORK = ROOT / ".cache" / "mutants"
ENOUGH = 10  # failures, after which a run stops


class Mutation(NamedTuple):
    name: str
    bug: str
    old: str  # must occur exactly once in the engine or csrc; any run of whitespace matches any other
    new: str
    also: tuple[tuple[str, str], ...] = ()  # more of the same kind, without which the bug would hardly ever show


HASHED = "// Rows are grouped by the hash instead of the keys."

MUTATIONS = [
    Mutation("paths_kept", "files that a filter rules out by their folders are opened all the same",
             "if ours.len() == 0 { return out }", "if ours.len() < DEAD { return out }"),
    Mutation("paths_rows", "after some files are left out, the others get the folders of the first ones",
             "out.file.paths[0].rows = move picks", "let _ = move picks"),
    Mutation("paths_dict", "what a filter found for the folder of one file holds for the next one",
             "codes: t.zeros.view_of()[0..rows], dict: file + 1", "codes: t.zeros.view_of()[0..rows], dict: 1"),
    Mutation("paths_null", "a null among the folders is whatever lies in its place",
             "let null = v.values.nulls && !base.has(v.values.valid, file)", "let null = false"),
    Mutation("paths_implied", "a condition on folders and rows leaves out no files",
             "if f.file.paths.len() > 0 { add_told(mut f, nodes)? }", ""),
    Mutation("paths_bounds", "row groups are skipped by a column of the file that the folders replace",
             "[base.Bound { column: files.told.own(b.column), ..b.clone() } for b in g.filter.bounds if files.told.own(b.column) != DEAD]",
             "[b.clone() for b in g.filter.bounds if files.told.own(b.column) != DEAD]"),
    Mutation("paths_valued", "a column that only counts for its nulls is mistaken for its neighbour, for the folders have one too",
             "[g.valued[i] for i in 0..g.columns.len() if !p.told[g.columns[i]]]", "g.valued.clone()"),
    Mutation("paths_asked", "the pages of a single file are opened ahead for the columns of its folders too",
             "[g.asked[i] for i in 0..g.asked.len() if s.files[0].told.own(i) != DEAD]", "g.asked.clone()"),
    Mutation("paths_shown", "explain counts all files as read",
             'if name == "filter" { left = f.choose(st).file.names.len() }', ""),
    Mutation("outer_push", "a filter moves to the side of a join that may have found nothing",
             "if inner && !j.join.once_right && only_reads(now, theirs)", "if !j.join.once_right && only_reads(now, theirs)"),
    Mutation("window_push", "a filter moves in front of a step that sees several rows",
             "let worth = name == \"sort\" || name == \"join\"\n        // What sees several rows would see fewer.\n        if name != \"group_by\" && any_wide(args)? { break }", "let worth = name == \"sort\" || name == \"join\""),
    Mutation("full_reduced", "a full join loses the rows of a side that match nothing",
             "if how is .Full || j.once_left || j.once_right || (f.settled()", "if j.once_left || j.once_right || (f.settled()"),
    Mutation("once_reduced", "validate doesn't see the keys that match nothing",
             "j.once_left || j.once_right || (f.settled()", "(f.settled()"),
    Mutation("anti_met", "an anti join keeps the rows that match",
             "others[x.from..x.to].to_vec(), lost)", "others[x.from..x.to].to_vec(), false)"),
    Mutation("bit_nulls", "a null finds the key whose number its slot holds",
             "if valid.len() > 0 { for i in 0..out.len() { if !set(valid, i) { out[i] = LOST } } }", ""),
    Mutation("shared_bytes", "two files are the same if their names are as long",
             'for b in x { out.push("$b,") }', 'out.push("${x.len()}")'),
    Mutation("shared_needs", "rows that are shared have only the columns that their first user reads",
             "while seen.survey(marked, given, Wanted.new(true))? { marked = with_needs(marked, seen) }", ""),
    Mutation("full_ahead", "a full join loses the rows of a right side with steps of its own that match nothing",
             "if how is .Full || j.once_left || j.once_right || any_wide(args[1..])? { return .None }", "if any_wide(args[1..])? { return .None }"),
    Mutation("pair_ids", "equal values of two groups count for the first only",
             "if ids[at] == id && words[at] == word", "if words[at] == word"),
    Mutation("pair_nulls", "null isn't a value of its own in a count of different ones",
             "seen[i >> 6] |= 1u64 << (i & 63)\n                counts[i] += 1", "seen[i >> 6] |= 1u64 << (i & 63)"),
    Mutation("pair_firsts", "groups have the keys of the last unit that has them",
             "for i in m.firsts { out.firsts.push(row + i) }", "for i in m.firsts { out.firsts.push(i) }"),
    Mutation("next_dict", "what a filter knows of a dictionary holds for the next file too",
             "r.dicts = c.dicts }", "r.dicts = 0 }"),
    Mutation("next_columns", "every file has its columns where the first one has them",
             "[s.to[k][columns[here[j]]] for j in 0..here.len()]", "[columns[here[j]] for j in 0..here.len()]"),
    Mutation("next_open", "a worker leaves the files open that it has read",
             "if c.own != base.CLOSED { base.close_file(c.own) }", ""),
    Mutation("half_or", "one side of an | is taken for all of it",
             "let .Some(y) = move b else { return .None }", "let .Some(y) = move b else { return .Some(x) }"),
    Mutation("csv_quotes", "a unit of a CSV file doesn't know that it begins within quotes",
             "odd = odd != (q == 2)", ""),
    Mutation("csv_edge", "a CSV row that begins right where a unit does is lost",
             "if b[0] == '\\n' && !quoted { 1 } else", "if false { 1 } else"),
    Mutation("csv_skip", "skip_rows leaves out a row too few",
             "while left > 0 && first < b.len()", "while left > 1 && first < b.len()"),
    Mutation("csv_title", "a quote in a skipped title takes the header and rows of a CSV file along",
             "if next == line { return next }", "if next >= line { return next }"),
    Mutation("csv_quote", "the units of a CSV file don't count its own quote",
             "odd_quotes(b, at, at + s.bytes(unit), s.how.quote)", "odd_quotes(b, at, at + s.bytes(unit), '\"')"),
    Mutation("csv_cut", "a CSV row that is cut keeps a dropped field in its last one",
             "else if cut { k -= 1 }", "else if cut { at[k - 1] = (p + 1).to_u32()\n k -= 1 }"),
    Mutation("csv_rest", "a quote in a dropped CSV field takes rows along unnoticed",
             "if from >= end || !has(d[from..end], '\\n') { return true }", "if from <= end || from > end { return true }"),
    Mutation("csv_dots", "1.234 is a fraction in a CSV file with decimal commas",
             "if b[i] == '.' { fail base.Unfit {} }", "if b[i] == 0 { fail base.Unfit {} }"),
    Mutation("csv_odd", "misplaced quotes in a CSV file go unnoticed",
             "if b.odd {", "if false {"),
    Mutation("json_escapes", "a backslash at the end of 64 bytes of a JSON file escapes nothing",
             "c.escaped = if sum < b { 1 } else { 0 }", "c.escaped = 0"),
    Mutation("json_depth", "a unit of a JSON array forgets that it begins within a string",
             "depth: s.depth + signed(if inside { w } else { w >> 31 })", "depth: s.depth + signed(w >> 31)"),
    Mutation("json_twice", "of a key that a JSON row has twice, the last one counts",
             "if t.at[k] == 0 { t.at[k] = from | (to << 32) }", "t.at[k] = from | (to << 32)"),
    Mutation("json_utf8", "text of a JSON file that isn't UTF-8 goes into a frame",
             "if !checked && !d[from..to].is_valid_utf8() { return .Some((row, .Utf8)) }", ""),
    Mutation("json_late", "a JSON file ends quietly at a key that the samples didn't show",
             ".Unknown => fail s.unknown(src, r, w)?,", ".Unknown => r.done = true,"),
    Mutation("json_floats", "a long JSON number is divided though its digits aren't exact in a float",
             "digits + places > 19 || x >= 0x20000000000000 || places > 22 { return rare_float(d, from, to)? }", "digits + places > 19 || places > 22 { return rare_float(d, from, to)? }"),
    Mutation("json_array_cut", "a truncated JSON array that ends on a unit is read as complete",
             'if s.form is .Array && r.base + r.pos >= s.size { fail s.fault(src, s.size, "the array is not closed")? }',
             "if false { fail s.fault(src, s.size, \"the array is not closed\")? }"),
    Mutation("json_array_bracket", "a JSON file whose last byte is `[` is read as an empty array",
             'if r.done && r.base + r.pos >= s.size { fail s.fault(src, s.size, "the array is not closed")? }',
             ""),
    Mutation("json_sample_reset", "a JSON array or object that ends past 8 MiB is refused",
             "if !r.done && r.pos >= UNIT * 4 { r.reset(r.base + r.pos) }",
             "if r.pos >= UNIT * 4 { r.reset(r.base + r.pos) }"),
    Mutation("rank_order", "few texts are sorted in the order they come",
             "ranks[all[i].2.to_u64()] = i.to_u32()", "ranks[all[i].2.to_u64()] = all[i].2"),
    Mutation("skip_far", "texts are sorted without the last byte that they have in common only nearly",
             "c.skip = std.num.min(c.skip, p + x.leading_zeros() / 8)", "c.skip = std.num.min(c.skip, p + x.leading_zeros() / 8 + 1)"),
    Mutation("exact_lengths", "texts of different lengths are the same if one goes on with zeros",
             "exact: all.short == all.long && all.long - all.skip <= 8", "exact: all.long - all.skip <= 8"),
    Mutation("tail_shared", "rows that tie are in two ranges of a window",
             "if apart && p.whole", "if p.whole"),
    Mutation("refine_skip", "where texts tie, the eight bytes behind the first word are left out",
             "x = v.word(stacks[u].keys[k].heap, skip + (c - 1) * 8)", "x = v.word(stacks[u].keys[k].heap, skip + c * 8)"),
    Mutation("save_columns", "a column copied by a worker of its own ends up in the block before",
             "out[k / tasks].cols.push(move c)", "out[0].cols.push(move c)"),
    Mutation("memo_same", "long texts are the same if their lengths and first four bytes are",
             "((memo[at].x.a ^ x.a) | (memo[at].x.b ^ x.b)) != 0", "(memo[at].x.a ^ x.a) != 0"),
    Mutation("memo_ends", "the texts behind the first look at the memo get the code of the next one",
             "code = seek<base.View>(base.Rows.at<base.Bytes16>(xs, i), i, base.NO_VIEW, heap", "code = seek<base.View>(base.Rows.at<base.Bytes16>(xs, i - 1), i, base.NO_VIEW, heap"),
    Mutation("entry_moved", "a text from a dictionary points to where it lay before",
             "moved[e] = View.keep(l.views[e], l.heap, mut c.heap)", "moved[e] = l.views[e]"),
    Mutation("trial_few", "a dictionary is given up although values repeat",
             "return have <= TRIAL / 10 * 9", "return have <= TRIAL / 4"),
    Mutation("trial_sorted", "sorted numbers get a dictionary that makes them larger",
             "have - t.before < t.before / 10 * 9 || have * 8 <= i", "true || have * 8 <= i"),
    Mutation("nan_stats", "the statistics of a written column hide that it has NaN",
             "odd: high > (top | SIGN) || low < (top ^ 0x7fffffffffffffff) }", "odd: false }"),
    Mutation("small_groups", "blocks that wait to be joined are written after the row group that follows them",
             ".Group(ticket) => {\n                f.join(width, unit, mut tasks)", ".Group(ticket) => {"),
    Mutation("piece_heap", "long texts of a row group's second block are looked up in the first one's heap",
             "if v.len() > base.INLINE { by << 32 } else { 0 }", "0"),
    Mutation("piece_valid", "a block without nulls behind one that has some counts as all null",
             "base.put_bits(all, c.rows, row, mut e.valid)", ""),
    Mutation("pack_word", "codes of 16 bits lose every second word",
             "let high = if half >= 64 { b } else", "let high = if half >= 64 { 0 } else"),
    Mutation("pack_reps", "the zstd encoder forgets that the third distance is replaced",
             "if d == r.c { off = 3 }\n            r.c = r.b;", "if d == r.c { off = 3 }\n           "),
    Mutation("pack_first", "the zstd encoder looks for a number before the first one",
             "let m: u64 = if p >= width {", "let m: u64 = if p >= 0 {"),
    Mutation("pack_long", "codes for literals that got too long are cut without making room",
             "while used > whole {", "while false {"),
    Mutation("cell_tail", "a number of 17 digits or more loses its last ones in a CSV file",
             "if len > 16 {", "if len > 20 {"),
    Mutation("cell_quotes", "a text of twelve bytes isn't looked at for a separator",
             "if odd(x, by) == 0 {", "if n == 12 || odd(x, by) == 0 {"),
    Mutation("cell_digits", "floats of more than 15 digits are cut to four behind the point",
             "if y < 1e11 {", "if y < 1e13 {"),
    Mutation("tally", "a filter is said to leave the rows that it read",
             "m.hits.fetch_add(hits, .Relaxed)", "m.hits.fetch_add(seen, .Relaxed)"),
    Mutation("leap_day", "the last day of February belongs to March",
             "* 146097) | 3)", "* 146097) | 3) + 2939745 * 4"),
    Mutation("column_place", "the footer puts every column where the row group begins",
             "at += w.len", ""),
    Mutation("out_of_turn", "row groups are written as they are done, and not in their order",
             "if l.waiting[k].0 != l.next { continue }", ""),
    Mutation("hoarded", "what is written waits in memory until all of it is there",
             "p.behind.load(.SeqCst) > BACKLOG }\npub fn Press.full(p: Press, i: u64, room: u64) -> bool { p.behind() || p.places.with { mut l => l.line.full(i, room) } }\n/// Writes one part, if there is one with a place. If `failed`, the file won't be kept, and the part is only counted.\npub fn Press.write(p: Press, failed: bool) -> bool needs { std.sys.Fs } fails { Error } {\n    if p.writers.fetch_add(1, .SeqCst) >= WRITERS {",
             "false }\npub fn Press.full(p: Press, i: u64, room: u64) -> bool { p.behind() || p.places.with { mut l => l.line.full(i, room) } }\n/// Writes one part, if there is one with a place. If `failed`, the file won't be kept, and the part is only counted.\npub fn Press.write(p: Press, failed: bool) -> bool needs { std.sys.Fs } fails { Error } {\n    if p.writers.fetch_add(1, .SeqCst) >= WRITERS || (!failed && p.open.load(.SeqCst) > p.due.len()) {"),
    Mutation("null_mask", "filters keep rows whose value is null",
             "if x.valid.len() != 0 { bits &= x.valid[w] }", ""),
    Mutation("unit_order", "units are merged in reverse",
             "let to = all[i].0", "let to = all.len() - 1 - all[i].0"),
    Mutation("spill_first", "groups of a spilled unit get the wrong first row",
             "for i in old..g.keys.len() { g.first[i] = r.rows[a + g.first[i].to_u64()] }", ""),
    Mutation("unit_from", "every unit of a large row group starts at the same row",
             "u = Unit { group: g, from: e, rows: groups[g] - e }", "u = Unit { group: g, from: u.from, rows: groups[g] - e }"),
    Mutation("known_stale", "groups found through one dictionary are reused for the next",
             "if known.dict != l.dict || known.ids.len() < dict.len() {", "if known.ids.len() < dict.len() {"),
    Mutation("deaf_index", "the hash index never hears of the groups that numbers found in an array",
             "hash_from_now<K>(mut ix, g)\n    for i in 0..codes", "for i in 0..codes"),
    Mutation("long_block", "a row's number tells its block although the last one is longer than the others",
             "if rows > BLOCK || (b + 1 < blocks && rows != BLOCK)", "if b + 1 < blocks && rows != BLOCK"),
    Mutation("empty_register", "a key that is widened is read from a register that nobody filled",
             "// `fill` leaves such a lane where it is.\n        let own = source_lane(g, s, c, m, e.op)\n        if own.is_direct_words() || own.is_direct_views() { return base.Lane { ty: e.ty, ..own } }",
             "let own = source_lane(g, s, c, m, e.op)"),
    Mutation("old_digits", "codes of several keys keep their digits when there is more room for one",
             "code += left % k.digits[c].cap * unit", "code += left % caps[c] * unit"),
    Mutation("late_pack", "groups that were found by code are lost when keys have to be packed",
             "build_index<K>(mut ix, g, slots)", "reset_index(mut ix, slots)"),
    Mutation("stay_narrow", "integer sums stay in 64 bits when large values come",
             "bits < 1u64 << 32", "true"),
    Mutation("no_carry", "128-bit sums lose the carry",
             "acc[g * 2 + 1] += hi + carry", "acc[g * 2 + 1] += hi"),
    Mutation("heap_place", "a long string's view forgets where its bytes are",
             "View { a: v.a, b: at << 32 }", "View { a: v.a, b: 0 }"),
    Mutation("long_same", "long strings are equal if their lengths and first bytes are",
             """let i: u64 = 0
             while i + 8 < n {
                 if std.bytes.load_u64_le(xh, x.at() + i) != std.bytes.load_u64_le(yh, y.at() + i) { return false }
                 i += 8
             }
             std.bytes.load_u64_le(xh, x.at() + n - 8) == std.bytes.load_u64_le(yh, y.at() + n - 8)""", "true"),
    Mutation("sort_long", "long texts that begin the same keep the order they had",
             "if to - from <= FEW || c > CHUNKS { return compare_all(p, stacks, starts, mut s, from, to) }",
             "if c > CHUNKS { return }"),
    Mutation("carried_nulls", "columns that move along with a sort lose their nulls",
             "if flags[s.rows[i].to_u64()] == 0 { col.set_null(i) }", ""),
    Mutation("squeeze", "a bitmap loses zeros where most bits are set",
             "if few { out } else { ~out & low_bits(k) }", "if few { out } else { low_bits(k) }"),
    Mutation("unique_units", "every unit keeps the first row of its own groups",
             ".First => t >= old,", ".First => true,"),
    Mutation("alone_units", "a row counts as alone if it is so in its unit",
             ".Alone => matched[p].counts[t.to_u64()] == 1,", ".Alone => parts[u].counts[parts[u].order[i].to_u64()] == 1,"),
    Mutation("group_sizes", "groups are as large as in the unit that has them first",
             "= matched[p].counts[t.to_u64()] }", "= parts[u].counts[g] }"),
    Mutation("dense_carry", "a dense rank starts again where the sorted rows were cut",
             "if begin < from[r] { carry[r] } else { 0 }", "0u64"),
    Mutation("null_rank", "null has a rank",
             "k -= 1 valid[k] = 0", "k -= 1"),
    Mutation("half_quantile", "a quantile between two values is the lower one",
             "if x == y || part == 0.0 { x } else { part * (y - x) + x }", "x"),
    Mutation("same_words", "an aggregate that a step before had too keeps its value",
             "f.forget()\n    // Steps with other frames", "// Steps with other frames"),
    Mutation("not_not", "a filter turns the negation of a negation into never",
             "if f is .Not { return Val { op: args[0], plain: false, ..v.clone() } }", ""),
    Mutation("same_rows", "windows after a sort use the groups that rows were in before",
             "f.numbers = [] if along.len() > 0 && along.len() == live.len()", "if along.len() > 0 && along.len() == live.len()"),
    Mutation("cut_shift", "a block that begins within a byte of flags reads them from the byte's start",
             "shift: if bits || p.valid != 0 { at & 7 } else { 0 }", "shift: 0"),
    Mutation("cut_nulls", "a part of a column has as many nulls as all of it",
             "if p.nulls > 0 { q.count_nulls() }", ""),
    Mutation("few_rows", "a few rows keep the whole table alive that they are from",
             "if taken[i] > 0 && taken[i] < (st.size(i) + 1) / 2 { return false }", ""),
    Mutation("no_owner", "a result doesn't hold on to the frame whose column it shows",
             "owners.push_linear(move s)", "drop_owner(move s)"),
    Mutation("no_trim", "text from Arrow is kept beside our copy of it",
             "C.trim(at)", ""),
    Mutation("same_keys", "windows with other keys reuse the first numbers",
             "if f.numbers[i].keys == ops { return i }", "return i"),
    Mutation("join_once", "a join finds only one row of a key that is hashed",
             """} else { old += 1 }
             spots[i] = t.heads[h]
             }
             old == 0""", """}
             spots[i] = t.heads[h]
             }
             old == 0"""),
    Mutation("join_order", "the rows that a key finds come in another order if it has more than a unit of them",
             "let first = ix.shards[h >> 32].starts[h & 0xffffffff].to_u64() + inner", "let first = ix.shards[h >> 32].starts[(h & 0xffffffff) + 1].to_u64() - inner - k"),
    Mutation("join_shuffle", "the rows of a key are numbered from the end of a unit",
             "t.list[next[s].to_u64()] = (begins[u] + (if at.len() == 0 { j } else { at[j].to_u64() })).to_u32()",
             "t.list[t.starts[s + 1].to_u64() - 1 - (next[s] - t.starts[s]).to_u64()] = (begins[u] + (if at.len() == 0 { j } else { at[j].to_u64() })).to_u32()"),
    Mutation("join_nulls", "null keys match each other in a join of several keys",
             "for w in 0..base.words(n) { out.valid[w] &= to[i].valid[w] }", ""),
    Mutation("join_null_key", "a null key matches the key that has its bits",
             "for i in 0..out.len() { if !set(valid, i) { out[i] = null } }", ""),
    Mutation("turn_begin", "the rows of a larger right side are numbered from the start of their unit",
             "out[next[l].to_u64()] = begin + right[i]", "out[next[l].to_u64()] = right[i]"),
    Mutation("turn_lost", "a left join with an index of the left side forgets what found nothing",
             "sum += if ends[i] == 0 && keep { 1 } else { ends[i] }", "sum += ends[i]"),
    Mutation("turn_twice", "keys that repeat on the left find only their first row",
             "let (shard, once) = move m\n        ix.unique = ix.unique && once", "let (shard, once) = move m\n        ix.unique = true"),
    Mutation("fuse_span", "two rows of keys become the same number",
             "let span = high - low + 1\n", "let span = std.num.max(high - low, 1)\n        "),
    Mutation("fuse_room", "keys become one number although there aren't enough of them",
             "if room.mul_hi(span) != 0 || room * span >= rows.TOP { return .None }", ""),
    Mutation("far_order", "a join changes the order of its rows although someone sees it",
             "if !loose || !(how is .Inner) || g.settled() || j.once_right { return false }", "if !(how is .Inner) || g.settled() || j.once_right { return false }"),
    Mutation("far_twice", "a row of the side that streams meets only one of several",
             "if !x.words[0].once() { return .None }", ""),
    Mutation("far_picks", "a joined side that was sorted or cut before is read as it was",
             "through[i] = if rows[i] == NOWHERE { NOWHERE } else { s.picks[rows[i].to_u64()] }", "through[i] = rows[i]"),
    Mutation("far_groups", "after a left join, rows that found nothing are in the group of number 0",
             "if p != part || !every || keys[i].ty.kind() is .Float", "if p != part || keys[i].ty.kind() is .Float"),
    Mutation("fuse_outside", "a key beyond those of the other side is taken for another one",
             "out[i] = if d < span && out[i] != OUTSIDE { out[i] * span + d } else { OUTSIDE }", "out[i] = if out[i] != OUTSIDE { out[i] * span + d } else { OUTSIDE }"),
    Mutation("release_numbers", "the groups of a window are gone when the next step asks for them",
             "for n in f.numbers { if n.list >= u.since.picks { u.picks[n.list - u.since.picks] = true } }", ""),
    Mutation("release_beside", "a joined side is freed while rows are still looked up in it",
             "u.parts(f.beside)", ""),
    Mutation("skim_bound", "the bound of a sample leaves out the last of the rows that were asked for",
             "bound: best[sink.most - 1] }, .Boolean", "bound: best[sink.most - 1] - 1 }, .Boolean"),
    Mutation("skim_nulls", "a sort that begins with nulls loses them if only its first rows are read",
             "if !base.has(to.valid, i) { to.words[i] = if by.last { std.u64.MAX } else { 0 } }", "if !base.has(to.valid, i) { to.words[i] = std.u64.MAX }"),
    Mutation("join_unmet", "a full join forgets the rows of the other frame that nothing met",
             "let lone: Vec<u32> = if how is .Full { unmet(ix.rows, right) } else { [] }", "let lone: Vec<u32> = []"),
    Mutation("join_begin", "a unit of a join begins at the rows of the first",
             "copy_rows(parts[u].left.view_of()[skip..skip + n], begins[u], mut out[j..j + n])", "copy_rows(parts[u].left.view_of()[skip..skip + n], 0, mut out[j..j + n])"),
    Mutation("gather_null", "rows that a join found nothing for get the values of the first row",
             "r.nulls = !all_there(picks)", "r.nulls = false"),
    Mutation("forked_pages", "after a fork, memory goes back in name only",
             "if (!shared || mmap(", "if (1 || mmap("),
    Mutation("never_stale", "memory that a busy process doesn't need stays for good",
             "t - slots[*from - 1].freed < STALE", "1"),
    Mutation("kept_over", "memory that is kept doesn't make way for the limit",
             "if (room < most) most = room;", "(void)room;"),
    Mutation("gives_up_once", "only the first query that is over the limit stops",
             "atomic_compare_exchange_strong(&gives_up, &self, 0);", "(void)self;"),
    Mutation("limit_unseen", "a query over the limit goes on",
             "in_use <= limit || ", "1 || "),
    Mutation("entry_null", "a null doesn't pass a test that is done by entry",
             "(m.masks[w] & l.valid[w]) | (null & ~l.valid[w])", "m.masks[w] & l.valid[w]"),
    Mutation("entry_stale", "a dictionary's answers are taken for the next one",
             "if m.answers[t].dict != dict {", "if m.answers[t].dict == 0 {"),
    Mutation("entry_fails", "a value that a test fails for just does not pass",
             "if done.is_err() || m.slots[i].bad.any { return ([], false) }", "if done.is_err() { return ([], false) }"),
    Mutation("entry_two", "a test of two columns is done by the entries of one",
             "if found.is_some() || prog.ops[i].ty is .Boolean { return .None }", "if prog.ops[i].ty is .Boolean { return .None }"),
    Mutation("marks_begin", "every batch of a unit gets the marks of the first",
             "m.kept = base.shift_bits(marks, at, m.rows,", "m.kept = base.shift_bits(marks, 0, m.rows,"),
    Mutation("lent_stale", "a chunk is read with the dictionary of the one before",
             "let known = pages.data.len() > 0 && r.chunk == c.start + 1 && (", "let known = pages.data.len() > 0 && r.chunk != 0 && ("),
    Mutation("bits_place", "the bitmap of a unit's keys lands where the whole begins",
             "let (a, b) = ((from - first) / 64, (from - start) / 64)", "let (a, b) = ((from - first) / 64, 0u64)"),
    Mutation("bits_spelled", "a bitmap that is turned back into keys forgets where its words are",
             "s.plain(start_of(h.low) + w * 64 + left.trailing_zeros())", "s.plain(start_of(h.low) + left.trailing_zeros())"),
    Mutation("picks_part", "every part of a list is looked up from the start",
             "list.view_of()[k * PICKS..k * PICKS + out.len()]", "list.view_of()[0..out.len()]"),
    Mutation("rise_break", "keys that stop to ascend between two batches are still taken to ascend",
             "if (keys[0] ^ mask) < (last ^ mask) || !ascends(", "if !ascends("),
    Mutation("reach_overlaps", "units whose ranges overlap are not combined",
             "if all[i + 1].0 < key { return .None }", "if all[i + 1].0 < key && all.len() > 99 { return .None }"),
    Mutation("border_twice", "a group that units share is written by each of them",
             "without[l.units[i]].push(l.groups[i])", "if i > 9 { without[l.units[i]].push(l.groups[i]) }"),
    Mutation("border_lost", "a group that units share has only the rows of the first",
             "for i in 1..l.units.len() {\n        for c", "for i in 2..l.units.len() {\n        for c"),
    Mutation("foresee_name", "the key of a later join is looked up under the name that it has after the join",
             "return .Some((k, false, replaced(now, theirs)))", "return .Some((k, false, now.clone()))"),
    Mutation("foresee_window", "a later join leaves out rows that a window in between looks at",
             "if name != \"group_by\" && any_wide(args)? { break }\n        match name {\n            \"filter\" | \"drop\" | \"sort\" => (),\n            \"rename\" => now = replaced(now, olds(options)),\n            \"select\" | \"with_columns\" => {\n                let .Some(x) = before_project(now, args, name == \"with_columns\")? else { break }\n                now = move x\n            },\n            \"group_by\" => {\n                let .Int(keys) = options[0] else { break }\n                let .Some(x) = before_project(now, args[0..keys.to_u64()], false)? else { break }\n                now = move x\n            },",
             "match name {\n            \"filter\" | \"drop\" | \"sort\" | \"share\" => (),\n            \"rename\" => now = replaced(now, olds(options)),\n            \"select\" | \"with_columns\" => {\n                let .Some(x) = before_project(now, args[0..0], true)? else { break }\n                now = move x\n            },\n            \"group_by\" => break,"),
    Mutation("foresee_left", "rows without a match are left out although a later join may take them",
             "a.join.how is .Some(.Inner) || a.join.how is .Some(.Semi)) { return .None }", "a.join.how is .Some(.Inner) || a.join.how is .Some(.Semi) || a.join.how is .Some(.Left)) { return .None }"),
    Mutation("roll_reach", "a lot of rows lacks one that its first window reaches",
             "let first = a - std.num.min(reach.size - 1 - reach.ahead, a)", "let first = a - std.num.min((reach.size - 1 - reach.ahead) / 2, a)"),
    Mutation("roll_ahead", "a lot of rows lacks those behind it that a centered window reaches",
             "let end = b + std.num.min(reach.ahead, c.g.rows - b)", "let end = b"),
    Mutation("roll_edges", "windows outside a lot, which lack rows, fail the query if their sums don't fit",
             "has[i] == 0 || i < r.from || i >= r.end || fits", "has[i] == 0 || fits"),
    Mutation("roll_run", "a window takes the whole run before it and not just the end",
             "joined(how, r.back[within], front)", "joined(how, r.back[within - 1], front)"),
    Mutation("roll_least", "a window with one value too few has a result",
             "if count < r.reach.least {", "if count + 1 < r.reach.least {"),
    Mutation("roll_state", "a stack doesn't go on from what the ones before it came to",
             "        r.low = states[u].0\n", "        r.low = states[0].0\n"),
    Mutation("roll_carry", "the sum of a stack loses what doesn't fit one word",
             "        r.high = r.high.wrapping_add(x.1)\n", ""),
    Mutation("fill_near", "a gap at the start of a stack isn't filled from the one before",
             "        near[u] = last\n", ""),
    Mutation("fill_limit", "a gap is filled from one row further away than the limit",
             "if gap <= most && gap", "if gap <= most + 1 && gap"),
    Mutation("order_ignored", "first and last over groups take no notice of order_by",
             'w.order.len() == 0 || !(name == "first" || name == "last")', "true"),
    Mutation("order_rank", "rank doesn't settle ties by order_by",
             "    if ties is .Ordinal {\n        for i in 0..order.by.len() {", "    if ties is .Ordinal {\n        for i in 0..0 {"),
    Mutation("order_down", "order_by takes no notice of descending",
             "out.by.push(rows.By { ty: x.ty, down: w.down,", "out.by.push(rows.By { ty: x.ty, down: false,"),
    Mutation("sweep_across", "text is found that begins in one row and ends in the next",
             "if at < start || at + m > end { continue }", "if at < start { continue }"),
    Mutation("sweep_same", "three bytes of a longer text are taken for all of it",
             "if at < past || (m > 3 && !same(heap, at, first)) { continue }", "if at < past { continue }"),
    Mutation("sweep_last", "the last place where a text may begin is left out",
             "for i in 0..ends - block { if heap", "for i in 0..ends - block - 1 { if heap"),
    Mutation("sweep_middle", "only the first and last eight bytes of a long literal are compared",
             " && (m <= 16 || std.bytes.starts_with(heap[at..at + m], t))", ""),
    Mutation("sweep_brief", "texts that lie in their views aren't searched beside long ones",
             "if !whole || (brief > 0 && first.len <= base.INLINE) {", "if !whole {"),
    Mutation("sweep_sparse", "a search over a whole buffer doesn't check that the rows lie in order",
             "let whole = sum > 0 && ascend && sum", "let whole = sum > 0 && sum"),
    Mutation("chain_lines", "`.*` goes on after the end of a line",
             "if cut > done {\n", "if cut > t.len() {\n"),
    Mutation("flags_only", "a column that is counted and also read has no values",
             "nulls = nulls && (c.fold is .Count || c.fold is .Rows || c.source != i)", "nulls = nulls && (c.fold is .Count || c.fold is .Rows || c.source != i || t.cells.len() > 1)"),
    Mutation("flags_nulls", "a count takes the rows for null that found nothing, but not the nulls that others found",
             "for b in 0..s.blocks() { if s.column(b, column).valid.len() > 0 { return false } }\n    find_missing", "find_missing"),
    Mutation("few_tail", "a count for a few groups leaves out the last rows of a batch",
             "for i in whole * WAYS..ids.len() { if valid.len() == 0 || set(valid, i) { to[ids[i].to_u64()] += 1 } }", ""),
    Mutation("few_stale", "a batch adds the row counts of the batch before",
             "mut out: [u64]) { for i in 0..ways.len() { ways[i] = 0 }", "mut out: [u64]) {"),
    Mutation("few_nulls", "a sum for a few groups takes nulls for values",
             "to[at] = Step.step<S>(to[at], xs[k] & (0 - ((bits >> k) & 1)))", "to[at] = Step.step<S>(to[at], xs[k])"),
    Mutation("marks_null", "a null key is found by a join's bitmap",
             "if flags.len() > 0 { for i in 0..base.words(n) { out[i] &= flags[i] } }", ""),
    Mutation("narrow_carry", "a second test loses the verdicts that lie in the next word",
             "if at + n > 64 { bits |= hits[(k >> 6) + 1] << (64 - at) }", ""),
    Mutation("unpack_top", "only half of the packed codes are compared with the size of the dictionary",
             "std.simd.u32x4.max(top, std.simd.u32x4.max(x, y))", "std.simd.u32x4.max(top, x)"),
    Mutation("brief_float", "a group shows the zero of another row, as its key was compared once for a joined table",
             "f.rel.cols[lane].shelf != part || keys[i].ty.kind() is .Float ||", "f.rel.cols[lane].shelf != part ||"),
    Mutation("brief_nowhere", "rows that a left join found nothing for get the key of the last row",
             "if x == base.NOWHERE { return [] }", "if x == base.NOWHERE { continue }"),
    Mutation("brief_spots", "keys that a number stands for come out in the wrong columns",
             "spot = .Some(base.Spot { shelf: b + 1, column: briefs[b].columns[j] })", "spot = .Some(base.Spot { shelf: b + 1, column: briefs[b].columns[0] })"),
    Mutation("rise_forgotten", "groups that were numbered without an index are missing from it",
             "if !(ix.mode is .Hashed) && g.keys.len() > 0 {", "if ix.mode is .Direct && g.keys.len() > 0 {"),
    Mutation("lz_back", "an LZ4 match begins before the last one ends",
             "std.num.min(x.leading_zeros() >> 3, room)", "x.leading_zeros() >> 3"),
    Mutation("lz_stop", "a long LZ4 match is a byte too long",
             "8 + alike(src, p + 8, c + 8, end - 5) })", "9 + alike(src, p + 8, c + 8, end - 5) })"),
    Mutation("lz_long", "LZ4 literals of just 15 bytes have no length of their own",
             "if ll < 15 && ml < 15 {", "if ll <= 15 && ml < 15 {"),
    Mutation("near_size", "numbers half a range apart are the same entry of a dictionary",
             "1 << (64 - (r.high - r.low).leading_zeros())", "1 << (63 - (r.high - r.low).leading_zeros())"),
    Mutation("whole_nulls", "nulls are written to a Parquet file as values",
             "if pieces.len() == 1 && nulls == 0 && ty.width() == size", "if pieces.len() == 1 && ty.width() == size"),
    Mutation("text_end", "text at the end of a heap is copied from beyond it",
             "if src + n + SLACK <= from.len() {", "if src + n <= from.len() {"),
    Mutation("text_place", "every long text of a batch begins where the first one does",
             "        at += n\n    }\n    heap.truncate(begin + long)", "    }\n    heap.truncate(begin + long)"),
    Mutation("front_ties", "rows that tie with the last of the first ones are dropped though another key orders them",
             "if x > w.bound { continue }", "if x >= w.bound { continue }"),
    Mutation("front_nulls", "a null is dropped because numbers of its word came before",
             "let beyond = s.only && w.full && !w.nulls && !text", "let beyond = s.only && w.full && !text"),
    Mutation("front_unit", "the first rows of a sort are numbered within their unit",
             "// What a worker handed over rests, so the numbers go to a list of their own.\n            if from > 0 { out[u].rows = [r + from for r in out[u].rows] }", ""),
    Mutation("packed_unit", "the same for several keys",
             "for u in 0..out.len() {\n        if from > 0 { out[u].rows = [r + from for r in out[u].rows] }", "for u in 0..out.len() {"),
    Mutation("packed_nulls", "a packed null takes the code of a value the sample saw",
             "if !valid { return f.null }", "if !valid { return 0 }"),
    Mutation("packed_prefix", "a packed key that does not fit writes its low bits over the keys before it",
             "let down = std.num.max(f.at + f.bits, 64u64) - 64\n    for i in 0..xs.len() {\n        xs[i] |= (pack_code(f, ys[i], base.has(flags, i)) >> down) << up",
             "let down = 0u64\n    for i in 0..xs.len() {\n        xs[i] |= (pack_code(f, ys[i], base.has(flags, i)) >> down) << up"),
    Mutation("packed_shared", "values that the sample missed share a code, and the next key orders them",
             "closed = close_strays(s.pack[0], flags.view_of(), w.loaded.words.view_of()[0..n], mut w.open.slice_mut(0, n), false)", "closed = false"),
    Mutation("packed_shared_later", "the same for the values of a later key",
             "if k + 1 < s.pack.len() { closed = close_strays(s.pack[k], more.view_of(), words.view_of(), mut w.open.slice_mut(0, n), closed) }", ""),
    Mutation("middle_edge", "a quantile that a sample misses is taken from its neighbours",
             "if rank < z.below { return .None }", "if rank < z.below { return .Some(z.low) }"),
    Mutation("lanes_null", "a null is the least of a column's numbers",
             "at[k] = Step.step<S>(at[k], (xs[i * 16 + k] & there) | (start & ~there))", "at[k] = Step.step<S>(at[k], xs[i * 16 + k] & there)"),
    Mutation("spread_mean", "batches of a variance forget how far apart their means lie",
             "add_moments(mut acc, 0, count, mean, squared)", "add_moments(mut acc, 0, count, 0.0, squared)"),
    Mutation("window_overlap", "the two halves of a window's extreme leave a row out",
             "r.back.view_of()[size - wide..size - wide + n], mut out", "r.back.view_of()[0..n], mut out"),
    Mutation("window_piece", "a window's rows are found from the wrong end of a piece",
             "let at = from + ahead + j + 1", "let at = ahead + j + 1"),
    Mutation("short_cut", "a short text cut from its ninth byte on keeps the first",
             "low = high >> ((from - 8) * 8)", "low = high"),
    Mutation("divide_digits", "division by a constant is one digit short",
             "for _ in 0..63 + k {", "for _ in 0..62 + k {"),
    Mutation("zero_signs", "zeros of two signs are different values",
             "rows.Pile { by: by.to_vec(), different }", "rows.Pile { by: by.to_vec(), different: false }"),
    Mutation("short_join", "short texts that together have more than eight bytes lose some",
             "high |= (high2 << (n * 8)) | (low2 >> (64 - n * 8))", "high |= high2 << (n * 8)"),
    Mutation("short_case", "the character after z has another case",
             "0x0505050505050505", "0x0404040404040404"),
    Mutation("read_null", "a null comes back from a sort as a number",
             "if out[i] == f.null { last.push(i.to_u32()) }", ""),
    Mutation("row_start", "a group's first row counts from the start of its unit",
             "xs.push(start.wrapping_add(g.first[i]).to_u64())", "xs.push(g.first[i].to_u64())"),
    Mutation("row_merged", "a group's first row counts from the start of its unit if one thread combines the units",
             "let row = x.start.wrapping_add(x.groups.first[i]).to_u64()", "let row = x.groups.first[i].to_u64()"),
    Mutation("row_filter", "the first row of a group is found among all rows and not those that a filter left",
             "if briefs > 0 || !(f.kind is .Table) || !f.settled() || f.rel.rows", "if briefs > 0 || !(f.kind is .Table) || f.rel.rows"),
    Mutation("slot_null", "null shares a slot with the greatest key",
             "if !set(valid, i) { out[i] = r.span.to_u32() }", "if !set(valid, i) { out[i] = (r.span - 1).to_u32() }"),
    Mutation("slot_full", "a unit stops to note first rows when all but one of the slots have one",
             "if had == first.len() { had }", "if had + 1 >= first.len() { had }"),
    Mutation("slot_unit", "a slot belongs to the unit that has it last",
             "at[i] = std.num.min(at[i], if first[i] == NONE { std.u64.MAX } else { unit | first[i].to_u64() })", "at[i] = if first[i] == NONE { at[i] } else { unit | first[i].to_u64() }"),
    Mutation("slot_sign", "narrow sums lose their sign when units are combined",
             "add_wide(mut acc, i, xs[i], sign(xs[i]))", "add_wide(mut acc, i, xs[i], 0)"),
    Mutation("shared_count", "a count of values goes on as one of rows after the first null",
             "w.shares[c] = false\n        w.groups.cells[c] = w.plain.clone()", "shared = true\n        continue"),
    Mutation("shared_late", "a count starts again when it meets its first null",
             "w.shares[c] = false\n        w.groups.cells[c] = w.plain.clone()", "w.shares[c] = false"),
    Mutation("slot_start", "the first row of a slot counts from the start of its unit when rows are numbered",
             "if first[i] == NONE { NONE } else { first[i] + start }", "first[i]"),
    Mutation("slot_rank", "groups are numbered by their first rows, of which those in the same 64 rows are one",
             "let g = before[w] + (bits[w] & ((1u64 << (x & 63).to_u64()) - 1)).popcount().to_u32()", "let g = before[w]"),
    Mutation("slot_count", "a group has as many rows as in the last unit that has it",
             "all[i] += counts[i]", "all[i] = counts[i]"),
    Mutation("known_null", "null shares a slot with the last key of a shared table",
             "let null = g.keys.len().to_u32()\n    let known", "let null = g.keys.len().to_u32() - 1\n    let known"),
    Mutation("known_late", "a key that a shared table doesn't have shares a slot with null",
             "out[from] = (c.groups.keys.len() + 1).to_u32() + id", "out[from] = c.groups.keys.len().to_u32() + id"),
    Mutation("known_lost", "keys that a shared table doesn't have are left out",
             "if some { tables.push(merge_more<K>(s, mut parts)) }", "if some { let _ = merge_more<K>(s, mut parts) }"),
    Mutation("known_key", "a sparse integer is shown as the distance from the least",
             "} else if s.catalog.len() > 0 { t.groups.keys.push(Key.tag<K>(s.catalog[0].groups.keys[slot], 0)) }\n        else {", "} else {"),
    Mutation("kept_unit", "a group that a worker kept seems to come from the first unit of its table",
             "eras[e + 1].from <= row { e += 1 }", "eras[e + 1].from <= row && e > 99 { e += 1 }"),
    Mutation("kept_first", "a group is where the first worker that kept its table has it",
             "{ at[id] = std.num.min(at[id], x) }", "{ at[id] = std.num.min(at[id], std.u64.MAX) }"),
    Mutation("kept_codes", "a table that goes on takes the codes of a unit for those of the one before",
             "fn Keyed.go_on(mut k: Keyed) {\n    k.known.dict = 0", "fn Keyed.go_on(mut k: Keyed) {"),
    Mutation("kept_lost", "what a worker has kept is lost when a unit is different", "let eras: Vec<Era> = if w.eras.len() > 1 {", "let eras: Vec<Era> = if w.eras.len() > 9999 {"),
    Mutation("kept_float", "sums of floats depend on who had which unit", ".Rows | .Count | .SumI | .SumU | .MinI | .MaxI", ".Rows | .Count | .SumF | .SumI | .SumU | .MinI | .MaxI"),
    Mutation("near_long", "long texts are told apart by their places alone", " && (a.a & 0xffffffff) <= base.INLINE }", " }"),
    Mutation("near_null", "the empty text finds the group of the null key", "keys[i]) || id == null { return i }", "keys[i]) { return i }"),
    Mutation("half_second", "only the first factor has to fit 32 bits", "over |= (p.to_u64() ^ x) | (q.to_u64() ^ y)", "over |= p.to_u64() ^ x"),
    Mutation("half_unsigned", "factors without a sign may be longer", "over |= (x | y) >> 32", "over |= (x & y) >> 32"),
    Mutation("region_two", "a region in two blocks is read as if it were in one", "if s.starts[b + 1] >= end { take_cells", "if s.starts[b + 1] >= end || s.starts[b + 2] >= end { take_cells"),
    Mutation("region_apart", "a region in three blocks is read as if it were in two", "else if s.starts[b + 2] >= end { take_two", "else if s.starts[b + 2] >= 0 { take_two"),
    Mutation("region_text", "long texts of a table in several blocks come from its first", "View.keep(v, s.column(k, column).heap, mut t.heap)", "View.keep(v, s.column(b, column).heap, mut t.heap)"),
    Mutation("region_none", "rows that are nowhere are the first row", "flag_more(mut c, 0, n, places)\n    c.rows = n\n    c.heap = move heap", "c.rows = n\n    c.heap = move heap"),
    Mutation("sort_odd", "a zero that was negative comes back positive", "{ odd |= x ^ base.canonical(x) }", "{ odd |= x ^ x }"),
    Mutation("sort_late", "odd floats of a batch take the place of those before it", "if w.now.keys[i].raw.len() == 0 { w.now.keys[i].raw = floats_of(w.now.keys[i].words) }", ""),
    Mutation("cut_behind", "words behind the last cut go to the first ranges", "c.before.push(cuts.len().to_u16())", "c.before.push(0)"),
    Mutation("cut_low", "words below the first cut go to the last range", "(if x < low { 0 } else { x - low })", "(x - low)"),
    Mutation("sort_parts", "columns that moved along are looked for in the old table", "        f.rel.parts = [move all]\n", "        f.rel.parts.push(move all)\n"),
    Mutation("shift_side", "a shift up puts the gap first",
             "let (first, second) = if down {", "let (first, second) = if down || lost > 0 {"),
    Mutation("shift_null", "a shift of a constant fills the gap with that constant",
             "if z.lit is .Some(.Null) { c = base.Column.nulls_of(field.ty, n) }", "if !(f.prog.ops[z.op].act is .Constant { .. }) { c = base.Column.nulls_of(field.ty, n) }"),
    Mutation("loose_ends", "a join mixes its rows up in front of an aggregate that asks for the first", "if r is .First || r is .Last { return false }", ""),
    Mutation("loose_ties", "a join mixes its rows up in front of a sort that leaves ties", "for x in keys { if !by.contains(x) { return false } }", ""),
    Mutation("loose_made", "a new column with a key's name passes for the key", "for a in args { if keys.contains(name_of(a)?) { return false } }", ""),
    Mutation("loose_zero", "a group shows another zero than its first row has", "if found[k].fields[place_of(found[k].fields, n)].ty.kind() is .Float { return false }", ""),
    Mutation("loose_cut", "a join mixes its rows up in front of a slice", '"drop" => (), "join" => if keys', '"drop" | "slice" => (), "join" => if keys'),
    # Two rows seldom have the same hash by chance, so these make some that do.
    Mutation("hash_trust", "rows with the same hash are taken to have the same keys",
             "if same.contains(false) { .None }", "if false { .None }", ((HASHED, HASHED + "\n        for i in 0..n / 2 { w.hashes[i * 2] = w.hashes[i * 2 + 1] }"),)),
    Mutation("hash_unit", "rows that share a hash go unnoticed within a table",
             "if s.hashed {", "if false {", ((HASHED, HASHED + "\n        if w.to.hits == 0 { w.hashes[0] = w.hashes[1] }"),)),
    Mutation("hash_tables", "rows that share a hash go unnoticed if they are in two tables",
             "if hashed { let firsts", "if false { let firsts", ((HASHED, HASHED + "\n        if w.to.hits == 0 { w.hashes[0] = 1 }"),)),
    Mutation("hash_rows", "rows that share a hash go unnoticed after a table was given up",
             "if hashed { note_alike(m.ids", "if false { note_alike(m.ids", ((HASHED, HASHED + "\n        if w.to.spilling { w.hashes[0] = w.hashes[1] }"),)),
    Mutation("rule_null", "a rule that is null counts as broken",
             "if args[k].valid.len() > 0 { fails[k] &= args[k].valid[w] }", ""),
    Mutation("rule_where", "a row whose rule is null is rejected",
             "if scratch.nulls { x &= scratch.valid[w] }", ""),
    Mutation("rule_errors", "a warning rejects a row",
             "if k < errors { fails[w] |= x }", "fails[w] |= x"),
    Mutation("rule_known", "a set of broken rules gets the text of another one in its place",
             "if known[place].set != set {", "if known[place].set == 0 {"),
    Mutation("rule_many", "with more than 64 rules a row has the reasons of the last one with the same first 64",
             "if args.len() > 64 {", "if args.len() > 255 {"),
    Mutation("fork_filter", "rows that a filter removed come back when a batch is divided",
             "append<u64>(mut sel, l.sel)\n        narrow(mut sel.view_of_mut(), hits)", "append<u64>(mut sel, l.sel)"),
    Mutation("fork_end", "the last batch of good rows goes on past its end",
             "w.fails[i] = ~w.fails[i] & low_bits(n - i * 64)", "w.fails[i] = ~w.fails[i]"),
    Mutation("whole_valued", "a column whose values matter isn't read if it has no nulls",
             "s.whole.push(!valued[i] && s.rows[g] > 0", "s.whole.push(s.rows[g] > 0"),
    Mutation("whole_nulls", "a column that has some nulls is taken to have none",
             "if s.nulls is .Some(n) { n == 0 } else { false }", "if s.nulls is .Some(n) { n < c.values } else { false }"),
    Mutation("whole_unknown", "a column whose nulls the file doesn't count is taken to have none",
             "if s.nulls is .Some(n) { n == 0 } else { false }", "if s.nulls is .Some(n) { n == 0 } else { true }"),
    Mutation("whole_never", "a column that is only asked for its nulls is read although the file says that it has none",
             "s.whole.push(!valued[i] && s.rows[g] > 0", "s.whole.push(false && s.rows[g] > 0"),
    Mutation("valued_nulls", "an operation gets the values of a column of which only the nulls were asked for",
             "if !(f is .IsNull) { for a in args { mark_lane", "if f is .Add { for a in args { mark_lane"),
    Mutation("read_nulls", "the sink gets a column from an operation that only took its nulls",
             "== m.turn && g.prog.ops[e.op].act is .Lane(x) && g.read[g.place[x]]", "== m.turn"),
    Mutation("parted_rows", "what a shard found goes to the first rows of the unit and not to those that asked",
             "{ hits[at[i].to_u64()] = found(p, heads[i]) }", "{ hits[i] = found(p, heads[i]) }"),
    Mutation("parted_nulls", "nulls that are equal don't meet if the index has no room",
             "if s.nulls_equal && s.index[0].shards[last].heads.len() > 0 {", "if false {"),
    Mutation("parted_twice", "a key that several rows have meets one of them if the sides are swapped",
             "if once { return rows.Pairs { rows, left: move a, right: move b } }", "return rows.Pairs { rows, left: move a, right: move b }"),
    Mutation("parted_checks", "validate= doesn't look at keys that have no room",
             "if j.once_right && !once { fail", "if false { fail"),
    Mutation("parted_reduced", "a semi join that can't test the rows as they are read keeps all of them",
             "j.nulls_equal, ours.rows, how is .Anti)? && only", "j.nulls_equal, ours.rows, how is .Anti)? || only"),
    Mutation("region_nulls", "rows that are copied by region lose their nulls",
             "out[i] = if v.valid.len() == 0 { 1 } else {", "out[i] = if v.valid.len() != 1 { 1 } else {"),
    Mutation("region_moved", "texts that are copied by region are those of the first one",
             "v.moved(v.at() - start + base)", "v.moved(v.at() - start)"),
    Mutation("spill_place", "a block that went to a file comes back as another one",
             "mmap(p, n, FILED_PAGES, MAP_PRIVATE | MAP_FIXED, f, at) != MAP_FAILED", "mmap(p, n, FILED_PAGES, MAP_PRIVATE | MAP_FIXED, f, 0) != MAP_FAILED"),
    Mutation("union_dicts", "dictionaries of files that lack columns get the same numbers, so what was found in one is taken for another",
             "for r in mut readers { r.dicts = c.dicts }",
             "for i in 0..std.num.min(readers.len(), c.readers.len()) { readers[i].dicts = c.readers[i].dicts }"),
    Mutation("union_order", "types of a union widen in the order of the files, so the outcome depends on it",
             "if c == DEAD || files[k][c].ty != ty { continue }", "if c == DEAD || ty != .Float64 { continue }"),
    Mutation("union_floats", "the integers of the first dictionary stand in for those of all that follow as floats",
             ".Codes => if convert && w.dict != l.dict {", ".Codes => if convert && w.words.len() == 0 {"),
    Mutation("union_bounds", "statistics are asked about the column that lies where the union has the one of the filter",
             "out.push(base.Bound { column: t.at, ..b.clone() })", "out.push(b.clone())"),
    Mutation("union_texts", "a contract judges a column that a file lacks by the text of another",
             'for j in 0..f.judged.len() { s.to[k].push(at.get_cloned_str("${f.mark}t$j") ?? DEAD) }',
             "for j in 0..f.judged.len() { s.to[k].push(at.len() - 1) }"),
]


class Unplantable(Exception):
    pass


def locate(tree: Path, old: str) -> tuple[Path, re.Match]:
    pattern = re.compile(r"\s+".join(map(re.escape, old.split())))
    engine = [p for p in sorted((tree / "engine").rglob("*.blood")) if p.is_file() and not p.name.endswith("_tests.blood")]
    sources = engine + sorted((tree / "csrc").glob("*.c"))
    found = [(path, match) for path in sources for match in pattern.finditer(path.read_text())]
    if len(found) != 1:
        raise Unplantable(f"its code occurs {len(found)} times in the engine, not once: {' '.join(old.split())[:90]}")
    return found[0]


def build(tree: Path, name: str, mutation: Mutation | None) -> Path:
    """Copy the engine's sources to a folder of their own, plant the bug and build."""
    copy = WORK / name
    shutil.rmtree(copy, ignore_errors=True)
    for part in ("engine", "csrc", "src", "build_engine.py", "small_cc.py"):
        source = tree / part
        copy.mkdir(parents=True, exist_ok=True)
        if source.is_dir():
            shutil.copytree(source, copy / part, ignore=shutil.ignore_patterns("__pycache__", "*.so"))
        else:
            shutil.copy(source, copy / part)
    if mutation:
        for old, new in ((mutation.old, mutation.new), *mutation.also):
            path, match = locate(copy, old)
            text = path.read_text()
            path.write_text(text[:match.start()] + new + text[match.end():])
    done = subprocess.run([sys.executable, "build_engine.py"], cwd=copy, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if done.returncode:
        raise Unplantable(f"the engine doesn't build with it:\n{done.stdout[-1500:]}")
    return copy


def whole_suite(copy: Path, parts: int) -> tuple[list[str], str]:
    """The same as `suite`, in several processes."""
    with ThreadPoolExecutor(parts) as pool:
        done = list(pool.map(lambda i: suite(copy, f"--shard={i}/{parts}", part=str(i)), range(parts)))
    clean(copy)
    return [f for failed, _ in done for f in failed], next((trouble for _, trouble in done if trouble), "")


_PRUNE = threading.Lock()


def prune_cache():
    """Blood keeps about 170 MB per planted bug. Two gigabytes is enough for two builds at once."""
    blood = os.environ.get("BLOOD") or str(Path.home() / ".blood/bin/blood")
    with _PRUNE:
        subprocess.run([blood, "cache", "prune", "--max-gb", "2"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def clean(copy: Path):
    for part in ("engine", "build", *(p.name for p in copy.glob("tmp*"))):  # over 500 MB, and pytest would keep the files of its last three runs
        shutil.rmtree(copy / part, ignore_errors=True)
    prune_cache()


def suite(copy: Path, *options, part="") -> tuple[list[str], str]:
    """The tests that fail with the engine in `copy`, and how the run ended if it didn't end well."""
    env = {**os.environ, "PYTHONPATH": str(copy / "src")}
    used = subprocess.run([sys.executable, "-c", "import platelet; print(platelet.__file__)"], env=env, text=True, capture_output=True)
    if not used.stdout.startswith(str(copy)):
        raise Unplantable(f"the suite would not test this copy but {used.stdout or used.stderr}")
    # Everything but what Polars has to pass, random pipelines and the tests of the tests.
    files = [str(p) for p in sorted(TESTS.glob("test_*.py"), key=lambda p: (p.stem != "test_parity", p)) if p.stem != "test_judge"]
    command = [sys.executable, "-m", "pytest", *files, "-q", "--tb=no", "-rfE", "-p", "no:cacheprovider", f"--basetemp={copy / ('tmp' + part)}",
               "-k", "platelet or not test_parity", *options]
    try:
        run = subprocess.run(command, cwd=ROOT, env=env, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=600)
    except subprocess.TimeoutExpired:
        return [], "hangs"
    finally:
        if not part:
            clean(copy)
    (copy / f"suite{part}.log").write_text(run.stdout)
    failed = [line.split(" ", 1)[1].split("] - ")[0].strip() for line in run.stdout.splitlines() if line.startswith(("FAILED ", "ERROR "))]
    failed = [f + "]" if "[" in f and not f.endswith("]") else f.split(" - ")[0] for f in failed]
    if run.returncode == 1 and not failed:  # conftest.py ends a run that is stuck with this number, too
        return [], "gets stuck"
    if run.returncode in (0, 1):
        return failed, ""
    return failed, f"crashes (exit {run.returncode})" if run.returncode < 0 else f"pytest exit {run.returncode}"


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--only", metavar="NAME,...")
    parser.add_argument("--shard", metavar="I/N", help="try every Nth bug starting at I (0/4 is the first of four)")
    parser.add_argument("-j", type=int, default=3, metavar="N", help="bugs to try side by side (default 3)")
    parser.add_argument("--tree", type=Path, default=ROOT, metavar="DIR", help="the engine to plant them in (default: this repository)")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    wanted = set(args.only.split(",")) if args.only else {m.name for m in MUTATIONS}
    if unknown := wanted - {m.name for m in MUTATIONS}:
        parser.error(f"no such mutation: {', '.join(sorted(unknown))}")
    mutations = [m for m in MUTATIONS if m.name in wanted]
    if args.shard:
        try:
            index, parts = map(int, args.shard.split("/"))
        except ValueError:
            parser.error(f"--shard wants I/N, not {args.shard!r}")
        if parts <= 0 or not 0 <= index < parts:
            parser.error(f"--shard {args.shard} is out of range")
        mutations = [m for i, m in enumerate(mutations) if i % parts == index]

    unplantable = {}
    for m in mutations:
        try:
            for old in (m.old, *(old for old, _ in m.also)):
                locate(args.tree, old)
        except Unplantable as e:
            unplantable[m.name] = str(e)
            print(f"{m.name:12} CAN'T BE PLANTED: {e}")
    if args.check or len(unplantable) == len(mutations):
        sys.exit(bool(unplantable))

    baseline, trouble = whole_suite(build(args.tree.resolve(), "unchanged", None), 2 * args.j)
    if trouble:
        sys.exit(f"without any mutation, the suite {trouble}: see the logs in {WORK / 'unchanged'}")
    print(f"{'unchanged':12} fails {len(baseline)} tests, which are left out below", flush=True)
    leave_out = [f"--deselect={test}" for test in baseline]

    def attempt(m):
        start = time.monotonic()
        try:
            failed, trouble = suite(build(args.tree.resolve(), m.name, m), f"--maxfail={ENOUGH}", *leave_out)
        except Unplantable as e:
            return m, "CAN'T BE PLANTED", str(e)
        if trouble.startswith("pytest"):
            return m, "CAN'T BE JUDGED", f"{trouble}: see {WORK / m.name / 'suite.log'}"
        if not failed and not trouble:
            return m, "SURVIVED", m.bug
        count = f"{len(failed)}{'+' * (len(failed) >= ENOUGH)} tests"
        return m, "caught", f"{trouble or count} in {time.monotonic() - start:.0f} s; {failed[0].split('::')[-1] if failed else ''}"

    bad = bool(unplantable)
    with ThreadPoolExecutor(args.j) as pool:
        for m, verdict, detail in pool.map(attempt, [m for m in mutations if m.name not in unplantable]):
            print(f"{m.name:12} {verdict}: {detail}", flush=True)
            bad |= verdict != "caught"
    sys.exit(bad)


if __name__ == "__main__":
    main()
