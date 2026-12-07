import sys, pandas as pd, numpy as np
import alib as A
rows = []
exec(open("grid.py").read().split("print(f\"A done")[0].replace('rows = []', 'rows = []'))
d = pd.DataFrame(rows)
pd.set_option("display.width", 250)
cols = ["variant", "total", "cagr", "mdd", "is_calmar", "oos_calmar", "trades", "beat_up", "beat_dn", "y20", "y21", "y22", "y23", "y24", "y25", "y26"]
print(d[cols].round(1).to_string(index=False))
print("BTC", {k: round(v, 1) for k, v in A.bh_yearly().items()})
