import React from 'react';
import { Crown, TrendingDown, Sprout, Zap, Shield, Timer, Coins, Info } from 'lucide-react';
import { Card, tint } from '../portfolio/ui';

const STEPS = [
  { icon: Crown, tone: '--apple-orange', title: 'BTC season has matured', body: 'BTC dominance (ex-stablecoins) has climbed well above its 1-year low: money has been rotating into BTC for a while.', key: 'DOM_dlo365 > 8.5 pp' },
  { icon: TrendingDown, tone: '--apple-red', title: 'Alts capitulate vs BTC', body: 'Almost no top-50 alt has beaten BTC over the last 30 days. Sellers of alts are exhausted.', key: 'ASI30 < 30' },
  { icon: Sprout, tone: '--apple-green', title: 'Alts recover in USD', body: 'More alts climb back above their own 200-day average in dollars. The rotation BTC → alts usually starts here.', key: 'BR200 Δ30d > +4 pp' },
];

/** The 3-step idea behind the rule. */
export function HowItWorks() {
  return (
    <Card title="How it works" note="Big altseasons start from alt capitulation, not alt strength">
      <ol className="grid md:grid-cols-3 gap-3">
        {STEPS.map((s, i) => (
          <li key={s.title} className="relative rounded-2xl p-3.5" style={{ background: tint(s.tone, 8) }}>
            <div className="flex items-center gap-2">
              <span className="grid place-items-center w-7 h-7 rounded-full text-[12px] font-bold" style={{ background: tint(s.tone, 20), color: `var(${s.tone})` }}>{i + 1}</span>
              <s.icon className="w-4 h-4" style={{ color: `var(${s.tone})` }} aria-hidden="true" />
            </div>
            <h3 className="mt-2.5 text-[14px] font-semibold text-apple-text">{s.title}</h3>
            <p className="mt-1 text-[12px] leading-relaxed text-apple-muted">{s.body}</p>
            <code className="mt-2 inline-block text-[10px] font-mono text-apple-dim">{s.key}</code>
          </li>
        ))}
      </ol>
      <p className="mt-3 text-[12px] leading-relaxed text-apple-muted">
        All three on the same daily close = <b className="text-apple-text">WATCH</b> (one alert, then a 90-day cooldown).
        If short-term breadth vs BTC then turns up, <b className="text-apple-text">CONFIRM</b> follows. Popular signals (dominance breakdown, ETH/BTC breakout, season index ≥ 75) usually light up after most of the move.
        Not an altseason: alts “winning” vs BTC while both fall in USD in a bear market.
      </p>
    </Card>
  );
}

const GUIDE = [
  { icon: Zap, title: 'Aggressive', body: 'Rotate into alts on the WATCH alert (execute at the next daily close).' },
  { icon: Shield, title: 'Conservative', body: 'Half on WATCH, the other half on CONFIRM. Or wait for CONFIRM only.' },
  { icon: Coins, title: 'ETH first', body: 'ETH beat BTC in 24/24 entry/exit variants and is the most liquid. Then a large-cap alt index; a broad top-50 basket last.' },
  { icon: Timer, title: '60-day hold', body: 'Hold alts 60 days after the last trigger; every new day that meets WATCH resets the clock. Outside the signal, hold BTC.' },
];

/** What to do with an alert, plus the not-advice note. */
export function ActionGuide() {
  return (
    <Card title="Action guide" note="How the backtest used the alerts">
      <ul className="grid sm:grid-cols-2 gap-3">
        {GUIDE.map((g) => (
          <li key={g.title} className="flex gap-3 rounded-2xl p-3" style={{ background: tint('--apple-muted', 7) }}>
            <g.icon className="w-4 h-4 mt-0.5 shrink-0 text-apple-blue" aria-hidden="true" />
            <div>
              <h3 className="text-[13px] font-semibold text-apple-text">{g.title}</h3>
              <p className="mt-0.5 text-[12px] leading-relaxed text-apple-muted">{g.body}</p>
            </div>
          </li>
        ))}
      </ul>
      <p className="mt-3 text-[12px] leading-relaxed text-apple-muted">
        Late-season warnings from the literature (not validated): 90-day season index ≥ 75, small caps leading while ETH lags, extreme alt funding and open interest. Use them to trim earlier, not as rules.
      </p>
      <div role="note" className="mt-4 flex gap-2.5 rounded-2xl px-3.5 py-3 text-[12px] leading-relaxed" style={{ background: tint('--apple-orange', 10) }}>
        <Info className="w-4 h-4 shrink-0 mt-0.5 text-apple-orange" aria-hidden="true" />
        <span className="text-apple-text">
          <b>Research tool, not investment advice.</b>{' '}
          <span className="text-apple-muted">Small sample, proxy data and no validated exit. Treat an alert as a reason to start watching the BTC → alt rotation, not as an automatic trade.</span>
        </span>
      </div>
    </Card>
  );
}
