"""Stage A gate for units_pool (pre-registration Wortbildung, Nachtrag 5).

Usage: python pool_check.py <v2_dir> <gate_on_dir> <t2_b_dir> <A2_dir>
v2_dir holds s200, s201, s202 and L0.
"""
import csv, math, os, statistics as st, sys

v2, gate, t2b, a2 = sys.argv[1:5]
SKIP = {"seconds", "cpu", "words_recognised", "words_consolidated", "words_confirmed"}


def rows(d):
    return list(csv.DictReader(open(os.path.join(d, "learn_metrics.csv"), encoding="utf-8")))


def rise(rs, lo, hi):
    out = []
    for i in range(lo - 1, min(hi, len(rs))):
        p, c = rs[i - 1], rs[i]
        if p["state"] == "wake" and c["state"] == "wake":
            o, n = float(p["adenosine"]), float(c["adenosine"])
            out.append(-math.log((1 - n) / (1 - o)))
    return st.mean(out)


ref = st.mean(rise(rows(os.path.join(gate, "seed_%d" % s)), 301, 600) for s in range(5))
ref_t = st.mean(rise(rows(os.path.join(gate, "seed_%d" % s)), 101, 300) for s in range(5))
print("reference gate_on 301-600: %.6f (transition window 101-300: %.6f)" % (ref, ref_t))
ratios, ok_single = [], True
for s in (200, 201, 202):
    r = rows(os.path.join(v2, "s%d" % s))
    if len(r) < 600:
        print("seed %d incomplete: %d cycles" % (s, len(r))); ok_single = False; continue
    q = rise(r, 301, 600) / ref; ratios.append(q)
    ok_single &= 0.95 <= q <= 1.05
    wake_bouts, cur = [], 0
    for x in r[300:600]:
        if x["state"] == "wake": cur += 1
        elif cur: wake_bouts.append(cur); cur = 0
    print("seed %d: ratio 301-600 %.4f, transition 101-300 %.4f, sleep 301-600 %d (ref 126-127), wake bouts %s, "
          "stable gain %d, words confirmed %s" % (s, q, rise(r, 101, 300) / ref_t, sum(x["state"] == "sleep" for x in r[300:600]),
                                               wake_bouts, int(r[-1]["stable"]) - 4505, r[-1].get("words_confirmed")))
m = st.mean(ratios) if ratios else float("nan")
c1 = len(ratios) == 3 and 0.97 <= m <= 1.03
print("1. mean ratio %.4f (0.97-1.03) -> %s" % (m, "PASS" if c1 else "FAIL"))
print("2. every seed within 0.95-1.05 -> %s" % ("PASS" if ok_single and len(ratios) == 3 else "FAIL"))
rl, rb = rows(os.path.join(v2, "L0")), rows(t2b)
n = min(len(rl), len(rb), 100)
diffs = [(i + 1, k) for i in range(n) for k in rl[i] if k not in SKIP and k in rb[i] and rl[i][k] != rb[i][k]]
print("3. legacy identity, %d cycles: %d differences %s -> %s" % (n, len(diffs), diffs[:5], "PASS" if n == 100 and not diffs else "FAIL"))
cv = st.median(float(x["cpu"]) for s in (200, 201, 202) for x in rows(os.path.join(v2, "s%d" % s)))
ca = st.median(float(x["cpu"]) for x in rows(a2))
print("4. cpu median %.3f s vs A2 %.3f s, ratio %.3f (max 1.10) -> %s" % (cv, ca, cv / ca, "PASS" if cv / ca <= 1.10 else "FAIL"))
