# -*- coding: utf-8 -*-
"V8 Phase 7d - Slow-Wave Sleep Substructure (self-regulating down-selection)."
from __future__ import annotations
import json, math, os, random, sqlite3, time
from pathlib import Path

PHASE = "phase7d_slow_wave_sleep_substructure_release"
PHASE_VERSION = "phase7d_v2_self_regulating"
LEARNING_MODE = "context_hypotheses_with_neuromodulators"

SCHEMA_TABLES = {
    "phase7d_state": [("key","TEXT PRIMARY KEY"),("value","TEXT"),("updated_at","INTEGER")],
    "phase7d_slow_wave_params": [("key","TEXT PRIMARY KEY"),("value","TEXT"),("updated_at","INTEGER")],
    "phase7d_slow_wave_cycles": [
        ("id","INTEGER PRIMARY KEY AUTOINCREMENT"),("created_at","INTEGER"),("cycle_index","INTEGER"),
        ("n_oscillations","INTEGER"),("adenosine_level","REAL"),("up_state_avg_activity","REAL"),
        ("down_state_scale","REAL"),("candidates_reactivated","INTEGER"),("candidates_survived","INTEGER"),
        ("anchors_interleaved","INTEGER"),("reinforced","INTEGER"),("weakened","INTEGER"),("reason","TEXT"),
        ("selection_pressure","REAL"),("adaptive_threshold_avg","REAL"),("pool_size","INTEGER"),("candidates_participated","INTEGER")],
    "phase7d_up_state_events": [
        ("id","INTEGER PRIMARY KEY AUTOINCREMENT"),("created_at","INTEGER"),("cycle_index","INTEGER"),
        ("oscillation_index","INTEGER"),("source_table","TEXT"),("source_id","INTEGER"),
        ("activity_score","REAL"),("is_anchor","INTEGER"),("active_flag","INTEGER")],
    "phase7d_consolidation_survivors": [
        ("id","INTEGER PRIMARY KEY AUTOINCREMENT"),("created_at","INTEGER"),("cycle_index","INTEGER"),
        ("source_table","TEXT"),("source_id","INTEGER"),("up_states_survived","INTEGER"),
        ("final_consistency","REAL"),("reinforced","INTEGER")],
}
SCHEMA_INDEXES = [
    ("idx_phase7d_cycles_cyc","phase7d_slow_wave_cycles","cycle_index"),
    ("idx_phase7d_upstate_cyc","phase7d_up_state_events","cycle_index"),
    ("idx_phase7d_survivors_cyc","phase7d_consolidation_survivors","cycle_index"),
]
SLOW_WAVE_PARAMS = {
    "n_oscillations": 5, "up_state_reactivation_size": 30, "down_state_scale": 0.9,
    "survival_threshold": 3, "anchor_interleave_ratio": 0.3, "activity_threshold": 0.5,
    "slow_wave_freq_hz": 0.8, "reinforce_delta": 0.02, "weaken_delta": 0.01,
    "total_slow_wave_sleeps": 0,
    "total_reinforced": 0, "total_weakened": 0,
    "reactivation_pool_factor": 4.0, "survival_consistency_ratio": 0.6,
    "min_participation_ratio": 0.4, "activity_threshold_floor": 0.15,
    "selection_pressure_gaba_gain": 0.6, "selection_pressure_glu_gain": 0.4,
    "selection_pressure_base": 0.5,
    # Literatur: Gais & Born 2004; Hasselmo & McGaughy 2004; Jacobsen et al. 2026
    "selection_pressure_ach_gain": 0.5,
    # Literatur: Butz & van Ooyen 2014; Tadros et al. 2020
    "context_hypotheses_min_novel_ratio": 0.3,
    "sentence_role_min_quota": 0.5,
    "novel_fairness_recentering_enabled": 1.0,
    "novel_fairness_recenter_target": 0.5,
    "survivor_reactivation_ratio": 0.3,
    # BDNF supports late-phase LTP and synaptic consolidation: higher BDNF
    # lowers the consistency a reactivated trace needs to survive and
    # strengthens the reinforcement of surviving anchors.
    # Literatur: Bramham & Messaoudi 2005; Lu, Christian & Lu 2008
    "bdnf_survival_gain": 0.3, "bdnf_reinforce_gain": 1.0,
    # Synaptic tag lifetime in slow-wave cycles (Frey & Morris 1997: tags
    # decay unless captured); dopamine prolongs capture (Lisman, Grace &
    # Duzel 2011).
    "survivor_tag_window_cycles": 300,
    # Share of novel slots drawn from recently (re)observed = tagged items;
    # the rest is uniform random coverage of the whole role population.
    "recent_tag_ratio": 0.6,
    # Role shares within the novel context-hypotheses slots (sentence share
    # keeps using sentence_role_min_quota).
    "relation_role_share": 0.25,
    "lexical_role_share": 0.25,
    # Neuromodulator gains for track shares and tagging.
    "track_serotonin_gain": 0.5,
    "track_dopamine_gain": 0.5,
    "track_noradrenaline_gain": 0.5,
    "tag_dopamine_gain": 0.5,
}

from ki_system import learning_clock as _learning_clock
from ki_system import v8_encoding_rate as encoding_rate
def _now(): return _learning_clock.now()
def _clamp(x, lo=0.0, hi=1.0):
    try: x = float(x)
    except Exception: x = 0.0
    if x < lo: return lo
    if x > hi: return hi
    return x
def _to_float(x, d=0.0):
    try: return float(x)
    except Exception: return d
def _to_int(x, d=0):
    try: return int(x)
    except Exception: return d
def _table_exists(con, t): return con.execute("SELECT name FROM sqlite_master WHERE type='table' AND name=?", (t,)).fetchone() is not None


def _word_units_active(con):
    # Same switch and default as Phase 0 and 7a (lexical_mode, default units).
    # Read only; in legacy mode nothing changes here.
    if not _table_exists(con, "lexical_unit_forms") or not _table_exists(con, "phase0_lexical_state"):
        return False
    r = con.execute("SELECT value FROM phase0_lexical_state WHERE key='lexical_mode'").fetchone()
    return str(r[0] if r else "units").strip().lower() == "units"
def _index_exists(con, i): return con.execute("SELECT name FROM sqlite_master WHERE type='index' AND name=?", (i,)).fetchone() is not None
def _columns(con, t):
    if not _table_exists(con, t): return []
    return [r[1] for r in con.execute("PRAGMA table_info(" + t + ")").fetchall()]

def _quantile(sorted_vals, p):
    n = len(sorted_vals)
    if n == 0: return 0.0
    p = _clamp(p, 0.0, 1.0)
    if n == 1: return float(sorted_vals[0])
    idx = p * (n - 1)
    lo = int(idx); hi = min(lo + 1, n - 1); frac = idx - lo
    return float(sorted_vals[lo]) * (1.0 - frac) + float(sorted_vals[hi]) * frac

def resolve_db(obj=None):
    if obj is None:
        path = "ki_memory.sqlite3"
        if not os.path.exists(path):
            cand = Path(__file__).resolve().parent.parent / "ki_memory.sqlite3"
            if cand.exists(): path = str(cand)
        con = sqlite3.connect(path, timeout=30.0); con.row_factory = sqlite3.Row; return con
    if isinstance(obj, sqlite3.Connection):
        obj.row_factory = sqlite3.Row; return obj
    for a in ("db", "connection", "conn", "memory"):
        inner = getattr(obj, a, None)
        if inner is None: continue
        if isinstance(inner, sqlite3.Connection):
            inner.row_factory = sqlite3.Row; return inner
        inner2 = getattr(inner, "db", None) or getattr(inner, "connection", None)
        if isinstance(inner2, sqlite3.Connection):
            inner2.row_factory = sqlite3.Row; return inner2
    return resolve_db(None)

def ensure_schema(con):
    rep = {"created_tables": [], "added_columns": [], "created_indexes": []}
    for t, cols in SCHEMA_TABLES.items():
        if not _table_exists(con, t):
            con.execute("CREATE TABLE " + t + " (" + ", ".join(n + " " + s for n, s in cols) + ")")
            rep["created_tables"].append(t)
        else:
            ex = set(_columns(con, t))
            for n, s in cols:
                if n in ex: continue
                su = s.upper()
                if "PRIMARY KEY" in su or "AUTOINCREMENT" in su: continue
                con.execute("ALTER TABLE " + t + " ADD COLUMN " + n + " " + s); rep["added_columns"].append(t + "." + n)
    for i, t, c in SCHEMA_INDEXES:
        if not _index_exists(con, i):
            con.execute("CREATE INDEX " + i + " ON " + t + "(" + c + ")"); rep["created_indexes"].append(i)
    con.commit(); return rep

def _self_check_schema(con):
    m = []
    for t, cols in SCHEMA_TABLES.items():
        ex = set(_columns(con, t))
        for n, _s in cols:
            if n not in ex: m.append(t + "." + n)
    return m

def _kv_set(con, table, key, value):
    if not _table_exists(con, table): return
    tc = set(_columns(con, table))
    if "key" not in tc or "value" not in tc: return
    v = ("true" if value else "false") if isinstance(value, bool) else str(value)
    con.execute("INSERT INTO " + table + "(key,value,updated_at) VALUES(?,?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value,updated_at=excluded.updated_at", (key, v, _now()))

def _read_kv(con, table):
    if not _table_exists(con, table): return {}
    tc = set(_columns(con, table))
    if "key" not in tc or "value" not in tc: return {}
    return dict(con.execute("SELECT key,value FROM " + table).fetchall())

def _read_neuromod(con):
    st = _read_kv(con, "phase6a_neuromodulated_sleep_state")
    ei = _read_kv(con, "phase7c_state")
    return {
        "dopamine": _clamp(_to_float(st.get("dopamine"), 0.5)),
        "serotonin": _clamp(_to_float(st.get("serotonin"), 0.5)),
        "noradrenaline": _clamp(_to_float(st.get("noradrenaline"), 0.5)),
        "acetylcholine": _clamp(_to_float(st.get("acetylcholine"), 0.5)),
        "glutamate": _clamp(_to_float(ei.get("glutamate_state", st.get("glutamate")), 0.5)),
        "gaba": _clamp(_to_float(ei.get("gaba_state", st.get("gaba")), 0.3)),
        "bdnf": _clamp(_to_float(st.get("bdnf"), 0.5)),
    }

def initialize_slow_wave_parameters(con):
    ensure_schema(con); ins = []
    for k, v in SLOW_WAVE_PARAMS.items():
        if con.execute("SELECT value FROM phase7d_slow_wave_params WHERE key=?", (k,)).fetchone() is None:
            _kv_set(con, "phase7d_slow_wave_params", k, v); ins.append(k)
    con.execute("DELETE FROM phase7d_slow_wave_params WHERE key='adenosine_sleep_threshold'")
    con.commit(); return {"inserted": ins, "total": len(SLOW_WAVE_PARAMS)}

def _get_sw(con, key, d=0.0):
    return _to_float(_read_kv(con, "phase7d_slow_wave_params").get(key), d)
def _set_sw(con, key, value): _kv_set(con, "phase7d_slow_wave_params", key, value)

def _get_adenosine_level(con):
    if not _table_exists(con, "phase7a_adenosine_state"): return 0.0
    r = con.execute("SELECT value FROM phase7a_adenosine_state WHERE key='adenosine_level'").fetchone()
    return _to_float(r[0], 0.0) if r else 0.0

def _read_novel_fairness_strength(con, local_enabled, local_target):
    if _table_exists(con, "phase6c_meta_control_parameters"):
        row = con.execute(
            "SELECT current_value FROM phase6c_meta_control_parameters "
            "WHERE parameter_key='novel_fairness_recenter_strength'"
        ).fetchone()
        if row is not None and row[0] is not None:
            return _clamp(_to_float(row[0], 0.85), 0.0, 1.0), "phase6c_meta_control_parameters"
    fallback_strength = 1.0 if bool(local_enabled) else 0.0
    return fallback_strength, "phase7d_local_fallback"


def _recenter_novel_fairness(pool_items, target_mean=0.5, strength=0.85):
    strength = _clamp(_to_float(strength, 0.85), 0.0, 1.0)
    if strength <= 0.0:
        return
    groups = {}
    for it in pool_items:
        if it.get("is_anchor"):
            continue
        groups.setdefault(it["source_table"], []).append(it)
    for items in groups.values():
        if not items:
            continue
        vals = [it["base_score"] for it in items]
        group_mean = sum(vals) / len(vals)
        shift = (target_mean - group_mean) * strength
        if abs(shift) < 1e-12:
            continue
        for it in items:
            it["base_score"] = _clamp(it["base_score"] + shift)


def _hypothesis_strength(evidence_count):
    # Encoding strength from repetition only (no linguistic prior):
    # 1 - 1/(1+ln(1+n)) -> 0.41 (n=1), 0.70 (n=10), 0.82 (n=100), 0.87 (n=1000).
    n = max(0, _to_int(evidence_count, 0))
    return 1.0 - 1.0 / (1.0 + math.log1p(n))


def _modulated(base, gain, level):
    # Symmetric project-wide coupling: exactly `base` at the neutral 0.5.
    return base * (1.0 + gain * (level - 0.5))


def _track_shares(con, neuromod):
    """- anchors (consolidated knowledge, interleaved to protect it from
      interference; McClelland, McNaughton & O'Reilly 1995) <- serotonin
      (consolidation/stability signal in this project)
    - tagged survivors (1-2 survivals, early-LTP-like tags awaiting capture;
      Frey & Morris 1997) <- dopamine (dopamine-dependent late LTP /
      capture; Lisman, Grace & Duzel 2011)
    - novel items (not yet consolidated) <- noradrenaline (salience /
      unexpected uncertainty; Yu & Dayan 2005)
    Shares are normalized (divisive normalization, Carandini & Heeger
    2012); at neutral messenger levels they equal the calibrated bases.
    """
    base_a = _clamp(_get_sw(con, "anchor_interleave_ratio", 0.3), 0.0, 0.9)
    base_s = _clamp(_get_sw(con, "survivor_reactivation_ratio", 0.3), 0.0, 0.9)
    base_n = max(0.05, 1.0 - base_a - base_s)
    w_a = max(0.0, _modulated(base_a, _get_sw(con, "track_serotonin_gain", 0.5), neuromod["serotonin"]))
    w_s = max(0.0, _modulated(base_s, _get_sw(con, "track_dopamine_gain", 0.5), neuromod["dopamine"]))
    w_n = max(0.0, _modulated(base_n, _get_sw(con, "track_noradrenaline_gain", 0.5), neuromod["noradrenaline"]))
    total = max(1e-9, w_a + w_s + w_n)
    return w_a / total, w_s / total, w_n / total


def _sample_role(con, role, n_wanted, used, rnd, recent_ratio):
    """Prioritized, bounded-cost sampling of one hypothesis role.

    (1) tagged part: items most recently (re)observed during wake are
        preferentially replayed (recent experience dominates replay,
        Wilson & McNaughton 1994; tags decay, Frey & Morris 1997), drawn
        randomly from a window of the most recent ones so the same few
        items do not monopolize the slots;
    (2) coverage part: uniform random probes over the role's id range, so
        every hypothesis -- old or new -- keeps a non-zero chance of being
        replayed (stochastic reactivation).
    """
    if n_wanted <= 0:
        return []
    out = []
    n_recent = min(n_wanted, int(round(n_wanted * _clamp(recent_ratio, 0.0, 1.0))))
    if n_recent > 0:
        window = con.execute(
            "SELECT id FROM context_hypotheses WHERE role=? AND COALESCE(origin,'')<>'sleep_encoded' "
            "ORDER BY updated_at DESC, id DESC LIMIT ?",
            (role, max(n_recent * 4, n_recent)),
        ).fetchall()
        ids = [_to_int(r[0]) for r in window if _to_int(r[0]) not in used]
        rnd.shuffle(ids)
        for sid in ids[:n_recent]:
            out.append(sid); used.add(sid)
    lo = _to_int(con.execute("SELECT MIN(id) FROM context_hypotheses WHERE role=?", (role,)).fetchone()[0], 0)
    hi = _to_int(con.execute("SELECT MAX(id) FROM context_hypotheses WHERE role=?", (role,)).fetchone()[0], 0)
    attempts = 0
    while len(out) < n_wanted and hi > 0 and attempts < n_wanted * 6:
        attempts += 1
        probe = rnd.randint(lo, hi)
        row = con.execute(
            "SELECT id FROM context_hypotheses WHERE role=? AND id>=? AND COALESCE(origin,'')<>'sleep_encoded' "
            "ORDER BY id LIMIT 1",
            (role, probe),
        ).fetchone()
        if row is None:
            continue
        sid = _to_int(row[0])
        if sid in used:
            continue
        out.append(sid); used.add(sid)
    return out


def _build_candidate_pool(con, pool_size, anchor_ratio, context_hypotheses_min_novel_ratio=0.3,
                           novel_fairness_recentering_enabled=True, novel_fairness_recenter_target=0.5):
    # Three replay tracks with their own neuromodulated capacity (anchors,
    # tagged survivors, novel items; see _track_shares). Novel items are
    # sampled per role (_sample_role) and enter with an encoding strength
    # from their own repetition history, so repeated structure consolidates
    # more reliably than one-off noise.
    # Literatur: Mattar & Daw 2018; Schapiro et al. 2018
    neuromod = _read_neuromod(con)
    state = _read_kv(con, "phase7d_state")
    phase6b_state = _read_kv(con, "phase6b_state")
    current_cycle = _to_int(state.get("cycle_count"), 0) + 1
    rnd = _learning_clock.rng("phase7d", "pool:%d" % pool_size)

    s_a, s_s, s_n = _track_shares(con, neuromod)
    n_anchor_target = int(round(pool_size * s_a))
    n_surv_target = int(round(pool_size * s_s))
    out = []
    used_context_ids = set()

    anchor_rows = []
    if n_anchor_target > 0 and _table_exists(con, "phase6b_anchor_pool"):
        anchor_rows = con.execute(
            "SELECT id,stability_score FROM phase6b_anchor_pool "
            "WHERE active=1 ORDER BY stability_score DESC,last_replayed_at ASC,id ASC LIMIT ?",
            (n_anchor_target,),
        ).fetchall()
        for row in anchor_rows:
            out.append({"source_table": "phase6b_anchor_pool",
                        "source_id": _to_int(row[0]),
                        "is_anchor": True,
                        "base_score": _clamp(_to_float(row[1], 0.5))})

    checkpoint = _to_int(phase6b_state.get("phase7d_survivor_anchor_checkpoint_id"), 0)
    reactivation_capacity = max(0, n_surv_target + (n_anchor_target - len(anchor_rows)))
    tag_window = max(1, int(round(_modulated(_get_sw(con, "survivor_tag_window_cycles", 300),
                                             _get_sw(con, "tag_dopamine_gain", 0.5),
                                             neuromod["dopamine"]))))
    reactivated = []
    if reactivation_capacity > 0 and _table_exists(con, "phase7d_consolidation_survivors"):
        active_anchor_sources = set()
        if _table_exists(con, "phase6b_anchor_pool"):
            active_anchor_sources = {
                _to_int(row[0]) for row in con.execute(
                    "SELECT source_id FROM phase6b_anchor_pool "
                    "WHERE active=1 AND source_table='context_hypotheses'"
                ).fetchall()
            }
        rows = con.execute(
            "SELECT s.source_id, COUNT(DISTINCT s.cycle_index) AS survived_cycles, MAX(s.cycle_index) AS last_cycle "
            "FROM phase7d_consolidation_survivors s "
            "JOIN context_hypotheses h ON h.id=s.source_id "
            "WHERE s.id>? AND s.reinforced=1 AND s.source_table='context_hypotheses' "
            "AND h.role LIKE 'uncertain_%' "
            "GROUP BY s.source_id "
            "HAVING COUNT(DISTINCT s.cycle_index) IN (1,2) AND MAX(s.cycle_index)<? AND MAX(s.cycle_index)>=?",
            (checkpoint, current_cycle, current_cycle - tag_window),
        ).fetchall()
        candidates = [(_to_int(r[0]), _to_int(r[1]), _to_int(r[2])) for r in rows
                      if _to_int(r[0]) not in active_anchor_sources]
        # Closer to capture first (2 survivals before 1), then the most
        # recently tagged (older tags are closer to decaying).
        candidates.sort(key=lambda item: (-item[1], -item[2], item[0]))
        for sid, _level, _last in candidates[:reactivation_capacity]:
            reactivated.append({"source_table": "context_hypotheses",
                                "source_id": sid,
                                "is_anchor": False,
                                "base_score": 0.5})
            used_context_ids.add(sid)
    out.extend(reactivated)

    n_novel = max(0, pool_size - len(out))
    ratio = _clamp(_to_float(context_hypotheses_min_novel_ratio, 0.3), 0.0, 1.0)
    n_context_reserved = min(n_novel, int(math.ceil(n_novel * ratio)))
    n_novel_phase5g_cap = max(0, n_novel - n_context_reserved)

    novel = []
    if n_novel_phase5g_cap > 0 and _table_exists(con, "phase5g_experiment_outcomes"):
        c = set(_columns(con, "phase5g_experiment_outcomes"))
        sc = "effectiveness_score" if "effectiveness_score" in c else ("outcome_score" if "outcome_score" in c else None)
        idc = "id" if "id" in c else "rowid"
        sql = "SELECT " + idc + ((", " + sc) if sc else "") + " FROM phase5g_experiment_outcomes "
        if sc:
            sql += "ORDER BY " + sc + " ASC "
        sql += "LIMIT ?"
        for row in con.execute(sql, (n_novel_phase5g_cap,)).fetchall():
            base = _clamp(1.0 - _to_float(row[1], 0.5)) if sc else 0.5
            novel.append({"source_table": "phase5g_experiment_outcomes",
                          "source_id": _to_int(row[0]),
                          "is_anchor": False,
                          "base_score": base})

    remaining = max(0, n_novel - len(novel))
    role_fill = {}
    if remaining > 0 and _table_exists(con, "context_hypotheses"):
        # Lexical boundaries take part in replay with their own role quota;
        # phase7d_state.lexical_boundary_pool_isolated='true' excludes them.
        isolate_lexical = str(state.get("lexical_boundary_pool_isolated", "false")).strip().lower() == "true"
        # Word level (lexical_mode=units): boundary hypotheses are no longer
        # encoded in wake, so they lose their novel replay quota (no wake tag,
        # no replay priority; Frey & Morris 1997, Redondo & Morris 2011).
        # Already tagged boundaries can still finish on the tagged track.
        if not isolate_lexical and _word_units_active(con):
            isolate_lexical = True
        shares = {"uncertain_hypothesis": _clamp(_get_sw(con, "sentence_role_min_quota", 0.5)),
                  "uncertain_relation_hypothesis": _clamp(_get_sw(con, "relation_role_share", 0.25))}
        if not isolate_lexical:
            shares["uncertain_lexical_boundary"] = _clamp(_get_sw(con, "lexical_role_share", 0.25))
        total_share = sum(shares.values()) or 1.0
        recent_ratio = _modulated(_get_sw(con, "recent_tag_ratio", 0.6),
                                  _get_sw(con, "tag_dopamine_gain", 0.5), neuromod["dopamine"])
        quotas = {role: int(round(remaining * share / total_share)) for role, share in shares.items()}
        picked = []
        for role, quota in quotas.items():
            ids = _sample_role(con, role, quota, used_context_ids, rnd, recent_ratio)
            role_fill[role] = len(ids)
            picked.extend(ids)
        # Hand unused capacity (a role with too few hypotheses) to the others.
        for role in shares:
            spare = remaining - len(picked)
            if spare <= 0:
                break
            extra = _sample_role(con, role, spare, used_context_ids, rnd, recent_ratio)
            role_fill[role] = role_fill.get(role, 0) + len(extra)
            picked.extend(extra)
        if picked:
            ev_rows = {}
            for start in range(0, len(picked), 500):
                part = picked[start:start + 500]
                for hid, ev in con.execute(
                        "SELECT id, evidence_count FROM context_hypotheses WHERE id IN (" +
                        ",".join("?" for _ in part) + ")", part).fetchall():
                    ev_rows[_to_int(hid)] = ev
            for sid in picked:
                novel.append({"source_table": "context_hypotheses",
                              "source_id": sid,
                              "is_anchor": False,
                              "base_score": _clamp(0.3 + 0.4 * _hypothesis_strength(ev_rows.get(sid, 0)))})
        _kv_set(con, "phase7d_state", "context_fallback_sampler", "prioritized_tag_and_coverage_v1")
        _kv_set(con, "phase7d_state", "context_fallback_batch_size", len(picked))
        _kv_set(con, "phase7d_state", "novel_role_fill", json.dumps(role_fill, sort_keys=True))

    out.extend(novel)

    resolved_strength, strength_source = _read_novel_fairness_strength(
        con, novel_fairness_recentering_enabled, novel_fairness_recenter_target
    )
    _recenter_novel_fairness(
        out,
        target_mean=_clamp(_to_float(novel_fairness_recenter_target, 0.5)),
        strength=resolved_strength,
    )
    _kv_set(con, "phase7d_state", "novel_fairness_strength_applied", resolved_strength)
    _kv_set(con, "phase7d_state", "novel_fairness_strength_source", strength_source)

    _kv_set(con, "phase7d_state", "three_track_pool", "anchor_tagged_novel_prioritized_v2")
    _kv_set(con, "phase7d_state", "track_shares", json.dumps(
        {"anchor": round(s_a, 4), "tagged": round(s_s, 4), "novel": round(s_n, 4)}, sort_keys=True))
    _kv_set(con, "phase7d_state", "survivor_tag_window_applied", tag_window)
    _kv_set(con, "phase7d_state", "reactivation_capacity", reactivation_capacity)
    _kv_set(con, "phase7d_state", "reactivation_selected", len(reactivated))
    _kv_set(con, "phase7d_state", "novel_selected", len(novel))
    _kv_set(con, "phase7d_state", "anchor_selected", len(anchor_rows))
    return out

def _run_slow_wave_sleep(con, cycle_index, neuromod, adenosine_level):
    n_osc = int(_get_sw(con, "n_oscillations", 5)); size = int(_get_sw(con, "up_state_reactivation_size", 30))
    anchor_ratio = _get_sw(con, "anchor_interleave_ratio", 0.3); down_scale = _get_sw(con, "down_state_scale", 0.9)
    bdnf = neuromod.get("bdnf", 0.5)
    reinforce_delta = max(0.0, _modulated(_get_sw(con, "reinforce_delta", 0.02), _get_sw(con, "bdnf_reinforce_gain", 1.0), bdnf))
    weaken_delta = _get_sw(con, "weaken_delta", 0.01)
    pool_factor = _get_sw(con, "reactivation_pool_factor", 4.0)
    surv_ratio = _clamp(_modulated(_get_sw(con, "survival_consistency_ratio", 0.6), -_get_sw(con, "bdnf_survival_gain", 0.3), bdnf), 0.3, 0.9)
    min_part_ratio = _get_sw(con, "min_participation_ratio", 0.4)
    thr_floor = _get_sw(con, "activity_threshold_floor", 0.15)
    sp_base = _get_sw(con, "selection_pressure_base", 0.5)
    sp_gaba = _get_sw(con, "selection_pressure_gaba_gain", 0.6)
    sp_glu = _get_sw(con, "selection_pressure_glu_gain", 0.4)
    sp_ach = _get_sw(con, "selection_pressure_ach_gain", 0.5)
    ctx_min_novel_ratio = _get_sw(con, "context_hypotheses_min_novel_ratio", 0.3)
    fairness_enabled = _get_sw(con, "novel_fairness_recentering_enabled", 1.0) != 0.0
    fairness_target = _get_sw(con, "novel_fairness_recenter_target", 0.5)
    now = _now(); rnd = _learning_clock.rng("phase7d", "selection:%d" % cycle_index)
    glu = neuromod["glutamate"]; gaba = neuromod["gaba"]; ach = neuromod["acetylcholine"]
    # self-regulating selection pressure from the system's own neuromodulator state
    sel_pressure = _clamp(sp_base + sp_gaba * gaba - sp_glu * glu)
    # Sleep consolidation gain (v8_encoding_rate.py): after a long, loaded or
    # surprising wake period more new traces survive (Huber et al. 2004;
    # Redondo & Morris 2011). Anchors keep the plain selection pressure.
    gain = encoding_rate.sleep_gain()
    sel_eff = sel_pressure if gain == 1.0 else _clamp(sel_pressure - 0.5 * (gain - 1.0), 0.05, 0.95)
    pool_size = max(size, int(size * pool_factor))
    pool = _build_candidate_pool(con, pool_size, anchor_ratio, ctx_min_novel_ratio,
                                  fairness_enabled, fairness_target)
    if not pool:
        con.execute("INSERT INTO phase7d_slow_wave_cycles(created_at,cycle_index,n_oscillations,adenosine_level,up_state_avg_activity,down_state_scale,candidates_reactivated,candidates_survived,anchors_interleaved,reinforced,weakened,reason,selection_pressure,adaptive_threshold_avg,pool_size,candidates_participated) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (now, int(cycle_index), n_osc, float(adenosine_level), 0.0, float(down_scale), 0, 0, 0, 0, 0, "empty_pool", float(sel_pressure), 0.0, pool_size, 0))
        _set_sw(con, "total_slow_wave_sleeps", int(_get_sw(con, "total_slow_wave_sleeps", 0)) + 1); con.commit()
        return {"n_oscillations": n_osc, "pool_size": pool_size, "candidates": 0, "survivors": 0, "reinforced": 0, "weakened": 0, "anchors_interleaved": 0, "selection_pressure": round(sel_pressure,4), "adaptive_threshold_avg": 0.0, "up_state_avg_activity": 0.0, "reason": "empty_pool"}
    participation = {}; active_cnt = {}; meta = {}; anchors_interleaved = 0; thresholds = []
    for osc in range(1, n_osc + 1):
        acts = []
        for it in pool:
            noise = (rnd.random() - 0.5) * 0.3
            a = _clamp(it["base_score"] * (0.6 + 0.5 * glu) * (1.0 - 0.3 * gaba) * (1.0 - sp_ach * (ach - 0.5)) + noise + (0.12 if it["is_anchor"] else 0.0))
            acts.append((it, a))
        # Efraimidis-Spirakis weighted sampling without replacement
        keyed = [(rnd.random() ** (1.0 / max(1e-6, a)), it, a) for (it, a) in acts]
        keyed.sort(key=lambda x: x[0], reverse=True)
        selected = keyed[:size]
        sel_acts = sorted(a for (_k, _it, a) in selected)
        threshold = max(thr_floor, _quantile(sel_acts, sel_pressure)); thresholds.append(threshold)
        threshold_new = threshold if sel_eff == sel_pressure else max(thr_floor, _quantile(sel_acts, sel_eff))
        # Down-selection threshold per memory population (anchors, strategy
        # experiments, context hypotheses): anchors are interleaved to protect
        # old knowledge, not to compete with new memories for consolidation.
        # Literatur: McClelland et al. 1995; Tononi & Cirelli 2014
        by_group = {}
        for _k, it, a in selected:
            by_group.setdefault("anchor" if it["is_anchor"] else it["source_table"], []).append(a)
        group_thr = {g: (max(thr_floor, _quantile(sorted(v), sel_pressure if g == "anchor" else sel_eff)) if len(v) >= 3
                         else (threshold if g == "anchor" else threshold_new))
                     for g, v in by_group.items()}
        for _k, it, a in selected:
            key = (it["source_table"], it["source_id"])
            if it["is_anchor"]: anchors_interleaved += 1
            participation[key] = participation.get(key, 0) + 1
            act = 1 if a >= group_thr["anchor" if it["is_anchor"] else it["source_table"]] else 0
            if act: active_cnt[key] = active_cnt.get(key, 0) + 1
            meta[key] = {"is_anchor": it["is_anchor"], "last_activity": a}
            con.execute("INSERT INTO phase7d_up_state_events(created_at,cycle_index,oscillation_index,source_table,source_id,activity_score,is_anchor,active_flag) VALUES(?,?,?,?,?,?,?,?)",
                        (now, int(cycle_index), osc, it["source_table"], int(it["source_id"]), float(a), 1 if it["is_anchor"] else 0, act))
    min_part = max(1, int(round(min_part_ratio * n_osc)))
    reinforced = 0; weakened = 0; survivors = []
    for key, part in participation.items():
        st, sid = key; ac = active_cnt.get(key, 0); consistency = ac / max(1, part)
        if part >= min_part and consistency >= surv_ratio:
            reinforced += 1; survivors.append(key)
            if st == "phase6b_anchor_pool" and _table_exists(con, "phase6b_anchor_pool"):
                con.execute("UPDATE phase6b_anchor_pool SET stability_score=MIN(1.0,COALESCE(stability_score,0)+?) WHERE id=?", (reinforce_delta, int(sid)))
            con.execute("INSERT INTO phase7d_consolidation_survivors(created_at,cycle_index,source_table,source_id,up_states_survived,final_consistency,reinforced) VALUES(?,?,?,?,?,?,1)",
                        (now, int(cycle_index), st, int(sid), int(ac), float(consistency)))
        else:
            weakened += 1
            if st == "phase6b_anchor_pool" and _table_exists(con, "phase6b_anchor_pool"):
                con.execute("UPDATE phase6b_anchor_pool SET stability_score=MAX(0.0,COALESCE(stability_score,0)-?) WHERE id=?", (weaken_delta, int(sid)))
    up_avg = sum(m["last_activity"] for m in meta.values()) / max(1, len(meta))
    thr_avg = sum(thresholds) / max(1, len(thresholds))
    con.execute("INSERT INTO phase7d_slow_wave_cycles(created_at,cycle_index,n_oscillations,adenosine_level,up_state_avg_activity,down_state_scale,candidates_reactivated,candidates_survived,anchors_interleaved,reinforced,weakened,reason,selection_pressure,adaptive_threshold_avg,pool_size,candidates_participated) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (now, int(cycle_index), n_osc, float(adenosine_level), float(up_avg), float(down_scale), len(participation), len(survivors), anchors_interleaved, reinforced, weakened, "self_regulating_slow_wave_sleep", float(sel_pressure), float(thr_avg), pool_size, len(participation)))
    _set_sw(con, "total_slow_wave_sleeps", int(_get_sw(con, "total_slow_wave_sleeps", 0)) + 1)
    _set_sw(con, "total_reinforced", int(_get_sw(con, "total_reinforced", 0)) + reinforced)
    _set_sw(con, "total_weakened", int(_get_sw(con, "total_weakened", 0)) + weakened)
    con.commit()
    return {"n_oscillations": n_osc, "pool_size": pool_size, "candidates": len(participation), "survivors": len(survivors),
            "reinforced": reinforced, "weakened": weakened, "anchors_interleaved": anchors_interleaved,
            "selection_pressure": round(sel_pressure, 4), "adaptive_threshold_avg": round(thr_avg, 4), "up_state_avg_activity": round(up_avg, 4)}

def run_phase7d_cycle(db_or_obj=None, cycle_index=None):
    con = resolve_db(db_or_obj); ensure_schema(con)
    missing = _self_check_schema(con)
    if missing: return {"phase": PHASE, "status": "schema_check_failed", "missing_columns": missing}
    initialize_slow_wave_parameters(con)
    if cycle_index is None:
        cycle_index = _to_int(_read_kv(con, "phase7d_state").get("cycle_count"), 0) + 1
    neuromod = _read_neuromod(con); ade = _get_adenosine_level(con)
    switch = _read_kv(con, "cooperative_sleep_wake_state") if _table_exists(con, "cooperative_sleep_wake_state") else {}
    sleep_state = "sleep" if str(switch.get("state", "wake")).strip().lower() == "sleep" else "wake"
    if sleep_state == "sleep":
        sw = _run_slow_wave_sleep(con, cycle_index, neuromod, ade); status = "slow_wave_sleep_executed"
    else:
        sw = {"skipped": True, "reason": "sleep_switch_is_wake", "adenosine": ade}; status = "awake_no_slow_wave"
    for k, v in [("cycle_count", cycle_index), ("last_cycle_at", _now()), ("phase", PHASE), ("phase_version", PHASE_VERSION),
                 ("learning_mode", LEARNING_MODE), ("no_word_blacklists", True), ("direct_fact_writes", "disabled"),
                 ("direct_relation_writes", "disabled"), ("fact_promotion", "disabled"), ("slow_wave_sleep", True)]:
        _kv_set(con, "phase7d_state", k, v)
    con.commit()
    return {"phase": PHASE, "cycle_index": cycle_index, "status": status, "slow_wave": sw,
            "safety": {"direct_fact_writes": "disabled", "direct_relation_writes": "disabled", "fact_promotion": "disabled", "no_word_blacklists": True, "slow_wave_sleep": True}}

def _run_downstream_cycle(self, progress):
    for mn in ("v8_phase7c_adaptive_boundaries_and_ei_balance_release", "v8_phase7b1_wake_chain_bridge_release",
               "v8_phase7b_endocannabinoid_retrograde_gain_control_release", "v8_phase7a_adenosine_homeostat_release",
               "v8_phase6d_saturation_homeostasis_and_meta_metaplasticity_release", "v8_phase6c_bias_persistence_and_self_regulating_meta_release",
               "v8_phase6b_sleep_replay_effectiveness_and_plasticity_adjustment_release", "v8_phase6a_neuromodulated_sleep_replay_and_meta_plasticity_release"):
        try:
            m = __import__("ki_system." + mn, fromlist=["managed_cycle"])
            if hasattr(m, "managed_cycle") and m.managed_cycle is not managed_cycle:
                return m.managed_cycle(self, progress), mn
        except Exception:
            continue
    return None, None

def managed_cycle(self, progress=None):
    downstream, dmod = _run_downstream_cycle(self, progress)
    try:
        db = resolve_db(self); p7d = run_phase7d_cycle(db)
    except Exception as exc:
        p7d = {"status": "phase7d_error", "error": str(exc), "phase": PHASE}
    return {"phase": PHASE, "downstream_module": dmod, "downstream_result": downstream, "phase7d_result": p7d}

def managed_run(self, cycles=1, progress=None):
    res = []
    try: cycles = int(cycles or 1)
    except Exception: cycles = 1
    for _ in range(max(1, cycles)): res.append(managed_cycle(self, progress))
    return {"phase": PHASE, "cycles": len(res), "results": res}

def autoload(AutonomousLoop):
    AutonomousLoop.cycle = managed_cycle; AutonomousLoop.run = managed_run
    AutonomousLoop.phase7d_slow_wave_sleep_substructure_release = True
    AutonomousLoop._phase7d_slow_wave_sleep_substructure_release = True
    AutonomousLoop.slow_wave_sleep = True
    for f in ("phase7c_adaptive_boundaries_and_ei_balance_release", "phase7b1_wake_chain_bridge_release",
              "phase7b_endocannabinoid_retrograde_gain_control_release", "phase7a_adenosine_homeostat_release",
              "phase6d_saturation_homeostasis_and_meta_metaplasticity_release", "phase6c_bias_persistence_and_self_regulating_meta_release",
              "phase6b_sleep_replay_effectiveness_and_plasticity_adjustment_release", "phase6a_neuromodulated_sleep_replay_and_meta_plasticity_release",
              "no_word_blacklists", "adaptive_boundaries", "ei_balance", "sigmoid_soft_clipping", "adenosine_homeostat",
              "endocannabinoid_retrograde_gain_control", "wake_chain_bridge", "saturation_homeostasis", "meta_metaplasticity", "self_regulating_meta_parameters"):
        if not hasattr(AutonomousLoop, f): setattr(AutonomousLoop, f, True)
    AutonomousLoop.learning_mode = LEARNING_MODE; AutonomousLoop.fact_promotion = "disabled"
    AutonomousLoop.direct_fact_writes = "disabled"; AutonomousLoop.direct_relation_writes = "disabled"
    return AutonomousLoop
