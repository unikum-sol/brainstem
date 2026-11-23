"""Direction tests D1 to D5 for the plasticity driver (pre-registration
Audits/Plastizitaet_Antrieb_Vorabregistrierung_2026-11-18.md).

Usage: python plasticity_drive_check.py <out_dir> <label>
Reads learn_metrics.csv of every seed folder of <label>.
"""
import csv, math, os, statistics as st, sys


def ols_slope(v):
    n = len(v); xs = range(n); mx = (n - 1) / 2.0; my = sum(v) / n
    den = sum((x - mx) ** 2 for x in xs)
    return sum((x - mx) * (y - my) for x, y in zip(xs, v)) / den if den else 0.0


def corr(a, b):
    ma, mb = st.mean(a), st.mean(b)
    sa = math.sqrt(sum((x - ma) ** 2 for x in a)); sb = math.sqrt(sum((y - mb) ** 2 for y in b))
    return sum((x - ma) * (y - mb) for x, y in zip(a, b)) / (sa * sb) if sa and sb else 0.0


def check(path):
    rows = list(csv.DictReader(open(path, encoding="utf-8")))
    L = [float(r["plasticity"]) for r in rows]; ad = [float(r["adenosine"]) for r in rows]
    states = [r["state"] for r in rows]
    lbar = []; m = L[0]
    for x in L:
        m += 0.005 * (x - m); lbar.append(m)
    bouts = []; cur = []
    for i, s in enumerate(states):
        if s == "wake":
            cur.append(i)
        elif cur:
            bouts.append(cur); cur = []
    if cur:
        bouts.append(cur)
    long_bouts = [b for b in bouts if len(b) >= 3]
    slopes = [ols_slope([L[i] for i in b]) for b in long_bouts]
    falls = [L[b[0]] - L[b[-1]] for b in long_bouts]
    recov = [L[bouts[k + 1][0]] - L[bouts[k][-1]] for k in range(len(bouts) - 1)]
    wake = [i for i, s in enumerate(states) if s == "wake"]
    d3 = corr([L[i] - lbar[i] for i in wake], [ad[i] for i in wake])
    sd_dev = st.pstdev([(x - b) / 0.05 for x, b in zip(L, lbar)])
    above = sum(x > 0.85 for x in L) / len(L)
    return {
        "bouts": len(long_bouts),
        "D1": (st.median(slopes) < 0 and sum(s < 0 for s in slopes) >= 2 * len(slopes) / 3, st.median(slopes), sum(s < 0 for s in slopes)),
        "D2": (st.median(recov) > 0 if recov else False, st.median(recov) if recov else float("nan")),
        "D3": (d3 <= 0, d3),
        "D4": (st.mean(falls) >= 0.005 and sd_dev >= 0.1, st.mean(falls), sd_dev),
        "D5": (all(0.05 <= x <= 0.95 for x in L) and above < 0.05, min(L), max(L), above),
        "mean_L": st.mean(L),
    }


def main():
    out, label = sys.argv[1], sys.argv[2]
    base = os.path.join(out, label)
    res = {}
    for name in sorted(os.listdir(base)):
        p = os.path.join(base, name, "learn_metrics.csv")
        if name.startswith("seed_") and os.path.exists(p):
            res[name[5:]] = check(p)
    lines = ["## Plasticity driver, direction tests for %s" % label, "",
             "| seed | wake bouts | D1 median slope, negative bouts | D2 median recovery after sleep | D3 corr(L - Lbar, adenosine) in wake | D4 mean fall per bout, SD of (L - Lbar)/0.05 | D5 min, max, share above 0.85 | mean L |",
             "|---|---|---|---|---|---|---|---|"]
    for seed, r in res.items():
        lines.append("| %s | %d | %s %.5f, %d | %s %.4f | %s %.2f | %s %.4f, %.2f | %s %.3f, %.3f, %.3f | %.3f |" % (
            seed, r["bouts"], "ok" if r["D1"][0] else "no", r["D1"][1], r["D1"][2], "ok" if r["D2"][0] else "no", r["D2"][1],
            "ok" if r["D3"][0] else "no", r["D3"][1], "ok" if r["D4"][0] else "no", r["D4"][1], r["D4"][2],
            "ok" if r["D5"][0] else "no", r["D5"][1], r["D5"][2], r["D5"][3], r["mean_L"]))
    n = len(res)
    verdict = {
        "D1": sum(r["D1"][0] for r in res.values()) >= max(1, n - 1),
        "D2": sum(r["D2"][0] for r in res.values()) >= max(1, n - 1),
        "D3": all(r["D3"][0] for r in res.values()),
        "D4": all(r["D4"][0] for r in res.values()),
        "D5": all(r["D5"][0] for r in res.values()),
    }
    lines += ["", "Verdict: " + ", ".join("%s %s" % (k, "pass" if v else "FAIL") for k, v in verdict.items()),
              "Rules: D1 and D2 in at least 4 of 5 seeds; D3, D4 and D5 in every seed."]
    text = "\n".join(lines)
    open(os.path.join(out, "drive_%s.md" % label), "w", encoding="utf-8").write(text + "\n")
    print(text)


if __name__ == "__main__":
    main()
