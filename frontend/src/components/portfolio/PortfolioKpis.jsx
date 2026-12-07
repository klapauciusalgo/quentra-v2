import React from 'react';
import { fmtUsd, fmtPctSigned, linePoints } from '../../utils/portfolio';
import { tint, signClass } from './ui';

function Kpi({ label, value, valueClass = 'text-apple-text', sub, children, className = '' }) {
  return (
    <div className={`apple-glass rounded-3xl px-4 py-4 sm:px-5 min-w-0 ${className}`}>
      <div className="text-[11px] font-medium text-apple-muted truncate">{label}</div>
      <div className={`mt-1.5 font-mono tabular-nums font-bold tracking-tight truncate ${valueClass}`}>{value}</div>
      {sub && <div className="mt-1 text-[11px] text-apple-dim truncate">{sub}</div>}
      {children}
    </div>
  );
}

export default function PortfolioKpis({ data }) {
  const { account, period, positions, costs } = data;
  const netCost = costs.fees + costs.funding;
  const spark = period.series.slice(-30).map((p) => p.value);
  // Comparing an untouched account with BTC would read as "beat BTC by 39%".
  const idle = !period.pnl && !period.closed_trades && !positions.length;
  const marginTone = account.margin_usage_pct >= 70 ? '--apple-red' : account.margin_usage_pct >= 45 ? '--apple-orange' : '--apple-green';
  return (
    <section aria-label="Key figures" className="grid grid-cols-2 lg:grid-cols-[1.35fr_repeat(5,minmax(0,1fr))] gap-3">
      <Kpi label="Account value" value={fmtUsd(account.value)} valueClass="text-[28px] sm:text-[30px] text-apple-text" className="col-span-2 lg:col-span-1"
        sub={<><span className={`font-mono ${signClass(period.pnl)}`}>{fmtUsd(period.pnl, { sign: true })} ({fmtPctSigned(period.return_pct)})</span> past 30 days</>}>
        <svg viewBox="0 0 300 40" preserveAspectRatio="none" className="w-full h-10 mt-1" aria-hidden="true">
          <polyline fill="none" stroke="var(--apple-green)" strokeWidth="2" vectorEffect="non-scaling-stroke" points={linePoints(spark, 300, 38)} />
        </svg>
      </Kpi>
      <Kpi label="Unrealized PnL" value={fmtUsd(account.unrealized_pnl, { sign: true })} valueClass={`text-xl ${signClass(account.unrealized_pnl)}`}
        sub={`${positions.length} open position${positions.length === 1 ? '' : 's'}`} />
      <Kpi label="Realized PnL · this month" value={fmtUsd(period.realized_pnl, { sign: true })} valueClass={`text-xl ${signClass(period.realized_pnl)}`}
        sub={period.closed_trades ? `${period.closed_trades} closed trade${period.closed_trades === 1 ? '' : 's'} · ${period.win_rate_pct}% win` : 'No closed trades yet'} />
      {idle ? (
        <Kpi label="Return vs BTC" value="—" valueClass="text-xl text-apple-muted"
          sub={`No trading in 30d · BTC ${fmtPctSigned(period.btc_return_pct, 1)}`} />
      ) : (
        <Kpi label="Return vs BTC" value={fmtPctSigned(period.vs_btc_pct, 1)} valueClass={`text-xl ${signClass(period.vs_btc_pct)}`}
          sub={`Portfolio ${fmtPctSigned(period.return_pct, 1)} · BTC ${fmtPctSigned(period.btc_return_pct, 1)} · 30d`} />
      )}
      <Kpi label="Margin usage" value={`${account.margin_usage_pct.toFixed(1)}%`} valueClass="text-xl" sub={`Account leverage ${account.leverage.toFixed(1)}×`}>
        <div className="h-1.5 rounded-full mt-2.5 overflow-hidden" style={{ background: tint('--apple-muted', 16) }}
          role="meter" aria-valuemin={0} aria-valuemax={100} aria-valuenow={account.margin_usage_pct} aria-label="Margin usage">
          <div className="h-full rounded-full" style={{ width: `${Math.min(100, account.margin_usage_pct)}%`, background: `var(${marginTone})` }} />
        </div>
      </Kpi>
      <Kpi label="Costs & funding · this month" value={fmtUsd(netCost, { sign: true })} valueClass={`text-xl ${signClass(netCost)}`}
        className="col-span-2 lg:col-span-1">
        <dl className="mt-1 space-y-0.5 text-[11px]">
          {[['Fees', costs.fees], ['Funding (net)', costs.funding]].map(([l, v]) => (
            <div key={l} className="flex justify-between gap-2">
              <dt className="text-apple-dim">{l}</dt>
              <dd className={`font-mono tabular-nums ${signClass(v)}`}>{fmtUsd(v, { sign: true })}</dd>
            </div>
          ))}
        </dl>
        <div className="mt-1.5 flex flex-wrap gap-x-2.5 gap-y-0.5 text-[10px] text-apple-dim">
          <span>Max DD <span className="font-mono tabular-nums text-apple-red">{fmtPctSigned(period.max_drawdown_pct, 1)}</span></span>
          <span>Sharpe <span className="font-mono tabular-nums text-apple-text">{period.sharpe?.toFixed(1) ?? '—'}</span></span>
          <span>Taker <span className="font-mono tabular-nums text-apple-text">{costs.fee_rate_pct == null ? '—' : `${costs.fee_rate_pct}%`}</span></span>
        </div>
      </Kpi>
    </section>
  );
}
