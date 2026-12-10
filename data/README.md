# Experiment data

Raw data for the benchmark investigation in [`../write-up.md`](../write-up.md),
produced by [`../benchmark/run_bench.py`](../benchmark/run_bench.py) and
[`../benchmark/fsbench.c`](../benchmark/fsbench.c). Every run is kept,
including any run that failed. Summaries computed from these files are in
[`../benchmark/results/`](../benchmark/results/).

## Experiments

| Prefix | Experiment | Purpose |
|---|---|---|
| `pilot_*` | pilot | Choose K, the number of operations per timed phase (K = 250, 1,000, 4,000 at N = 0 and 16,000). Run after the prediction was recorded; not used in any result. Driver on CPU 2, daemon on CPU 4, and AI review agents were active on the machine at the time. Written by an earlier version of the code: no burn-in runs (no round 0), 42 instead of 59 columns in `pilot_results.csv` (see below), C-state counts for CPUs 2 and 4 only (no hyper-thread siblings), no `fs_type` or `syncfs_before_pause` checks, and a shorter `pilot_environment.json` (no Defender or `auditd` state, busiest processes, idle-state, frequency-driver, mitigation, kernel-command-line, or block-device details, and no end-of-session snapshot). |
| `initial_*` | initial comparison | GrayFS vs. tmpfs vs. ext4 at N = 0, 2,000, 4,000, 6,000, 8,000, 12,000, 16,000 files already in the timed directory; K = 4,000; 10 rounds. |
| `followup_decoy_*` | follow-up 1 | The same N files placed either in the timed directory (`layout=same`) or in a sibling directory (`layout=decoy`). Separates "this directory's list is long" from "the filesystem holds many files". |
| `followup_position_*` | follow-up 2 | Read and unlink K prefilled files at the head, middle, or tail of a 16,000-entry directory (`target` column), plus the head of a 4,000-entry directory as the same-positions control. Separates "position of the target in the list" from "length of the list". |
| `diagnostics/` | request traces and a clock measurement | `grayfs -d` request logs (`*_grayfs_debug.log`) and per-operation counts of FUSE requests and GrayFS callbacks (`*_request_counts.csv`) for the initial and follow-up workloads. Debug output was on, so the timings these runs printed are not used anywhere. The `trace_initial_*` files are a re-run made at 19:41 EST (2026-12-10 00:41 UTC), after the pilot, which replaced the 19:19 EST trace used for the prediction (same parameters; the same request counts except one extra FORGET, for a warm-up file, in the re-run's read phase; see the write-up). Both traces in this folder were made with intermediate driver builds; the driver's later changes (up to 19:53 EST) send no FUSE requests during a timed phase. `clock_gettime_cost.txt`: the cost of one clock read on the client's CPU, from `benchmark/clockcost.c`. |
| `logs/` | console and daemon logs | Orchestrator console output (`*_console.log`; the first line's run total includes the burn-in runs, e.g. 213 = 210 measured + 3 burn-in); GrayFS daemon stdout per session (start-up lines only, including the line `grayfs_init` prints at each mount; no GrayFS callback prints anything during the timed phases). |

## Files per experiment

* `<prefix>_results.csv`: **one row per timed phase of one run** (the primary
  raw data).
  * Identification: `experiment`, `session` (invocation timestamp, UTC),
    `seq` (run number within the session), `round` (trial number; **round 0 is
    a burn-in run** at the start of a session and is never summarized),
    `order_in_round` (the randomized position of the run within its round),
    `config_id`, `fs`, `layout`, `target`, `prefill_n` (N), `ops_k` (K),
    `file_size_b`, `phases`, `phase`.
  * Measurements, from `CLOCK_MONOTONIC` timestamps taken after every operation:
    * `elapsed_ns`: total time of the K operations.
    * `mean_us`: `elapsed_ns / K / 1000`, the per-run value used in all summaries.
    * `sd_us`, `min_us`, `p50_us`, `p90_us`, `p99_us`, `max_us`: distribution of
      the K individual operation latencies (nearest-rank percentiles).
    * `first_us`: the phase's first operation alone.
    * `target`: `new` when the phase works on the K files that its own create
      phase made (initial experiment and follow-up 1), otherwise `head`,
      `middle`, or `tail` (follow-up 2).
    * `target_start`, `target_end`: the file indices the phase operated on, as a
      half-open range: indices `target_start` to `target_end − 1`, i.e. names
      `f<target_start>` onward. In follow-up 1's decoy rows the timed files are
      `f016000`–`f019999`, because the prefill used the first 16,000 names.
    * `entries_before`, `entries_after`: entries in the timed directory before
      and after the phase.
  * Mechanism and interference counters, read before and after the timed loop
    (never inside it); each is the change during the phase:
    * `client_vcsw`, `client_ivcsw`, `client_minflt`: the client's voluntary
      context switches (it blocked, e.g. waiting for a FUSE reply), involuntary
      context switches (it was preempted), and minor page faults.
    * `daemon_vcsw`, `daemon_ivcsw`: the same for the GrayFS daemon.
    * `client_cpu_ns`, `daemon_cpu_ns`: on-CPU time of the client and of the
      GrayFS daemon. `client_runq_wait_ns`, `daemon_runq_wait_ns`: time they
      were ready to run but waiting for a CPU.
    * `disk_reads`, `disk_writes`, `disk_sectors_written`: I/O on `/tmp`'s
      block device during ext4 phases.
    * `daemon_rss_kb_phase_start`, `daemon_anonhuge_kb_phase_start`: the
      daemon's resident memory and transparent-huge-page memory when the phase
      started; `daemon_rss_kb`, `daemon_anonhuge_kb`: the same after the run.
  * Context: `status`/`error` (`ok` only when every operation and check
    succeeded), `checks_ok`/`checks_failed`, 1-minute load average before and
    after the run, run wall time, start time (UTC), GrayFS options, CPU
    pinning, warm-up, pause, mount options, and the exact driver command line.
* `<prefix>_bins.csv`: each timed phase split into ten consecutive groups of
  K/10 operations, with the mean latency of each group (µs). `bin` is 0–9, and
  `op_start`, `op_end` are the group's operation offsets within the phase
  (0-based, end exclusive: 0–400, 400–800, ...), not file indices or list
  positions. This shows how latency changes **within** a phase as the
  directory grows or shrinks.
* `<prefix>_checks.csv`: every correctness check of every run (name, ok/fail,
  details such as expected vs. found entries, and the filesystem-type check).
  The return-value checks inside the timed loop are not listed here: a failure
  there aborts the run, which then has `status` = `fail` and the error in
  `error` in the results file.
* `<prefix>_cpuidle.csv`: how many times each monitored CPU (the client's,
  the daemon's, and their hyper-thread siblings; `role` column) entered each
  idle state, and for how long, during each timed phase. The `role` names the
  CPU's assignment, not a process: tmpfs and ext4 runs also have `daemon` rows
  for CPU 5, although no daemon runs there (the analysis skips them).
* `<prefix>_environment.json`: per session, the machine, OS, CPU frequency
  settings, idle states, THP, mitigations, mount options, block devices,
  security-agent state (Defender, auditd), library and compiler versions,
  binary checksums, git commit, the exact command line, and the busiest
  processes, captured at the start (and partly again at the end) of the
  session.

Units: `_ns` nanoseconds, `_us` microseconds, `_s` seconds, `_b` bytes,
`_kb` KiB.

**Pilot files.** `pilot_results.csv` has 42 columns: those listed above
except `first_us`, the context-switch, page-fault, CPU-time, and run-queue
counters (`client_vcsw` through `daemon_runq_wait_ns`), the disk counters, and
the four daemon-memory columns. The pilot's command lines are in
`pilot_environment.json` (`--seed 7`, CPUs 2 and 4, driver SHA-256
`cc822c40...`).
