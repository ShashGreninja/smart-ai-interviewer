"""Latency report: per-method times from harness runs, against the problem's limits, as markdown.

    python tools/latency_report.py RUN_FOLDER [RUN_FOLDER ...] [--log FILE ...] [--out doc/latency.md]

RUN_FOLDER is a harness output folder (it has latency.json). --log files are captured stderr
of those runs; their "[resources] label: {...}" lines (written by llm.log_resources) give the
RAM and VRAM figures. The table shows, per method, the number of calls, the mean and the
slowest call over all runs, and the limit.
"""

import argparse
import json
import os
import re
import sys

ORDER = ("start", "suggest", "asked", "record", "notes", "report", "rank")
_RES = re.compile(r"\[resources\] ([^:]+): (\{.*\})")


def collect(folders):
    calls, slow, total, limits, violations, names = {}, {}, {}, {}, [], []
    for folder in folders:
        with open(os.path.join(folder, "latency.json"), encoding="utf-8") as f:
            lat = json.load(f)
        names.append(os.path.basename(folder.rstrip("/\\")))
        limits = lat.get("limits") or limits
        violations += ["%s: %s" % (names[-1], v) for v in lat.get("violations") or []]
        for m, s in lat["methods"].items():
            calls[m] = calls.get(m, 0) + s["count"]
            total[m] = total.get(m, 0.0) + s["mean_seconds"] * s["count"]
            if s["max_seconds"] >= slow.get(m, (0, None))[0]:
                slow[m] = (s["max_seconds"], names[-1])
    return calls, slow, total, limits, violations, names


def resources(logs):
    out = []
    for path in logs:
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                m = _RES.search(line)
                if m:
                    try:
                        out.append((os.path.basename(path), m.group(1), json.loads(m.group(2))))
                    except ValueError:
                        pass
    return out


def render(folders, logs):
    calls, slow, total, limits, violations, names = collect(folders)
    start_limit, other_limit = limits.get("start_seconds", 600), limits.get("other_seconds", 20)
    lines = ["# Latency report", "", "%d run(s): %s." % (len(names), ", ".join(names)), "",
             "| Method | Calls | Mean (s) | Slowest (s) | Slowest in | Limit (s) | Headroom |",
             "|---|---|---|---|---|---|---|"]
    for m in [m for m in ORDER if m in calls] + sorted(m for m in calls if m not in ORDER):
        limit = start_limit if m in ("start", "rank") else other_limit
        worst, where = slow[m]
        lines.append("| `%s` | %d | %.3f | %.3f | %s | %d | %.0f%% |" % (
            m, calls[m], total[m] / calls[m], worst, where, limit, 100.0 * (1 - worst / limit)))
    lines += ["", "Limit violations: %s." % ("; ".join(violations) if violations else "none")]
    res = resources(logs)
    if res:
        peak_vram = max((r.get("vram_used_mb", 0), r.get("vram_total_mb", 0)) for _l, _n, r in res)
        peak_rss = max(r.get("peak_rss_self_mb", 0) + r.get("peak_rss_children_mb", 0) for _l, _n, r in res)
        lines += ["", "## Resources", "",
                  "Peak VRAM used: %d of %d MiB. Peak RAM (this process plus its children): %d MiB." % (
                      peak_vram[0], peak_vram[1], peak_rss), "",
                  "| Log | Point | VRAM used (MiB) | RAM self (MiB) | RAM children (MiB) |", "|---|---|---|---|---|"]
        for log, label, r in res:
            lines.append("| %s | %s | %s | %s | %s |" % (log, label, r.get("vram_used_mb", "-"),
                                                       r.get("peak_rss_self_mb", "-"), r.get("peak_rss_children_mb", "-")))
    return "\n".join(lines) + "\n"


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("runs", nargs="+")
    ap.add_argument("--log", nargs="*", default=[])
    ap.add_argument("--out")
    args = ap.parse_args(argv)
    text = render(args.runs, args.log)
    if args.out:
        with open(args.out, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
    sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
