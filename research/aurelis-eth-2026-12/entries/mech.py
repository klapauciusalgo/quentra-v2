"""Mechanism check: baseline trades split by whether the breakout held N closes; per year (ETH and BTC)."""
from common import *
cp = lambda x: (np.prod(1 + x) - 1) * 100
for sym in ("ETHUSDT", "BTCUSDT"):
    m = T.Model(SID, sym); te, tx, tr = m.run(); c = m.c
    top_e, _ = A.window_levels(m.df, 36); yrs = m.df.t.iloc[te].dt.year.to_numpy()
    for n in (2, 3):
        held = np.array([(c[a + 1:a + n + 1] > top_e[a]).all() for a in te])
        print(f"\n{sym} N={n}: failed breakouts {(~held).sum()}/{len(te)}  ret failed {cp(tr[~held]):.1f}%  held {cp(tr[held]):.1f}%  "
              f"win failed {(tr[~held] > 0.001).mean()*100:.0f}% held {(tr[held] > 0.001).mean()*100:.0f}%")
        for y in range(2020, 2027):
            k = yrs == y
            print(f"  {y}: failed n={(~held & k).sum():2} {cp(tr[~held & k]):7.1f}%   held n={(held & k).sum():2} {cp(tr[held & k]):7.1f}%")
