import numpy as np, pandas as pd
import tlib as T
TRAILS = (0.0, 0.03, 0.05, 0.08, 0.10, 0.15, 0.20, 0.25, 0.30)
rows = []
for sym in ("BTCUSDT", "ETHUSDT"):
    for sid, cfg in T.ALGOS.items():
        m = T.Model(sid, sym)
        for tr in TRAILS:
            r = m.metrics(m.run(tr)); r.update(sym=sym[:3], algo=cfg["name"], trail=tr); rows.append(r)
        print(sym, cfg["name"], "done", flush=True)
d = pd.DataFrame(rows); d.to_csv("sweep.csv", index=False)
