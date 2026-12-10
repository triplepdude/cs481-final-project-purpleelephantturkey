#!/usr/bin/env python3
"""trace_summary.py -- count FUSE requests and GrayFS callbacks per timed phase.

Input: a "grayfs -d" log produced by `run_bench.py --trace` (fsbench --markers
looks up __mark_<phase>_begin / __mark_<phase>_end just outside each timed
loop).  The log is split into request blocks (each starts with
"unique: N, opcode: X"); marker blocks delimit phases and are not counted.
Output: one CSV row per (phase, kind, name) with the total count and the count
per timed operation, i.e. exactly what each timed operation asks the GrayFS
daemon to do.

usage: python3 trace_summary.py LOG OPS_PER_PHASE > counts.csv
"""
import csv
import re
import sys

OPCODE = re.compile(r"^unique: \d+, opcode: ([A-Z_]+) \(\d+\)")
# Unindented libfuse high-level debug lines announce the GrayFS callback that
# is about to run (indented lines report results).
CALLBACKS = [
    ("getattr", re.compile(r"^getattr\[")),
    ("create", re.compile(r"^create flags:")),
    ("open", re.compile(r"^open flags:")),
    ("read", re.compile(r"^read\[\S+\] \d+ bytes from")),
    ("write", re.compile(r"^write\[\S+\] \d+ bytes to")),
    ("unlink", re.compile(r"^unlink /")),
    ("readdir", re.compile(r"^readdir(plus)?\[")),
    ("flush", re.compile(r"^flush\[")),
    ("release", re.compile(r"^release\[")),
    ("mkdir", re.compile(r"^mkdir /")),
]


def blocks(path):
    current = None
    with open(path, errors="replace") as fh:
        for line in fh:
            m = OPCODE.match(line)
            if m:
                if current:
                    yield current
                current = (m.group(1), [])
            elif current:
                current[1].append(line.rstrip("\n"))
    if current:
        yield current


def main():
    log, ops = sys.argv[1], int(sys.argv[2])
    phase, counts = None, {}
    for opcode, lines in blocks(log):
        text = "\n".join(lines)
        m = re.search(r"__mark_([a-z]+)_(begin|end)", text)
        if m:
            phase = m.group(1) if m.group(2) == "begin" else None
            continue
        if phase is None:
            continue
        key = (phase, "fuse_request", opcode)
        counts[key] = counts.get(key, 0) + 1
        for line in lines:
            for name, pattern in CALLBACKS:
                if pattern.match(line):
                    key = (phase, "grayfs_callback", name)
                    counts[key] = counts.get(key, 0) + 1
    w = csv.writer(sys.stdout)
    w.writerow(["phase", "kind", "name", "count", "timed_ops", "per_op"])
    for (ph, kind, name), c in sorted(counts.items()):
        w.writerow([ph, kind, name, c, ops, "%.2f" % (c / ops)])


if __name__ == "__main__":
    main()
