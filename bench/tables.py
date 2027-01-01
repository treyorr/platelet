"""Prints the tables of docs/benchmarks.md from the results in a directory: python bench/tables.py [DIR]

DIR has what the other scripts here wrote with --json, under the names of those in bench/. What isn't there has no table.
"""

import json
import statistics
import sys
from pathlib import Path

# What docs/benchmarks.md calls the cases of cases.py.
LABELS = {
    'spike': 'Parquet: filter, group by 1,000 integers', 'spike_str': '… by 100 strings',
    'spike_hc': '… by nearly unique integers', 'spike_polars': '… on a file that Polars wrote',
    'spike_nulls': '… with 10% nulls', 'skip': 'Parquet: filter on a sorted column',
    'scan_mem': 'Parquet: 50M rows, all columns, group by', 'csv': 'CSV: group by 1,000 integers',
    'q1': 'Group by, q1: sum by 100 strings', 'q2': 'q2: sum by two strings',
    'q3': 'q3: sum, mean by 100,000 strings', 'q4': 'q4: three means by 100 integers',
    'q5': 'q5: three sums by 100,000 integers', 'q6': 'q6: median, sd by two integers',
    'q7': 'q7: max - min by 100,000 strings', 'q8': 'q8: two largest per group',
    'q9': 'q9: r squared by a string and an integer', 'q10': 'q10: sum, count by all six keys',
    'j1': 'Join, j1: small table', 'j2': 'j2: medium table',
    'j3': 'j3: medium table, left join', 'j4': 'j4: medium table, on strings',
    'j5': 'j5: table of the same size', 'sort': 'Sort by a float',
    'filter': 'Filter half the rows, compute a column',
}
def load(d, name):
    p = d / name
    return json.loads(p.read_text()) if p.exists() else None

gm = statistics.geometric_mean
mib = lambda n: f"{n / 2**20:,.0f}"
tms = lambda x, n=1: f"{x['median'] * 1000:,.{n}f} ms" if x else ''
peak = lambda x: f"{mib(x['peak_rss'])} MiB" if x else ''
def table(head, rows):
    cols = head.count('|') - 1
    return [head, '|---' + '|--:' * (cols - 1) + '|'] + ['| ' + ' | '.join(r) + ' |' for r in rows]
def core(d):
    data = load(d, 'results.json')
    if not data:
        return []
    cases = next(iter(data['tables'].values()))
    rows = []
    for name, v in cases.items():
        pa, po, pl = v.get('pandas'), v['polars'], v['platelet']
        rows.append([LABELS.get(name, name), tms(pa), tms(po), tms(pl),
                     f"{pa['median'] / pl['median']:.1f}x" if pa else '', f"{po['median'] / pl['median']:.2f}x",
                     peak(pa), peak(po), peak(pl)])
    return table('| 10 million rows | pandas | Polars | Platelet | vs. pandas | vs. Polars | pandas, peak | Polars, peak | Platelet, peak |', rows)

def pdsh(d):
    a, b = load(d, 'pdsh-sf1.json'), load(d, 'pdsh-sf10.json')
    if not (a and b):
        return []
    A, B = a['queries'], b['queries']
    rows = []
    for q, x in A.items():
        sp, sq, lp, lq = x['polars'], x['platelet'], B[q]['polars'], B[q]['platelet']
        rows.append([q, tms(sp), tms(sq), f"{sq['median'] / sp['median']:.2f}",
                     tms(lp, 0), tms(lq, 0), f"{lq['median'] / lp['median']:.2f}",
                     peak(lp), peak(lq), f"{lq['peak_rss'] / lp['peak_rss']:.2f}"])

    def tot(Q):
        t = lambda k: sum(x[k]['median'] for x in Q.values()) * 1000
        return [f"{t('polars'):,.0f} ms", f"{t('platelet'):,.0f} ms",
                f"{gm([x['platelet']['median'] / x['polars']['median'] for x in Q.values()]):.2f}"]

    rows.append(['all', *tot(A), *tot(B),
                 f"{mib(gm([x['polars']['peak_rss'] for x in B.values()]))} MiB",
                 f"{mib(gm([x['platelet']['peak_rss'] for x in B.values()]))} MiB",
                 f"{gm([x['platelet']['peak_rss'] / x['polars']['peak_rss'] for x in B.values()]):.2f}"])
    return table('| | Polars, 6M rows | Platelet | ratio | Polars, 60M rows | Platelet | ratio | Polars, peak | Platelet, peak | ratio |', rows)

def others(d):
    o, p = load(d, 'others-sf10.json'), load(d, 'pdsh-sf10.json')
    if not (o and p):
        return []
    qs, P = o['queries'], p['queries']
    for q, v in (load(d, 'pandas-sf10.json') or {'queries': {}})['queries'].items():
        qs[q] |= v

    def cell(v):
        if not v:
            return ''
        return 'out of memory' if 'out_of_memory' in v else tms(v, 0)

    def tot(vals):
        n = sum(1 for v in vals if v and 'out_of_memory' in v)
        return f"failed {n}" if n else f"{sum(v['median'] for v in vals if v):.1f} s"

    rows = [[q, cell(v.get('pandas')), cell(v.get('duckdb')), cell(P[q]['polars']), cell(P[q]['platelet'])]
            for q, v in qs.items()]
    vals = [[v.get(k) for v in qs.values()] for k in ('pandas', 'duckdb')]
    vals += [[P[q][k] for q in qs] for k in ('polars', 'platelet')]
    rows.append(['all'] + [tot(v) for v in vals])
    return table('| | pandas | DuckDB | Polars | Platelet |', rows)

def readers(d):
    data = load(d, 'readers.json')
    if not data:
        return []
    rows = []
    for query, v in data.items():
        po, du, pl = (statistics.median(v[k]['ms']) for k in ('polars', 'duckdb', 'platelet'))
        rows.append([query, *(f"{x:,.1f} ms" for x in (po, du, pl)), f"{po / pl:.2f}x", f"{du / pl:.2f}x",
                     *(f"{v[k]['peak']:,.0f} MiB" for k in ('polars', 'duckdb', 'platelet'))])
    return table('| | Polars | DuckDB | Platelet | vs. Polars | vs. DuckDB | Polars, peak | DuckDB, peak | Platelet, peak |', rows)

def operators(d):
    data = load(d, 'operators.json')
    if not data:
        return []
    rows, ratios = [], []
    for name, v in data['cases'].items():
        r = v['platelet'] / v['polars']
        ratios.append(r)
        s = f"{r:.2f}"
        rows.append([name, f"{v['polars']:,.1f} ms", f"{v['platelet']:,.1f} ms", f"**{s}**" if r > 1 else s])
    out = table(f"| {data['rows'] // 1_000_000} million rows | Polars | Platelet | ratio |", rows)
    out.append(f"| all, geometric mean | | | {gm(ratios):.2f} |")
    return out

if __name__ == '__main__':
    d = Path(sys.argv[1] if sys.argv[1:] else __file__).resolve()
    d = d if d.is_dir() else d.parent
    blocks = [b for b in (core(d), pdsh(d), others(d), readers(d), operators(d)) if b]
    print('\n\n'.join('\n'.join(b) for b in blocks))
