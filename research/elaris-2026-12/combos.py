"""Combination + robustness grid for the consistent one-factor winners (tighter SL, earlier BE, vol targeting, faster entry)."""
import itertools, pandas as pd
import elaris_study as e

rows = []
for sym in ("BTCUSDT", "ETHUSDT"):
    for sl, be, vt, ent in itertools.product((0.04, 0.05, 0.06, 0.08), (0.035, 0.04, 0.045, 0.05), (0.0, 0.4), (8, 16)):
        rows.append(e.row(f"sl{sl}_be{be}_vt{vt}_ent{ent}", sym, sl=sl, be=be, vt=vt, ent=ent) | dict(sl=sl, be=be, vt=vt, ent=ent))
df = pd.DataFrame(rows); df.to_csv("combos.csv", index=False)
pd.set_option("display.width", 250)
cols = ["variant", "sym", "is_cagr", "is_mdd", "is_calmar", "oos_cagr", "oos_mdd", "oos_calmar", "full_cagr", "full_mdd", "full_calmar", "trades", "win"]
# BTC+ETH averaged calmar, ranked by IS only (selection uses IS; OOS shown for verification)
p = df.pivot_table(index=["sl", "be", "vt", "ent"], columns="sym", values=["is_calmar", "oos_calmar", "full_mdd", "full_cagr"])
p["is_avg"] = p["is_calmar"].mean(axis=1); p["oos_avg"] = p["oos_calmar"].mean(axis=1)
print(p.sort_values("is_avg", ascending=False).round(2).head(20).to_string())
print("\nbaseline row:"); print(p.loc[(0.08, 0.05, 0.0, 16)].round(2).to_string())
