"""T2 evaluation for word units (pre-registration Wortbildung, Nachtrag 1).

Usage: python words_check.py <dir_a_prod> <dir_b_legacy> <dir_c_units>
Each dir holds learn_metrics.csv; dir_c also ki_memory.sqlite3.
"""
import csv, re, sqlite3, statistics, sys

a_dir, b_dir, c_dir = sys.argv[1:4]
SKIP = {"seconds", "cpu", "words_recognised", "words_consolidated", "words_confirmed"}


def rows(d):
    return list(csv.DictReader(open(d + "/learn_metrics.csv", encoding="utf-8")))


ra, rb, rc = rows(a_dir), rows(b_dir), rows(c_dir)
n = min(len(ra), len(rb), 100)
diffs = [(i + 1, k) for i in range(n) for k in ra[i] if k not in SKIP and k in rb[i] and ra[i][k] != rb[i][k]]
print("bit identity (a) production vs (b) legacy, first %d cycles: %d differences %s" % (n, len(diffs), diffs[:5]))

cb = [float(r["cpu"]) for r in rb if r.get("cpu")]
cc = [float(r["cpu"]) for r in rc if r.get("cpu")]
mb, mc = statistics.median(cb), statistics.median(cc)
print("cpu median legacy %.3f s, units %.3f s, ratio %.3f (limit 1.10); means %.3f / %.3f" %
      (mb, mc, mc / mb, statistics.mean(cb), statistics.mean(cc)))

con = sqlite3.connect("file:" + c_dir + "/ki_memory.sqlite3?mode=ro", uri=True)
print("stages", dict(con.execute("SELECT stage, COUNT(*) FROM lexical_unit_forms GROUP BY stage").fetchall()))
conf = [r[0] for r in con.execute("SELECT form FROM lexical_unit_forms WHERE stage='confirmed' ORDER BY confirmed_cycle, id")]
print("confirmed", len(conf), "in lexical_units:", con.execute("SELECT COUNT(*) FROM lexical_units WHERE status='confirmed'").fetchone()[0])
cursor = int(con.execute("SELECT value FROM phase0_lexical_state WHERE key='cursor_chunk_id'").fetchone()[0])
ws = re.compile(r"\s+")
words = set()
for (t,) in con.execute("SELECT text FROM chunks WHERE id<=?", (cursor,)):
    for w in ws.split(t or ""):
        w = w.strip(".,;:!?()[]\"'")
        if w:
            words.add(w)
whole = [u for u in conf if " " not in u and u.strip(".,;:!?()[]\"'") in words]
multi = [u for u in conf if " " in u]
if conf:
    print("whole words %.3f (min 0.50), multi-word %.3f (max 0.15)" % (len(whole) / len(conf), len(multi) / len(conf)))
bad = 0
for (u,) in [(x,) for x in conf]:
    ok = False
    for cid, off in con.execute("SELECT s.chunk_id, s.offset FROM lexical_unit_sources s JOIN lexical_unit_forms f "
                                "ON f.id=s.unit_id WHERE f.form=? LIMIT 3", (u,)):
        t = con.execute("SELECT text FROM chunks WHERE id=?", (cid,)).fetchone()
        if t and ws.sub(" ", t[0]).strip()[:3000][off:off + len(u)] == u:
            ok = True; break
    bad += int(not ok)
print("provenance: confirmed units without a valid source chunk:", bad)
print("confirmed sample:", " | ".join(conf[:60]))
print("not whole words:", " | ".join([u for u in conf if u not in whole][:40]))
last = rc[-1]
print("last row:", {k: last.get(k) for k in ("cycle", "stable", "words_recognised", "words_consolidated", "words_confirmed")})
