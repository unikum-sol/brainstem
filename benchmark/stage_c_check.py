"""Stage C evaluation (pre-registration Wortbildung, Nachtrag 4 to 6 and 8).

Usage: python stage_c_check.py <stage_c_dir> [variant_arm]
The folder holds the arm gate_on and the variant arm (default units_pool), each with seed_5 ... seed_12.
Verdict per measure after Piaggio et al. 2012 on the paired t-interval (95 %):
not worse if the lower bound lies above -margin, worse if the upper bound lies below -margin,
inconclusive otherwise. The bootstrap interval is only reported.
"""
import csv, json, math, os, random, re, sqlite3, statistics as st, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import benchmark as bm

out = sys.argv[1]
REF, VAR = "gate_on", (sys.argv[2] if len(sys.argv) > 2 else "units_pool")
SEEDS = [str(s) for s in range(5, 13)]
T975 = {7: 2.365}  # two-sided 95 %, df = n - 1 = 7
A, B = bm._arm(out, REF), bm._arm(out, VAR)
assert all(s in A and s in B for s in SEEDS), "missing seeds"


def summ(label, s):
    return json.load(open(os.path.join(out, label, "seed_" + s, "learn_summary.json"), encoding="utf-8"))


def rows(label, s):
    return list(csv.DictReader(open(os.path.join(out, label, "seed_" + s, "learn_metrics.csv"), encoding="utf-8")))


def value(label, arm, s, key):
    if key == "sentence_gain":
        return summ(label, s)["facts"] - 1136
    return arm[s][0][key]


print("# Stage C: %s against %s, seeds %s" % (VAR, REF, ", ".join(SEEDS)))
print()
print("| measure | margin | mean %s | mean %s | mean diff | t-95 %% | bootstrap 95 %% | %s better in | verdict |" % (REF, VAR, VAR))
print("|---|---|---|---|---|---|---|---|---|")
rng = random.Random(20261116)
verdicts = {}
for key, margin, judged in (("stable_gain", 0.05, True), ("sentence_gain", 0.15, True), ("facts", 0.05, True),
                            ("capture_rate", 0.05, True), ("relations", None, False)):
    a = [value(REF, A, s, key) for s in SEEDS]
    b = [value(VAR, B, s, key) for s in SEEDS]
    d = [y - x for x, y in zip(a, b)]
    md, sd = st.mean(d), st.stdev(d)
    half = T975[len(d) - 1] * sd / math.sqrt(len(d))
    lo, hi = md - half, md + half
    blo, bhi = bm._bootstrap_ci(d, rng)
    if judged:
        bound = -margin * abs(st.mean(a))
        v = "not worse" if lo > bound else ("worse" if hi < bound else "inconclusive")
        verdicts[key] = v
        mtxt = "%.0f %% (%.2f)" % (100 * margin, bound)
    else:
        v, mtxt = "reported", "-"
    print("| %s | %s | %.3f | %.3f | %.3f | %.3f to %.3f | %.3f to %.3f | %d of %d | %s |" % (
        key, mtxt, st.mean(a), st.mean(b), md, lo, hi, blo, bhi, sum(x > 0 for x in d), len(d), v))

print()
print("## Criteria (pass rule: all seeds but at most one; K9 in every seed)")
for label, arm in ((REF, A), (VAR, B)):
    oks = [arm[s][1] for s in SEEDS]
    print("- %s: %s" % (label, ", ".join("%s %s" % (k, bm._pass_rule(oks, k)) for k in bm.CRITERIA)))
need = [k for k in bm.CRITERIA if k not in ("K6", "K7")]
crit_ok = all(bm._pass_rule([B[s][1] for s in SEEDS], k) in ("pass", "n/a") for k in need)
print("- %s K1-K5, K8, K9: %s (K6 compared via stable_gain; K7 information only)" % (VAR, "PASS" if crit_ok else "FAIL"))

print()
print("## No forgetting (variant mean at most reference mean + max(5 %, 2))")
forget_ok = True
for key in ("stable_lost", "facts_retracted", "revisions"):
    ra = st.mean(summ(REF, s)[key] for s in SEEDS)
    rb = st.mean(summ(VAR, s)[key] for s in SEEDS)
    lim = ra + max(0.05 * ra, 2)
    ok = rb <= lim
    forget_ok &= ok
    print("- %s: %s %.2f, %s %.2f, limit %.2f -> %s" % (key, REF, ra, VAR, rb, lim, "PASS" if ok else "FAIL"))

print()
print("## Sleep (reported only, window +-2 %)")
for s in SEEDS:
    sa = sum(r["state"] == "sleep" for r in rows(REF, s))
    sb = sum(r["state"] == "sleep" for r in rows(VAR, s))
    print("- seed %s: %s %d, %s %d, ratio %.3f" % (s, REF, sa, VAR, sb, sb / sa))
ca = st.median(float(r["cpu"]) for s in SEEDS for r in rows(REF, s))
cb = st.median(float(r["cpu"]) for s in SEEDS for r in rows(VAR, s))
print("- cpu median per cycle: %s %.3f s, %s %.3f s, ratio %.3f (reported)" % (REF, ca, VAR, cb, cb / ca))

print()
print("## Provenance and words (%s)" % VAR)
prov_ok, word_seeds = True, 0
ws = re.compile(r"\s+")
for s in SEEDS:
    sm = summ(VAR, s)
    con = sqlite3.connect("file:" + os.path.join(out, VAR, "seed_" + s, "ki_memory.sqlite3").replace("\\", "/") + "?mode=ro", uri=True)
    conf = [r[0] for r in con.execute("SELECT form FROM lexical_unit_forms WHERE stage='confirmed' ORDER BY confirmed_cycle, id")]
    in_units = con.execute("SELECT COUNT(*) FROM lexical_units WHERE status='confirmed'").fetchone()[0]
    cursor = int(con.execute("SELECT value FROM phase0_lexical_state WHERE key='cursor_chunk_id'").fetchone()[0])
    words = set()
    for (t,) in con.execute("SELECT text FROM chunks WHERE id<=?", (cursor,)):
        for w in ws.split(t or ""):
            w = w.strip(".,;:!?()[]\"'")
            if w:
                words.add(w)
    whole = sum(1 for u in conf if " " not in u and u.strip(".,;:!?()[]\"'") in words)
    multi = sum(1 for u in conf if " " in u)
    bad = 0
    for u in conf:
        ok = False
        for cid, off in con.execute("SELECT s.chunk_id, s.offset FROM lexical_unit_sources s JOIN lexical_unit_forms f "
                                    "ON f.id=s.unit_id WHERE f.form=? LIMIT 3", (u,)):
            t = con.execute("SELECT text FROM chunks WHERE id=?", (cid,)).fetchone()
            if t and ws.sub(" ", t[0]).strip()[:3000][off:off + len(u)] == u:
                ok = True; break
        bad += int(not ok)
    con.close()
    fw, fm = (whole / len(conf), multi / len(conf)) if conf else (0.0, 0.0)
    wok = len(conf) > 0 and fw >= 0.50 and fm <= 0.15
    word_seeds += int(wok)
    p = sm["unsourced_facts"] == 0 and sm["unsourced_relations"] == 0 and bad == 0
    prov_ok &= p
    print("- seed %s: confirmed %d (lexical_units %d), whole words %.3f, multi-word %.3f, words %s; "
          "unsourced facts %d, relations %d, units %d -> provenance %s" % (
              s, len(conf), in_units, fw, fm, "ok" if wok else "no", sm["unsourced_facts"], sm["unsourced_relations"],
              bad, "ok" if p else "FAIL"))
words_ok = word_seeds >= 7
print("- words in %d of 8 seeds (need 7) -> %s" % (word_seeds, "PASS" if words_ok else "FAIL"))
print("- provenance 100 %% -> %s" % ("PASS" if prov_ok else "FAIL"))

print()
judged_ok = all(v == "not worse" for v in verdicts.values())
print("## Overall: %s" % ("PASS" if judged_ok and crit_ok and forget_ok and words_ok and prov_ok else "FAIL"))
print("measures: %s; criteria %s; no forgetting %s; words %s; provenance %s" % (
    verdicts, crit_ok, forget_ok, words_ok, prov_ok))
