import React, { useState, useEffect, useRef, useMemo, useCallback } from 'react';
import Header from './components/Header';
import LandingPage from './components/LandingPage';
import StrategyRibbon, { StrategyDetailCard } from './components/StrategyRibbon';
import TradingChart from './components/TradingChart';
import AlgoExplorer from './components/AlgoExplorer';
import StrategyDetail from './components/StrategyDetail';
import RiskCalculator from './components/RiskCalculator';
import SignalRadar from './components/SignalRadar';
import { playRetroSound } from './utils/formatters';
import { BarChart3, Compass, ShieldCheck, Grid, Wallet, Orbit, CandlestickChart, ListFilter } from 'lucide-react';
import PortfolioDashboard from './components/portfolio/PortfolioDashboard';
import AltseasonDashboard from './components/altseason/AltseasonDashboard';
import MarketsDashboard from './components/markets/MarketsDashboard';
import ScreenerDashboard from './components/markets/ScreenerDashboard';
import { API_BASE, getWsUrl } from './config';
import {
  eventFromWsMessage,
  mergeSignalEvents,
  pruneLiveEvents,
  countUnreadEvents,
  MAX_SIGNAL_EVENTS,
} from './utils/notificationUtils';
import { stripLiveState } from './utils/catalogUtils';
import {
  loadRadarSettings,
  saveRadarSettings,
  shouldNotify,
  radarNotification,
  groupEntries,
  passesSensitivity,
} from './utils/radar';
import { stripProContent } from './utils/proAccess';
import strategiesData from './data/strategiesData.json';
import strategiesDataEth from './data/strategiesData_eth.json';
import { AuthProvider, useAuth } from './context/AuthContext';
import AuthModal from './components/AuthModal';
import UpgradeModal from './components/UpgradeModal';
import NotFoundPage from './components/NotFoundPage';
import Footer from './components/Footer';
import ToastStack from './components/notifications/ToastStack';
import NotificationSettings from './components/notifications/NotificationSettings';
import useOrderActivity from './components/notifications/useOrderActivity';
import { onWorkerMessage, parseAppLink } from './utils/pwa';

// A notification can start the app on a given algo, coin or page.
const START_LINK = typeof window !== 'undefined' ? parseAppLink(window.location.pathname + window.location.search) : parseAppLink('');
const START_ASSET = START_LINK.asset || 'BTCUSDT';

const getRouteMode = (pathname = '/') => {
  const normalizedPath = pathname.replace(/\/+$/, '') || '/';
  if (normalizedPath === '/app') return 'dashboard';
  if (normalizedPath === '/' || normalizedPath === '/index.html') return 'landing';
  return 'not-found';
};

// Minimal market regime and session state
const SIGNAL_SEEN_STORAGE_KEY = 'quentra.signal-feed.seen-at';
const SIGNAL_CLEARED_STORAGE_KEY = 'quentra.signal-feed.cleared-at';
const SIGNAL_FEED_POLL_MS = 10000;
const RADAR_POLL_MS = 5000;
const SIGNAL_EVENT_TYPES = new Set([
  'NEW_SIGNAL',
  'SIGNAL_EXIT',
  'POSITION_CLOSED',
  'BREAKEVEN_LOCKED',
  'PARTIAL_TAKE_PROFIT',
]);
const EMPTY_SIGNAL_FEED = { active: [], standby: [], events: [] };

function readStoredTime(key) {
  try {
    return typeof window !== 'undefined' ? window.localStorage.getItem(key) : null;
  } catch {
    return null;
  }
}

function storeTime(key, value) {
  try {
    if (typeof window !== 'undefined') window.localStorage.setItem(key, value);
  } catch {
    // Storage can be unavailable in private browsing; state still updates.
  }
}

const DEFAULT_FLOOR_STATE = {
  market_regime: {
    status: 'PROTECTED',
  },
  session: {
    name: 'London / New York Overlap',
    active: true,
    code: 'LDN_NY',
  },
};

const findAlgo = (id) => [strategiesData, strategiesDataEth].flatMap((list) => list || []).find((s) => s.id === id);
const isKnownAlgo = (id) => Boolean(findAlgo(id));

function TradingApp() {
  const { isAuthenticated, isLoading, openAuthModal, session, user } = useAuth();
  const authTokenRef = useRef(null);

  const authIdentity = session?.user?.id || user?.id || null;
  const authBoundaryKey = [
    authIdentity || 'anonymous',
    session?.access_token || 'no-session',
    user?.plan || 'free',
    user?.subscription_status || 'unknown',
    user?.pro_expires_at || 'no-expiry',
  ].join(':');

  useEffect(() => {
    authTokenRef.current = session?.access_token || null;
  }, [session?.access_token]);

  const [selectedAsset, setSelectedAsset] = useState(START_ASSET);
  const selectedAssetRef = useRef(START_ASSET);
  useEffect(() => {
    selectedAssetRef.current = selectedAsset;
  }, [selectedAsset]);

  const [tickersMap, setTickersMap] = useState({
    BTCUSDT: {
      symbol: 'BTCUSDT',
      price: 77379.6,
      change_24h_pct: 0.12,
      high_24h: 79890.0,
      low_24h: 76046.58,
      volume_24h: 18905.45,
    },
    ETHUSDT: {
      symbol: 'ETHUSDT',
      price: 2740.05,
      change_24h_pct: 1.25,
      high_24h: 2850.0,
      low_24h: 2680.0,
      volume_24h: 84520.10,
    }
  });

  const [status, setStatus] = useState({
    binance_ws_connected: false,
    ticker_status: 'INITIALIZING',
  });
  const [ticker, setTicker] = useState({
    symbol: 'BTCUSDT',
    price: 77379.6,
    change_24h_pct: 0.12,
    high_24h: 79890.0,
    low_24h: 76046.58,
    volume_24h: 18905.45,
  });
  const [floor, setFloor] = useState(DEFAULT_FLOOR_STATE);
  const [strategies, setStrategies] = useState(() => stripLiveState((START_ASSET === 'ETHUSDT' ? strategiesDataEth : strategiesData) || []));
  const catalogSymbolRef = useRef(START_ASSET);
  const [selectedStrategyId, setSelectedStrategyId] = useState(() => {
    if (START_LINK.strategy && isKnownAlgo(START_LINK.strategy)) return START_LINK.strategy;
    return 'pippo-30m-new-gen';
  });
  const [timeframe, setTimeframe] = useState(() => findAlgo(START_LINK.strategy)?.timeframe?.toLowerCase() || '30m');
  
  // Primary View Mode: landing, dashboard, or not-found.
  const [viewMode, setViewMode] = useState(() => {
    if (typeof window !== 'undefined') {
      return getRouteMode(window.location.pathname);
    }
    return 'landing';
  });

  // View Filter Segment: 'all' | 'altseason' | 'chart' | 'catalog' | 'risk' | 'portfolio' | 'markets' | 'screener'
  const [activeView, setActiveView] = useState(START_LINK.view || 'all');

  // Coin shown in Markets: kept on this device, also set from the Screener.
  const [marketSymbol, setMarketSymbol] = useState(() => {
    try {
      const saved = localStorage.getItem('quentra_market_symbol');
      return /^[A-Z0-9]{1,30}USDT$/.test(saved || '') ? saved : 'SOLUSDT';
    } catch { return 'SOLUSDT'; }
  });
  const selectMarket = useCallback((symbol) => {
    setMarketSymbol(symbol);
    try { localStorage.setItem('quentra_market_symbol', symbol); } catch { /* storage blocked */ }
  }, []);
  const openMarket = useCallback((symbol) => {
    selectMarket(symbol);
    setActiveView('markets');
    window.scrollTo({ top: 0 });
  }, [selectMarket]);

  // Modals & Banners
  const [detailStrategyId, setDetailStrategyId] = useState(null);
  const [isDetailOpen, setIsDetailOpen] = useState(false);
  const [toasts, setToasts] = useState([]);
  const addToast = (toast) => setToasts((prev) => [toast, ...prev.filter((t) => t.id !== toast.id)].slice(0, 3));
  const closeToast = (id) => setToasts((prev) => prev.filter((t) => t.id !== id));
  const [isPushSettingsOpen, setIsPushSettingsOpen] = useState(false);

  // Active Working Signals (BUY / SELL) & Notification Events
  const [activeSignals, setActiveSignals] = useState([]);

  // Algo activity feed: active/standby algos and activation history from
  // /api/signals/feed, plus live WebSocket events shown before the next poll.
  const [signalFeed, setSignalFeed] = useState(EMPTY_SIGNAL_FEED);
  const [signalFeedState, setSignalFeedState] = useState('loading');
  const [signalFeedUpdatedAt, setSignalFeedUpdatedAt] = useState(null);
  const [liveSignalEvents, setLiveSignalEvents] = useState([]);
  const [signalsSeenAt, setSignalsSeenAt] = useState(() => {
    const stored = readStoredTime(SIGNAL_SEEN_STORAGE_KEY);
    if (stored) return stored;
    const now = new Date().toISOString();
    storeTime(SIGNAL_SEEN_STORAGE_KEY, now);
    return now;
  });
  const [signalsClearedAt, setSignalsClearedAt] = useState(() => readStoredTime(SIGNAL_CLEARED_STORAGE_KEY));
  const signalFeedRequestRef = useRef(0);
  // Feed event keys already seen in this session (null until the first load,
  // so existing history never triggers banners on page open).
  const knownSignalKeysRef = useRef(null);
  const activeSignalsRef = useRef([]);

  const replaceActiveSignals = (nextSignals) => {
    activeSignalsRef.current = nextSignals;
    setActiveSignals(nextSignals);
  };

  const refreshSignalFeed = async () => {
    const requestId = ++signalFeedRequestRef.current;
    const authHeaders = authTokenRef.current
      ? { Authorization: `Bearer ${authTokenRef.current}` }
      : undefined;
    try {
      const response = await fetch(`${API_BASE}/api/signals/feed?limit=${MAX_SIGNAL_EVENTS}`, { headers: authHeaders });
      if (requestId !== signalFeedRequestRef.current) return;
      if (response.status === 401 || response.status === 403) {
        setSignalFeed(EMPTY_SIGNAL_FEED);
        setLiveSignalEvents([]);
        setSignalFeedState('locked');
        return;
      }
      if (!response.ok) throw new Error(`feed ${response.status}`);
      const data = await response.json();
      if (requestId !== signalFeedRequestRef.current) return;
      const feed = {
        active: Array.isArray(data?.active) ? data.active : [],
        standby: Array.isArray(data?.standby) ? data.standby : [],
        events: Array.isArray(data?.events) ? data.events : [],
      };
      const known = knownSignalKeysRef.current;
      if (known) {
        announceSignalEvents(feed.events.filter((event) => !known.has(event.event_key)));
      }
      knownSignalKeysRef.current = new Set(feed.events.map((event) => event.event_key));
      setSignalFeed(feed);
      setLiveSignalEvents((previous) => pruneLiveEvents(previous, feed.events));
      setSignalFeedState('ok');
      setSignalFeedUpdatedAt(Date.now());
    } catch {
      if (requestId === signalFeedRequestRef.current) setSignalFeedState('error');
    }
  };

  const announceSignalEvents = (freshEvents) => {
    if (!freshEvents.length) return;
    const isEntry = (event) => event.type === 'ALGO_ACTIVATED';
    playRetroSound(freshEvents.some(isEntry) ? 'signal' : 'alert');
    if (freshEvents.length > 3) {
      addToast({
        id: `signals:${freshEvents[0].event_key}`,
        tone: 'info',
        title: `${freshEvents.length} new algo signals`,
        body: freshEvents.slice(0, 4).map((event) => `${event.strategy_name} ${isEntry(event) ? event.action : 'closed'}`).join(' · '),
      });
      return;
    }
    freshEvents.forEach((event) => {
      const coin = event.asset === 'ETHUSDT' ? 'ETH' : 'BTC';
      const at = Number(event.price) > 0 ? ` $${Number(event.price).toLocaleString('en-US', { maximumFractionDigits: 2 })}` : '';
      const pnl = event.pnl_pct == null ? NaN : Number(event.pnl_pct);
      const path = `/app?strategy=${encodeURIComponent(event.strategy_id)}&asset=${event.asset}`;
      if (isEntry(event)) {
        addToast({ id: event.event_key, tone: event.action === 'SELL' ? 'sell' : 'buy', path,
          title: `${event.action} ${coin} · ${event.strategy_name}`, body: `Algo signal · ${event.direction === 'SHORT' ? 'Short' : 'Long'} entry${at} · ${event.timeframe}` });
      } else {
        addToast({ id: event.event_key, tone: pnl > 0 ? 'win' : pnl < 0 ? 'loss' : 'info', path,
          title: `${event.strategy_name} closed ${coin}${Number.isFinite(pnl) ? ` ${pnl > 0 ? '+' : ''}${pnl.toFixed(2)}%` : ''}`,
          body: `Algo signal · Exit${at} · ${event.timeframe}` });
      }
    });
  };

  const pushLiveSignalEvent = (event) => {
    if (!event?.event_key) return;
    setLiveSignalEvents((previous) => (
      previous.some((item) => item.event_key === event.event_key)
        ? previous
        : [event, ...previous].slice(0, MAX_SIGNAL_EVENTS)
    ));
  };


  const markSignalsSeen = () => {
    const now = new Date().toISOString();
    setSignalsSeenAt(now);
    storeTime(SIGNAL_SEEN_STORAGE_KEY, now);
  };

  const clearSignalEvents = () => {
    const now = new Date().toISOString();
    setSignalsClearedAt(now);
    storeTime(SIGNAL_CLEARED_STORAGE_KEY, now);
    markSignalsSeen();
  };

  activeSignalsRef.current = activeSignals;

  // Signal Radar: public proximity data for every algo, polled every few
  // seconds and refreshed immediately on radar / activity pushes.
  const [radarData, setRadarData] = useState(null);
  const [radarState, setRadarState] = useState('loading');
  const [radarSettings, setRadarSettings] = useState(() => loadRadarSettings());
  const radarSettingsRef = useRef(radarSettings);
  const knownRadarKeysRef = useRef(null);
  const radarRequestRef = useRef(0);

  const updateRadarSettings = (next) => {
    radarSettingsRef.current = next;
    setRadarSettings(next);
    saveRadarSettings(next);
  };

  const refreshRadar = async () => {
    const requestId = ++radarRequestRef.current;
    try {
      const response = await fetch(`${API_BASE}/api/signals/radar?events=40`);
      if (!response.ok) throw new Error(`radar ${response.status}`);
      const data = await response.json();
      if (requestId !== radarRequestRef.current) return;
      const events = Array.isArray(data?.events) ? data.events : [];
      const known = knownRadarKeysRef.current;
      if (known) {
        const fresh = events.filter((e) => !known.has(e.event_key) && shouldNotify(e, radarSettingsRef.current));
        if (fresh.length) {
          const note = radarNotification(fresh[0]);
          playRetroSound(fresh[0].event === 'EXIT_NEAR' ? 'alert' : 'select');
          addToast({
            id: fresh[0].event_key,
            tone: fresh[0].event === 'EXIT_NEAR' ? 'warn' : 'info',
            title: fresh.length > 1 ? `${fresh.length} radar alerts · ${note.title}` : note.title,
            body: note.detail,
          });
        }
      }
      knownRadarKeysRef.current = new Set(events.map((e) => e.event_key));
      setRadarData(data);
      setRadarState('ok');
    } catch {
      if (requestId === radarRequestRef.current) setRadarState('error');
    }
  };

  const radarEvents = useMemo(
    () => (radarData?.events || [])
      .filter((e) => shouldNotify(e, radarSettings))
      .map((e) => ({ ...e, strategy_name: radarNotification(e).title })),
    [radarData, radarSettings],
  );

  const nearEntryGroups = useMemo(() => {
    const out = [];
    Object.entries(radarData?.assets || {}).forEach(([asset, data]) => {
      groupEntries(data.entries || [], asset)
        .filter((g) => g.state === 'armed' && passesSensitivity(
          g.distance_atr <= 0.5 ? 'tight' : g.distance_atr <= 1 ? 'normal' : g.distance_atr <= 2 ? 'early' : null,
          radarSettings.sensitivity,
        ))
        .forEach((g) => out.push(g));
    });
    return out;
  }, [radarData, radarSettings]);

  const signalEvents = useMemo(() => {
    const clearedAt = signalsClearedAt ? Date.parse(signalsClearedAt) : 0;
    return mergeSignalEvents(signalFeed.events, [...liveSignalEvents, ...radarEvents])
      .filter((event) => !clearedAt || Date.parse(event.event_time) > clearedAt);
  }, [signalFeed.events, liveSignalEvents, radarEvents, signalsClearedAt]);
  const { items: orderActivity, refresh: refreshOrderActivity } = useOrderActivity(user?.address || null, (fresh) => {
    playRetroSound(fresh.some((o) => o.tone === 'warn' || o.tone === 'alert') ? 'alert' : 'signal');
    fresh.slice(0, 3).reverse().forEach((o) => addToast({ id: `order:${o.id}`, tone: o.tone, title: o.title, body: o.body, path: o.url }));
  });
  const refreshOrdersRef = useRef(refreshOrderActivity);
  refreshOrdersRef.current = refreshOrderActivity;
  const unreadOrderCount = orderActivity.filter((o) => o.ts > new Date(signalsSeenAt).getTime()).length;
  const unreadSignalCount = countUnreadEvents(signalEvents, signalsSeenAt) + unreadOrderCount;

  // Theme Management (Light Mode is Default)
  const [theme, setTheme] = useState(() => {
    if (typeof window !== 'undefined') {
      return localStorage.getItem('quentra_theme') || 'light';
    }
    return 'light';
  });

  useEffect(() => {
    if (theme === 'dark') {
      document.documentElement.classList.add('dark');
    } else {
      document.documentElement.classList.remove('dark');
    }
    localStorage.setItem('quentra_theme', theme);
    document.querySelector('meta[name="theme-color"]')?.setAttribute('content', theme === 'dark' ? '#07080A' : '#F5F5F7');
  }, [theme]);

  // Synchronize URL route with viewMode and handle browser back / forward navigation
  useEffect(() => {
    const syncRouteFromLocation = () => {
      const p = window.location.pathname;
      const routeMode = getRouteMode(p);
      const params = new URLSearchParams(window.location.search);
      const urlStrat = params.get('strategy') || params.get('algo');
      if (urlStrat && isKnownAlgo(urlStrat)) {
        setSelectedStrategyId(urlStrat);
      }
      if (routeMode === 'dashboard') {
        if (!isLoading && !isAuthenticated) {
          setViewMode('landing');
          if (window.location.pathname !== '/') {
            window.history.replaceState({ viewMode: 'landing' }, '', '/');
          }
          openAuthModal('/app');
          return;
        }
        setViewMode('dashboard');
        document.title = 'Quentra Pro · Quantitative Trading Terminal';
      } else if (routeMode === 'not-found') {
        setViewMode('not-found');
        document.title = 'Quentra Pro · Page Not Found';
      } else {
        setViewMode('landing');
        document.title = 'Quentra Pro · Quantitative Algorithmic Platform';
      }
    };

    syncRouteFromLocation();
    window.addEventListener('popstate', syncRouteFromLocation);
    return () => window.removeEventListener('popstate', syncRouteFromLocation);
  }, [isLoading, isAuthenticated, openAuthModal]);

  // Route Protection: Prevent unauthorized terminal access if unauthenticated
  useEffect(() => {
    if (!isLoading && !isAuthenticated && viewMode === 'dashboard') {
      setViewMode('landing');
      if (typeof window !== 'undefined' && window.location.pathname.startsWith('/app')) {
        window.history.replaceState({ viewMode: 'landing' }, '', '/');
      }
      openAuthModal('/app');
    }
  }, [isLoading, isAuthenticated, viewMode, openAuthModal]);

  const toggleTheme = () => {
    playRetroSound('blip');
    setTheme((prev) => (prev === 'dark' ? 'light' : 'dark'));
  };

  const wsRef = useRef(null);
  const directBinanceWsRef = useRef(null);
  const lastWsTickTimeRef = useRef(0);
  const liveRefreshIdRef = useRef(0);
  // Catalog loads are large (full trade logs). Only a newer catalog request,
  // an asset switch or an auth change may supersede one; frequent signal-only
  // refreshes must not discard an in-flight Pro catalog.
  const catalogRefreshIdRef = useRef(0);
  const authBoundaryRef = useRef('anonymous');
  const selectedStrategyRef = useRef(selectedStrategyId);
  useEffect(() => {
    selectedStrategyRef.current = selectedStrategyId;
  }, [selectedStrategyId]);
  const [liveKline, setLiveKline] = useState(null);

  const refreshLiveState = async (asset, replaceCatalog = true) => {
    const symbol = asset || selectedAssetRef.current;
    const refreshId = ++liveRefreshIdRef.current;
    const catalogRefreshId = replaceCatalog ? ++catalogRefreshIdRef.current : catalogRefreshIdRef.current;
    const requestAuthBoundary = authBoundaryRef.current;
    const authHeaders = authTokenRef.current
      ? { Authorization: `Bearer ${authTokenRef.current}` }
      : undefined;
    const [strategiesResult, signalsResult, floorResult] = await Promise.allSettled([
      replaceCatalog
        ? fetch(`${API_BASE}/api/strategies?symbol=${symbol}`, { headers: authHeaders })
        : Promise.resolve(null),
      fetch(`${API_BASE}/api/signals/live?symbol=${symbol}`, { headers: authHeaders }),
      fetch(`${API_BASE}/api/floor`, { headers: authHeaders }),
    ]);
    const isCurrentRefresh = () => (
      refreshId === liveRefreshIdRef.current
      && authBoundaryRef.current === requestAuthBoundary
      && selectedAssetRef.current === symbol
    );
    const isCurrentCatalog = () => (
      catalogRefreshId === catalogRefreshIdRef.current
      && authBoundaryRef.current === requestAuthBoundary
      && selectedAssetRef.current === symbol
    );

    let catalogApplied = false;
    let fetchedCatalog = null;
    const catalogAuthorizationFailed = replaceCatalog
      && strategiesResult.status === 'fulfilled'
      && [401, 403].includes(strategiesResult.value?.status);
    if (replaceCatalog && strategiesResult.status === 'fulfilled' && strategiesResult.value?.ok && isCurrentCatalog()) {
      try {
        const contentType = strategiesResult.value.headers.get('content-type') || '';
        const catalog = contentType.includes('application/json') ? await strategiesResult.value.json() : null;
        if (isCurrentCatalog() && Array.isArray(catalog) && catalog.length > 0) {
          const safeCatalog = catalog.map((strategy) => (
            strategy?.entitlements?.strategy_logic === true
              && strategy?.entitlements?.execution_parameters === true
              ? strategy
              : stripProContent(strategy)
          ));
          fetchedCatalog = safeCatalog;
          setStrategies(safeCatalog);
          catalogSymbolRef.current = symbol;
          catalogApplied = true;
          const selected = safeCatalog.find((strategy) => strategy.id === selectedStrategyRef.current) || safeCatalog[0];
          if (selected?.timeframe) setTimeframe(selected.timeframe.toLowerCase());
        }
      } catch (error) {
        catalogApplied = false;
      }
    }
    if (replaceCatalog && isCurrentCatalog() && !catalogApplied && (catalogSymbolRef.current !== symbol || catalogAuthorizationFailed)) {
      // A matching 401/403 must never leave the previous Pro snapshot visible.
      const fallbackCatalog = stripLiveState(symbol === 'ETHUSDT' ? strategiesDataEth : strategiesData);
      setStrategies(fallbackCatalog);
      catalogSymbolRef.current = symbol;
    }

    const signalsAvailable = signalsResult.status === 'fulfilled' && Boolean(signalsResult.value?.ok);
    const signalsAuthorizationFailed = signalsResult.status === 'fulfilled'
      && [401, 403].includes(signalsResult.value?.status);
    if (isCurrentRefresh()) {
      setStatus((prev) => ({ ...prev, signals_available: signalsAvailable }));
      if (signalsAuthorizationFailed) replaceActiveSignals([]);
    }

    if (floorResult.status === 'fulfilled' && floorResult.value?.ok && isCurrentRefresh()) {
      try {
        const floorData = await floorResult.value.json();
        if (isCurrentRefresh() && floorData && typeof floorData === 'object') {
          setFloor(floorData);
        }
      } catch {
        // Preserve the safe current floor snapshot when the response is malformed.
      }
    } else if (
      isCurrentRefresh()
      && floorResult.status === 'fulfilled'
      && [401, 403].includes(floorResult.value?.status)
    ) {
      setFloor(DEFAULT_FLOOR_STATE);
    }

    if (signalsAvailable && isCurrentRefresh()) {
      const data = await signalsResult.value.json();
      if (isCurrentRefresh() && Array.isArray(data?.strategies)) {
        const price = data.current_price || (symbol === 'ETHUSDT' ? data.current_eth_price : data.current_btc_price);
        const hasProTelemetry = data?.entitlements?.execution_parameters === true;
        const nextSignals = hasProTelemetry
          ? data.strategies
            .filter((strategy) => (
              (strategy.position_status === 'IN_POSITION' || strategy.position_status === 'OPEN')
              && strategy.entry_price !== undefined
              && strategy.entry_price !== null
            ))
            .map((strategy) => ({
              id: `${symbol}-${strategy.strategy_id}`,
              asset: symbol,
              strategy_id: strategy.strategy_id,
              strategy_name: strategy.name,
              timeframe: strategy.timeframe,
              direction: strategy.direction,
              action: strategy.direction === 'LONG' ? 'BUY' : 'SELL',
              entry_price: strategy.entry_price,
              entry_time: strategy.entry_time,
              current_price: price,
              floating_pnl_pct: strategy.floating_pnl_pct ?? null,
              stop_loss: strategy.stop_loss,
              be_active: strategy.be_active,
              partial_taken: strategy.partial_taken,
              partial_exit_price: strategy.partial_exit_price,
              take_profit: strategy.take_profit,
              timestamp: strategy.entry_time,
              status: 'IN_POSITION',
            }))
          : [];

        replaceActiveSignals([
          ...activeSignalsRef.current.filter((signal) => signal.asset !== symbol),
          ...nextSignals,
        ]);
      }
    }
  };

  useEffect(() => {
    authBoundaryRef.current = authBoundaryKey;
    liveRefreshIdRef.current += 1;
    catalogRefreshIdRef.current += 1;

    const symbol = selectedAssetRef.current;
    setStrategies(stripLiveState(symbol === 'ETHUSDT' ? strategiesDataEth : strategiesData));
    catalogSymbolRef.current = symbol;
    setFloor(DEFAULT_FLOOR_STATE);
    replaceActiveSignals([]);
    setLiveKline(null);
    setToasts([]);
    setIsPushSettingsOpen(false);
    // A new identity must never see the previous identity's algo activity.
    signalFeedRequestRef.current += 1;
    knownSignalKeysRef.current = null;
    setSignalFeed(EMPTY_SIGNAL_FEED);
    setLiveSignalEvents([]);
    setSignalFeedState('loading');

    if (isAuthenticated) {
      refreshLiveState(symbol);
      refreshSignalFeed();
    }
  }, [authBoundaryKey, isAuthenticated]);

  // 1. Fetch initial platform data with automatic fallbacks
  useEffect(() => {
    // Status
    fetch(`${API_BASE}/api/status`)
      .then((r) => r.json())
      .then((data) => {
        setStatus(data);
        if (data.latest_btc_price && selectedAssetRef.current === 'BTCUSDT') {
          setTicker((prev) => ({ ...prev, symbol: 'BTCUSDT', price: data.latest_btc_price }));
        } else if (data.latest_eth_price && selectedAssetRef.current === 'ETHUSDT') {
          setTicker((prev) => ({ ...prev, symbol: 'ETHUSDT', price: data.latest_eth_price }));
        }
        if (data.tickers) {
          setTickersMap((prev) => ({ ...prev, ...data.tickers }));
        }
      })
      .catch(() => {
        // Edge mode: direct stream active
      });

    // Ticker
    const curAsset = selectedAssetRef.current;
    fetch(`${API_BASE}/api/ticker?symbol=${curAsset}`)
      .then((r) => {
        const ct = r.headers.get('content-type') || '';
        if (r.ok && ct.includes('application/json')) return r.json();
        throw new Error('Not JSON');
      })
      .then((data) => {
        if (data && data.price && (data.symbol === selectedAssetRef.current || !data.symbol)) {
          setTicker(data);
          setTickersMap((prev) => ({ ...prev, [data.symbol || curAsset]: data }));
        }
      })
      .catch(() => {
        // Direct Bybit public ticker fallback (accessible worldwide)
        fetch(`https://api.bybit.com/v5/market/tickers?category=spot&symbol=${curAsset}`)
          .then((r) => r.json())
          .then((data) => {
            const item = data?.result?.list?.[0];
            if (item) {
              const curPrice = parseFloat(item.lastPrice);
              const prevPrice = parseFloat(item.prevPrice24h || item.lastPrice);
              const changePct = prevPrice > 0 ? ((curPrice - prevPrice) / prevPrice) * 100 : 0;
              const tData = {
                symbol: curAsset,
                price: curPrice,
                change_24h_pct: changePct,
                high_24h: parseFloat(item.highPrice24h || curPrice),
                low_24h: parseFloat(item.lowPrice24h || curPrice),
                volume_24h: parseFloat(item.volume24h || 0),
              };
              setTicker(tData);
              setTickersMap((prev) => ({ ...prev, [curAsset]: tData }));
            }
          })
          .catch(() => {});
      });

    // Floor state for market regime and sessions
    const authHeaders = authTokenRef.current
      ? { Authorization: `Bearer ${authTokenRef.current}` }
      : undefined;
    fetch(`${API_BASE}/api/floor`, { headers: authHeaders })
      .then((r) => {
        const ct = r.headers.get('content-type') || '';
        if (r.ok && ct.includes('application/json')) return r.json();
        throw new Error('Not JSON');
      })
      .then((data) => {
        if (data && (data.market_regime || data.session)) setFloor(data);
      })
      .catch(() => {});

    refreshLiveState(selectedAssetRef.current);

    // Periodic ticker sync: only query edge /api/ticker as fallback if no live WebSocket tick in the last 4s
    const tickerPollInterval = setInterval(() => {
      if (Date.now() - lastWsTickTimeRef.current < 4000) {
        return; // WebSocket is actively streaming real-time ticks
      }
      const curAsset = selectedAssetRef.current;
      fetch(`${API_BASE}/api/ticker?symbol=${curAsset}`)
        .then((r) => r.json())
        .then((data) => {
          if (data && data.price && typeof data.price === 'number') {
            // Defensive guard: reject mismatched ticker
            if (data.symbol && data.symbol !== curAsset) return;
            if (curAsset === 'ETHUSDT' && data.price > 20000) return;
            if (curAsset === 'BTCUSDT' && data.price < 20000) return;

            setTicker((prev) => {
              if (prev.price !== data.price) return { ...prev, ...data, symbol: curAsset };
              return prev;
            });
            setTickersMap((prev) => ({ ...prev, [curAsset]: { ...data, symbol: curAsset } }));
          }
        })
        .catch(() => {});
    }, 3000);

    // Periodic authoritative signal sync repairs missed WebSocket events and
    // keeps the UI aligned with backend state after reconnects or tab sleep.
    const liveStateSyncInterval = setInterval(() => {
      refreshLiveState(selectedAssetRef.current, false);
    }, 15000);

    // Near-real-time fallback for algo activity: live events arrive over the
    // WebSocket at candle close; this poll repairs anything a sleeping tab or
    // dropped socket missed.
    refreshSignalFeed();
    const signalFeedInterval = setInterval(refreshSignalFeed, SIGNAL_FEED_POLL_MS);
    refreshRadar();
    const radarInterval = setInterval(refreshRadar, RADAR_POLL_MS);

    return () => {
      clearInterval(tickerPollInterval);
      clearInterval(liveStateSyncInterval);
      clearInterval(signalFeedInterval);
      clearInterval(radarInterval);
    };
  }, []);

  // 2. Establish WebSocket connection to backend or fallback to Binance Direct
  useEffect(() => {
    let reconnectTimeout = null;
    let fallbackTimeout = null;

    function connectDirectBybit() {
      try {
        const bybitWs = new WebSocket('wss://stream.bybit.com/v5/public/spot');
        bybitWs.onopen = () => {
          bybitWs.send(JSON.stringify({ op: 'subscribe', args: ['tickers.BTCUSDT', 'tickers.ETHUSDT'] }));
          setStatus((prev) => ({ ...prev, binance_ws_connected: true, ticker_status: 'BYBIT_LIVE' }));
        };
        bybitWs.onmessage = (event) => {
          try {
            const msg = JSON.parse(event.data);
            if (msg.topic && msg.topic.startsWith('tickers.') && msg.data) {
              const sym = msg.topic.includes('ETH') ? 'ETHUSDT' : 'BTCUSDT';
              const d = msg.data;
              const curPrice = parseFloat(d.lastPrice);
              const prevPrice = parseFloat(d.prevPrice24h || d.lastPrice);
              const changePct = prevPrice > 0 ? ((curPrice - prevPrice) / prevPrice) * 100 : 0;
              const tData = {
                symbol: sym,
                price: curPrice,
                change_24h_pct: changePct,
                high_24h: parseFloat(d.highPrice24h || curPrice),
                low_24h: parseFloat(d.lowPrice24h || curPrice),
                volume_24h: parseFloat(d.volume24h || 0),
              };
              setTickersMap((prev) => ({ ...prev, [sym]: tData }));
              if (sym === selectedAssetRef.current) {
                lastWsTickTimeRef.current = Date.now();
                setTicker(tData);
              }
            }
          } catch (e) {}
        };
      } catch (e) {}
    }

    function connectDirectBinance() {
      if (directBinanceWsRef.current) return;
      try {
        const binanceWs = new WebSocket('wss://stream.binance.com:9443/stream?streams=btcusdt@ticker/ethusdt@ticker');
        directBinanceWsRef.current = binanceWs;

        binanceWs.onopen = () => {
          setStatus((prev) => ({ ...prev, binance_ws_connected: true, ticker_status: 'DIRECT_LIVE' }));
        };

        binanceWs.onmessage = (event) => {
          try {
            const parsed = JSON.parse(event.data);
            const stream = parsed.stream || '';
            const data = parsed.data || parsed;
            if (data.c) {
              const sym = stream.startsWith('eth') || data.s === 'ETHUSDT' ? 'ETHUSDT' : 'BTCUSDT';
              const curPrice = parseFloat(data.c);
              const openPrice = parseFloat(data.o || data.c);
              const changePct = openPrice > 0 ? ((curPrice - openPrice) / openPrice) * 100 : 0;
              const tData = {
                symbol: sym,
                price: curPrice,
                change_24h_pct: changePct,
                high_24h: parseFloat(data.h || curPrice),
                low_24h: parseFloat(data.l || curPrice),
                volume_24h: parseFloat(data.v || 0),
              };
              setTickersMap((prev) => ({ ...prev, [sym]: tData }));
              if (sym === selectedAssetRef.current) {
                lastWsTickTimeRef.current = Date.now();
                setTicker(tData);
              }
            }
          } catch (e) {}
        };

        binanceWs.onerror = () => {
          connectDirectBybit();
        };
        binanceWs.onclose = () => {
          connectDirectBybit();
        };
      } catch (e) {
        connectDirectBybit();
      }
    }

    function connectBackend() {
      const wsUrl = getWsUrl();
      const ws = new WebSocket(wsUrl);
      wsRef.current = ws;

      // If backend WS does not establish within 2.5s, activate direct Binance stream
      fallbackTimeout = setTimeout(() => {
        if (ws.readyState !== WebSocket.OPEN) {
          connectDirectBinance();
        }
      }, 2500);

      ws.onopen = () => {
        if (fallbackTimeout) clearTimeout(fallbackTimeout);
        if (directBinanceWsRef.current) {
          directBinanceWsRef.current.close();
          directBinanceWsRef.current = null;
        }
        setStatus((prev) => ({ ...prev, binance_ws_connected: true }));
        // Reconcile state after every reconnect in case a signal event was
        // emitted while this browser was offline.
        refreshLiveState(selectedAssetRef.current, true);
        refreshSignalFeed();
      };

      ws.onmessage = (event) => {
        try {
          const msg = JSON.parse(event.data);
          if (msg.type === 'TICKER') {
            const sym = msg.symbol || msg.data?.symbol || 'BTCUSDT';
            if (msg.data) {
              setTickersMap((prev) => ({ ...prev, [sym]: msg.data }));
            }
            if (sym === selectedAssetRef.current) {
              lastWsTickTimeRef.current = Date.now();
              setTicker(msg.data);
            }
          } else if (msg.type === 'SNAPSHOT') {
            if (msg.tickers) {
              setTickersMap((prev) => ({ ...prev, ...msg.tickers }));
              const curSym = selectedAssetRef.current;
              if (msg.tickers[curSym] && msg.tickers[curSym].price) {
                lastWsTickTimeRef.current = Date.now();
                setTicker(msg.tickers[curSym]);
              }
            } else if (msg.ticker && msg.ticker.price && selectedAssetRef.current === 'BTCUSDT') {
              lastWsTickTimeRef.current = Date.now();
              setTicker(msg.ticker);
            }
            if (msg.binance_connected !== undefined) {
              setStatus((prev) => ({ ...prev, binance_ws_connected: msg.binance_connected }));
            }
          } else if (msg.type === 'STATUS') {
            setStatus((prev) => ({
              ...prev,
              binance_ws_connected: msg.binance_connected,
              ticker_status: msg.status,
            }));
          } else if (msg.type === 'FLOOR_UPDATE') {
            setFloor(msg.floor);
          } else if (msg.type === 'KLINE') {
            if (msg.symbol === selectedAssetRef.current && msg.candle) {
              setLiveKline({ ...msg, asset: msg.symbol });
            }
          } else if (msg.type === 'RADAR_EVENT') {
            refreshRadar();
          } else if (msg.type === 'SIGNAL_ACTIVITY') {
            // Content-free ping: an algo just switched on/off. Pull the
            // authorized feed now instead of waiting for the next poll.
            refreshSignalFeed();
            setTimeout(() => refreshOrdersRef.current(), 6000); // the orders follow the signal
            refreshRadar();
            refreshLiveState(selectedAssetRef.current, false);
          } else if (SIGNAL_EVENT_TYPES.has(msg.type)) {
            // Simulated pixel-floor tickets are demos, not engine positions.
            if (msg.simulated) return;
            const event = eventFromWsMessage(msg);
            pushLiveSignalEvent(event);
            refreshSignalFeed();
            setTimeout(() => refreshOrdersRef.current(), 6000);
            const asset = event?.asset || msg.asset || 'BTCUSDT';
            if (asset === selectedAssetRef.current) {
              refreshLiveState(asset, msg.type === 'NEW_SIGNAL' || msg.type === 'SIGNAL_EXIT');
            }
            // Banners are raised from the feed refresh (announceSignalEvents).
          }
        } catch (err) {
          console.error('Error handling WS message:', err);
        }
      };

      ws.onclose = () => {
        connectDirectBinance();
        reconnectTimeout = setTimeout(connectBackend, 8000);
      };

      ws.onerror = () => {
        ws.close();
      };
    }

    connectBackend();

    return () => {
      if (reconnectTimeout) clearTimeout(reconnectTimeout);
      if (fallbackTimeout) clearTimeout(fallbackTimeout);
      if (wsRef.current) wsRef.current.close();
      if (directBinanceWsRef.current) directBinanceWsRef.current.close();
    };
  }, []);

  // 1-Click Asset Switcher (BTC / ETH)
  const handleSelectAsset = (newAsset) => {
    if (newAsset === selectedAsset) return;
    playRetroSound('select');
    setSelectedAsset(newAsset);
    selectedAssetRef.current = newAsset;
    replaceActiveSignals([]);

    // Instantly update active ticker from map to eliminate lag or set clean baseline
    if (tickersMap[newAsset] && tickersMap[newAsset].price > 0) {
      setTicker(tickersMap[newAsset]);
    } else {
      const fallbackTicker = {
        symbol: newAsset,
        price: newAsset === 'ETHUSDT' ? 2645.20 : 77379.6,
        change_24h_pct: 0.0,
        high_24h: newAsset === 'ETHUSDT' ? 2850.0 : 79890.0,
        low_24h: newAsset === 'ETHUSDT' ? 2600.0 : 76046.58,
        volume_24h: newAsset === 'ETHUSDT' ? 84520.10 : 18905.45,
      };
      setTicker(fallbackTicker);
      setTickersMap((prev) => ({ ...prev, [newAsset]: fallbackTicker }));
    }

    refreshLiveState(newAsset);

    // Fetch latest ticker for this asset
    fetch(`${API_BASE}/api/ticker?symbol=${newAsset}`)
      .then((r) => r.json())
      .then((t) => {
        if (t && t.price && t.price > 0 && selectedAssetRef.current === newAsset) {
          if (t.symbol && t.symbol !== newAsset) return;
          if (newAsset === 'ETHUSDT' && t.price > 20000) return;
          if (newAsset === 'BTCUSDT' && t.price < 20000) return;
          setTicker({ ...t, symbol: newAsset });
          setTickersMap((prev) => ({ ...prev, [newAsset]: { ...t, symbol: newAsset } }));
        }
      })
      .catch(() => {
        // Fallback to Bybit public spot REST ticker
        fetch(`https://api.bybit.com/v5/market/tickers?category=spot&symbol=${newAsset}`)
          .then((r) => r.json())
          .then((data) => {
            const item = data?.result?.list?.[0];
            if (item && selectedAssetRef.current === newAsset) {
              const curPrice = parseFloat(item.lastPrice);
              const prevPrice = parseFloat(item.prevPrice24h || item.lastPrice);
              const changePct = prevPrice > 0 ? ((curPrice - prevPrice) / prevPrice) * 100 : 0;
              const tData = {
                symbol: newAsset,
                price: curPrice,
                change_24h_pct: changePct,
                high_24h: parseFloat(item.highPrice24h || curPrice),
                low_24h: parseFloat(item.lowPrice24h || curPrice),
                volume_24h: parseFloat(item.volume24h || 0),
              };
              setTicker(tData);
              setTickersMap((prev) => ({ ...prev, [newAsset]: tData }));
            }
          })
          .catch(() => {});
      });
  };

  // Switch strategy AND automatically adapt chart timeframe and live ticket
  const handleSelectStrategy = (stratId) => {
    setSelectedStrategyId(stratId);
    if (typeof window !== 'undefined' && window.location.pathname.startsWith('/app')) {
      const newUrl = `/app?strategy=${encodeURIComponent(stratId)}`;
      window.history.replaceState({ viewMode: 'dashboard', strategyId: stratId }, '', newUrl);
    }
    const strat = strategies.find((s) => s.id === stratId);
    if (strat?.timeframe) {
      setTimeframe(strat.timeframe.toLowerCase());
    }
    const authHeaders = authTokenRef.current
      ? { Authorization: `Bearer ${authTokenRef.current}` }
      : undefined;
    fetch(`${API_BASE}/api/signals/ticket?strategy_id=${stratId}&symbol=${selectedAssetRef.current}`, {
      headers: authHeaders,
    })
      .then((r) => r.json())
      .then((ticket) => {
        if (ticket) {
          setFloor((prev) => ({ ...prev, signal_ticket: ticket }));
        }
      })
      .catch(() => {});
  };

  // Open strategy detail modal
  const handleOpenDetail = (stratId) => {
    setDetailStrategyId(stratId);
    setIsDetailOpen(true);
  };

  // Header search: select the algo (chart, ticket) and open its detail view.
  const handleOpenAlgoFromSearch = (stratId) => {
    if (!stratId) return;
    selectedStrategyRef.current = stratId;
    handleSelectStrategy(stratId);
    handleOpenDetail(stratId);
  };

  // Focus an algo from the notification bell, switching asset when needed.
  const handleFocusAlgo = (strategyId, asset) => {
    if (!strategyId) return;
    selectedStrategyRef.current = strategyId;
    if (asset && asset !== selectedAssetRef.current) {
      setSelectedStrategyId(strategyId);
      const algoTimeframe = findAlgo(strategyId)?.timeframe;
      if (algoTimeframe) setTimeframe(algoTimeframe.toLowerCase());
      handleSelectAsset(asset);
    } else {
      handleSelectStrategy(strategyId);
    }
  };

  // Open what a notification points at: an algo on its coin, or a page.
  const openAppLinkRef = useRef(() => {});
  openAppLinkRef.current = (path) => {
    if (!isAuthenticated) { openAuthModal(path); return; }
    const { strategy, asset, view } = parseAppLink(path);
    if (viewMode !== 'dashboard') handleEnterDashboard();
    setIsPushSettingsOpen(false);
    setIsDetailOpen(false);
    if (view) setActiveView(view);
    else if (strategy && isKnownAlgo(strategy)) {
      setActiveView((current) => (current === 'all' ? current : 'chart'));
      handleFocusAlgo(strategy, asset);
    }
    window.scrollTo({ top: 0, behavior: 'smooth' });
  };
  useEffect(() => onWorkerMessage((msg) => {
    if (msg.type === 'quentra:open') openAppLinkRef.current(msg.path);
    else if (msg.type === 'quentra:push' && msg.kind === 'automation') refreshOrdersRef.current();
  }), []);

  // Synchronize top header label with chart's latest candle close if no live WS ticks have arrived recently
  const handlePriceSyncFromChart = (chartPrice, chartSymbol) => {
    if (!chartPrice || typeof chartPrice !== 'number') return;
    if (chartSymbol && chartSymbol !== selectedAssetRef.current) return;
    if (Date.now() - lastWsTickTimeRef.current > 4000) {
      setTicker((prev) => {
        if (!prev.price || Math.abs(prev.price - chartPrice) > 0.01) {
          return { ...prev, symbol: chartSymbol || selectedAssetRef.current, price: chartPrice };
        }
        return prev;
      });
    }
  };

  const handleEnterDashboard = (stratIdOrTarget = null) => {
    let stratId = null;
    if (typeof stratIdOrTarget === 'string') {
      if (stratIdOrTarget.includes('strategy=')) {
        const match = stratIdOrTarget.match(/strategy=([^&]+)/);
        if (match) stratId = decodeURIComponent(match[1]);
      } else if (!stratIdOrTarget.startsWith('/')) {
        stratId = stratIdOrTarget;
      }
    }
    const targetStrat = stratId || selectedStrategyId;
    if (stratId) {
      setSelectedStrategyId(stratId);
    }
    const query = stratId ? `?strategy=${encodeURIComponent(stratId)}` : '';
    const newUrl = `/app${query}`;
    if (typeof window !== 'undefined' && (window.location.pathname !== '/app' || window.location.search !== query)) {
      window.history.pushState({ viewMode: 'dashboard', strategyId: targetStrat }, '', newUrl);
    }
    document.title = 'Quentra Pro · Quantitative Trading Terminal';
    setViewMode('dashboard');
    window.scrollTo({ top: 0, behavior: 'smooth' });
  };

  const handleGoToLanding = () => {
    playRetroSound('select');
    if (typeof window !== 'undefined' && window.location.pathname !== '/') {
      window.history.pushState({ viewMode: 'landing' }, '', '/');
    }
    document.title = 'Quentra Pro · Quantitative Algorithmic Platform';
    setViewMode('landing');
    window.scrollTo({ top: 0, behavior: 'smooth' });
  };

  // Loading state when user directly loads /app while session is validating
  if (viewMode === 'dashboard' && isLoading) {
    return (
      <div className="min-h-screen bg-apple-canvas flex flex-col items-center justify-center text-apple-text">
        <div className="flex flex-col items-center gap-4">
          <div className="w-10 h-10 rounded-2xl bg-apple-blue/15 border border-apple-blue/30 flex items-center justify-center animate-pulse">
            <span className="text-apple-blue font-bold text-sm">Q</span>
          </div>
          <div className="flex items-center gap-2 text-xs text-apple-muted font-medium">
            <span className="w-2 h-2 rounded-full bg-apple-blue animate-ping" />
            <span>Checking your session…</span>
          </div>
        </div>
      </div>
    );
  }

  if (viewMode === 'not-found') {
    return <NotFoundPage onGoHome={handleGoToLanding} />;
  }

  if (viewMode === 'landing') {
    return (
      <>
        <LandingPage
          ticker={ticker}
          status={status}
          floor={floor}
          theme={theme}
          onToggleTheme={toggleTheme}
          onEnterDashboard={handleEnterDashboard}
        />
        <AuthModal onSuccess={(target) => handleEnterDashboard(target)} />
      </>
    );
  }

  const activeStrategyObj = strategies.find((s) => s.id === selectedStrategyId) || strategies[0];

  return (
    <div className="min-h-screen min-w-0 overflow-x-hidden bg-apple-canvas text-apple-text flex flex-col font-sans selection:bg-apple-blue selection:text-white transition-colors duration-200">
      
      {/* Top Navigation Bar */}
      <Header
        ticker={ticker}
        status={status}
        floor={floor}
        theme={theme}
        onToggleTheme={toggleTheme}
        signalCenter={{
          activeAlgos: signalFeed.active,
          standbyAlgos: signalFeed.standby,
          events: signalEvents,
          unreadCount: unreadSignalCount,
          feedState: signalFeedState,
          lastUpdated: signalFeedUpdatedAt,
          tickersMap,
          onFocusAlgo: handleFocusAlgo,
          nearEntries: nearEntryGroups,
          onOpen: markSignalsSeen,
          onClear: clearSignalEvents,
          orders: orderActivity,
          unreadOrders: unreadOrderCount,
          onOpenOrder: () => { setActiveView('portfolio'); window.scrollTo({ top: 0, behavior: 'smooth' }); },
          onOpenSettings: user?.address || user?.provider === 'email' ? () => setIsPushSettingsOpen(true) : undefined,
        }}
        onGoToLanding={handleGoToLanding}
        selectedAsset={selectedAsset}
        onSelectAsset={handleSelectAsset}
        strategies={strategies}
        selectedStrategyId={selectedStrategyId}
        onOpenAlgo={handleOpenAlgoFromSearch}
      />

      <ToastStack toasts={toasts} onClose={closeToast} onOpen={(toast) => toast.path && openAppLinkRef.current(toast.path)} />
      {isPushSettingsOpen && <NotificationSettings onClose={() => setIsPushSettingsOpen(false)} />}

      {/* Main Container */}
      <main className="flex-1 min-w-0 max-w-[1500px] mx-auto w-full px-3 sm:px-6 py-4 sm:py-6 space-y-5 sm:space-y-7">
        
        {/* Apple Segmented View Switcher */}
        <div className="flex items-center justify-between gap-3 flex-wrap pb-1">
          <div className="apple-segmented-container max-sm:!grid-cols-4 w-full sm:w-auto overflow-x-auto no-scrollbar">
            <button
              onClick={() => {
                playRetroSound('select');
                setActiveView('all');
              }}
              className={`apple-segmented-item flex-1 sm:flex-none justify-center ${activeView === 'all' ? 'active' : ''}`}
            >
              <Grid className="w-3.5 h-3.5 shrink-0 max-[359px]:hidden" />
              <span className="sm:hidden">Home</span>
              <span className="hidden sm:inline">Full Platform</span>
            </button>
            <button
              onClick={() => {
                playRetroSound('select');
                setActiveView('altseason');
              }}
              className={`apple-segmented-item flex-1 sm:flex-none justify-center ${activeView === 'altseason' ? 'active' : ''}`}
            >
              <Orbit className="w-3.5 h-3.5 shrink-0 max-[359px]:hidden" />
              <span className="sm:hidden">Alts</span>
              <span className="hidden sm:inline">Altseason</span>
            </button>
            <button
              onClick={() => {
                playRetroSound('select');
                setActiveView('chart');
              }}
              className={`apple-segmented-item flex-1 sm:flex-none justify-center ${activeView === 'chart' ? 'active' : ''}`}
            >
              <BarChart3 className="w-3.5 h-3.5 shrink-0 max-[359px]:hidden" />
              <span className="sm:hidden">Chart</span>
              <span className="hidden sm:inline">Execution Chart</span>
            </button>
            <button
              onClick={() => {
                playRetroSound('select');
                setActiveView('catalog');
              }}
              className={`apple-segmented-item flex-1 sm:flex-none justify-center ${activeView === 'catalog' ? 'active' : ''}`}
            >
              <Compass className="w-3.5 h-3.5 shrink-0 max-[359px]:hidden" />
              <span className="sm:hidden">Algos</span>
              <span className="hidden sm:inline">Strategy Directory</span>
            </button>
            <button
              onClick={() => {
                playRetroSound('select');
                setActiveView('risk');
              }}
              className={`apple-segmented-item flex-1 sm:flex-none justify-center ${activeView === 'risk' ? 'active' : ''}`}
            >
              <ShieldCheck className="w-3.5 h-3.5 shrink-0 max-[359px]:hidden" />
              <span className="sm:hidden">Risk</span>
              <span className="hidden sm:inline">Risk Gate</span>
            </button>
            <button
              onClick={() => {
                playRetroSound('select');
                setActiveView('portfolio');
              }}
              className={`apple-segmented-item flex-1 sm:flex-none justify-center ${activeView === 'portfolio' ? 'active' : ''}`}
            >
              <Wallet className="w-3.5 h-3.5 shrink-0 max-[359px]:hidden" />
              <span>Portfolio</span>
            </button>
            <button
              onClick={() => {
                playRetroSound('select');
                setActiveView('markets');
              }}
              className={`apple-segmented-item flex-1 sm:flex-none justify-center ${activeView === 'markets' ? 'active' : ''}`}
            >
              <CandlestickChart className="w-3.5 h-3.5 shrink-0 max-[359px]:hidden" />
              <span>Markets</span>
            </button>
            <button
              onClick={() => {
                playRetroSound('select');
                setActiveView('screener');
              }}
              className={`apple-segmented-item flex-1 sm:flex-none justify-center ${activeView === 'screener' ? 'active' : ''}`}
            >
              <ListFilter className="w-3.5 h-3.5 shrink-0 max-[359px]:hidden" />
              <span>Screener</span>
            </button>
          </div>

          <div className={`text-xs text-apple-dim hidden ${['markets', 'screener'].includes(activeView) ? '' : 'sm:block'}`}>
            Ground truth {selectedAsset === 'ETHUSDT' ? 'ETH' : 'BTC'} backtest data: 2020-2026
          </div>
        </div>

        {/* Section 1: Quantitative Strategy Selector Strip */}
        {(activeView === 'all' || activeView === 'chart') && (
          <section>
            <StrategyRibbon
              strategies={strategies}
              selectedStrategyId={selectedStrategyId}
              onSelectStrategy={handleSelectStrategy}
              onOpenDetail={handleOpenDetail}
              currentBtcPrice={ticker.price}
              floor={floor}
              showDetailsCard={false}
              selectedAsset={selectedAsset}
            />
          </section>
        )}

        {/* Signal Radar: proximity to entry / exit for every algo */}
        {(activeView === 'all' || activeView === 'chart') && (
          <section className="relative z-20">
            <SignalRadar
              radar={radarData}
              radarState={radarState}
              selectedAsset={selectedAsset}
              settings={radarSettings}
              onSettingsChange={updateRadarSettings}
              onFocusAlgo={handleFocusAlgo}
            />
          </section>
        )}

        {/* Section 2: Interactive Candlestick Chart with Strategy Markers Overlay */}
        {(activeView === 'all' || activeView === 'chart') && (
          <section>
            <TradingChart
              timeframe={timeframe}
              onTimeframeChange={(tf) => setTimeframe(tf)}
              activeStrategy={activeStrategyObj}
              liveTicker={ticker}
              theme={theme}
              floor={floor}
              onPriceSync={handlePriceSyncFromChart}
              activeSignals={activeSignals}
              symbol={selectedAsset}
              liveKline={liveKline}
              radarRow={[
                ...(radarData?.assets?.[selectedAsset]?.entries || []),
                ...(radarData?.assets?.[selectedAsset]?.exits || []),
              ].find((row) => row.strategy_id === selectedStrategyId) || null}
            />
          </section>
        )}

        {/* Section 3: Selected Strategy Parameter Matrix & Execution Targets */}
        {(activeView === 'all' || activeView === 'chart') && (
          <section>
            <StrategyDetailCard
              activeStrat={activeStrategyObj}
              currentBtcPrice={ticker.price}
              activeSignals={activeSignals}
              floor={floor}
              onOpenDetail={handleOpenDetail}
              selectedAsset={selectedAsset}
            />
          </section>
        )}

        {/* Section 3: Algo Strategy Explorer & Preference Matcher */}
        {(activeView === 'all' || activeView === 'catalog') && (
          <section>
            <AlgoExplorer
              strategies={strategies}
              selectedStrategyId={selectedStrategyId}
              onSelectStrategy={handleSelectStrategy}
              onOpenDetail={handleOpenDetail}
              selectedAsset={selectedAsset}
            />
          </section>
        )}

        {/* Section 4: Leverage & Liquidation Safety Calculator */}
        {(activeView === 'all' || activeView === 'risk') && (
          <section>
            <RiskCalculator 
              currentBtcPrice={ticker.price}
              strategies={strategies}
              selectedStrategyId={selectedStrategyId}
              onSelectStrategy={handleSelectStrategy}
              selectedAsset={selectedAsset}
            />
          </section>
        )}

        {activeView === 'portfolio' && (
          <section>
            <PortfolioDashboard />
          </section>
        )}

        {activeView === 'markets' && (
          <section>
            <MarketsDashboard symbol={marketSymbol} onSelectSymbol={selectMarket} isDark={theme === 'dark'} />
          </section>
        )}

        {activeView === 'screener' && (
          <section>
            <ScreenerDashboard onOpenCoin={openMarket} />
          </section>
        )}

        {activeView === 'altseason' && (
          <section>
            <AltseasonDashboard />
          </section>
        )}

      </main>

      {/* Modal: Strategy Parameter Matrix & Full Trade Log */}
      <StrategyDetail
        strategyId={detailStrategyId}
        isOpen={isDetailOpen}
        onClose={() => setIsDetailOpen(false)}
        onSelectStrategy={handleSelectStrategy}
        selectedAsset={selectedAsset}
        catalogStrategies={strategies}
      />

      <Footer status={status} />

      {/* Auth Modal for Re-Authentication or Session Expiration */}
      <AuthModal onSuccess={(target) => handleEnterDashboard(target)} />
      <UpgradeModal />

    </div>
  );
}

export default function App() {
  return (
    <AuthProvider>
      <TradingApp />
    </AuthProvider>
  );
}
