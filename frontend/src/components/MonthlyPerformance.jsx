import React, { useEffect, useMemo, useRef, useState } from 'react';
import { CalendarDays, ChevronLeft, ChevronRight } from 'lucide-react';
import { formatPercent } from '../utils/formatters';
import { availableYears, buildMonthlyView, tintStrength } from '../utils/monthlyPerformance';
import { LiveChip, OpenBreakdown } from './OpenPositionBits';

function tint(value) {
  if (value === null || value === undefined) return undefined;
  const alpha = 0.04 + 0.2 * tintStrength(value);
  return { backgroundColor: value >= 0 ? `rgba(48, 209, 88, ${alpha})` : `rgba(255, 69, 58, ${alpha})` };
}

function ReturnCell({ value, best, emptyLabel = '—' }) {
  if (value === null || value === undefined) {
    return <span className="text-apple-dim text-[11px]">{emptyLabel}</span>;
  }
  return (
    <span className={`${value >= 0 ? 'text-apple-green' : 'text-apple-red'} ${best ? 'font-bold' : 'font-semibold'}`}>
      {best ? '★ ' : ''}{formatPercent(value)}
    </span>
  );
}

function StatTile({ label, value, tone, sub, extra, live = false }) {
  const color = tone === 'pos' ? 'text-apple-green' : tone === 'neg' ? 'text-apple-red' : 'text-apple-text';
  return (
    <div className="rounded-2xl border border-black/[0.06] dark:border-white/[0.08] bg-black/[0.015] dark:bg-white/[0.02] p-3.5 min-w-0">
      <div className="flex items-center gap-1.5 text-[10px] font-medium uppercase tracking-wider text-apple-muted">{label}{live ? <LiveChip /> : null}</div>
      <div className={`mt-1 font-mono text-lg font-bold tabular-nums truncate ${color}`}>{value}</div>
      {extra || null}
      {sub ? <div className="mt-0.5 text-[11px] leading-snug text-apple-muted">{sub}</div> : null}
    </div>
  );
}

const toneOf = (v) => (v === null || v === undefined ? null : v >= 0 ? 'pos' : 'neg');

function DdCell({ value, muted = false }) {
  if (value === null || value === undefined) return <span className="text-apple-dim">—</span>;
  if (value === 0) return <span className="text-apple-muted">0.00%</span>;
  return <span className={muted ? 'text-apple-red/70' : 'text-apple-red/90'}>{formatPercent(value)}</span>;
}

export default function MonthlyPerformance({ strategyId, algoName, trades = [], selectedAsset = 'BTCUSDT', compareAlgos = [], yearlyMarket = [], includeOpen = false }) {
  const assetLabel = selectedAsset === 'ETHUSDT' ? 'ETH' : 'BTC';
  const [market, setMarket] = useState([]);
  const [marketState, setMarketState] = useState('loading');
  const [year, setYear] = useState(null);

  useEffect(() => {
    let cancelled = false;
    setMarketState('loading');
    fetch(`/api/market/monthly?symbol=${selectedAsset}`)
      .then((res) => (res.ok ? res.json() : Promise.reject(new Error(String(res.status)))))
      .then((data) => {
        if (cancelled) return;
        setMarket(Array.isArray(data?.monthly) ? data.monthly : []);
        setMarketState('ok');
      })
      .catch(() => {
        if (cancelled) return;
        setMarket([]);
        setMarketState('error');
      });
    return () => {
      cancelled = true;
    };
  }, [selectedAsset]);

  const years = useMemo(() => availableYears(trades, market), [trades, market]);
  // Default to the latest year; reset when the algo or asset changes.
  useEffect(() => {
    setYear(null);
  }, [strategyId, selectedAsset]);
  const activeYear = year ?? years[years.length - 1] ?? new Date().getUTCFullYear();
  const yearIndex = years.indexOf(activeYear);
  const activeChipRef = useRef(null);
  const chipRowRef = useRef(null);
  // Keep the selected year visible in the chip row on narrow screens. Scroll
  // only the row horizontally; never move the page or modal vertically.
  useEffect(() => {
    const row = chipRowRef.current;
    const chip = activeChipRef.current;
    if (!row || !chip) return;
    const target = chip.offsetLeft - (row.clientWidth - chip.clientWidth) / 2;
    row.scrollLeft = Math.max(0, target);
  }, [activeYear, years.length]);

  const view = useMemo(
    () => buildMonthlyView(trades, market, activeYear, compareAlgos, new Date(), includeOpen),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [trades, market, activeYear, compareAlgos.map((a) => a.id).join('|'), includeOpen],
  );
  const s = view.summary;
  const loadingMarket = marketState === 'loading';
  const marketMissing = loadingMarket
    ? <span className="inline-block h-2.5 w-12 rounded bg-black/[0.07] dark:bg-white/[0.1] animate-pulse align-middle" aria-label="Loading" />
    : <span className="text-apple-dim">—</span>;
  const winRate = s.trades ? Math.round((s.wins / s.trades) * 100) : null;
  const yearBhDd = (yearlyMarket || []).find((r) => Number(r.year) === Number(activeYear))?.max_drawdown_pct ?? null;

  return (
    <section className="space-y-4 pt-2" aria-labelledby="monthly-heading">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div className="flex items-center gap-2.5">
          <div className="w-8 h-8 rounded-xl bg-apple-blue/10 text-apple-blue flex items-center justify-center">
            <CalendarDays className="w-4 h-4" />
          </div>
          <div>
            <h3 id="monthly-heading" className="text-sm font-bold text-apple-text">Month-by-Month</h3>
            <p className="text-[11px] text-apple-muted">{algoName} vs {assetLabel} buy &amp; hold, month by month</p>
          </div>
        </div>

        {years.length > 0 && (
          <div className="flex items-center gap-1" role="group" aria-label="Select year">
            <button
              type="button"
              onClick={() => yearIndex > 0 && setYear(years[yearIndex - 1])}
              disabled={yearIndex <= 0}
              className="p-1.5 rounded-lg text-apple-muted hover:text-apple-text hover:bg-black/[0.05] dark:hover:bg-white/[0.08] disabled:opacity-30 disabled:cursor-not-allowed"
              aria-label="Previous year"
            >
              <ChevronLeft className="w-4 h-4" />
            </button>
            <div ref={chipRowRef} className="relative flex p-0.5 rounded-xl bg-black/[0.04] dark:bg-white/[0.06] overflow-x-auto max-w-[70vw]">
              {years.map((y) => (
                <button
                  key={y}
                  type="button"
                  ref={y === activeYear ? activeChipRef : null}
                  onClick={() => setYear(y)}
                  aria-pressed={y === activeYear}
                  className={`px-2.5 py-1 rounded-lg text-[11px] font-semibold font-mono tabular-nums transition-all ${
                    y === activeYear ? 'bg-white dark:bg-white/15 shadow text-apple-text' : 'text-apple-muted hover:text-apple-text'
                  }`}
                >
                  {y}
                </button>
              ))}
            </div>
            <button
              type="button"
              onClick={() => yearIndex < years.length - 1 && setYear(years[yearIndex + 1])}
              disabled={yearIndex >= years.length - 1}
              className="p-1.5 rounded-lg text-apple-muted hover:text-apple-text hover:bg-black/[0.05] dark:hover:bg-white/[0.08] disabled:opacity-30 disabled:cursor-not-allowed"
              aria-label="Next year"
            >
              <ChevronRight className="w-4 h-4" />
            </button>
          </div>
        )}
      </div>

      <div className="grid grid-cols-2 lg:grid-cols-5 gap-2.5">
        <StatTile
          label={`${activeYear} return`}
          value={s.yearReturn === null ? '—' : formatPercent(s.yearReturn)}
          tone={toneOf(s.yearReturn)}
          live={s.openCount > 0}
          extra={s.openCount ? <OpenBreakdown realized={s.yearRealized} open={s.yearOpen} align="left" /> : null}
          sub={s.bhReturn !== null ? `${assetLabel} buy & hold ${formatPercent(s.bhReturn)}`
            : loadingMarket ? `Loading ${assetLabel} data…` : marketState === 'error' ? `${assetLabel} data unavailable` : `No ${assetLabel} data for ${activeYear}`}
        />
        <StatTile
          label={`vs ${assetLabel}`}
          value={s.vsBh === null ? '—' : formatPercent(s.vsBh)}
          tone={toneOf(s.vsBh)}
          sub={s.comparableMonths ? `Beat ${assetLabel} in ${s.beatMonths} of ${s.comparableMonths} months` : loadingMarket ? `Loading ${assetLabel} data…` : 'No comparable months'}
        />
        <StatTile
          label="Max drawdown"
          value={s.yearDrawdown === null ? '—' : formatPercent(s.yearDrawdown)}
          tone={s.yearDrawdown ? 'neg' : null}
          sub={yearBhDd === null ? `${assetLabel} buy & hold: —` : `${assetLabel} buy & hold: ${formatPercent(yearBhDd)}`}
        />
        <StatTile
          label="Positive months"
          value={s.tradedMonths ? `${s.positiveMonths} / ${s.tradedMonths}` : '—'}
          sub={s.trades || s.openCount
            ? `${s.trades} closed${s.openCount ? ` + ${s.openCount} open` : ''}${winRate === null ? '' : ` · ${winRate}% win rate`}`
            : 'No trades this year'}
        />
        <StatTile
          label="Best · Worst month"
          value={s.best ? `${s.best.label} ${formatPercent(s.best.algoReturn)}` : '—'}
          tone={toneOf(s.best?.algoReturn)}
          sub={s.worst && s.worst !== s.best ? `Worst: ${s.worst.label} ${formatPercent(s.worst.algoReturn)}` : ' '}
        />
      </div>

      <div className="overflow-x-auto rounded-2xl border border-black/[0.08] dark:border-white/[0.08] bg-black/[0.01] dark:bg-white/[0.02]">
        <table className="w-full text-left text-xs border-collapse whitespace-nowrap">
          <caption className="sr-only">Monthly returns for {algoName} in {activeYear}</caption>
          <thead>
            <tr className="bg-black/[0.03] dark:bg-white/[0.04] text-apple-muted border-b border-black/[0.08] dark:border-white/[0.08] text-[11px] font-medium">
              <th scope="col" className="p-3 sticky left-0 z-10 bg-[#f6f6f7] dark:bg-[#15171f]">Month</th>
              <th scope="col" className="p-3 text-right text-apple-text">{algoName}</th>
              <th scope="col" className="p-3 text-right" title="Deepest fall of the algo's closed trades that month">Max DD</th>
              <th scope="col" className="p-3 text-right">{assetLabel} Buy &amp; Hold</th>
              <th scope="col" className="p-3 text-right" title={`Deepest fall of ${assetLabel} daily closes that month`}>{assetLabel} DD</th>
              <th scope="col" className="p-3 text-right">vs {assetLabel}</th>
              {compareAlgos.map((a) => (
                <th key={a.id} scope="col" className="p-3 text-right text-apple-blue">{a.name}</th>
              ))}
              <th scope="col" className="p-3 text-right">Trades</th>
              <th scope="col" className="p-3 text-right">Win Rate</th>
              <th scope="col" className="p-3 text-right">W / L</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-black/[0.04] dark:divide-white/[0.04]">
            {view.rows.map((row) => {
              const muted = row.upcoming;
              return (
                <tr key={row.month} className={`transition-colors ${muted ? 'opacity-45' : 'hover:bg-black/[0.02] dark:hover:bg-white/[0.04]'}`}>
                  <th scope="row" className="p-3 font-semibold text-apple-text font-mono text-left sticky left-0 z-10 bg-white dark:bg-[#0E1017]">
                    {row.label}
                    {row.partial && !muted ? <span className="ml-1.5 text-[9px] font-medium text-apple-muted align-middle">MTD</span> : null}
                    {row.stats?.openCount ? <LiveChip className="ml-1.5" /> : null}
                  </th>
                  <td className="p-3 text-right font-mono tabular-nums" style={tint(row.algoReturn)}>
                    <ReturnCell value={row.algoReturn} best={row.best === 'algo'} emptyLabel={muted ? 'Upcoming' : 'No trades'} />
                    {row.stats?.openCount ? <OpenBreakdown realized={row.stats.realized} open={row.stats.open} /> : null}
                  </td>
                  <td className="p-3 text-right font-mono tabular-nums"><DdCell value={row.dd} /></td>
                  <td className="p-3 text-right font-mono tabular-nums">
                    {row.bh === null ? (row.upcoming ? <span className="text-apple-dim">—</span> : marketMissing)
                      : <span className={row.bh >= 0 ? 'text-apple-green/80' : 'text-apple-red/80'}>{formatPercent(row.bh)}</span>}
                  </td>
                  <td className="p-3 text-right font-mono tabular-nums">
                    {row.bhDd === null ? (row.upcoming ? <span className="text-apple-dim">—</span> : marketMissing) : <DdCell value={row.bhDd} muted />}
                  </td>
                  <td className="p-3 text-right font-mono tabular-nums">
                    {row.vsBh === null ? <span className="text-apple-dim">—</span>
                      : <span className={row.vsBh >= 0 ? 'text-apple-green' : 'text-apple-red'}>{formatPercent(row.vsBh)}</span>}
                  </td>
                  {compareAlgos.map((a) => (
                    <td key={a.id} className="p-3 text-right font-mono tabular-nums" style={tint(row.compares[a.id])}>
                      <ReturnCell value={row.compares[a.id]} best={row.best === a.id} emptyLabel={muted ? '' : '—'} />
                    </td>
                  ))}
                  <td className="p-3 text-right text-apple-muted font-mono tabular-nums">
                    {row.stats ? row.stats.trades : '—'}
                    {row.stats?.openCount ? <div className="whitespace-nowrap text-[10px] text-apple-green">+{row.stats.openCount} open</div> : null}
                  </td>
                  <td className="p-3 text-right text-apple-text font-mono tabular-nums">
                    {row.stats?.trades ? `${Math.round((row.stats.wins / row.stats.trades) * 100)}%` : '—'}
                  </td>
                  <td className="p-3 text-right text-apple-dim font-mono tabular-nums">
                    {row.stats?.trades ? `${row.stats.wins}W / ${row.stats.losses}L` : '—'}
                  </td>
                </tr>
              );
            })}
          </tbody>
          <tfoot>
            <tr className="border-t border-black/[0.1] dark:border-white/[0.12] bg-black/[0.02] dark:bg-white/[0.03] text-[11px]">
              <th scope="row" className="p-3 font-semibold text-apple-text text-left sticky left-0 z-10 bg-[#f6f6f7] dark:bg-[#15171f]">{activeYear}</th>
              <td className="p-3 text-right font-mono tabular-nums">
                <ReturnCell value={s.yearReturn} />
                {s.openCount ? <OpenBreakdown realized={s.yearRealized} open={s.yearOpen} /> : null}
              </td>
              <td className="p-3 text-right font-mono tabular-nums font-semibold"><DdCell value={s.yearDrawdown} /></td>
              <td className="p-3 text-right font-mono tabular-nums">
                {s.bhReturn === null ? '—' : <span className={s.bhReturn >= 0 ? 'text-apple-green/80' : 'text-apple-red/80'}>{formatPercent(s.bhReturn)}</span>}
              </td>
              <td className="p-3 text-right font-mono tabular-nums"><DdCell value={yearBhDd} muted /></td>
              <td className="p-3 text-right font-mono tabular-nums">
                {s.vsBh === null ? '—' : <span className={s.vsBh >= 0 ? 'text-apple-green' : 'text-apple-red'}>{formatPercent(s.vsBh)}</span>}
              </td>
              {compareAlgos.map((a) => (
                <td key={a.id} className="p-3 text-right font-mono tabular-nums"><ReturnCell value={s.compareTotals[a.id]} /></td>
              ))}
              <td className="p-3 text-right text-apple-muted font-mono tabular-nums">
                {s.trades || (s.openCount ? 0 : '—')}
                {s.openCount ? <div className="whitespace-nowrap text-[10px] text-apple-green">+{s.openCount} open</div> : null}
              </td>
              <td className="p-3 text-right text-apple-text font-mono tabular-nums">{winRate === null ? '—' : `${winRate}%`}</td>
              <td className="p-3 text-right text-apple-dim font-mono tabular-nums">{s.trades ? `${s.wins}W / ${s.losses}L` : '—'}</td>
            </tr>
          </tfoot>
        </table>
      </div>
      <p className="text-[10px] text-apple-dim">
        Months group trades by entry date and compound their returns{includeOpen ? '; LIVE months add the open position marked to market at the live price (after fees), and win rate and W / L count closed trades only' : ''}. {assetLabel} buy &amp; hold runs from the month&apos;s first daily open to its last close (MTD = month to date).
        Max DD = deepest peak-to-trough fall of the algo&apos;s compounded closed trades in that month (year in the total row); {assetLabel} DD uses daily closes from the period&apos;s first open.
        Cell shading scales with the size of the return. {compareAlgos.length ? '★ marks the best algo that month.' : 'Pick algos in "Compare with" above to add them here.'}
      </p>
    </section>
  );
}
