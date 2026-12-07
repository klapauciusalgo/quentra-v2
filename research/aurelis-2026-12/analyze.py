import pandas as pd, numpy as np
import alib as A
d = pd.read_csv("grid.csv")
b = A.bh_yearly()
for y in A.YEARS:
    d[f"x{y % 100}"] = d[f"y{y % 100}"] - b[y]
d["is_beat"] = sum((d[f"x{y}"] > 0).astype(int) for y in (20, 21, 22, 23))
d["oos_beat"] = sum((d[f"x{y}"] > 0).astype(int) for y in (24, 25, 26))
d["is_min_ex"] = d[["x20", "x21", "x22", "x23"]].min(axis=1)
pd.set_option("display.width", 300); pd.set_option("display.max_colwidth", 60)
cols = ["variant", "total", "cagr", "mdd", "is_calmar", "oos_calmar", "trades", "is_beat", "oos_beat", "y20", "y21", "y22", "y23", "y24", "y25", "y26"]
base = d[d.variant == "baseline"]
print("BASELINE"); print(base[cols].round(1).to_string(index=False))
B = d[d.fam == "B"]
print("\nTOP 25 by IS: beat years, then IS calmar (MDD better than -45%)")
sel = B[B.mdd > -45].sort_values(["is_beat", "is_calmar"], ascending=False).head(25)
print(sel[cols].round(1).to_string(index=False))
print("\nTOP 15 by IS calmar")
print(B.sort_values("is_calmar", ascending=False).head(15)[cols].round(1).to_string(index=False))
print("\nfactor averages (B): mean IS calmar / OOS calmar / total / beat years")
parts = B.variant.str.split("|", expand=True)
parts.columns = ["macro", "exitB", "beB", "slB", "entB", "hold"]
B2 = pd.concat([B.reset_index(drop=True), parts.reset_index(drop=True)], axis=1)
B2["beat_all"] = B2.is_beat + B2.oos_beat
for col in parts.columns:
    print(B2.groupby(col)[["is_calmar", "oos_calmar", "total", "mdd", "beat_all"]].mean().round(2), "\n")
print("BTC", {k: round(v, 1) for k, v in b.items()})
