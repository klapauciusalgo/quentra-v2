"""Generic in-sample selection, walk-forward and reporting over daily-return matrices."""
import json
import numpy as np, pandas as pd


class Pool:
    def __init__(self, parts):
        """parts: list of (npz_path, meta_parquet_path)."""
        btc, eth, metas = [], [], []
        for npz, mp in parts:
            z = np.load(npz)
            btc.append(z["btc"].astype(np.float32))
            eth.append(z["eth"].astype(np.float32))
            metas.append(pd.read_parquet(mp))
            self.days = pd.to_datetime(z["days"], unit="us")
        self.R = {"BTCUSDT": np.vstack(btc), "ETHUSDT": np.vstack(eth)}
        self.meta = pd.concat(metas, ignore_index=True)
        mins = np.where(self.meta.tf == "1d", 12, 25)
        self.ok = (self.meta[["btc_trades", "eth_trades"]].min(axis=1) >= mins).to_numpy()
        self.years = self.days.year.to_numpy()

    def span(self, a, b):
        return (self.days >= pd.Timestamp(a)) & (self.days < pd.Timestamp(b))

    @staticmethod
    def stats(r):
        r = r.astype(np.float64)
        eq = np.cumprod(1 + r, axis=-1)
        yrs = r.shape[-1] / 365.25
        last = eq[..., -1]
        cagr = np.where(last > 0, np.abs(last) ** (1 / yrs) - 1, -1)
        mdd = (eq / np.maximum.accumulate(eq, axis=-1) - 1).min(axis=-1)
        calmar = np.divide(cagr, np.abs(mdd), out=np.zeros_like(cagr), where=mdd < 0)
        sd = r.std(axis=-1)
        sharpe = np.divide(r.mean(axis=-1), sd, out=np.zeros_like(sd), where=sd > 0) * np.sqrt(365)
        return cagr, mdd, calmar, sharpe

    def score(self, a, b, rule="calmar"):
        m = self.span(a, b)
        parts = []
        for sym in self.R:
            cagr, mdd, calmar, sharpe = self.stats(self.R[sym][:, m])
            parts.append(calmar if rule == "calmar" else sharpe)
        return np.where(self.ok, np.minimum(*parts), -9)

    def pick(self, score, k, per_family=2):
        chosen, fams = [], {}
        for i in np.argsort(-score):
            if score[i] <= -9:
                break
            key = (self.meta.family[i], self.meta.tf[i])
            if fams.get(key, 0) >= per_family:
                continue
            chosen.append(int(i))
            fams[key] = fams.get(key, 0) + 1
            if len(chosen) == k:
                break
        return chosen

    def port(self, idx, mask, weights=None):
        w = np.ones(len(idx)) / len(idx) if weights is None else np.asarray(weights)
        per = {s: (self.R[s][idx][:, mask].astype(np.float64) * w[:, None]).sum(axis=0) for s in self.R}
        return per, (per["BTCUSDT"] + per["ETHUSDT"]) / 2

    def walk_forward(self, k, rule="calmar", lookback=3, start=2021, end=2026, per_family=2):
        per = {s: np.zeros(len(self.days)) for s in self.R}
        log = []
        for y in range(start, end + 1):
            idx = self.pick(self.score(f"{y - lookback}-01-01", f"{y}-01-01", rule), k, per_family)
            ym = self.span(f"{y}-01-01", f"{y + 1}-01-01")
            for s in self.R:
                per[s][ym] = self.R[s][idx][:, ym].astype(np.float64).mean(axis=0)
            log.append((y, idx))
        return per, log

    def row(self, label, per, port):
        out = {"portfolio": label}
        for name, r in (*per.items(), ("PORT", port)):
            cagr, mdd, calmar, sharpe = self.stats(r)
            out.update({f"{name[:4]}_calmar": float(calmar), f"{name[:4]}_sharpe": float(sharpe),
                        f"{name[:4]}_cagr": float(cagr), f"{name[:4]}_mdd": float(mdd)})
        return out
