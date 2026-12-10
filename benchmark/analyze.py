#!/usr/bin/env python3
"""analyze.py -- summarize the raw CSVs in data/ (Python 3.6+ stdlib only).

usage: python3 benchmark/analyze.py [pilot|initial|followup_position|followup_decoy|decisions|writeup|all]

Summary method (justified in write-up.md):
  * The unit of replication is a run (one trial of one configuration).  Each
    run contributes one number per phase: its mean latency per operation,
    elapsed_ns / K (the phase total divided by the number of operations).
  * Per configuration we report the median of the trials with the IQR
    (quartiles by linear interpolation, numpy's default "type 7"), the full
    min-max range, the mean, the sample SD, and the CV.  The median is the
    headline because it is robust to an occasional disturbed run without
    discarding anything.
  * Slopes: within each round (every configuration runs once per round, in a
    random order), an ordinary least-squares slope of per-trial mean latency
    on the number of entries already in the directory (initial) or on the
    targets' mean list position (follow-up).  Reported as the median of the
    per-round slopes with their min-max, and an exact two-sided sign test of
    how many rounds have a positive slope.  Ratios GrayFS/tmpfs are likewise
    computed within each round and then summarized.
  * Runs whose status is not "ok" are never used in summaries; they are
    listed explicitly.  No other run is excluded.
Outputs go to benchmark/results/ (CSV + Markdown tables + SVG figures).
"""
import collections
import csv
import math
import os
import sys

import svgplot

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
DATA = os.environ.get("FSBENCH_DATA", os.path.join(REPO, "data"))
OUT = os.environ.get("FSBENCH_OUT", os.path.join(HERE, "results"))
FS_ORDER = ["grayfs", "tmpfs", "ext4"]
FS_LABEL = {"grayfs": "GrayFS", "tmpfs": "tmpfs", "ext4": "ext4"}
FS_SLOT = {"grayfs": "s1", "tmpfs": "s2", "ext4": "s3"}
PHASES = ["create", "read", "unlink"]
PHASE_LABEL = {"create": "create + write 1 KiB + close", "read": "open + read + close",
               "unlink": "unlink"}
# GrayFS sibling-list traversals per timed operation, from the request trace
# (data/diagnostics/trace_initial_request_counts.csv) and src/grayfs.c:
#   create: getattr miss (LOOKUP) + create's existence check + gray_insert's
#           tail walk + getattr after create + write's lookup = 5
#   read:   getattr (LOOKUP revalidation) + open + read = 3
#   unlink: getattr (LOOKUP revalidation) + unlink's lookup + findOlderSibling = 3
TRAVERSALS = {"create": 5, "read": 3, "unlink": 3}


def load(name):
    path = os.path.join(DATA, name)
    if not os.path.exists(path):
        return []
    with open(path) as fh:
        return list(csv.DictReader(fh))


def quantile(sorted_vals, q):
    n = len(sorted_vals)
    if n == 1:
        return sorted_vals[0]
    h = (n - 1) * q
    lo = int(math.floor(h))
    hi = min(lo + 1, n - 1)
    return sorted_vals[lo] + (h - lo) * (sorted_vals[hi] - sorted_vals[lo])


def summarize(vals):
    s = sorted(vals)
    n = len(s)
    mean = sum(s) / n
    sd = math.sqrt(sum((v - mean) ** 2 for v in s) / (n - 1)) if n > 1 else 0.0
    return {"n": n, "median": quantile(s, 0.5), "q1": quantile(s, 0.25),
            "q3": quantile(s, 0.75), "min": s[0], "max": s[-1], "mean": mean,
            "sd": sd, "cv_pct": 100.0 * sd / mean if mean else float("nan")}


def ols(xs, ys):
    n = len(xs)
    mx, my = sum(xs) / n, sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    slope = sxy / sxx if sxx else float("nan")
    icpt = my - slope * mx
    ss_tot = sum((y - my) ** 2 for y in ys)
    ss_res = sum((y - (icpt + slope * x)) ** 2 for x, y in zip(xs, ys))
    return slope, icpt, (1 - ss_res / ss_tot) if ss_tot else float("nan")


def f(v, digits=1):
    if isinstance(v, str):
        return v
    if v != v:  # NaN
        return "n/a"
    if abs(v) >= 100:
        return "{:,.0f}".format(v)
    return ("{:,.%df}" % digits).format(v)


def write_csv(path, rows, fields):
    with open(path, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=fields)
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "") for k in fields})


def split_ok(rows):
    """Measured runs only: burn-in runs (round 0) are planned warm-up runs,
    never summarized and not counted as exclusions."""
    rows = [r for r in rows if r.get("round") != "0"]
    ok = [r for r in rows if r["status"] == "ok"]
    bad = [r for r in rows if r["status"] != "ok"]
    return ok, bad


def flagged(r):
    """Interference flag, fixed before the initial experiment: the client was
    preempted, or the client or daemon waited on a run queue for more than 1%
    of the phase."""
    try:
        elapsed = float(r["elapsed_ns"])
        if float(r.get("client_ivcsw") or 0) > 0:
            return True
        for key in ("client_runq_wait_ns", "daemon_runq_wait_ns"):
            if r.get(key) not in (None, "") and float(r[key]) > 0.01 * elapsed:
                return True
    except (KeyError, ValueError):
        return False
    return False


def exclusions_md(bad):
    if not bad:
        return "No runs failed or were excluded.\n"
    lines = ["Excluded (failed) runs - retained in the raw CSV:", ""]
    for r in bad:
        lines.append("* session %s seq %s %s round %s: %s" % (r["session"], r["seq"], r["config_id"],
                                                             r["round"], r["error"]))
    return "\n".join(lines) + "\n"


# ----------------------------------------------------------------- pilot
def pilot():
    rows = load("pilot_results.csv")
    if not rows:
        print("no pilot data")
        return
    ok, bad = split_ok(rows)
    groups = collections.defaultdict(list)
    walls = collections.defaultdict(list)
    for r in ok:
        key = (r["fs"], int(r["prefill_n"]), int(r["ops_k"]), r["phase"])
        groups[key].append(float(r["mean_us"]))
        walls[(r["fs"], int(r["prefill_n"]), int(r["ops_k"]))].append(float(r["run_wall_s"]))
    out = []
    for key in sorted(groups, key=lambda k: (FS_ORDER.index(k[0]), k[1], k[2], PHASES.index(k[3]))):
        s = summarize(groups[key])
        out.append(dict(fs=key[0], prefill_n=key[1], ops_k=key[2], phase=key[3], n=s["n"],
                        median_us=f(s["median"], 2), min_us=f(s["min"], 2), max_us=f(s["max"], 2),
                        cv_pct=f(s["cv_pct"], 1),
                        run_wall_s_median=f(summarize(walls[key[:3]])["median"], 1)))
    fields = ["fs", "prefill_n", "ops_k", "phase", "n", "median_us", "min_us", "max_us", "cv_pct",
              "run_wall_s_median"]
    write_csv(os.path.join(OUT, "pilot_summary.csv"), out, fields)
    md = ["| FS | N | K | phase | trials | median us/op | min | max | CV % | run wall s |",
          "|---|---:|---:|---|---:|---:|---:|---:|---:|---:|"]
    for r in out:
        md.append("| %s | %s | %s | %s | %s | %s | %s | %s | %s | %s |" % (
            FS_LABEL[r["fs"]], r["prefill_n"], r["ops_k"], r["phase"], r["n"], r["median_us"],
            r["min_us"], r["max_us"], r["cv_pct"], r["run_wall_s_median"]))
    with open(os.path.join(OUT, "pilot_summary.md"), "w") as fh:
        fh.write("\n".join(md) + "\n\n" + exclusions_md(bad))
    print("\n".join(md))
    print(exclusions_md(bad))


# --------------------------------------------------------------- initial
def change_label(pct):
    """+4.0% for small changes; x12.0 (ratio) once the value has more than doubled."""
    return ("x%.1f" % (1.0 + pct / 100.0)) if pct >= 100.0 else ("%+.1f%%" % pct)


def sign_test_p(k, n):
    """Exact two-sided binomial sign test: k of n per-round slopes positive."""
    if n == 0:
        return float("nan")
    m = max(k, n - k)
    tail = sum(math.factorial(n) // (math.factorial(i) * math.factorial(n - i)) for i in range(m, n + 1))
    return min(1.0, 2.0 * tail / 2.0 ** n)


def med(vals):
    vals = [v for v in vals if v == v]
    return quantile(sorted(vals), 0.5) if vals else float("nan")


def num(r, key):
    try:
        return float(r[key])
    except (KeyError, TypeError, ValueError):
        return float("nan")


def initial(name="initial"):
    rows = load("%s_results.csv" % name)
    if not rows:
        print("no %s data" % name)
        return
    ok, bad = split_ok(rows)
    groups = collections.defaultdict(list)
    extra = collections.defaultdict(lambda: collections.defaultdict(list))
    by_round = collections.defaultdict(dict)       # (fs, ph, session, round) -> {N: mean}
    by_round_clean = collections.defaultdict(dict)  # same, unflagged phases only
    nflag = collections.Counter()
    for r in ok:
        n = int(r["prefill_n"])
        key = (r["fs"], r["phase"], n)
        k = float(r["ops_k"])
        groups[key].append(float(r["mean_us"]))
        by_round[(r["fs"], r["phase"], r["session"], r["round"])][n] = float(r["mean_us"])
        if flagged(r):
            nflag[key] += 1
        else:
            by_round_clean[(r["fs"], r["phase"], r["session"], r["round"])][n] = float(r["mean_us"])
        extra[key]["ccpu"].append(num(r, "client_cpu_ns") / k / 1000.0)
        extra[key]["dcpu"].append(num(r, "daemon_cpu_ns") / k / 1000.0 if r["fs"] == "grayfs" else 0.0)
        extra[key]["mean"].append(float(r["mean_us"]))
        extra[key]["p50"].append(num(r, "p50_us"))
        extra[key]["p99"].append(num(r, "p99_us"))
        extra[key]["first"].append(num(r, "first_us"))
        extra[key]["cvsw"].append(num(r, "client_vcsw") / k)
        extra[key]["divcsw"].append(num(r, "daemon_ivcsw"))
        extra[key]["civcsw"].append(num(r, "client_ivcsw"))
        extra[key]["thp"].append(num(r, "daemon_anonhuge_kb"))
        extra[key]["rss"].append(num(r, "daemon_rss_kb"))
        extra[key]["rss0"].append(num(r, "daemon_rss_kb_phase_start"))
    ns = sorted({k[2] for k in groups})
    fss = [x for x in FS_ORDER if any(k[0] == x for k in groups)]
    summ = {key: summarize(v) for key, v in groups.items()}

    # GrayFS / tmpfs ratio computed within each round (paired), then summarized
    ratios = collections.defaultdict(list)
    for (fs, ph, sess, rnd), pts in by_round.items():
        if fs != "grayfs":
            continue
        base = by_round.get(("tmpfs", ph, sess, rnd), {})
        for n, v in pts.items():
            if n in base:
                ratios[(ph, n)].append(v / base[n])

    out = []
    for (fs, ph, n), st in sorted(summ.items(), key=lambda kv: (FS_ORDER.index(kv[0][0]), PHASES.index(kv[0][1]), kv[0][2])):
        e = extra[(fs, ph, n)]
        rr = sorted(ratios.get((ph, n), [])) if fs == "grayfs" else []
        out.append(dict(experiment=name, fs=fs, phase=ph, prefill_n=n, trials=st["n"],
                        median_us="%.3f" % st["median"], q1_us="%.3f" % st["q1"],
                        q3_us="%.3f" % st["q3"], min_us="%.3f" % st["min"], max_us="%.3f" % st["max"],
                        mean_us="%.3f" % st["mean"], sd_us="%.3f" % st["sd"],
                        cv_pct="%.2f" % st["cv_pct"],
                        p50_us_median="%.3f" % med(e["p50"]), p99_us_median="%.3f" % med(e["p99"]),
                        first_op_us_median="%.1f" % med(e["first"]),
                        client_sleeps_per_op_median="%.3f" % med(e["cvsw"]),
                        runs_with_client_preempted=sum(1 for v in e["civcsw"] if v > 0),
                        daemon_rss_kb_phase_start_median="%.0f" % med(e["rss0"]) if fs == "grayfs" else "",
                        daemon_rss_kb_median="%.0f" % med(e["rss"]) if fs == "grayfs" else "",
                        daemon_anonhuge_kb_median="%.0f" % med(e["thp"]) if fs == "grayfs" else "",
                        ratio_vs_tmpfs_paired_median="%.2f" % quantile(rr, 0.5) if rr else "",
                        ratio_vs_tmpfs_paired_min="%.2f" % rr[0] if rr else "",
                        ratio_vs_tmpfs_paired_max="%.2f" % rr[-1] if rr else ""))
    fields = ["experiment", "fs", "phase", "prefill_n", "trials", "median_us", "q1_us", "q3_us",
              "min_us", "max_us", "mean_us", "sd_us", "cv_pct", "p50_us_median", "p99_us_median",
              "first_op_us_median", "client_sleeps_per_op_median", "runs_with_client_preempted",
              "daemon_rss_kb_phase_start_median", "daemon_rss_kb_median", "daemon_anonhuge_kb_median",
              "ratio_vs_tmpfs_paired_median",
              "ratio_vs_tmpfs_paired_min", "ratio_vs_tmpfs_paired_max"]
    write_csv(os.path.join(OUT, "%s_summary.csv" % name), out, fields)

    # Slopes vs N.  Primary: one OLS slope per round (each round contains every N
    # once), summarized by median and min-max, with an exact sign test.
    # Secondary: the pooled OLS fit, and slopes between adjacent N (from medians).
    def round_slopes(table, fs, ph):
        out_ = []
        for (f2, p2, sess, rnd), pts in sorted(table.items()):
            if f2 == fs and p2 == ph and len(pts) >= 2:
                xs_ = sorted(pts)
                out_.append(ols(xs_, [pts[x] for x in xs_])[0] * 1000.0)
        return out_

    slopes, per_round = [], {}
    for fs in fss:
        for ph in PHASES:
            rs = round_slopes(by_round, fs, ph)
            clean = sorted(round_slopes(by_round_clean, fs, ph))
            per_round[(fs, ph)] = rs
            xs = [n for n in ns for _ in groups.get((fs, ph, n), [])]
            ys = [v for n in ns for v in groups.get((fs, ph, n), [])]
            if len(set(xs)) < 2:
                continue
            slope, icpt, r2 = ols(xs, ys)
            meds = [(n, summ[(fs, ph, n)]["median"]) for n in ns if (fs, ph, n) in summ]
            marg = ["%d-%d: %.1f" % (a[0], b[0], 1000.0 * (b[1] - a[1]) / (b[0] - a[0]))
                    for a, b in zip(meds, meds[1:])]
            srt = sorted(rs)
            npos = sum(1 for v in rs if v > 0)
            first, last = meds[0][1], meds[-1][1]
            row = dict(experiment=name, fs=fs, phase=ph, rounds=len(rs),
                       slope_ns_per_entry_median="%.3f" % quantile(srt, 0.5) if srt else "",
                       slope_min="%.3f" % srt[0] if srt else "", slope_max="%.3f" % srt[-1] if srt else "",
                       rounds_positive=npos, sign_test_p="%.4f" % sign_test_p(npos, len(rs)),
                       pooled_slope_ns_per_entry="%.3f" % (slope * 1000), pooled_intercept_us="%.3f" % icpt,
                       pooled_r2="%.4f" % r2,
                       medians_slope_ns_per_entry="%.3f" % (ols([m[0] for m in meds],
                                                                [m[1] for m in meds])[0] * 1000.0),
                       flagged_phases=sum(nflag[(fs, ph, n)] for n in ns),
                       unflagged_slope_median="%.3f" % quantile(clean, 0.5) if clean else "",
                       unflagged_slope_min="%.3f" % clean[0] if clean else "",
                       unflagged_slope_max="%.3f" % clean[-1] if clean else "",
                       change_N0_to_Nmax_pct="%.1f" % (100.0 * (last - first) / first),
                       adjacent_slopes_ns_per_entry="; ".join(marg))
            if fs == "grayfs" and srt:
                row["traversals_per_op_predicted"] = TRAVERSALS[ph]
                row["ns_per_node_visit"] = "%.2f" % (quantile(srt, 0.5) / TRAVERSALS[ph])
            slopes.append(row)
    sfields = ["experiment", "fs", "phase", "rounds", "slope_ns_per_entry_median", "slope_min", "slope_max",
               "rounds_positive", "sign_test_p", "pooled_slope_ns_per_entry", "pooled_intercept_us",
               "pooled_r2", "medians_slope_ns_per_entry", "flagged_phases", "unflagged_slope_median",
               "unflagged_slope_min", "unflagged_slope_max", "change_N0_to_Nmax_pct",
               "traversals_per_op_predicted", "ns_per_node_visit", "adjacent_slopes_ns_per_entry"]
    write_csv(os.path.join(OUT, "%s_slopes.csv" % name), slopes, sfields)

    # Where does each operation's time go?  Client on-CPU time and (GrayFS) daemon
    # on-CPU time per operation, and the remainder (waiting for wake-ups, idle
    # exits, cross-CPU transfer; negative when client and daemon ran at once).
    cpu_rows = []
    for (fs, ph, n) in sorted(summ, key=lambda t: (FS_ORDER.index(t[0]), PHASES.index(t[1]), t[2])):
        e = extra[(fs, ph, n)]
        rem = [m - c - d for m, c, d in zip(e["mean"], e["ccpu"], e["dcpu"])]
        cpu_rows.append(dict(experiment=name, fs=fs, phase=ph, prefill_n=n,
                             mean_us_median="%.3f" % med(e["mean"]),
                             client_cpu_us_per_op_median="%.3f" % med(e["ccpu"]),
                             daemon_cpu_us_per_op_median="%.3f" % med(e["dcpu"]) if fs == "grayfs" else "",
                             remainder_us_per_op_median="%.3f" % med(rem)))
    write_csv(os.path.join(OUT, "%s_cpu_breakdown.csv" % name), cpu_rows,
              ["experiment", "fs", "phase", "prefill_n", "mean_us_median", "client_cpu_us_per_op_median",
               "daemon_cpu_us_per_op_median", "remainder_us_per_op_median"])

    # C-state entries per operation during the timed phase (driver/daemon CPUs).
    idle = load("%s_cpuidle.csv" % name)
    okkeys = {(r["session"], r["seq"]) for r in ok}
    kk = {(r["session"], r["seq"]): float(r["ops_k"]) for r in ok}
    cst = collections.defaultdict(lambda: collections.defaultdict(float))
    for r in idle:
        key = (r["session"], r["seq"])
        if key not in okkeys or r.get("role") not in ("driver", "daemon"):
            continue
        if r["role"] == "daemon" and r["fs"] != "grayfs":
            continue   # no daemon: that CPU is simply idle during tmpfs/ext4 runs
        st_ = r["state"]
        deep = st_ not in ("POLL", "C1", "C1E")
        tag = (r["fs"], int(r["prefill_n"]), r["phase"], r["role"], key)
        cst[tag]["deep"] += float(r["entries"]) / kk[key] if deep else 0.0
        cst[tag]["shallow"] += float(r["entries"]) / kk[key] if not deep else 0.0
        cst[tag]["deep_res_us"] += float(r["residency_us"]) / kk[key] if deep else 0.0
    cagg = collections.defaultdict(lambda: collections.defaultdict(list))
    for (fs, n, ph, role, key), v in cst.items():
        for m_, x in v.items():
            cagg[(fs, n, ph, role)][m_].append(x)
    cs_rows = []
    for (fs, n, ph, role) in sorted(cagg, key=lambda t: (FS_ORDER.index(t[0]), PHASES.index(t[2]), t[3], t[1])):
        a = cagg[(fs, n, ph, role)]
        cs_rows.append(dict(experiment=name, fs=fs, phase=ph, prefill_n=n, cpu_role=role,
                            shallow_idle_entries_per_op="%.3f" % med(a["shallow"]),
                            deep_idle_entries_per_op="%.4f" % med(a["deep"]),
                            deep_idle_residency_us_per_op="%.3f" % med(a["deep_res_us"])))
    write_csv(os.path.join(OUT, "%s_cstates.csv" % name), cs_rows,
              ["experiment", "fs", "phase", "prefill_n", "cpu_role", "shallow_idle_entries_per_op",
               "deep_idle_entries_per_op", "deep_idle_residency_us_per_op"])

    # Post-hoc decomposition (explanation, not prediction): s = cost of visiting one
    # node in a strcmp scan, p = one step of a pointer-only walk.  From the code:
    # create = 4s + p, read = 3s, unlink = 2s + p  =>  create - unlink - (2/3) read = 0.
    decomp = []
    gr = {ph: per_round.get(("grayfs", ph), []) for ph in PHASES}
    if all(gr[ph] for ph in PHASES) and len({len(v) for v in gr.values()}) == 1:
        for c, rd, u in zip(gr["create"], gr["read"], gr["unlink"]):
            s_ = rd / 3.0
            decomp.append({"s": s_, "p": u - 2 * s_, "resid": c - u - 2.0 * rd / 3.0, "create": c})

    md = []
    for ph in PHASES:
        md.append("**%s**: mean latency per operation, us: median [IQR] (min-max) over trials\n" % PHASE_LABEL[ph])
        md.append("| files already in dir (N) | " + " | ".join(FS_LABEL[x] for x in fss) +
                  " | GrayFS / tmpfs, paired by round: median (min-max) |")
        md.append("|---:|" + "---:|" * len(fss) + "---:|")
        for n in ns:
            cells = []
            for fs in fss:
                st = summ.get((fs, ph, n))
                cells.append("%s [%s-%s] (%s-%s)" % (f(st["median"], 1), f(st["q1"], 1), f(st["q3"], 1),
                                                     f(st["min"], 1), f(st["max"], 1)) if st else "")
            rr = sorted(ratios.get((ph, n), []))
            ratio = "%s (%s-%s)" % (f(quantile(rr, 0.5), 1), f(rr[0], 1), f(rr[-1], 1)) if rr else ""
            md.append("| {:,} | ".format(n) + " | ".join(cells) + " | %s |" % ratio)
        md.append("")
    md.append("**Growth with N**: slope of per-trial mean latency on N, in ns per additional file. "
              "One OLS slope per round; median and min-max over rounds; exact two-sided sign test.\n")
    md.append("| FS | phase | slope ns/entry: median (min-max) | rounds > 0 | sign-test p | "
              "slope of the medians | change N=0 to max N | slopes between adjacent N (ns/entry, from medians) |")
    md.append("|---|---|---:|---:|---:|---:|---:|---|")
    for r in slopes:
        md.append("| %s | %s | %s (%s to %s) | %s/%s | %s | %s | %s | %s |" % (
            FS_LABEL[r["fs"]], r["phase"], r["slope_ns_per_entry_median"], r["slope_min"], r["slope_max"],
            r["rounds_positive"], r["rounds"], r["sign_test_p"], r["medians_slope_ns_per_entry"],
            change_label(float(r["change_N0_to_Nmax_pct"])), r["adjacent_slopes_ns_per_entry"]))
    md.append("")
    md.append("**Sensitivity: interference-flagged phases** (flag rule in write-up.md). "
              "Per-round slopes recomputed without flagged phases.\n")
    md.append("| FS | phase | flagged phases | slope ns/entry, all phases: median (min-max) | "
              "without flagged: median (min-max) |")
    md.append("|---|---|---:|---:|---:|")
    for r in slopes:
        md.append("| %s | %s | %s | %s (%s to %s) | %s (%s to %s) |" % (
            FS_LABEL[r["fs"]], r["phase"], r["flagged_phases"], r["slope_ns_per_entry_median"],
            r["slope_min"], r["slope_max"], r["unflagged_slope_median"], r["unflagged_slope_min"],
            r["unflagged_slope_max"]))
    md.append("")
    md.append("**Where the time goes** (medians over trials, us per operation): client on-CPU time, "
              "GrayFS daemon on-CPU time, and the remainder of the mean latency.\n")
    md.append("| FS | phase | N | mean latency | client CPU | daemon CPU | remainder |")
    md.append("|---|---|---:|---:|---:|---:|---:|")
    for c in cpu_rows:
        md.append("| %s | %s | {:,} | %s | %s | %s | %s |".format(c["prefill_n"]) % (
            FS_LABEL[c["fs"]], c["phase"], c["mean_us_median"], c["client_cpu_us_per_op_median"],
            c["daemon_cpu_us_per_op_median"] or "-", c["remainder_us_per_op_median"]))
    md.append("")
    if cs_rows:
        md.append("**Idle-state entries per operation on the client (driver) and daemon CPUs** "
                  "(medians over trials; deep = C6/C8/C10)\n")
        md.append("| FS | phase | N | CPU | shallow (POLL/C1E) entries/op | deep entries/op | "
                  "deep residency us/op |")
        md.append("|---|---|---:|---|---:|---:|---:|")
        for c in cs_rows:
            md.append("| %s | %s | {:,} | %s | %s | %s | %s |".format(c["prefill_n"]) % (
                FS_LABEL[c["fs"]], c["phase"], c["cpu_role"], c["shallow_idle_entries_per_op"],
                c["deep_idle_entries_per_op"], c["deep_idle_residency_us_per_op"]))
        md.append("")
    if decomp:
        def rng(key):
            v = sorted(d[key] for d in decomp)
            return "%.2f (%.2f to %.2f)" % (quantile(v, 0.5), v[0], v[-1])
        md.append("**GrayFS post-hoc decomposition** (per round; median (min-max)): "
                  "s = read slope / 3 = %s ns per node in a name-comparing scan; "
                  "p = unlink slope - 2s = %s ns per node in a pointer-only walk; "
                  "create - unlink - (2/3) read = %s ns/entry (0 if the scan model is complete; "
                  "observed create slope median %s).\n" % (rng("s"), rng("p"), rng("resid"), rng("create")))
    md.append("**Mechanism and interference indicators** (medians over trials)\n")
    md.append("| FS | phase | N | client sleeps per op | first op of phase (us) | p50 (us) | p99 (us) | "
              "runs with client preempted | daemon RSS at phase start (KiB) | daemon RSS after the run (KiB) "
              "| daemon huge pages after the run (KiB) |")
    md.append("|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
    for o in out:
        md.append("| %s | %s | {:,} | %s | %s | %s | %s | %s | %s | %s | %s |".format(o["prefill_n"]) % (
            FS_LABEL[o["fs"]], o["phase"], o["client_sleeps_per_op_median"], o["first_op_us_median"],
            o["p50_us_median"], o["p99_us_median"], o["runs_with_client_preempted"],
            o["daemon_rss_kb_phase_start_median"], o["daemon_rss_kb_median"], o["daemon_anonhuge_kb_median"]))
    md.append("")
    md.append(exclusions_md(bad))
    with open(os.path.join(OUT, "%s_summary.md" % name), "w") as fh:
        fh.write("\n".join(md) + "\n")
    print("\n".join(md))

    # figures: shared linear y, and log y; one panel per phase
    panels = []
    for ph in PHASES:
        series = {}
        for fs in fss:
            series[FS_LABEL[fs]] = [(n, groups[(fs, ph, n)]) for n in ns if (fs, ph, n) in groups]
        panels.append({"title": PHASE_LABEL[ph], "series": series})
    style = [(FS_LABEL[x], FS_SLOT[x]) for x in fss]
    ntrials = max(st["n"] for st in summ.values())
    ticks = [0, 4000, 8000, 12000, 16000] if max(ns) == 16000 else None
    svgplot.small_multiples(
        os.path.join(OUT, "%s_latency_vs_entries.svg" % name), panels, style,
        xlabel="files already in the directory (N)",
        ylabel="mean latency per operation (us)",
        title="Per-operation latency vs. directory size",
        subtitle="Dots: each trial's mean over K timed operations; line: median of %d trials. "
                 "Same y-scale in all panels." % ntrials, x_tick_values=ticks)
    svgplot.small_multiples(
        os.path.join(OUT, "%s_latency_vs_entries_log.svg" % name), panels, style,
        xlabel="files already in the directory (N)",
        ylabel="mean latency per operation (us, log scale)",
        title="Per-operation latency vs. directory size (log scale)",
        subtitle="Same data on a log y-axis, so the in-kernel filesystems are visible. "
                 "Dots: trials; line: median.", ylog=True, x_tick_values=ticks)


def bins_figure(name="initial"):
    """Within-phase view: mean latency of each tenth of a phase against the
    directory size (create) or list position (read) that tenth operated at."""
    rows = load("%s_bins.csv" % name)
    res = load("%s_results.csv" % name)
    if not rows or not res:
        return
    status = {(r["session"], r["seq"]): r["status"] for r in res}
    kk = {(r["session"], r["seq"]): int(r["ops_k"]) for r in res}
    pts = collections.defaultdict(lambda: collections.defaultdict(list))
    for r in rows:
        key = (r["session"], r["seq"])
        if status.get(key) != "ok" or r.get("round") == "0" or r["phase"] not in ("create", "read"):
            continue
        n, k = int(r["prefill_n"]), kk[key]
        lo, hi = int(r["op_start"]), int(r["op_end"])
        x = n + (lo + hi - 1) / 2.0   # mean entries before each create / mean target position
        pts[(r["phase"], r["fs"])][x].append(float(r["mean_us"]))
    fss = [x for x in FS_ORDER if any(kk2[1] == x for kk2 in pts)]
    panels = []
    for ph in ("create", "read"):
        series = {FS_LABEL[fs]: sorted(pts[(ph, fs)].items()) for fs in fss}
        title = {"create": "create + write + close vs. entries already present",
                 "read": "open + read + close vs. list position of the file"}[ph]
        panels.append({"title": title, "series": series})
    svgplot.small_multiples(
        os.path.join(OUT, "%s_within_phase.svg" % name), panels,
        [(FS_LABEL[x], FS_SLOT[x]) for x in fss],
        xlabel="entries in the directory before the create / position of the file read (head = 0)",
        ylabel="mean latency per operation (us)",
        title="Latency inside each timed phase, by tenth of the phase",
        subtitle="Each dot: mean of K/10 consecutive operations in one trial; line: median over trials. "
                 "tmpfs and ext4 overlap near zero.",
        panel_w=420, x_tick_values=[0, 4000, 8000, 12000, 16000, 20000], break_gap=1000)


# -------------------------------------------------------------- follow-up
def followup(name="followup"):
    rows = load("%s_results.csv" % name)
    if not rows:
        print("no %s data" % name)
        return
    ok, bad = split_ok(rows)
    k = int(ok[0]["ops_k"])
    groups = collections.defaultdict(list)
    by_round = collections.defaultdict(dict)
    cross = collections.defaultdict(dict)
    for r in ok:
        n, ts, ph = int(r["prefill_n"]), int(r["target_start"]), r["phase"]
        # GrayFS list position (0-based) of the targets: reads in increasing
        # index order scan to ts+i; unlinks in increasing order always find
        # their target at position ts (the earlier targets are already gone).
        pos = ts + (k - 1) / 2.0 if ph == "read" else float(ts)
        key = (r["fs"], ph, n, r["target"])
        groups[key].append((pos, float(r["mean_us"])))
        by_round[(r["fs"], ph, n, r["session"], r["round"])][r["target"]] = (pos, float(r["mean_us"]))
        cross[(r["fs"], ph, r["session"], r["round"])][(n, r["target"])] = float(r["mean_us"])
    fss = [x for x in FS_ORDER if any(kk[0] == x for kk in groups)]
    ns = sorted({kk[2] for kk in groups})
    targets = [t for t in ["head", "middle", "tail"] if any(kk[3] == t for kk in groups)]
    phases = [p for p in PHASES if any(kk[1] == p for kk in groups)]
    out, md = [], []
    for fs in fss:
        for ph in phases:
            for n in ns:
                for t in targets:
                    pts = groups.get((fs, ph, n, t))
                    if not pts:
                        continue
                    s = summarize([v for _, v in pts])
                    out.append(dict(experiment=name, fs=fs, phase=ph, prefill_n=n, target=t,
                                    mean_position=f(pts[0][0], 1), trials=s["n"],
                                    median_us="%.3f" % s["median"], q1_us="%.3f" % s["q1"],
                                    q3_us="%.3f" % s["q3"], min_us="%.3f" % s["min"],
                                    max_us="%.3f" % s["max"], cv_pct="%.2f" % s["cv_pct"]))
    write_csv(os.path.join(OUT, "%s_summary.csv" % name), out,
              ["experiment", "fs", "phase", "prefill_n", "target", "mean_position", "trials",
               "median_us", "q1_us", "q3_us", "min_us", "max_us", "cv_pct"])
    slopes = []
    for fs in fss:
        for ph in phases:
            for n in ns:
                by_x = collections.defaultdict(list)
                for t in targets:
                    for pos, v in groups.get((fs, ph, n, t), []):
                        by_x[pos].append(v)
                if len(by_x) < 2:
                    continue
                xs = [x for x in by_x for _ in by_x[x]]
                ys = [v for x in by_x for v in by_x[x]]
                slope, icpt, r2 = ols(xs, ys)
                mine = [d for (ff, pp, nn, _, _), d in sorted(by_round.items())
                        if ff == fs and pp == ph and nn == n]
                rs = sorted(ols([d[t][0] for t in d], [d[t][1] for t in d])[0] * 1000.0
                            for d in mine if len(d) >= 2)
                npos = sum(1 for v in rs if v > 0)
                diffs = [d["tail"][1] - d["head"][1] for d in mine if "tail" in d and "head" in d]
                ds = summarize(diffs) if diffs else None
                slopes.append(dict(experiment=name, fs=fs, phase=ph, prefill_n=n,
                                   slope_ns_per_position="%.2f" % quantile(rs, 0.5),
                                   slope_min="%.2f" % rs[0], slope_max="%.2f" % rs[-1],
                                   rounds_positive="%d/%d" % (npos, len(rs)),
                                   sign_test_p="%.4f" % sign_test_p(npos, len(rs)),
                                   intercept_us="%.2f" % icpt, r2="%.4f" % r2,
                                   paired_tail_minus_head_median_us="%.2f" % ds["median"] if ds else "",
                                   paired_tail_minus_head_min_us="%.2f" % ds["min"] if ds else "",
                                   paired_tail_minus_head_max_us="%.2f" % ds["max"] if ds else "",
                                   paired_rounds=len(diffs)))
    write_csv(os.path.join(OUT, "%s_slopes.csv" % name), slopes,
              ["experiment", "fs", "phase", "prefill_n", "slope_ns_per_position", "slope_min", "slope_max",
               "rounds_positive", "sign_test_p", "intercept_us", "r2", "paired_tail_minus_head_median_us",
               "paired_tail_minus_head_min_us", "paired_tail_minus_head_max_us", "paired_rounds"])
    for ph in phases:
        md.append("**%s** - mean latency per operation, us: median [IQR] (min-max)\n" % PHASE_LABEL[ph])
        md.append("| FS | N | " + " | ".join("%s" % t for t in targets) + " | tail - head (paired, median) |")
        md.append("|---|---:|" + "---:|" * len(targets) + "---:|")
        for fs in fss:
            for n in ns:
                cells = []
                for t in targets:
                    pts = groups.get((fs, ph, n, t))
                    if pts:
                        s = summarize([v for _, v in pts])
                        cells.append("%s [%s-%s] (%s-%s)" % (f(s["median"]), f(s["q1"]), f(s["q3"]),
                                                             f(s["min"]), f(s["max"])))
                    else:
                        cells.append("")
                sl = [x for x in slopes if x["fs"] == fs and x["phase"] == ph and x["prefill_n"] == n]
                diff = sl[0]["paired_tail_minus_head_median_us"] if sl else ""
                md.append("| %s | {:,} | ".format(n) % FS_LABEL[fs] + " | ".join(cells) + " | %s |" % diff)
        md.append("")
    md.append("**Slope of per-trial mean latency on the targets' mean list position** "
              "(ns per position; one OLS slope per round; median (min-max); exact sign test)\n")
    md.append("| FS | phase | N | slope ns/position: median (min-max) | rounds > 0 | sign-test p | "
              "tail - head, paired by round: median (min-max), us |")
    md.append("|---|---|---:|---:|---:|---:|---:|")
    for r in slopes:
        md.append("| %s | %s | {:,} | %s (%s to %s) | %s | %s | %s (%s to %s) |".format(r["prefill_n"]) % (
            FS_LABEL[r["fs"]], r["phase"], r["slope_ns_per_position"], r["slope_min"], r["slope_max"],
            r["rounds_positive"], r["sign_test_p"], r["paired_tail_minus_head_median_us"],
            r["paired_tail_minus_head_min_us"], r["paired_tail_minus_head_max_us"]))
    md.append("")
    if len(ns) > 1:
        small, big = ns[0], ns[-1]
        md.append("**Same target positions, different directory size**: head targets (positions "
                  "0-%d) in a directory of %s vs. %s entries, paired by round "
                  "(us per operation; median (min-max))\n" % (k - 1, "{:,}".format(big), "{:,}".format(small)))
        md.append("| FS | phase | head, N=%s | head, N=%s | difference |" % ("{:,}".format(small), "{:,}".format(big)))
        md.append("|---|---|---:|---:|---:|")
        cross_rows = []
        for fs in fss:
            for ph in phases:
                d = sorted(v[(big, "head")] - v[(small, "head")] for (f2, p2, _, _), v in cross.items()
                           if f2 == fs and p2 == ph and (big, "head") in v and (small, "head") in v)
                a = sorted(v[(small, "head")] for (f2, p2, _, _), v in cross.items()
                           if f2 == fs and p2 == ph and (small, "head") in v)
                b = sorted(v[(big, "head")] for (f2, p2, _, _), v in cross.items()
                           if f2 == fs and p2 == ph and (big, "head") in v)
                if not d:
                    continue
                cross_rows.append(dict(experiment=name, fs=fs, phase=ph, small_n=small, big_n=big,
                                       head_small_median_us="%.3f" % quantile(a, 0.5),
                                       head_big_median_us="%.3f" % quantile(b, 0.5),
                                       diff_median_us="%.3f" % quantile(d, 0.5), diff_min_us="%.3f" % d[0],
                                       diff_max_us="%.3f" % d[-1], rounds=len(d)))
                md.append("| %s | %s | %s | %s | %s (%s to %s) |" % (
                    FS_LABEL[fs], ph, f(quantile(a, 0.5), 2), f(quantile(b, 0.5), 2),
                    f(quantile(d, 0.5), 2), f(d[0], 2), f(d[-1], 2)))
        write_csv(os.path.join(OUT, "%s_head_by_size.csv" % name), cross_rows,
                  ["experiment", "fs", "phase", "small_n", "big_n", "head_small_median_us",
                   "head_big_median_us", "diff_median_us", "diff_min_us", "diff_max_us", "rounds"])
        md.append("")
    md.append(exclusions_md(bad))
    with open(os.path.join(OUT, "%s_summary.md" % name), "w") as fh:
        fh.write("\n".join(md) + "\n")
    print("\n".join(md))
    for n in ns:
        if len({kk[3] for kk in groups if kk[2] == n}) < 2:
            continue      # a single target group: nothing to plot against position
        panels = []
        for ph in phases:
            series = {}
            for fs in fss:
                pts = collections.defaultdict(list)
                for t in targets:
                    for pos, v in groups.get((fs, ph, n, t), []):
                        pts[pos].append(v)
                series[FS_LABEL[fs]] = sorted(pts.items())
            panels.append({"title": PHASE_LABEL[ph], "series": series})
        style = [(FS_LABEL[x], FS_SLOT[x]) for x in fss]
        svgplot.small_multiples(
            os.path.join(OUT, "%s_N%d_latency_vs_position.svg" % (name, n)), panels, style,
            xlabel="position of the target files in GrayFS's directory list (head = 0)",
            ylabel="mean latency per operation (us)",
            title="Latency vs. target position, directory of %s files" % "{:,}".format(n),
            subtitle="Head, middle, and tail targets in the same directory. Dots: trials; line: median.")


def followup_decoy(name="followup_decoy"):
    """Same total number of files, different directory: N files either in the
    timed directory itself (same) or in a sibling directory (decoy)."""
    rows = load("%s_results.csv" % name)
    if not rows:
        print("no %s data" % name)
        return
    ok, bad = split_ok(rows)
    conds = []
    groups = collections.defaultdict(list)
    by_round = collections.defaultdict(dict)
    for r in ok:
        cond = "%s-N%s" % (r["layout"], r["prefill_n"])
        if cond not in conds:
            conds.append(cond)
        groups[(r["fs"], r["phase"], cond)].append(float(r["mean_us"]))
        by_round[(r["fs"], r["phase"], r["session"], r["round"])][cond] = float(r["mean_us"])
    order = sorted(conds, key=lambda c: (int(c.split("-N")[1]), c.startswith("same")))
    label = {c: ("%s files in a sibling dir" % "{:,}".format(int(c.split("-N")[1])) if c.startswith("decoy")
                 else "%s files in the timed dir" % "{:,}".format(int(c.split("-N")[1]))) for c in order}
    fss = [x for x in FS_ORDER if any(k[0] == x for k in groups)]
    phases = [p for p in PHASES if any(k[1] == p for k in groups)]
    out = []
    for fs in fss:
        for ph in phases:
            for c in order:
                v = groups.get((fs, ph, c))
                if not v:
                    continue
                st = summarize(v)
                out.append(dict(experiment=name, fs=fs, phase=ph, condition=c, trials=st["n"],
                                median_us="%.3f" % st["median"], q1_us="%.3f" % st["q1"],
                                q3_us="%.3f" % st["q3"], min_us="%.3f" % st["min"],
                                max_us="%.3f" % st["max"], cv_pct="%.2f" % st["cv_pct"]))
    write_csv(os.path.join(OUT, "%s_summary.csv" % name), out,
              ["experiment", "fs", "phase", "condition", "trials", "median_us", "q1_us", "q3_us",
               "min_us", "max_us", "cv_pct"])
    # paired differences within each round
    same0 = [c for c in order if c == "same-N0"]
    decoys = [c for c in order if c.startswith("decoy")]
    diffs = []
    for fs in fss:
        for ph in phases:
            for d in decoys:
                n = d.split("-N")[1]
                same = "same-N%s" % n
                a, b, c = [], [], []
                for (f2, p2, _, _), v in by_round.items():
                    if f2 != fs or p2 != ph or d not in v:
                        continue
                    if same0 and same0[0] in v:
                        a.append(v[d] - v[same0[0]])
                    if same in v:
                        b.append(v[same] - v[d])
                    if same0 and same0[0] in v and same in v:
                        c.append(v[same] - v[same0[0]])
                sa, sb, sc = sorted(a), sorted(b), sorted(c)
                diffs.append(dict(experiment=name, fs=fs, phase=ph, decoy=d,
                                  same_minus_empty_median_us="%.3f" % quantile(sc, 0.5) if sc else "",
                                  same_minus_empty_min_us="%.3f" % sc[0] if sc else "",
                                  same_minus_empty_max_us="%.3f" % sc[-1] if sc else "",
                                  decoy_minus_empty_median_us="%.3f" % quantile(sa, 0.5) if sa else "",
                                  decoy_minus_empty_min_us="%.3f" % sa[0] if sa else "",
                                  decoy_minus_empty_max_us="%.3f" % sa[-1] if sa else "",
                                  same_minus_decoy_median_us="%.3f" % quantile(sb, 0.5) if sb else "",
                                  same_minus_decoy_min_us="%.3f" % sb[0] if sb else "",
                                  same_minus_decoy_max_us="%.3f" % sb[-1] if sb else "",
                                  rounds=min(len(sa), len(sb)) if sa and sb else max(len(sa), len(sb))))
    write_csv(os.path.join(OUT, "%s_differences.csv" % name), diffs,
              ["experiment", "fs", "phase", "decoy", "decoy_minus_empty_median_us", "decoy_minus_empty_min_us",
               "decoy_minus_empty_max_us", "same_minus_empty_median_us", "same_minus_empty_min_us",
               "same_minus_empty_max_us", "same_minus_decoy_median_us", "same_minus_decoy_min_us",
               "same_minus_decoy_max_us", "rounds"])
    md = []
    for ph in phases:
        md.append("**%s**: mean latency per operation, us: median [IQR] (min-max)\n" % PHASE_LABEL[ph])
        md.append("| FS | " + " | ".join(label[c] for c in order) + " |")
        md.append("|---|" + "---:|" * len(order))
        for fs in fss:
            cells = []
            for c in order:
                v = groups.get((fs, ph, c))
                if v:
                    st = summarize(v)
                    cells.append("%s [%s-%s] (%s-%s)" % (f(st["median"]), f(st["q1"]), f(st["q3"]),
                                                         f(st["min"]), f(st["max"])))
                else:
                    cells.append("")
            md.append("| %s | " % FS_LABEL[fs] + " | ".join(cells) + " |")
        md.append("")
    md.append("**Paired differences within each round** (us per operation; median (min-max))\n")
    md.append("| FS | phase | decoy - empty directory | same directory - empty directory "
              "| same directory - decoy | rounds |")
    md.append("|---|---|---:|---:|---:|---:|")
    for d in diffs:
        md.append("| %s | %s | %s (%s to %s) | %s (%s to %s) | %s (%s to %s) | %s |" % (
            FS_LABEL[d["fs"]], d["phase"], d["decoy_minus_empty_median_us"], d["decoy_minus_empty_min_us"],
            d["decoy_minus_empty_max_us"], d["same_minus_empty_median_us"], d["same_minus_empty_min_us"],
            d["same_minus_empty_max_us"], d["same_minus_decoy_median_us"], d["same_minus_decoy_min_us"],
            d["same_minus_decoy_max_us"], d["rounds"]))
    md.append("")
    md.append(exclusions_md(bad))
    with open(os.path.join(OUT, "%s_summary.md" % name), "w") as fh:
        fh.write("\n".join(md) + "\n")
    print("\n".join(md))
    panels = []
    for ph in phases:
        series = {}
        for fs in fss:
            series[FS_LABEL[fs]] = [(i, groups[(fs, ph, c)]) for i, c in enumerate(order)
                                    if (fs, ph, c) in groups]
        panels.append({"title": PHASE_LABEL[ph], "series": series})
    short = {c: ("%sK in sibling" % (int(c.split("-N")[1]) // 1000) if c.startswith("decoy")
                 else ("empty" if c == "same-N0" else "%sK in dir" % (int(c.split("-N")[1]) // 1000)))
             for c in order}
    svgplot.small_multiples(
        os.path.join(OUT, "%s_latency.svg" % name), panels, [(FS_LABEL[x], FS_SLOT[x]) for x in fss],
        xlabel="where the existing files are (timed directory empty / files in a sibling directory / "
               "files in the timed directory)",
        ylabel="mean latency per operation (us, log scale)",
        title="Latency by where the existing files are kept",
        subtitle="No other files; 16,000 files in a sibling directory; 16,000 files in the timed "
                 "directory. Dots: trials; line: median.",
        ylog=True, x_tick_values=list(range(len(order))), x_tick_labels=[short[c] for c in order])


def _by_round(rows, keyf):
    """{(fs, phase, session, round): {condition: mean_us}} for the ok, non-burn-in rows."""
    d = collections.defaultdict(dict)
    for r in rows:
        d[(r["fs"], r["phase"], r["session"], r["round"])][keyf(r)] = float(r["mean_us"])
    return d


def _paired(by_round, fs, ph, a, b):
    """Sorted per-round differences a - b (rounds that ran both)."""
    return sorted(v[a] - v[b] for (f2, p2, _, _), v in by_round.items()
                  if f2 == fs and p2 == ph and a in v and b in v)


def decisions():
    """Apply the decision rules that write-up.md recorded (2026-12-09 20:26 EST)
    before either follow-up ran.  Reference values come from the initial
    experiment's medians, computed here rather than copied."""
    init_ok, _ = split_ok(load("initial_results.csv"))
    imed = collections.defaultdict(list)
    for r in init_ok:
        imed[(r["fs"], r["phase"], int(r["prefill_n"]))].append(float(r["mean_us"]))
    imed = {k: med(v) for k, v in imed.items()}
    rows, md = [], []

    dec = load("followup_decoy_results.csv")
    if dec:
        ok, _ = split_ok(dec)
        br = _by_round(ok, lambda r: "%s-N%s" % (r["layout"], r["prefill_n"]))
        md.append("**Follow-up 1 (decoy directory): decision rule.** share = median(decoy - empty) / "
                  "median(same directory - empty), all differences paired by round. H1 (list scan) if "
                  "share < 10%; H2 (total size) if share > 50%; mixed otherwise. Controls: each condition "
                  "within about 5% of the empty directory.\n")
        md.append("| FS | phase | empty, us | decoy - empty, us | same - empty, us | initial N=16,000 - N=0, us "
                  "| decoy vs. empty | same vs. empty | share | outcome |")
        md.append("|---|---|---:|---:|---:|---:|---:|---:|---:|---|")
        for fs in FS_ORDER:
            for ph in PHASES:
                empty = sorted(v["same-N0"] for (f2, p2, _, _), v in br.items()
                               if f2 == fs and p2 == ph and "same-N0" in v)
                d1 = _paired(br, fs, ph, "decoy-N16000", "same-N0")
                d2 = _paired(br, fs, ph, "same-N16000", "same-N0")
                if not (empty and d1 and d2):
                    continue
                e, m1, m2 = med(empty), med(d1), med(d2)
                ref = imed[(fs, ph, 16000)] - imed[(fs, ph, 0)]
                share = m1 / m2 if fs == "grayfs" else None
                if fs == "grayfs":
                    outcome = "H1 supported" if share < 0.10 else ("H2 supported" if share > 0.50 else "mixed")
                else:
                    worst = max(abs(m1), abs(m2)) / e
                    outcome = "as predicted (both within 5%)" if worst <= 0.05 else \
                        "outside 5%% (largest change %+.1f%%)" % (100 * (m2 if abs(m2) >= abs(m1) else m1) / e)
                rows.append(dict(followup="decoy", fs=fs, phase=ph, empty_us="%.3f" % e,
                                 decoy_minus_empty_us="%.3f" % m1, same_minus_empty_us="%.3f" % m2,
                                 initial_16000_minus_0_us="%.3f" % ref,
                                 decoy_vs_empty_pct="%.2f" % (100 * m1 / e),
                                 same_vs_empty_pct="%.2f" % (100 * m2 / e),
                                 share_pct="%.2f" % (100 * share) if share is not None else "",
                                 outcome=outcome))
                md.append("| %s | %s | %s | %s | %s | %s | %+.1f%% | %+.1f%% | %s | %s |" % (
                    FS_LABEL[fs], ph, f(e, 2), f(m1, 2), f(m2, 2), f(ref, 2), 100 * m1 / e, 100 * m2 / e,
                    ("%.1f%%" % (100 * share)) if share is not None else "-", outcome))
        md.append("")

    pos = load("followup_position_results.csv")
    if pos:
        ok, _ = split_ok(pos)
        br = _by_round(ok, lambda r: (int(r["prefill_n"]), r["target"]))
        md.append("**Follow-up 2 (target position): decision rule.** control = head targets in a 4,000-entry "
                  "directory; threshold = half of the initial experiment's median(N=12,000) - median(N=0). "
                  "H1 (position) if |head(16,000) - control| <= 15% of control and tail - head >= threshold; "
                  "H3 (whole list) if head(16,000) - control > threshold. Controls: |tail - head| < 5% of head. "
                  "All differences paired by round.\n")
        md.append("| FS | phase | control, us | head(16,000) - control, us | tail - head, us | threshold, us "
                  "| middle vs. initial N=6,000 | tail vs. initial N=12,000 | outcome |")
        md.append("|---|---|---:|---:|---:|---:|---:|---:|---|")
        for fs in FS_ORDER:
            for ph in ("read", "unlink"):
                ctrl = sorted(v[(4000, "head")] for (f2, p2, _, _), v in br.items()
                              if f2 == fs and p2 == ph and (4000, "head") in v)
                dh = _paired(br, fs, ph, (16000, "head"), (4000, "head"))
                dt = _paired(br, fs, ph, (16000, "tail"), (16000, "head"))
                if not (ctrl and dh and dt):
                    continue
                c, mh, mt = med(ctrl), med(dh), med(dt)
                head = med(sorted(v[(16000, "head")] for (f2, p2, _, _), v in br.items()
                                  if f2 == fs and p2 == ph and (16000, "head") in v))
                mid = med(sorted(v[(16000, "middle")] for (f2, p2, _, _), v in br.items()
                                 if f2 == fs and p2 == ph and (16000, "middle") in v))
                tail = med(sorted(v[(16000, "tail")] for (f2, p2, _, _), v in br.items()
                                  if f2 == fs and p2 == ph and (16000, "tail") in v))
                thr = 0.5 * (imed[(fs, ph, 12000)] - imed[(fs, ph, 0)])
                mid_pct = 100 * (mid / imed[(fs, ph, 6000)] - 1)
                tail_pct = 100 * (tail / imed[(fs, ph, 12000)] - 1)
                if fs == "grayfs":
                    if abs(mh) <= 0.15 * c and mt >= thr:
                        outcome = "H1 supported"
                    elif mh > thr:
                        outcome = "H3 supported"
                    else:
                        outcome = "neither rule met"
                else:
                    outcome = "as predicted (|tail - head| < 5%% of head: %.1f%%)" % (100 * abs(mt) / head) \
                        if abs(mt) < 0.05 * head else "outside 5%% (%.1f%% of head)" % (100 * abs(mt) / head)
                rows.append(dict(followup="position", fs=fs, phase=ph, control_us="%.3f" % c,
                                 head16000_minus_control_us="%.3f" % mh,
                                 head16000_vs_control_pct="%.2f" % (100 * mh / c),
                                 tail_minus_head_us="%.3f" % mt, threshold_us="%.3f" % thr,
                                 middle_vs_initial6000_pct="%.2f" % mid_pct,
                                 tail_vs_initial12000_pct="%.2f" % tail_pct, outcome=outcome))
                md.append("| %s | %s | %s | %s (%+.1f%%) | %s | %s | %+.1f%% | %+.1f%% | %s |" % (
                    FS_LABEL[fs], ph, f(c, 2), f(mh, 2), 100 * mh / c, f(mt, 2), f(thr, 2) if fs == "grayfs"
                    else "-", mid_pct, tail_pct, outcome))
        md.append("")
    if not md:
        print("no follow-up data")
        return
    write_csv(os.path.join(OUT, "followup_decisions.csv"), rows,
              ["followup", "fs", "phase", "empty_us", "decoy_minus_empty_us", "same_minus_empty_us",
               "initial_16000_minus_0_us", "decoy_vs_empty_pct", "same_vs_empty_pct", "share_pct",
               "control_us", "head16000_minus_control_us", "head16000_vs_control_pct", "tail_minus_head_us",
               "threshold_us", "middle_vs_initial6000_pct", "tail_vs_initial12000_pct", "outcome"])
    with open(os.path.join(OUT, "followup_decisions.md"), "w") as fh:
        fh.write("\n".join(md) + "\n")
    print("\n".join(md))

# ------------------------------------------------------- write-up tables
def _fl(v):
    """Latency in us to about three significant figures, rounded once."""
    a = abs(v)
    if a >= 100:
        return "{:,.0f}".format(v)
    return "%.1f" % v if a >= 10 else "%.2f" % v


def _fd(v):
    """Signed difference in us, rounded once."""
    a = abs(v)
    if a >= 100:
        return "%+.0f" % v
    return "%+.1f" % v if a >= 10 else "%+.2f" % v


def _fp(v):
    return "0.0%" if abs(v) < 0.05 else "%+.1f%%" % v


def _fs(v):
    return "0.0%" if abs(v) < 0.05 else "%.1f%%" % v


def _cell(vals):
    st = summarize(vals)
    return "%s [%s–%s] (%s–%s)" % (_fl(st["median"]), _fl(st["q1"]), _fl(st["q3"]),
                                            _fl(st["min"]), _fl(st["max"]))


def _dcell(d):
    return "%s (%s to %s)" % (_fd(med(d)), _fd(d[0]), _fd(d[-1]))


# Initial-experiment runs during which the AI assistant was editing files and
# testing analysis code on the same machine (00:55:43-01:00:20 UTC on
# 2026-12-10): rounds 1 and 2 of the published session (round 0 is the burn-in
# and is never summarized). Used only for a sensitivity check.
ASSISTANT_ACTIVE = {("20261210T005530Z", "1"), ("20261210T005530Z", "2")}


def writeup_tables():
    """Tables 4-8 of write-up.md and the other numbers its text quotes,
    computed from the raw CSVs and rounded once, so that every number in the
    write-up can be traced to a generated file
    (benchmark/results/writeup_tables.md). Rounds are identified by
    (session, round), so several sessions are pooled as in the other
    summaries."""
    init_ok, _ = split_ok(load("initial_results.csv"))
    if not init_ok:
        print("no initial data")
        return
    md = ["# Numbers quoted in write-up.md",
          "",
          "Generated by `python3 benchmark/analyze.py writeup` from the raw CSVs in `data/`. "
          "Every value is rounded once, from the raw trial values.",
          ""]
    P = collections.defaultdict(dict)       # (fs, phase, N) -> {(session, round): phase mean}
    for r in init_ok:
        P[(r["fs"], r["phase"], int(r["prefill_n"]))][(r["session"], r["round"])] = float(r["mean_us"])
    multi = len({r["session"] for r in init_ok}) > 1
    imed = {k: med(list(v.values())) for k, v in P.items()}
    ns = sorted({k[2] for k in P})

    def slopes(keep=lambda r: True):
        """Per-round OLS slopes (ns/entry) per (fs, phase); the number of
        complete rounds; and, for every round missing some N, (session,
        round, missing N values, slope or None if fewer than two N are
        left)."""
        T = collections.defaultdict(dict)
        for r in init_ok:
            if keep(r):
                T[(r["fs"], r["phase"], r["session"], r["round"])][int(r["prefill_n"])] = float(r["mean_us"])
        every = {(r["fs"], r["phase"], r["session"], r["round"]) for r in init_ok}
        out, full, part = collections.defaultdict(list), collections.Counter(), collections.defaultdict(list)
        for (fs, ph, se, rd) in sorted(every, key=lambda k: (k[0], k[1], k[2], int(k[3]))):
            pts = T.get((fs, ph, se, rd), {})
            sl = None
            if len(pts) >= 2:
                xs = sorted(pts)
                sl = ols(xs, [pts[x] for x in xs])[0] * 1000.0
                out[(fs, ph)].append(sl)
            if sl is not None and len(pts) == len(ns):
                full[(fs, ph)] += 1
            elif len(pts) != len(ns):
                part[(fs, ph)].append((se, rd, [n for n in ns if n not in pts], sl))
        return {k: sorted(v) for k, v in out.items()}, full, part

    # Table 4
    S, _, _ = slopes()
    md += ["## Table 4. Growth with N (initial experiment)", "",
           "| FS | phase | slope, ns/entry: median (min–max) | rounds with slope > 0 | sign test p "
           "| change N = 0 → 16,000 |",
           "|---|---|---:|---:|---:|---:|"]
    for fs in FS_ORDER:
        for ph in PHASES:
            s = S.get((fs, ph))
            if not s:
                continue
            d = 2 if fs == "grayfs" else 3
            k = sum(1 for v in s if v > 0)
            a, b = imed[(fs, ph, ns[0])], imed[(fs, ph, ns[-1])]
            ch = "×%.1f" % (b / a) if fs == "grayfs" else _fp(100 * (b / a - 1))
            md.append("| %s | %s | %.*f (%.*f to %.*f) | %d/%d | %.3f | %s |" % (
                FS_LABEL[fs], ph, d, med(s), d, s[0], d, s[-1], k, len(s), sign_test_p(k, len(s)), ch))
    md.append("")

    # Sensitivity checks on the initial slopes
    md += ["## Initial experiment: sensitivity checks", "",
           "Median per-round slope (ns/entry) with all rounds; without flagged phases (complete and "
           "partial rounds left); without rounds 1 and 2 of session 20261210T005530Z (the runs during "
           "which the AI assistant was editing files and testing analysis code on the same machine, "
           "00:55:43-01:00:20 UTC); and the largest change of any median latency (over all N) when "
           "those rounds are left out (n/a if they are not in the data).", "",
           "| FS | phase | all rounds | without flagged phases: median (min–max) | complete / partial "
           "rounds left | without rounds 1–2 | largest median change without rounds 1–2 |",
           "|---|---|---:|---:|---:|---:|---:|"]
    Sc, full, part = slopes(lambda r: not flagged(r))
    act = lambda r: (r["session"], r["round"]) in ASSISTANT_ACTIVE
    has_act = any(act(r) for r in init_ok)
    Sr, _, _ = slopes(lambda r: not act(r))
    for fs in FS_ORDER:
        for ph in PHASES:
            s = S.get((fs, ph))
            if not s:
                continue
            d = 2 if fs == "grayfs" else 3
            c = Sc.get((fs, ph), [])
            rest = [[v for k, v in P[(fs, ph, n)].items() if k not in ASSISTANT_ACTIVE] for n in ns]
            worst = max((abs(med(v) / imed[(fs, ph, n)] - 1) for n, v in zip(ns, rest) if v), default=None)
            sr = Sr.get((fs, ph))
            md.append("| %s | %s | %.*f | %s | %d / %d | %s | %s |" % (
                FS_LABEL[fs], ph, d, med(s),
                ("%.*f (%.*f to %.*f)" % (d, med(c), d, c[0], d, c[-1])) if c else "none",
                full[(fs, ph)], len(c) - full[(fs, ph)],
                ("%.*f" % (d, med(sr))) if (has_act and sr) else "n/a",
                ("%.2f%%" % (100 * worst)) if (has_act and worst is not None) else "n/a"))
    md += ["", "GrayFS rounds that keep only some values of N once flagged phases are removed "
           "(slope of what is left, ns/entry; a round with fewer than two N left has no slope and "
           "is not counted in the table):", ""]
    for ph in PHASES:
        pr = part.get(("grayfs", ph), [])
        md.append("* %s: %s" % (ph, "; ".join(
            "%sround %s without N = %s: %s" % ("session %s " % se if multi else "", rd,
                                               ", ".join("{:,}".format(n) for n in miss),
                                               "%.2f" % sl if sl is not None else "no slope")
            for se, rd, miss, sl in pr) if pr else "none"))
    md.append("")

    # Within-phase tenths
    bins = [r for r in load("initial_bins.csv") if r.get("round") != "0"]
    okkeys = {(r["session"], r["seq"]) for r in init_ok}
    B = collections.defaultdict(dict)       # (fs, phase, N, bin) -> {(session, round): mean}
    for r in bins:
        if (r["session"], r["seq"]) in okkeys:
            B[(r["fs"], r["phase"], int(r["prefill_n"]), int(r["bin"]))][(r["session"], r["round"])] = \
                float(r["mean_us"])
    if B and 0 in ns and all(B.get((fs, ph, 0, 0)) for fs in ("grayfs", "tmpfs") for ph in PHASES):
        md += ["## First tenth of the N = 0 phases (initial experiment)", "",
               "First tenth: the first 400 operations (directory size 0–399 for create, list positions "
               "0–399 for read). Ratios are paired by round: median (min–max).", "",
               "| phase | GrayFS first tenth, us | tmpfs first tenth, us | GrayFS / tmpfs first tenth | "
               "tmpfs whole-phase median, us | GrayFS first tenth / tmpfs whole phase |",
               "|---|---:|---:|---:|---:|---:|"]
        for ph in PHASES:
            g, t, tp = B[("grayfs", ph, 0, 0)], B[("tmpfs", ph, 0, 0)], P[("tmpfs", ph, 0)]
            r1 = sorted(g[k] / t[k] for k in g if k in t)
            r2 = sorted(g[k] / tp[k] for k in g if k in tp)
            md.append("| %s | %.2f | %.2f | %.2f (%.2f–%.2f) | %.2f | %.2f (%.2f–%.2f) |" % (
                ph, med(list(g.values())), med(list(t.values())), med(r1), r1[0], r1[-1],
                med(list(tp.values())), med(r2), r2[0], r2[-1]))
        md += ["", "tmpfs create, N = 0, median of each tenth (us): " + ", ".join(
            "%.2f" % med(list(B[("tmpfs", "create", 0, b)].values())) for b in range(10)), ""]
        md += ["## Overlapping tenths (initial experiment, GrayFS)", "",
               "Tenth j of the phase at N + 2,000 covers the same directory sizes (create) or list "
               "positions (read) as tenth j + 5 of the phase at N. Difference of the medians, in %.", "",
               "| phase | N + 2,000 vs. N | tenth 1 | tenth 2 | tenth 3 | tenth 4 | tenth 5 |",
               "|---|---|---:|---:|---:|---:|---:|"]
        for ph in ("create", "read"):
            for n in ns:
                if n + 2000 not in ns:
                    continue
                cells = []
                for j in range(5):
                    a = B.get(("grayfs", ph, n + 2000, j))
                    b = B.get(("grayfs", ph, n, j + 5))
                    cells.append("%+.1f" % (100 * (med(list(a.values())) / med(list(b.values())) - 1))
                                 if a and b else "")
                md.append("| %s | {:,} vs. {:,} | %s |".format(n + 2000, n) % (ph, " | ".join(cells)))
        md += ["", "GrayFS unlink (not plotted in Figure 3): median of each tenth (us), and the largest "
               "deviation of any tenth from the phase median:", "",
               "| N | " + " | ".join("tenth %d" % (b + 1) for b in range(10)) + " | largest deviation |",
               "|---:|" + "---:|" * 11]
        for n in ns:
            tenths = [med(list(B[("grayfs", "unlink", n, b)].values())) for b in range(10)]
            m = imed[("grayfs", "unlink", n)]
            md.append("| {:,} | %s | %.1f%% |".format(n) % (
                " | ".join(_fl(v) for v in tenths), 100 * max(abs(v / m - 1) for v in tenths)))
        md.append("")
        # Matched-position version of the post-hoc scan model (E1)
        xs = list(ns)
        b0 = {ph: ols(xs, [med(list(B[("grayfs", ph, n, 0)].values())) for n in xs])[0] * 1000.0
              for ph in PHASES}
        pm = {ph: med(S[("grayfs", ph)]) for ph in PHASES}
        md += ["## Scan model (E1) with phase means and with matched positions", "",
               "s = read slope / 3 (name-comparing scan, ns per node); p = unlink slope − 2s "
               "(pointer-only walk); predicted create slope = 4s + p. Phase means average list "
               "positions N to N + 3,999 for create and read, but unlink always works at position N. "
               "The first-tenth version uses only the first 400 operations of every phase: list "
               "positions N to N + 399 for create and read (unlink works at position N in every "
               "tenth), with each slope an OLS fit over N of the first-tenth medians. "
               "Predicted / measured compares with the create slope in the same row.", "",
               "| slopes from | create | read | unlink | s | p | predicted create | predicted / measured |",
               "|---|---:|---:|---:|---:|---:|---:|---:|"]
        for lab, v in (("phase means (median per-round slope)", pm), ("first tenths of all three phases", b0)):
            s_ = v["read"] / 3.0
            p_ = v["unlink"] - 2 * s_
            pc = 4 * s_ + p_
            md.append("| %s | %.2f | %.2f | %.2f | %.2f | %.2f | %.2f | %.1f%% |" % (
                lab, v["create"], v["read"], v["unlink"], s_, p_, pc, 100 * pc / v["create"]))
        md.append("")

    rss0 = collections.defaultdict(list)
    thp = []
    for r in init_ok:
        if r["fs"] == "grayfs":
            if r["phase"] == "create":
                rss0[int(r["prefill_n"])].append(num(r, "daemon_rss_kb_phase_start"))
            thp += [num(r, "daemon_anonhuge_kb_phase_start"), num(r, "daemon_anonhuge_kb")]
    if rss0:
        md += ["## GrayFS daemon memory at the start of the create phase (initial experiment)", "",
               ", ".join("N = {:,}: %.1f MiB".format(n) % (med(rss0[n]) / 1024.0) for n in sorted(rss0)),
               "", "Largest transparent-huge-page use in any GrayFS phase (start or after the run): "
               "%.0f KiB." % max(thp), ""]

    # Follow-up 1
    dec_ok, _ = split_ok(load("followup_decoy_results.csv"))
    if dec_ok:
        cond = lambda r: "%s-N%s" % (r["layout"], r["prefill_n"])
        conds = [("same-N0", "timed directory empty, no other files"),
                 ("decoy-N16000", "16,000 files in a sibling directory"),
                 ("same-N16000", "16,000 files in the timed directory")]
        G = collections.defaultdict(list)
        for r in dec_ok:
            G[(r["fs"], r["phase"], cond(r))].append(float(r["mean_us"]))
        br = _by_round(dec_ok, cond)
        md += ["## Table 5. Follow-up 1", "",
               "| FS | phase | " + " | ".join(c[1] for c in conds) + " |", "|---|---|---:|---:|---:|"]
        for fs in FS_ORDER:
            for ph in PHASES:
                if all((fs, ph, c[0]) in G for c in conds):
                    md.append("| %s | %s | %s |" % (FS_LABEL[fs], ph, " | ".join(_cell(G[(fs, ph, c[0])])
                                                                             for c in conds)))
        md += ["", "## Table 6. Follow-up 1, paired differences", "",
               "| FS | phase | decoy − empty | same directory − empty | initial experiment, N = 16,000 "
               "− N = 0 (difference of medians) | share | outcome |",
               "|---|---|---:|---:|---:|---:|---|"]
        signs = []
        for fs in FS_ORDER:
            for ph in PHASES:
                d1 = _paired(br, fs, ph, "decoy-N16000", "same-N0")
                d2 = _paired(br, fs, ph, "same-N16000", "same-N0")
                if not (d1 and d2):
                    continue
                e = med(G[(fs, ph, "same-N0")])
                ref = imed[(fs, ph, 16000)] - imed[(fs, ph, 0)]
                if fs == "grayfs":
                    share = med(d1) / med(d2)
                    out = "H1 supported" if share < 0.10 else ("H2 supported" if share > 0.50 else "mixed")
                    md.append("| %s | %s | %s | %s | %s | %s | %s |" % (
                        FS_LABEL[fs], ph, _dcell(d1), _dcell(d2), _fd(ref), _fs(100 * share), out))
                    signs.append("%s: decoy − empty > 0 in %d of %d rounds" % (
                        ph, sum(1 for v in d1 if v > 0), len(d1)))
                else:
                    md.append("| %s | %s | %s | %s | %s | – | control: %s / %s of empty |" % (
                        FS_LABEL[fs], ph, _dcell(d1), _dcell(d2), _fd(ref),
                        _fp(100 * med(d1) / e), _fp(100 * med(d2) / e)))
        md += ["", "GrayFS: " + "; ".join(signs) + ".", ""]
        md += _flag_lines("Follow-up 1", dec_ok)
        # decision quantities without flagged phases
        brc = _by_round([r for r in dec_ok if not flagged(r)], cond)
        md += ["Without flagged phases (rounds in which both conditions are unflagged):", ""]
        for ph in PHASES:
            d1 = _paired(brc, "grayfs", ph, "decoy-N16000", "same-N0")
            d2 = _paired(brc, "grayfs", ph, "same-N16000", "same-N0")
            if d1 and d2:
                md.append("* GrayFS %s: share %s (%d and %d rounds)" % (
                    ph, _fs(100 * med(d1) / med(d2)), len(d1), len(d2)))
        md.append("")

    # Follow-up 2
    pos_ok, _ = split_ok(load("followup_position_results.csv"))
    if pos_ok:
        cond = lambda r: (int(r["prefill_n"]), r["target"])
        conds = [((4000, "head"), "control: head of a 4,000-entry directory"),
                 ((16000, "head"), "head of a 16,000-entry directory"),
                 ((16000, "middle"), "middle"), ((16000, "tail"), "tail")]
        G = collections.defaultdict(list)
        for r in pos_ok:
            G[(r["fs"], r["phase"], cond(r))].append(float(r["mean_us"]))
        br = _by_round(pos_ok, cond)
        md += ["## Table 7. Follow-up 2", "",
               "| FS | phase | " + " | ".join(c[1] for c in conds) + " |", "|---|---|---:|---:|---:|---:|"]
        for fs in FS_ORDER:
            for ph in ("read", "unlink"):
                if all((fs, ph, c[0]) in G for c in conds):
                    md.append("| %s | %s | %s |" % (FS_LABEL[fs], ph, " | ".join(_cell(G[(fs, ph, c[0])])
                                                                             for c in conds)))
        md += ["", "## Table 8. Follow-up 2, paired differences", "",
               "| FS | phase | head(16,000) − control | tail − head | threshold | middle, tail vs. "
               "initial phases at the same positions | outcome |",
               "|---|---|---:|---:|---:|---:|---|"]
        signs = []
        for fs in FS_ORDER:
            for ph in ("read", "unlink"):
                dh = _paired(br, fs, ph, (16000, "head"), (4000, "head"))
                dt = _paired(br, fs, ph, (16000, "tail"), (16000, "head"))
                if not (dh and dt):
                    continue
                c = med(G[(fs, ph, (4000, "head"))])
                head = med(G[(fs, ph, (16000, "head"))])
                mid = med(G[(fs, ph, (16000, "middle"))])
                tail = med(G[(fs, ph, (16000, "tail"))])
                if fs == "grayfs":
                    thr = 0.5 * (imed[(fs, ph, 12000)] - imed[(fs, ph, 0)])
                    if abs(med(dh)) <= 0.15 * c and med(dt) >= thr:
                        out = "H1 supported"
                    elif med(dh) > thr:
                        out = "H3 supported"
                    else:
                        out = "neither rule met"
                    md.append("| %s | %s | %s | %s | %.0f | %s, %s | %s |" % (
                        FS_LABEL[fs], ph, _dcell(dh), _dcell(dt), thr,
                        _fp(100 * (mid / imed[(fs, ph, 6000)] - 1)),
                        _fp(100 * (tail / imed[(fs, ph, 12000)] - 1)), out))
                    signs.append("%s: head(16,000) − control > 0 in %d of %d rounds, %+.1f%% of the control; "
                                 "head-to-middle step %.1f ns per position, middle-to-tail %.1f" % (
                                     ph, sum(1 for v in dh if v > 0), len(dh), 100 * med(dh) / c,
                                     1000 * (mid - head) / 6000.0, 1000 * (tail - mid) / 6000.0))
                else:
                    md.append("| %s | %s | %s | %s | – | – | control: tail − head = %s of head |" % (
                        FS_LABEL[fs], ph, _dcell(dh), _dcell(dt), _fp(100 * med(dt) / head)))
        md += ["", "GrayFS: " + "; ".join(signs) + ".", ""]
        md += _flag_lines("Follow-up 2", pos_ok)
        brc = _by_round([r for r in pos_ok if not flagged(r)], cond)
        md += ["Without flagged phases (rounds in which both conditions are unflagged):", ""]
        for ph in ("read", "unlink"):
            dh = _paired(brc, "grayfs", ph, (16000, "head"), (4000, "head"))
            dt = _paired(brc, "grayfs", ph, (16000, "tail"), (16000, "head"))
            if dh and dt:
                md.append("* GrayFS %s: head(16,000) − control %s us (%d rounds), tail − head %s us "
                          "(%d rounds)" % (ph, _fd(med(dh)), len(dh), _fd(med(dt)), len(dt)))
        md.append("")

    # Load average before each run
    md += ["## 1-minute load average before each run", "",
           "| experiment | median | max | runs |", "|---|---:|---:|---:|"]
    for e in ("initial", "followup_decoy", "followup_position"):
        runs = {}
        for r in load("%s_results.csv" % e):
            if r.get("loadavg1_before") not in (None, ""):
                runs[(r["session"], r["seq"])] = float(r["loadavg1_before"])
        if runs:
            v = sorted(runs.values())
            md.append("| %s | %.2f | %.2f | %d |" % (e, med(v), v[-1], len(v)))
    md.append("")
    path = os.path.join(OUT, "writeup_tables.md")
    with open(path, "w", encoding="utf-8") as fh:   # the tables use non-ASCII symbols
        fh.write("\n".join(md) + "\n")
    print("wrote %s" % path)                        # ASCII only, so any locale can print it


def _flag_lines(title, ok):
    c = collections.Counter((r["fs"], r["phase"]) for r in ok if flagged(r))
    return ["%s, flagged phases: " % title + ", ".join(
        "%s %s %d" % (FS_LABEL[fs], ph, c[(fs, ph)]) for fs in FS_ORDER for ph in PHASES if c[(fs, ph)])
        + " (of %d phases)." % len(ok), ""]


def main():
    os.makedirs(OUT, exist_ok=True)
    what = sys.argv[1] if len(sys.argv) > 1 else "all"
    if what in ("pilot", "all"):
        pilot()
    if what in ("initial", "all"):
        initial()
        bins_figure()
    if what in ("followup", "followup_position", "all"):
        followup("followup_position")
    if what in ("followup_decoy", "all"):
        followup_decoy()
    if what in ("decisions", "all"):
        decisions()
    if what in ("writeup", "all"):
        writeup_tables()


if __name__ == "__main__":
    main()
