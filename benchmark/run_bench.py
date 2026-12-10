#!/usr/bin/env python3
"""run_bench.py -- run the GrayFS-vs-Linux small-file benchmark (Python 3.6+ stdlib).

One *run* is one trial of one configuration: a single invocation of ./fsbench
against a freshly prepared, empty directory.

  grayfs : fresh GrayFS daemon + mount at --mountpoint; timed dir <mnt>/bench
  tmpfs  : fresh mkdtemp directory under --tmpfs-base (/dev/shm); dir <tmp>/bench
  ext4   : fresh mkdtemp directory under --ext4-base  (/tmp);     dir <tmp>/bench

Each round runs every configuration once, in a seeded random order that is
recorded in the CSV.  Before every run the ext4 filesystem is synced with
syncfs ("sync -f"), so write-back left over from an earlier ext4 run cannot
overlap a later run.  Nothing here drops or clears system caches.

Outputs (appended, one row per timed phase / bin / check):
  <prefix>_results.csv      phase totals and per-operation latency statistics
  <prefix>_bins.csv         mean latency of each tenth of every timed phase
  <prefix>_checks.csv       every correctness check the driver performed
  <prefix>_cpuidle.csv      C-state entries/residency of the driver and daemon CPUs
                            during each timed phase (read-only sysfs counters)
  <prefix>_environment.json machine, mount, build, and invocation details

See benchmark/README.md for the experiment invocations.
"""
import argparse
import csv
import datetime
import getpass
import hashlib
import json
import os
import platform
import random
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)

RESULT_FIELDS = [
    "experiment", "session", "seq", "round", "order_in_round", "config_id",
    "fs", "layout", "target", "prefill_n", "ops_k", "file_size_b", "phases",
    "phase", "target_start", "target_end", "entries_before", "entries_after",
    "elapsed_ns", "mean_us", "sd_us", "min_us", "p50_us", "p90_us", "p99_us",
    "max_us", "first_us", "client_vcsw", "client_ivcsw", "client_minflt", "daemon_vcsw", "daemon_ivcsw",
    "client_cpu_ns", "client_runq_wait_ns", "daemon_cpu_ns", "daemon_runq_wait_ns",
    "disk_reads", "disk_writes", "disk_sectors_written", "daemon_rss_kb_phase_start",
    "daemon_anonhuge_kb_phase_start",
    "daemon_rss_kb", "daemon_anonhuge_kb", "status", "error", "checks_ok", "checks_failed",
    "loadavg1_before", "loadavg1_after", "run_wall_s", "start_utc",
    "grayfs_opts", "driver_cpu", "daemon_cpu", "warmup", "mini_warmup",
    "pause_s", "mount_options", "driver_cmd",
]
BIN_FIELDS = [
    "experiment", "session", "seq", "round", "config_id", "fs", "layout",
    "target", "prefill_n", "phase", "bin", "op_start", "op_end", "mean_us",
]
IDLE_FIELDS = [
    "experiment", "session", "seq", "round", "config_id", "fs", "prefill_n", "phase",
    "cpu", "role", "state", "entries", "residency_us",
]
CHECK_FIELDS = [
    "experiment", "session", "seq", "round", "config_id", "fs", "check", "ok",
    "detail",
]


def sh(cmd):
    """Run a command for the environment record; never raises."""
    try:
        out = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             universal_newlines=True, timeout=30)
        return out.stdout.strip()
    except Exception as exc:  # pragma: no cover - informational only
        return "unavailable: %s" % exc


def read_file(path):
    try:
        with open(path) as fh:
            return fh.read().strip()
    except OSError as exc:
        return "unavailable: %s" % exc


def sha256(path):
    try:
        with open(path, "rb") as fh:
            return hashlib.sha256(fh.read()).hexdigest()
    except OSError:
        return "missing"


def utc_now():
    return datetime.datetime.utcnow().replace(microsecond=0).isoformat() + "Z"


def unescape_mount(path):
    """Undo /proc/self/mountinfo octal escapes (e.g. \\040 for a space)."""
    out, i = [], 0
    while i < len(path):
        code = path[i + 1:i + 4]
        if path[i] == "\\" and len(code) == 3 and code.isdigit():
            out.append(chr(int(code, 8)))
            i += 4
        else:
            out.append(path[i])
            i += 1
    return "".join(out)


def mount_entry(mountpoint):
    """Return (fstype, source, options) if mountpoint is a mount point, else None."""
    target = os.path.realpath(mountpoint)
    with open("/proc/self/mountinfo") as fh:
        for line in fh:
            left, _, right = line.partition(" - ")
            fields = left.split()
            if unescape_mount(fields[4]) == target:
                rf = right.split()
                return rf[0], rf[1], fields[5] + ";" + (rf[2] if len(rf) > 2 else "")
    return None


def findmnt_options(path):
    return sh(["findmnt", "-n", "-o", "FSTYPE,OPTIONS", "-T", path])


def block_device(path):
    """Kernel name (e.g. dm-1) of the block device holding path, or None."""
    src = sh(["findmnt", "-n", "-o", "SOURCE", "-T", path]).strip()
    if not src.startswith("/dev/"):
        return None
    name = os.path.basename(os.path.realpath(src))
    return name if os.path.exists("/sys/block/%s/stat" % name) else None


def smt_siblings(cpu):
    text = read_file("/sys/devices/system/cpu/cpu%d/topology/thread_siblings_list" % cpu).strip()
    out = []
    for part in text.split(","):
        if "-" in part:
            a, b = part.split("-")
            out.extend(range(int(a), int(b) + 1))
        elif part:
            out.append(int(part))
    return out or [cpu]


def pin(cpu):
    return ["taskset", "-c", str(cpu)] if cpu is not None and cpu >= 0 else []


def syncfs(path):
    """syncfs(2) on the filesystem containing path (coreutils sync -f)."""
    subprocess.run(["sync", "-f", path], check=True)


class GrayFS:
    """A fresh GrayFS daemon and mount for exactly one run."""

    def __init__(self, args, log_path, extra_opts=()):
        self.args = args
        self.mnt = args.mountpoint
        self.log_path = log_path
        self.extra_opts = list(extra_opts)
        self.proc = None

    def __enter__(self):
        if mount_entry(self.mnt) is not None:
            raise RuntimeError("%s is already a mount point; unmount it first" % self.mnt)
        if os.listdir(self.mnt):
            raise RuntimeError("mount point %s is not empty" % self.mnt)
        cmd = (pin(self.args.daemon_cpu) + [self.args.grayfs] + self.args.grayfs_opts.split()
               + self.extra_opts + ["-f", self.mnt])
        self.log = open(self.log_path, "a")
        self.log.write("\n### %s %s\n" % (utc_now(), " ".join(cmd)))
        self.log.flush()
        self.proc = subprocess.Popen(cmd, stdout=self.log, stderr=subprocess.STDOUT,
                                     cwd=REPO)
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            if self.proc.poll() is not None:
                raise RuntimeError("grayfs exited during mount (status %s); see %s"
                                   % (self.proc.returncode, self.log_path))
            entry = mount_entry(self.mnt)
            if entry is not None and entry[0].startswith("fuse"):
                self.options = "%s %s %s" % entry
                return self
            time.sleep(0.05)
        raise RuntimeError("grayfs did not mount within 15 s")

    def __exit__(self, *exc):
        if self.proc is None:
            return False
        rc = subprocess.run(["fusermount3", "-u", self.mnt]).returncode
        try:
            self.proc.wait(timeout=30)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()
        if rc != 0 or mount_entry(self.mnt) is not None:
            subprocess.run(["fusermount3", "-uz", self.mnt])
            raise RuntimeError("unmount of %s failed" % self.mnt)
        self.log.write("### daemon exit status %s\n" % self.proc.returncode)
        self.log.close()
        return False


def parse_driver(stdout):
    res = {"config": {}, "results": [], "bins": [], "checks": [], "idle": [], "rusage": {},
           "peer": {}, "sched": {}, "disk": {}, "mem": {}, "status": None, "message": ""}
    for line in stdout.splitlines():
        parts = line.split(",")
        kind = parts[0]
        if kind == "CONFIG":
            res["config"][parts[1]] = ",".join(parts[2:])
        elif kind == "RESULT":
            keys = ["phase", "ops", "elapsed_ns", "mean_us", "sd_us", "min_us", "p50_us",
                    "p90_us", "p99_us", "max_us", "target_start", "target_end",
                    "entries_before", "entries_after", "first_us"]
            res["results"].append(dict(zip(keys, parts[1:])))
        elif kind == "BIN":
            res["bins"].append(dict(zip(["phase", "bin", "op_start", "op_end", "mean_us"], parts[1:])))
        elif kind == "CHECK":
            res["checks"].append({"check": parts[1], "ok": parts[2], "detail": ",".join(parts[3:])})
        elif kind == "RUSAGE":
            res["rusage"][parts[1]] = parts[2:6]
        elif kind == "PEER":
            res["peer"][parts[1]] = parts[3:5]
        elif kind == "SCHED":
            res["sched"][parts[1]] = parts[2:6]
        elif kind == "DISK":
            res["disk"][parts[1]] = parts[3:6]
        elif kind == "MEM":
            res["mem"][parts[1]] = parts[2:4]
        elif kind == "IDLE":
            res["idle"].append(dict(zip(["phase", "cpu", "state", "entries", "residency_us"], parts[1:])))
        elif kind == "STATUS":
            res["status"] = parts[1]
            res["message"] = ",".join(parts[2:])
    return res


def target_start(target, n, k):
    if target in (None, "", "new"):
        return None
    if target == "head":
        return 0
    if target == "middle":
        return (n - k) // 2
    if target == "tail":
        return n - k
    raise ValueError("unknown target %r" % target)


def environment(args, session):
    def cpu_list(name):
        return {c: read_file("/sys/devices/system/cpu/cpu%d/cpufreq/%s" % (c, name))
                for c in range(os.cpu_count() or 1)}
    return {
        "session": session,
        "experiment": args.experiment,
        "argv": sys.argv,
        "start_utc": utc_now(),
        "hostname": platform.node(),
        "uname": " ".join(platform.uname()),
        "os_release": read_file("/etc/os-release"),
        "lscpu": sh(["lscpu"]),
        "scaling_governor": cpu_list("scaling_governor"),
        "cpuinfo_max_freq_khz": cpu_list("cpuinfo_max_freq"),
        "intel_pstate_no_turbo": read_file("/sys/devices/system/cpu/intel_pstate/no_turbo"),
        "transparent_hugepage": read_file("/sys/kernel/mm/transparent_hugepage/enabled"),
        "randomize_va_space": read_file("/proc/sys/kernel/randomize_va_space"),
        "meminfo_head": "\n".join(read_file("/proc/meminfo").splitlines()[:5]),
        "loadavg": read_file("/proc/loadavg"),
        "logged_in_users": len([l for l in sh(["who"]).splitlines() if l.strip()]),
        "top_processes": sh(["ps", "-eo", "pid,psr,pcpu,comm", "--sort=-pcpu"]).splitlines()[:15],
        "defender": {f: sh(["timeout", "20", "mdatp", "health", "--field", f]).strip()
                     for f in ("real_time_protection_enabled", "passive_mode_enabled",
                               "behavior_monitoring", "supplementary_events_subsystem",
                               "definitions_updated")},
        "loginuid": read_file("/proc/self/loginuid"),
        "mounts": {
            "tmpfs_base": findmnt_options(args.tmpfs_base),
            "ext4_base": findmnt_options(args.ext4_base),
            "mountpoint_parent": findmnt_options(os.path.dirname(args.mountpoint)),
        },
        "fuse3_version": sh(["pkg-config", "--modversion", "fuse3"]),
        "fuse3_rpm": sh(["rpm", "-q", "fuse3", "fuse3-libs"]),
        "fusermount3": sh(["fusermount3", "--version"]),
        "gcc": sh(["gcc", "--version"]).splitlines()[0],
        "python": sys.version,
        "git_head": sh(["git", "-C", REPO, "rev-parse", "HEAD"]),
        "git_status_src_benchmark": sh(["git", "-C", REPO, "status", "--porcelain", "--", "src", "benchmark"]),
        "grayfs_binary": args.grayfs,
        "grayfs_sha256": sha256(args.grayfs),
        "grayfs_build_flags": sh(["grep", "-E", "^(CFLAGS|CPPFLAGS)", os.path.join(REPO, "src", "Makefile")]),
        "driver_binary": args.driver,
        "driver_sha256": sha256(args.driver),
        "driver_build_flags": sh(["grep", "-E", "^CFLAGS", os.path.join(HERE, "Makefile")]),
        "clock": "CLOCK_MONOTONIC via clock_gettime (vDSO) in fsbench.c",
        "grayfs_opts": args.grayfs_opts,
        "fuse_debug": "-d" in args.grayfs_opts.split(),
        "driver_cpu": args.driver_cpu,
        "daemon_cpu": args.daemon_cpu,
        "kernel_hz": sh(["grep", "-E", "^CONFIG_HZ=", "/boot/config-%s" % platform.release()]),
        "auditd_active": sh(["systemctl", "is-active", "auditd"]),
        "kernel_cmdline": read_file("/proc/cmdline"),
        "security_agents_running": sh(["pgrep", "-l", "wdavdaemon|falcon|auditd"]),
        "cpuidle_states_cpu2": sh(["sh", "-c", "for s in /sys/devices/system/cpu/cpu2/cpuidle/state*; do echo $(cat $s/name) latency_us=$(cat $s/latency) disabled=$(cat $s/disable); done"]),
        "clocksource": read_file("/sys/devices/system/clocksource/clocksource0/current_clocksource"),
        "cpu_vulnerabilities": sh(["grep", "-r", ".", "/sys/devices/system/cpu/vulnerabilities/"]),
        "intel_pstate": sh(["sh", "-c", "cd /sys/devices/system/cpu/intel_pstate 2>/dev/null && grep . status min_perf_pct max_perf_pct no_turbo"]),
        "block_devices": sh(["lsblk", "-o", "NAME,ROTA,TYPE,SIZE,MOUNTPOINT"]),
        "cpufreq_cpu2": sh(["sh", "-c", "cd /sys/devices/system/cpu/cpu2/cpufreq && echo min=$(cat scaling_min_freq) max=$(cat scaling_max_freq) epp=$(cat energy_performance_preference 2>/dev/null)"]),
    }


def open_writer(path, fields):
    new = not os.path.exists(path) or os.path.getsize(path) == 0
    fh = open(path, "a", newline="")
    w = csv.DictWriter(fh, fieldnames=fields)
    if new:
        w.writeheader()
    return fh, w


def run_one(args, conf, rnd, order, seq, session, writers, log_path):
    fs, n, target, layout = conf["fs"], conf["prefill_n"], conf["target"], conf["layout"]
    k = args.ops
    start_utc = utc_now()
    t0 = time.monotonic()
    syncfs(args.ext4_base)
    load_before = os.getloadavg()[0]
    tmpdir, gray = None, None
    ids = {"experiment": args.experiment, "session": session, "seq": seq, "round": rnd,
           "config_id": conf["id"], "fs": fs}
    cmd, mount_opts = [], ""
    daemon_mem = {}
    out = parse_driver("")
    try:
        if fs == "grayfs":
            gray = GrayFS(args, log_path).__enter__()
            root, mount_opts = args.mountpoint, gray.options
        else:
            base = args.tmpfs_base if fs == "tmpfs" else args.ext4_base
            tmpdir = tempfile.mkdtemp(prefix="fsbench-", dir=base)
            root, mount_opts = tmpdir, findmnt_options(base)
        bench = os.path.join(root, "bench")
        os.mkdir(bench)
        cmd = pin(args.driver_cpu) + [
            args.driver, "--dir", bench, "--prefill", str(n), "--ops", str(k),
            "--size", str(args.size), "--phases", args.phases, "--warmup", str(args.warmup),
            "--mini-warmup", str(args.mini_warmup), "--pause", str(args.pause),
            "--expect-fs", {"grayfs": "fuse"}.get(fs, fs)]
        if layout == "decoy":
            decoy = os.path.join(root, "decoy")
            os.mkdir(decoy)
            cmd += ["--prefill-dir", decoy]
        ts = target_start(target, n, k)
        if ts is not None:
            cmd += ["--target-start", str(ts)]
        idle_cpus = []
        for c in (args.driver_cpu, args.daemon_cpu):
            if c is not None and c >= 0:
                for sib in [c] + [x for x in smt_siblings(c) if x != c]:
                    if str(sib) not in idle_cpus:
                        idle_cpus.append(str(sib))
        idle_cpus = idle_cpus[:4]
        if fs == "ext4":
            dev = block_device(args.ext4_base)
            if dev:
                cmd += ["--diskstat", dev]
        if idle_cpus:
            cmd += ["--cpuidle", ",".join(idle_cpus)]
        if gray is not None:
            cmd += ["--watch-pid", str(gray.proc.pid)]
        proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              universal_newlines=True, timeout=args.run_timeout)
        out = parse_driver(proc.stdout)
        if gray is not None:
            mem = read_file("/proc/%d/smaps_rollup" % gray.proc.pid)
            for line in mem.splitlines():
                fields = line.split()
                if fields and fields[0] == "Rss:":
                    daemon_mem["daemon_rss_kb"] = fields[1]
                elif fields and fields[0] == "AnonHugePages:":
                    daemon_mem["daemon_anonhuge_kb"] = fields[1]
        status = "ok" if proc.returncode == 0 and out["status"] == "ok" else "fail"
        error = "" if status == "ok" else (out["message"] or proc.stderr.strip() or
                                           "driver exit %d" % proc.returncode)
    except Exception as exc:  # record the failure as a raw row; never hide it
        status, error = "fail", "%s: %s" % (type(exc).__name__, exc)
    finally:
        try:
            if gray is not None:
                gray.__exit__(None, None, None)
            if tmpdir is not None:
                shutil.rmtree(tmpdir)
        except Exception as exc:
            status, error = "fail", (error + " | teardown: %s" % exc).strip(" |")
    load_after = os.getloadavg()[0]
    wall = time.monotonic() - t0
    n_ok = sum(1 for c in out["checks"] if c["ok"] == "ok")
    n_bad = len(out["checks"]) - n_ok
    common = dict(ids, round=rnd, order_in_round=order, layout=layout, target=target or "new",
                  prefill_n=n, ops_k=k, file_size_b=args.size, phases=args.phases,
                  status=status, error=error, checks_ok=n_ok, checks_failed=n_bad,
                  loadavg1_before="%.2f" % load_before, loadavg1_after="%.2f" % load_after,
                  run_wall_s="%.3f" % wall, start_utc=start_utc,
                  grayfs_opts=args.grayfs_opts if fs == "grayfs" else "",
                  driver_cpu=args.driver_cpu,
                  daemon_cpu=args.daemon_cpu if fs == "grayfs" else "",
                  warmup=args.warmup, mini_warmup=args.mini_warmup, pause_s=args.pause,
                  mount_options=mount_opts, driver_cmd=" ".join(cmd), **daemon_mem)
    rows = out["results"] or [{"phase": "none"}]
    for r in rows:
        row = dict(common)
        row.update({key: r.get(key, "") for key in [
            "phase", "target_start", "target_end", "entries_before", "entries_after",
            "elapsed_ns", "mean_us", "sd_us", "min_us", "p50_us", "p90_us", "p99_us",
            "max_us", "first_us"]})
        ru = out["rusage"].get(r.get("phase"), ["", "", "", ""])
        pe = out["peer"].get(r.get("phase"), ["", ""])
        sc = out["sched"].get(r.get("phase"), ["", "", "", ""])
        dk = out["disk"].get(r.get("phase"), ["", "", ""])
        mm = out["mem"].get(r.get("phase"), ["", ""])
        row.update(disk_reads=dk[0], disk_writes=dk[1], disk_sectors_written=dk[2],
                   daemon_rss_kb_phase_start=mm[0], daemon_anonhuge_kb_phase_start=mm[1])
        row.update(client_vcsw=ru[0], client_ivcsw=ru[1], client_minflt=ru[2],
                   daemon_vcsw=pe[0], daemon_ivcsw=pe[1], client_cpu_ns=sc[0],
                   client_runq_wait_ns=sc[1], daemon_cpu_ns=sc[2] if fs == "grayfs" else "",
                   daemon_runq_wait_ns=sc[3] if fs == "grayfs" else "")
        writers["results"].writerow(row)
    for b in out["bins"]:
        row = dict(ids, layout=layout, target=target or "new", prefill_n=n)
        row.update(b)
        writers["bins"].writerow(row)
    for c in out["checks"]:
        row = dict(ids)
        row.update(c)
        writers["checks"].writerow(row)
    for d in out["idle"]:
        row = dict(ids, prefill_n=n)
        row.update(d)
        row["role"] = ("driver" if d["cpu"] == str(args.driver_cpu) else
                       "daemon" if d["cpu"] == str(args.daemon_cpu) else "smt_sibling")
        writers["cpuidle"].writerow(row)
    for fh in writers["files"]:
        fh.flush()
        os.fsync(fh.fileno())
    summary = " ".join("%s=%sus" % (r["phase"], r.get("mean_us", "?")) for r in out["results"])
    print("[%s] round %d #%d %-22s %s %s (%.1fs)" % (start_utc, rnd, order, conf["id"],
                                                     status, summary, wall), flush=True)
    if status != "ok":
        print("    error: %s" % error, flush=True)
    return status


def build_configs(args):
    configs = []
    targets = [t for t in args.targets.split(",") if t] or [None]
    layouts = [x for x in args.layout.split(",") if x]
    for fs in args.fs.split(","):
        for n in [int(x) for x in args.prefill.split(",")]:
            for layout in layouts:
                if layout == "decoy" and (n == 0 and "same" in layouts):
                    continue          # an empty decoy is the same configuration as same-N0
                starts = set()
                for target in targets:
                    if target and n < args.ops:
                        continue
                    if target:
                        ts = target_start(target, n, args.ops)
                        if ts in starts:
                            continue      # e.g. N == K: head, middle and tail are the same files
                        starts.add(ts)
                    cid = "%s-N%d" % (fs, n)
                    if target:
                        cid += "-" + target
                    if layout == "decoy":
                        cid += "-decoy"
                    configs.append({"id": cid, "fs": fs, "prefill_n": n, "target": target,
                                    "layout": layout})
    return configs


def trace(args, session):
    """Untimed diagnostic: record which FUSE requests/GrayFS callbacks each
    timed operation triggers, using "grayfs -d" and lookup markers."""
    diag = os.path.join(REPO, "data", "diagnostics")
    os.makedirs(diag, exist_ok=True)
    log_path = os.path.join(diag, "%s_grayfs_debug.log" % args.experiment)
    if os.path.exists(log_path):
        os.remove(log_path)
    n = int(args.prefill.split(",")[0])
    with GrayFS(args, log_path, extra_opts=["-d"]) as g:
        bench = os.path.join(args.mountpoint, "bench")
        os.mkdir(bench)
        cmd = pin(args.driver_cpu) + [
            args.driver, "--dir", bench, "--prefill", str(n), "--ops", str(args.ops),
            "--size", str(args.size), "--phases", args.phases, "--warmup", "0",
            "--mini-warmup", str(args.mini_warmup), "--pause", str(args.pause), "--markers"]
        ts = target_start((args.targets.split(",") or [None])[0] or None, n, args.ops)
        if ts is not None:
            cmd += ["--target-start", str(ts)]
        proc = subprocess.run(cmd, stdout=subprocess.PIPE, universal_newlines=True)
        print(proc.stdout)
        print("mount:", g.options)
    print("debug log written to", log_path)
    return proc.returncode


def main():
    user = getpass.getuser()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--experiment", required=True, help="label, e.g. pilot, initial, followup")
    ap.add_argument("--fs", default="grayfs,tmpfs,ext4")
    ap.add_argument("--prefill", default="0,2000,4000,6000,8000,12000,16000",
                    help="comma list of N (files already in the directory)")
    ap.add_argument("--ops", type=int, default=4000, help="K operations per timed phase")
    ap.add_argument("--size", type=int, default=1024, help="bytes per file (<= 1024)")
    ap.add_argument("--phases", default="create,read,unlink")
    ap.add_argument("--targets", default="", help="head,middle,tail: read/unlink prefilled files "
                    "at that list position instead of newly created ones (no create phase)")
    ap.add_argument("--layout", default="same",
                    help="same, decoy, or same,decoy (both in one session); decoy puts the N "
                         "prefill files in a sibling directory instead of the timed one")
    ap.add_argument("--trials", type=int, default=10, help="rounds; each runs every config once")
    ap.add_argument("--seed", type=int, default=481)
    ap.add_argument("--warmup", type=int, default=50)
    ap.add_argument("--mini-warmup", type=int, default=10)
    ap.add_argument("--pause", type=float, default=2.0)
    ap.add_argument("--mountpoint", default="/data/CS481/cadets/%s/gfs" % user)
    ap.add_argument("--grayfs", default=os.path.join(REPO, "src", "grayfs"))
    ap.add_argument("--grayfs-opts", default="-s", help="daemon options (always run with -f)")
    ap.add_argument("--driver", default=os.path.join(HERE, "fsbench"))
    ap.add_argument("--driver-cpu", type=int, default=3, help="-1 disables pinning")
    ap.add_argument("--daemon-cpu", type=int, default=5, help="-1 disables pinning")
    ap.add_argument("--burnin", type=int, default=1,
                    help="burn-in runs per filesystem (smallest N) before round 1, recorded as "
                         "round 0 and never used in summaries")
    ap.add_argument("--tmpfs-base", default="/dev/shm")
    ap.add_argument("--ext4-base", default="/tmp")
    ap.add_argument("--out-prefix", default=None, help="default: data/<experiment>")
    ap.add_argument("--run-timeout", type=float, default=900)
    ap.add_argument("--trace", action="store_true", help="untimed grayfs -d request trace")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    if not set(args.layout.split(",")) <= {"same", "decoy"}:
        ap.error("--layout takes same, decoy, or same,decoy")
    if args.size > 1024:
        ap.error("GrayFS files hold at most 1024 bytes")
    if "-d" in args.grayfs_opts.split() and not args.trace:
        ap.error("FUSE debug output must stay off during timed runs")
    for exe in (args.grayfs, args.driver):
        if not os.access(exe, os.X_OK):
            ap.error("%s is not built (make -C src; make -C benchmark)" % exe)

    session = datetime.datetime.utcnow().strftime("%Y%m%dT%H%M%SZ")
    if args.trace:
        sys.exit(trace(args, session))

    configs = build_configs(args)
    plan = []
    # Burn-in (round 0): absorbs session-start effects (cold binaries, caches,
    # page tables); recorded like every run but excluded from all summaries.
    min_n = min(c["prefill_n"] for c in configs)
    burn = [c for c in configs if c["prefill_n"] == min_n]
    seen_fs = []
    for c in burn:
        if c["fs"] not in seen_fs:
            seen_fs.append(c["fs"])
    burn = [next(c for c in burn if c["fs"] == fs) for fs in seen_fs] * max(0, args.burnin)
    plan.extend((0, i + 1, c) for i, c in enumerate(burn))
    for rnd in range(1, args.trials + 1):
        order = list(configs)
        random.Random(args.seed * 1000 + rnd).shuffle(order)
        plan.extend((rnd, i + 1, c) for i, c in enumerate(order))
    print("%d configurations x %d rounds = %d runs" % (len(configs), args.trials, len(plan)))
    if args.dry_run:
        for rnd, i, c in plan:
            print(rnd, i, c["id"])
        return

    prefix = args.out_prefix or os.path.join(REPO, "data", args.experiment)
    os.makedirs(os.path.dirname(prefix), exist_ok=True)
    env_path = prefix + "_environment.json"
    envs = []
    if os.path.exists(env_path):
        with open(env_path) as fh:
            envs = json.load(fh)
    envs.append(environment(args, session))
    with open(env_path, "w") as fh:
        json.dump(envs, fh, indent=2, sort_keys=True)
    files, writers = [], {}
    for key, fields in (("results", RESULT_FIELDS), ("bins", BIN_FIELDS), ("checks", CHECK_FIELDS),
                        ("cpuidle", IDLE_FIELDS)):
        fh, w = open_writer("%s_%s.csv" % (prefix, key), fields)
        files.append(fh)
        writers[key] = w
    writers["files"] = files
    log_dir = os.path.join(os.path.dirname(prefix), "logs")
    os.makedirs(log_dir, exist_ok=True)
    log_path = os.path.join(log_dir, "%s_%s_grayfs.log" % (args.experiment, session))

    failures = 0
    t_all = time.monotonic()
    for seq, (rnd, order, conf) in enumerate(plan, start=1):
        if run_one(args, conf, rnd, order, seq, session, writers, log_path) != "ok":
            failures += 1
    for fh in files:
        fh.close()
    end = environment(args, session)
    envs[-1]["end_of_session"] = {k: end[k] for k in ("loadavg", "logged_in_users", "top_processes",
                                                      "defender", "intel_pstate", "start_utc")}
    with open(env_path, "w") as fh:
        json.dump(envs, fh, indent=2, sort_keys=True)
    print("done: %d runs, %d failed, %.1f s total; session %s" %
          (len(plan), failures, time.monotonic() - t_all, session))
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
