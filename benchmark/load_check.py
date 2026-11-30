"""Stage A evaluation for units_load (pre-registration Wortbildung, Nachtrag 4).

Usage: python load_check.py <A1_units_load> <A2_legacy> <A3_legacy_seed0> <t2_b_dir>
"""
import csv, math, statistics, sys

a1, a2, a3, t2b = sys.argv[1:5]
SKIP = {"seconds", "cpu", "words_recognised", "words_consolidated", "words_confirmed"}


def rows(d):
    return list(csv.DictReader(open(d + "/learn_metrics.csv", encoding="utf-8")))


def rise(rs, lo, hi):
    out = []
    for i in range(max(1, lo - 1), min(hi, len(rs))):
        prev, cur = rs[i - 1], rs[i]
        if cur["state"] == "wake" and prev["state"] == "wake":
            o, n = float(prev["adenosine"]), float(cur["adenosine"])
            if o < 1 and n < 1:
                out.append(-math.log((1 - n) / (1 - o)))
    return out


r1, r2, r3, rb = rows(a1), rows(a2), rows(a3), rows(t2b)
m1, m2 = statistics.mean(rise(r1, 101, 300)), statistics.mean(rise(r2, 101, 300))
ratio = m1 / m2
print("adenosine rise per wake cycle, cycles 101-300: units_load %.5f, legacy %.5f, ratio %.3f (pass 0.95-1.05) -> %s"
      % (m1, m2, ratio, "PASS" if 0.95 <= ratio <= 1.05 else "FAIL"))
for name, rs in (("units_load", r1), ("legacy", r2)):
    print("  %s sleep cycles 1-300: %d, 101-300: %d" % (name, sum(r["state"] == "sleep" for r in rs[:300]),
                                                       sum(r["state"] == "sleep" for r in rs[100:300])))
n = min(len(r3), len(rb), 100)
diffs = [(i + 1, k) for i in range(n) for k in r3[i] if k not in SKIP and k in rb[i] and r3[i][k] != rb[i][k]]
print("legacy identity A3 vs T2 (b), %d cycles: %d differences %s -> %s" % (n, len(diffs), diffs[:5],
                                                                             "PASS" if n == 100 and not diffs else "FAIL"))
c1 = statistics.median(float(r["cpu"]) for r in r1)
c2 = statistics.median(float(r["cpu"]) for r in r2)
print("cpu median units_load %.3f s, legacy %.3f s, ratio %.3f (max 1.10) -> %s" % (c1, c2, c1 / c2,
                                                                                  "PASS" if c1 / c2 <= 1.10 else "FAIL"))
print("stable gain 300 cycles: units_load %s, legacy %s" % (int(r1[-1]["stable"]) - 4505, int(r2[-1]["stable"]) - 4505))
print("words confirmed units_load:", r1[-1].get("words_confirmed"))
