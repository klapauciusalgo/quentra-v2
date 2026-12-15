import React from 'react';
import { Trophy } from 'lucide-react';
import { Card, Pill, tint } from '../portfolio/ui';
import { verdictMeta, fmtMultiple, fmtNum, isNum } from '../../utils/altseason';

const Empty = () => <p className="py-6 text-center text-[12px] text-apple-muted">Not available in this snapshot.</p>;

function Validation({ rows }) {
  return (
    <Card title="Out-of-cycle test" note="Tuned on 3 cycles, scored on the 4th it never saw">
      {!rows.length ? <Empty /> : (
        <ul className="space-y-3">
          {rows.map((v) => {
            const m = verdictMeta(v.verdict);
            const share = isNum(v.score) && isNum(v.max) && v.max > 0 ? Math.max(0, Math.min(1, v.score / v.max)) : 0;
            return (
              <li key={v.cycle} className="min-w-0">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-[13px] font-semibold text-apple-text tabular-nums">{v.cycle}</span>
                  <Pill tone={m.tone}>{m.label}</Pill>
                </div>
                <div className="mt-1.5 h-1.5 rounded-full" style={{ background: tint('--apple-muted', 16) }}>
                  <div className="h-full rounded-full" style={{ width: `${Math.max(2, share * 100)}%`, background: `var(--apple-${m.tone === 'muted' ? 'muted' : m.tone})` }} />
                </div>
                <div className="mt-1 flex justify-between text-[11px] text-apple-muted tabular-nums">
                  <span>score {fmtNum(v.score, 2)} of {fmtNum(v.max, 0)} possible</span>
                  <span>beats {isNum(v.percentile) ? `${Math.round(v.percentile)}%` : '—'} of random rules</span>
                </div>
              </li>
            );
          })}
        </ul>
      )}
      <p className="mt-4 text-[12px] leading-relaxed text-apple-muted">
        Honest read: the capitulation pattern held for the big 2017–2021 altseasons. Since 2022 the small seasons are no better than random rules.
      </p>
    </Card>
  );
}

function Benchmarks({ rows }) {
  const max = Math.max(1, ...rows.map((r) => (isNum(r.score) ? r.score : 0)));
  return (
    <Card title="Versus popular indicators" note="Same scoring for every rule, higher is better">
      {!rows.length ? <Empty /> : (
        <ul className="space-y-2.5">
          {rows.map((b) => (
            <li key={b.rule}>
              <div className="flex items-baseline justify-between gap-3 text-[12px]">
                <span className={`min-w-0 truncate ${b.ours ? 'font-semibold text-apple-text' : 'text-apple-muted'}`} title={b.rule}>{b.rule}</span>
                <span className="shrink-0 tabular-nums text-apple-text font-semibold">
                  {fmtNum(b.score, b.score >= 10 ? 0 : 2)}
                  <span className="ml-2 font-normal text-[11px]" style={{ color: `var(${b.false_alarms > 2 ? '--apple-red' : '--apple-dim'})` }}>
                    {b.false_alarms ?? '—'} false
                  </span>
                </span>
              </div>
              <div className="mt-1 h-1.5 rounded-full" style={{ background: tint('--apple-muted', 12) }}>
                <div className="h-full rounded-full" style={{ width: `${Math.max(1.5, (Math.max(0, b.score) / max) * 100)}%`, background: b.ours ? 'var(--apple-blue)' : tint('--apple-muted', 55) }} />
              </div>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

function Trading({ rows, cycles }) {
  const logMax = Math.log10(Math.max(10, ...rows.map((r) => (isNum(r.multiple) ? r.multiple : 1))));
  const logMin = -2; // 0.01x
  const w = (m) => (isNum(m) && m > 0 ? Math.max(2, ((Math.log10(m) - logMin) / (logMax - logMin)) * 100) : 2);
  return (
    <Card title="Trading simulation" note="Alert → alt for 60 days, otherwise BTC · 0.1% fee per side">
      {!rows.length ? <Empty /> : (
        <ul className="space-y-2.5">
          {rows.map((t) => {
            const signal = /watch|signal|→/i.test(t.strategy) && !/buy & hold/i.test(t.strategy);
            return (
              <li key={t.strategy}>
                <div className="flex items-baseline justify-between gap-3 text-[12px]">
                  <span className={`min-w-0 truncate ${signal ? 'font-semibold text-apple-text' : 'text-apple-muted'}`}>{t.strategy}</span>
                  <span className="shrink-0 tabular-nums">
                    <span className="font-semibold text-apple-text">{fmtMultiple(t.multiple)}</span>
                    <span className="ml-2 text-[11px] text-apple-red">{isNum(t.max_dd) ? `${Math.round(t.max_dd)}% DD` : ''}</span>
                  </span>
                </div>
                <div className="mt-1 h-1.5 rounded-full" style={{ background: tint('--apple-muted', 12) }}>
                  <div className="h-full rounded-full" style={{ width: `${w(t.multiple)}%`, background: signal ? 'var(--apple-green)' : tint('--apple-muted', 55) }} />
                </div>
              </li>
            );
          })}
        </ul>
      )}
      {cycles.length > 0 && (
        <div className="mt-4 pt-4 border-t border-apple-border">
          <div className="text-[11px] font-medium text-apple-dim mb-2">Per cycle: signal → ETH vs holding BTC</div>
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
            {cycles.map((c) => {
              const win = c.winner === 'signal';
              return (
                <div key={c.cycle} className="rounded-2xl px-2.5 py-2" style={{ background: tint(win ? '--apple-green' : '--apple-orange', 9) }}>
                  <div className="flex items-center justify-between text-[11px]">
                    <span className="font-semibold text-apple-text tabular-nums">{c.cycle}</span>
                    {win && <Trophy className="w-3 h-3 text-apple-green" aria-label="Signal won" />}
                  </div>
                  <div className="mt-1 text-[11px] tabular-nums text-apple-muted">
                    ETH <b className="text-apple-text">{fmtMultiple(c.signal_eth)}</b> · BTC <b className="text-apple-text">{fmtMultiple(c.btc)}</b>
                  </div>
                  <div className="text-[10px] font-semibold" style={{ color: `var(${win ? '--apple-green' : '--apple-orange'})` }}>{win ? 'Signal wins' : 'BTC wins'}</div>
                </div>
              );
            })}
          </div>
        </div>
      )}
      <p className="mt-3 text-[11px] text-apple-dim">Almost all of the edge comes from 2017–2021. Drawdowns stay BTC-sized because capital sits in BTC outside the signal.</p>
    </Card>
  );
}

function Limitations({ items }) {
  return (
    <Card title="Limitations" note="Read before acting on any alert">
      {!items.length ? <Empty /> : (
        <ul className="space-y-2 text-[12px] leading-relaxed text-apple-muted list-none">
          {items.map((l, i) => (
            <li key={i} className="flex gap-2">
              <span className="mt-[7px] w-1.5 h-1.5 rounded-full shrink-0" style={{ background: 'var(--apple-orange)' }} aria-hidden="true" />
              <span>{l}</span>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

/** Track record: out-of-sample validation, benchmarks, trading simulation, limitations. */
export default function TrackRecord({ data }) {
  return (
    <section aria-labelledby="altseason-track" className="space-y-3">
      <div className="px-1">
        <h2 id="altseason-track" className="text-[17px] font-semibold tracking-tight text-apple-text">Track record, honestly</h2>
        <p className="text-[12px] text-apple-muted">
          {data.summary?.alerts_total ?? '—'} alerts in {data.summary?.years ?? '—'} years. In-sample results are an upper bound: the rule is the best of millions tested.
        </p>
      </div>
      <div className="grid lg:grid-cols-2 gap-3">
        <Validation rows={data.validation} />
        <Benchmarks rows={data.benchmarks} />
        <Trading rows={data.trading} cycles={data.trading_cycles} />
        <Limitations items={data.limitations} />
      </div>
    </section>
  );
}
