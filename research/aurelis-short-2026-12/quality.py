import numpy as np, pandas as pd
import slib as S
pd.set_option("display.width", 220)
for sym in ("BTCUSDT", "ETHUSDT"):
    a = S.Asset(sym)
    sig = a.short_signals(ent=48, ex=192, macro=a.w55bear)
    br, te, tx, tr, td, side = a.run(short=sig, s_sl=0.05, s_be=0.03, s_tp=0.75, s_trail=0.10)
    m = (td == -1) & np.isin(tx, np.where(a.mask)[0])
    e, x, r = te[m], tx[m], tr[m]
    f = a.f
    dist200 = (a.c[e] / f["sma200_d"][e] - 1) * 100
    distw55 = (f["cw"][e] / f["ma55_w"][e] - 1) * 100
    t = pd.DataFrame({"entry": a.df.t.iloc[e].dt.strftime("%Y-%m-%d").values, "ret%": r * 100, "days": (x - e) / 48,
                      "mom90%": a.mom90[e] * 100, "mom30%": a.mom30[e] * 100, "vs_D200%": dist200, "wk_vs_MA55%": distw55,
                      "vol30%": f["vol30"][e] * 100})
    w, l = t[t["ret%"] > 0.1], t[t["ret%"] < -0.1]
    be = t[(t["ret%"].abs() <= 0.1)]
    rng = np.random.default_rng(3); boots = rng.choice(r, (20000, len(r))).mean(1)
    print(f"\n===== {sym}: short trades (w55 bear, 48-bar breakdown, 192-bar exit, 5% stop, BE 3%, trail 10%)")
    print(f"n={len(t)}  win {len(w)} ({len(w)/len(t)*100:.0f}%)  breakeven {len(be)}  loss {len(l)}  "
          f"avg win {w['ret%'].mean():.2f}%  avg loss {l['ret%'].mean():.2f}%  expectancy {t['ret%'].mean():.2f}%/trade  "
          f"P(mean<=0) bootstrap {(boots<=0).mean():.3f}")
    print("top 3 winners share of total profit:", round(np.sort(r)[-3:].sum() / r[r > 0].sum() * 100, 1), "%")
    print("median entry features  winners | losers | breakevens")
    for col in ("mom90%", "mom30%", "vs_D200%", "wk_vs_MA55%", "vol30%", "days"):
        print(f"  {col:12} {w[col].median():8.1f} {l[col].median():8.1f} {be[col].median():8.1f}")
    print(t.groupby(t.entry.str[:4])["ret%"].agg(["count", "sum", lambda s: (s > 0.1).mean() * 100]).round(1).rename(columns={"<lambda_0>": "win%"}))
