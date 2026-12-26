import React, { useState, useEffect, useRef } from 'react';
import { formatPrice, playRetroSound } from '../utils/formatters';
import { formatEventTime } from '../utils/notificationUtils';
import { radarNotification, needsText, distanceText } from '../utils/radar';
import { OrderRow } from './notifications/parts';
import { Bell, Settings, CheckCircle2, Crosshair, X, Activity, CheckCheck, ShieldCheck } from 'lucide-react';

const ASSET_LABEL = { BTCUSDT: 'BTC', ETHUSDT: 'ETH' };

const EXIT_REASON_LABEL = {
  Structure_Exit: 'Structure exit',
  Force_Close_MA: 'MA force close',
  Stop_Loss: 'Stop loss',
  Fast_Breakeven: 'Breakeven stop',
  Take_Profit: 'Take profit',
  Weekly_MA55_Regime_Flip: 'MA55 regime flip',
  Trailing_Stop: 'Trailing stop',
  Daily_SMA50_Exit: 'Daily SMA50 exit',
  Manual_Exit: 'Manual exit',
};

function signed(value, digits = 2) {
  const number = Number(value);
  if (!Number.isFinite(number)) return '';
  return `${number > 0 ? '+' : ''}${number.toFixed(digits)}%`;
}

function floatingPnl(algo, markPrice) {
  const entry = Number(algo.entry_price);
  const mark = Number(markPrice);
  if (!(entry > 0) || !(mark > 0)) return Number(algo.floating_pnl_pct) || 0;
  return algo.direction === 'SHORT' ? ((entry - mark) / entry) * 100 : ((mark - entry) / entry) * 100;
}

function EventRow({ event }) {
  const asset = ASSET_LABEL[event.asset] || event.asset;
  let dot = 'bg-apple-cyan';
  let title = event.type;
  let detail = '';

  if (event.type === 'ALGO_ACTIVATED') {
    dot = event.action === 'SELL' ? 'bg-apple-red' : 'bg-apple-green';
    title = `${event.strategy_name} ACTIVE · ${event.action}`;
    detail = `Entry @ ${formatPrice(event.price)}`;
  } else if (event.type === 'ALGO_DEACTIVATED') {
    dot = 'bg-apple-orange';
    title = `${event.strategy_name} INACTIVE · CLOSED`;
    const reason = EXIT_REASON_LABEL[event.reason] || event.reason || 'Exit';
    detail = `Exit @ ${formatPrice(event.price)} · ${reason}`;
  } else if (event.type === 'BREAKEVEN_LOCKED') {
    title = `${event.strategy_name} · BREAKEVEN LOCKED`;
    detail = event.new_stop_loss ? `Stop moved to ${formatPrice(event.new_stop_loss)}` : '';
  } else if (event.type === 'RADAR_EVENT') {
    const note = radarNotification(event);
    dot = event.event === 'EXIT_NEAR' ? 'bg-apple-red' : event.event === 'ARMED' ? 'bg-apple-blue' : 'bg-apple-dim';
    title = note.title;
    detail = note.detail.split(' · ').slice(1).join(' · ');
  } else if (event.type === 'PARTIAL_TAKE_PROFIT') {
    title = `${event.strategy_name} · PARTIAL TAKE PROFIT`;
    detail = `${event.partial_pct ?? ''}% @ ${formatPrice(event.price)}`;
  }

  const pnl = event.type === 'ALGO_DEACTIVATED' ? signed(event.pnl_pct) : '';
  return (
    <div className="p-2 rounded-lg bg-black/[0.02] dark:bg-white/[0.03] border border-black/[0.04] dark:border-white/[0.06]">
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-1.5 min-w-0">
          <span className={`w-1.5 h-1.5 rounded-full shrink-0 ${dot}`} />
          <span className="font-semibold text-apple-text truncate text-[11px]">{title}</span>
        </div>
        {pnl && (
          <span className={`font-mono text-[10px] font-semibold tabular-nums ${Number(event.pnl_pct) > 0 ? 'text-apple-green' : 'text-apple-red'}`}>
            {pnl}
          </span>
        )}
      </div>
      <div className="flex items-center justify-between gap-2 mt-0.5 text-[10px] text-apple-muted">
        <span className="truncate">{asset} · {event.timeframe || ''} · {detail}</span>
        <span className="font-mono tabular-nums whitespace-nowrap text-apple-dim">{formatEventTime(event.event_time)}</span>
      </div>
    </div>
  );
}

function ActiveAlgoCard({ algo, markPrice, onFocus }) {
  const isBuy = algo.action === 'BUY';
  const pnl = floatingPnl(algo, markPrice);
  const asset = ASSET_LABEL[algo.asset] || algo.asset;
  return (
    <div className={`rounded-xl border p-3 ${isBuy ? 'bg-apple-green/[0.04] border-apple-green/30 dark:bg-apple-green/[0.06]' : 'bg-apple-red/[0.04] border-apple-red/30 dark:bg-apple-red/[0.06]'}`}>
      <div className="flex items-center justify-between mb-1.5">
        <div className="flex items-center gap-1.5 min-w-0">
          <span className={`px-2 py-0.5 rounded-full text-[10px] font-bold border ${isBuy ? 'bg-apple-green/15 text-apple-green border-apple-green/30' : 'bg-apple-red/15 text-apple-red border-apple-red/30'}`}>
            {isBuy ? '▲ BUY' : '▼ SELL'}
          </span>
          <span className="font-semibold text-apple-text text-xs truncate">{algo.strategy_name}</span>
          <span className="text-[10px] text-apple-muted px-1.5 py-0.5 rounded bg-black/[0.04] dark:bg-white/[0.06]">
            {asset} · {algo.timeframe}
          </span>
          {Number(algo.position_size) < 1 ? (
            <span className="text-[10px] text-apple-blue px-1.5 py-0.5 rounded bg-apple-blue/10" title="Volatility-targeted position size">
              Size {Number(algo.position_size).toFixed(2)}×
            </span>
          ) : null}
        </div>
        <span className={`font-mono text-xs font-bold tabular-nums ${pnl >= 0 ? 'text-apple-green' : 'text-apple-red'}`}>
          {signed(pnl)}
        </span>
      </div>

      <div className="grid grid-cols-2 gap-x-2 gap-y-1 bg-black/[0.03] dark:bg-white/[0.04] rounded-lg p-2 text-[11px] mb-2">
        <div>
          <span className="text-apple-dim text-[10px] block">Entry</span>
          <span className="font-mono text-apple-text tabular-nums">{formatPrice(algo.entry_price)}</span>
        </div>
        <div>
          <span className="text-apple-dim text-[10px] block">Mark ({asset})</span>
          <span className="font-mono text-apple-text tabular-nums">{formatPrice(markPrice)}</span>
        </div>
        {algo.stop_loss ? (
          <div>
            <span className="text-apple-dim text-[10px] block">{algo.be_active ? 'Stop (breakeven)' : 'Stop loss'}</span>
            <span className="font-mono text-apple-red tabular-nums">{formatPrice(algo.stop_loss)}</span>
          </div>
        ) : null}
        {algo.take_profit ? (
          <div>
            <span className="text-apple-dim text-[10px] block">Take profit</span>
            <span className="font-mono text-apple-green tabular-nums">{formatPrice(algo.take_profit)}</span>
          </div>
        ) : null}
        {!algo.stop_loss && !algo.take_profit ? (
          <div className="col-span-2 text-[10px] text-apple-muted">Exit on regime flip (no fixed stop / target)</div>
        ) : null}
      </div>

      <div className="flex items-center justify-between gap-2">
        <span className="text-[10px] text-apple-muted">
          Active since {formatEventTime(algo.activated_at)}
        </span>
        <button
          onClick={onFocus}
          className="py-1 px-2.5 bg-apple-blue hover:bg-blue-600 active:scale-[0.98] text-white text-[11px] font-semibold rounded-lg flex items-center gap-1 transition-all cursor-pointer shadow-sm"
        >
          <Crosshair className="w-3 h-3" />
          <span>Chart</span>
        </button>
      </div>
    </div>
  );
}

export default function NotificationBell({
  activeAlgos = [],
  standbyAlgos = [],
  events = [],
  unreadCount = 0,
  feedState = 'loading',
  lastUpdated = null,
  tickersMap = {},
  nearEntries = [],
  onFocusAlgo,
  onOpen,
  onClear,
  orders = [],
  unreadOrders = 0,
  onOpenOrder,
  onOpenSettings,
}) {
  const [isOpen, setIsOpen] = useState(false);
  const [tab, setTab] = useState('signals');
  const [network, setNetwork] = useState('all');
  const [newOrders, setNewOrders] = useState(0); // unread count at the moment the bell was opened
  const shownOrders = network === 'all' ? orders : orders.filter((o) => o.network === network);
  const menuRef = useRef(null);

  useEffect(() => {
    function handleClickOutside(event) {
      if (menuRef.current && !menuRef.current.contains(event.target)) setIsOpen(false);
    }
    function handleKeyDown(event) {
      if (event.key === 'Escape') setIsOpen(false);
    }
    if (isOpen) {
      document.addEventListener('mousedown', handleClickOutside);
      window.addEventListener('keydown', handleKeyDown);
    }
    return () => {
      document.removeEventListener('mousedown', handleClickOutside);
      window.removeEventListener('keydown', handleKeyDown);
    };
  }, [isOpen]);

  const activeCount = activeAlgos.length;
  const markFor = (asset) => tickersMap?.[asset]?.price || null;
  const btcPrice = markFor('BTCUSDT');
  const ethPrice = markFor('ETHUSDT');
  const updatedLabel = lastUpdated ? formatEventTime(new Date(lastUpdated).toISOString()) : '';

  return (
    <div className="relative" ref={menuRef}>
      <button
        onClick={() => {
          playRetroSound('blip');
          const next = !isOpen;
          setIsOpen(next);
          if (next) {
            setNewOrders(unreadOrders);
            if (unreadOrders > 0) setTab('orders');
            if (onOpen) onOpen();
          }
        }}
        className={`w-8 h-8 rounded-full border flex items-center justify-center transition-all cursor-pointer min-w-[34px] min-h-[34px] relative active:scale-[0.96] ${
          isOpen
            ? 'bg-black/[0.08] dark:bg-white/[0.15] border-apple-blue text-apple-blue shadow-sm'
            : activeCount > 0
            ? 'bg-apple-blue/10 border-apple-blue/40 text-apple-blue dark:text-apple-cyan hover:bg-apple-blue/20'
            : 'bg-black/[0.04] dark:bg-white/[0.05] hover:bg-black/[0.08] dark:hover:bg-white/[0.1] border-black/10 dark:border-white/10 text-apple-muted hover:text-apple-text'
        }`}
        title={`${activeCount} active algo(s)${unreadCount ? ` · ${unreadCount} new event(s)` : ''}`}
        aria-label={unreadCount ? `Notifications, ${unreadCount} new` : 'Notifications'}
        aria-expanded={isOpen}
      >
        <Bell className={`w-4 h-4 ${unreadCount > 0 ? 'animate-bounce' : ''}`} />
        {unreadCount > 0 && (
          <span className="absolute -top-1 -right-1 min-w-4 h-4 px-1 rounded-full bg-apple-red text-white text-[9px] font-bold flex items-center justify-center shadow-md font-mono pointer-events-none">
            {unreadCount > 9 ? '9+' : unreadCount}
          </span>
        )}
        {unreadCount === 0 && activeCount > 0 && (
          <span className="absolute -top-0.5 -right-0.5 w-2.5 h-2.5 rounded-full bg-apple-green border-2 border-white dark:border-[#0E1017] pointer-events-none" />
        )}
      </button>

      {isOpen && (
        <div className="notification-flyout absolute right-0 top-11 w-[min(22rem,calc(100vw-1rem))] sm:w-[26rem] max-w-[calc(100vw-1rem)] rounded-2xl bg-white dark:bg-[#0E1017] border border-black/10 dark:border-white/15 shadow-2xl p-4 z-50 text-xs text-apple-text animate-in fade-in zoom-in-95 duration-150">
          <div className="flex items-center justify-between border-b border-black/[0.08] dark:border-white/[0.08] pb-3 mb-3">
            <div className="flex items-center gap-2">
              <div className="w-6 h-6 rounded-lg bg-apple-blue/15 text-apple-blue dark:text-apple-cyan flex items-center justify-center">
                <Bell className="w-3.5 h-3.5" />
              </div>
              <div>
                <div className="font-semibold text-xs tracking-tight flex items-center gap-1.5">
                  <span>Notifications</span>
                  <span className={`w-2 h-2 rounded-full ${feedState === 'ok' ? 'bg-apple-green animate-pulse' : 'bg-apple-orange'}`} />
                </div>
                <div className="text-[10px] text-apple-muted">
                  {feedState === 'locked'
                    ? 'Pro access required for live algo activity'
                    : `${activeCount} active · ${standbyAlgos.length} standby${updatedLabel ? ` · synced ${updatedLabel.split(', ')[1]}` : ''}`}
                </div>
              </div>
            </div>
            <div className="flex items-center gap-1">
              {onOpenSettings && (
                <button
                  type="button"
                  onClick={() => { playRetroSound('blip'); setIsOpen(false); onOpenSettings(); }}
                  className="p-1.5 text-apple-muted hover:text-apple-text rounded-lg hover:bg-black/[0.04] dark:hover:bg-white/[0.06] transition-colors cursor-pointer"
                  title="Notification settings"
                  aria-label="Notification settings"
                >
                  <Settings className="w-4 h-4" />
                </button>
              )}
              {tab === 'signals' && events.length > 0 && onClear && (
                <button
                  onClick={() => {
                    playRetroSound('blip');
                    onClear();
                  }}
                  className="p-1 text-apple-muted hover:text-apple-text rounded-lg hover:bg-black/[0.04] dark:hover:bg-white/[0.06] transition-colors"
                  title="Clear event history"
                >
                  <CheckCheck className="w-3.5 h-3.5" />
                </button>
              )}
              <button
                onClick={() => setIsOpen(false)}
                className="p-1 text-apple-muted hover:text-apple-text rounded-lg hover:bg-black/[0.04] dark:hover:bg-white/[0.06] transition-colors"
                aria-label="Close"
              >
                <X className="w-3.5 h-3.5" />
              </button>
            </div>
          </div>

          <div role="tablist" aria-label="Notification type" className="grid grid-cols-2 gap-1 p-1 mb-3 rounded-xl bg-black/[0.04] dark:bg-white/[0.06]">
            {[['signals', 'Algo signals', 0], ['orders', 'My orders', newOrders]].map(([id, label, fresh]) => (
              <button key={id} type="button" role="tab" id={`bell-tab-${id}`} aria-selected={tab === id} aria-controls="bell-panel"
                onClick={() => { playRetroSound('blip'); setTab(id); }}
                className={`min-h-[32px] rounded-lg text-[12px] font-semibold transition-colors cursor-pointer inline-flex items-center justify-center gap-1.5 focus:outline-none focus-visible:ring-2 focus-visible:ring-apple-blue ${tab === id ? 'bg-white dark:bg-white/[0.14] text-apple-text shadow-sm' : 'text-apple-muted hover:text-apple-text'}`}>
                {label}
                {fresh > 0 && <span className="min-w-4 h-4 px-1 rounded-full bg-apple-red text-white text-[9px] font-bold grid place-items-center">{fresh > 9 ? '9+' : fresh}</span>}
              </button>
            ))}
          </div>

          {tab === 'orders' && (
            <div id="bell-panel" role="tabpanel" aria-labelledby="bell-tab-orders" className="max-h-[60vh] overflow-y-auto pr-0.5">
              {orders.length > 0 && (
                <div className="flex gap-1.5 mb-2.5" role="group" aria-label="Filter by network">
                  {[['all', 'All'], ['mainnet', 'Live'], ['testnet', 'Testnet']].map(([id, label]) => (
                    <button key={id} type="button" aria-pressed={network === id} onClick={() => setNetwork(id)}
                      className={`min-h-[28px] px-3 rounded-full text-[11px] font-semibold transition-colors cursor-pointer focus:outline-none focus-visible:ring-2 focus-visible:ring-apple-blue ${network === id ? 'bg-apple-text text-apple-canvas' : 'text-apple-muted bg-black/[0.04] dark:bg-white/[0.06] hover:text-apple-text'}`}>
                      {label}
                    </button>
                  ))}
                </div>
              )}
              {shownOrders.length > 0 ? (
                <div className="space-y-1.5">
                  {shownOrders.map((item) => (
                    <OrderRow key={item.id} item={item} onOpen={(o) => { playRetroSound('select'); setIsOpen(false); onOpenOrder?.(o); }} />
                  ))}
                </div>
              ) : (
                <div className="py-8 px-4 text-center">
                  <p className="text-[13px] font-semibold text-apple-text">{orders.length ? 'Nothing on this network yet' : 'No automated orders yet'}</p>
                  <p className="mt-1 text-[11px] text-apple-muted leading-relaxed">
                    When automation opens, closes or skips a trade for you, on testnet or live, it appears here.
                  </p>
                </div>
              )}
            </div>
          )}

          {tab === 'signals' && (
          <div id="bell-panel" role="tabpanel" aria-labelledby="bell-tab-signals" className="max-h-[60vh] overflow-y-auto flex flex-col space-y-3 pr-0.5">
            {/* 0. Setups about to trigger (Signal Radar, armed only) */}
            {nearEntries.length > 0 && (
              <section>
                <div className="text-[10px] font-semibold text-apple-dim uppercase tracking-wider mb-2 flex items-center justify-between">
                  <span>Near entry ({nearEntries.length})</span>
                  <span className="text-apple-blue font-mono">RADAR</span>
                </div>
                <div className="space-y-1.5">
                  {nearEntries.map((g) => (
                    <button
                      key={g.key}
                      type="button"
                      onClick={() => {
                        playRetroSound('select');
                        if (onFocusAlgo) onFocusAlgo(g.algos[0].id, g.asset);
                        setIsOpen(false);
                      }}
                      className="w-full text-left p-2 rounded-lg border border-apple-blue/25 bg-apple-blue/[0.04] hover:bg-apple-blue/[0.08] transition-colors"
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="text-[11px] font-semibold text-apple-text truncate">
                          {g.direction === 'SHORT' ? '▼' : '▲'} {g.algos.map((a) => a.name).join(' · ')}
                        </span>
                        <span className="text-[10px] text-apple-muted">{ASSET_LABEL[g.asset]}</span>
                      </div>
                      <div className="text-[10px] text-apple-muted mt-0.5">
                        {needsText(g)} · {distanceText(g.distance_pct, g.distance_atr)}
                      </div>
                    </button>
                  ))}
                </div>
              </section>
            )}

            {/* 1. Algos currently in a position, both assets */}
            <section>
              <div className="text-[10px] font-semibold text-apple-dim uppercase tracking-wider mb-2 flex items-center justify-between">
                <span>Active Algos ({activeCount})</span>
                {activeCount > 0 && <span className="text-apple-green font-mono">● LIVE</span>}
              </div>
              {activeCount > 0 ? (
                <div className="space-y-2">
                  {activeAlgos.map((algo) => (
                    <ActiveAlgoCard
                      key={`${algo.asset}-${algo.strategy_id}`}
                      algo={algo}
                      markPrice={markFor(algo.asset) || algo.current_price}
                      onFocus={() => {
                        playRetroSound('select');
                        if (onFocusAlgo) onFocusAlgo(algo.strategy_id, algo.asset);
                        setIsOpen(false);
                      }}
                    />
                  ))}
                </div>
              ) : (
                <div className="rounded-xl border border-black/[0.06] dark:border-white/[0.08] bg-black/[0.02] dark:bg-white/[0.02] p-3 flex items-center gap-2">
                  <CheckCircle2 className="w-4 h-4 text-apple-green shrink-0" />
                  <span className="text-[11px] text-apple-muted">
                    No algo is in a position. All {standbyAlgos.length} algos are scanning for their next entry.
                  </span>
                </div>
              )}
            </section>

            {/* 2. Activation / deactivation history */}
            <section className="pt-2 border-t border-black/[0.06] dark:border-white/[0.06]">
              <div className="text-[10px] font-semibold text-apple-dim uppercase tracking-wider mb-2 flex items-center justify-between">
                <span>Recent Activity</span>
                <span className="font-mono text-apple-muted">{events.length} events</span>
              </div>
              {events.length > 0 ? (
                <div className="space-y-1.5 max-h-64 overflow-y-auto">
                  {events.map((event) => <EventRow key={event.event_key} event={event} />)}
                </div>
              ) : (
                <div className="text-[11px] text-apple-muted px-1">No algo activity yet.</div>
              )}
            </section>

            {/* 3. Standby algos */}
            {standbyAlgos.length > 0 && (
              <section className="pt-2 border-t border-black/[0.06] dark:border-white/[0.06]">
                <div className="text-[10px] font-semibold text-apple-dim uppercase tracking-wider mb-2 flex items-center gap-1">
                  <ShieldCheck className="w-3 h-3" />
                  <span>Standby (flat, waiting for entry)</span>
                </div>
                <div className="flex flex-wrap gap-1">
                  {standbyAlgos.map((algo) => (
                    <span
                      key={`${algo.asset}-${algo.strategy_id}`}
                      className="text-[10px] px-1.5 py-0.5 rounded bg-black/[0.04] dark:bg-white/[0.06] text-apple-muted"
                    >
                      {algo.strategy_name} · {ASSET_LABEL[algo.asset] || algo.asset}
                    </span>
                  ))}
                </div>
              </section>
            )}
          </div>
          )}

          <div className="mt-3 pt-2.5 border-t border-black/[0.08] dark:border-white/[0.08] flex items-center justify-between text-[10px] text-apple-dim">
            <span className="flex items-center gap-2">
              <Activity className="w-3 h-3 text-apple-cyan" />
              <span>BTC: {btcPrice ? formatPrice(btcPrice) : '—'}</span>
              <span>ETH: {ethPrice ? formatPrice(ethPrice) : '—'}</span>
            </span>
            <span className="font-mono">Times in WIB (UTC+7)</span>
          </div>
        </div>
      )}
    </div>
  );
}
