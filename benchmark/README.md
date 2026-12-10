# Benchmark code

This directory holds the benchmark for the investigation in
[`../write-up.md`](../write-up.md). The question is how the cost of small-file
operations changes as one directory grows, on GrayFS compared with tmpfs and
ext4. Raw results are in [`../data/`](../data/); summaries and figures produced
from them are in [`results/`](results/).

| File | Role |
|---|---|
| [`fsbench.c`](fsbench.c) | C driver. One invocation = one trial of one configuration. Checks the directory is on the expected filesystem, prefills, warms up, runs the **timed** phases (create+write, open+read, unlink) with `clock_gettime(CLOCK_MONOTONIC)` after every operation, and verifies listings, sizes, and contents **outside** the timed loops. Also records (untimed) CPU time, run-queue wait, context switches, and C-state counts for the client and the GrayFS daemon. |
| [`run_bench.py`](run_bench.py) | Orchestrator (Python 3.6+ stdlib). Mounts a fresh GrayFS (or makes a fresh tmpfs/ext4 directory) for every run, randomizes configuration order within each round, pins CPUs, records the environment, and appends raw CSV rows after every run. |
| [`analyze.py`](analyze.py), [`svgplot.py`](svgplot.py) | Summaries (median, IQR, range, CV), per-round slopes with sign tests, GrayFS/tmpfs ratios paired by round, the follow-ups' paired differences, the follow-up decision rules recorded in the write-up before those runs (`analyze.py decisions`), the write-up's Tables 4–8 and other quoted numbers rounded once from the raw values (`analyze.py writeup` → `results/writeup_tables.md`), Markdown tables, and SVG figures (stdlib only). |
| [`clockcost.c`](clockcost.c) | Measures the cost of one `clock_gettime(CLOCK_MONOTONIC)` call, the timing overhead added to every operation (result: [`../data/diagnostics/clock_gettime_cost.txt`](../data/diagnostics/clock_gettime_cost.txt)). |
| [`trace_summary.py`](trace_summary.py) | Counts the FUSE requests and GrayFS callbacks per timed operation in a `grayfs -d` trace (debug output is on, so the timings such a run prints are not used). |
| [`Makefile`](Makefile) | Builds `fsbench` with `gcc -O2`. |
| [`GENAI_SESSION_SUMMARY.md`](GENAI_SESSION_SUMMARY.md) | Summary of the GenAI (Claude Code) session that produced this benchmark, as the course GenAI policy requires. |
| [`write-up-changes-after-confirmation.diff`](write-up-changes-after-confirmation.diff) | Line-by-line diff of `write-up.md`: the version the student confirmed (2026-12-09 21:34 EST) against the current one, showing every change Claude made afterwards. |

## Requirements

* Linux with FUSE 3 (`/dev/fuse`, `fusermount3`, libfuse3 headers), `gcc`, `make`
* Python 3.6 or newer (standard library only)
* coreutils `sync -f` (syncfs), util-linux `taskset`, `findmnt`
* An **empty** mount-point directory. The default is
  `/data/CS481/cadets/$USER/gfs` (override with `--mountpoint`).

The experiments in the write-up ran on RHEL 8.10 (kernel
4.18.0-553.137.1.el8_10), fuse3 3.3.0, gcc 8.5.0, Python 3.6.8, on an Intel
i7-12700K. The driver ran on CPU 3 and the GrayFS daemon on CPU 5 (P-core hardware
threads on different physical cores; the pilot used CPUs 2 and 4).
The full environment of every session is recorded in
`data/<experiment>_environment.json`.

## Build

From the repository root:

```shell
make -C src            # GrayFS, built with the course Makefile (-g, no -O flag)
make -C src test       # supplied helper tests must pass
make -C benchmark      # fsbench driver (gcc -O2)
mkdir -p /data/CS481/cadets/$USER/gfs   # empty mount point
```

## Running the experiments

Run each command from the repository root on an otherwise idle machine; nothing
else should use the mount point. Every experiment command appends to its CSV
files, so re-running it adds a new *session* (identified in every row) rather
than overwriting earlier data. `analyze.py` does not separate sessions, so a
second session written into `data/` would be pooled into every summary. To
reproduce a step without touching the published data, write it elsewhere and
analyze it there, for example:

```shell
python3 benchmark/run_bench.py --experiment initial --prefill 0,4000 --trials 2 \
        --out-prefix /tmp/repro/initial
mkdir -p /tmp/repro/results
FSBENCH_DATA=/tmp/repro FSBENCH_OUT=/tmp/repro/results python3 benchmark/analyze.py initial
```

Some steps do overwrite their outputs: `--trace` (steps 0 and 3b) replaces
`data/diagnostics/<experiment>_grayfs_debug.log`, the `trace_summary.py` lines
replace the request-count CSVs, the `tee` at the end of steps 2, 3a, and 3b
(without `-a`) replaces `data/logs/<experiment>_console.log`, and `analyze.py`
rewrites `benchmark/results/`. (The committed `trace_initial_*` files are a
re-run made at 19:41 EST, after the pilot, with the same parameters as the
19:19 EST trace used for the prediction. Both traces were made with
intermediate driver builds; the driver's later changes, up to 19:53 EST, send
no FUSE requests during a timed phase. See the correction note in the
write-up.)

```shell
# 0. Diagnostic: which FUSE requests / GrayFS callbacks each timed operation
#    causes (grayfs -d is used ONLY here, never in timed runs; the timings
#    this run prints are slowed by the debug output and are not used).
python3 benchmark/run_bench.py --experiment trace_initial --trace \
        --prefill 4 --ops 3 --mini-warmup 1
python3 benchmark/trace_summary.py data/diagnostics/trace_initial_grayfs_debug.log 3 \
        > data/diagnostics/trace_initial_request_counts.csv

# 1. Pilot: choose K (operations per timed phase); see write-up for the criterion.
#    These are the recorded pilot settings. The pilot used an earlier build of
#    fsbench (SHA-256 cc822c40...) and run_bench.py, without syncfs before each
#    phase, the filesystem-type guard, burn-in runs, or the CPU-time, context-switch,
#    disk, and memory counters, so today's code cannot reproduce it exactly
#    (and writes the newer CSV columns).
for k in 250 1000 4000; do
  python3 benchmark/run_bench.py --experiment pilot --prefill 0,16000 --ops $k --trials 3 \
          --seed 7 --driver-cpu 2 --daemon-cpu 4 --burnin 0
done

# 2. Initial experiment: grayfs,tmpfs,ext4 x N = 0,2000,4000,6000,8000,12000,16000,
#    K = 4000, 10 rounds (= the defaults), about 30 minutes.
mkdir -p data/logs
python3 benchmark/run_bench.py --experiment initial \
        --prefill 0,2000,4000,6000,8000,12000,16000 --ops 4000 --trials 10 \
        | tee data/logs/initial_console.log

# 3a. Follow-up 1 (decoy directory): the N files sit either in the timed
#     directory or in a sibling directory; N = 0 is the empty-directory control.
python3 benchmark/run_bench.py --experiment followup_decoy --prefill 0,16000 \
        --layout same,decoy --ops 4000 --trials 10 --seed 482 \
        | tee data/logs/followup_decoy_console.log

# 3b. Follow-up 2 (list position): read and unlink 4,000 prefilled files at the
#     head, middle, or tail of a 16,000-entry directory, plus the head of a
#     4,000-entry directory as the same-positions control.
python3 benchmark/run_bench.py --experiment trace_followup --trace --prefill 9 \
        --ops 3 --targets tail --phases read,unlink --mini-warmup 1
python3 benchmark/trace_summary.py data/diagnostics/trace_followup_grayfs_debug.log 3 \
        > data/diagnostics/trace_followup_request_counts.csv
python3 benchmark/run_bench.py --experiment followup_position --prefill 4000,16000 \
        --targets head,middle,tail --phases read,unlink --ops 4000 --trials 10 --seed 483 \
        | tee data/logs/followup_position_console.log

# 4. Summaries, tables, figures, the follow-up decision rules, and the
#    write-up's tables (writeup_tables.md) -> benchmark/results/
python3 benchmark/analyze.py all
```

From the initial experiment on, each session starts with one burn-in run per
filesystem (`--burnin 1`, recorded as round 0 and never summarized); the pilot
had none. The first console line counts the burn-in runs too: "21
configurations x 10 rounds = 213 runs" means 210 measured runs plus 3 burn-in
runs. The SVG figures can be viewed in any
browser.

Useful options: `--dry-run` prints the randomized run plan;
`--driver-cpu -1 --daemon-cpu -1` disables CPU pinning; `--grayfs-opts` passes
daemon options (the orchestrator always adds `-f` and refuses `-d` for timed
runs). The GrayFS daemon's stdout (two start-up lines per mount: `main`'s
"GrayFS Booting..." and `grayfs_init`'s "Grayfs Up and Running!") goes to
`data/logs/<experiment>_<session>_grayfs.log`. No GrayFS callback prints
anything during the timed phases: apart from `grayfs_init`, the only callback
with a `printf` is `grayfs_link`, which the benchmark never calls.

If a run is interrupted and leaves GrayFS mounted, unmount it with
`fusermount3 -u /data/CS481/cadets/$USER/gfs` before starting again.
Benchmark directories on tmpfs and ext4 are created under `/dev/shm/fsbench-*`
and `/tmp/fsbench-*` and removed after each run.

## What is timed and what is not

Timed, per operation: the system calls of one operation (`openat`+`write`+`close`,
`openat`+`read`+`close`, or `unlinkat`), plus one `clock_gettime` call (14.8 ns
on CPU 3 of the test machine, measured with [`clockcost.c`](clockcost.c):
`gcc -O2 -o /tmp/clockcost benchmark/clockcost.c && taskset -c 3 /tmp/clockcost`;
output in [`../data/diagnostics/clock_gettime_cost.txt`](../data/diagnostics/clock_gettime_cost.txt))
and loop overhead. For GrayFS this includes every FUSE round trip the kernel
makes on behalf of those system calls.

Not timed: mounting, directory setup, the filesystem-type check, prefill,
warm-up, `syncfs` before each phase, pauses, counter reads, all verification
except one return-value branch per system call inside the loop
(`readdir`, `fstatat`, content comparison), unmounting and cleanup, and Python
orchestration.
