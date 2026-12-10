/*
 * fsbench.c -- one trial of the GrayFS-vs-Linux small-file benchmark.
 *
 * Question: how does the cost of small-file operations change as the number
 * of entries in ONE directory grows?  One invocation of this program runs one
 * trial of one configuration against one directory:
 *
 *   1. (untimed) check that the target directory is empty, then "prefill" it
 *      with N files f000000 .. f(N-1), each exactly --size bytes.  Before
 *      every timed phase the filesystem is flushed with syncfs (untimed).
 *   2. (untimed) warm-up: --warmup cycles of create/read/unlink using separate
 *      warm-up names (w000000 ...), so the directory ends unchanged.
 *   3. For each timed phase listed in --phases (in order):
 *        a. (untimed) pause --pause seconds, so every FUSE entry/attribute
 *           cache entry (1 s default timeouts) has expired and each operation
 *           sends the same FUSE requests in every trial.
 *        b. (untimed) --mini-warmup create/read/unlink cycles on warm-up names
 *           to wake the CPUs and the FUSE daemon after the pause.
 *        c. (TIMED) K operations:
 *             create : openat(O_CREAT|O_EXCL|O_WRONLY) + write(size) + close
 *             read   : openat(O_RDONLY) + read(up to 4096) + close
 *             unlink : unlinkat
 *           CLOCK_MONOTONIC is read once before the first operation and once
 *           after every operation, so latency(i) = t[i+1] - t[i] and the
 *           phase total is t[K] - t[0].  Only syscall return values are
 *           checked inside the timed loop.
 *        d. (untimed) verify the resulting directory listing, sizes, and
 *           contents (read data is checked against the expected pattern).
 *   4. (untimed) final verification of the listing and of every remaining
 *      file's contents.
 *
 * All file operations use *at() calls relative to a directory descriptor, so
 * no path prefix (e.g. the NFS directories above the GrayFS mount point) is
 * walked inside the timed loop and the path depth is the same on every
 * filesystem.  Each file holds a unique deterministic byte pattern that
 * contains NUL bytes; its first 4 bytes encode the file's index.
 *
 * Output (stdout, one record per line, comma separated):
 *   CONFIG,<key>,<value>
 *   RESULT,<phase>,<ops>,<elapsed_ns>,<mean_us>,<sd_us>,<min_us>,<p50_us>,
 *          <p90_us>,<p99_us>,<max_us>,<target_start>,<target_end>,
 *          <entries_before>,<entries_after>,<first_us>   (first_us: the phase's
 *          first operation alone, which absorbs any wake-up after the pause)
 *   BIN,<phase>,<bin>,<op_start>,<op_end>,<mean_us>
 *   IDLE,<phase>,<cpu>,<state>,<entries during phase>,<residency us>
 *   RUSAGE,<phase>,<voluntary csw>,<involuntary csw>,<minor faults>,<major faults>
 *   PEER,<phase>,<pid>,<voluntary csw>,<involuntary csw>   (with --watch-pid)
 *   DISK,<phase>,<dev>,<reads>,<writes>,<sectors written>   (with --diskstat)
 *   MEM,<phase>,<daemon RSS KiB>,<daemon AnonHugePages KiB> at phase start
 *   SCHED,<phase>,<client on-CPU ns>,<client run-queue wait ns>,
 *          <daemon on-CPU ns>,<daemon run-queue wait ns>    (daemon: --watch-pid)
 *   CHECK,<name>,<ok|fail>,<detail>
 *   STATUS,<ok|fail>,<message>
 * The exit status is 0 only if every operation and every check succeeded.
 */
#define _GNU_SOURCE
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <getopt.h>
#include <inttypes.h>
#include <math.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/resource.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <sys/vfs.h>
#include <time.h>
#include <unistd.h>

#define MAX_SIZE 1024          /* GrayFS's per-file capacity */
#define READ_SLOT 4096         /* bytes requested by each timed read() */
#define NBINS 10               /* per-phase latency profile bins */
#define WARM_BASE 1000000L     /* warm-up files use indices >= WARM_BASE */
#define MAX_PHASES 8

enum phase_kind { PH_CREATE, PH_READ, PH_UNLINK };
static const char *phase_name[] = { "create", "read", "unlink" };

/* where[idx]: 0 = absent, IN_DIR = in the timed directory, IN_PREFILL = in
 * a separate prefill directory (only when --prefill-dir differs). */
enum { ABSENT = 0, IN_DIR = 1, IN_PREFILL = 2 };

static struct {
    const char *dir;
    const char *prefill_dir;
    long prefill;
    long ops;
    long size;
    long warmup;
    long mini_warmup;
    double pause;
    long target_start;
    int markers;
    const char *cpuidle;   /* comma list of CPUs whose C-state counters to record */
    long watch_pid;        /* GrayFS daemon pid: record its context switches */
    const char *expect_fs; /* fuse | tmpfs | ext4: refuse to run on anything else */
    const char *diskstat;  /* block device (e.g. dm-1) whose I/O counts to record */
    enum phase_kind phases[MAX_PHASES];
    int nphases;
} cfg = { NULL, NULL, 0, 1000, 1024, 50, 10, 2.0, -1, 0, NULL, 0, NULL, NULL, { PH_CREATE }, 0 };

static int failed = 0;

static void check(const char *name, int ok, const char *fmt, ...)
{
    char detail[512];
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(detail, sizeof(detail), fmt, ap);
    va_end(ap);
    printf("CHECK,%s,%s,%s\n", name, ok ? "ok" : "fail", detail);
    fflush(stdout);
    if (!ok)
        failed = 1;
}

static void die(const char *fmt, ...)
{
    char msg[512];
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(msg, sizeof(msg), fmt, ap);
    va_end(ap);
    printf("STATUS,fail,%s\n", msg);
    fflush(stdout);
    exit(2);
}

static inline uint64_t now_ns(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t)ts.tv_sec * 1000000000ull + (uint64_t)ts.tv_nsec;
}

static void make_name(char *out, size_t n, long idx)
{
    if (idx >= WARM_BASE)
        snprintf(out, n, "w%06ld", idx - WARM_BASE);
    else
        snprintf(out, n, "f%06ld", idx);
}

/* Unique, deterministic content: 4-byte index header + xorshift32 bytes
 * (which include NUL bytes). */
static void fill_pattern(unsigned char *buf, long idx, long size)
{
    uint32_t x = (uint32_t)idx * 2654435761u + 12345u;
    if (x == 0)
        x = 1;
    for (long j = 0; j < size; j++) {
        x ^= x << 13;
        x ^= x >> 17;
        x ^= x << 5;
        buf[j] = (unsigned char)(x & 0xffu);
    }
    for (long j = 0; j < 4 && j < size; j++)
        buf[j] = (unsigned char)(((uint32_t)idx >> (8 * j)) & 0xffu);
}

static void sleep_seconds(double s)
{
    if (s <= 0)
        return;
    struct timespec req, rem;
    req.tv_sec = (time_t)s;
    req.tv_nsec = (long)((s - (double)req.tv_sec) * 1e9);
    while (nanosleep(&req, &rem) != 0 && errno == EINTR)
        req = rem;
}

/* Trace mode only (--markers): look up a name that does not exist so the
 * phase boundary appears in a "grayfs -d" request log.  Never used in
 * measured runs; always called outside the timed region. */
static void marker(int dfd, const char *phase, const char *edge)
{
    char name[64];
    if (!cfg.markers)
        return;
    snprintf(name, sizeof(name), "__mark_%s_%s", phase, edge);
    (void)faccessat(dfd, name, F_OK, 0);
}

/* Optional (--cpuidle 2,4): per-CPU C-state entry counts and residency from
 * /sys/devices/system/cpu/cpuN/cpuidle/stateM/{usage,time}, read just before
 * and just after each timed loop (outside the clock), so the report shows
 * how often the client and daemon CPUs entered each idle state while timed
 * operations ran.  These files are world-readable; nothing is changed. */
#define MAX_IDLE_CPUS 4
#define MAX_IDLE_STATES 10
struct idle_snap {
    int ncpu, cpu[MAX_IDLE_CPUS], nstate[MAX_IDLE_CPUS];
    char name[MAX_IDLE_CPUS][MAX_IDLE_STATES][16];
    unsigned long long usage[MAX_IDLE_CPUS][MAX_IDLE_STATES], time_us[MAX_IDLE_CPUS][MAX_IDLE_STATES];
};

static int read_sysfs(const char *path, char *buf, size_t n)
{
    int fd = open(path, O_RDONLY | O_CLOEXEC);
    if (fd < 0)
        return -1;
    ssize_t r = read(fd, buf, n - 1);
    close(fd);
    if (r <= 0)
        return -1;
    buf[r] = '\0';
    buf[strcspn(buf, "\n")] = '\0';
    return 0;
}

static void idle_snapshot(struct idle_snap *snap)
{
    char list[64], path[128], buf[64];
    memset(snap, 0, sizeof(*snap));
    if (!cfg.cpuidle)
        return;
    snprintf(list, sizeof(list), "%s", cfg.cpuidle);
    for (char *tok = strtok(list, ","); tok && snap->ncpu < MAX_IDLE_CPUS; tok = strtok(NULL, ",")) {
        int c = snap->ncpu++;
        snap->cpu[c] = atoi(tok);
        for (int st = 0; st < MAX_IDLE_STATES; st++) {
            snprintf(path, sizeof(path), "/sys/devices/system/cpu/cpu%d/cpuidle/state%d/name", snap->cpu[c], st);
            if (read_sysfs(path, snap->name[c][st], sizeof(snap->name[c][st])) != 0)
                break;
            snap->nstate[c] = st + 1;
            snprintf(path, sizeof(path), "/sys/devices/system/cpu/cpu%d/cpuidle/state%d/usage", snap->cpu[c], st);
            if (read_sysfs(path, buf, sizeof(buf)) == 0)
                snap->usage[c][st] = strtoull(buf, NULL, 10);
            snprintf(path, sizeof(path), "/sys/devices/system/cpu/cpu%d/cpuidle/state%d/time", snap->cpu[c], st);
            if (read_sysfs(path, buf, sizeof(buf)) == 0)
                snap->time_us[c][st] = strtoull(buf, NULL, 10);
        }
    }
}

static void idle_report(const char *phase, const struct idle_snap *a, const struct idle_snap *b)
{
    for (int c = 0; c < a->ncpu && c < b->ncpu; c++)
        for (int st = 0; st < a->nstate[c] && st < b->nstate[c]; st++)
            printf("IDLE,%s,%d,%s,%llu,%llu\n", phase, a->cpu[c], a->name[c][st],
                   b->usage[c][st] - a->usage[c][st], b->time_us[c][st] - a->time_us[c][st]);
    fflush(stdout);
}

/* Context switches of another process (the FUSE daemon), from
 * /proc/PID/status; read outside the timed region. */
static void peer_switches(long pid, unsigned long long *vol, unsigned long long *invol)
{
    char path[64], line[256];
    *vol = *invol = 0;
    if (pid <= 0)
        return;
    snprintf(path, sizeof(path), "/proc/%ld/status", pid);
    FILE *fp = fopen(path, "r");
    if (!fp)
        return;
    while (fgets(line, sizeof(line), fp)) {
        if (strncmp(line, "voluntary_ctxt_switches:", 24) == 0)
            *vol = strtoull(line + 24, NULL, 10);
        else if (strncmp(line, "nonvoluntary_ctxt_switches:", 27) == 0)
            *invol = strtoull(line + 27, NULL, 10);
    }
    fclose(fp);
}

/* On-CPU time and run-queue wait (ns) summed over all threads of a process,
 * from /proc/PID/task/TID/schedstat; read outside the timed region. */
static void sched_totals(long pid, uint64_t *run_ns, uint64_t *wait_ns)
{
    char path[64];
    *run_ns = *wait_ns = 0;
    if (pid <= 0)
        return;
    snprintf(path, sizeof(path), "/proc/%ld/task", pid);
    DIR *d = opendir(path);
    if (!d)
        return;
    struct dirent *de;
    while ((de = readdir(d)) != NULL) {
        if (de->d_name[0] == '.')
            continue;
        char p2[320];
        unsigned long long run = 0, wait = 0;
        snprintf(p2, sizeof(p2), "/proc/%ld/task/%s/schedstat", pid, de->d_name);
        FILE *fp = fopen(p2, "r");
        if (!fp)
            continue;
        if (fscanf(fp, "%llu %llu", &run, &wait) == 2) {
            *run_ns += run;
            *wait_ns += wait;
        }
        fclose(fp);
    }
    closedir(d);
}

/* Block-device counters (/sys/block/DEV/stat): reads, writes, sectors written. */
struct disk_snap { unsigned long long rd_ios, wr_ios, wr_sectors; int ok; };
static void disk_snapshot(struct disk_snap *d)
{
    char path[160];
    unsigned long long f[11] = { 0 };
    d->ok = 0;
    if (!cfg.diskstat)
        return;
    snprintf(path, sizeof(path), "/sys/block/%s/stat", cfg.diskstat);
    FILE *fp = fopen(path, "r");
    if (!fp)
        return;
    if (fscanf(fp, "%llu %llu %llu %llu %llu %llu %llu %llu %llu %llu %llu", &f[0], &f[1], &f[2],
               &f[3], &f[4], &f[5], &f[6], &f[7], &f[8], &f[9], &f[10]) == 11) {
        d->rd_ios = f[0];
        d->wr_ios = f[4];
        d->wr_sectors = f[6];
        d->ok = 1;
    }
    fclose(fp);
}

/* The daemon's resident memory and transparent-huge-page use (KiB). */
static void peer_memory(long pid, long *rss_kb, long *thp_kb)
{
    char path[64], line[256];
    *rss_kb = *thp_kb = -1;
    if (pid <= 0)
        return;
    snprintf(path, sizeof(path), "/proc/%ld/smaps_rollup", pid);
    FILE *fp = fopen(path, "r");
    if (!fp)
        return;
    while (fgets(line, sizeof(line), fp)) {
        if (strncmp(line, "Rss:", 4) == 0)
            *rss_kb = atol(line + 4);
        else if (strncmp(line, "AnonHugePages:", 14) == 0)
            *thp_kb = atol(line + 14);
    }
    fclose(fp);
}

static uint64_t self_cpu_ns(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_PROCESS_CPUTIME_ID, &ts);
    return (uint64_t)ts.tv_sec * 1000000000ull + (uint64_t)ts.tv_nsec;
}

/* Untimed: flush the target filesystem (syncfs) so write-back left over from
 * the prefill or an earlier phase (ext4) cannot overlap a timed phase. */
static void flush_fs(int dfd, const char *label)
{
    check(label, syncfs(dfd) == 0, "syncfs errno=%d", errno);
}

/* Untimed guard: the directory must be on the filesystem we think we are
 * measuring (e.g. a failed GrayFS mount must not silently test NFS). */
static void check_fs_type(int dfd, const char *label)
{
    static const struct { const char *name; long magic; } known[] = {
        { "fuse", 0x65735546L },   /* FUSE_SUPER_MAGIC (not in linux/magic.h) */
        { "tmpfs", 0x01021994L },  /* TMPFS_MAGIC */
        { "ext4", 0xEF53L },       /* EXT2/3/4_SUPER_MAGIC */
    };
    struct statfs sf;
    if (fstatfs(dfd, &sf) != 0)
        die("fstatfs: %s", strerror(errno));
    long want = -1;
    for (size_t i = 0; i < sizeof(known) / sizeof(known[0]); i++)
        if (cfg.expect_fs && strcmp(cfg.expect_fs, known[i].name) == 0)
            want = known[i].magic;
    if (cfg.expect_fs && want < 0)
        die("unknown --expect-fs '%s' (use fuse, tmpfs or ext4)", cfg.expect_fs);
    int ok = want < 0 || (long)sf.f_type == want;
    check(label, ok, "f_type=0x%lx expected=%s", (long)sf.f_type,
          cfg.expect_fs ? cfg.expect_fs : "(not checked)");
    if (!ok)
        die("%s: directory is not on the expected filesystem", label);
}

/* ---------- untimed helpers (setup, warm-up, verification) ---------- */

static int create_one(int dfd, long idx, long size)
{
    char name[32];
    unsigned char buf[MAX_SIZE];
    make_name(name, sizeof(name), idx);
    fill_pattern(buf, idx, size);
    int fd = openat(dfd, name, O_CREAT | O_EXCL | O_WRONLY | O_CLOEXEC, 0644);
    if (fd < 0)
        return -errno;
    ssize_t w = write(fd, buf, (size_t)size);
    int saved = errno;
    if (close(fd) != 0)
        return -errno;
    if (w != size)
        return w < 0 ? -saved : -EIO;
    return 0;
}

/* Returns 0 if the file exists with exactly the expected contents. */
static int verify_one(int dfd, long idx, long size, char *why, size_t whylen)
{
    char name[32];
    unsigned char expect[MAX_SIZE], got[READ_SLOT];
    make_name(name, sizeof(name), idx);
    fill_pattern(expect, idx, size);
    int fd = openat(dfd, name, O_RDONLY | O_CLOEXEC);
    if (fd < 0) {
        snprintf(why, whylen, "open %s: %s", name, strerror(errno));
        return -1;
    }
    long total = 0;
    for (;;) {   /* read until EOF so trailing garbage would be detected */
        ssize_t r = read(fd, got + total, (size_t)(READ_SLOT - total));
        if (r < 0) {
            snprintf(why, whylen, "read %s: %s", name, strerror(errno));
            close(fd);
            return -1;
        }
        if (r == 0)
            break;
        total += r;
        if (total >= READ_SLOT)
            break;
    }
    close(fd);
    if (total != size) {
        snprintf(why, whylen, "%s has %ld bytes, expected %ld", name, total, size);
        return -1;
    }
    if (memcmp(got, expect, (size_t)size) != 0) {
        snprintf(why, whylen, "%s content mismatch", name);
        return -1;
    }
    return 0;
}

/* The directory must contain exactly { idx : where[idx] == want }. */
static void verify_listing(int dfd, const unsigned char *where, long nidx,
                           unsigned char want, const char *label)
{
    long expected = 0;
    for (long i = 0; i < nidx; i++)
        expected += (where[i] == want);
    unsigned char *seen = calloc((size_t)(nidx > 0 ? nidx : 1), 1);
    if (!seen)
        die("out of memory");
    int fd2 = openat(dfd, ".", O_RDONLY | O_DIRECTORY | O_CLOEXEC);
    if (fd2 < 0)
        die("open dir for listing: %s", strerror(errno));
    DIR *d = fdopendir(fd2);
    if (!d)
        die("fdopendir: %s", strerror(errno));
    long found = 0, unexpected = 0, dups = 0;
    char first_bad[300] = "";
    struct dirent *e;
    errno = 0;
    while ((e = readdir(d)) != NULL) {
        if (strcmp(e->d_name, ".") == 0 || strcmp(e->d_name, "..") == 0)
            continue;
        char *end = NULL;
        long idx = -1;
        if (e->d_name[0] == 'f' && strlen(e->d_name) == 7) {
            idx = strtol(e->d_name + 1, &end, 10);
            if (!end || *end != '\0')
                idx = -1;
        }
        if (idx < 0 || idx >= nidx || where[idx] != want) {
            if (unexpected++ == 0)
                snprintf(first_bad, sizeof(first_bad), "%s", e->d_name);
            continue;
        }
        if (seen[idx]++)
            dups++;
        else
            found++;
    }
    int rd_err = errno;
    closedir(d);
    free(seen);
    check(label, rd_err == 0 && found == expected && unexpected == 0 && dups == 0,
          "expected=%ld found=%ld unexpected=%ld(first:%s) duplicates=%ld readdir_errno=%d",
          expected, found, unexpected, first_bad, dups, rd_err);
}

static void verify_contents(int dfd, const unsigned char *where, long lo, long hi,
                            unsigned char want, long size, const char *label)
{
    long checked = 0, bad = 0;
    char why[300] = "", first[300] = "";
    for (long i = lo; i < hi; i++) {
        if (where[i] != want)
            continue;
        checked++;
        if (verify_one(dfd, i, size, why, sizeof(why)) != 0 && bad++ == 0)
            snprintf(first, sizeof(first), "%s", why);
    }
    check(label, bad == 0, "files_checked=%ld bad=%ld first_problem=%s", checked, bad, first);
}

static void verify_sizes(int dfd, long lo, long hi, long size, const char *label)
{
    long bad = 0;
    char first[300] = "";
    for (long i = lo; i < hi; i++) {
        char name[32];
        struct stat st;
        make_name(name, sizeof(name), i);
        if (fstatat(dfd, name, &st, AT_SYMLINK_NOFOLLOW) != 0) {
            if (bad++ == 0)
                snprintf(first, sizeof(first), "stat %s: %s", name, strerror(errno));
        } else if (!S_ISREG(st.st_mode) || st.st_size != size) {
            if (bad++ == 0)
                snprintf(first, sizeof(first), "%s mode=%o size=%lld", name,
                         (unsigned)st.st_mode, (long long)st.st_size);
        }
    }
    check(label, bad == 0, "files_checked=%ld bad=%ld first_problem=%s", hi - lo, bad, first);
}

static void verify_absent(int dfd, long lo, long hi, const char *label)
{
    long bad = 0;
    char first[300] = "";
    for (long i = lo; i < hi; i++) {
        char name[32];
        struct stat st;
        make_name(name, sizeof(name), i);
        if (fstatat(dfd, name, &st, AT_SYMLINK_NOFOLLOW) == 0 || errno != ENOENT) {
            if (bad++ == 0)
                snprintf(first, sizeof(first), "%s still present or errno=%d", name, errno);
        }
    }
    check(label, bad == 0, "names_checked=%ld bad=%ld first_problem=%s", hi - lo, bad, first);
}

/* Create, read back, and unlink warm-up files; the directory ends unchanged. */
static void warm_cycles(int dfd, long count, long size, const char *label)
{
    long bad = 0;
    char why[300] = "", first[300] = "";
    for (long w = 0; w < count; w++) {
        long idx = WARM_BASE + w;
        char name[32];
        make_name(name, sizeof(name), idx);
        int rc = create_one(dfd, idx, size);
        if (rc != 0) {
            if (bad++ == 0)
                snprintf(first, sizeof(first), "create %s: %s", name, strerror(-rc));
            continue;
        }
        if (verify_one(dfd, idx, size, why, sizeof(why)) != 0 && bad++ == 0)
            snprintf(first, sizeof(first), "%s", why);
        if (unlinkat(dfd, name, 0) != 0 && bad++ == 0)
            snprintf(first, sizeof(first), "unlink %s: %s", name, strerror(errno));
    }
    check(label, bad == 0, "cycles=%ld bad=%ld first_problem=%s", count, bad, first);
}

/* ---------- statistics ---------- */

static int cmp_u64(const void *a, const void *b)
{
    uint64_t x = *(const uint64_t *)a, y = *(const uint64_t *)b;
    return (x > y) - (x < y);
}

/* Nearest-rank percentile of a sorted array. */
static double pct(const uint64_t *sorted, long n, double p)
{
    long rank = (long)((p / 100.0) * (double)n + 0.999999999);
    if (rank < 1)
        rank = 1;
    if (rank > n)
        rank = n;
    return (double)sorted[rank - 1];
}

static void report(enum phase_kind ph, const uint64_t *t, long k, long lo, long hi,
                   long entries_before, long entries_after)
{
    uint64_t *d = malloc((size_t)k * sizeof(*d));
    if (!d)
        die("out of memory");
    double sum = 0, sumsq = 0;
    for (long i = 0; i < k; i++) {
        d[i] = t[i + 1] - t[i];
        sum += (double)d[i];
    }
    double mean = sum / (double)k;
    for (long i = 0; i < k; i++)
        sumsq += ((double)d[i] - mean) * ((double)d[i] - mean);
    double sd = k > 1 ? sqrt(sumsq / (double)(k - 1)) : 0.0;
    for (int b = 0; b < NBINS; b++) {
        long s = b * k / NBINS, e = (b + 1) * k / NBINS;
        double bs = 0;
        for (long i = s; i < e; i++)
            bs += (double)d[i];
        if (e > s)
            printf("BIN,%s,%d,%ld,%ld,%.4f\n", phase_name[ph], b, s, e, bs / (double)(e - s) / 1000.0);
    }
    qsort(d, (size_t)k, sizeof(*d), cmp_u64);
    printf("RESULT,%s,%ld,%" PRIu64 ",%.4f,%.4f,%.4f,%.4f,%.4f,%.4f,%.4f,%ld,%ld,%ld,%ld,%.4f\n",
           phase_name[ph], k, t[k] - t[0], mean / 1000.0, sd / 1000.0,
           (double)d[0] / 1000.0, pct(d, k, 50) / 1000.0, pct(d, k, 90) / 1000.0,
           pct(d, k, 99) / 1000.0, (double)d[k - 1] / 1000.0, lo, hi,
           entries_before, entries_after, (double)(t[1] - t[0]) / 1000.0);
    fflush(stdout);
    free(d);
}

/* ---------- options ---------- */

static void usage(const char *argv0)
{
    fprintf(stderr,
            "usage: %s --dir DIR [--prefill N] [--prefill-dir DIR2] [--ops K] [--size S]\n"
            "          [--phases create,read,unlink] [--target-start A] [--warmup W]\n"
            "          [--mini-warmup M] [--pause SECONDS] [--markers] [--cpuidle CPU,CPU]\n"
            "          [--watch-pid PID] [--expect-fs fuse|tmpfs|ext4] [--diskstat DEV]\n", argv0);
    exit(2);
}

static void parse_phases(const char *s)
{
    char buf[128];
    snprintf(buf, sizeof(buf), "%s", s);
    cfg.nphases = 0;
    for (char *tok = strtok(buf, ","); tok; tok = strtok(NULL, ",")) {
        if (cfg.nphases == MAX_PHASES)
            die("too many phases");
        if (strcmp(tok, "create") == 0)
            cfg.phases[cfg.nphases++] = PH_CREATE;
        else if (strcmp(tok, "read") == 0)
            cfg.phases[cfg.nphases++] = PH_READ;
        else if (strcmp(tok, "unlink") == 0)
            cfg.phases[cfg.nphases++] = PH_UNLINK;
        else
            die("unknown phase '%s'", tok);
    }
    if (cfg.nphases == 0)
        die("no phases given");
}

int main(int argc, char **argv)
{
    static struct option longopts[] = {
        { "dir", required_argument, NULL, 'd' },
        { "prefill", required_argument, NULL, 'n' },
        { "prefill-dir", required_argument, NULL, 'D' },
        { "ops", required_argument, NULL, 'k' },
        { "size", required_argument, NULL, 's' },
        { "phases", required_argument, NULL, 'p' },
        { "target-start", required_argument, NULL, 'a' },
        { "warmup", required_argument, NULL, 'w' },
        { "mini-warmup", required_argument, NULL, 'm' },
        { "pause", required_argument, NULL, 'P' },
        { "markers", no_argument, NULL, 'M' },
        { "cpuidle", required_argument, NULL, 'I' },
        { "watch-pid", required_argument, NULL, 'W' },
        { "expect-fs", required_argument, NULL, 'E' },
        { "diskstat", required_argument, NULL, 'B' },
        { NULL, 0, NULL, 0 }
    };
    const char *phases_arg = "create,read,unlink";
    int c;
    while ((c = getopt_long(argc, argv, "", longopts, NULL)) != -1) {
        switch (c) {
        case 'd': cfg.dir = optarg; break;
        case 'n': cfg.prefill = atol(optarg); break;
        case 'D': cfg.prefill_dir = optarg; break;
        case 'k': cfg.ops = atol(optarg); break;
        case 's': cfg.size = atol(optarg); break;
        case 'p': phases_arg = optarg; break;
        case 'a': cfg.target_start = atol(optarg); break;
        case 'w': cfg.warmup = atol(optarg); break;
        case 'm': cfg.mini_warmup = atol(optarg); break;
        case 'P': cfg.pause = atof(optarg); break;
        case 'M': cfg.markers = 1; break;
        case 'I': cfg.cpuidle = optarg; break;
        case 'W': cfg.watch_pid = atol(optarg); break;
        case 'E': cfg.expect_fs = optarg; break;
        case 'B': cfg.diskstat = optarg; break;
        default: usage(argv[0]);
        }
    }
    if (!cfg.dir || optind != argc)
        usage(argv[0]);
    parse_phases(phases_arg);
    if (cfg.prefill < 0 || cfg.prefill >= WARM_BASE / 2 || cfg.ops < 1 ||
        cfg.prefill + cfg.ops >= WARM_BASE / 2 || cfg.warmup < 0 || cfg.mini_warmup < 0)
        die("bad --prefill/--ops/--warmup values");
    if (cfg.size < 1 || cfg.size > MAX_SIZE)
        die("--size must be 1..%d", MAX_SIZE);

    int has_create = 0;
    for (int i = 0; i < cfg.nphases; i++)
        has_create |= (cfg.phases[i] == PH_CREATE);
    long N = cfg.prefill, K = cfg.ops, S = cfg.size;
    int separate = cfg.prefill_dir && strcmp(cfg.prefill_dir, cfg.dir) != 0;
    long lo = cfg.target_start >= 0 ? cfg.target_start : (has_create ? N : -1);
    if (lo < 0)
        die("--target-start is required when there is no create phase");
    long hi = lo + K;
    if (has_create && lo != N)
        die("with a create phase, read/unlink target the newly created files (target-start must be N)");
    if (!has_create && (separate || hi > N))
        die("without a create phase, the target range must lie inside the prefilled files of --dir");
    long nidx = N + (has_create ? K : 0);

    printf("CONFIG,dir,%s\nCONFIG,prefill_dir,%s\nCONFIG,prefill,%ld\nCONFIG,ops,%ld\n"
           "CONFIG,size,%ld\nCONFIG,phases,%s\nCONFIG,target_start,%ld\nCONFIG,warmup,%ld\n"
           "CONFIG,mini_warmup,%ld\nCONFIG,pause_s,%.3f\nCONFIG,markers,%d\n"
           "CONFIG,clock,CLOCK_MONOTONIC\n",
           cfg.dir, separate ? cfg.prefill_dir : cfg.dir, N, K, S, phases_arg, lo,
           cfg.warmup, cfg.mini_warmup, cfg.pause, cfg.markers);

    int dfd = open(cfg.dir, O_RDONLY | O_DIRECTORY | O_CLOEXEC);
    if (dfd < 0)
        die("open %s: %s", cfg.dir, strerror(errno));
    int pfd = dfd;
    if (separate) {
        pfd = open(cfg.prefill_dir, O_RDONLY | O_DIRECTORY | O_CLOEXEC);
        if (pfd < 0)
            die("open %s: %s", cfg.prefill_dir, strerror(errno));
    }
    check_fs_type(dfd, "fs_type");
    if (separate)
        check_fs_type(pfd, "prefill_dir_fs_type");

    unsigned char *where = calloc((size_t)(nidx > 0 ? nidx : 1), 1);
    if (!where)
        die("out of memory");
    const unsigned char pre_tag = separate ? IN_PREFILL : IN_DIR;

    /* 1. Initial state and prefill (untimed). */
    verify_listing(dfd, where, nidx, IN_DIR, "initially_empty");
    if (separate)
        verify_listing(pfd, where, nidx, IN_PREFILL, "prefill_dir_initially_empty");
    if (failed)
        die("target directory not empty");
    for (long i = 0; i < N; i++) {
        int rc = create_one(pfd, i, S);
        if (rc != 0)
            die("prefill create f%06ld: %s", i, strerror(-rc));
        where[i] = pre_tag;
    }
    verify_listing(pfd, where, nidx, pre_tag, "after_prefill_listing");
    verify_sizes(pfd, 0, N, S, "after_prefill_sizes");

    /* 2. Warm-up (untimed). */
    warm_cycles(dfd, cfg.warmup, S, "warmup");
    verify_listing(dfd, where, nidx, IN_DIR, "after_warmup_listing");
    if (failed)
        die("setup failed");

    /* Pre-allocate and pre-touch everything the timed loops use. */
    uint64_t *t = calloc((size_t)K + 1, sizeof(*t));
    char (*names)[16] = calloc((size_t)K, sizeof(*names));
    unsigned char *wbuf = calloc((size_t)K, (size_t)S);
    unsigned char *rbuf = calloc((size_t)K, READ_SLOT);
    if (!t || !names || !wbuf || !rbuf)
        die("out of memory");
    for (long i = 0; i < K; i++) {
        make_name(names[i], sizeof(names[i]), lo + i);
        fill_pattern(wbuf + i * S, lo + i, S);
    }
    memset(rbuf, 0xA5, (size_t)K * READ_SLOT);
    memset(t, 0, ((size_t)K + 1) * sizeof(*t));

    long entries = 0;   /* entries currently in the timed directory */
    for (long i = 0; i < nidx; i++)
        entries += (where[i] == IN_DIR);

    for (int p = 0; p < cfg.nphases; p++) {
        enum phase_kind ph = cfg.phases[p];
        flush_fs(dfd, "syncfs_before_pause");
        if (separate)
            flush_fs(pfd, "syncfs_prefill_dir_before_pause");
        sleep_seconds(cfg.pause);
        warm_cycles(dfd, cfg.mini_warmup, S, "mini_warmup");
        long before = entries;
        long done = 0;
        int err = 0;
        struct idle_snap idle_a, idle_b;
        struct rusage ru_a, ru_b;
        unsigned long long pv_a, pi_a, pv_b, pi_b;
        uint64_t drun_a, dwait_a, drun_b, dwait_b, srun_a, swait_a, srun_b, swait_b, cpu_a, cpu_b;
        struct disk_snap dk_a, dk_b;
        long mem_rss, mem_thp;
        peer_memory(cfg.watch_pid, &mem_rss, &mem_thp);
        marker(dfd, phase_name[ph], "begin");
        disk_snapshot(&dk_a);
        idle_snapshot(&idle_a);
        peer_switches(cfg.watch_pid, &pv_a, &pi_a);
        sched_totals(cfg.watch_pid, &drun_a, &dwait_a);
        sched_totals((long)getpid(), &srun_a, &swait_a);
        getrusage(RUSAGE_SELF, &ru_a);
        cpu_a = self_cpu_ns();

        /* ---------------- TIMED REGION ---------------- */
        if (ph == PH_CREATE) {
            t[0] = now_ns();
            for (long i = 0; i < K; i++) {
                int fd = openat(dfd, names[i], O_CREAT | O_EXCL | O_WRONLY | O_CLOEXEC, 0644);
                if (fd < 0) { err = errno; break; }
                ssize_t w = write(fd, wbuf + i * S, (size_t)S);
                if (w != S) { err = w < 0 ? errno : EIO; close(fd); break; }
                if (close(fd) != 0) { err = errno; break; }
                t[i + 1] = now_ns();
                done++;
            }
        } else if (ph == PH_READ) {
            t[0] = now_ns();
            for (long i = 0; i < K; i++) {
                int fd = openat(dfd, names[i], O_RDONLY | O_CLOEXEC);
                if (fd < 0) { err = errno; break; }
                ssize_t r = read(fd, rbuf + i * READ_SLOT, READ_SLOT);
                if (r != S) { err = r < 0 ? errno : EIO; close(fd); break; }
                if (close(fd) != 0) { err = errno; break; }
                t[i + 1] = now_ns();
                done++;
            }
        } else {
            t[0] = now_ns();
            for (long i = 0; i < K; i++) {
                if (unlinkat(dfd, names[i], 0) != 0) { err = errno; break; }
                t[i + 1] = now_ns();
                done++;
            }
        }
        /* ------------- END OF TIMED REGION ------------- */
        cpu_b = self_cpu_ns();
        getrusage(RUSAGE_SELF, &ru_b);
        sched_totals((long)getpid(), &srun_b, &swait_b);
        sched_totals(cfg.watch_pid, &drun_b, &dwait_b);
        peer_switches(cfg.watch_pid, &pv_b, &pi_b);
        idle_snapshot(&idle_b);
        disk_snapshot(&dk_b);
        marker(dfd, phase_name[ph], "end");

        if (err != 0 || done != K)
            die("%s failed at operation %ld (%s): %s", phase_name[ph], done,
                names[done < K ? done : K - 1], strerror(err ? err : EIO));

        /* Update the expected state, then verify it (untimed). */
        char label[64];
        if (ph == PH_CREATE) {
            for (long i = lo; i < hi; i++)
                where[i] = IN_DIR;
            entries += K;
        } else if (ph == PH_UNLINK) {
            for (long i = lo; i < hi; i++)
                where[i] = ABSENT;
            entries -= K;
        }
        report(ph, t, K, lo, hi, before, entries);
        idle_report(phase_name[ph], &idle_a, &idle_b);
        printf("RUSAGE,%s,%ld,%ld,%ld,%ld\n", phase_name[ph], ru_b.ru_nvcsw - ru_a.ru_nvcsw,
               ru_b.ru_nivcsw - ru_a.ru_nivcsw, ru_b.ru_minflt - ru_a.ru_minflt,
               ru_b.ru_majflt - ru_a.ru_majflt);
        if (cfg.watch_pid > 0)
            printf("PEER,%s,%ld,%llu,%llu\n", phase_name[ph], cfg.watch_pid, pv_b - pv_a, pi_b - pi_a);
        if (dk_a.ok && dk_b.ok)
            printf("DISK,%s,%s,%llu,%llu,%llu\n", phase_name[ph], cfg.diskstat, dk_b.rd_ios - dk_a.rd_ios,
                   dk_b.wr_ios - dk_a.wr_ios, dk_b.wr_sectors - dk_a.wr_sectors);
        if (cfg.watch_pid > 0)
            printf("MEM,%s,%ld,%ld\n", phase_name[ph], mem_rss, mem_thp);
        printf("SCHED,%s,%" PRIu64 ",%" PRIu64 ",%" PRIu64 ",%" PRIu64 "\n", phase_name[ph],
               cpu_b - cpu_a, swait_b - swait_a,
               cfg.watch_pid > 0 ? drun_b - drun_a : 0, cfg.watch_pid > 0 ? dwait_b - dwait_a : 0);

        snprintf(label, sizeof(label), "after_%s_listing", phase_name[ph]);
        verify_listing(dfd, where, nidx, IN_DIR, label);
        if (ph == PH_CREATE) {
            verify_sizes(dfd, lo, hi, S, "after_create_sizes");
        } else if (ph == PH_READ) {
            long bad = 0;
            unsigned char expect[MAX_SIZE];
            for (long i = 0; i < K; i++) {
                fill_pattern(expect, lo + i, S);
                bad += memcmp(rbuf + i * READ_SLOT, expect, (size_t)S) != 0;
            }
            check("read_data_matches", bad == 0, "files_checked=%ld bad=%ld", K, bad);
        } else {
            verify_absent(dfd, lo, hi, "after_unlink_absent");
        }
        if (failed)
            die("verification failed after %s", phase_name[ph]);
    }

    /* 4. Final state: every remaining file has exactly the expected bytes. */
    verify_listing(dfd, where, nidx, IN_DIR, "final_listing");
    verify_contents(dfd, where, 0, nidx, IN_DIR, S, "final_contents");
    if (separate) {
        verify_listing(pfd, where, nidx, IN_PREFILL, "final_prefill_listing");
        verify_contents(pfd, where, 0, nidx, IN_PREFILL, S, "final_prefill_contents");
    }
    if (failed)
        die("final verification failed");
    printf("STATUS,ok,all operations and checks succeeded\n");
    return 0;
}
