import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { demoPortfolio, fromHyperliquidReport, recentMonths } from '../../utils/portfolio';
import { shortAddress } from '../../utils/wallet';
import { fetchLivePortfolio, setPositionTpsl, closePosition, closeEveryPosition, getTradeInfo, setLeverage, placeOrder } from '../../utils/walletApi';
import { Card, Pill, tint } from './ui';
import WalletConnectCard from './WalletConnectCard';
import { useAuth } from '../../context/AuthContext';
import NetworkSwitch from './NetworkSwitch';
import PortfolioKpis from './PortfolioKpis';
import EquityCurveCard from './EquityCurveCard';
import DailyPnlCalendar from './DailyPnlCalendar';
import PositionsCard from './PositionsCard';
import AutomationCard from './AutomationCard';
import LiveAutomationCard from './LiveAutomationCard';
import { DISPLAY_TZ } from '../../utils/chartTime';
import MarketPanel from './MarketPanel';
import OrderPanel from './OrderPanel';
import OpenOrdersCard from './OpenOrdersCard';
import { useHlMarket } from './useHlMarket';
import { allocationRows } from '../../utils/execution';
import { AllocationCard, ActivityCard, MonthlyReturnsCard } from './SideCards';

const REFRESH_MS = 30_000;
const LIVE_RANGES = [['day', '24H'], ['week', '7D'], ['month', '30D'], ['allTime', 'All']];
const DEMO_RANGES = [[7, '7D'], [30, '30D'], [90, '90D'], [0, 'All']];

/** Live report of the signed-in wallet, refreshed every 30 s while visible. */
function useLivePortfolio(address, network) {
  const [state, setState] = useState({ data: null, error: null, updatedAt: null, loading: false });
  const [daily, setDaily] = useState({});
  const pendingMonths = useRef(new Set());

  const load = useCallback(async () => {
    setState((s) => ({ ...s, loading: true }));
    try {
      const report = await fetchLivePortfolio();
      const model = fromHyperliquidReport(report);
      setDaily((d) => ({ ...d, ...model.daily }));
      setState({ data: model, error: null, updatedAt: Date.now(), loading: false });
    } catch (err) {
      setState((s) => ({ ...s, error: err.message || 'Could not load your Hyperliquid account', loading: false }));
    }
  }, []);

  const loadMonth = useCallback(async (month) => {
    if (pendingMonths.current.has(month)) return;
    pendingMonths.current.add(month);
    try {
      const model = fromHyperliquidReport(await fetchLivePortfolio(month));
      setDaily((d) => ({ ...d, ...model.daily }));
    } catch {
      setDaily((d) => ({ ...d, [month]: { month, days: [] } }));
    } finally {
      pendingMonths.current.delete(month);
    }
  }, []);

  useEffect(() => {
    setState({ data: null, error: null, updatedAt: null, loading: false });
    setDaily({});
    if (!address) return undefined;
    load();
    const id = setInterval(() => { if (document.visibilityState === 'visible') load(); }, REFRESH_MS);
    return () => clearInterval(id);
  }, [address, network, load]);

  // Apply fresh positions returned by a trading action, then refresh the rest of the
  // report once the info cache (5 s) has expired.
  const refreshTimer = useRef(null);
  const patchPositions = useCallback((positions) => {
    if (!Array.isArray(positions)) return;
    setState((s) => (s.data ? { ...s, data: { ...s.data, positions } } : s));
    clearTimeout(refreshTimer.current);
    refreshTimer.current = setTimeout(load, 6_000);
  }, [load]);
  useEffect(() => () => clearTimeout(refreshTimer.current), []);

  return { ...state, daily, reload: load, loadMonth, patchPositions };
}

function LiveSkeleton() {
  const block = (cls) => <div className={`apple-glass rounded-3xl animate-pulse ${cls}`} style={{ background: tint('--apple-muted', 6) }} />;
  return (
    <div className="space-y-4" aria-busy="true" aria-label="Loading your Hyperliquid account">
      <div className="grid grid-cols-2 lg:grid-cols-6 gap-3">{[0, 1, 2, 3, 4, 5].map((i) => <React.Fragment key={i}>{block('h-28')}</React.Fragment>)}</div>
      <div className="grid lg:grid-cols-3 gap-4">{block('h-80 lg:col-span-2')}{block('h-80')}</div>
    </div>
  );
}

function StatusBanner({ isDemo, connected, live }) {
  if (!isDemo) {
    return (
      <div role="status" className="flex items-center gap-2.5 rounded-2xl px-3.5 py-2 text-[12px]" style={{ background: tint('--apple-green', 10) }}>
        <span className="relative flex w-2 h-2" aria-hidden="true">
          <span className="absolute inline-flex w-full h-full rounded-full opacity-60 animate-ping" style={{ background: 'var(--apple-green)' }} />
          <span className="relative inline-flex w-2 h-2 rounded-full" style={{ background: 'var(--apple-green)' }} />
        </span>
        <span className="text-apple-text font-semibold">Live</span>
        <span className="text-apple-muted">
          updated {new Date(live.updatedAt).toLocaleTimeString('en-US', { hour: '2-digit', minute: '2-digit', second: '2-digit', hourCycle: 'h23', timeZone: DISPLAY_TZ })} WIB
        </span>
        <button type="button" onClick={live.reload} disabled={live.loading} aria-label="Refresh now"
          className="ml-1 rounded-full px-2 py-0.5 text-apple-blue font-semibold hover:bg-black/[0.05] dark:hover:bg-white/[0.08] disabled:opacity-50 cursor-pointer focus:outline-none focus-visible:ring-2 focus-visible:ring-apple-blue">
          {live.loading ? 'Refreshing…' : 'Refresh'}
        </button>
      </div>
    );
  }
  return (
    <div role="status" className="rounded-2xl px-3.5 py-2 text-[12px] max-w-md" style={{ background: tint('--apple-orange', 12), color: 'var(--apple-orange)' }}>
      <b>Demo data.</b>{' '}
      <span className="text-apple-muted">
        {connected ? 'Could not load your account, showing illustrative figures.' : 'Connect a Hyperliquid wallet below. Figures here are illustrative.'}
      </span>
    </div>
  );
}

/**
 * Portfolio report (design option A + daily PnL calendar).
 *
 * Signed in with a wallet -> live Hyperliquid account (read-only info API,
 * refreshed every 30 s). Otherwise a clearly labelled demo dataset.
 */
export default function PortfolioDashboard() {
  const demo = useMemo(() => demoPortfolio(), []);
  const [session, setSession] = useState(null);
  const connected = Boolean(session?.address);
  // A phone linked with a code, or an email sign-in: the server refuses every change.
  const byEmail = connected && session.scope === 'email';
  const viewOnly = byEmail || session?.scope === 'linked';
  const { openAuthModal } = useAuth();
  const agentActive = !viewOnly && session?.agent?.status === 'active' && session.agent.on_chain !== false;
  const live = useLivePortfolio(session?.address || null, session?.network);

  const data = live.data || demo;
  const isDemo = data.source === 'demo';
  const months = useMemo(() => (isDemo ? undefined : recentMonths(new Date(), 12)), [isDemo]);
  const daily = isDemo ? data.daily : live.daily;

  const [demoAutomation, setDemoAutomation] = useState(demo.automation);
  const [liveAlgos, setLiveAlgos] = useState([]);
  // Free USDC (perps withdrawable, or spot USDC on unified accounts) sizes %-of-equity algos in the allocation chart.
  const freeEquity = isDemo || !data.account ? null
    : (data.account.perp_equity > 0 ? data.account.withdrawable : data.account.spot_usdc) ?? null;
  const automation = isDemo ? demoAutomation : allocationRows(liveAlgos, freeEquity);
  const onToggle = isDemo ? (id, enabled) => setDemoAutomation((rows) => rows.map((r) => (r.id === id ? { ...r, enabled } : r))) : undefined;

  const ranges = useMemo(() => (isDemo
    ? DEMO_RANGES.map(([value, label]) => ({ value, label, series: value ? data.period.series.slice(-value) : data.period.series }))
    : LIVE_RANGES.map(([value, label]) => ({ value, label, series: data.periods?.[value]?.series || [] }))), [isDemo, data]);

  const waiting = connected && !live.data && !live.error;

  // Position management (TP/SL, close, close all) for every position, manual or algo.
  const [actionTick, setActionTick] = useState(0);
  const manage = useMemo(() => {
    if (isDemo || !agentActive) return undefined;
    const after = (res) => { live.patchPositions(res.positions); setActionTick((t) => t + 1); return res; };
    return {
      setTpsl: (coin, body) => setPositionTpsl(coin, body).then(after),
      close: (coin, fraction) => closePosition(coin, fraction).then(after),
      closeAll: () => closeEveryPosition().then(after),
    };
  }, [isDemo, agentActive, live.patchPositions]);

  // Manual trading: one coin shared by the order book and the order ticket, one market feed.
  const [tradeCoin, setTradeCoin] = useState('BTC');
  const network = session?.network || 'mainnet';
  const market = useHlMarket(tradeCoin, network);
  const [pick, setPick] = useState(null);
  const onPickPrice = useCallback((px) => setPick({ px, at: Date.now() }), []);
  // Positions last shown: re-applied when a write's read-back came back empty (null),
  // which still schedules a full refresh instead of clearing the table.
  const shownPositions = useRef(null);
  shownPositions.current = live.data?.positions;
  const trade = useMemo(() => {
    if (isDemo) return undefined; // reads need only the wallet session; writes are gated by canWrite
    const after = (res) => {
      live.patchPositions(Array.isArray(res?.positions) ? res.positions : shownPositions.current);
      setActionTick((t) => t + 1);
      return res;
    };
    return {
      canWrite: agentActive, // same gate as `manage`
      getInfo: (coin) => getTradeInfo(coin),
      setLeverage: (coin, lev) => setLeverage(coin, lev).then((res) => { setActionTick((t) => t + 1); return res; }),
      place: (body) => placeOrder(body).then(after),
    };
  }, [isDemo, agentActive, live.patchPositions]);
  // A cancelled TP/SL changes the positions table: refresh the report shortly after.
  const onOrdersChanged = useCallback(() => {
    setActionTick((t) => t + 1);
    live.patchPositions(shownPositions.current);
  }, [live.patchPositions]);
  const tradeDisabledReason = !connected ? 'Connect a Hyperliquid wallet (below) to trade BTC and ETH from Quentra.'
    : byEmail ? 'You are signed in with email, which is view-only. Sign in with your wallet to trade.'
    : viewOnly ? 'This phone is view-only. Trade from the browser where your wallet is.'
    : isDemo ? 'Your Hyperliquid account could not be loaded, so trading is paused. Try Refresh.'
    : 'Approve the trading agent in the wallet card to place orders. You can preview an order meanwhile.';

  return (
    <div className="space-y-4">
      <header className="flex flex-wrap items-center justify-between gap-3">
        <div className="min-w-0">
          <h1 className="text-2xl sm:text-[28px] font-bold tracking-tight text-apple-text">Portfolio</h1>
          <div className="flex items-center gap-2 mt-1 flex-wrap text-[12px] text-apple-muted">
            {connected ? (
              <>
                <span className="inline-flex items-center gap-1.5">
                  <span className="w-2 h-2 rounded-full" style={{ background: 'var(--apple-green)' }} aria-hidden="true" />
                  Hyperliquid · <span className="font-mono">{shortAddress(session.address)}</span>
                </span>
                {viewOnly
                  ? <Pill tone={session.network === 'mainnet' ? 'green' : 'orange'}>{session.network === 'mainnet' ? 'Mainnet' : 'Testnet'}</Pill>
                  : <NetworkSwitch network={session.network} networks={session.networks} onSwitched={setSession} />}
                {viewOnly && <Pill tone="blue">View only</Pill>}
                {agentActive && <Pill tone="green">Agent wallet · trade-only</Pill>}
              </>
            ) : (
              <span className="inline-flex items-center gap-1.5">
                <span className="w-2 h-2 rounded-full" style={{ background: 'var(--apple-dim)' }} aria-hidden="true" />
                No wallet connected
              </span>
            )}
          </div>
        </div>
        {!waiting && <StatusBanner isDemo={isDemo} connected={connected} live={live} />}
      </header>

      {byEmail && (
        <div role="note" className="rounded-2xl px-3.5 py-2.5 flex flex-wrap items-center justify-between gap-x-4 gap-y-2 text-[12px] text-apple-muted leading-snug" style={{ background: tint('--apple-blue', 8) }}>
          <p className="min-w-0 flex-1 basis-[260px]"><b className="text-apple-text">Email sign-in is view-only.</b> Your positions, orders and automation update here. To trade or change settings, sign in with your wallet.</p>
          <button type="button" onClick={() => openAuthModal('/app/portfolio')}
            className="min-h-[36px] px-4 rounded-full text-[12px] font-semibold text-white bg-apple-blue hover:bg-blue-600 transition-colors cursor-pointer focus:outline-none focus-visible:ring-2 focus-visible:ring-apple-blue">Sign in with wallet</button>
        </div>
      )}
      {viewOnly && !byEmail && (
        <p role="note" className="rounded-2xl px-3.5 py-2.5 text-[12px] text-apple-muted leading-snug" style={{ background: tint('--apple-blue', 8) }}>
          <b className="text-apple-text">This phone is view-only.</b> Your positions, orders and automation update here. To trade or change settings, use the browser where your wallet is.
        </p>
      )}
      {/* Stays mounted while view-only: it owns the session state shown on this page. */}
      <div className={viewOnly ? 'hidden' : undefined}>
        <WalletConnectCard onSession={setSession} network={session?.network} />
      </div>

      {/* Everything below belongs to one network: switching remounts it so every card reloads. */}
      <React.Fragment key={connected ? network : 'signed-out'}>

      {live.error && connected && (
        <p role="alert" className="text-[12px] text-apple-red">{live.error}</p>
      )}

      {waiting ? <LiveSkeleton /> : (
        <>
          <PortfolioKpis data={data} />

          {!isDemo && data.account.spot_usdc > 0 && data.account.perp_equity === 0 && (
            <p className="text-[11px] text-apple-dim -mt-1">
              Your USDC sits in your spot balance (unified account); it is used as margin for perps automatically.
            </p>
          )}

          <section aria-label="Trade" className="grid grid-cols-1 lg:grid-cols-[minmax(0,1fr)_380px] gap-4 items-stretch">
            <Card title={`${tradeCoin}-PERP market`} note="Live Hyperliquid order book and trades · click a price to use it in a limit order" className="order-2 lg:order-1 h-full flex flex-col">
              <MarketPanel coin={tradeCoin} network={network} market={market} onPickPrice={onPickPrice} />
            </Card>
            <div className="order-1 lg:order-2 min-w-0">
              <OrderPanel coin={tradeCoin} onCoin={setTradeCoin} market={market} trade={trade}
                disabledReason={tradeDisabledReason} pick={pick} refreshKey={actionTick} className="h-full" />
            </div>
          </section>

          <div className="grid grid-cols-1 lg:grid-cols-3 gap-4 items-start">
            <div className="lg:col-span-2 grid grid-cols-1 lg:grid-cols-2 gap-4 min-w-0">
              <EquityCurveCard
                key={isDemo ? 'demo' : 'live'}
                ranges={ranges}
                defaultRange={isDemo ? 90 : 'month'}
                note={isDemo ? 'Account value vs. holding BTC with the same starting capital' : 'Trading equity (deposits & withdrawals excluded) vs. holding BTC'}
              />
              <DailyPnlCalendar key={isDemo ? 'demo' : 'live'} daily={daily} months={months} onNeedMonth={isDemo ? undefined : live.loadMonth} />
              <PositionsCard positions={data.positions} manage={manage} />
              <OpenOrdersCard available={!isDemo} refreshKey={actionTick} canCancel={agentActive} onChanged={onOrdersChanged} />
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-1 gap-4 min-w-0">
              {isDemo
                ? <AutomationCard automation={automation} onToggle={onToggle} />
                : (
                  <fieldset disabled={viewOnly} className="min-w-0 border-0 p-0 m-0">
                    <LiveAutomationCard network={session?.network} onAlgos={setLiveAlgos} refreshKey={actionTick} />
                  </fieldset>
                )}
              <AllocationCard automation={automation} exposure={data.exposure} />
              <ActivityCard activity={data.activity} note={isDemo ? undefined : 'Latest orders on this account'} />
              <MonthlyReturnsCard monthly={data.monthly} />
            </div>
          </div>
        </>
      )}
      </React.Fragment>

      <p className="text-[11px] text-apple-dim leading-relaxed">
        Orders are placed by an agent wallet you approve: it can open and close positions but cannot withdraw funds.
        Algo signals fire as IOC orders with a slippage cap, so fills can differ slightly from the signal price.
      </p>
    </div>
  );
}
