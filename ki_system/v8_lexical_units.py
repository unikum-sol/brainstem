# -*- coding: utf-8 -*-
"""Word-form units from the raw character stream (Phase 0, mode 'units').

Replaces boundary hypotheses as the route to words (pre-registration
Audits/Wortbildung_Vorabregistrierung_2026-11-24.md). What is learned is the
unit (the whole form), not the boundary: boundaries only propose where a unit
begins and ends (chunking accounts: Perruchet & Vinter 1998; French et al.
2011; Thiessen et al. 2013; word-form consolidation: Davis & Gaskell 2009).

Boundary signal: the local RISE of uncertainty, not its level. For context
lengths n = 1..3 the forward entropy of the next character and the backward
entropy of the previous character are compared with the neighbouring
position; the z-scaled rises are summed and a boundary is a local maximum of
that sum above a running threshold (Harris 1955; Saffran et al. 1996; Jin &
Tanaka-Ishii 2006; Zhikov et al. 2010; backward statistics: Pelucchi et al.
2009). Every character, the space included, is perceived the same way; that
spaces mark boundaries is something the statistics discover (decision of
24 November 2026, variant B).

Stages of a unit (lexical_unit_forms.stage):
- candidate: a span between two adjacent boundaries, 2 to 24 characters.
- recognised: at least 5 occurrences in at least 3 chunks, with at least 3
  different left and right neighbour units (immediate recognition, Gaskell &
  Dumay 2003; accessor variety, Feng et al. 2004).
- consolidated: in sleep, its stored occurrences are re-scored with the
  current statistics (replay); it survives when at least 70 % of them still
  have both edges as boundaries and no boundary inside. Three survivals in at
  least two separate sleep periods (Dumay & Gaskell 2007; Tamminen et al.
  2010), at most one per unit and sleep period.
- confirmed: after consolidation it is found again in at least 3 new chunks
  (an occurrence counts where its start falls on a boundary: onset-driven
  access, Marslen-Wilson 1987), at least 80 % of its edges there fall on
  boundaries, and it wins at least two thirds of its competitions against
  overlapping segmentations (Graf Estes et al. 2007). Only then it enters lexical_units with status
  'confirmed', which the ontology and the maturity measure read.
A unit that fails a step keeps its stage; nothing is deleted.

Statistics are stored per gram (lexical_unit_grams) and per context
(lexical_unit_contexts: total t and sl = sum of c*log2(c)), so the entropy
log2(t) - sl/t is available without recomputation. Every unit keeps up to 32
source chunks with position (lexical_unit_sources).
"""
from __future__ import annotations

import json
import math

from ki_system import learning_clock as _learning_clock

STATE = "lexical_units_state"
GRAMS = "lexical_unit_grams"
CTX = "lexical_unit_contexts"
FORMS = "lexical_unit_forms"
SOURCES = "lexical_unit_sources"
NMAX = 3
MIN_CTX_OBS = 5
MIN_LEN, MAX_LEN = 2, 24
MAX_SOURCES = 32
DEFAULTS = {
    "theta": "", "theta_rate": "0.05",
    "recognise_min_occ": "5", "recognise_min_chunks": "3", "recognise_min_neighbours": "3",
    "replay_per_sleep_cycle": "12", "replay_occurrences": "8", "replay_edge_share": "0.7",
    "consolidate_survivals": "3", "consolidate_periods": "2",
    "confirm_new_chunks": "3", "confirm_edge_share": "0.8", "confirm_win_share": "0.6667",
    "confirm_watch_limit": "2000", "confirm_max_per_chunk": "5",
    "sd_every": "100", "sd_cycle": "-1000000", "sd": "",
    "sleep_period": "0", "last_state": "wake",
}


def _f(v, d):
    try:
        return float(v)
    except (TypeError, ValueError):
        return d


def _xlx(x):
    return x * math.log2(x) if x > 0 else 0.0


def _table_exists(con, name):
    return con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone() is not None


def ensure_schema(con):
    con.execute("CREATE TABLE IF NOT EXISTS " + STATE + " (key TEXT PRIMARY KEY, value TEXT)")
    con.execute("CREATE TABLE IF NOT EXISTS " + GRAMS + " (g TEXT PRIMARY KEY, c INTEGER NOT NULL) WITHOUT ROWID")
    con.execute("CREATE TABLE IF NOT EXISTS " + CTX + " (d INTEGER NOT NULL, ctx TEXT NOT NULL, t INTEGER NOT NULL, "
                "sl REAL NOT NULL, PRIMARY KEY(d, ctx)) WITHOUT ROWID")
    con.execute("CREATE TABLE IF NOT EXISTS " + FORMS + " (id INTEGER PRIMARY KEY, form TEXT UNIQUE NOT NULL, "
                "occ INTEGER NOT NULL, n_chunks INTEGER NOT NULL, n_sources INTEGER NOT NULL DEFAULT 0, nb TEXT, "
                "stage TEXT NOT NULL DEFAULT 'candidate', first_chunk INTEGER, first_offset INTEGER, "
                "created_cycle INTEGER, last_cycle INTEGER, recognised_cycle INTEGER, survivals INTEGER DEFAULT 0, "
                "periods TEXT DEFAULT '[]', consolidated_cycle INTEGER, new_chunks INTEGER DEFAULT 0, "
                "edge_hits INTEGER DEFAULT 0, edge_checks INTEGER DEFAULT 0, wins INTEGER DEFAULT 0, "
                "contests INTEGER DEFAULT 0, confirmed_cycle INTEGER)")
    con.execute("CREATE INDEX IF NOT EXISTS idx_lexical_unit_forms_stage ON " + FORMS +
                "(stage) WHERE stage IN ('recognised','consolidated')")
    con.execute("CREATE TABLE IF NOT EXISTS " + SOURCES + " (unit_id INTEGER NOT NULL, chunk_id INTEGER NOT NULL, "
                "offset INTEGER NOT NULL, PRIMARY KEY(unit_id, chunk_id)) WITHOUT ROWID")
    for k, v in DEFAULTS.items():
        con.execute("INSERT OR IGNORE INTO " + STATE + "(key,value) VALUES(?,?)", (k, v))


def _state(con):
    return dict(con.execute("SELECT key, value FROM " + STATE).fetchall())


def _set(con, key, value):
    con.execute("INSERT INTO " + STATE + "(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (key, str(value)))


def _in_batches(seq, size=500):
    seq = list(seq)
    for i in range(0, len(seq), size):
        yield seq[i:i + size]


# --- statistics ---------------------------------------------------------

def _entropies(con, keys):
    """keys: set of (d, ctx). Returns {(d, ctx): H} for contexts with t >= MIN_CTX_OBS."""
    out = {}
    by_d = {0: [], 1: []}
    for d, ctx in keys:
        by_d[d].append(ctx)
    for d, ctxs in by_d.items():
        for part in _in_batches(ctxs):
            for ctx, t, sl in con.execute("SELECT ctx, t, sl FROM " + CTX + " WHERE d=? AND ctx IN (" +
                                          ",".join("?" for _ in part) + ")", [d] + part):
                if t >= MIN_CTX_OBS:
                    out[(d, ctx)] = math.log2(t) - sl / t
    return out


def _needed_keys(s, lo, hi):
    keys = set()
    L = len(s)
    for k in range(max(1, lo), min(L, hi)):
        for n in range(1, NMAX + 1):
            if k - n - 1 >= 0:
                keys.add((0, s[k - n:k])); keys.add((0, s[k - n - 1:k - 1]))
            if k + n + 1 <= L:
                keys.add((1, s[k:k + n])); keys.add((1, s[k + 1:k + n + 1]))
    return keys


def _scores(s, H, sd, lo=1, hi=None):
    """Summed z-scaled entropy rise at positions lo..hi-1 (dict position -> score)."""
    L = len(s)
    hi = L if hi is None else min(L, hi)
    out = {}
    for k in range(max(1, lo), hi):
        tot = 0.0
        for n in range(1, NMAX + 1):
            if k - n - 1 >= 0:
                a = H.get((0, s[k - n:k])); b = H.get((0, s[k - n - 1:k - 1]))
                if a is not None and b is not None:
                    tot += (a - b) / sd[0][n - 1]
            if k + n + 1 <= L:
                a = H.get((1, s[k:k + n])); b = H.get((1, s[k + 1:k + n + 1]))
                if a is not None and b is not None:
                    tot += (a - b) / sd[1][n - 1]
        out[k] = tot
    return out


def _peaks(S):
    """Local maxima of a position -> score dict (positions must be consecutive)."""
    res = []
    for k, v in S.items():
        prev = S.get(k - 1, float("-inf")); nxt = S.get(k + 1, float("-inf"))
        if prev < v >= nxt:
            res.append(k)
    return res


def _update_statistics(con, texts):
    counts = {}
    for s in texts:
        for n in range(2, NMAX + 2):
            for i in range(len(s) - n + 1):
                g = s[i:i + n]
                counts[g] = counts.get(g, 0) + 1
    old = {}
    for part in _in_batches(counts):
        for g, c in con.execute("SELECT g, c FROM " + GRAMS + " WHERE g IN (" + ",".join("?" for _ in part) + ")", part):
            old[g] = c
    con.executemany("INSERT INTO " + GRAMS + "(g,c) VALUES(?,?) ON CONFLICT(g) DO UPDATE SET c=c+excluded.c",
                    list(counts.items()))
    ctx = {}
    for g, k in counts.items():
        c = old.get(g, 0)
        dsl = _xlx(c + k) - _xlx(c)
        for key in ((0, g[:-1]), (1, g[1:])):
            t0, s0 = ctx.get(key, (0, 0.0))
            ctx[key] = (t0 + k, s0 + dsl)
    con.executemany("INSERT INTO " + CTX + "(d,ctx,t,sl) VALUES(?,?,?,?) ON CONFLICT(d,ctx) DO UPDATE SET "
                    "t=t+excluded.t, sl=sl+excluded.sl", [(d, c, t, sl) for (d, c), (t, sl) in ctx.items()])


def refresh_sd(con):
    """Standard deviation of the entropy per direction and context length."""
    acc = {(d, n): [0, 0.0, 0.0] for d in (0, 1) for n in range(1, NMAX + 1)}
    for d, ctx, t, sl in con.execute("SELECT d, ctx, t, sl FROM " + CTX + " WHERE t>=?", (MIN_CTX_OBS,)):
        n = len(ctx)
        if 1 <= n <= NMAX:
            h = math.log2(t) - sl / t
            a = acc[(d, n)]; a[0] += 1; a[1] += h; a[2] += h * h
    sd = [[1.0] * NMAX, [1.0] * NMAX]
    for (d, n), (m, s1, s2) in acc.items():
        if m > 1:
            var = max(0.0, s2 / m - (s1 / m) ** 2)
            sd[d][n - 1] = math.sqrt(var) or 1.0
    return sd


# --- wake: segmentation, units, confirmation ------------------------------

def _segment(texts, H, sd, theta):
    """Per text: (scores, boundary set). Boundaries: peaks above theta."""
    out = []
    peak_vals = []
    for s in texts:
        S = _scores(s, H, sd)
        pk = _peaks(S)
        peak_vals.extend(S[k] for k in pk)
        bset = {k for k in pk if theta is not None and S[k] > theta}
        out.append((S, bset))
    return out, peak_vals


def _spans(s, bset):
    bounds = [0] + sorted(bset) + [len(s)]
    spans = []
    for a, b in zip(bounds, bounds[1:]):
        raw = s[a:b]
        form = raw.strip(" ")
        off = a + (len(raw) - len(raw.lstrip(" ")))
        if MIN_LEN <= len(form) <= MAX_LEN and any(ch.isalnum() for ch in form):
            spans.append((form, off))
        else:
            spans.append(None)
    return spans


def _record_units(con, batch, segs, cycle, st):
    agg = {}
    for (chunk_id, s), (_S, bset) in zip(batch, segs):
        spans = _spans(s, bset)
        seen = set()
        for j, sp in enumerate(spans):
            if sp is None:
                continue
            form, off = sp
            a = agg.get(form)
            if a is None:
                a = agg[form] = {"occ": 0, "chunks": [], "first": (chunk_id, off), "l": [], "r": []}
            a["occ"] += 1
            if form not in seen:
                seen.add(form); a["chunks"].append((chunk_id, off))
            if j > 0 and spans[j - 1] is not None:
                a["l"].append(spans[j - 1][0])
            if j + 1 < len(spans) and spans[j + 1] is not None:
                a["r"].append(spans[j + 1][0])
    if not agg:
        return {"units_seen": 0, "recognised_new": 0}
    rows = {}
    for part in _in_batches(agg):
        for r in con.execute("SELECT id, form, occ, n_chunks, n_sources, nb, stage FROM " + FORMS +
                             " WHERE form IN (" + ",".join("?" for _ in part) + ")", part):
            rows[r[1]] = r
    min_occ = int(_f(st.get("recognise_min_occ"), 5)); min_ch = int(_f(st.get("recognise_min_chunks"), 3))
    min_nb = int(_f(st.get("recognise_min_neighbours"), 3))
    new_rec = 0
    for form, a in agg.items():
        r = rows.get(form)
        if r is None:
            nb = {"l": [], "r": []}
            occ, n_chunks, n_src, stage = 0, 0, 0, "candidate"
            cur = con.execute("INSERT INTO " + FORMS + "(form,occ,n_chunks,n_sources,nb,stage,first_chunk,first_offset,"
                              "created_cycle,last_cycle) VALUES(?,?,?,?,?,?,?,?,?,?)",
                              (form, 0, 0, 0, "{}", "candidate", a["first"][0], a["first"][1], cycle, cycle))
            uid = cur.lastrowid
        else:
            uid, _form, occ, n_chunks, n_src, nbtxt, stage = r
            try:
                nb = json.loads(nbtxt or "{}")
            except ValueError:
                nb = {}
            nb.setdefault("l", []); nb.setdefault("r", [])
        for side in ("l", "r"):
            for x in a[side]:
                if len(nb[side]) >= min_nb:
                    break
                if x not in nb[side]:
                    nb[side].append(x)
        occ += a["occ"]; n_chunks += len(a["chunks"])
        add_src = a["chunks"][:max(0, MAX_SOURCES - n_src)]
        if add_src:
            con.executemany("INSERT OR IGNORE INTO " + SOURCES + "(unit_id,chunk_id,offset) VALUES(?,?,?)",
                            [(uid, c, o) for c, o in add_src])
            n_src += len(add_src)
        if stage == "candidate" and occ >= min_occ and n_chunks >= min_ch and len(nb["l"]) >= min_nb and len(nb["r"]) >= min_nb:
            stage = "recognised"; new_rec += 1
            con.execute("UPDATE " + FORMS + " SET recognised_cycle=? WHERE id=?", (cycle, uid))
        con.execute("UPDATE " + FORMS + " SET occ=?, n_chunks=?, n_sources=?, nb=?, stage=?, last_cycle=? WHERE id=?",
                    (occ, n_chunks, n_src, json.dumps(nb, ensure_ascii=False, sort_keys=True), stage, cycle, uid))
    return {"units_seen": len(agg), "recognised_new": new_rec}


def _edges_ok(s, bset, p, q):
    left = p in bset or (p > 0 and s[p - 1] == " " and (p - 1) in bset)
    right = q in bset or (q < len(s) and s[q] == " " and (q + 1) in bset)
    inside = any(k in bset for k in range(p + 1, q))
    return left and right, (left and right and not inside)


def _check_confirmations(con, batch, segs, cycle, st):
    limit = int(_f(st.get("confirm_watch_limit"), 2000))
    watch = con.execute("SELECT id, form, new_chunks, edge_hits, edge_checks, wins, contests, first_chunk, first_offset, occ "
                        "FROM " + FORMS + " WHERE stage='consolidated' ORDER BY consolidated_cycle, id LIMIT ?",
                        (limit,)).fetchall()
    if not watch:
        return {"watched": 0, "confirmed_new": 0}
    per_chunk = int(_f(st.get("confirm_max_per_chunk"), 5))
    need_new = int(_f(st.get("confirm_new_chunks"), 3)); e_share = _f(st.get("confirm_edge_share"), 0.8)
    w_share = _f(st.get("confirm_win_share"), 2.0 / 3.0)
    confirmed = 0
    for uid, form, newc, eh, ec, wins, contests, fchunk, foff, occ in watch:
        touched = False
        for (chunk_id, s), (_S, bset) in zip(batch, segs):
            p = s.find(form); n = 0; hit_chunk = False
            while p >= 0 and n < per_chunk:
                q = p + len(form)
                # Onset-driven access (cohort model, Marslen-Wilson 1987): an
                # occurrence counts only where the form's start falls on a
                # boundary; the form inside another word is not evoked.
                if p == 0 or p in bset or (s[p - 1] == " " and (p - 1) in bset):
                    edge, win = _edges_ok(s, bset, p, q)
                    ec += 1; contests += 1; eh += int(edge); wins += int(win); n += 1; hit_chunk = True
                p = s.find(form, p + 1)
            if hit_chunk:
                newc += 1; touched = True
        if not touched:
            continue
        if newc >= need_new and ec and eh / ec >= e_share and contests and wins / contests >= w_share:
            con.execute("UPDATE " + FORMS + " SET stage='confirmed', confirmed_cycle=?, new_chunks=?, edge_hits=?, "
                        "edge_checks=?, wins=?, contests=? WHERE id=?", (cycle, newc, eh, ec, wins, contests, uid))
            if _table_exists(con, "lexical_units"):
                now = _learning_clock.now()
                con.execute("INSERT OR IGNORE INTO lexical_units(surface_form,chunk_id,start_offset,end_offset,"
                            "first_seen_at,last_seen_at,observation_count,status,created_at,updated_at) "
                            "VALUES(?,?,?,?,?,?,?,?,?,?)",
                            (form, fchunk, foff, (foff or 0) + len(form), now, now, occ, "confirmed", now, now))
            confirmed += 1
        else:
            con.execute("UPDATE " + FORMS + " SET new_chunks=?, edge_hits=?, edge_checks=?, wins=?, contests=? WHERE id=?",
                        (newc, eh, ec, wins, contests, uid))
    return {"watched": len(watch), "confirmed_new": confirmed}


# --- sleep: replay of recognised units -----------------------------------

def _replay(con, cycle, period, st, sd, theta, norm):
    k = int(_f(st.get("replay_per_sleep_cycle"), 12)); n_occ = int(_f(st.get("replay_occurrences"), 8))
    share = _f(st.get("replay_edge_share"), 0.7)
    need_s = int(_f(st.get("consolidate_survivals"), 3)); need_p = int(_f(st.get("consolidate_periods"), 2))
    rows = con.execute("SELECT id, form, survivals, periods, n_chunks, nb FROM " + FORMS + " WHERE stage='recognised' "
                       "AND last_replay_period IS NOT ? ORDER BY n_chunks DESC, id ASC LIMIT ?",
                       (period, k)).fetchall()
    survived = consolidated = 0
    for uid, form, surv, periods, _nc, _nb in rows:
        srcs = con.execute("SELECT chunk_id, offset FROM " + SOURCES + " WHERE unit_id=? ORDER BY chunk_id LIMIT ?",
                           (uid, n_occ)).fetchall()
        texts = {}
        for part in _in_batches([c for c, _ in srcs]):
            for cid, txt in con.execute("SELECT id, text FROM chunks WHERE id IN (" + ",".join("?" for _ in part) + ")", part):
                texts[cid] = norm(txt)
        good = total = 0
        windows = []
        for cid, off in srcs:
            s = texts.get(cid)
            if s is None or s[off:off + len(form)] != form:
                continue
            windows.append((s, off, off + len(form)))
        keys = set()
        for s, p, q in windows:
            keys |= _needed_keys(s, p - 3, q + 4)
        H = _entropies(con, keys)
        for s, p, q in windows:
            S = _scores(s, H, sd, p - 3, q + 4)
            bset = {x for x in _peaks(S) if S[x] > theta}
            total += 1
            good += int(_edges_ok(s, bset, p, q)[1])
        pl = json.loads(periods or "[]")
        if total and good / total >= share:
            surv += 1; survived += 1
            if period not in pl:
                pl.append(period)
        stage = "recognised"
        if surv >= need_s and len(pl) >= need_p:
            stage = "consolidated"; consolidated += 1
        con.execute("UPDATE " + FORMS + " SET survivals=?, periods=?, last_replay_period=?, stage=?, "
                    "consolidated_cycle=CASE WHEN ?='consolidated' THEN ? ELSE consolidated_cycle END WHERE id=?",
                    (surv, json.dumps(pl), period, stage, stage, cycle, uid))
    return {"replayed": len(rows), "survived": survived, "consolidated_new": consolidated}


def _ensure_replay_column(con):
    cols = {r[1] for r in con.execute("PRAGMA table_info(" + FORMS + ")")}
    if "last_replay_period" not in cols:
        con.execute("ALTER TABLE " + FORMS + " ADD COLUMN last_replay_period INTEGER")


# --- entry point ------------------------------------------------------------

def run_cycle(con, batch, norm):
    """batch: [(chunk_id, normalised text)] read by Phase 0 in this cycle."""
    ensure_schema(con)
    _ensure_replay_column(con)
    st = _state(con)
    cycle = _learning_clock.cycle()
    sleeping = False
    if _table_exists(con, "cooperative_sleep_wake_state"):
        row = con.execute("SELECT value FROM cooperative_sleep_wake_state WHERE key='state'").fetchone()
        sleeping = bool(row) and str(row[0]) == "sleep"
    period = int(_f(st.get("sleep_period"), 0))
    if sleeping and st.get("last_state") != "sleep":
        period += 1; _set(con, "sleep_period", period)
    _set(con, "last_state", "sleep" if sleeping else "wake")

    if not st.get("sd") or cycle - int(_f(st.get("sd_cycle"), -10 ** 6)) >= int(_f(st.get("sd_every"), 100)):
        sd = refresh_sd(con)
        _set(con, "sd", json.dumps(sd)); _set(con, "sd_cycle", cycle)
    else:
        sd = json.loads(st["sd"])
    theta = _f(st.get("theta"), None) if st.get("theta") else None

    result = {"chunks": len(batch)}
    texts = [s for _, s in batch]
    if texts:
        keys = set()
        for s in texts:
            keys |= _needed_keys(s, 1, len(s))
        H = _entropies(con, keys)
        segs, peak_vals = _segment(texts, H, sd, theta)
        if peak_vals:
            peak_vals.sort()
            med = peak_vals[len(peak_vals) // 2]
            new_theta = med if theta is None else theta + _f(st.get("theta_rate"), 0.05) * (med - theta)
            _set(con, "theta", round(new_theta, 6))
            result["theta"] = round(new_theta, 4)
        if theta is not None:
            result.update(_record_units(con, batch, segs, cycle, st))
            result.update(_check_confirmations(con, batch, segs, cycle, st))
        _update_statistics(con, texts)
    if sleeping and theta is not None:
        result.update(_replay(con, cycle, period, st, sd, theta, norm))
    result["sleep_period"] = period
    return result


def stage_counts(con):
    if not _table_exists(con, FORMS):
        return {}
    return dict(con.execute("SELECT stage, COUNT(*) FROM " + FORMS + " GROUP BY stage").fetchall())
