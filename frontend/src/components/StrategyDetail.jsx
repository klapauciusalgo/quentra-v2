import React, { useState, useEffect, useMemo, useRef } from 'react';
import { formatPrice, formatPercent, formatDateTime, playRetroSound } from '../utils/formatters';
import { formatTradeTimeWib } from '../utils/chartTime';
import strategiesData from '../data/strategiesData.json';
import strategiesDataEth from '../data/strategiesData_eth.json';
import { stripLiveState } from '../utils/catalogUtils';
import { useAuth } from '../context/AuthContext';
import { stripProContent } from '../utils/proAccess';
import { 
  X, 
  TrendingUp, 
  Shield, 
  Zap, 
  Target, 
  Calendar, 
  CheckCircle2, 
  AlertTriangle, 
  Search, 
  FileText, 
  Sliders, 
  ChevronRight,
  ArrowUpDown,
  LineChart
} from 'lucide-react';
import { ExperimentalChip, ExperimentalNotice } from './ExperimentalBadge';
import AlgoVsBtcVisualizer from './AlgoVsBtcVisualizer';
import { LockedParameters, LockedThesis, ProTag } from './LockedRules';
import { buildYoyComparison, toggleCompare, MAX_COMPARE_ALGOS } from '../utils/yoyCompare';
import MonthlyPerformance from './MonthlyPerformance';
import { LiveChip, OpenBreakdown, OpenPositionBanner } from './OpenPositionBits';
import { openTrades as openTradesOf } from '../utils/monthlyPerformance';
import TradeDrawdownPanel from './TradeDrawdownPanel';
import { summarizeExcursions, excursionFor } from '../utils/tradeExcursion';

export default function StrategyDetail({ 
  strategyId, 
  isOpen, 
  onClose, 
  onSelectStrategy,
  selectedAsset = 'BTCUSDT',
  catalogStrategies = [],
}) {
  const { session } = useAuth();
  const [strategy, setStrategy] = useState(null);
  const [loading, setLoading] = useState(true);
  const [tradeFilter, setTradeFilter] = useState('ALL'); // ALL, WINS, LOSSES
  const [yearFilter, setYearFilter] = useState('ALL'); // ALL, 2026, 2025, etc.
  const [sortOrder, setSortOrder] = useState('DESC'); // DESC (Newest First), ASC (Oldest First)
  const [tradeSearch, setTradeSearch] = useState('');
  const [activeTab, setActiveTab] = useState('overview'); // overview, yearly, trades
  const [compareIds, setCompareIds] = useState([]);
  const [marketYearly, setMarketYearly] = useState([]);
  const [marketPeriodDd, setMarketPeriodDd] = useState(null);
  const [excursions, setExcursions] = useState(null);
  const [excursionState, setExcursionState] = useState('idle'); // idle, loading, ready, locked, error
  const [includeOpen, setIncludeOpen] = useState(true); // mark open positions into YoY / monthly
  const [markRefreshing, setMarkRefreshing] = useState(false);
  const canRenderRestricted = Boolean(
    strategy?.entitlements?.strategy_logic === true
      && strategy?.entitlements?.execution_parameters === true
  );
  // Strategy thesis + execution parameters: Pro plan only (older payloads
  // without the flag fall back to the signed-in check).
  const canViewRules = strategy?.entitlements?.strategy_rules ?? canRenderRestricted;

  // Keyboard accessibility: ESC key closes modal
  useEffect(() => {
    if (!isOpen) return;
    const handleKeyDown = (e) => {
      if (e.key === 'Escape') {
        playRetroSound('blip');
        onClose();
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [isOpen, onClose]);

  useEffect(() => {
    if (!strategyId || !isOpen) return undefined;
    let cancelled = false;
    setLoading(true);
    setStrategy(null);

    // Immediate fallback is always public-safe. Restricted content must come
    // from the entitlement-aware backend response below.
    const catalog = stripLiveState(selectedAsset === 'ETHUSDT' ? strategiesDataEth : strategiesData);
    const localStrat = catalog.find((s) => s.id === strategyId);
    if (localStrat) setStrategy(stripProContent(localStrat));

    const headers = session?.access_token
      ? { Authorization: `Bearer ${session.access_token}` }
      : undefined;
    fetch(`/api/strategies/${strategyId}?symbol=${selectedAsset}`, { headers })
      .then((res) => {
        if (!res.ok) throw new Error(`Strategy request failed: ${res.status}`);
        const contentType = res.headers.get('content-type') || '';
        if (!contentType.includes('application/json')) throw new Error('Strategy response was not JSON');
        return res.json();
      })
      .then((data) => {
        if (cancelled || !data || !data.id) return;
        setStrategy(data.entitlements ? data : stripProContent(data));
      })
      .catch(() => {
        // Keep the public-safe fallback on transient API failures.
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [strategyId, isOpen, selectedAsset, session?.access_token]);

  // Mark-to-market drawdown per trade, fetched once per algo/asset when the
  // Trade Logs tab opens. The ref (not state) guards the request so a state
  // change can't re-run this effect and cancel its own response.
  const excursionKeyRef = useRef(null);
  useEffect(() => {
    if (!isOpen || !strategyId || activeTab !== 'trades') return undefined;
    const key = `${strategyId}|${selectedAsset}`;
    if (excursionKeyRef.current === key) return undefined;
    excursionKeyRef.current = key;
    setExcursions(null);
    setExcursionState('loading');
    const headers = session?.access_token ? { Authorization: `Bearer ${session.access_token}` } : undefined;
    fetch(`/api/strategies/${strategyId}/excursions?symbol=${selectedAsset}`, { headers })
      .then((res) => (res.ok ? res.json() : Promise.reject(new Error(String(res.status)))))
      .then((data) => {
        if (excursionKeyRef.current !== key) return; // user moved to another algo/asset
        if (data?.locked) { setExcursionState('locked'); return; }
        setExcursions(data?.trades || {});
        setExcursionState('ready');
      })
      .catch(() => {
        if (excursionKeyRef.current !== key) return;
        excursionKeyRef.current = null; // allow a retry on the next tab visit
        setExcursionState('error');
      });
    return undefined;
  }, [isOpen, strategyId, selectedAsset, activeTab, session?.access_token]);

  useEffect(() => {
    if (excursionKeyRef.current === `${strategyId}|${selectedAsset}` && isOpen) return;
    excursionKeyRef.current = null;
    setExcursions(null);
    setExcursionState('idle');
  }, [isOpen, strategyId, selectedAsset]);

  // Re-mark open positions at the live price every 60 s while the YoY tab is
  // visible. Silent: keeps the current view, only swaps in fresh trade data.
  const hasOpenTrade = (strategy?.trades || []).some((t) => String(t?.status || '').toUpperCase() === 'OPEN');
  useEffect(() => {
    if (!isOpen || !strategyId || activeTab !== 'yearly' || !hasOpenTrade) return undefined;
    let cancelled = false;
    const headers = session?.access_token ? { Authorization: `Bearer ${session.access_token}` } : undefined;
    const refresh = () => {
      if (typeof document !== 'undefined' && document.hidden) return;
      setMarkRefreshing(true);
      fetch(`/api/strategies/${strategyId}?symbol=${selectedAsset}`, { headers })
        .then((res) => (res.ok ? res.json() : null))
        .then((data) => {
          if (!cancelled && data?.id === strategyId && data.entitlements) setStrategy(data);
        })
        .catch(() => {})
        .finally(() => {
          if (!cancelled) setMarkRefreshing(false);
        });
    };
    const id = setInterval(refresh, 60000);
    return () => {
      cancelled = true;
      clearInterval(id);
    };
  }, [isOpen, strategyId, selectedAsset, activeTab, hasOpenTrade, session?.access_token]);

  // Buy-and-hold yearly returns of the asset (public data).
  useEffect(() => {
    if (!isOpen) return undefined;
    let cancelled = false;
    fetch(`/api/market/yearly?symbol=${selectedAsset}`)
      .then((res) => (res.ok ? res.json() : null))
      .then((data) => {
        if (cancelled) return;
        setMarketYearly(Array.isArray(data?.yearly) ? data.yearly : []);
        setMarketPeriodDd(typeof data?.period_max_drawdown_pct === 'number' ? data.period_max_drawdown_pct : null);
      })
      .catch(() => {
        if (!cancelled) setMarketYearly([]);
      });
    return () => {
      cancelled = true;
    };
  }, [isOpen, selectedAsset]);

  // Comparison selection belongs to one algo on one asset.
  useEffect(() => {
    setCompareIds([]);
  }, [strategyId, selectedAsset]);

  const isLong = strategy?.type === 'LONG';
  const m = strategy?.metrics || {};
  const params = strategy?.parameters || {};
  const trades = strategy?.trades || [];
  const yearly = strategy?.yearly_stats || [];
  const assetLabel = selectedAsset === 'ETHUSDT' ? 'ETH' : 'BTC';
  const compareOptions = (catalogStrategies || []).filter((s) => s?.id && s.id !== strategyId);
  const compareAlgos = compareIds
    .map((id) => compareOptions.find((s) => s.id === id))
    .filter(Boolean);
  const openPositions = useMemo(() => openTradesOf(trades), [trades]);
  const hasOpen = openPositions.length > 0;
  const markOpen = includeOpen && hasOpen;
  const yoy = useMemo(
    () => buildYoyComparison(yearly, marketYearly, compareAlgos, trades, markOpen),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [yearly, marketYearly, compareIds.join('|'), catalogStrategies, trades, markOpen],
  );

  const totalReturn = m.total_return_pct ?? strategy?.total_return_pct ?? 0;
  const winRate = m.win_rate_pct ?? strategy?.win_rate_pct ?? 0;
  const profitFactor = m.profit_factor ?? strategy?.profit_factor ?? 1.0;
  const maxDrawdown = m.max_drawdown_pct ?? strategy?.max_drawdown_pct ?? 0;
  const totalTrades = m.total_trades ?? strategy?.trades_count ?? trades.length;
  const winTrades = m.win_trades ?? Math.round((winRate / 100) * totalTrades);
  const lossTrades = m.loss_trades ?? (totalTrades - winTrades);

  // Available unique years in trades
  const availableYears = useMemo(() => {
    const setY = new Set();
    trades.forEach((t) => {
      const y = String(t.entry_time || '').substring(0, 4);
      if (y && !isNaN(Number(y))) setY.add(y);
    });
    return Array.from(setY).sort((a, b) => Number(b) - Number(a));
  }, [trades]);

  // Filtered & sorted trades
  const filteredTrades = useMemo(() => {
    let result = trades.filter((t) => {
      if (tradeFilter === 'WINS' && (t.net_return_pct || 0) <= 0) return false;
      if (tradeFilter === 'LOSSES' && (t.net_return_pct || 0) > 0) return false;
      if (yearFilter !== 'ALL') {
        const y = String(t.entry_time || '').substring(0, 4);
        if (y !== yearFilter) return false;
      }
      if (tradeSearch.trim()) {
        const q = tradeSearch.toLowerCase();
        const reason = (t.exit_reason || '').toLowerCase();
        const entryTime = (t.entry_time || '').toLowerCase();
        const tradeNo = String(t.trade_no || '');
        if (!reason.includes(q) && !entryTime.includes(q) && !tradeNo.includes(q)) return false;
      }
      return true;
    });

    // Default to Newest First (DESC) so latest 2026 trades are prominently at the top
    return result.sort((a, b) => {
      const diff = (a.trade_no || 0) - (b.trade_no || 0);
      return sortOrder === 'DESC' ? -diff : diff;
    });
  }, [trades, tradeFilter, yearFilter, tradeSearch, sortOrder]);

  const excursionSummary = useMemo(
    () => (excursions ? summarizeExcursions(filteredTrades, excursions) : null),
    [filteredTrades, excursions],
  );
  const tradesFiltered = tradeFilter !== 'ALL' || yearFilter !== 'ALL' || Boolean(tradeSearch.trim());

  const renderExecutionPrice = (value) => {
    if (canRenderRestricted) return value !== undefined && value !== null ? formatPrice(value) : '-';
    return (
      <span
        className="inline-flex min-w-[4.5rem] justify-center rounded-md bg-black/[0.05] px-2 py-0.5 text-apple-muted blur-[4px] select-none"
        aria-label="Protected execution price"
        title="Exact execution price is reserved for Pro users"
      >
        ••••••
      </span>
    );
  };

  if (!isOpen) return null;

  return (
    <div 
      className="fixed inset-0 z-50 bg-black/40 dark:bg-black/80 backdrop-blur-2xl flex items-center justify-center p-3 md:p-6 overflow-y-auto"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="relative w-full max-w-5xl rounded-3xl border border-black/10 dark:border-white/[0.12] bg-white dark:bg-[#0C0D12] shadow-2xl flex flex-col max-h-[90vh] overflow-hidden animate-in zoom-in-95 duration-200">
        
        {/* Modal Header */}
        <div className="shrink-0 flex items-center justify-between border-b border-black/[0.08] dark:border-white/[0.08] p-5 bg-black/[0.02] dark:bg-[#101117]/80">
          <div className="flex items-center gap-3">
            <div className={`w-10 h-10 rounded-xl border flex items-center justify-center ${
              isLong 
                ? 'border-apple-green/30 text-apple-green bg-apple-green/10' 
                : 'border-apple-red/30 text-apple-red bg-apple-red/10'
            }`}>
              <TrendingUp className="w-5 h-5" />
            </div>
            <div>
              <div className="flex flex-wrap items-center gap-x-2 gap-y-1.5">
                <h2 className="text-base md:text-lg font-semibold text-apple-text tracking-tight">
                  {strategy?.name || 'Strategy Detail'}
                </h2>
                <span className={`text-xs font-semibold px-2.5 py-0.5 rounded-full border ${
                  strategy?.id === 'pure-macro-weekly-ma55'
                    ? 'text-apple-cyan border-apple-cyan/30 bg-apple-cyan/10'
                    : isLong
                    ? 'text-apple-green border-apple-green/30 bg-apple-green/10'
                    : 'text-apple-red border-apple-red/30 bg-apple-red/10'
                }`}>
                  {strategy?.id === 'pure-macro-weekly-ma55' ? 'Macro Dual (Long / Short)' : strategy?.type}
                </span>
                <span className="text-xs font-medium px-2 py-0.5 rounded-lg bg-black/[0.04] dark:bg-white/[0.05] border border-black/[0.08] dark:border-white/[0.08] text-apple-muted uppercase">
                  {strategy?.timeframe}
                </span>
                {strategy?.experimental && <ExperimentalChip size="md" />}
              </div>
              <p className="text-xs text-apple-blue font-medium mt-0.5">
                {strategy?.subtitle || strategy?.category || strategy?.archetype}
              </p>
              {strategy?.philosophy && (
                <p className="text-[11px] text-apple-muted italic mt-0.5">
                  {strategy.philosophy}
                </p>
              )}
            </div>
          </div>

          <div className="flex items-center gap-2">
            <button
              onClick={() => {
                playRetroSound('select');
                if (onSelectStrategy && strategy) onSelectStrategy(strategy.id);
                onClose();
              }}
              className="hidden sm:flex items-center gap-1.5 px-3.5 py-1.5 bg-apple-blue hover:bg-blue-600 active:scale-[0.98] text-white text-xs font-semibold rounded-xl transition-all shadow-sm cursor-pointer"
            >
              Plot to Chart
            </button>
            <button
              onClick={() => {
                playRetroSound('blip');
                onClose();
              }}
              className="w-8 h-8 rounded-full bg-black/[0.04] dark:bg-white/[0.05] hover:bg-black/[0.08] dark:hover:bg-white/[0.12] active:scale-[0.96] border border-black/10 dark:border-white/10 flex items-center justify-center text-apple-muted hover:text-apple-text transition-all cursor-pointer"
              aria-label="Close modal"
            >
              <X className="w-4 h-4" />
            </button>
          </div>
        </div>

        {/* Tab Navigation */}
        <div className="shrink-0 flex items-center border-b border-black/[0.08] dark:border-white/[0.08] bg-black/[0.01] dark:bg-[#0E0F14] px-5 pt-3 gap-2 overflow-x-auto no-scrollbar">
          {[
            { id: 'overview', label: 'Overview & Logic' },
            { id: 'yearly', label: 'Year-by-Year (YoY)' },
            { id: 'trades', label: `Trade Logs (${trades.length})` },
            { id: 'vs-btc', label: `Algo vs ${selectedAsset === 'ETHUSDT' ? 'Ethereum' : 'Bitcoin'} Price` },
          ].map((tab) => {
            const isActive = activeTab === tab.id;
            return (
              <button
                key={tab.id}
                onClick={() => {
                  playRetroSound('blip');
                  setActiveTab(tab.id);
                }}
                className={`pb-3 px-3.5 border-b-2 text-xs font-semibold shrink-0 transition-colors duration-150 flex items-center gap-1.5 cursor-pointer whitespace-nowrap ${
                  isActive
                    ? 'border-apple-blue text-apple-blue dark:text-white'
                    : 'border-transparent text-apple-muted hover:text-apple-text'
                }`}
              >
                <span>{tab.label}</span>
              </button>
            );
          })}
        </div>

        {/* Modal Body */}
        <div className="flex-1 min-h-0 overflow-y-auto p-5 md:p-7 space-y-6">
          {loading ? (
            <div className="py-24 text-center text-xs text-apple-muted animate-pulse">
              Loading quantitative intelligence...
            </div>
          ) : (
            <>
              {/* TAB 1: OVERVIEW & LOGIC */}
              {activeTab === 'overview' && (
                <div className="space-y-6">
                  {strategy?.experimental && <ExperimentalNotice strategy={strategy} />}
                  {/* Performance Scorecard */}
                  <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
                    <div className="apple-glass-card rounded-2xl p-4">
                      <div className="text-[11px] text-apple-dim uppercase tracking-wider">Total Net Return</div>
                      <div className="text-xl md:text-2xl font-bold text-apple-green font-mono tabular-nums mt-1">
                        +{Number(totalReturn).toLocaleString()}%
                      </div>
                    </div>

                    <div className="apple-glass-card rounded-2xl p-4">
                      <div className="text-[11px] text-apple-dim uppercase tracking-wider">Win Rate</div>
                      <div className="text-xl md:text-2xl font-bold text-apple-text font-mono tabular-nums mt-1">
                        {winRate}%
                        <span className="text-xs text-apple-muted font-normal ml-1.5">
                          ({winTrades}W / {lossTrades}L)
                        </span>
                      </div>
                    </div>

                    <div className="apple-glass-card rounded-2xl p-4">
                      <div className="text-[11px] text-apple-dim uppercase tracking-wider">Profit Factor</div>
                      <div className="text-xl md:text-2xl font-bold text-apple-cyan font-mono tabular-nums mt-1">
                        {profitFactor}x
                      </div>
                    </div>

                    <div className="apple-glass-card rounded-2xl p-4">
                      <div className="text-[11px] text-apple-dim uppercase tracking-wider">Max Drawdown</div>
                      <div className="text-xl md:text-2xl font-bold text-apple-red font-mono tabular-nums mt-1">
                        {maxDrawdown}%
                      </div>
                    </div>
                  </div>

                  {/* Quantitative Rationale & Logic */}
                  <div className="apple-glass-card rounded-2xl p-5 space-y-3">
                    <div className="text-xs font-semibold text-apple-blue flex items-center gap-1.5 uppercase tracking-wider">
                      <FileText className="w-4 h-4" />
                      <span>Strategy Logic & Thesis</span>
                      {!canViewRules && <ProTag className="ml-auto" />}
                    </div>
                    {canViewRules ? (
                      <>
                        <p className="text-xs md:text-sm text-apple-text leading-relaxed">
                          {strategy.logic_summary}
                        </p>
                        <div className="text-xs text-apple-muted leading-relaxed pt-1">
                          <span className="text-apple-text font-medium">Recommended Profile:</span> {strategy.recommended_for}
                        </div>
                      </>
                    ) : (
                      <LockedThesis />
                    )}
                  </div>

                  {/* Exact Parameter Matrix */}
                  <div className="apple-glass-card rounded-2xl p-5 space-y-3">
                    <div className="text-xs font-semibold text-apple-orange flex items-center gap-1.5 uppercase tracking-wider">
                      <Sliders className="w-4 h-4" />
                      <span>Execution Parameters & Mathematical Rules</span>
                      {!canViewRules && <ProTag className="ml-auto" />}
                    </div>
                    {canViewRules ? (
                      <div className="grid grid-cols-1 md:grid-cols-2 gap-3 text-xs">
                        {Object.entries(params).map(([key, val]) => (
                          <div key={key} className="flex items-center justify-between border-b border-black/[0.04] dark:border-white/[0.04] pb-2">
                            <span className="text-apple-dim uppercase text-[11px]">
                              {key.replace(/_/g, ' ')}
                            </span>
                            <span className="text-apple-text font-semibold font-mono tabular-nums text-right max-w-[260px] truncate" title={String(val)}>
                              {String(val)}
                            </span>
                          </div>
                        ))}
                      </div>
                    ) : (
                      <LockedParameters parameters={params} locked={strategy?.locked_parameters || []} />
                    )}
                  </div>
                </div>
              )}

              {/* TAB 2: YEAR-BY-YEAR (YoY) */}
              {activeTab === 'yearly' && (
                <div className="space-y-4">
                  <p className="text-xs text-apple-muted">
                    Year-by-year performance against {assetLabel} buy &amp; hold and, optionally, up to {MAX_COMPARE_ALGOS} other algos on {assetLabel}.
                    Algo years group trades by entry date; {assetLabel} buy &amp; hold runs from the 1 January open to the 31 December close.
                  </p>

                  {/* Compare picker */}
                  {compareOptions.length > 0 && (
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className="text-[11px] font-medium text-apple-muted mr-1">Compare with:</span>
                      {compareOptions.map((option) => {
                        const selected = compareIds.includes(option.id);
                        const disabled = !selected && compareIds.length >= MAX_COMPARE_ALGOS;
                        return (
                          <button
                            key={option.id}
                            type="button"
                            disabled={disabled}
                            onClick={() => {
                              playRetroSound('blip');
                              setCompareIds((prev) => toggleCompare(prev, option.id));
                            }}
                            className={`px-2.5 py-1 rounded-full text-[11px] font-medium border transition-all ${
                              selected
                                ? 'bg-apple-blue text-white border-apple-blue'
                                : disabled
                                ? 'opacity-40 cursor-not-allowed border-black/[0.08] dark:border-white/[0.08] text-apple-muted'
                                : 'border-black/[0.1] dark:border-white/[0.12] text-apple-text hover:border-apple-blue/50 cursor-pointer'
                            }`}
                          >
                            {option.name}
                          </button>
                        );
                      })}
                      {compareIds.length > 0 && (
                        <button
                          type="button"
                          onClick={() => setCompareIds([])}
                          className="px-2 py-1 text-[11px] text-apple-muted hover:text-apple-text"
                        >
                          Clear
                        </button>
                      )}
                    </div>
                  )}

                  {hasOpen && (
                    <OpenPositionBanner
                      trades={openPositions}
                      include={includeOpen}
                      onToggle={() => {
                        playRetroSound('blip');
                        setIncludeOpen((v) => !v);
                      }}
                      assetLabel={assetLabel}
                      refreshing={markRefreshing}
                    />
                  )}

                  <div className="overflow-x-auto rounded-2xl border border-black/[0.08] dark:border-white/[0.08] bg-black/[0.01] dark:bg-white/[0.02]">
                    <table className="w-full text-left text-xs border-collapse">
                      <thead>
                        <tr className="bg-black/[0.03] dark:bg-white/[0.04] text-apple-muted border-b border-black/[0.08] dark:border-white/[0.08] text-[11px] font-medium">
                          <th className="p-3.5">Year</th>
                          <th className="p-3.5 text-right text-apple-text">{strategy?.name || 'This algo'}</th>
                          <th className="p-3.5 text-right" title="Deepest peak-to-trough fall of the algo's closed trades that year">Max DD</th>
                          <th className="p-3.5 text-right">{assetLabel} Buy &amp; Hold</th>
                          <th className="p-3.5 text-right" title={`Deepest peak-to-trough fall of ${assetLabel} daily closes that year`}>{assetLabel} DD</th>
                          <th className="p-3.5 text-right">vs {assetLabel}</th>
                          {compareAlgos.map((algo) => (
                            <th key={algo.id} className="p-3.5 text-right text-apple-blue">{algo.name}</th>
                          ))}
                          <th className="p-3.5 text-right">Win Rate</th>
                          <th className="p-3.5 text-right">Profit Factor</th>
                          <th className="p-3.5 text-right">Trades</th>
                          <th className="p-3.5 text-right">W / L</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-black/[0.04] dark:divide-white/[0.04]">
                        {yoy.rows.map((row) => {
                          const cell = (value, id) => (
                            <span className={`${value >= 0 ? 'text-apple-green' : 'text-apple-red'} ${row.best === id ? 'font-bold' : ''}`}>
                              {row.best === id ? '★ ' : ''}{formatPercent(value)}
                            </span>
                          );
                          return (
                            <tr key={row.year} className="hover:bg-black/[0.02] dark:hover:bg-white/[0.04] transition-colors">
                              <td className="p-3.5 font-semibold text-apple-text font-mono">
                                {row.year}{row.ytd ? <span className="ml-1 text-[10px] text-apple-muted font-normal">YTD</span> : null}
                                {row.openReturn !== null ? <LiveChip className="ml-1.5" /> : null}
                              </td>
                              <td className="p-3.5 text-right font-semibold font-mono tabular-nums">
                                {row.algoReturn === null ? <span className="text-apple-dim">—</span> : cell(row.algoReturn, 'algo')}
                                <OpenBreakdown realized={row.realized} open={row.openReturn} />
                              </td>
                              <td className="p-3.5 text-right font-mono tabular-nums text-apple-red/90">
                                {row.dd === null ? <span className="text-apple-dim">—</span> : formatPercent(row.dd)}
                              </td>
                              <td className={`p-3.5 text-right font-mono tabular-nums ${row.bh === null ? 'text-apple-dim' : row.bh >= 0 ? 'text-apple-green/80' : 'text-apple-red/80'}`}>
                                {row.bh === null ? '—' : formatPercent(row.bh)}
                              </td>
                              <td className="p-3.5 text-right font-mono tabular-nums text-apple-red/70">
                                {row.bhDd === null ? <span className="text-apple-dim">—</span> : formatPercent(row.bhDd)}
                              </td>
                              <td className={`p-3.5 text-right font-mono tabular-nums ${row.vsBh === null ? 'text-apple-dim' : row.vsBh >= 0 ? 'text-apple-green' : 'text-apple-red'}`}>
                                {row.vsBh === null ? '—' : formatPercent(row.vsBh)}
                              </td>
                              {compareAlgos.map((algo) => (
                                <td key={algo.id} className="p-3.5 text-right font-mono tabular-nums">
                                  {row.compares[algo.id] === null ? <span className="text-apple-dim">—</span> : cell(row.compares[algo.id], algo.id)}
                                </td>
                              ))}
                              <td className="p-3.5 text-right text-apple-text font-mono tabular-nums">{row.stats ? `${row.stats.win_rate || 0}%` : '—'}</td>
                              <td className="p-3.5 text-right text-apple-cyan font-semibold font-mono tabular-nums">{row.stats ? `${row.stats.profit_factor || 0}x` : '—'}</td>
                              <td className="p-3.5 text-right text-apple-muted font-mono tabular-nums">
                                {row.stats ? row.stats.trades || 0 : row.openTrades.length ? 0 : '—'}
                                {row.openTrades.length ? <div className="whitespace-nowrap text-[10px] text-apple-green">+{row.openTrades.length} open</div> : null}
                              </td>
                              <td className="p-3.5 text-right text-apple-dim font-mono tabular-nums whitespace-nowrap">
                                {row.stats ? `${row.stats.wins || 0}W / ${row.stats.losses || 0}L` : '—'}
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                      <tfoot>
                        <tr className="border-t border-black/[0.1] dark:border-white/[0.12] bg-black/[0.02] dark:bg-white/[0.03] text-[11px]">
                          <td className="p-3.5 font-semibold text-apple-text">Total</td>
                          <td className={`p-3.5 text-right font-bold font-mono tabular-nums ${yoy.summary.algoTotal >= 0 ? 'text-apple-green' : 'text-apple-red'}`}>
                            {formatPercent(yoy.summary.algoTotal)}
                            {yoy.summary.openCount ? (
                              <div className="mt-0.5 whitespace-nowrap text-[10px] font-normal text-apple-muted">
                                <span className={yoy.summary.realizedTotal >= 0 ? 'text-apple-green/90' : 'text-apple-red/90'}>{formatPercent(yoy.summary.realizedTotal)}</span> realized
                              </div>
                            ) : null}
                          </td>
                          <td className="p-3.5 text-right font-mono tabular-nums text-apple-red font-semibold" title="Max drawdown of the full trade history">
                            {formatPercent(maxDrawdown)}
                          </td>
                          <td className={`p-3.5 text-right font-mono tabular-nums ${yoy.summary.bhTotal >= 0 ? 'text-apple-green/80' : 'text-apple-red/80'}`}>
                            {yoy.summary.comparedYears ? formatPercent(yoy.summary.bhTotal) : '—'}
                          </td>
                          <td className="p-3.5 text-right font-mono tabular-nums text-apple-red/80" title={`${assetLabel} max drawdown since 2020`}>
                            {marketPeriodDd === null ? '—' : formatPercent(marketPeriodDd)}
                          </td>
                          <td className="p-3.5 text-right text-apple-muted font-mono tabular-nums">
                            {yoy.summary.comparedYears ? `Beat ${yoy.summary.beatYears}/${yoy.summary.comparedYears} yrs` : '—'}
                          </td>
                          {compareAlgos.map((algo) => (
                            <td key={algo.id} className={`p-3.5 text-right font-bold font-mono tabular-nums ${yoy.summary.compareTotals[algo.id] >= 0 ? 'text-apple-green' : 'text-apple-red'}`}>
                              {formatPercent(yoy.summary.compareTotals[algo.id])}
                            </td>
                          ))}
                          <td colSpan={4} className="p-3.5 text-right text-apple-muted">
                            {compareAlgos.length > 0
                              ? `★ best year: ${strategy?.name || 'This algo'} ${yoy.summary.wins.algo || 0}× · ${compareAlgos
                                  .map((algo) => `${algo.name} ${yoy.summary.wins[algo.id] || 0}×`)
                                  .join(' · ')}`
                              : 'Pick algos above to compare'}
                          </td>
                        </tr>
                      </tfoot>
                    </table>
                  </div>
                  <p className="text-[10px] text-apple-dim">
                    &quot;vs {assetLabel}&quot; = algo return minus {assetLabel} return for that year. Max DD = deepest peak-to-trough fall of the algo&apos;s compounded closed trades in the period; {assetLabel} DD uses daily closes from the period&apos;s first open. Totals compound the yearly returns; the buy &amp; hold total covers only the years this algo traded.
                    {hasOpen ? (includeOpen
                      ? ' LIVE rows add the open position, marked to market at the live price after fees, to its entry year; the figure moves until the position closes. Win rate, profit factor and W / L count closed trades only.'
                      : ' The open position is excluded: figures show closed trades only.') : ''}
                  </p>

                  <div className="border-t border-black/[0.06] dark:border-white/[0.08] pt-5">
                    <MonthlyPerformance
                      strategyId={strategyId}
                      algoName={strategy?.name || 'This algo'}
                      trades={trades}
                      selectedAsset={selectedAsset}
                      compareAlgos={compareAlgos}
                      yearlyMarket={marketYearly}
                      includeOpen={markOpen}
                    />
                  </div>
                </div>
              )}

              {/* TAB 3: COMPLETE TRADE HISTORY */}
              {activeTab === 'trades' && (
                <div className="space-y-4">
                  {!canRenderRestricted && (
                    <div className="flex items-center justify-between gap-3 rounded-2xl border border-apple-blue/20 bg-apple-blue/[0.06] px-4 py-3 text-xs text-apple-muted">
                      <span>
                        Public performance view: trade outcomes remain visible while exact entry and exit prices are blurred.
                      </span>
                      <span className="shrink-0 font-semibold text-apple-blue">Pro unlocks exact levels</span>
                    </div>
                  )}
                  <div className="flex flex-wrap items-center justify-between gap-3 apple-glass-card rounded-2xl p-3.5">
                    
                    {/* W/L Filter */}
                    <div className="flex items-center gap-1.5 flex-wrap">
                      <span className="text-xs text-apple-dim mr-1">Filter:</span>
                      <div className="flex items-center bg-black/[0.04] dark:bg-white/[0.04] border border-black/[0.08] dark:border-white/[0.08] p-0.5 rounded-xl">
                        {['ALL', 'WINS', 'LOSSES'].map((f) => (
                          <button
                            key={f}
                            onClick={() => setTradeFilter(f)}
                            className={`px-3 py-1 rounded-lg text-xs font-medium transition-all cursor-pointer ${
                              tradeFilter === f
                                ? 'bg-white dark:bg-white/15 text-apple-text shadow-sm font-semibold'
                                : 'text-apple-muted hover:text-apple-text'
                            }`}
                          >
                            {f === 'ALL' ? 'All' : f === 'WINS' ? 'Wins' : 'Losses'}
                          </button>
                        ))}
                      </div>

                      {/* Year Selector */}
                      {availableYears.length > 0 && (
                        <div className="flex items-center gap-1 ml-2">
                          <span className="text-xs text-apple-dim">Year:</span>
                          <select
                            value={yearFilter}
                            onChange={(e) => setYearFilter(e.target.value)}
                            className="bg-black/[0.04] dark:bg-white/[0.05] border border-black/[0.08] dark:border-white/[0.08] rounded-xl text-xs px-2.5 py-1 text-apple-text focus:outline-none focus:ring-1 focus:ring-apple-blue font-mono"
                          >
                            <option value="ALL">All Years (2020-2026)</option>
                            {availableYears.map((yr) => (
                              <option key={yr} value={yr}>{yr}</option>
                            ))}
                          </select>
                        </div>
                      )}
                    </div>

                    <div className="flex items-center gap-2.5 flex-1 min-w-[260px] justify-end">
                      {/* Sort Order Toggle */}
                      <button
                        onClick={() => {
                          playRetroSound('select');
                          setSortOrder(sortOrder === 'DESC' ? 'ASC' : 'DESC');
                        }}
                        className="flex items-center gap-1.5 px-3 py-1.5 rounded-xl border border-black/[0.08] dark:border-white/[0.08] bg-black/[0.03] dark:bg-white/[0.04] text-xs font-medium text-apple-text hover:bg-black/[0.06] dark:hover:bg-white/[0.08] transition-all cursor-pointer shrink-0"
                        title="Toggle newest first vs oldest first"
                      >
                        <ArrowUpDown className="w-3.5 h-3.5 text-apple-blue" />
                        <span>{sortOrder === 'DESC' ? 'Newest First' : 'Oldest First'}</span>
                      </button>

                      {/* Search Bar */}
                      <div className="relative min-w-[180px] max-w-[280px] w-full">
                        <Search className="w-3.5 h-3.5 absolute left-3 top-1/2 -translate-y-1/2 text-apple-dim" />
                        <input
                          type="text"
                          placeholder="Search reason, date, or #..."
                          value={tradeSearch}
                          onChange={(e) => setTradeSearch(e.target.value)}
                          className="w-full bg-black/[0.04] dark:bg-white/[0.04] border border-black/[0.08] dark:border-white/[0.08] rounded-xl text-xs pl-8 pr-3 py-1.5 text-apple-text placeholder:text-apple-dim focus:outline-none focus:ring-2 focus:ring-apple-blue/50"
                        />
                      </div>
                    </div>

                  </div>

                  {/* Summary Telemetry Line */}
                  <div className="flex items-center justify-between text-xs text-apple-dim px-1 font-mono">
                    <div>
                      Showing <span className="text-apple-text font-semibold">{filteredTrades.length}</span> of <span className="text-apple-text font-semibold">{trades.length}</span> verified executions
                    </div>
                    <div>
                      Dataset Horizon: <span className="text-apple-blue font-semibold">2020 - 2026 Ground Truth</span>
                    </div>
                  </div>

                  <TradeDrawdownPanel
                    summary={excursionSummary}
                    state={excursionState === 'idle' ? 'loading' : excursionState}
                    filtered={tradesFiltered}
                  />

                  {/* Trades Table */}
                  <div className="overflow-x-auto rounded-2xl border border-black/[0.08] dark:border-white/[0.08] bg-black/[0.01] dark:bg-white/[0.02] max-h-[440px]">
                    <table className="w-full text-left text-xs border-collapse">
                      <thead className="sticky top-0 bg-white dark:bg-[#15161F] text-apple-muted border-b border-black/[0.08] dark:border-white/[0.08] text-[11px] font-medium z-10">
                        <tr>
                          <th className="px-2.5 py-3">#</th>
                          <th className="px-2.5 py-3 text-center">Side</th>
                          <th className="px-2.5 py-3 whitespace-nowrap" title="Candle close at which the algo entered, in WIB (UTC+7)">Entry Time <span className="text-apple-dim font-normal">WIB</span></th>
                          <th className="px-2.5 py-3 whitespace-nowrap" title="Candle close at which the trade was closed, in WIB (UTC+7)">Exit Time <span className="text-apple-dim font-normal">WIB</span></th>
                          <th className="px-2.5 py-3 text-right whitespace-nowrap">Entry Price</th>
                          <th className="px-2.5 py-3 text-right whitespace-nowrap">Exit Price</th>
                          <th className="px-2.5 py-3 text-right whitespace-nowrap">Net Return</th>
                          <th className="px-2.5 py-3 text-right whitespace-nowrap" title="Mark-to-market drawdown: deepest fall of the trade's capital from its running peak while the position was open (fees and partial take-profit included)">MTM DD</th>
                          <th className="px-2.5 py-3 text-right whitespace-nowrap" title="Worst price move against entry (MAE) / best move in favour (MFE)">MAE / MFE</th>
                          <th className="px-2.5 py-3 whitespace-nowrap">Exit Reason</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-black/[0.04] dark:divide-white/[0.04]">
                        {filteredTrades.map((t) => {
                          const isWin = (t.net_return_pct || 0) > 0;
                          const ex = excursionFor(t, excursions);
                          return (
                            <tr key={t.trade_no} className="hover:bg-black/[0.02] dark:hover:bg-white/[0.04] transition-colors">
                              <td className="px-2.5 py-3 font-mono text-apple-dim font-semibold">#{t.trade_no}</td>
                              <td className="px-2.5 py-3 text-center">
                                <span className={`text-[10px] font-semibold px-2 py-0.5 rounded-full ${
                                  (t.side || strategy?.type) === 'LONG'
                                    ? 'bg-apple-green/10 text-apple-green'
                                    : 'bg-apple-red/10 text-apple-red'
                                }`}>
                                  {t.side || strategy?.type}
                                </span>
                              </td>
                              <td className="px-2.5 py-3 font-mono text-apple-muted text-[11px] whitespace-nowrap">
                                {formatTradeTimeWib(t.entry_time, t.timeframe || strategy?.timeframe) || String(t.entry_time).substring(0, 16)}
                              </td>
                              <td className="px-2.5 py-3 font-mono text-apple-muted text-[11px] whitespace-nowrap">
                                {t.exit_time && !String(t.exit_time).includes('RUNNING')
                                  ? (formatTradeTimeWib(t.exit_time, t.timeframe || strategy?.timeframe) || String(t.exit_time).substring(0, 16))
                                  : <span className="text-apple-cyan font-semibold">Running</span>}
                              </td>
                              <td className="px-2.5 py-3 text-right font-mono tabular-nums text-apple-text">
                                {renderExecutionPrice(t.entry_price)}
                              </td>
                              <td className="px-2.5 py-3 text-right font-mono tabular-nums text-apple-text">
                                {renderExecutionPrice(t.exit_price)}
                              </td>
                              <td className={`p-3 text-right font-mono font-semibold tabular-nums ${
                                isWin ? 'text-apple-green' : 'text-apple-red'
                              }`}>
                                {formatPercent(t.net_return_pct || 0)}
                              </td>
                              <td className="px-2.5 py-3 text-right font-mono tabular-nums whitespace-nowrap">
                                {ex ? (
                                  <span
                                    className={ex.mtm_dd_pct <= -5 ? 'text-apple-red font-semibold' : 'text-apple-red'}
                                    style={ex.mtm_dd_pct > -1 ? { opacity: 0.6 } : undefined}
                                    title={`Deepest fall from peak while open: ${formatPercent(ex.mtm_dd_pct)}`}
                                  >
                                    {formatPercent(ex.mtm_dd_pct)}
                                  </span>
                                ) : <span className="text-apple-dim">{excursionState === 'loading' ? '…' : '—'}</span>}
                              </td>
                              <td className="px-2.5 py-3 text-right font-mono tabular-nums whitespace-nowrap text-[11px] text-apple-muted">
                                {ex ? (
                                  <span title="Max adverse / max favourable price excursion vs entry">
                                    {formatPercent(Math.abs(ex.mae_pct) < 0.005 ? 0 : ex.mae_pct)} <span className="text-apple-dim">/</span> <span className="text-apple-green">{formatPercent(ex.mfe_pct)}</span>
                                  </span>
                                ) : <span className="text-apple-dim">—</span>}
                              </td>
                              <td className="px-2.5 py-3 text-[11px] text-apple-muted truncate max-w-[140px]">
                                {t.exit_reason || 'Exit Rule'}
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}

              {/* TAB 4: ALGO VS BITCOIN/ETHEREUM BENCHMARK VISUALIZER */}
              {activeTab === 'vs-btc' && (
                <AlgoVsBtcVisualizer strategy={strategy} selectedAsset={selectedAsset} />
              )}
            </>
          )}
        </div>

      </div>
    </div>
  );
}
