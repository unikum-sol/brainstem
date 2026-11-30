"""One-time build of the word-unit statistics from the chunks Phase 0 has read.

The experience already happened (Phase 0 read every chunk up to its cursor);
only its representation changes (pre-registration
Audits/Wortbildung_Vorabregistrierung_2026-11-24.md, point 8). Counts grams of
length 2 to 4 in the same normalised text Phase 0 reads, writes
lexical_unit_grams and lexical_unit_contexts and the entropy scale.

Usage (always on a copy first):
    python -m ki_system.lexical_units_migrate <db>
Refuses to run when the statistics tables already hold rows.
"""
import json
import math
import sqlite3
import sys
import time

from ki_system import v8_lexical_units as lu
from ki_system.v8_phase0_lexical_boundary_observation_release import _norm


def migrate(db_path):
    t0 = time.time()
    con = sqlite3.connect(db_path, timeout=60)
    lu.ensure_schema(con)
    lu._ensure_replay_column(con)
    con.commit()
    if con.execute("SELECT 1 FROM " + lu.GRAMS + " LIMIT 1").fetchone():
        con.close()
        return {"status": "already_built"}
    row = con.execute("SELECT value FROM phase0_lexical_state WHERE key='cursor_chunk_id'").fetchone()
    cursor = int(row[0]) if row else 0
    counts = {}
    n_chunks = n_chars = 0
    for _cid, raw in con.execute("SELECT id, text FROM chunks WHERE id<=? ORDER BY id", (cursor,)):
        s = _norm(raw, 3000)
        if len(s) <= 3:
            continue
        n_chunks += 1; n_chars += len(s)
        for n in range(2, lu.NMAX + 2):
            for i in range(len(s) - n + 1):
                g = s[i:i + n]
                counts[g] = counts.get(g, 0) + 1
    t_count = time.time() - t0
    ctx = {}
    for g, c in counts.items():
        x = lu._xlx(c)
        for key in ((0, g[:-1]), (1, g[1:])):
            t, sl = ctx.get(key, (0, 0.0))
            ctx[key] = (t + c, sl + x)
    con.executemany("INSERT INTO " + lu.GRAMS + "(g,c) VALUES(?,?)", sorted(counts.items()))
    con.executemany("INSERT INTO " + lu.CTX + "(d,ctx,t,sl) VALUES(?,?,?,?)",
                    sorted((d, c, t, sl) for (d, c), (t, sl) in ctx.items()))
    sd = lu.refresh_sd(con)
    lu._set(con, "sd", json.dumps(sd))
    lu._set(con, "migrated_up_to_chunk_id", cursor)
    con.commit()
    out = {"status": "built", "cursor": cursor, "chunks": n_chunks, "chars": n_chars, "grams": len(counts),
           "contexts": len(ctx), "count_s": round(t_count, 1), "total_s": round(time.time() - t0, 1), "sd": sd}
    con.close()
    return out


if __name__ == "__main__":
    print(migrate(sys.argv[1]))
