import itertools, numpy as np, pandas as pd
import slib as S
pd.set_option("display.width", 220)
a = S.Asset("BTCUSDT")
base = a.run(short=None)
sig = a.short_signals(ent=48, ex=192, macro=a.w55bear)
cand = a.run(short=sig, s_sl=0.05, s_be=0.03, s_tp=0.75)
yb, yc = S.yearly(a, base), S.yearly(a, cand)
bh = {y: v for y, v in __import__("alib").bh_yearly("BTCUSDT").items()}
print("year  long-only  long+short  BTC")
for y in yb: print(y, f"{yb[y]:9.1f} {yc[y]:10.1f} {bh.get(y, float('nan')):7.1f}")
br, te, tx, tr, td, side = cand
m = np.isin(tx, np.where(a.mask)[0])
sh = pd.DataFrame({"entry": a.df.t.iloc[te[(td == -1) & m]].values, "exit": a.df.t.iloc[tx[(td == -1) & m]].values, "ret%": tr[(td == -1) & m] * 100})
sh["year"] = pd.to_datetime(sh.entry).dt.year
print("\nshort trades per year:\n", sh.groupby("year")["ret%"].agg(["count", "sum", lambda x: (x > 0).mean() * 100]).round(1))
print("\nall short trades:\n", sh.round(2).to_string(index=False))
# lost long trades because a short was open
lb = set(base[1]); lc = set(te[td == 1])
lost = sorted(lb - lc)
lost_ret = [base[3][list(base[1]).index(e)] * 100 for e in lost]
print(f"\nlong trades skipped because a short was open: {len(lost)}, their returns sum {sum(lost_ret):.1f}% (compounded {(np.prod([1+r/100 for r in lost_ret])-1)*100:.1f}%)")
# drawdown location
eq = np.cumprod(1 + cand[0][a.mask]); pk = np.maximum.accumulate(eq); i = np.argmin(eq / pk); j = np.argmax(eq[:i + 1])
tcs = a.df.tc[a.mask].reset_index(drop=True)
print("combined MDD", round((eq[i] / pk[i] - 1) * 100, 1), "from", tcs[j], "to", tcs[i])
eqb = np.cumprod(1 + base[0][a.mask]); print("long-only equity drop over same window", round((eqb[i] / eqb[j] - 1) * 100, 1))
# bootstrap: is the mean short trade > 0?
r = sh["ret%"].to_numpy() / 100
rng = np.random.default_rng(7); boots = rng.choice(r, (20000, len(r))).mean(1)
print(f"\nshort expectancy {r.mean()*100:.2f}%/trade, n={len(r)}, bootstrap P(mean<=0) = {(boots <= 0).mean():.3f}, 90% CI [{np.percentile(boots,5)*100:.2f}%, {np.percentile(boots,95)*100:.2f}%]")
print("excluding the single best trade:", round(np.sort(r)[:-1].mean() * 100, 2), "%/trade; compounded", round((np.prod(1 + np.sort(r)[:-1]) - 1) * 100, 1), "%")
# neighbourhood
rows = []
for ent, ex, sl, be in itertools.product((36, 48, 60), (144, 192, 288), (0.04, 0.05, 0.06, 0.08), (0.02, 0.03, 0.04)):
    s2 = a.short_signals(ent=ent, ex=ex, macro=a.w55bear)
    st = {p: S.stats(a, a.run(short=s2, s_sl=sl, s_be=be, s_tp=0.75), p) for p in ("is", "oos")}
    rows.append(dict(ent=ent, ex=ex, sl=sl, be=be, S_is=st["is"]["S_sum"], S_oos=st["oos"]["S_sum"], cal_is=st["is"]["calmar"], cal_oos=st["oos"]["calmar"]))
nb = pd.DataFrame(rows)
print(f"\nneighbourhood (108 configs around it): short profitable IS {np.mean(nb.S_is>0)*100:.0f}%, OOS {np.mean(nb.S_oos>0)*100:.0f}%, both {np.mean((nb.S_is>0)&(nb.S_oos>0))*100:.0f}%")
print(f"combined calmar >= long-only (IS 2.41 / OOS 1.34): IS {np.mean(nb.cal_is>=2.41)*100:.0f}%, OOS {np.mean(nb.cal_oos>=1.34)*100:.0f}%")
print("median short compounded IS/OOS:", round(nb.S_is.median(), 1), round(nb.S_oos.median(), 1))
# funding impact on candidate
cn = a.run(short=sig, s_sl=0.05, s_be=0.03, s_tp=0.75, funding=False)
print("\nfunding effect on short sleeve: with", round(S.stats(a, cand)["S_sum"], 1), "| without", round(S.stats(a, cn)["S_sum"], 1))
