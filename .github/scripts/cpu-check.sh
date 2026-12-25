#!/bin/sh
# On a processor that is too old, `import platelet` must raise an ImportError that says why, and on the oldest that is new
# enough it must work. QEMU plays both. It takes the wheel for this machine, qemu-user and /usr/bin/python3.
set -eu
dir=$(mktemp -d)
python3 -m zipfile -e "$1" "$dir"
case "$(uname -m)" in
    x86_64) qemu=qemu-x86_64 old=Nehalem new=Haswell lacks="avx, avx2" ;;
    aarch64) qemu=qemu-aarch64 old=cortex-a53 new=cortex-a76 lacks="atomics, asimddp" ;;
    *) echo "no processors to try for $(uname -m)" >&2; exit 1 ;;
esac
if out=$(PYTHONPATH="$dir" $qemu -cpu $old /usr/bin/python3 -c 'import platelet' 2>&1); then
    echo "platelet imported on $old" >&2
    exit 1
fi
echo "$old: $(echo "$out" | tail -n 1)"
echo "$out" | grep -q "^ImportError: platelet needs .*This one lacks: .*$lacks"
PYTHONPATH="$dir" $qemu -cpu $new /usr/bin/python3 -c '
import platelet as pl
f = pl.DataFrame({"k": ["a", "b", "a"] * 100_000, "v": list(range(300_000))})
assert f.group_by("k").agg(pl.col("v").sum()).sort("k").collect().to_dict() == {"k": ["a", "b"], "v": [29999900000, 14999950000]}
'
echo "$new: imports and groups"
