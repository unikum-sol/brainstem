"""One-time compaction of the experiment and event logs.

Deletes log rows older than the last RETENTION_CYCLES learning cycles, keeps
the lifetime totals of the outcome summaries, and optionally runs VACUUM.

Usage (always on a copy first):
    python -m ki_system.compact_logs <db> [--cutoff-ts TS] [--vacuum]
Without --cutoff-ts the cutoff follows the learning clock (learning_clock.py),
which advances one tick per cycle:
- clock with at least RETENTION_CYCLES cycles: base + cycle - RETENTION_CYCLES;
- clock with fewer cycles: all clock cycles stay, and of the older wall-clock
  rows the remaining cycles at the old production pace of 11 s per cycle;
- no clock (database not run since 16 November 2026): the newest created_at
  of the outcome log minus RETENTION_CYCLES * 11 seconds.
"""
import argparse
import sqlite3
import time

from ki_system.v8_log_retention import LOG_TABLES, OUTCOMES, OUTCOME_DELETE_TRIGGER, RETENTION_CYCLES, ensure_schema


def _cols(con, t):
    return {r[1] for r in con.execute("PRAGMA table_info(" + t + ")")}


WALL_SECONDS_PER_CYCLE = 11


def default_cutoff(con, retention: int = RETENTION_CYCLES):
    """Cutoff timestamp that keeps the last `retention` learning cycles."""
    clock = None
    if con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='learning_clock'").fetchone():
        rows = dict(con.execute("SELECT key, value FROM learning_clock").fetchall())
        if "base" in rows and "cycle" in rows:
            clock = (int(rows["base"]), int(rows["cycle"]))
    if clock is None:
        newest = con.execute("SELECT MAX(created_at) FROM " + OUTCOMES).fetchone()[0] or 0
        return int(newest) - retention * WALL_SECONDS_PER_CYCLE, "wall clock, no learning clock"
    base, cycle = clock
    if cycle >= retention:
        return base + cycle - retention, "learning clock"
    return base - (retention - cycle) * WALL_SECONDS_PER_CYCLE, "learning clock plus older wall-clock rows"


def compact(db_path: str, cutoff_ts: int = None, vacuum: bool = False) -> dict:
    con = sqlite3.connect(db_path, timeout=60)
    t0 = time.time()
    rule = "given"
    if cutoff_ts is None:
        cutoff_ts, rule = default_cutoff(con)
    report = {"cutoff_ts": cutoff_ts, "cutoff_rule": rule, "deleted": {}}
    trig = con.execute("SELECT sql FROM sqlite_master WHERE type='trigger' AND name=?", (OUTCOME_DELETE_TRIGGER,)).fetchone()
    con.execute("BEGIN")
    if trig:
        con.execute("DROP TRIGGER " + OUTCOME_DELETE_TRIGGER)
    for t in LOG_TABLES:
        if not con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (t,)).fetchone():
            continue
        if "created_at" not in _cols(con, t):
            report["deleted"][t] = "no created_at, skipped"
            continue
        upto = con.execute("SELECT MAX(rowid) FROM " + t + " WHERE created_at < ?", (cutoff_ts,)).fetchone()[0]
        n = con.execute("DELETE FROM " + t + " WHERE rowid <= ?", (upto,)).rowcount if upto is not None else 0
        report["deleted"][t] = n
    if trig:
        con.execute(trig[0])
    ensure_schema(con)
    con.commit()
    report["delete_seconds"] = round(time.time() - t0, 1)
    if vacuum:
        t1 = time.time()
        con.execute("VACUUM")
        report["vacuum_seconds"] = round(time.time() - t1, 1)
    report["quick_check"] = con.execute("PRAGMA quick_check").fetchone()[0]
    con.close()
    return report


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("db")
    ap.add_argument("--cutoff-ts", type=int, default=None)
    ap.add_argument("--vacuum", action="store_true")
    a = ap.parse_args()
    print(compact(a.db, a.cutoff_ts, a.vacuum))
