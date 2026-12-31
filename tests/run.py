"""Run the suite in several processes: python tests/run.py [-j N] [any pytest option]"""

import argparse
import re
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

TESTS = Path(__file__).parent
RUNNING = TESTS.parent / ".cache" / "running"  # conftest.py keeps it


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("-j", type=int, default=4, metavar="N", help="processes (default 4)")
    args, rest = parser.parse_known_args()
    command = [sys.executable, "-m", "pytest", str(TESTS), "-q", "--no-header", *rest]
    # Into files: a shard whose pipe is full waits until the ones before it are done, and Windows' pipes are small.
    outputs = [tempfile.TemporaryFile("w+", errors="replace") for _ in range(args.j)]
    shards = [subprocess.Popen([*command, f"--shard={i}/{args.j}"], stdout=outputs[i], stderr=subprocess.STDOUT) for i in range(args.j)]
    totals, missing, crashed, worst = Counter(), Counter(), [], 0
    for i, shard in enumerate(shards):
        shard.wait()
        outputs[i].seek(0)
        output = outputs[i].read()
        progress, _, details = output.partition("= FAILURES =")
        if shard.returncode not in (0, 5):  # 5: this shard had nothing to do
            worst = 1
            print(details or output)
        counts = re.findall(r"(\d+) (passed|failed|skipped|errors?)\b", output.splitlines()[-1] if output.strip() else "")
        totals.update({what: int(n) for n, what in counts})
        if shard.returncode not in (0, 1, 5) or shard.returncode == 1 and not counts:
            at = RUNNING.with_suffix(f".{i}")  # not there if it died before its first test
            crashed.append(f"part {i} of the suite CRASHED or got stuck (exit {shard.returncode}) in {at.read_text(encoding='utf-8') if at.exists() else 'no test'}\n"
                           "  its tests don't count above")
        _, _, summary = output.partition("= not implemented in platelet =")
        missing.update({feature: int(n) for n, feature in re.findall(r"^ *(\d+)  (.+)$", summary, re.M)})
    if missing:
        print("Not implemented in platelet:")
        for feature, count in missing.most_common():
            print(f"{count:6}  {feature}")
    print(", ".join(f"{n} {what}" for what, n in totals.items()))
    print("\n".join(f"FAILED: {c}" for c in crashed), end="\n" if crashed else "")
    sys.exit(worst)


if __name__ == "__main__":
    main()
