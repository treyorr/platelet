"""Run the suite in several processes: python tests/run.py [-j N] [any pytest option]"""

import argparse
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

TESTS = Path(__file__).parent


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("-j", type=int, default=4, metavar="N", help="processes (default 4)")
    args, rest = parser.parse_known_args()
    command = [sys.executable, "-m", "pytest", str(TESTS), "-q", "--no-header", *rest]
    shards = [subprocess.Popen([*command, f"--shard={i}/{args.j}"], text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
              for i in range(args.j)]
    totals, missing, worst = Counter(), Counter(), 0
    for shard in shards:
        output = shard.communicate()[0]
        progress, _, details = output.partition("= FAILURES =")
        if shard.returncode not in (0, 5):  # 5: this shard had nothing to do
            worst = 1
            print(details or output)
        totals.update({what: int(n) for n, what in re.findall(r"(\d+) (passed|failed|skipped|errors?)\b", output.splitlines()[-1])})
        _, _, summary = output.partition("= not implemented in platelet =")
        missing.update({feature: int(n) for n, feature in re.findall(r"^ *(\d+)  (.+)$", summary, re.M)})
    if missing:
        print("Not implemented in platelet:")
        for feature, count in missing.most_common():
            print(f"{count:6}  {feature}")
    print(", ".join(f"{n} {what}" for what, n in totals.items()))
    sys.exit(worst)


if __name__ == "__main__":
    main()
