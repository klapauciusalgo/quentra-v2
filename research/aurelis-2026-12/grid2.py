"""Round 2: best bull-mode exit (daily close < SMA50) + base exit swing + regime sizing."""
import itertools, time, sys
import numpy as np, pandas as pd
import alib as A
from base import df, f, c, entry, struct_exit, MACRO, STATE_EXIT

E0 = entry(); REG4 = np.nan_to_num(f["c4"] >= f["sma111_4"]).astype(bool)
D50 = STATE_EXIT["d50"]
rows = []
t0 = time.time()
for mname, exa, be_b, sl_b, hold, sz_b, sz_a in itertools.product(
        ("gc", "w55", "d200"), (96, 192), (0.0, 0.05), (0.08, 0.12), (0, 1), (1.0, 1.5, 2.0), (1.0, 0.5)):
    M = MACRO[mname]
    enter = E0 | (M & REG4 & ~D50) if hold else E0
    br, te, tx, tr, ts = A.run(df, enter=enter, exit_a=struct_exit(exa), exit_b=D50, use_b=M,
                               sl=np.where(M, sl_b, 0.05), be=np.where(M, be_b, 0.03),
                               size=np.where(M, sz_b, sz_a))
    r = A.summary(df, br, tx, tr)
    r.update(variant=f"{mname}|exA{exa}|be{be_b}|sl{sl_b}|hold{hold}|szB{sz_b}|szA{sz_a}", fam="R2")
    rows.append(r)
pd.DataFrame(rows).to_csv("grid2.csv", index=False)
print("done", len(rows), f"{time.time()-t0:.0f}s")
