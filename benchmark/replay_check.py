"""Stage A gate for units_replay (pre-registration Wortbildung, Nachtrag 7).

Usage: python replay_check.py <v3_dir> <stage_c_dir> <t2_b_dir> <A2_dir>
v3_dir holds s203, s204, s205 and L0. stage_c_dir holds gate_on and units_pool, seeds 5 to 12.
The reference is recomputed here with the same query, cycles 1 to 600 of the run.
"""
import csv, json, os, sqlite3, statistics as st, sys

v3, stc, t2b, a2 = sys.argv[1:5]
SKIP = {"seconds", "cpu", "words_recognised", "words_consolidated", "words_confirmed"}
BASE_CYCLE, BASE_SURV, BASE_GRAD = 11947, 105306, 4842  # last ids of the shared base snapshot
END = BASE_CYCLE + 600


def rk(role):
    return {"hyp": "sentence", "rel": "relation", "lex": "boundary"}.get(
        (role or "?").replace("stable_", "uncertain_")[10:13], "other")


def measures(db):
    con = sqlite3.connect("file:" + db.replace("\\", "/") + "?mode=ro", uri=True)
    surv = {}
    for role, n in con.execute(
            "SELECT h.role, COUNT(*) FROM phase7d_consolidation_survivors s JOIN context_hypotheses h ON h.id=s.source_id "
            "WHERE s.id>? AND s.source_table='context_hypotheses' AND s.cycle_index<=? GROUP BY h.role", (BASE_SURV, END)):
        surv[rk(role)] = surv.get(rk(role), 0) + n
    grad = {}
    for role, n in con.execute("SELECT old_role, COUNT(*) FROM stageb_graduation_events WHERE id>? AND cycle_index<=? "
                               "GROUP BY old_role", (BASE_GRAD, END)):
        grad[rk(role)] = grad.get(rk(role), 0) + n
    con.close()
    tot = sum(surv.values())
    return {"sentence_share": surv.get("sentence", 0) / tot, "boundary_share": surv.get("boundary", 0) / tot,
            "relation_share": surv.get("relation", 0) / tot, "survivors": tot,
            "sentence_grad": grad.get("sentence", 0), "boundary_grad": grad.get("boundary", 0)}


def rows(d):
    return list(csv.DictReader(open(os.path.join(d, "learn_metrics.csv"), encoding="utf-8")))


print("# Stage A gate, units_replay (Nachtrag 7), cycles 1-600")
ref = {}
for arm in ("gate_on", "units_pool"):
    m = [measures(os.path.join(stc, arm, "seed_%d" % s, "ki_memory.sqlite3")) for s in range(5, 13)]
    ref[arm] = m
    print("reference %s (seeds 5-12): sentence share %.4f (SD %.4f, min %.4f), boundary share %.4f, "
          "sentence grad %.1f (SD %.1f), boundary grad %.1f" % (
              arm, st.mean(x["sentence_share"] for x in m), st.stdev(x["sentence_share"] for x in m),
              min(x["sentence_share"] for x in m), st.mean(x["boundary_share"] for x in m),
              st.mean(x["sentence_grad"] for x in m), st.stdev(x["sentence_grad"] for x in m),
              st.mean(x["boundary_grad"] for x in m)))
print()
v = {}
for s in (203, 204, 205):
    d = os.path.join(v3, "s%d" % s)
    m = measures(os.path.join(d, "ki_memory.sqlite3"))
    r = rows(d)
    sm = json.load(open(os.path.join(d, "learn_summary.json"), encoding="utf-8"))
    m.update(cycles=len(r), sleep=sum(x["state"] == "sleep" for x in r), stable_gain=sm["stable_end"] - sm["stable_start"],
             facts=sm["facts"], words=r[-1].get("words_confirmed"))
    v[s] = m
    print("seed %d: cycles %d, sentence share %.4f, boundary share %.4f, relation share %.4f, survivors %d, "
          "sentence grad %d, boundary grad %d, sleep %d, stable gain %d, facts %d, words confirmed %s" % (
              s, m["cycles"], m["sentence_share"], m["boundary_share"], m["relation_share"], m["survivors"],
              m["sentence_grad"], m["boundary_grad"], m["sleep"], m["stable_gain"], m["facts"], m["words"]))
print()
ms = st.mean(x["sentence_share"] for x in v.values())
c1 = all(x["cycles"] == 600 for x in v.values()) and ms >= 0.3389 and all(x["sentence_share"] >= 0.3027 for x in v.values())
print("1. mean sentence share %.4f (>= 0.3389), each seed >= 0.3027 -> %s" % (ms, "PASS" if c1 else "FAIL"))
mb = st.mean(x["boundary_share"] for x in v.values())
c2 = mb <= 0.1337
print("2. mean boundary share %.4f (<= 0.1337) -> %s" % (mb, "PASS" if c2 else "FAIL"))
rl, rb = rows(os.path.join(v3, "L0")), rows(t2b)
n = min(len(rl), len(rb), 100)
diffs = [(i + 1, k) for i in range(n) for k in rl[i] if k not in SKIP and k in rb[i] and rl[i][k] != rb[i][k]]
c3 = n == 100 and not diffs
print("3. legacy identity, %d cycles: %d differences %s -> %s" % (n, len(diffs), diffs[:5], "PASS" if c3 else "FAIL"))
cv = st.median(float(x["cpu"]) for s in (203, 204, 205) for x in rows(os.path.join(v3, "s%d" % s)))
ca = st.median(float(x["cpu"]) for x in rows(a2))
c4 = cv / ca <= 1.10
print("4. cpu median %.3f s vs A2 %.3f s, ratio %.3f (max 1.10) -> %s" % (cv, ca, cv / ca, "PASS" if c4 else "FAIL"))
print()
print("reported: sentence grad mean %.1f (gate_on %.1f), boundary grad mean %.1f, sleep mean %.1f, stable gain mean %.1f" % (
    st.mean(x["sentence_grad"] for x in v.values()), st.mean(x["sentence_grad"] for x in ref["gate_on"]),
    st.mean(x["boundary_grad"] for x in v.values()), st.mean(x["sleep"] for x in v.values()),
    st.mean(x["stable_gain"] for x in v.values())))
print("## Gate: %s" % ("PASS" if c1 and c2 and c3 and c4 else "FAIL"))
