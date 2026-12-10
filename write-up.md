# Benchmark write-up

## Question and prediction

### Question

**How does the cost of common small-file operations (create and write a 1 KiB
file, open and read it back, and delete it) change as a single directory grows
from empty to 16,000 entries, on GrayFS compared with Linux's in-kernel tmpfs
(with ext4 as a disk-backed reference)?**

The question is worth asking because directory size is a common scaling axis
(mail spools, build outputs, caches, and dataset shards often put thousands of
files in one directory). It is also where GrayFS's design differs most from
Linux's. Every GrayFS callback re-resolves its whole path from the root by
walking each directory's **unsorted singly linked child list** with `strcmp`
(`gray_child` → `matchChild` in `src/gfs-helper.c`). Insertion appends by
walking to the tail (`gray_insert` → `gray_findLastSibling`), and removal walks
to the predecessor (`gray_remove` → `gray_findOlderSibling`). Linux resolves
names through the hashed dentry cache (tmpfs keeps its whole namespace there)
and ext4 adds hashed (htree) directory indexes. A benchmark that varies only
the directory size can therefore connect an observed trend to specific lines
of GrayFS code.

### Candidate ideas considered

| # | Candidate question | What it would show | Why not chosen as the main question |
|---|---|---|---|
| A | **Directory-size scaling** (chosen): per-operation cost vs. number of entries already in one directory, GrayFS vs. tmpfs/ext4 | Whether GrayFS's linear lists make operations O(n) where Linux is ~O(1) | Chosen: one controlled variable, a mechanism visible in our own code, and a clean follow-up (vary the target's position in the list while holding directory size constant) |
| B | **Baseline FUSE overhead**: per-operation latency of create/read/stat/unlink in a small directory, GrayFS vs. tmpfs | The fixed cost of crossing into a user-space daemon (several FUSE round trips per call) | Answers "how much slower", but the explanation (FUSE round trips) is hard to test without a second FUSE filesystem; it is captured anyway as the N = 0 point of idea A |
| C | **Concurrency scaling**: aggregate throughput with 1-8 client threads, multi-threaded GrayFS (one global mutex) vs. tmpfs | Whether the global lock serializes GrayFS | Same-directory creates also serialize on the parent directory's lock in Linux, so the two systems are hard to separate. Results on a shared 20-thread hybrid (P/E-core) machine would be noisy |
| D | **Kernel caching**: repeated reads of the same 1 KiB file with GrayFS's default `kernel_cache` vs. `--direct-io` vs. tmpfs | How much the page cache hides FUSE overhead | Mostly measures a kernel feature, not our implementation; the answer is largely known in advance |
| E | **Attribute-heavy workload** (`stat`/`ls -l` of many files) under FUSE `attr_timeout`/`entry_timeout` settings | Cost of metadata revalidation | Results depend mainly on cache-timeout tuning, which is outside the GrayFS code we wrote |

### Prediction (recorded 2026-12-09 19:26 EST, before the pilot and before any measured trial)

> **Correction (added 2026-12-09 21:52 EST and extended at 22:29 and 22:56 EST,
> after all experiments; the prediction itself is unchanged).** Parts of this section
> are not accurate.
>
> * **"Before any measured trial" and "its numbers were only used to confirm
>   that the pipeline runs."** Three tests printed latencies before the
>   prediction was written, and their numbers were seen:
>   * 19:16 EST: two 10-operation runs of the driver on tmpfs with 20 other
>     files in the directory (3.4 / 1.1 / 2.7 µs for create / read / unlink,
>     and a repeat of read and unlink at 1.2 / 2.6 µs);
>   * 19:19 EST: the request trace described below, which also printed GrayFS
>     timings for 3 operations at N = 4 with debug output on (42 / 477 /
>     398 µs, not representative);
>   * 19:25 EST, about a minute before the prediction: a 12-run smoke test of
>     the scripts (N = 0 and 50, 20 operations per phase, all three
>     filesystems), for example GrayFS 20.2 / 14.5 / 8.4 µs and tmpfs
>     4.2 / 1.8 / 3.4 µs at N = 0. Its output was also summarized in tables
>     and a chart.
>
>   Predictions 1–3 (flat tmpfs and ext4, and the fixed-cost ratio) may have
>   been influenced by these numbers. Prediction 4 may have been too: the
>   smoke-test summary included a fit over N = 0 and 50 (GrayFS
>   15.7 / −11.5 / 10.8 ns per entry for create / read / unlink, shown as
>   3.1 / −3.9 / 3.6 ns per node visit), although all three 95% intervals
>   spanned zero. Prediction 5 (a bend near 10,000 entries) could not have
>   been, because none of these runs went above N = 50. The outputs are in
>   the session transcript (see
>   [`benchmark/GENAI_SESSION_SUMMARY.md`](benchmark/GENAI_SESSION_SUMMARY.md)),
>   not in `data/`.
> * **The trace file.** The trace used for the prediction was made at 19:19
>   EST. Its files were overwritten at 19:41 EST, after the pilot, by a re-run
>   with the same parameters; the file linked below is that re-run. The
>   driver was changed again afterwards (19:44–19:53 EST: the filesystem-type
>   check, first-operation latency, and more counters), but none of those
>   changes sends FUSE requests during a timed phase. The two traces give the
>   same request counts, except that the re-run also records one FORGET (for a
>   warm-up file) during the read phase.

Information available when this was written: the source code; an untimed
`grayfs -d` request trace (`data/diagnostics/trace_initial_request_counts.csv`)
showing that each timed create sends 4 FUSE requests (LOOKUP, CREATE, WRITE,
RELEASE), each open+read+close sends 4 (LOOKUP, OPEN, READ, RELEASE), and each
unlink sends 3 (LOOKUP, UNLINK, FORGET); and a 20-operation functional smoke test
of the scripts (not a measurement; its numbers were only used to confirm that
the pipeline runs).

1. **tmpfs will be flat.** Per-operation latency will not change measurably with
   N (slope within about ±1 ns per entry), at a few microseconds per operation.
   Name lookup goes through the dentry hash table, so it does not scan the
   directory.
2. **ext4 will also be roughly flat** (dcache plus hashed htree directories),
   somewhat slower than tmpfs for create and unlink because of journaling and
   inode allocation.
3. **GrayFS will be several times slower than tmpfs even in an empty directory**
   (roughly 4-10x). Each operation needs 3-4 synchronous FUSE round trips, and
   each round trip costs two user/kernel crossings, a wake-up of the daemon on
   another core, and libfuse rebuilding the path string.
4. **GrayFS latency will grow approximately linearly with N**, because each
   callback scans the sibling list. Counting traversals per operation from
   `src/grayfs.c` and the trace gives:
   - create ≈ 5 full-list traversals: getattr miss, create's existence check, the tail walk in `gray_insert`, libfuse's getattr after create, and write's lookup;
   - read ≈ 3: getattr, open, read;
   - unlink ≈ 3: getattr, unlink's lookup, `gray_findOlderSibling`.

   So the slopes should be roughly in the ratio 5 : 3 : 3. Each visited node
   touches two cache lines: the name at offset 4 and the `sibling` pointer at
   offset 1224 of a 1,232-byte object. At an estimated 2-10 ns per node visit,
   that gives about 10-50 ns per existing entry for create and 6-30 ns for
   read and unlink. At N = 16,000 that adds roughly 0.15-0.8 ms per create, so
   the GrayFS/tmpfs ratio should grow from about 5x to well over 50x.
5. **The GrayFS curve may bend upward** once the scanned lines no longer fit in
   the 1.25 MB L2 cache, around 10,000 entries, because node visits will start
   missing to L3.

**What would contradict this:** a flat GrayFS curve (FUSE overhead would then
dominate and the lists would be cheap at these sizes), or GrayFS slopes that
are not roughly proportional to the traversal counts (some other cost that
grows with N would then matter).

**Planned follow-up (written before the initial results; final design depends
on them):** if GrayFS's cost does grow with N, test whether the cause is the
linear scan rather than directory size in general. Hold the directory at a
fixed size and time open+read+close and unlink on files at the **head**,
**middle**, and **tail** of GrayFS's list. If the scan explanation is right,
cost should rise with list position and head targets should cost about the
same as in an empty directory. If cost depends on total directory size instead
(for example a larger kernel or libfuse inode table, memory footprint, or CPU
cache pressure), head and tail should cost the same. tmpfs and ext4 serve as
controls and should show no position effect.

## Experimental design

Code: [`benchmark/`](benchmark/) ([`fsbench.c`](benchmark/fsbench.c) driver,
[`run_bench.py`](benchmark/run_bench.py) orchestrator,
[`analyze.py`](benchmark/analyze.py) summaries; invocation in
[`benchmark/README.md`](benchmark/README.md)). Raw data: [`data/`](data/)
(file layout in [`data/README.md`](data/README.md)).

### Variables

| | |
|---|---|
| **Varied** | Filesystem: **GrayFS** (FUSE, user space, in memory), **tmpfs** (`/dev/shm`, in kernel, in memory), **ext4** (`/tmp`, in kernel, local disk). **N**, the number of 1 KiB files already in the target directory: 0, 2,000, 4,000, 6,000, 8,000, 12,000, 16,000. |
| **Measured** | Elapsed time of K consecutive operations from `clock_gettime(CLOCK_MONOTONIC)`, reported as **mean latency per operation (µs) = elapsed / K**. Per-operation latencies (one timestamp after every operation) give each phase's p50/p90/p99/max, the first operation's latency, and a ten-bin profile. Outside the timed loop, before and after each phase, the driver also reads mechanism and interference counters: the client's and the GrayFS daemon's on-CPU time and run-queue wait (`/proc/PID/task/*/schedstat`, `CLOCK_PROCESS_CPUTIME_ID`), their context switches (`getrusage`, `/proc/PID/status`), the idle-state (C-state) entry counts of the client's and daemon's CPUs and their hyper-thread siblings (`/sys/devices/system/cpu/cpuN/cpuidle`), ext4's disk reads and writes during the phase (`/sys/block/dm-1/stat`), and the daemon's memory and transparent-huge-page use at the start of the phase (`/proc/PID/smaps_rollup`). |
| **Held constant** | File size 1,024 bytes (GrayFS's maximum), with unique deterministic content that includes NUL bytes. 7-byte names `f000000`…. K = 4,000 timed operations per phase (chosen by the pilot below). The same driver binary and system calls. The timed directory is always a fresh, empty subdirectory `bench`: one level below the GrayFS mount point, and two levels below the tmpfs and ext4 roots (inside a fresh `mkdtemp` directory). Every timed operation names a single path component relative to an open descriptor for `bench` (`*at()` calls), so the paths are identical on all three filesystems. One single-threaded client pinned to CPU 3. The same per-trial procedure, warm-up, and pauses for every filesystem. Default mount and cache options. |

### Workload: three timed phases per trial, in this order

1. **create**: `openat(O_CREAT|O_EXCL|O_WRONLY, 0644)` + `write` of 1,024 bytes
   + `close`, for K new files. The directory grows from N to N + K entries.
2. **read**: `openat(O_RDONLY)` + one `read` of up to 4,096 bytes, which must return
   exactly 1,024 bytes, + `close`, for the same K files (in GrayFS's list these
   are positions N … N+K−1).
3. **unlink**: `unlinkat` of the same K files in creation order. The directory
   shrinks back to N. Because earlier targets are already gone, each target
   sits at list position N when it is removed.

All operations use `*at()` calls relative to an open descriptor of `bench`, so
the timed loop never walks the path prefix above the filesystem. That matters
because GrayFS's mount point sits under the NFS-mounted `/data`.

### What the timing includes and leaves out

**Included, per operation:** the system calls above and everything the kernel
does for them. For GrayFS that is every FUSE request: the untimed `-d` trace
shows **create = LOOKUP + CREATE + WRITE + RELEASE**, **read = LOOKUP + OPEN +
READ + RELEASE**, and **unlink = LOOKUP + UNLINK + FORGET**
([`data/diagnostics/trace_initial_request_counts.csv`](data/diagnostics/trace_initial_request_counts.csv)).
Also included: one `clock_gettime` call (vDSO, 14.8 ns on the client's CPU:
[`data/diagnostics/clock_gettime_cost.txt`](data/diagnostics/clock_gettime_cost.txt))
and loop overhead. RELEASE and FORGET are sent asynchronously, and libfuse
handles them without calling GrayFS (GrayFS defines no release or forget
callback). The single-threaded daemon processes them between the client's
requests, so their cost shows up in the following operation. A few FORGET messages for the untimed warm-up files can
also arrive during a timed phase (at most 10 per phase, against 4,000
operations). On ext4 the first read of a file after it was written updates
its access time (`relatime`), which is a journaled metadata change; tmpfs on
`/dev/shm` updates access times on every read, in memory; GrayFS updates the access time in its in-memory
object on every read (`gray_read` → `updateTimes`). That is each filesystem's normal behavior and is part of the
measurement.

**Left out:** mounting, directory setup, prefill, warm-up, pauses, all
correctness checks, the counter reads, unmounting and cleanup, `syncfs`,
process start-up, and Python orchestration. Durability is not measured: there
is no `fsync` inside a phase. ext4's journal commits and write-back of work
done *during* a phase happen in the background and can overlap it, which is
part of ext4's normal behavior. Work left over from *earlier* steps cannot,
because each phase starts after an untimed `syncfs` (below); only the 10
untimed mini-warm-up cycles run between that `syncfs` and the timed loop.

### Per-trial procedure (identical for every filesystem)

1. **Fresh state.** GrayFS: a new daemon (`grayfs -s -f`, pinned to CPU 5)
   mounted at `/data/CS481/cadets/leonardo.sabetta/gfs`, so the filesystem
   starts empty. tmpfs/ext4: a new `mkdtemp` directory. Then `mkdir bench`.
   Before every run (of any filesystem) the orchestrator runs `sync -f /tmp`
   (syncfs on ext4) so leftover write-back from an earlier ext4 run cannot
   overlap a later run. No caches are dropped. The driver checks with
   `fstatfs` that `bench` really is on the expected filesystem (FUSE, tmpfs,
   or ext4 magic number) and refuses to run otherwise, so a failed mount can
   never silently measure the NFS directory underneath the mount point.
2. **Prefill** N files `f000000` … (untimed), then verify the listing and sizes.
3. **Warm-up** (untimed): 50 cycles of create + read-back + unlink on separate
   warm-up names. This exercises every GrayFS callback the timed phases use
   (getattr, create, write, open, read, unlink) and leaves the directory unchanged.
4. **Before each timed phase:** `syncfs` on the target filesystem (untimed;
   it writes ext4's dirty data and journal, so the prefill's or the previous
   phase's write-back cannot overlap the timed phase, and ext4's files are on
   disk before they are read or deleted; on tmpfs and GrayFS it has nothing to
   write and sends GrayFS no request). Then sleep 2 s. GrayFS's FUSE entry and attribute
   cache entries expire after 1 s (libfuse defaults), so after the pause every
   timed operation sends the same requests in every trial; without it, how many
   lookups reached the daemon would depend on how fast the previous phase ran.
   Then run 10 untimed warm-up cycles to wake the CPUs and the daemon from deep
   idle states (C6–C10 exit latencies are 0.2–0.7 ms on this machine).
5. **Timed phase**, then untimed verification (below).

### Correctness checks (untimed and recorded in `*_checks.csv`, except the in-loop return-value checks)

* Inside the timed loop, every system call's return value is checked (a single
  branch, the only check inside the timing); any failure aborts the run, which
  is then recorded as `fail`, with the error, in the results CSV's `status` and
  `error` columns.
* Before prefill: the directory is empty. After prefill, warm-up, and every
  phase, `readdir` must return **exactly** the expected names (no missing,
  extra, or duplicate entries).
* After create: `fstatat` shows a regular file of exactly 1,024 bytes for every new file.
* After read: the 1,024 bytes read for each file are compared with the expected
  pattern (the read data is kept in memory during the timed loop).
* After unlink: each removed name returns `ENOENT`.
* At the end: the listing matches and **every remaining file's contents** are
  read back and compared byte for byte.

A run counts only if every operation and every check succeeded.

### Making the comparison fair

The same binary issues the same system calls, with the same names, sizes,
contents, operation counts, paths relative to `bench`, pauses, and warm-up on
all three filesystems. The client is a small C program, not Python, so interpreter
overhead (a fraction of a microsecond per call) does not inflate tmpfs's 2–6 µs operations.
The client always runs on CPU 3 and GrayFS's daemon on CPU 5. Both are P-core
hardware threads on separate physical cores, running at a fixed 3.6 GHz
whenever they are busy (`intel_pstate` with `min_perf_pct` = `max_perf_pct` =
100 and turbo off; the lower `scaling_cur_freq` values shown for idle CPUs are
a sampling artifact). Neither lands on a slower 2.7 GHz E-core, and the daemon
never competes with the client for its CPU. I chose the second hardware
threads (3 and 5) rather than 2 and 4 because, on this machine, the
odd-numbered threads carry about a tenth of the background activity and none
of the device interrupts, which limits preemption by unrelated processes. Thread
counts: one client thread; one GrayFS daemon thread (`-s`), so each request's
cost is measured without libfuse's worker hand-offs (the single client issues
one synchronous request at a time, so extra daemon threads could only have
overlapped the asynchronous RELEASE and FORGET messages with the next
request). tmpfs is the closest Linux analogue to GrayFS (both keep everything in
RAM). ext4 adds a typical journaled, disk-backed Linux filesystem (on an NVMe
SSD); with no `fsync` inside a phase, its timed operations are in-memory
metadata and page-cache work plus journal bookkeeping.

GrayFS runs exactly as built by the course Makefile (`-g`, no `-O` flag) with
its default caching (no `--direct-io`). FUSE debug output (`-d`) is **off** for
all timed runs; the orchestrator refuses `-d` except in trace mode. No GrayFS
callback prints anything during the timed phases: apart from `grayfs_init`,
which prints one start-up line when the filesystem is mounted, the only
callback with a `printf` is `grayfs_link`, which the benchmark never calls.
GrayFS's start-up lines go to a log file.

### Pilot and choice of K

The pilot ([`data/pilot_results.csv`](data/pilot_results.csv), summarized in
[`benchmark/results/pilot_summary.md`](benchmark/results/pilot_summary.md)) ran
K = 250, 1,000, and 4,000 at N = 0 and 16,000 on all three filesystems, 3
repeats each, after the prediction above was recorded. With K = 250 or 1,000,
several configurations had a run-to-run coefficient of variation of 10–35%,
caused by single disturbed runs (for example one GrayFS read phase at 543 µs
against 302–317 µs). The two largest outliers, GrayFS read phases at 468 and
543 µs (K = 250 and 1,000), were the first run of their pilot sessions (every
pilot session started with GrayFS at N = 16,000 and had no burn-in run), and
the pilot used the busier CPUs 2 and 4. AI review agents
were also reading files and running small analyses on the same machine during
the pilot (see
[`benchmark/GENAI_SESSION_SUMMARY.md`](benchmark/GENAI_SESSION_SUMMARY.md)).
Any of these could explain the disturbances; I did not test which. With
**K = 4,000 every configuration's CV was ≤ 2.6%**,
and the longest run (GrayFS, N = 16,000) took 18 s. K = 4,000 was chosen. Its
cost is that a timed create phase grows the directory by 4,000 entries (from N
to N + 4,000), which the analysis accounts for. Two other pilot observations
shaped the design:

* GrayFS's latency rises steadily **within** a phase as the directory grows.
* tmpfs and ext4 create latency rises and falls in a sawtooth with a ~12 ms
  period that does not depend on N. Long phases average over several cycles.

A K larger than the spacing of N means a create or read phase spans
overlapping list lengths (N = 0 covers entries 0–3,999, N = 2,000 covers
2,000–5,999). That smooths the N curve, and it means that create and read
phase means describe list positions N to N + 3,999 while unlink always works
at exactly position N (E1 takes this into account). The ten-bin profile of
each phase resolves list length in steps of 400.

Pilot runs are not used in any result below.

**Other activity during the measured sessions.** In the first five minutes of
the initial experiment (00:55:43–01:00:20 UTC, during rounds 0–2), the AI
assistant edited the analysis script, the orchestrator's source file, and
both READMEs; ran two short analysis tests on scratch data (the analysis
itself pinned to CPUs 12–15, the file copies and output filters around it
unpinned); and ran 11 other short, unpinned commands (edits, searches, and two
dry runs of the orchestrator that printed the follow-up plans). The 1-minute
load average rose to 1.5 during that time (median 0.28 over the session). The
running orchestrator had already loaded its code, the edits only added
options for the follow-ups, and the current `run_bench.py` reproduces the
initial experiment's run order exactly. Leaving out rounds 1 and 2 changes
the GrayFS median slopes by at most 0.05% and any median latency by at most
1.2%; the near-zero tmpfs and ext4 slopes change by at most 0.0022 ns per
entry (tmpfs unlink, −0.0048 to −0.0070)
([`writeup_tables.md`](benchmark/results/writeup_tables.md)). After 01:00:20
UTC nothing else of the assistant's ran until the experiment ended. During
follow-up 1 it ran 39 shell commands. 15 were not pinned away from the
benchmark's CPUs: 13 short file reads and searches, one edit of this file,
and one `nice`d check script. The other 24 used `taskset` to keep their main
work on the E-cores (CPUs 16–19), though many also ran short, unpinned
commands such as `head`, `grep`, or `sed`. It ran nothing during
follow-up 2.

**Changes after the pilot and an AI-assisted design review, before any
initial-experiment trial** (none of them changes the prediction): `syncfs`
before each phase; the `fstatfs` filesystem guard; recording first-operation
latency and the CPU-time, context-switch, disk, and memory counters;
extending the C-state counters, which the pilot recorded for CPUs 2 and 4, to
the hyper-thread siblings; moving the client and daemon from CPUs 2/4 to the
quieter CPUs 3/5; one burn-in run per filesystem at the start of each session
(recorded as round 0 and never summarized), to absorb session-start effects
such as cold binaries; adding N = 6,000 to locate any bend in the GrayFS
curve; and 10 rounds instead of 7. Both follow-up designs (decoy directory and
target position) also date from before the initial experiment: the driver
supported both by 19:19 EST, and the follow-up request trace ran at 19:50
EST. The initial results supplied only their numerical predictions and
decision thresholds, recorded at 20:26 EST.

### Trials, ordering, and summary method

Each **round** runs every one of the 21 configurations (3 filesystems × 7
values of N) once, in a seeded random order (seed 481; the order is recorded
in the CSV). Interleaving keeps slow drift (thermal, background load) from
lining up with one configuration. There are **10 rounds, so 10 trials per
configuration**.

The unit of replication is a run. Each run gives one number per phase, its
mean latency per operation. For each configuration I report the **median of
the 10 trials, with the interquartile range and the full min–max range**, plus
mean, SD, and CV in the summary CSV. The median is robust to an occasional
disturbed run without discarding it. Each operation's distribution (p50/p99)
is kept in the raw data. Growth with N is summarized **per round**: each round
contains every N once, so each round yields one ordinary least-squares slope of
mean latency on N (ns per additional entry). I report the median of the 10
per-round slopes with their min–max, and an exact two-sided sign test of how
many rounds have a positive slope. Slopes between adjacent values of N (from
the medians) show whether the growth is linear. GrayFS/tmpfs ratios are also
computed within each round (same N, same phase) and then summarized by median
and min–max. Quartiles use linear interpolation (the "type 7" rule).

**Exclusions:** a run is excluded only if an operation, a correctness check,
the setup (mount, filesystem guard), or the teardown (unmount, cleanup)
failed, or if it exceeded the 900 s run timeout. Such runs stay in the raw CSV and
are listed in the summary. No run is excluded for being slow or for disagreeing
with the prediction. Burn-in runs (round 0) are not exclusions; they are
planned warm-up runs and are labeled as such in the data.

**Interference flag (decided before the initial experiment):** a phase is
*flagged* as possibly disturbed if the client was involuntarily preempted
(`client_ivcsw` > 0), or if the client's or the daemon's run-queue wait
exceeded 1% of the phase's elapsed time (an involuntary switch means another
task took the CPU; run-queue wait also includes the ordinary delay between a
wake-up and running again, see the follow-up results). Flagged phases are **not** removed from the
main results; I report how many there were and repeat the slope analysis
without them as a sensitivity check.

### Environment (for reproduction)

| Item | Setting |
|---|---|
| Machine | Lab workstation, Intel Core i7-12700K: CPUs 0–15 = 8 P-cores with HT (sibling pairs 0-1, 2-3, …), fixed at 3.6 GHz when busy (`intel_pstate` active, `min_perf_pct` = `max_perf_pct` = 100, turbo disabled, `performance` governor and energy preference); CPUs 16–19 = E-cores at up to 2.7 GHz. 30 GiB RAM. L2 1.25 MB per P-core, L3 25 MB. One logged-in user (`who`) in every session; a second user, connected through a VS Code server that `who` does not list, was active during the follow-ups. 1-minute load average before each run: median 0.28 (initial experiment), 0.40 (follow-up 1), 0.50 (follow-up 2). |
| OS | RHEL 8.10, kernel 4.18.0-553.137.1.el8_10.x86_64 (`CONFIG_HZ=1000`, clocksource `tsc`). SELinux disabled. THP `always` (defrag `madvise`). ASLR on. `intel_idle` with C-states POLL/C1E/C6/C8/C10 enabled (exit latencies 0/2/220/280/680 µs; cannot be limited without root). Spectre-v2 (eIBRS, RSB filling) and register-file-clearing mitigations active. `auditd` running (audit rules are not readable by users, so whether `unlink` is audited is unknown). Endpoint-security agent `wdavdaemon` (Microsoft Defender) running in passive mode, real-time protection off. |
| GrayFS | `src/grayfs -s -f <mnt>` (single-threaded daemon), libfuse 3.3.0 (fuse3-3.3.0-19.el8), built with gcc 8.5.0 `-Wall -Werror -g` (no optimization flag). Mount: `fuse.grayfs rw,nosuid,nodev,relatime,user_id=26677,group_id=26677`. FUSE defaults: `entry_timeout=1.0`, `attr_timeout=1.0`, `negative_timeout=0`, kernel_cache on (no `--direct-io`), no writeback cache (INIT flags `0x0040f039`). Daemon pinned to CPU 5 (`taskset`). |
| tmpfs | `/dev/shm`, mount options `rw,nosuid,nodev` (no `relatime`, so access times update on every read; shared, 16 GiB, nearly empty). |
| ext4 | `/tmp` on an LVM volume on a local NVMe SSD, mount options `rw,relatime` (defaults: `data=ordered`, 5 s journal commit; 14 GiB, 1% used). |
| Client | `benchmark/fsbench` (gcc 8.5.0 `-O2`), one thread, pinned to CPU 3. Clock: `CLOCK_MONOTONIC` via `clock_gettime`. |
| Orchestration | Python 3.6.8, standard library only. Every session's details (CPU frequencies, governors, mount options, versions, binary SHA-256s, git commit, command line) are saved in `data/<experiment>_environment.json`. |

## Initial results and interpretation

Code: [`benchmark/`](benchmark/). Raw data (one session, 2026-12-10 00:55–01:22
UTC, 213 runs): [`data/initial_results.csv`](data/initial_results.csv)
(one row per timed phase), [`data/initial_bins.csv`](data/initial_bins.csv),
[`data/initial_checks.csv`](data/initial_checks.csv),
[`data/initial_cpuidle.csv`](data/initial_cpuidle.csv),
[`data/initial_environment.json`](data/initial_environment.json), console log
[`data/logs/initial_console.log`](data/logs/initial_console.log). Summaries
produced by `python3 benchmark/analyze.py initial`:
[`initial_summary.md`](benchmark/results/initial_summary.md) (all tables,
with IQRs), [`initial_summary.csv`](benchmark/results/initial_summary.csv),
[`initial_slopes.csv`](benchmark/results/initial_slopes.csv),
[`initial_cpu_breakdown.csv`](benchmark/results/initial_cpu_breakdown.csv),
[`initial_cstates.csv`](benchmark/results/initial_cstates.csv).

**Data quality.** All 213 runs (3 burn-in + 210 measured) completed, and all
4,260 correctness checks passed, so nothing was excluded. Variability between
trials was small: the largest coefficient of variation was 2.9% for GrayFS,
3.3% for ext4, and 8.5% for tmpfs (tmpfs unlink at N = 16,000, a 1.7 µs
operation). The interference flag marked 182 of 630 phases:

* 6 GrayFS phases;
* 51 tmpfs phases (50 of them create);
* 125 ext4 phases (58 create, 62 unlink, 5 read).

178 of the 182 were flagged for involuntary context switches, and the median
flagged phase had a single one, with about 4 µs of run-queue wait. That is
under 0.1% of a 20–40 ms phase. I could not see which task preempted the
client: that needs scheduler tracing, which I cannot run on this shared
machine. Recomputing the per-round slopes without flagged phases moves the
GrayFS median slopes by less than 0.1%. Some rounds then keep only some of
their N values: four GrayFS unlink rounds lose their N = 0 phase (one also
loses N = 8,000) and give 18.4 ns per entry, because the unlink curve is
flatter at small N, and one GrayFS create round loses N = 12,000 and gives
31.2. The medians hardly move because most rounds stay complete.
For tmpfs create, ext4 create, and ext4 unlink, no complete round remains
without flagged phases (the reduced slopes come from 6, 3, and 1 partial
rounds), so the sensitivity check is not informative there
([`initial_summary.md`](benchmark/results/initial_summary.md),
[`writeup_tables.md`](benchmark/results/writeup_tables.md)).

*Table 1. create + write 1 KiB + close: mean latency per operation (µs), median [interquartile range] (min–max) of 10 trials; last column: GrayFS/tmpfs ratio computed within each round, median (min–max).*

| files already in dir (N) | GrayFS | tmpfs | ext4 | GrayFS / tmpfs, paired by round: median (min–max) |
|---:|---:|---:|---:|---:|
| 0 | 44.3 [44.2–44.3] (44.1–44.6) | 6.3 [6.3–6.4] (6.2–6.7) | 9.7 [9.7–9.8] (9.5–9.9) | 7.0 (6.6–7.1) |
| 2,000 | 72.4 [72.2–72.7] (71.8–72.9) | 6.4 [6.4–6.4] (6.1–6.6) | 9.7 [9.7–9.8] (9.2–9.9) | 11.4 (11.0–11.8) |
| 4,000 | 116 [115–116] (114–117) | 6.4 [6.4–6.4] (6.1–6.4) | 9.8 [9.7–9.9] (9.3–10.1) | 18.2 (17.9–19.2) |
| 6,000 | 190 [189–191] (189–194) | 6.3 [6.3–6.4] (5.9–6.4) | 9.8 [9.8–9.9] (9.7–10.0) | 30.0 (29.8–31.8) |
| 8,000 | 275 [272–276] (270–278) | 6.3 [6.3–6.4] (6.1–6.5) | 9.7 [9.6–9.7] (9.6–10.1) | 43.3 (41.5–45.6) |
| 12,000 | 402 [402–403] (401–404) | 6.3 [6.3–6.3] (6.1–6.4) | 9.9 [9.7–9.9] (9.3–10.1) | 63.8 (63.2–65.7) |
| 16,000 | 524 [523–525] (522–525) | 6.3 [6.3–6.4] (6.2–6.6) | 10.1 [10.1–10.2] (10.1–10.3) | 82.7 (79.4–84.7) |

*Table 2. open + read + close: mean latency per operation (µs), median [interquartile range] (min–max) of 10 trials; last column: GrayFS/tmpfs ratio computed within each round, median (min–max).*

| files already in dir (N) | GrayFS | tmpfs | ext4 | GrayFS / tmpfs, paired by round: median (min–max) |
|---:|---:|---:|---:|---:|
| 0 | 34.1 [34.1–34.3] (34.0–34.4) | 1.6 [1.6–1.7] (1.6–1.7) | 1.8 [1.8–1.9] (1.8–1.9) | 20.7 (20.4–21.0) |
| 2,000 | 52.1 [51.9–53.6] (51.6–55.8) | 1.7 [1.7–1.7] (1.6–1.7) | 1.9 [1.9–1.9] (1.8–1.9) | 31.3 (30.8–33.7) |
| 4,000 | 82.6 [80.7–83.6] (79.8–85.3) | 1.6 [1.6–1.6] (1.6–1.7) | 1.8 [1.8–1.8] (1.8–1.9) | 50.3 (47.8–52.3) |
| 6,000 | 131 [131–132] (130–137) | 1.6 [1.6–1.6] (1.6–1.6) | 1.8 [1.8–1.8] (1.8–1.8) | 80.9 (79.8–84.1) |
| 8,000 | 183 [182–183] (181–188) | 1.6 [1.6–1.6] (1.6–1.6) | 1.8 [1.8–1.8] (1.8–1.8) | 114 (112–119) |
| 12,000 | 258 [258–259] (257–260) | 1.6 [1.6–1.6] (1.6–1.6) | 1.8 [1.8–1.8] (1.8–1.8) | 163 (161–164) |
| 16,000 | 331 [330–331] (329–332) | 1.6 [1.6–1.6] (1.6–1.6) | 1.8 [1.8–1.8] (1.8–1.8) | 207 (205–211) |

*Table 3. unlink: mean latency per operation (µs), median [interquartile range] (min–max) of 10 trials; last column: GrayFS/tmpfs ratio computed within each round, median (min–max).*

| files already in dir (N) | GrayFS | tmpfs | ext4 | GrayFS / tmpfs, paired by round: median (min–max) |
|---:|---:|---:|---:|---:|
| 0 | 9.1 [9.0–9.2] (9.0–9.3) | 1.7 [1.7–1.8] (1.7–2.1) | 4.8 [4.8–5.0] (4.8–5.1) | 5.2 (4.4–5.4) |
| 2,000 | 25.4 [25.4–25.5] (25.3–25.7) | 1.8 [1.7–1.8] (1.7–2.0) | 5.1 [5.1–5.3] (5.0–5.5) | 14.4 (12.6–14.8) |
| 4,000 | 41.0 [41.0–41.1] (40.9–41.3) | 1.7 [1.7–1.8] (1.7–2.0) | 5.2 [5.2–5.2] (5.2–5.6) | 23.7 (20.1–24.4) |
| 6,000 | 59.6 [59.1–60.1] (58.5–60.4) | 1.7 [1.7–1.7] (1.7–1.8) | 5.2 [5.2–5.3] (5.1–5.6) | 35.0 (33.6–35.9) |
| 8,000 | 109 [108–110] (107–111) | 1.7 [1.7–1.7] (1.7–2.0) | 5.3 [5.3–5.3] (5.3–5.4) | 64.0 (54.8–65.0) |
| 12,000 | 197 [196–197] (196–198) | 1.7 [1.7–1.7] (1.7–2.0) | 5.4 [5.4–5.6] (5.4–5.8) | 115 (98.5–119) |
| 16,000 | 269 [268–269] (268–270) | 1.7 [1.6–1.9] (1.6–2.0) | 5.6 [5.5–5.6] (5.5–5.9) | 159 (135–165) |

*Table 4. Growth with N: OLS slope of the trial means on N, fitted separately in each round (ns per additional entry), median (min–max) over 10 rounds; exact two-sided sign test on the 10 slopes; change in the median latency from N = 0 to N = 16,000.*

| FS | phase | slope, ns/entry: median (min–max) | rounds with slope > 0 | sign test p | change N = 0 → 16,000 |
|---|---|---:|---:|---:|---:|
| GrayFS | create | 31.57 (31.45 to 31.64) | 10/10 | 0.002 | ×11.8 |
| GrayFS | read | 19.49 (19.34 to 19.62) | 10/10 | 0.002 | ×9.7 |
| GrayFS | unlink | 17.00 (16.94 to 17.02) | 10/10 | 0.002 | ×29.6 |
| tmpfs | create | -0.004 (-0.007 to 0.013) | 2/10 | 0.109 | +0.1% |
| tmpfs | read | -0.005 (-0.006 to -0.004) | 0/10 | 0.002 | -3.4% |
| tmpfs | unlink | -0.005 (-0.023 to 0.013) | 4/10 | 0.754 | -2.5% |
| ext4 | create | 0.020 (-0.001 to 0.038) | 9/10 | 0.021 | +3.8% |
| ext4 | read | -0.005 (-0.006 to -0.002) | 0/10 | 0.002 | -3.0% |
| ext4 | unlink | 0.044 (0.020 to 0.052) | 10/10 | 0.002 | +16.3% |

![Per-operation latency vs. directory size, linear scale](benchmark/results/initial_latency_vs_entries.svg)

*Figure 1. Mean latency per operation against N, with every trial shown
(dots) and the median of 10 trials (line). The trial-to-trial spread is
smaller than the markers.*

![Same data on a log scale](benchmark/results/initial_latency_vs_entries_log.svg)

*Figure 2. The same data on a log scale, so that tmpfs and ext4 are visible.*

![Latency inside each phase by tenth](benchmark/results/initial_within_phase.svg)

*Figure 3. Each timed phase split into ten groups of 400 consecutive
operations, plotted against the number of entries in the directory when each
group ran (create) or the list position of the files it read (read). Points
from different N mostly overlap and form one continuous curve (exceptions in
observation 4). Unlink is not plotted; its tenths are listed in
[`writeup_tables.md`](benchmark/results/writeup_tables.md).*

### Observations

1. **GrayFS is slower than both Linux filesystems at every N.** At N = 0, the
   full-phase means are 44.3 / 34.1 / 9.1 µs for create / read / unlink,
   against tmpfs 6.3 / 1.65 / 1.74 µs and ext4 9.7 / 1.85 / 4.8 µs.
   GrayFS/tmpfs, paired by round, is 7.0×, 20.7×, and 5.2×. These N = 0
   phases do not run in an empty directory:
   * the create phase fills the directory from 0 to 4,000 entries;
   * the read phase reads files at list positions 0–3,999;
   * each unlink, by contrast, finds its target at the head of the list.

   In the first tenth of the N = 0 phases (fewer than 400 entries in the
   directory for create, list positions 0–399 for read), GrayFS create takes
   19.99 µs and read 17.07 µs: 4.7× and 10.4× tmpfs's first tenths (4.21 and
   1.64 µs). tmpfs's first-tenth create is the low point of its sawtooth (see
   the pilot), below its 6.3 µs phase mean; against that mean, GrayFS's
   first-tenth create is 3.2×
   ([`writeup_tables.md`](benchmark/results/writeup_tables.md)).
2. **GrayFS latency grows steeply with N; tmpfs and ext4 barely change.** The
   per-round slopes for GrayFS are **31.6 / 19.5 / 17.0 ns per additional
   entry** for create / read / unlink. Each is positive in all 10 rounds
   (sign test p = 0.002), and the ranges across rounds are narrow
   (31.45–31.64, 19.34–19.62, 16.94–17.02; Table 4). At N = 16,000, GrayFS
   takes 524 / 331 / 269 µs per operation, which is 83×, 207×, and 159×
   tmpfs. tmpfs's median slopes are within ±0.005 ns per entry, and its
   latencies change by between −3.4% and +0.1% from N = 0 to 16,000. ext4 changes by +3.8% for create, −3.0% for read, and
   **+16% for unlink** (4.8 → 5.6 µs; slope 0.044 ns per entry, positive in
   all 10 rounds). The read phases of tmpfs and ext4 also got slightly faster
   with N in every round (−3.4% and −3.0%; p = 0.002). That trend is
   consistent but more than a thousand times smaller than GrayFS's change, and
   I have no explanation for it.
3. **GrayFS's growth is not a straight line.** For all three operations, the
   slopes between adjacent values of N start small, peak in the
   6,000–8,000 interval, and then settle at an intermediate value:
   * create: 14.1 → 21.7 → 36.9 → 42.5 → 31.9 → 30.6 ns per entry;
   * read: 9.0 → 15.2 → 24.3 → 25.7 → 18.9 → 18.1;
   * unlink: 8.2 → 7.8 → 9.3 → **24.9** → 21.8 → 18.1.

   For unlink the change happens between N = 6,000 and 8,000.
4. **Within a phase, GrayFS create and read get slower as the phase proceeds;
   unlink does not** (Figure 3 for create and read).
   * create: 20.0 → 68.7 µs from the first to the last tenth at N = 0, and
     471 → 578 µs at N = 16,000;
   * read: 17.1 → 51.2 µs at N = 0, and 299 → 362 µs at N = 16,000;
   * unlink: flat, 270 → 269 µs at N = 16,000. For N ≥ 2,000 every tenth is
     within 5% of its phase median; at N = 0 the first tenth is 10.5 µs and
     the other nine are 8.8–9.0 µs.

   Tenths from different N that cover the same directory sizes (create) or
   the same list positions (read) mostly agree within 4%. For read this holds
   even though the directory as a whole is 2,000 entries larger in the later
   phase. There are three exceptions, all in the first tenth of a phase:
   * the first tenth of the N = 8,000 create phase is 12% slower than the same
     entries reached mid-phase at N = 6,000;
   * the first tenth of the N = 4,000 read phase is 24% slower than the same
     positions at N = 2,000;
   * the first tenth of the N = 6,000 read phase is 4.5% slower than the same
     positions at N = 4,000.

   I have no explanation for these three. Each shifts its phase mean by less
   than 2% (all comparisons in
   [`writeup_tables.md`](benchmark/results/writeup_tables.md)).
5. **Almost all of GrayFS's extra time is CPU time in the daemon.** Between
   N = 0 and 16,000:
   * the daemon's on-CPU time per create rises from 36.7 to 511 µs (read:
     27.8 → 324 µs; unlink: 5.5 → 264 µs);
   * the client's own on-CPU time changes little (create 8.0 → 13.5 µs, read
     6.7 → 7.7, unlink 4.5 → 5.9);
   * the remainder (latency minus both CPU times) stays between −1.0 and
     +0.3 µs at every N. A negative remainder is possible only if the two
     processes were sometimes on a CPU at the same time.

   For tmpfs and ext4, the client's CPU time equals the latency to within
   0.13 µs in every trial.
6. **Each GrayFS operation blocks the client 3, 3, and 2 times** (create, read,
   unlink) at every N, one block per synchronous FUSE request. tmpfs and ext4
   almost never block (at most once in a 4,000-operation phase). The client
   CPU never entered a deep idle state (C6 or deeper) during a GrayFS phase,
   and the daemon CPU did so at most 0.002 times per operation.
7. **The daemon's memory grew from 2.0 MiB (N = 0) to 24 MiB (N = 16,000)** at
   the start of the create phase, all in 4 KiB pages: no transparent huge
   pages in any run.
8. ext4 did **no disk I/O** (zero reads and writes on its block device)
   during any timed phase.
9. On all three filesystems, the first operation of an unlink phase is slower
   than the rest:
   * tmpfs: about 10 µs against a 1.7 µs mean, at every N;
   * ext4: 20–25 µs against about 5 µs, at every N;
   * GrayFS: the excess grows with N, from 10 µs at N = 0 (19 µs against
     9.1 µs) to 37 µs at N = 16,000 (306 µs against 269 µs). The mini-warm-up
     just before the phase has already scanned the whole list, so cold list
     nodes are not an obvious explanation. I did not investigate further.

   One operation in 4,000 moves a phase mean by less than 0.01 µs.

### Did the results support the prediction?

| Prediction (recorded before measuring) | Result | Verdict |
|---|---|---|
| 1. tmpfs flat (slope within ±1 ns/entry) | Slopes within ±0.005 ns/entry; change ≤ 3.4% | Supported |
| 2. ext4 roughly flat, slower than tmpfs for create and unlink | Create 9.7 vs. 6.3 µs, unlink 4.8–5.6 vs. 1.7 µs. Slopes 0.02–0.04 ns/entry, but unlink rises 16% | Supported (with a small, unpredicted unlink trend) |
| 3. GrayFS 4–10× tmpfs even when empty | N = 0 phases: create 7.0×, read 20.7×, unlink 5.2×. First tenth (nearly empty): create 4.7× (3.2× against tmpfs's phase mean, because tmpfs's first tenth is the low point of its sawtooth), read 10.4× | Partly supported: unlink within the range; nearly empty create at or below its lower end; nearly empty read at its upper end, and the whole N = 0 read phase far above it |
| 4. GrayFS roughly linear in N; slopes about 5 : 3 : 3; 2–10 ns per node visit; +0.15–0.8 ms per create at 16,000; ratio well above 50× | Slopes 31.6 : 19.5 : 17.0 = 5 : 3.1 : 2.7, which is 6.3 / 6.5 / 5.7 ns per predicted traversal step. +480 µs per create. 83–207× | Supported in size and ratio; "linear" only roughly (see 5) |
| 5. Possible upward bend once the scanned lines exceed the 1.25 MB L2, around 10,000 entries | The bend comes earlier (steepest between 6,000 and 8,000 entries) and levels off afterwards instead of continuing to steepen | Partly supported |

Nothing that I said would contradict the prediction happened: GrayFS's curve
is far from flat, and its three slopes are close to proportional to the
traversal counts.

*Note (added 2026-12-09 21:52 EST):* prediction 3 counted 3–4 synchronous round trips per
operation. The trace and the client's context switches (observation 6) show
3, 3, and 2, because RELEASE and FORGET are asynchronous.

### Explanations

**E1: GrayFS scans the directory's child list on every request.** Each
GrayFS callback (getattr, create, open, read, write, unlink) rebuilds its path
from the root by walking `bench`'s unsorted list with `strcmp` until the name
matches (`getFileObject` → `gray_child` → `matchChild`); RELEASE and FORGET
are handled by libfuse without a GrayFS callback. `gray_insert` also walks to the tail, and
`gray_remove` walks to the predecessor. So the work per request grows with
the target's position in the list. Four pieces of evidence support this:

* **The slopes are close to proportional to the number of traversals per
  operation** (observation 2): create ≈ 4 name-comparing scans + 1
  tail walk, read ≈ 3 scans, unlink ≈ 2 scans + 1 predecessor walk.
* **The within-phase pattern** (observation 4) is the strongest evidence.
  - During a read phase the directory size is fixed, yet read latency rises
    with the position of the file being read.
  - During an unlink phase the directory shrinks by 4,000 entries, yet unlink
    latency stays flat. In creation order, each removed file is the first
    remaining new file, so it always sits at list position N.

  A cost that depended on directory size instead of list position would
  behave the other way round in both phases.
* **The added time is daemon CPU time** (observation 5). It is computation in
  GrayFS's process, not waiting.
* **A post-hoc refinement of the model fits closely.** Let *s* be the cost per
  node of a name-comparing scan and *p* the cost per node of a pointer-only
  walk, which reads only `sibling`. The code then gives create = 4s + p,
  read = 3s, and unlink = 2s + p per entry.
  - The read and unlink slopes give s = 19.49 / 3 = 6.5 ns and
    p = 17.00 − 2s = 4.0 ns.
  - These predict a create slope of 4s + p = 30.0 ns per entry. The measured
    slope is 31.6, so the model accounts for 95% of it.
  - The create and read phase means describe list positions N to N + 3,999,
    but unlink works at exactly N. Using only the first tenth of every phase
    (positions N to N + 399 for create and read; unlink is at position N in
    every tenth, and its first-tenth slope is 17.01) gives create and read
    slopes of 29.72 and 18.36 ns per entry, s = 6.12 ns, p = 4.77 ns, and a
    predicted create slope of 4s + p = 29.25 ns, 98% of the measured 29.72
    ([`writeup_tables.md`](benchmark/results/writeup_tables.md)).
  - s and p are averages over 0–16,000 entries. The cost per node is not
    constant (observation 3, E3), so they describe the slopes, not the cost
    of any single node visit.

  This decomposition was worked out after seeing the data, so it is an
  explanation, not a tested prediction.

**E2: The fixed cost comes from FUSE round trips and the daemon's work per
request.** In an empty directory a GrayFS operation still needs 2–3
synchronous round trips (observation 6), and the trace shows which: LOOKUP +
CREATE + WRITE, LOOKUP + OPEN + READ, or LOOKUP + UNLINK, with RELEASE/FORGET
sent asynchronously. Its cost splits as follows:

* **Client side.** At N = 0, GrayFS's client uses 7.98 / 6.68 / 4.51 µs of
  CPU per create / read / unlink, against 6.29 / 1.65 / 1.73 µs for the whole
  tmpfs operation ([`initial_cpu_breakdown.csv`](benchmark/results/initial_cpu_breakdown.csv)).
  Part of that is the ordinary system-call and VFS work that tmpfs also does.
  The excess, 1.7 / 5.0 / 2.8 µs, estimates the client side of the round
  trips (queueing each request, sleeping, and being woken on another core).
  For read and unlink that excess alone is more than a whole tmpfs operation.
* **Daemon side.** The clearest case is unlink at N = 0: every target is at
  the head of the list, so no scanning is needed, and the daemon uses 5.5 µs
  of CPU per unlink. Two of its three requests reach GrayFS (LOOKUP calls
  getattr, UNLINK calls unlink); libfuse handles the FORGET itself. That is
  about 2.8 µs per GrayFS callback, including libfuse's share. For each
  callback, libfuse reads the request from `/dev/fuse` and rebuilds the path,
  and GrayFS takes its global lock and splits the path with a `malloc` per
  component (`extractComponents` in `src/pathnames.c`). GrayFS is compiled
  without optimization (`-O0`); I did not measure how much of this time that
  accounts for.

tmpfs answers the same system calls from the kernel's dentry cache with no
context switch at all. Read has the largest ratio (10.4× in the first tenth
of the N = 0 phase) because tmpfs's read is the cheapest operation (1.6 µs),
while GrayFS still pays three round trips for it.

**E3: Per-node cost rises once the list no longer fits in a per-core cache
structure.** From unlink, whose target is exactly at position N, the average
cost per node visit (over its three traversals) is:

* about 2.8 ns up to N = 6,000: (59.6 − 9.1) µs / (3 × 6,000);
* 4.2 ns at N = 8,000;
* 5.4 ns at N = 16,000.

The marginal cost peaks right at the transition (observation 3). That is what
happens when the scanned set outgrows a cache: once it no longer fits, every
node of every scan gets more expensive, not only the additional ones. Each
name-comparing node visit touches two 64-byte cache lines: `name` at offset 4
and `sibling` at offset 1,224 of a 1,232-byte object. Two capacity limits are
close to the observed range (I worked out both estimates after seeing the data;
prediction 5 had placed the bend near 10,000 entries):

* the **1.25 MB L2 cache**: at 128 bytes per node it fills at about 10,000
  nodes, or at about 5,000 if the adjacent-line prefetcher also brings in the
  neighbouring line of each pair;
* the **second-level TLB**: it has 2,048 entries for 4 KiB pages (CPUID leaf
  0x18 on a P-core), and with one object every 1,248 bytes it covers about
  6,700 nodes. The daemon
  had no huge pages (observation 7).

The L2 estimates bracket the transition rather than match it; the TLB
estimate falls inside it. These timing data cannot tell the two apart. Hardware performance counters,
or backing the heap with huge pages, could; I list that as future work.

**Alternatives considered:**

* **Total filesystem size instead of list position (H2).** The heap,
  libfuse's node table, and the kernel's inode cache all grow with N.
  Observation 4 rules out total size as the whole explanation (read latency
  rises during a phase, threefold at N = 0, while the total stays fixed), but
  not as an additional part of the growth between values of N, because N
  changes both. Follow-up 1 tests this.
* **Whole-list cost (H3).** This would mean the cost depends on the length
  of the list, not on where the target is. Observation 4 also rules this out
  as the whole explanation (read latency rises at a fixed list length), but
  positions and lengths are confounded across N. Follow-up 2 tests this.
* **Power management** (deep C-states whose wake-up latency grows with the
  time the client waits). Rejected as the cause of the growth: there were no
  deep idle entries on the client CPU, the remainder in observation 5 stays
  near zero at every N, and the growth is daemon CPU time. The client's CPU time does
  rise a little at large N (+5.5 µs per create at N = 16,000). That may come
  from colder caches after longer waits, but it is about 1% of the effect.
* **Background interference or noise.** Rejected: the trial-to-trial spread
  is a few percent, slopes are consistent in every round, excluding flagged
  phases changes the GrayFS median slopes by less than 0.1%, and leaving out
  the rounds that overlapped the assistant's activity changes them by at most
  0.05%.
* **Measurement artifacts.** Asynchronous RELEASE and FORGET messages are
  processed between the client's requests, so they shift time between
  individual operations but not in or out of a phase total (apart from a few
  FORGETs at the phase edges). Reading the clock after every operation costs
  14.8 ns on the driver's CPU ([`benchmark/clockcost.c`](benchmark/clockcost.c)),
  the same on every filesystem.
* **The ext4 unlink trend** (+0.8 µs over 16,000 entries) may come from ext4
  having to find and remove the entry in a larger hashed (htree) directory.
  I did not test this.
* **The slow first unlink** (observation 9) is one operation in 4,000, so it
  does not affect the comparison.

**Does the benchmark measure what the question asks?** Mostly, with one
caveat. The trace shows that each timed operation sends the intended requests
and nothing else; the added time is GrayFS daemon CPU time (observation 5),
not waiting or disk I/O (observation 8); the within-phase tenths show that the
cost follows directory size (create) or list position (read); and follow-up 1
shows that it follows the timed directory, not the total size of the
filesystem. The caveat is that N is not constant within a phase: a create
phase grows the directory from N to N + 4,000 entries and a read phase reads
positions N to N + 3,999, so the N = 0 values describe directories of 0–4,000
entries. The first tenths and the unlink results, whose target is always at
position N, cover that gap.

## Follow-up experiment

### Explanation under test and design (recorded 2026-12-09 20:26 EST, after the initial analysis and before any follow-up run)

The initial results point to **H1: GrayFS's extra cost is the linear scan of
the timed directory's own child list.** Every callback re-resolves its path
by scanning `bench`'s list from the head until the name matches, and create
and unlink add walks to the tail or the predecessor, so an operation's cost
should depend on **where its target sits in that list**. Two alternatives fit
the initial data equally well, because increasing N changes several things at
once:

* **H2 (total size):** the cost comes from how much the filesystem holds in
  total: a larger daemon heap (more memory-system misses), libfuse's node
  table, or the kernel's FUSE inodes and dentries. N grows all of these along
  with `bench`'s list.
* **H3 (whole list):** the cost depends on the length of `bench`'s list as a
  whole (for example, if some step always traversed the entire list), not on
  the target's position.

Two follow-ups each change one thing and keep everything else (K = 4,000,
1 KiB files, the per-trial procedure, pauses, warm-up, pinning, all
correctness checks, 10 randomized rounds, burn-in) the same as the initial
experiment. tmpfs and ext4 run alongside as controls.

**Follow-up 1, decoy directory (tests H1 against H2).** The 16,000 prefilled
files go into a sibling directory `decoy/` instead of `bench/`. GrayFS then
holds the same number of files, with the same heap size, libfuse nodes, and
kernel inodes, but `bench`'s own list starts empty. In the same rounds, the
same 16,000 files go into `bench/` itself (as in the initial experiment), and
an empty filesystem (N = 0) is the baseline. Seed 482.

* H1 predicts, for all three phases, GrayFS decoy ≈ empty (within 10%; the
  initial N = 0 values were 44 / 34 / 9.1 µs for create / read / unlink), while
  same-directory minus decoy ≈ the initial N = 16,000 minus N = 0 difference
  (about 480 / 297 / 260 µs).
* H2 predicts decoy ≈ same directory.
* **Decision rule:** H1 is supported for a phase if the median paired
  (decoy − empty) difference is below 10% of the median paired
  (same directory − empty) difference. H2 is supported if it is above 50%.
  Anything between is mixed.
* tmpfs and ext4: all three conditions within about 5% (ext4 unlink was 16%
  higher at N = 16,000 than at N = 0 in the initial experiment, so a similar
  same-directory effect there would not be surprising).

**Follow-up 2, target position (tests H1 against H3).** `bench` is prefilled
with N = 16,000 files, and the timed phases read and then unlink 4,000 of
those prefilled files: the **head** (list positions 0–3,999), the **middle**
(6,000–9,999), or the **tail** (12,000–15,999) of the list. There is no create
phase. A control in the same rounds reads and unlinks the head of a
4,000-entry directory (positions 0–3,999 again). Each target is read only
once per mount, so GrayFS's page cache cannot serve it; the untimed trace
([`data/diagnostics/trace_followup_request_counts.csv`](data/diagnostics/trace_followup_request_counts.csv))
confirms each read still sends LOOKUP, OPEN, READ, and RELEASE. In ascending
order, each unlink finds its target at the group's first position (0, 6,000,
or 12,000). Seed 483.

* H1 predicts that GrayFS cost follows the targets' positions and ignores the
  entries behind them. Head ≈ the 4,000-entry control (within 15%). Middle and
  tail ≈ the initial experiment's phases that read the same positions: read
  ≈ 131 µs (initial N = 6,000) and ≈ 258 µs (initial N = 12,000); unlink
  ≈ 60 µs and ≈ 197 µs (initial N = 6,000 and 12,000, whose unlinks also
  worked at exactly those positions).
* H3 predicts head ≈ middle ≈ tail, all far above the control (read about
  300 µs, unlink about 270 µs, like the initial N = 16,000 values).
* **Decision rule:** H1 is supported if head(16,000) is within 15% of the
  control, and the paired tail − head difference is at least half of the
  initial experiment's N = 12,000 − N = 0 difference (read 224 µs, unlink
  188 µs). H3 is supported if head(16,000) − control exceeds half of that
  difference.
* tmpfs and ext4: |tail − head| below 5% of head.

**Notes added after both follow-ups (2026-12-09 21:52 EST; the pre-registered text above is
unchanged):**

* "Two alternatives fit the initial data equally well" overstates it.
  Observation 4 had already ruled out H2 and H3 as the whole explanation; what
  the initial data left open was whether either adds a part of the growth
  between values of N. The follow-ups test that.
* Both designs date from before the initial experiment (see "Changes after
  the pilot"); only the numerical predictions and thresholds above were
  written after the initial analysis.
* The pre-registered read difference "297 µs" should have been 296 µs (the
  initial medians differ by 296.49 µs). The decision rules do not use it.
* The H3 numbers are wrong. Under H3 the cost depends on the list's length.
  Follow-up 2's read phase runs in a 16,000-entry list and its unlink phase
  shrinks the list from 16,000 to 12,000 entries, as in the initial
  N = 12,000 phases (read 258 µs, unlink 197 µs), not the N = 16,000 phases.
  So H3 predicts about 258 / 197 µs for head, middle, and tail alike. For the
  tail that is the same as H1's prediction, so only the head and middle
  targets separate H1 from H3. The decision rule compares head(16,000) with
  the control and is not affected.

### Follow-up results

Both follow-ups used the initial experiment's procedure, correctness checks,
and summary method unchanged. Repeating the decision quantities without
flagged phases leaves every outcome unchanged (for GrayFS unlink only 2–6
rounds of follow-up 1 and 4 of follow-up 2 remain): the decoy shares stay at
0.2%, −0.3%, and 0.0%, head(16,000) − control at +0.15 / +0.17 µs, and
tail − head at 225 / 188 µs
([`writeup_tables.md`](benchmark/results/writeup_tables.md)).

| | Follow-up 1: decoy directory | Follow-up 2: target position |
|---|---|---|
| Session (UTC) | `20261210T012649Z`, 01:26–01:39 | `20261210T013949Z`, 01:39–01:52 |
| Runs | 93 (3 burn-in + 90 measured), none failed | 123 (3 burn-in + 120 measured), none failed |
| Correctness checks | 2,070, all passed | 1,968, all passed |
| Largest GrayFS CV | 1.1% | 2.4% |
| Raw data | [`data/followup_decoy_results.csv`](data/followup_decoy_results.csv), [`_bins`](data/followup_decoy_bins.csv), [`_checks`](data/followup_decoy_checks.csv), [`_cpuidle`](data/followup_decoy_cpuidle.csv), [`_environment`](data/followup_decoy_environment.json), [log](data/logs/followup_decoy_console.log) | [`data/followup_position_results.csv`](data/followup_position_results.csv), [`_bins`](data/followup_position_bins.csv), [`_checks`](data/followup_position_checks.csv), [`_cpuidle`](data/followup_position_cpuidle.csv), [`_environment`](data/followup_position_environment.json), [log](data/logs/followup_position_console.log) |
| Summaries | [`followup_decoy_summary.md`](benchmark/results/followup_decoy_summary.md) | [`followup_position_summary.md`](benchmark/results/followup_position_summary.md) |

The decision rules are applied by `python3 benchmark/analyze.py decisions`
([`followup_decisions.md`](benchmark/results/followup_decisions.md)).

**Conditions.** The machine is shared. A second user connected to it
(through a VS Code server) 30 s before follow-up 1 began, and later started
an idle GrayFS daemon of their own. Their processes used less than 20 s of
CPU in total between their arrival and the end of the follow-ups. One
process snapshot shows one of them on CPU 4, which is the sibling hardware
thread of the daemon's CPU. The decoy session repeats two conditions of the
initial experiment (16,000 files and no files, in the timed directory). Their
medians reproduce the initial medians to within 0.6% for GrayFS and 1.3% for
tmpfs and ext4. The position control (the head of a 4,000-entry directory)
matches the initial N = 0 phases at the same positions to within 2%. The
AI assistant's own activity during both follow-ups is described under "Pilot
and choice of K".

**Interference flags.**

* Follow-up 1: 26 tmpfs create, 26 ext4 create, 26 ext4 unlink, and 12
  GrayFS phases.
* Follow-up 2: 34 ext4 unlink, 8 GrayFS unlink, and 3 other phases.

Nearly every flagged GrayFS phase is a fast unlink (about 9 µs per operation)
with **no** involuntary context switch and about 400 µs of run-queue wait.
That wait is the ordinary delay between a wake-up and running again, about
50 ns for each of the 8,000 wake-ups. It crosses the 1% threshold only
because these phases are short. The pre-registered rule therefore has false
positives, and it should have scaled with the number of wake-ups. I did not
change the rule after seeing data, and flagged phases are included in every
summary.

#### Follow-up 1: decoy directory

*Table 5. Follow-up 1: mean latency per operation (µs), median [interquartile range] (min–max) of 10 trials.*

| FS | phase | timed directory empty, no other files | 16,000 files in a sibling directory | 16,000 files in the timed directory |
|---|---|---:|---:|---:|
| GrayFS | create | 44.3 [44.3–44.4] (44.1–44.7) | 45.3 [45.2–45.4] (45.0–45.7) | 525 [524–526] (523–526) |
| GrayFS | read | 34.3 [34.3–34.4] (33.9–34.6) | 33.4 [33.3–33.5] (33.3–33.9) | 331 [330–332] (330–332) |
| GrayFS | unlink | 9.12 [9.01–9.20] (8.96–9.23) | 9.02 [9.00–9.04] (8.93–9.18) | 269 [269–269] (269–270) |
| tmpfs | create | 6.34 [6.26–6.38] (5.94–6.51) | 6.35 [6.31–6.39] (6.16–6.49) | 6.35 [6.29–6.40] (5.94–6.69) |
| tmpfs | read | 1.64 [1.63–1.65] (1.62–1.67) | 1.60 [1.59–1.61] (1.57–1.63) | 1.60 [1.59–1.60] (1.58–1.67) |
| tmpfs | unlink | 1.75 [1.72–1.78] (1.70–2.05) | 1.70 [1.68–1.74] (1.63–2.01) | 1.72 [1.68–1.76] (1.65–1.98) |
| ext4 | create | 9.73 [9.67–9.75] (9.11–10.1) | 9.77 [9.73–9.78] (9.65–9.97) | 10.1 [10.1–10.2] (10.0–10.5) |
| ext4 | read | 1.83 [1.82–1.84] (1.81–1.88) | 1.80 [1.79–1.81] (1.76–1.82) | 1.79 [1.78–1.81] (1.78–1.82) |
| ext4 | unlink | 4.77 [4.76–4.79] (4.72–5.00) | 4.69 [4.67–4.71] (4.66–5.07) | 5.63 [5.60–5.76] (5.58–5.94) |

*Table 6. Follow-up 1: differences paired within each round, median (min–max) over 10 rounds, in µs, and the pre-registered decision rule (share = (decoy − empty) / (same directory − empty)). The initial-experiment column is a difference of medians, and the control percentages are the paired medians as a percentage of the empty-directory median. Tables 4–8 are generated by `python3 benchmark/analyze.py writeup` ([`writeup_tables.md`](benchmark/results/writeup_tables.md)).*

| FS | phase | decoy − empty | same directory − empty | initial experiment, N = 16,000 − N = 0 (difference of medians) | share | outcome |
|---|---|---:|---:|---:|---:|---|
| GrayFS | create | +1.00 (+0.35 to +1.38) | +480 (+479 to +482) | +480 | 0.2% | H1 supported |
| GrayFS | read | -0.90 (-1.18 to -0.44) | +297 (+295 to +298) | +296 | -0.3% | H1 supported |
| GrayFS | unlink | -0.09 (-0.23 to +0.11) | +260 (+260 to +261) | +260 | 0.0% | H1 supported |
| tmpfs | create | +0.06 (-0.17 to +0.35) | +0.04 (-0.39 to +0.41) | +0.01 | – | control: +0.9% / +0.7% of empty |
| tmpfs | read | -0.04 (-0.08 to -0.00) | -0.03 (-0.07 to +0.01) | -0.06 | – | control: -2.6% / -1.9% of empty |
| tmpfs | unlink | -0.07 (-0.32 to +0.31) | -0.03 (-0.40 to +0.20) | -0.04 | – | control: -4.0% / -1.9% of empty |
| ext4 | create | +0.04 (-0.43 to +0.61) | +0.39 (+0.10 to +1.00) | +0.37 | – | control: +0.4% / +4.1% of empty |
| ext4 | read | -0.03 (-0.08 to -0.00) | -0.04 (-0.06 to -0.01) | -0.06 | – | control: -1.8% / -2.1% of empty |
| ext4 | unlink | -0.09 (-0.33 to +0.35) | +0.87 (+0.58 to +1.18) | +0.78 | – | control: -1.9% / +18.3% of empty |

![Latency by where the existing files are kept](benchmark/results/followup_decoy_latency.svg)

*Figure 4. Follow-up 1 on a log scale: each dot is one trial, and the line
joins the medians.*

* **GrayFS ignores files that are not in the timed directory.** With the
  16,000 files in a sibling directory, GrayFS's latency stays within 2.6% of
  the empty-filesystem value for every operation. With the same files in the
  timed directory, it rises by 480 / 297 / 260 µs (create / read / unlink),
  the same as the initial experiment's N = 16,000 − N = 0 differences
  (480 / 296 / 260 µs). The share of the effect that follows total size is
  0.2%, −0.3%, and 0.0%, so the pre-registered rule supports H1 for all three
  operations.
* **H2 is rejected.** The heap, libfuse's node table, and the kernel's inode
  cache all held 16,000 more objects in the decoy condition, and none of them
  slowed GrayFS by more than a few percent.
* **Two small residuals remain.** Decoy create is 1.0 µs slower than empty in
  every round, and decoy read is 0.9 µs faster in every round. Both are under
  3% of the empty cost and in opposite directions, and I have no explanation
  for them. Two untested possibilities: the 20 MB of decoy objects change
  where new objects land in memory, or the different file names matter. The
  decoy condition's timed files are `f016000`–`f019999`, because the prefill
  used the first 16,000 names, while the empty condition's are
  `f000000`–`f003999`, so the `strcmp` calls compare different strings.
* **The controls behaved as predicted, with one exception.** tmpfs stays
  within 4% everywhere, and ext4 within 5% except unlink with the files in
  the timed directory (+18%). That ext4 rise disappears when the files are in
  the sibling directory (−1.9%). So ext4's unlink cost, too, depends on the
  size of the directory itself rather than on the total number of files,
  which matches the +16% seen in the initial experiment.

#### Follow-up 2: target position

*Table 7. Follow-up 2: mean latency per operation (µs), median [interquartile range] (min–max) of 10 trials. GrayFS list positions of the targets: head 0–3,999, middle 6,000–9,999, tail 12,000–15,999.*

| FS | phase | control: head of a 4,000-entry directory | head of a 16,000-entry directory | middle | tail |
|---|---|---:|---:|---:|---:|
| GrayFS | read | 33.5 [33.4–33.5] (33.3–33.7) | 33.6 [33.5–33.7] (33.4–33.9) | 128 [127–128] (126–128) | 258 [258–258] (257–259) |
| GrayFS | unlink | 9.02 [8.95–9.09] (8.92–9.10) | 9.19 [9.10–9.30] (8.98–9.77) | 60.1 [59.4–60.3] (58.3–60.7) | 197 [197–197] (196–198) |
| tmpfs | read | 1.64 [1.64–1.66] (1.62–2.14) | 1.64 [1.64–1.66] (1.63–1.69) | 1.68 [1.67–1.69] (1.64–1.73) | 1.65 [1.64–1.69] (1.63–1.75) |
| tmpfs | unlink | 1.77 [1.75–1.80] (1.71–2.07) | 1.77 [1.74–1.81] (1.72–2.07) | 1.73 [1.70–1.76] (1.69–2.10) | 1.77 [1.70–1.94] (1.68–2.02) |
| ext4 | read | 1.84 [1.83–1.85] (1.83–1.86) | 1.83 [1.83–1.85] (1.82–1.86) | 1.92 [1.90–1.94] (1.88–1.95) | 1.88 [1.87–1.89] (1.86–1.89) |
| ext4 | unlink | 4.76 [4.75–4.98] (4.72–5.17) | 5.01 [5.00–5.03] (4.98–5.36) | 5.17 [5.16–5.22] (5.12–5.40) | 5.48 [5.46–5.70] (5.44–5.81) |

*Table 8. Follow-up 2: differences paired within each round, median (min–max) over 10 rounds, in µs, and the pre-registered decision rule. The threshold is half of the initial experiment's N = 12,000 − N = 0 difference.*

| FS | phase | head(16,000) − control | tail − head | threshold | middle, tail vs. initial phases at the same positions | outcome |
|---|---|---:|---:|---:|---:|---|
| GrayFS | read | +0.15 (-0.13 to +0.50) | +225 (+224 to +225) | 112 | -2.8%, 0.0% | H1 supported |
| GrayFS | unlink | +0.15 (+0.02 to +0.86) | +188 (+187 to +188) | 94 | +0.8%, 0.0% | H1 supported |
| tmpfs | read | +0.00 (-0.50 to +0.03) | +0.01 (-0.04 to +0.11) | – | – | control: tail − head = +0.4% of head |
| tmpfs | unlink | +0.01 (-0.13 to +0.20) | -0.05 (-0.15 to +0.27) | – | – | control: tail − head = -2.6% of head |
| ext4 | read | -0.01 (-0.03 to +0.02) | +0.04 (+0.01 to +0.07) | – | – | control: tail − head = +2.3% of head |
| ext4 | unlink | +0.25 (-0.11 to +0.29) | +0.47 (+0.13 to +0.80) | – | – | control: tail − head = +9.3% of head |


![Latency vs. target position](benchmark/results/followup_position_N16000_latency_vs_position.svg)

*Figure 5. Follow-up 2: GrayFS latency against the list position of the files
read or unlinked, all in the same 16,000-entry directory. tmpfs and ext4 lie
along the bottom.*

* **Entries behind the target add almost nothing.** Reading or unlinking the
  first 4,000 files of a 16,000-entry directory costs 0.15 µs more than in a
  4,000-entry directory: +0.4% for read (positive in 8 of 10 rounds) and
  +1.7% for unlink (positive in all 10 rounds, sign test p = 0.002). That is
  under 0.1% of the head-to-tail difference. The unlink difference is small
  but consistent, and I have no explanation for it. In the code the scans
  stop at the target, so the 12,000 entries behind it should never be visited
  (an inference from the code, not a measurement).
* **Cost tracks list position.** Tail targets cost 225 µs more than head
  targets for read and 188 µs more for unlink, in every round, which equals
  the initial experiment's N = 12,000 − N = 0 differences (224 and 188 µs).
  The middle and tail medians match the initial phases that worked at the
  same list positions to within 3%, even though in the initial experiment
  the middle positions sat in a 10,000-entry directory rather than a
  16,000-entry one.
* **The rules give H1, not H3.** Both pre-registered rules return H1 for read
  and unlink, and the H3 condition (head far above the control) is clearly
  not met.
* **The per-position cost is higher between 6,000 and 12,000.** The step
  from head to middle costs 15.7 ns per position for read and 8.5 for unlink.
  From middle to tail it costs 21.8 and 22.8. This is consistent with the rise
  that the initial experiment located between 6,000 and 8,000 entries (E3);
  follow-up 2's targets are too far apart to locate it more precisely.
* **Controls:** tmpfs shows no position effect, and ext4 read changes by 2.3%
  from head to tail. ext4 unlink is the one control outside the predicted 5%
  band: tail files take 0.47 µs (9.3%) longer to unlink than head files, and
  head files take 0.25 µs longer in the larger directory. ext4 places entries
  by a hash of the name, not in creation order, so "position" means
  something else there. I did not investigate this.

### How the follow-ups changed my interpretation

The follow-ups **strengthen E1**. The within-phase data had already ruled
out H2 and H3 as the whole explanation; the follow-ups show that neither adds
a measurable part.

* **Before them**, part of GrayFS's growth between values of N could still
  have come from the total amount of data in the filesystem (H2) or from the
  length of the list as a whole (H3), on top of the target's position (E1).
* **Follow-up 1** held the total fixed and moved the files out of the
  directory: the cost disappeared (|share| ≤ 0.3%), which rules out H2.
* **Follow-up 2** held the list length fixed and moved the targets: the cost
  followed position, and the entries behind the targets added only about
  0.15 µs (median of the paired differences), which rules out H3.
* **E1's discriminating predictions held:** decoy within 2.6% of empty, head
  within 1.7% of the control, and middle within 3% of the initial phases at
  the same positions. The same-directory and tail results also matched the
  initial experiment, but every hypothesis predicted those, so they show only
  that the measurements reproduce.

What remains unresolved:

* **E3**, the rise in per-node cost between about 6,000 and 8,000 entries,
  is consistent with follow-up 2 but was not tested. The L2 cache and the
  second-level TLB remain plausible causes.
* **E2**, the split of the fixed per-operation cost among round trips,
  libfuse, and GrayFS's own code, rests on counts and CPU-time measurements
  from the initial experiment, not on a follow-up.

## Conclusions and limitations

**Answer to the question.** As a directory grows from empty to 16,000
entries, GrayFS's cost per operation grows steadily. Phase means at N = 0 and
N = 16,000 (create and read phases add or read 4,000 more entries, so they
average over N to N + 3,999):

* create + write + close: 44 → 524 µs;
* open + read + close: 34 → 331 µs;
* unlink (always at list position N): 9 → 269 µs.

Averaged over the range, that is about 32, 19, and 17 ns per additional
entry, but the growth is not a straight line: each added entry costs
8–14 ns between N = 0 and 2,000, 25–42 ns between 6,000 and 8,000, and
18–31 ns between 12,000 and 16,000 (observation 3). Over the same range, tmpfs (1.6–6.4 µs per operation) and ext4
(1.8–10 µs) change by at most a few percent. The one exception is ext4
unlink, at +16%. In a nearly empty directory (the first tenth of the N = 0
phases) GrayFS is about 3–10× slower than tmpfs (5–21× averaged over the
N = 0 phases), and 83–207× slower at N = 16,000.

**Connection to the implementation.** The growth comes from how GrayFS finds
a file:

* Every GrayFS callback resolves the full path again
  (`getFileObject` → `gray_child`). Resolving it means scanning the
  directory's unsorted, singly linked child list from the head with `strcmp`
  (`matchChild`).
* `gray_insert` and `gray_remove` add a walk to the tail or to the
  predecessor.
* Each operation leads to a fixed number of traversals (from the request
  traces and the code):
  * a create resolves the target's path four times (once for LOOKUP, twice
    for CREATE, once for WRITE), plus one walk to the tail;
  * a read resolves it three times (LOOKUP, OPEN, READ);
  * an unlink resolves it twice (LOOKUP, UNLINK), plus one walk to the
    predecessor.

Each operation therefore costs a few list traversals to the target's
position. Averaged over 0–16,000 entries, the slopes correspond to about
6.5 ns per node of a name-comparing scan and 4 ns per node of a pointer-only
walk; the cost per node is lower in small directories and higher in large
ones (E3). Fitting the read and unlink slopes with these counts predicts the
create slope to within 5% (within 2% when create and read are compared at the
same list positions as unlink). Both follow-ups confirm that the cost follows
the target's position in its own directory's list. It does not follow the
total size of the filesystem, and the part of the list beyond the target adds
only about 0.15 µs per operation. tmpfs and ext4
look names up in the kernel's hashed dentry cache, and ext4 also keeps a
hashed (htree) directory index. So their lookups barely depend on directory
size in this range; the only exception is a small rise in ext4 unlink. A
hash table in each GrayFS directory would remove most of the dependence on
N, and a balanced tree would make it logarithmic. libfuse's low-level,
inode-number API would avoid re-resolving paths altogether. I did not test
any of these.

**What the evidence does not cover:**

* **One machine and one placement.**
  * All results come from one i7-12700K at a fixed 3.6 GHz, with the client
    and daemon pinned to separate P-cores.
  * GrayFS's fixed cost depends on how fast one core can wake a process on
    another.
  * The per-node cost depends on this CPU's caches: a 1.25 MB L2 per core,
    and 2,048 second-level TLB entries for 4 KiB pages (from `cpuid`).
  * Both would differ on other hardware or with other pinning.
* **An unoptimized, single-threaded GrayFS.** GrayFS was built without
  optimization (`-O0`) and run with `-s`. I did not measure an optimized
  build. I expect it would lower both the fixed cost and the per-node cost,
  but not remove the dependence on position.
* **A fresh heap in every run.** Every run mounted a new GrayFS, so the list
  nodes were allocated one after another. A long-lived GrayFS whose files are
  created and deleted over time would scatter the nodes in memory, which
  would probably make each node visit more expensive. These results are
  likely a best case for GrayFS.
* **A narrow workload.**
  * At most 20,000 entries, all in one directory level.
  * 7-character names and 1 KiB files.
  * One client thread and no `fsync`.
  * ext4 did no disk I/O during timed phases, so the ext4 numbers describe
    its in-memory metadata path, not its storage.
* **A shared machine.**
  * Security agents (auditd with rules I could not read, Microsoft Defender
    in passive mode) ran throughout. They may add cost to each system call,
    and GrayFS makes more system calls per operation than tmpfs or ext4.
  * Another user was active during the follow-ups.
  * The AI assistant edited files and ran short commands on the machine
    during the first five minutes of the initial experiment and during
    follow-up 1 (see "Pilot and choice of K"). Leaving out the affected rounds
    of the initial experiment changes the GrayFS slopes by at most 0.05% and
    any median latency by at most 1.2%.
  * The interference counters see direct competition for the benchmark's
    CPUs, but not contention for the shared L3 cache, memory, or the sibling
    hardware threads. Re-measured conditions agreed within 1.3% across
    sessions, which suggests these effects were small.
* **An imperfect interference flag.** The pre-registered flag was too strict:
  single preemptions flagged most tmpfs/ext4 create phases, and ordinary
  wake-up delays flagged fast GrayFS phases. So the flagged-phase sensitivity
  check is informative only for GrayFS.

**What I would investigate next:**

* **Whether L2 capacity or TLB reach causes the per-node cost rise near
  6,000–8,000 entries (E3).** Two ways to test it:
  * count L2 misses and page walks in the daemon with hardware performance
    counters (`perf` user-space events are permitted on this machine);
  * back GrayFS's heap with 2 MiB pages, which would remove the TLB limit but
    not the L2 limit. Setting glibc's `MALLOC_TOP_PAD_` large enough lets the
    kernel use transparent huge pages for the heap.
* Why ext4's unlink cost depends on directory size and on which files are
  removed.
* How a hash-table directory in GrayFS changes these curves.

This investigation was carried out with GenAI assistance, which is
documented in
[`benchmark/GENAI_SESSION_SUMMARY.md`](benchmark/GENAI_SESSION_SUMMARY.md) and
`DAAW.md`. Learning and GenAI reflections are in
[reflection.md](reflection.md).
