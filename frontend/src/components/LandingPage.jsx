import React, { useEffect, useMemo, useRef, useState } from 'react';
import { ArrowRight, Bell, Check, ChevronDown, ChevronRight, Moon, Sun, X } from 'lucide-react';
import strategiesData from '../data/strategiesData.json';
import { useAuth } from '../context/AuthContext';
import { dayChange } from '../utils/dayChange';
import { formatPrice, formatPercent, playRetroSound } from '../utils/formatters';
import { algosFromCatalog, algoKind, fmtPct, landingReadings, leaderboardScale, yearComparison } from '../utils/landingData';
import { ExperimentalChip } from './ExperimentalBadge';
import Footer from './Footer';
import Snapshot from './landing/Snapshot';
import { useLandingNow } from './landing/useLandingNow';

// Tints via color-mix: this Tailwind setup does not generate opacity variants
// of the CSS-variable colours (bg-apple-blue/10 renders nothing).
const tint = (v, pct) => `color-mix(in srgb, var(${v}) ${pct}%, transparent)`;
const WRAP = 'max-w-[1200px] mx-auto';
const TOP_ALGOS = 7;
const SHOTS_DATE = '29 Dec 2026';

const NAV = [['Features', 'features'], ['Track record', 'record'], ['Automation', 'automation'], ['Questions', 'faq']];
const AGENT_CAN = ['Open and close positions for algos you enabled', 'Place and move stop-loss and take-profit'];
const AGENT_NEVER = ['Withdraw or transfer your funds', 'Access your wallet or its private key'];

const faq = (coins) => [
  ['Does Quentra trade for me?', 'Only if you switch it on. With a connected wallet, the algorithms you choose can place orders on Hyperliquid. Otherwise nothing is traded unless you place the order yourself.'],
  ['Can Quentra take my money?', 'No. Orders go through a separate trading agent that you approve. It can open and close positions, but it cannot withdraw or transfer funds, and you can revoke it at any time.'],
  ['Are these live results or backtests?', 'Ledgers rebuilt from Binance candles since January 2020, with 0.18% round-trip fees taken off every trade. New signals follow the same rules and are added to the same ledger.'],
  ['Which coins are covered?', `The algorithms are built and measured on Bitcoin and Ethereum. Charts and the Screener cover ${coins} Binance USDT pairs, where an algorithm can be previewed and is marked as not tested.`],
  ['Do I need a wallet?', 'Not to look around. Sign in with your email to follow signals, draw on charts and save filters. A wallet is only needed for trading.'],
];

const Heading = ({ children, className = '' }) => (
  <h2 className={`text-[30px] sm:text-[44px] font-bold tracking-tight leading-[1.06] text-apple-text text-balance ${className}`}>{children}</h2>
);

const Bone = ({ className = '' }) => (
  <span className={`inline-block rounded-md motion-safe:animate-pulse ${className}`} style={{ background: tint('--apple-muted', 18) }} />
);

/** One feature: words on top, a real piece of the screen running off the edge below. */
function Feature({ title, children, className = '', art }) {
  return (
    <article className={`apple-glass rounded-3xl overflow-hidden flex flex-col min-w-0 ${className}`}>
      <div className="p-6 sm:p-8 pb-0 sm:pb-0 max-w-[54ch]">
        <h3 className="text-[22px] sm:text-[26px] font-bold tracking-tight leading-[1.15] text-apple-text">{title}</h3>
        <p className="mt-2.5 text-[15px] leading-relaxed text-apple-muted">{children}</p>
      </div>
      <div className="mt-6 flex-1 min-h-0 flex flex-col justify-end">{art}</div>
    </article>
  );
}

/** The four live readings on top of the hero screen. */
function Readings({ now, failed }) {
  const loading = !now && !failed;
  return (
    <dl className="grid grid-cols-2 lg:grid-cols-4 border-b border-apple-border" aria-label="Market right now" aria-busy={loading}>
      {landingReadings(now).map(({ id, label, value, sub, color }, i) => (
        <div key={id} className={`min-w-0 px-3 min-[380px]:px-4 sm:px-6 py-4 border-apple-border ${i % 2 ? 'border-l' : ''} ${i === 2 ? 'lg:border-l' : ''} ${i > 1 ? 'border-t lg:border-t-0' : ''}`}>
          <dt className="text-[13px] text-apple-muted flex items-center gap-2">
            <i className="w-2 h-2 rounded-full shrink-0" style={{ background: `var(${color})` }} aria-hidden="true" />{label}
          </dt>
          <dd className="mt-1 text-[20px] sm:text-[23px] font-bold tracking-tight tabular-nums text-apple-text">
            {value ?? (loading ? <Bone className="h-5 w-24 align-middle" /> : '—')}
          </dd>
          <dd className="min-h-[20px] text-[13px] leading-5 text-apple-muted tabular-nums">{loading ? <Bone className="h-3 w-28 align-middle" /> : sub || 'Not available right now'}</dd>
        </div>
      ))}
    </dl>
  );
}

function Leaderboard({ algos, bh, total, onOpen }) {
  const [all, setAll] = useState(false);
  const scale = useMemo(() => leaderboardScale(algos, bh), [algos, bh]);
  return (
    <div id="leaderboard" className="scroll-mt-24 apple-glass rounded-3xl p-3 sm:p-5 min-w-0">
      <div className="flex flex-wrap justify-between gap-x-4 gap-y-1 px-2 pt-2 pb-2 text-[13px] text-apple-muted">
        <span>Total return on BTC</span>
        {bh === null ? null : (
          <span className="inline-flex items-center gap-2"><i className="w-4 border-t-2 border-dashed border-apple-muted" aria-hidden="true" />Holding BTC {fmtPct(bh)}</span>
        )}
      </div>
      <ol id="leaderboard-list">
        {(all ? algos : algos.slice(0, TOP_ALGOS)).map((a) => {
          const beats = bh !== null && a.total_return_pct > bh;
          const negative = a.total_return_pct < 0;
          return (
            <li key={a.id}>
              <button type="button" onClick={() => onOpen(a.id)}
                aria-label={`${a.name}, ${algoKind(a)} ${a.timeframe}, total return ${fmtPct(a.total_return_pct)}. Open it in Quentra`}
                className="group w-full text-left px-2 py-2.5 rounded-xl hover:bg-black/[0.03] dark:hover:bg-white/[0.05] transition-colors cursor-pointer">
                <span className="flex items-center justify-between gap-3">
                  <span className="min-w-0 flex items-center gap-2">
                    <span className="text-[15px] font-semibold text-apple-text truncate">{a.name}</span>
                    <span className="text-[13px] text-apple-muted whitespace-nowrap">{algoKind(a)}, {a.timeframe}</span>
                    {a.experimental ? <ExperimentalChip size="xs" /> : null}
                  </span>
                  <span className="flex items-center gap-1 shrink-0">
                    <span className={`font-mono text-[15px] font-bold tabular-nums ${negative ? 'text-apple-red' : 'text-apple-text'}`}>{fmtPct(a.total_return_pct)}</span>
                    <ChevronRight className="w-4 h-4 text-apple-dim transition-transform motion-safe:group-hover:translate-x-0.5" aria-hidden="true" />
                  </span>
                </span>
                <span className="relative block mt-2 h-2 rounded-full" style={{ background: tint('--apple-muted', 13) }} aria-hidden="true">
                  <span className="absolute inset-y-0 left-0 rounded-full motion-safe:transition-[width] duration-700"
                    style={{ width: `${scale.width(a.total_return_pct)}%`, background: beats ? 'var(--apple-blue)' : tint('--apple-blue', 45) }} />
                  {scale.marker === null ? null : <span className="absolute -inset-y-1 border-l-2 border-dashed border-apple-muted" style={{ left: `${scale.marker}%` }} />}
                </span>
              </button>
            </li>
          );
        })}
      </ol>
      {algos.length > TOP_ALGOS ? (
        <button type="button" onClick={() => setAll((v) => !v)} aria-expanded={all} aria-controls="leaderboard-list"
          className="mt-1 px-2 inline-flex items-center gap-1 min-h-[44px] text-[15px] font-semibold text-apple-blue cursor-pointer">
          {all ? 'Show fewer' : `Show all ${total}`}<ChevronDown className={`w-4 h-4 motion-safe:transition-transform ${all ? 'rotate-180' : ''}`} aria-hidden="true" />
        </button>
      ) : null}
    </div>
  );
}

function YearByYear({ name, years }) {
  const { downYears, downBeaten, upYears, upBeaten } = years;
  return (
    <div id="years" className="scroll-mt-24 apple-glass rounded-3xl p-5 sm:p-7 min-w-0">
      <h3 className="text-[19px] font-semibold tracking-tight leading-snug text-apple-text">
        {name} did better in {downBeaten} of the {downYears} years Bitcoin fell, and {upBeaten === 0 ? 'in none' : `in ${upBeaten}`} of the {upYears} it rose.
      </h3>
      <div className="mt-3 flex flex-wrap gap-x-4 gap-y-1 text-[13px] text-apple-muted">
        <span className="inline-flex items-center gap-1.5"><i className="w-2.5 h-2.5 rounded-sm bg-apple-blue" aria-hidden="true" />{name}</span>
        <span className="inline-flex items-center gap-1.5"><i className="w-2.5 h-2.5 rounded-sm" style={{ background: tint('--apple-muted', 55) }} aria-hidden="true" />Holding BTC</span>
      </div>
      <ul className="mt-5 space-y-3.5">
        {years.rows.map((y) => (
          <li key={y.year} className="grid grid-cols-[3.5rem_minmax(0,1fr)_4.8rem] sm:grid-cols-[4.5rem_minmax(0,1fr)_4.8rem] items-center gap-3">
            <div className="font-mono text-[14px] font-semibold tabular-nums text-apple-text">
              {y.year}{y.ytd ? <span className="block font-sans text-[12px] font-normal text-apple-muted">so far</span> : null}
            </div>
            <div className="relative h-8" aria-hidden="true">
              <span className="absolute inset-y-0 w-px" style={{ left: `${years.zero}%`, background: 'var(--apple-border-hover)' }} />
              <span className="absolute top-0.5 h-3 rounded-sm bg-apple-blue" style={{ left: `${y.algoBar.left}%`, width: `${Math.max(0.6, y.algoBar.width)}%` }} />
              <span className="absolute bottom-0.5 h-3 rounded-sm" style={{ left: `${y.bhBar.left}%`, width: `${Math.max(0.6, y.bhBar.width)}%`, background: tint('--apple-muted', 55) }} />
            </div>
            <div className="text-right font-mono tabular-nums leading-tight">
              <div className={`text-[14px] font-bold ${y.algo_pct < 0 ? 'text-apple-red' : 'text-apple-text'}`}><span className="sr-only">{name} </span>{fmtPct(y.algo_pct)}</div>
              <div className="text-[12px] text-apple-muted"><span className="sr-only">Holding BTC </span>{fmtPct(y.buy_and_hold_pct)}</div>
            </div>
          </li>
        ))}
      </ul>
    </div>
  );
}

const Limits = ({ title, items, icon: Icon, color }) => (
  <div>
    <h3 className="font-semibold text-apple-text">{title}</h3>
    <ul className="mt-2.5 space-y-2 text-apple-muted">
      {items.map((t) => <li key={t} className="flex gap-2"><Icon className={`w-4 h-4 mt-1 shrink-0 ${color}`} aria-hidden="true" />{t}</li>)}
    </ul>
  </div>
);

export default function LandingPage({ ticker, status, theme, onToggleTheme, onEnterDashboard }) {
  const { user, isAuthenticated, openAuthModal } = useAuth();
  const { now, at, failed } = useLandingNow();
  const [summary, setSummary] = useState(null);
  const [showStickyCta, setShowStickyCta] = useState(false);
  const heroCtaRef = useRef(null);

  // Live figures; the bundled catalog shows until they arrive.
  useEffect(() => {
    let alive = true;
    fetch('/api/landing/summary?symbol=BTCUSDT')
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error(`HTTP ${r.status}`))))
      .then((d) => { if (alive && Array.isArray(d?.algos) && d.algos.length) setSummary(d); })
      .catch(() => {});
    return () => { alive = false; };
  }, []);

  const fallbackAlgos = useMemo(() => algosFromCatalog(strategiesData), []);
  const algos = summary?.algos || fallbackAlgos;
  const total = summary?.total || algos.length;
  const bh = summary?.buy_and_hold?.return_pct ?? null;
  const beatCount = summary?.beat_count ?? null;
  const years = useMemo(() => yearComparison(summary?.featured?.years), [summary]);
  const coins = now?.coins || 'hundreds of';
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

  return (
    <div className="min-h-screen bg-apple-canvas text-apple-text selection:bg-apple-blue selection:text-white transition-colors duration-200">
      <header className="sticky top-0 z-40 backdrop-blur-2xl border-b border-apple-border" style={{ background: tint('--apple-canvas', 84) }}>
        <div className={`${WRAP} px-4 sm:px-6 h-16 flex items-center justify-between gap-3`}>
          <a href="#top" className="flex items-center gap-2.5 font-semibold tracking-tight text-[17px] text-apple-text" aria-label="Quentra home">
            <span className="w-7 h-7 rounded-lg bg-apple-blue grid place-items-center text-[13px] font-bold text-white" aria-hidden="true">Q</span>Quentra
          </a>
          <nav className="hidden lg:flex gap-7 text-[13px] font-medium text-apple-muted" aria-label="Sections">
            {NAV.map(([label, id]) => <a key={id} href={`#${id}`} className="py-2 hover:text-apple-text transition-colors">{label}</a>)}
          </nav>
          <div className="flex items-center gap-1.5 sm:gap-2.5 shrink-0">
            <button type="button" onClick={onToggleTheme} aria-label={theme === 'dark' ? 'Switch to light mode' : 'Switch to dark mode'}
              className="w-10 h-10 rounded-full grid place-items-center text-apple-muted hover:text-apple-text transition-colors cursor-pointer">
              {theme === 'dark' ? <Sun className="w-4 h-4" /> : <Moon className="w-4 h-4" />}
            </button>
            {isAuthenticated ? (
              <span className="hidden sm:block max-w-[140px] truncate text-[13px] font-medium text-apple-muted">{user?.full_name}</span>
            ) : (
              <button type="button" onClick={() => openAuthModal('/app')} className="hidden sm:block h-10 px-2 text-[13px] font-medium text-apple-muted hover:text-apple-text transition-colors cursor-pointer">Log in</button>
            )}
            <button type="button" onClick={() => handleLaunch()} className="h-10 px-4 rounded-xl bg-apple-blue hover:brightness-110 active:scale-[0.98] transition text-white text-[13px] font-semibold cursor-pointer whitespace-nowrap">Open Quentra</button>
          </div>
        </div>
      </header>

      <main id="top">
        <section className="px-4 sm:px-6 pt-12 sm:pt-20" aria-labelledby="hero-title">
          <div className={WRAP}>
            <div className="grid lg:grid-cols-[minmax(0,1fr)_380px] gap-x-16 gap-y-6 items-end">
              <h1 id="hero-title" className="text-[40px] sm:text-[64px] lg:text-[72px] font-bold tracking-[-0.035em] leading-[1.0] text-balance">See what {total} trading algos are waiting for.</h1>
              <div>
                <p className="text-[16px] sm:text-[17px] leading-relaxed text-apple-muted">Quentra watches Bitcoin and Ethereum, shows the exact price that would trigger each algorithm, and keeps every past trade on record.</p>
                <div className="mt-6 flex flex-wrap items-center gap-x-5 gap-y-2" ref={heroCtaRef}>
                  <button type="button" onClick={() => handleLaunch()} className="h-12 px-6 bg-apple-blue hover:brightness-110 active:scale-[0.98] text-white text-[15px] font-semibold rounded-2xl inline-flex items-center gap-2 transition cursor-pointer whitespace-nowrap">
                    Open Quentra <ArrowRight className="w-4 h-4" aria-hidden="true" />
                  </button>
                  <a href="#record" className="min-h-[44px] inline-flex items-center text-[15px] font-semibold text-apple-blue hover:underline">See the record</a>
                </div>
              </div>
            </div>

            <div className="mt-10 sm:mt-14 rounded-3xl border border-apple-border bg-apple-surface shadow-2xl overflow-hidden">
              <Readings now={now} failed={failed} />
              <div className="p-2 sm:p-4 bg-apple-canvas">
                <Snapshot name="markets" phone="chart" theme={theme} eager className="w-full rounded-2xl"
                  alt="The Markets screen: a Bitcoin chart with a trend line, a zone and the entry and stop of the Aurelis algorithm" />
              </div>
            </div>
            <p className="mt-3 text-[13px] leading-relaxed text-apple-muted tabular-nums">
              {price ? <>BTC {formatPrice(price)}{change == null ? '' : ` (${formatPercent(change)} today)`}. </> : null}
              {at ? `${failed ? 'Connection lost, readings from' : 'Live readings, updated'} ${at.toLocaleTimeString('en-GB')}. ` : null}
              The screen is a screenshot from {SHOTS_DATE}.
            </p>
          </div>
        </section>

        <section id="features" className="scroll-mt-16 px-4 sm:px-6 pt-24 sm:pt-32" aria-label="Features">
          <div className={WRAP}>
            <Heading className="max-w-[18ch]">Start with {coins} coins. End with one decision.</Heading>
            <div className="mt-10 grid grid-cols-1 lg:grid-cols-12 gap-4">
              <Feature className="lg:col-span-7" title="Screen the whole market in seconds" art={(
                <div className="pl-6 sm:pl-8 h-[300px] sm:h-[380px] overflow-hidden">
                  <Snapshot name="screentable" theme={theme} className="w-[1040px] max-w-none rounded-tl-2xl border-l border-t border-apple-border" alt="Screener table with price, trend on five timeframes and RSI per coin" />
                </div>
              )}>
                Pick any mix of EMA 25, 50 and 111 and an RSI level, on five timeframes. Save the combination and use it again tomorrow.
              </Feature>
              <Feature className="lg:col-span-5" title="Draw on it, and it stays" art={(
                <div className="pl-6 sm:pl-8 h-[300px] sm:h-[380px] overflow-hidden">
                  <Snapshot name="chart" theme={theme} className="w-full min-w-[640px] max-w-none rounded-tl-2xl border-l border-t border-apple-border" alt="Chart with a trend line, a zone and the levels of an algorithm" />
                </div>
              )}>
                Trend lines, zones and Fibonacci levels are kept in your account and appear on your other devices. Lay an algo over any coin.
              </Feature>
              <article className="lg:col-span-12 min-w-0 apple-glass rounded-3xl overflow-hidden grid lg:grid-cols-[minmax(0,4fr)_minmax(0,8fr)] items-center">
                <div className="p-6 sm:p-8">
                  <h3 className="text-[22px] sm:text-[26px] font-bold tracking-tight leading-[1.15] text-apple-text">Know the trigger before it happens</h3>
                  <p className="mt-2.5 text-[15px] leading-relaxed text-apple-muted">Signal Radar names the price each algorithm needs, how far away it is, and the rule that still blocks it. Signals count only once the candle has closed.</p>
                </div>
                <div className="p-3 pt-0 sm:p-6 sm:pt-0 lg:pt-6 lg:pl-0">
                  <Snapshot name="radar" phone="radar-m" theme={theme} className="w-full rounded-2xl border border-apple-border" alt="Signal Radar: setups close to an entry, with the price they need and the condition that blocks them" />
                </div>
              </article>
              <Feature className="lg:col-span-7" title="Spot the turn into altcoins" art={(
                <div className="pl-6 pb-6 sm:px-8 sm:pb-8 overflow-hidden">
                  <Snapshot name="althistory" theme={theme} className="w-[560px] sm:w-full max-w-none rounded-2xl border border-apple-border" alt="Altcoins against Bitcoin since 2017 with every altseason alert marked" />
                </div>
              )}>
                One status, checked every day, for money moving from Bitcoin into alts. Every alert since 2017 is on the chart, false alarms included.
              </Feature>
              <Feature className="lg:col-span-5" title="Hear about it anywhere" art={(
                <div className="flex justify-center gap-4 px-6 h-[340px] sm:h-[420px] overflow-hidden" style={{ background: `linear-gradient(transparent, ${tint('--apple-blue', 9)})` }}>
                  <Snapshot name="phone" theme={theme} className="w-[46%] max-w-[210px] self-start rounded-[28px] border-[5px] border-[#1D1D1F] dark:border-[#3A3A3C]" alt="Quentra on a phone" />
                  <div className="w-[48%] max-w-[230px] self-center space-y-3">
                    <div className="rounded-2xl bg-apple-surface border border-apple-border shadow-xl p-3 flex gap-2.5">
                      <span className="w-8 h-8 shrink-0 rounded-lg grid place-items-center bg-apple-blue text-white"><Bell className="w-4 h-4" aria-hidden="true" /></span>
                      <div className="min-w-0 text-[13px] leading-snug"><b className="text-apple-text">BUY ETH · Aurelis</b><div className="text-apple-muted">Example notification</div></div>
                    </div>
                    <figure>
                      <Snapshot name="widget" theme={theme} className="w-full rounded-[18px] shadow-xl" alt="iPhone widget with equity and four algos, sample data" />
                      <figcaption className="mt-2 text-center text-[12px] text-apple-muted">Widget, sample data</figcaption>
                    </figure>
                  </div>
                </div>
              )}>
                Notifications on Android and iPhone, also with the app closed. On iPhone, add Quentra to the home screen first. A widget shows your equity and open algos.
              </Feature>
            </div>
          </div>
        </section>

        <section id="record" className="scroll-mt-16 px-4 sm:px-6 pt-24 sm:pt-32" aria-label="Track record">
          <div className={WRAP}>
            <div className="grid lg:grid-cols-[minmax(0,1fr)_380px] gap-x-16 gap-y-4 items-end">
              <Heading>
                {beatCount === null ? `All ${total}, measured against holding Bitcoin.`
                  : `${beatCount} of ${total} beat holding Bitcoin.${beatCount < total ? ' We list the rest too.' : ''}`}
              </Heading>
              <p id="method" className="scroll-mt-24 text-[15px] leading-relaxed text-apple-muted">Total return on BTC since January 2020, after 0.18% fees per trade, calculated from Binance candles. Past performance does not guarantee future results.</p>
            </div>
            <div className={`mt-10 grid grid-cols-1 gap-4 items-start ${years ? 'lg:grid-cols-2' : ''}`}>
              <Leaderboard algos={algos} bh={bh} total={total} onOpen={handleLaunch} />
              {years ? <YearByYear name={summary.featured.name} years={years} /> : null}
            </div>
          </div>
        </section>

        <section id="automation" className="scroll-mt-16 px-4 sm:px-6 pt-24 sm:pt-32" aria-label="Automation">
          <div className={`${WRAP} grid grid-cols-1 lg:grid-cols-2 gap-10 lg:gap-16 items-center`}>
            <div>
              <Heading>Automation is a switch. You hold it.</Heading>
              <p className="mt-4 text-[16px] leading-relaxed text-apple-muted max-w-[52ch]">Follow the signals and do nothing, place your own orders on Hyperliquid, or let chosen algorithms trade with the share of your balance you set. Try it on testnet first.</p>
              <div className="mt-7 grid sm:grid-cols-2 gap-x-8 gap-y-6 text-[15px]">
                <Limits title="The trading agent can" items={AGENT_CAN} icon={Check} color="text-apple-green" />
                <Limits title="It can never" items={AGENT_NEVER} icon={X} color="text-apple-red" />
              </div>
            </div>
            <figure>
              <Snapshot name="automation" theme={theme} className="w-full max-w-[500px] mx-auto rounded-3xl border border-apple-border shadow-2xl" alt="Automation card with a switch per algorithm, demo data" />
              <figcaption className="mt-3 text-center text-[13px] text-apple-muted">Demo data</figcaption>
            </figure>
          </div>
        </section>

        <section id="faq" className="scroll-mt-16 px-4 sm:px-6 pt-24 sm:pt-32" aria-label="Questions">
          <div className={`${WRAP} grid grid-cols-1 lg:grid-cols-[minmax(0,4fr)_minmax(0,8fr)] gap-8`}>
            <Heading>Before you start</Heading>
            <div className="divide-y divide-apple-border border-y border-apple-border">
              {faq(coins).map(([q, a], i) => (
                <details key={q} open={i === 0} className="group [&_summary::-webkit-details-marker]:hidden">
                  <summary className="py-5 flex justify-between gap-4 items-center cursor-pointer list-none text-[17px] font-semibold text-apple-text">
                    {q}<ChevronDown className="w-4 h-4 shrink-0 text-apple-muted motion-safe:transition-transform group-open:rotate-180" aria-hidden="true" />
                  </summary>
                  <p className="pb-5 -mt-1 text-[15px] leading-relaxed text-apple-muted max-w-[65ch]">{a}</p>
                </details>
              ))}
            </div>
          </div>
        </section>

        <section className="px-4 sm:px-6 py-24 sm:py-32" aria-label="Open Quentra">
          <div className={WRAP}>
            <div className="rounded-3xl px-6 py-12 sm:p-16 text-white flex flex-col lg:flex-row lg:items-end justify-between gap-8" style={{ background: '#0071E3' }}>
              <h2 className="text-[32px] sm:text-[48px] font-bold tracking-tight leading-[1.04] max-w-[16ch] text-balance">See what they are waiting for now.</h2>
              <button type="button" onClick={() => handleLaunch()} className="self-start lg:self-auto h-12 px-6 rounded-2xl bg-white hover:bg-white/90 active:scale-[0.98] transition text-[#0058B0] text-[15px] font-semibold inline-flex items-center gap-2 cursor-pointer whitespace-nowrap focus-visible:outline-white">
                Open Quentra <ArrowRight className="w-4 h-4" aria-hidden="true" />
              </button>
            </div>
            <aside id="risk-note" aria-label="Risk note" className="scroll-mt-24 mt-6 text-[13px] leading-relaxed text-apple-muted max-w-[90ch]">
              <b className="text-apple-text">Not financial advice.</b> Performance figures are hypothetical, rebuilt from historical candles with fees, and past performance does not guarantee future results. Crypto is volatile, and leveraged trading can lose more than your initial margin. Quentra never places an order unless you place it yourself or switch automation on.
            </aside>
          </div>
        </section>
      </main>

      <Footer status={status} onLaunch={handleLaunch} />
      <div className="h-20 sm:hidden" aria-hidden="true" />

      {/* Mobile sticky launch bar */}
      <div className={`sm:hidden fixed inset-x-0 bottom-0 z-40 px-4 pt-3 pb-[max(12px,env(safe-area-inset-bottom))] border-t border-apple-border backdrop-blur-2xl motion-safe:transition-transform duration-300 ${showStickyCta ? 'translate-y-0' : 'translate-y-full'}`}
        style={{ background: tint('--apple-canvas', 97) }} aria-hidden={!showStickyCta}>
        <div className="flex items-center gap-3">
          <div className="min-w-0 flex-1">
            <div className="text-[14px] font-semibold text-apple-text truncate">{total} algos on BTC and ETH</div>
            <div className="text-[12px] text-apple-muted truncate">{beatCount === null ? 'Signals decided on candle close' : `${beatCount} beat holding Bitcoin since 2020`}</div>
          </div>
          <button type="button" onClick={() => handleLaunch()} tabIndex={showStickyCta ? 0 : -1}
            className="h-11 px-4 bg-apple-blue text-white text-[14px] font-semibold rounded-xl inline-flex items-center gap-1.5 shrink-0 cursor-pointer">
            Open <ArrowRight className="w-4 h-4" aria-hidden="true" />
          </button>
        </div>
      </div>
    </div>
  );
}
