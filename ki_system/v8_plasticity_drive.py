# -*- coding: utf-8 -*-
"""Driver of the tonic plasticity level (Phase 6a): a BCM-like potentiation
load instead of the gap pressure of the weakest items (advisory council of
18 November 2026, pre-registered in
Audits/Plastizitaet_Antrieb_Vorabregistrierung_2026-11-18.md).

Accumulated learning in wake lowers how easily synapses potentiate further:
learning occludes LTP (Rioult-Pedotti et al. 2000), wake drives net
potentiation and sleep scales it down (Vyazovskiy et al. 2008; Tononi &
Cirelli 2014; de Vivo et al. 2017), and in the BCM rule the modification
threshold slides up with recent activity (Bienenstock et al. 1982; Abraham &
Bear 1996; Cooper & Bear 2012). The load is the number of re-observations
the system processed in a wake cycle (from v8_encoding_rate); sleep lets the
load trace decay.

    x_n   = x / R,  R <- R + 0.01 (x - R)               wake only
    theta <- theta + 0.05 (x_n - theta)                  wake
    theta <- 0.93 theta                                  sleep (downscaling)
    theta_ref <- theta_ref + 0.005 (theta - theta_ref)   every cycle
    fresh plasticity = clamp(0.82 - 0.10 (theta - theta_ref))

The gap pressure, overlap and outcome of the weakest items no longer enter
the plasticity level; they still act on replay priority, noradrenaline and the
other biases. With driver 'legacy' the old formula is used unchanged.
"""
from ki_system import learning_clock
from ki_system import v8_encoding_rate as encoding_rate

STATE = "plasticity_drive_state"
DEFAULTS = {"driver": "bcm", "level": "0.82", "gain": "0.10", "load_ref_rate": "0.01", "trace_rate": "0.05",
            "sleep_decay": "0.07", "trace_ref_rate": "0.005", "trace_start": "0.55"}


def _f(v, d):
    try:
        return float(v)
    except (TypeError, ValueError):
        return d


def _clamp(x):
    return max(0.0, min(1.0, x))


def _kv(db):
    try:
        return dict(db.execute("SELECT key,value FROM " + STATE).fetchall())
    except Exception:
        return {}


def ensure_schema(db):
    db.execute("CREATE TABLE IF NOT EXISTS " + STATE + " (key TEXT PRIMARY KEY, value TEXT, updated_at INTEGER)")
    for k, v in DEFAULTS.items():
        db.execute("INSERT OR IGNORE INTO " + STATE + "(key,value,updated_at) VALUES(?,?,?)", (k, v, learning_clock.now()))


def _set(db, key, value):
    db.execute("INSERT INTO " + STATE + "(key,value,updated_at) VALUES(?,?,?) "
               "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
               (key, str(value), learning_clock.now()))


def fresh_plasticity(db, legacy_value, state):
    """Fresh plasticity of this cycle; state is 'wake' or 'sleep'."""
    ensure_schema(db)
    st = _kv(db)
    if st.get("driver", "bcm") != "bcm":
        return legacy_value
    p = {k: _f(st.get(k), _f(v, 0.0)) for k, v in DEFAULTS.items() if k != "driver"}
    theta = _f(st.get("theta"), p["trace_start"])
    theta_ref = _f(st.get("theta_ref"), p["trace_start"])
    cycle = learning_clock.cycle()
    if st.get("last_cycle") != str(cycle):
        if state != "sleep":
            cur = encoding_rate._current
            load = (cur["encoded"] + cur["skipped"]) if cur.get("cycle") == cycle else 0
            ref = _f(st.get("load_ref"), float(load) if load > 0 else 1.0)
            ref += p["load_ref_rate"] * (load - ref)
            ref = max(ref, 1.0)
            theta += p["trace_rate"] * (load / ref - theta)
            _set(db, "load_ref", round(ref, 6))
            _set(db, "last_load", load)
        else:
            theta *= (1.0 - p["sleep_decay"])
        theta_ref += p["trace_ref_rate"] * (theta - theta_ref)
        _set(db, "theta", round(theta, 6))
        _set(db, "theta_ref", round(theta_ref, 6))
        _set(db, "last_cycle", cycle)
    value = _clamp(p["level"] - p["gain"] * (theta - theta_ref))
    _set(db, "last_fresh", round(value, 6))
    return value
