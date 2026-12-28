import React, { useEffect, useMemo, useRef, useState } from 'react';
import { formatPrice, formatPercent, playRetroSound } from '../utils/formatters';
import { dayChange } from '../utils/dayChange';
import {
  ArrowRight,
  BarChart3,
  Bell,
  Calculator,
  CalendarRange,
  Check,
  ChevronDown,
  FileText,
  Moon,
  Radar,
  Sun,
  X,
} from 'lucide-react';
import strategiesData from '../data/strategiesData.json';
import { useAuth } from '../context/AuthContext';
import Footer from './Footer';
import { ExperimentalChip } from './ExperimentalBadge';
import { algosFromCatalog, algoKind, fmtPct, leaderboardScale, yearComparison } from '../utils/landingData';

// Tints via color-mix: this Tailwind setup does not generate opacity variants
// of the CSS-variable colours (bg-apple-blue/10 renders nothing).
const tint = (v, pct) => `color-mix(in srgb, var(${v}) ${pct}%, transparent)`;

const SHOTS = {
  chart: { w: 1600, h: 1019, alt: 'Quentra chart with an algorithm selected, monochrome candles and the live price line' },
  radar: { w: 1600, h: 442, alt: 'Signal Radar listing which algorithms are close to an entry' },
  yoy: { w: 1200, h: 1054, alt: 'Year-by-year table of an algorithm against BTC buy and hold' },
  trades: { w: 1200, h: 1054, alt: 'Trade log with the drawdown each trade went through while open' },
  risk: { w: 1600, h: 1085, alt: 'Risk calculator with position size, stop and liquidation distance' },
};

const TOUR = [
  {
    id: 'chart', label: 'Chart', icon: BarChart3, shot: 'chart',
    title: 'Signals drawn right on the candles',
    body: 'Pick an algorithm and its entries and exits appear on the BTC or ETH chart. Signals are decided on candle close, so a printed signal does not change afterwards.',
    points: ['Clean monochrome candles with a live price line', 'Five timeframes, moving averages on demand'],
  },
  {
    id: 'radar', label: 'Signal Radar', icon: Radar, shot: 'radar',
    title: 'See which algorithms are about to act',
    body: 'The Radar lists every algorithm that is close to an entry or exit, and what still blocks it, so you know where to look before the candle closes.',
    points: ['Near entry, blocked or open position at a glance', 'Notifications when a signal prints'],
  },
  {
    id: 'yoy', label: 'vs Buy & Hold', icon: CalendarRange, shot: 'yoy',
    title: 'Year by year, against just holding',
    body: 'Every algorithm is compared with buying and holding the coin, year by year and month by month, so you can see where it adds value and where it does not.',
    points: ['Good and bad years shown, not only the total', 'Compare up to three algorithms side by side'],
  },
  {
    id: 'trades', label: 'Trade logs', icon: FileText, shot: 'trades',
    title: 'Every trade, including the painful ones',
    body: 'The full trade list with entry, exit and result, plus how far each position fell while it was open, not just where it closed.',
    points: ['Mark-to-market drawdown for every trade', '0.18% round-trip fees included'],
  },
  {
    id: 'risk', label: 'Risk calculator', icon: Calculator, shot: 'risk',
    title: 'Size the position before you take it',
    body: 'Enter your capital and leverage to see position size, the stop price and how far liquidation sits from it, before you place anything on your exchange.',
    points: ["Uses each algorithm's own hard stop", 'Liquidation distance next to the stop'],
  },
];

const FAQ = [
  ['Does Quentra trade for me?', 'No. Quentra shows signals and the full history behind them. You decide whether to act, and you place any trade yourself on your own exchange.'],
  ['Are these live results or backtests?', 'The figures are ledgers rebuilt from verified Binance candles since January 2020, with 0.18% round-trip fees deducted from every trade. New signals come from the same rules on every candle close, and closed trades are added to the same ledger.'],
  ['Why do some algorithms trail buy & hold?', 'Short algorithms only profit when prices fall, so over a period in which Bitcoin rose several times over they lag by design. We list every algorithm anyway, including the ones that trail.'],
  ['Which coins are covered?', 'Bitcoin and Ethereum. The leaderboard on this page shows BTC; each algorithm also has its own ETH ledger in the terminal.'],
  ['What do the timeframes mean?', 'The candle size an algorithm reads: 30 minutes, 1 hour, 4 hours or 1 week. Shorter timeframes trade more often; the weekly model has made only a handful of trades since 2020.'],
];

function useLandingSummary() {
  const [summary, setSummary] = useState(null);
  useEffect(() => {
    let cancelled = false;
    fetch('/api/landing/summary?symbol=BTCUSDT')
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error(String(r.status)))))
      .then((d) => { if (!cancelled && Array.isArray(d?.algos) && d.algos.length) setSummary(d); })
      .catch(() => {});
    return () => { cancelled = true; };
  }, []);
  return summary;
}

function SectionHead({ eyebrow, title, children, id }) {
  return (
    <div className="max-w-3xl">
      <div className="text-xs font-semibold tracking-wide text-apple-blue">{eyebrow}</div>
      <h2 id={id} className="mt-2 text-[28px] sm:text-4xl md:text-[42px] font-bold tracking-tight text-apple-text leading-[1.08]">
        {title}
      </h2>
      {children ? <p className="mt-3 text-sm sm:text-base text-apple-muted leading-relaxed">{children}</p> : null}
    </div>
  );
}

function Shot({ name, theme, eager = false, onOpen, className = '' }) {
  const s = SHOTS[name];
  const src = `/snapshots/v2/${name}-${theme === 'dark' ? 'dark' : 'light'}.webp`;
  return (
    <button
      type="button"
      onClick={() => onOpen?.(src, s.alt)}
      className={`group block w-full overflow-hidden rounded-2xl border border-apple-border bg-apple-surface cursor-zoom-in focus:outline-none focus-visible:ring-2 focus-visible:ring-apple-blue ${className}`}
      aria-label={`Enlarge: ${s.alt}`}
    >
      <img
        src={src}
        alt={s.alt}
        width={s.w}
        height={s.h}
        loading={eager ? 'eager' : 'lazy'}
        decoding="async"
        className="w-full h-auto transition-transform duration-500 group-hover:scale-[1.01]"
      />
    </button>
  );
}

export default function LandingPage({
  ticker = null,
  status = { binance_ws_connected: true },
  floor = null,
  theme = 'light',
  onToggleTheme,
  onEnterDashboard,
}) {
  const { isAuthenticated, user, openAuthModal } = useAuth();
  const summary = useLandingSummary();
  const [showAll, setShowAll] = useState(false);
  const [tour, setTour] = useState(0);
  const [lightbox, setLightbox] = useState(null);
  const [showStickyCta, setShowStickyCta] = useState(false);
  const heroCtaRef = useRef(null);
  const tabRefs = useRef([]);

  const fallbackAlgos = useMemo(() => algosFromCatalog(strategiesData), []);
  const algos = summary?.algos?.length ? summary.algos : fallbackAlgos;
  const total = summary?.total || algos.length;
  const bh = summary?.buy_and_hold?.return_pct ?? null;
  const beatCount = summary?.beat_count ?? null;
  const scale = useMemo(() => leaderboardScale(algos, bh), [algos, bh]);
  const years = useMemo(() => yearComparison(summary?.featured?.years), [summary]);
  const featured = algos.find((a) => a.id === summary?.featured?.id) || null;
  const visibleAlgos = showAll ? algos : algos.slice(0, 4);
  const sinceYear = (summary?.buy_and_hold?.start_date || '2020').slice(0, 4);
  const price = Number(ticker?.price) || 0;
  const change = dayChange(ticker);

  const handleLaunch = (stratId = null) => {
    playRetroSound('select');
    if (!isAuthenticated) {
      openAuthModal(stratId ? `/app?strategy=${stratId}` : '/app');
      return;
    }
    if (onEnterDashboard) onEnterDashboard(stratId);
  };

  // Mobile: a sticky launch bar appears once the hero button scrolls away.
  useEffect(() => {
    const el = heroCtaRef.current;
    if (!el || typeof IntersectionObserver === 'undefined') return undefined;
    const io = new IntersectionObserver(([entry]) => setShowStickyCta(!entry.isIntersecting && entry.boundingClientRect.top < 0));
    io.observe(el);
    return () => io.disconnect();
  }, []);

  useEffect(() => {
    if (!lightbox) return undefined;
    const onKey = (e) => { if (e.key === 'Escape') setLightbox(null); };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [lightbox]);

  const onTourKey = (e) => {
    if (e.key !== 'ArrowRight' && e.key !== 'ArrowLeft') return;
    e.preventDefault();
    const next = (tour + (e.key === 'ArrowRight' ? 1 : TOUR.length - 1)) % TOUR.length;
    setTour(next);
    tabRefs.current[next]?.focus();
  };

  const proofTiles = [
    { label: 'Beat buy & hold', value: beatCount === null ? null : `${beatCount} of ${total}`, sub: `algorithms, BTC since ${sinceYear}`, color: '--apple-green' },
    { label: 'BTC buy & hold', value: bh === null ? null : fmtPct(bh), sub: 'the bar every algo is held to', color: '--apple-text' },
    { label: 'History', value: `Jan ${sinceYear}`, sub: 'verified Binance candles', color: '--apple-blue' },
    { label: 'Fees included', value: '0.18%', sub: 'per round trip, every trade', color: '--apple-text' },
  ];

  return (
    <div className="min-h-screen bg-apple-canvas text-apple-text selection:bg-apple-blue selection:text-white transition-colors duration-200">

      {/* 1. Header */}
      <header className="sticky top-0 z-40 backdrop-blur-2xl border-b border-apple-border transition-colors duration-200"
        style={{ background: tint('--apple-canvas', 82) }}>
        <div className="max-w-[1200px] mx-auto px-4 sm:px-6 h-16 flex items-center justify-between gap-3">
          <a href="#top" className="flex items-center gap-3 min-w-0" aria-label="Quentra home">
            <div className="w-8 h-8 rounded-xl bg-gradient-to-b from-black/[0.06] to-black/[0.01] dark:from-white/[0.12] dark:to-white/[0.02] border border-black/10 dark:border-white/15 flex items-center justify-center shadow-sm shrink-0">
              <span className="w-3.5 h-3.5 rounded-sm bg-apple-blue flex items-center justify-center text-[9px] font-bold text-white">Q</span>
            </div>
            <div className="min-w-0">
              <div className="flex items-center gap-2">
                <span className="font-semibold text-base tracking-tight text-apple-text">Quentra</span>
                <span className="px-2 py-0.5 text-[10px] font-medium tracking-wide uppercase rounded-full text-apple-cyan border"
                  style={{ background: tint('--apple-blue', 12), borderColor: tint('--apple-blue', 30) }}>Pro</span>
              </div>
              <p className="text-[11px] text-apple-muted hidden sm:block">Crypto signals you can check</p>
            </div>
          </a>

          <nav className="hidden lg:flex items-center gap-6 text-xs text-apple-muted font-medium" aria-label="Sections">
            <a href="#leaderboard" className="hover:text-apple-text transition-colors">Leaderboard</a>
            <a href="#years" className="hover:text-apple-text transition-colors">Bull vs bear years</a>
            <a href="#tour" className="hover:text-apple-text transition-colors">Product tour</a>
            <a href="#faq" className="hover:text-apple-text transition-colors">FAQ</a>
          </nav>

          <div className="flex items-center gap-2 sm:gap-2.5 shrink-0">
            <div className="hidden md:flex items-center gap-2 bg-black/[0.03] dark:bg-white/[0.04] border border-black/[0.08] dark:border-white/[0.08] rounded-2xl px-3 py-1 text-xs"
              title="Live BTC/USDT price from Binance">
              <span className="text-apple-dim">BTC</span>
              <span className="font-mono font-bold text-apple-text tabular-nums">{price ? formatPrice(price) : '—'}</span>
              {price ? (
                <span className={`text-[10px] font-semibold tabular-nums ${change >= 0 ? 'text-apple-green' : 'text-apple-red'}`}>{change == null ? '' : formatPercent(change)}</span>
              ) : null}
            </div>
            <button
              onClick={onToggleTheme}
              className="w-9 h-9 rounded-full bg-black/[0.04] dark:bg-white/[0.05] hover:bg-black/[0.08] dark:hover:bg-white/[0.1] active:scale-[0.96] border border-black/10 dark:border-white/10 flex items-center justify-center text-apple-muted hover:text-apple-text transition-all cursor-pointer"
              title={theme === 'dark' ? 'Switch to light mode' : 'Switch to dark mode'}
              aria-label="Toggle theme mode"
            >
              {theme === 'dark' ? <Sun className="w-4 h-4 text-apple-orange" /> : <Moon className="w-4 h-4 text-apple-blue" />}
            </button>
            {isAuthenticated ? (
              <div className="hidden sm:flex items-center gap-1.5 px-2.5 py-1 bg-black/[0.04] dark:bg-white/[0.06] border border-black/[0.08] dark:border-white/[0.08] rounded-full text-xs">
                {user?.avatar_url ? (
                  <img src={user.avatar_url} alt="" className="w-5 h-5 rounded-full object-cover" />
                ) : (
                  <div className="w-5 h-5 rounded-full text-apple-blue flex items-center justify-center text-[10px] font-bold" style={{ background: tint('--apple-blue', 18) }}>
                    {user?.full_name?.charAt(0) || 'T'}
                  </div>
                )}
                <span className="font-medium text-apple-text max-w-[110px] truncate">{user?.full_name}</span>
              </div>
            ) : (
              <button type="button" onClick={() => openAuthModal('/app')}
                className="hidden sm:block px-3 py-2 text-xs font-medium text-apple-muted hover:text-apple-text transition-colors cursor-pointer">
                Log in
              </button>
            )}
            <button
              onClick={() => handleLaunch()}
              className="h-9 px-3.5 sm:px-4 bg-apple-blue hover:brightness-110 active:scale-[0.98] text-white text-xs font-semibold rounded-xl flex items-center gap-1.5 transition-all cursor-pointer shadow-sm whitespace-nowrap"
            >
              <span className="sm:hidden">Open app</span>
              <span className="hidden sm:inline">Launch Terminal</span>
              <ArrowRight className="w-3.5 h-3.5" />
            </button>
          </div>
        </div>
      </header>

      <main id="top">
        {/* 2. Hero */}
        <section className="relative overflow-hidden px-4 sm:px-6 pt-10 pb-14 md:pt-16 md:pb-20">
          <div className="absolute top-1/4 left-1/2 -translate-x-1/2 -translate-y-1/2 w-[760px] h-[520px] rounded-full blur-[140px] pointer-events-none -z-10"
            style={{ background: tint('--apple-blue', theme === 'dark' ? 16 : 11) }} />
          <div className="max-w-[1200px] mx-auto grid grid-cols-1 lg:grid-cols-12 gap-10 lg:gap-12 items-center">
            <div className="lg:col-span-5 space-y-6">
              <span className="inline-flex items-center gap-2 rounded-full border border-apple-border bg-apple-surface px-3 py-1 text-[11px] font-medium text-apple-muted">
                <span className="w-1.5 h-1.5 rounded-full bg-apple-green" />
                BTC &amp; ETH · {total} algorithms · signals on candle close
              </span>
              <h1 className="text-[34px] sm:text-5xl lg:text-[54px] font-bold tracking-tight text-apple-text leading-[1.05]">
                {total} crypto trading algorithms.{' '}
                <span className="text-apple-blue">Each one measured against buy &amp; hold.</span>
              </h1>
              <p className="text-[15px] sm:text-base text-apple-muted leading-relaxed max-w-[52ch]">
                Quentra shows you when its algorithms would enter and exit Bitcoin and Ethereum, with every trade since {sinceYear} rebuilt after fees. You see the full record, then decide for yourself.
              </p>
              <div className="flex flex-wrap items-center gap-x-5 gap-y-3" ref={heroCtaRef}>
                <button
                  onClick={() => handleLaunch()}
                  className="h-12 px-6 bg-apple-blue hover:brightness-110 active:scale-[0.98] text-white text-sm font-semibold rounded-2xl flex items-center gap-2 transition-all cursor-pointer shadow-md"
                >
                  <span>Launch Terminal</span>
                  <ArrowRight className="w-4 h-4" />
                </button>
                <a href="#leaderboard" className="h-12 inline-flex items-center gap-1 text-sm font-semibold text-apple-blue hover:underline">
                  Compare all {total} <ChevronDown className="w-4 h-4" />
                </a>
              </div>
              <dl className="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-2 gap-2.5 pt-5 border-t border-apple-border" aria-label="Benchmark summary">
                {proofTiles.map((t) => (
                  <div key={t.label} className="apple-glass rounded-2xl p-3 min-w-0">
                    <dt className="text-[11px] text-apple-muted font-medium truncate">{t.label}</dt>
                    <dd className="mt-0.5 text-lg font-bold font-mono tabular-nums truncate" style={{ color: `var(${t.color})` }}>
                      {t.value ?? <span className="inline-block h-5 w-14 rounded-md align-middle animate-pulse" style={{ background: tint('--apple-muted', 18) }} />}
                    </dd>
                    <dd className="text-[10px] leading-snug text-apple-dim">{t.sub}</dd>
                  </div>
                ))}
              </dl>
            </div>

            <div className="lg:col-span-7">
              <div className="apple-glass rounded-3xl p-2.5 sm:p-3 shadow-2xl border border-apple-border relative">
                <div className="flex items-center justify-between px-2 pb-2.5">
                  <div className="flex items-center gap-1.5">
                    <span className="w-2.5 h-2.5 rounded-full" style={{ background: tint('--apple-red', 80) }} />
                    <span className="w-2.5 h-2.5 rounded-full" style={{ background: tint('--apple-orange', 80) }} />
                    <span className="w-2.5 h-2.5 rounded-full" style={{ background: tint('--apple-green', 80) }} />
                    <span className="text-[11px] font-mono text-apple-muted ml-2 hidden sm:inline">quentra · terminal · BTC/USDT 30m</span>
                  </div>
                  <span className="text-[10px] font-mono text-apple-dim">screenshot of the app</span>
                </div>
                <Shot name="chart" theme={theme} eager onOpen={(src, alt) => setLightbox({ src, alt })} />
                {featured ? (
                  <div className="sm:absolute sm:left-6 sm:bottom-6 mt-2.5 sm:mt-0 apple-glass rounded-2xl px-4 py-3 shadow-xl sm:max-w-[320px] border border-apple-border">
                    <div className="flex items-center justify-between gap-4">
                      <div className="min-w-0">
                        <div className="text-[10px] font-semibold uppercase tracking-wider text-apple-dim">From the ledger · since {sinceYear}</div>
                        <div className="text-sm font-semibold text-apple-text truncate">{featured.name} · BTC {featured.timeframe}</div>
                      </div>
                      <div className="text-right">
                        <div className="text-lg font-bold font-mono tabular-nums text-apple-green">{fmtPct(featured.total_return_pct)}</div>
                        <div className="text-[10px] font-mono text-apple-dim">{bh === null ? '' : `vs ${fmtPct(bh)} hold`}</div>
                      </div>
                    </div>
                    {featured.max_drawdown_pct !== null ? (
                      <div className="mt-1.5 text-[11px] text-apple-muted font-mono tabular-nums">
                        Max drawdown {fmtPct(featured.max_drawdown_pct)}{featured.profit_factor ? ` · profit factor ${featured.profit_factor.toFixed(2)}` : ''}
                      </div>
                    ) : null}
                  </div>
                ) : null}
              </div>
            </div>
          </div>
        </section>

        {/* 3. Leaderboard */}
        <section id="leaderboard" className="scroll-mt-20 px-4 sm:px-6 py-16 md:py-24 border-t border-apple-border" aria-labelledby="leaderboard-title">
          <div className="max-w-[1200px] mx-auto space-y-8">
            <SectionHead id="leaderboard-title" eyebrow={`Leaderboard · BTC · Jan ${sinceYear} to today`} title="Ranked by total return, after fees.">
              Each bar is one algorithm&apos;s total return on BTC. The dashed line is what simply buying and holding BTC returned over the same period
              {beatCount !== null ? <>. <b className="text-apple-text">{beatCount} of {total}</b> cleared it.</> : '.'}
            </SectionHead>

            <div className="apple-glass rounded-3xl p-2 sm:p-3">
              <div className="hidden md:grid grid-cols-[2.5rem_minmax(0,1.3fr)_minmax(0,2.4fr)_6.5rem_8rem] items-center gap-4 px-4 py-2 text-[11px] font-medium text-apple-dim">
                <span>#</span><span>Algorithm</span>
                <span className="flex items-center gap-2">
                  Return
                  {bh !== null ? (
                    <span className="inline-flex items-center gap-1.5"><i className="inline-block w-3 border-t-2 border-dashed border-apple-muted" />BTC buy &amp; hold {fmtPct(bh)}</span>
                  ) : null}
                </span>
                <span className="text-right">Total return</span>
                <span className="text-right">vs buy &amp; hold</span>
              </div>
              <ol className="divide-y divide-apple-border">
                {visibleAlgos.map((a, i) => {
                  const beats = bh !== null && a.total_return_pct > bh;
                  const neg = a.total_return_pct < 0;
                  const kind = algoKind(a);
                  return (
                    <li key={a.id}>
                      <button
                        type="button"
                        onClick={() => handleLaunch(a.id)}
                        className="w-full text-left grid grid-cols-[2rem_minmax(0,1fr)_auto] md:grid-cols-[2.5rem_minmax(0,1.3fr)_minmax(0,2.4fr)_6.5rem_8rem] items-center gap-x-3 md:gap-4 gap-y-2 px-3 md:px-4 py-3.5 rounded-2xl hover:bg-black/[0.025] dark:hover:bg-white/[0.04] transition-colors cursor-pointer focus:outline-none focus-visible:ring-2 focus-visible:ring-apple-blue"
                        aria-label={`${a.name}, ${kind} ${a.timeframe}, total return ${fmtPct(a.total_return_pct)}. Open in the terminal`}
                      >
                        <span className="font-mono text-sm tabular-nums text-apple-dim">{i + 1}</span>
                        <span className="min-w-0 flex items-center gap-2">
                          <span className="font-semibold text-apple-text truncate">{a.name}</span>
                          <span className="shrink-0 text-[10px] font-semibold uppercase tracking-wide px-1.5 py-0.5 rounded-md"
                            style={kind === 'Short'
                              ? { color: 'var(--apple-red)', background: tint('--apple-red', 11) }
                              : kind === 'Macro'
                                ? { color: 'var(--apple-purple)', background: tint('--apple-purple', 12) }
                                : { color: 'var(--apple-green)', background: tint('--apple-green', 12) }}>
                            {kind}
                          </span>
                          <span className="hidden sm:inline shrink-0 text-[11px] font-mono text-apple-dim uppercase">{a.timeframe}</span>
                          {a.experimental ? <ExperimentalChip size="xs" /> : null}
                        </span>
                        <span className={`md:hidden text-right font-mono font-bold tabular-nums ${neg ? 'text-apple-red' : 'text-apple-text'}`}>{fmtPct(a.total_return_pct)}</span>
                        <span className="col-span-3 md:col-span-1 relative h-2.5 rounded-full" style={{ background: tint('--apple-muted', 14) }} aria-hidden="true">
                          <span className="absolute inset-y-0 left-0 rounded-full transition-[width] duration-700"
                            style={{ width: `${scale.width(a.total_return_pct)}%`, background: neg ? 'var(--apple-red)' : beats ? 'var(--apple-blue)' : tint('--apple-blue', 45) }} />
                          {scale.marker !== null ? (
                            <span className="absolute -inset-y-1 border-l-2 border-dashed border-apple-muted" style={{ left: `${scale.marker}%` }} />
                          ) : null}
                        </span>
                        <span className={`hidden md:block text-right font-mono font-bold tabular-nums ${neg ? 'text-apple-red' : 'text-apple-text'}`}>{fmtPct(a.total_return_pct)}</span>
                        <span className="col-span-3 md:col-span-1 md:text-right text-[11px] md:text-xs font-medium">
                          {bh === null ? (
                            <span className="text-apple-dim">—</span>
                          ) : beats ? (
                            <span className="inline-flex items-center gap-1 text-apple-green"><Check className="w-3.5 h-3.5" />{fmtPct(a.total_return_pct - bh)} vs hold</span>
                          ) : (
                            <span className="text-apple-muted">Below buy &amp; hold</span>
                          )}
                        </span>
                      </button>
                    </li>
                  );
                })}
              </ol>
              {algos.length > 4 ? (
                <div className="px-2 pt-2 pb-1">
                  <button
                    type="button"
                    onClick={() => setShowAll((v) => !v)}
                    aria-expanded={showAll}
                    className="w-full h-11 rounded-2xl border border-apple-border text-sm font-semibold text-apple-text hover:bg-black/[0.03] dark:hover:bg-white/[0.05] transition-colors flex items-center justify-center gap-1.5 cursor-pointer"
                  >
                    {showAll ? 'Show top 4' : `Show all ${algos.length} algorithms`}
                    <ChevronDown className={`w-4 h-4 transition-transform ${showAll ? 'rotate-180' : ''}`} />
                  </button>
                </div>
              ) : null}
            </div>
            <p className="text-xs text-apple-dim leading-relaxed max-w-3xl">
              Ledgers rebuilt from Binance candles since January {sinceYear} with 0.18% round-trip fees. Short algorithms are designed for falling markets and are not expected to beat buy &amp; hold in a rising one. ETH ledgers are in the terminal.
            </p>
          </div>
        </section>

        {/* 4. Bull vs bear years */}
        {years ? (
          <section id="years" className="scroll-mt-20 px-4 sm:px-6 py-16 md:py-24 border-t border-apple-border" aria-labelledby="years-title">
            <div className="max-w-[1200px] mx-auto space-y-8">
              <SectionHead id="years-title" eyebrow={`Year by year · ${summary.featured.name} vs BTC`} title="It trails in bull years. It holds up in bear years.">
                Our top algorithm with a large sample, year by year against BTC buy &amp; hold. Staying out of the market during crashes is where most of the edge comes from, not beating every rally.
              </SectionHead>
              <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
                <div className="lg:col-span-4 apple-glass rounded-3xl p-5 sm:p-6 flex flex-col gap-4">
                  <p className="text-lg font-semibold tracking-tight text-apple-text leading-snug">
                    In the {years.downYears} year{years.downYears === 1 ? '' : 's'} BTC fell, {summary.featured.name} did better in {years.downBeaten}.
                    {years.upYears ? <span className="text-apple-muted font-normal"> In the {years.upYears} up years it beat BTC {years.upBeaten === 0 ? 'in none' : `in ${years.upBeaten}`}.</span> : null}
                  </p>
                  <div className="grid grid-cols-2 gap-2.5">
                    {[
                      [`${years.worst.year}${years.worst.ytd ? ' YTD' : ''}`, fmtPct(years.worst.algo_pct), `BTC ${fmtPct(years.worst.buy_and_hold_pct)}`],
                      [`${years.latest.year}${years.latest.ytd ? ' YTD' : ''}`, fmtPct(years.latest.algo_pct), `BTC ${fmtPct(years.latest.buy_and_hold_pct)}`],
                      ['Max drawdown', fmtPct(featured?.max_drawdown_pct), `closed trades, since ${sinceYear}`],
                      ['Profit factor', featured?.profit_factor ? featured.profit_factor.toFixed(2) : '—', `since ${sinceYear}`],
                    ].map(([label, value, sub]) => (
                      <div key={label} className="rounded-2xl border border-apple-border bg-apple-surface p-3">
                        <div className="text-[11px] text-apple-muted">{label}</div>
                        <div className="text-base font-bold font-mono tabular-nums text-apple-text">{value}</div>
                        <div className="text-[10px] text-apple-dim">{sub}</div>
                      </div>
                    ))}
                  </div>
                  <p className="text-xs text-apple-dim mt-auto">Every algorithm has this year-by-year and month-by-month view in the terminal.</p>
                </div>
                <div className="lg:col-span-8 apple-glass rounded-3xl p-5 sm:p-6">
                  <div className="flex flex-wrap items-center gap-4 text-[11px] text-apple-muted mb-4">
                    <span className="inline-flex items-center gap-1.5"><i className="w-2.5 h-2.5 rounded-sm bg-apple-blue" />{summary.featured.name} (BTC {summary.featured.timeframe})</span>
                    <span className="inline-flex items-center gap-1.5"><i className="w-2.5 h-2.5 rounded-sm" style={{ background: tint('--apple-muted', 55) }} />BTC buy &amp; hold</span>
                  </div>
                  <ul className="space-y-3.5">
                    {years.rows.map((y) => (
                      <li key={y.year} className="grid grid-cols-[4.2rem_minmax(0,1fr)_4.6rem] sm:grid-cols-[5rem_minmax(0,1fr)_5.5rem] items-center gap-3">
                        <div>
                          <div className="font-mono text-sm font-semibold tabular-nums text-apple-text">{y.year}{y.ytd ? <span className="text-[10px] text-apple-dim font-normal"> YTD</span> : null}</div>
                          <div className={`text-[10px] font-medium ${y.buy_and_hold_pct < 0 ? 'text-apple-red' : 'text-apple-green'}`}>BTC {y.buy_and_hold_pct < 0 ? 'down' : 'up'}</div>
                        </div>
                        <div className="relative h-8" aria-label={`${y.year}: ${summary.featured.name} ${fmtPct(y.algo_pct)}, BTC ${fmtPct(y.buy_and_hold_pct)}`}>
                          <span className="absolute inset-y-0 w-px bg-apple-border" style={{ left: `${years.zero}%` }} />
                          <span className="absolute top-0.5 h-3 rounded-sm bg-apple-blue" style={{ left: `${y.algoBar.left}%`, width: `${Math.max(0.6, y.algoBar.width)}%` }} />
                          <span className="absolute bottom-0.5 h-3 rounded-sm" style={{ left: `${y.bhBar.left}%`, width: `${Math.max(0.6, y.bhBar.width)}%`, background: tint('--apple-muted', 55) }} />
                        </div>
                        <div className="text-right font-mono tabular-nums leading-tight">
                          <div className={`text-sm font-bold ${y.algo_pct < 0 ? 'text-apple-red' : 'text-apple-text'}`}>{fmtPct(y.algo_pct)}</div>
                          <div className="text-[11px] text-apple-dim">{fmtPct(y.buy_and_hold_pct)}</div>
                        </div>
                      </li>
                    ))}
                  </ul>
                  <p className="mt-5 text-[11px] text-apple-dim leading-relaxed">
                    Calendar-year returns after fees, trades grouped by entry year as in the terminal. The current year is year to date. Bars share one scale; zero is the thin vertical line.
                  </p>
                </div>
              </div>
            </div>
          </section>
        ) : null}

        {/* 5. Product tour */}
        <section id="tour" className="scroll-mt-20 px-4 sm:px-6 py-16 md:py-24 border-t border-apple-border" aria-labelledby="tour-title">
          <div className="max-w-[1200px] mx-auto space-y-8">
            <SectionHead id="tour-title" eyebrow="Product tour" title="Five screens. Everything you need to judge a signal.">
              Each view below is a real screenshot of the terminal you get when you launch it.
            </SectionHead>
            <div className="-mx-4 sm:mx-0 px-4 sm:px-0 overflow-x-auto no-scrollbar">
              <div role="tablist" aria-label="Product tour" onKeyDown={onTourKey}
                className="inline-flex gap-1 p-1 rounded-2xl border border-apple-border bg-black/[0.03] dark:bg-white/[0.04] whitespace-nowrap">
                {TOUR.map((t, i) => {
                  const Icon = t.icon;
                  const active = i === tour;
                  return (
                    <button
                      key={t.id}
                      ref={(el) => { tabRefs.current[i] = el; }}
                      role="tab"
                      id={`tour-tab-${t.id}`}
                      aria-selected={active}
                      aria-controls={`tour-panel-${t.id}`}
                      tabIndex={active ? 0 : -1}
                      onClick={() => setTour(i)}
                      className={`h-10 px-3.5 rounded-xl text-[13px] font-medium inline-flex items-center gap-2 transition-all cursor-pointer focus:outline-none focus-visible:ring-2 focus-visible:ring-apple-blue ${
                        active ? 'bg-white dark:bg-white/15 text-apple-text shadow-sm font-semibold' : 'text-apple-muted hover:text-apple-text'
                      }`}
                    >
                      <Icon className={`w-4 h-4 ${active ? 'text-apple-blue' : ''}`} />
                      {t.label}
                    </button>
                  );
                })}
              </div>
            </div>
            {TOUR.map((t, i) => (
              <div
                key={t.id}
                role="tabpanel"
                id={`tour-panel-${t.id}`}
                aria-labelledby={`tour-tab-${t.id}`}
                hidden={i !== tour}
                className={i === tour ? 'grid grid-cols-1 lg:grid-cols-12 gap-6 lg:gap-10 items-center' : 'hidden'}
              >
                <div className="lg:col-span-4 order-2 lg:order-1 space-y-4">
                  <h3 className="text-2xl font-bold tracking-tight text-apple-text leading-tight">{t.title}</h3>
                  <p className="text-sm text-apple-muted leading-relaxed">{t.body}</p>
                  <ul className="space-y-2">
                    {t.points.map((p) => (
                      <li key={p} className="flex items-start gap-2 text-sm text-apple-text">
                        <Check className="w-4 h-4 mt-0.5 text-apple-green shrink-0" />{p}
                      </li>
                    ))}
                  </ul>
                  <button type="button" onClick={() => handleLaunch()} className="inline-flex items-center gap-1 text-sm font-semibold text-apple-blue hover:underline cursor-pointer">
                    Open it in the terminal <ArrowRight className="w-4 h-4" />
                  </button>
                </div>
                <div className="lg:col-span-8 order-1 lg:order-2">
                  <div className="apple-glass rounded-3xl p-2 sm:p-2.5 shadow-xl">
                    <Shot name={t.shot} theme={theme} onOpen={(src, alt) => setLightbox({ src, alt })} />
                  </div>
                </div>
              </div>
            ))}
          </div>
        </section>

        {/* 6. How the numbers are built */}
        <section id="method" className="scroll-mt-20 px-4 sm:px-6 py-16 md:py-24 border-t border-apple-border" aria-labelledby="method-title">
          <div className="max-w-[1200px] mx-auto space-y-8">
            <SectionHead id="method-title" eyebrow="Methodology" title="How the numbers are built.">
              One set of rules for every algorithm, so the leaderboard compares like with like.
            </SectionHead>
            <ol className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
              {[
                ['--apple-blue', 'Real candles since Jan ' + sinceYear, 'Every ledger is rebuilt from verified Binance BTC and ETH candles. No hand-picked start date.'],
                ['--apple-cyan', 'Decided on candle close', 'A signal only counts once its candle has closed, so the history never uses information a trader could not have had.'],
                ['--apple-green', 'Fees on every trade', '0.18% is deducted per round trip. Every algorithm has a defined exit: a hard stop, or for the weekly model a trend flip.'],
                ['--apple-orange', 'Always next to buy & hold', 'Total, every year and every month, plus the drawdown inside each trade, side by side with simply holding.'],
              ].map(([color, title, body], i) => (
                <li key={title} className="apple-glass rounded-3xl p-5">
                  <span className="w-8 h-8 rounded-xl inline-flex items-center justify-center text-sm font-bold font-mono"
                    style={{ color: `var(${color})`, background: tint(color, 13) }}>{i + 1}</span>
                  <h3 className="mt-3 text-[15px] font-semibold text-apple-text">{title}</h3>
                  <p className="mt-1.5 text-[13px] text-apple-muted leading-relaxed">{body}</p>
                </li>
              ))}
            </ol>
            <div className="flex flex-wrap gap-2">
              {[[Radar, 'Signal Radar'], [Bell, 'Notifications'], [CalendarRange, 'Year & month vs buy & hold'], [FileText, 'Drawdown per trade'], [Calculator, 'Risk calculator']].map(([Icon, label]) => (
                <span key={label} className="inline-flex items-center gap-1.5 rounded-full border border-apple-border bg-apple-surface px-3 py-1.5 text-xs text-apple-muted">
                  <Icon className="w-3.5 h-3.5 text-apple-blue" />{label}
                </span>
              ))}
            </div>
          </div>
        </section>

        {/* 7. FAQ */}
        <section id="faq" className="scroll-mt-20 px-4 sm:px-6 py-16 md:py-24 border-t border-apple-border" aria-labelledby="faq-title">
          <div className="max-w-[1200px] mx-auto grid grid-cols-1 lg:grid-cols-12 gap-8">
            <div className="lg:col-span-4">
              <SectionHead id="faq-title" eyebrow="FAQ" title="Straight answers." />
            </div>
            <div className="lg:col-span-8 space-y-2.5">
              {FAQ.map(([q, a], i) => (
                <details key={q} open={i === 0} className="group apple-glass rounded-2xl px-5 [&_summary::-webkit-details-marker]:hidden">
                  <summary className="flex items-center justify-between gap-4 py-4 cursor-pointer list-none text-[15px] font-semibold text-apple-text">
                    {q}
                    <ChevronDown className="w-4 h-4 text-apple-muted shrink-0 transition-transform group-open:rotate-180" />
                  </summary>
                  <p className="pb-4 -mt-1 text-sm text-apple-muted leading-relaxed">{a}</p>
                </details>
              ))}
            </div>
          </div>
        </section>

        {/* 8. Final call to action + risk note */}
        <section className="px-4 sm:px-6 pb-16 md:pb-24">
          <div className="max-w-[1200px] mx-auto space-y-4">
            <div className="apple-glass rounded-3xl px-6 py-10 sm:px-10 sm:py-14 text-center relative overflow-hidden">
              <div className="absolute inset-0 -z-10 pointer-events-none" style={{ background: `radial-gradient(60% 80% at 50% 0%, ${tint('--apple-blue', 14)}, transparent)` }} />
              <h2 className="text-[28px] sm:text-4xl font-bold tracking-tight text-apple-text leading-tight">See which algorithms are close to a signal right now.</h2>
              <p className="mt-3 text-sm sm:text-base text-apple-muted">Live BTC and ETH charts, the Signal Radar and every ledger in one terminal.</p>
              <button
                onClick={() => handleLaunch()}
                className="mt-7 h-12 px-7 bg-apple-blue hover:brightness-110 active:scale-[0.98] text-white text-sm font-semibold rounded-2xl inline-flex items-center gap-2 transition-all cursor-pointer shadow-md"
              >
                Launch Terminal <ArrowRight className="w-4 h-4" />
              </button>
            </div>
            <aside id="risk-note" className="rounded-2xl border border-apple-border px-5 py-4 text-xs text-apple-muted leading-relaxed" aria-label="Risk note">
              <b className="text-apple-text">Not financial advice.</b> Performance figures are hypothetical, rebuilt from historical Binance candles with fees, and past performance does not guarantee future results. Crypto assets are volatile and leveraged trading can lose more than your initial margin. Quentra provides information only and does not place trades for you.
            </aside>
          </div>
        </section>
      </main>

      <Footer status={status} onLaunch={handleLaunch} />
      <div className="h-20 sm:hidden" aria-hidden="true" />

      {/* Mobile sticky launch bar */}
      <div
        className={`sm:hidden fixed inset-x-0 bottom-0 z-40 px-4 pt-3 pb-[max(12px,env(safe-area-inset-bottom))] border-t border-apple-border backdrop-blur-2xl transition-transform duration-300 ${showStickyCta ? 'translate-y-0' : 'translate-y-full'}`}
        style={{ background: tint('--apple-canvas', 97), boxShadow: '0 -8px 24px rgba(0,0,0,0.06)' }}
        aria-hidden={!showStickyCta}
      >
        <div className="flex items-center gap-3">
          <div className="min-w-0 flex-1">
            <div className="text-[13px] font-semibold text-apple-text truncate">{total} algorithms · BTC &amp; ETH</div>
            <div className="text-[11px] text-apple-muted truncate">{beatCount !== null ? `${beatCount} beat BTC buy & hold since ${sinceYear}` : 'Signals decided on candle close'}</div>
          </div>
          <button
            onClick={() => handleLaunch()}
            tabIndex={showStickyCta ? 0 : -1}
            className="h-11 px-4 bg-apple-blue text-white text-sm font-semibold rounded-xl inline-flex items-center gap-1.5 shrink-0 cursor-pointer"
          >
            Launch <ArrowRight className="w-4 h-4" />
          </button>
        </div>
      </div>

      {/* Screenshot lightbox */}
      {lightbox && (
        <div
          role="dialog"
          aria-modal="true"
          aria-label={lightbox.alt}
          onClick={() => setLightbox(null)}
          className="fixed inset-0 z-50 bg-black/80 backdrop-blur-md flex items-center justify-center p-3 sm:p-8"
        >
          <div onClick={(e) => e.stopPropagation()} className="relative max-w-6xl w-full">
            <button
              type="button"
              onClick={() => setLightbox(null)}
              className="absolute -top-12 right-0 w-10 h-10 rounded-full bg-white/10 hover:bg-white/20 text-white flex items-center justify-center cursor-pointer"
              aria-label="Close"
            >
              <X className="w-5 h-5" />
            </button>
            <img src={lightbox.src} alt={lightbox.alt} className="w-full h-auto max-h-[85vh] object-contain rounded-2xl" />
          </div>
        </div>
      )}
    </div>
  );
}
