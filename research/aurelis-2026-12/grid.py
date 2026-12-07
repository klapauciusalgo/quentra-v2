"""Aurelis improvement grid. Selection on IS (2020-2023), verification on OOS (2024-2026)."""
import itertools, sys, time
import numpy as np, pandas as pd
import alib as A
from base import df, f, c, entry, struct_exit, MACRO, STATE_EXIT

N = len(c)
ATR4 = f["atr4"]
E0 = entry(); X0 = struct_exit()
rows = []


def go(name, fam, **kw):
    br, te, tx, tr, ts = A.run(df, trail=ATR4, **kw)
    r = A.summary(df, br, tx, tr); r.update(variant=name, fam=fam)
    rows.append(r)


t0 = time.time()
go("baseline", "base", enter=E0, exit_a=X0, sl=0.05, be=0.03)
# ---------------- A. one factor
for v in (48, 144, 192, 288, 480):
    go(f"ex={v}", "A", enter=E0, exit_a=struct_exit(v), sl=0.05, be=0.03)
for v in (0.0, 0.05, 0.08, 0.12):
    go(f"be={v}", "A", enter=E0, exit_a=X0, sl=0.05, be=v)
for v in (0.03, 0.08, 0.12, 0.0):
    go(f"sl={v}", "A", enter=E0, exit_a=X0, sl=v, be=0.03)
for v in (16, 24, 48, 72):
    go(f"ent={v}", "A", enter=entry(ent=v), exit_a=X0, sl=0.05, be=0.03)
for v in ("4h", "none", "d200", "4h_d200"):
    go(f"reg={v}", "A", enter=entry(reg=v), exit_a=X0, sl=0.05, be=0.03)
for k in (3, 5, 8):
    go(f"trail4hATRx{k}", "A", enter=E0, exit_a=X0, sl=0.05, be=0.03, trail_k=k)
print(f"A done {time.time()-t0:.0f}s", flush=True)

# ---------------- B. regime adaptive: bull-mode trades (macro true at entry) use exit B
EXITS_B = {f"state:{k}": v for k, v in STATE_EXIT.items() if k != "w55"}
EXITS_B.update({f"struct:{n}": struct_exit(n) for n in (192, 288, 480)})
EXITS_B.update({f"trail:{k}": None for k in (3, 5, 8)})
NEVER = np.zeros(N, bool)
ENTRY_B = {"brk_4h_1h": E0, "brk_4h": entry(reg="4h")}
for mname, M in MACRO.items():
    for (xn, xb), be_b, sl_b, (en_name, en_b), hold in itertools.product(
            EXITS_B.items(), (0.0, 0.05, 0.10), (0.05, 0.08, 0.12), ENTRY_B.items(), (False, True)):
        tk = 0.0
        if xn.startswith("trail:"):
            tk = float(xn.split(":")[1]); xb_sig = NEVER
        else:
            xb_sig = xb
        enter = np.where(M, en_b, E0)
        if hold:  # stay invested in macro bull: also enter whenever the 4H regime is bullish
            reg4 = np.nan_to_num(f["c4"] >= f["sma111_4"]).astype(bool)
            enter = enter | (M & reg4 & ~(xb_sig if not xn.startswith("trail") else NEVER))
        go(f"{mname}|{xn}|be{be_b}|sl{sl_b}|{en_name}|hold{int(hold)}", "B",
           enter=enter, exit_a=X0, exit_b=xb_sig, use_b=M,
           sl=np.where(M, sl_b, 0.05), be=np.where(M, be_b, 0.03), trail_k=np.where(M, tk, 0.0))
    print(f"B {mname} {len(rows)} rows {time.time()-t0:.0f}s", flush=True)
pd.DataFrame(rows).to_csv("grid.csv", index=False)
print("done", len(rows), f"{time.time()-t0:.0f}s")
