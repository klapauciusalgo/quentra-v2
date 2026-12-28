import React, { memo } from 'react';
import { ArrowDown, ArrowUp } from 'lucide-react';
import { changeClass, fmtChange, fmtMarketPrice, fmtVolume } from '../../utils/markets';
import { TODAY_HINT } from '../../utils/dayChange';
import { CoinLogo, Sparkline, StarButton } from './parts';
import { TIMEFRAMES, tfLabel } from './ScreenerConditions';
import { defaultDir, nextSort, rsiZone, sameCoin } from './ScreenerLogic';

const ring = 'focus:outline-none focus-visible:ring-2 focus-visible:ring-apple-blue';
// High and low need a wide screen, the RSI bar 1280 px, the sparkline a laptop; the rest fits from 768 px.
const columns = ({ ema, rsiTf }) => [
  { key: 'base', label: 'Coin', left: true },
  { key: 'price', label: 'Price' },
  { key: 'change', label: 'Today', title: TODAY_HINT },
  { key: 'high', label: '24h high', show: 'hidden min-[1320px]:table-cell' },
  { key: 'low', label: '24h low', show: 'hidden min-[1320px]:table-cell' },
  { key: 'volume', label: '24h volume' },
  { key: 'btc7', label: '7D vs BTC', show: 'hidden lg:table-cell' },
  { key: 'trendScore', label: `Trend, EMA ${ema}`, trend: true },
  { key: 'rsi', label: `RSI 14, ${tfLabel(rsiTf)}`, show: 'max-lg:pr-2.5' },
];
const SPARK_SHOW = 'hidden lg:table-cell';

const sameRow = (a, b) => a.favorite === b.favorite && a.onToggle === b.onToggle && a.onOpen === b.onOpen && sameCoin(a.coin, b.coin);

function RsiGauge({ rsi }) {
  if (rsi == null) return <span className="text-apple-dim"><span aria-hidden="true">—</span><span className="sr-only">Not available</span></span>;
  const zone = rsiZone(rsi);
  return (
    <span className="inline-flex items-center gap-2.5" title={zone || undefined}>
      <span aria-hidden="true" className="relative hidden xl:block w-16 h-1 rounded-full"
        style={{ background: 'linear-gradient(90deg, var(--apple-green) 30%, var(--apple-segmented-bg) 30% 70%, var(--apple-red) 70%)' }}>
        <span className="absolute -top-[3px] w-1 h-2.5 -ml-0.5 rounded-full bg-apple-text"
          style={{ left: `${Math.min(100, Math.max(0, rsi))}%`, boxShadow: '0 0 0 2px var(--apple-surface)' }} />
      </span>
      <span className="w-[5ch] text-right">{rsi.toFixed(1)}</span>
      {zone && <span className="sr-only">{zone}</span>}
    </span>
  );
}

const SIDE = { 1: 'above', '-1': 'below', 0: 'no data' };
const trendText = (sides) => TIMEFRAMES.map((tf, i) => `${tfLabel(tf)} ${SIDE[sides[i]]}`).join(', ');

/** Five timeframes: green triangle up = above the EMA, red triangle down = below, dash = no data. */
function Trend({ trend, small }) {
  if (!trend) return <span className="text-apple-dim"><span aria-hidden="true">—</span><span className="sr-only">Trend not available</span></span>;
  const sides = trend.split(',');
  const size = small ? 9 : 22;
  return (
    <span className={`inline-flex align-middle ${small ? 'gap-0.5' : ''}`} title={small ? undefined : trendText(sides)}>
      {sides.map((s, i) => (
        <svg key={TIMEFRAMES[i]} aria-hidden="true" width={size} height={small ? 9 : 14} viewBox="0 0 10 10" className={s === '1' ? 'text-apple-green' : s === '-1' ? 'text-apple-red' : 'text-apple-dim'}>
          <path fill="currentColor" d={s === '1' ? 'M5 1.2 9.4 8.8H.6Z' : s === '-1' ? 'M5 8.8.6 1.2h8.8Z' : 'M2.5 4.4h5v1.2h-5Z'} />
        </svg>
      ))}
      <span className="sr-only">{trendText(sides)}</span>
    </span>
  );
}

// The name is the keyboard target; its click bubbles to the row, which opens the chart once.
const CoinButton = ({ coin, className = '', children }) => (
  <button type="button" aria-label={`${coin.base}/USDT, open chart`} className={`rounded cursor-pointer text-left ${ring} ${className}`}>{children}</button>
);

const TableRow = memo(function TableRow({ coin, favorite, onToggle, onOpen }) {
  const td = 'px-2.5 xl:px-3 py-2 text-right';
  const price = (v) => fmtMarketPrice(v, coin.decimals);
  return (
    <tr onClick={() => onOpen(coin.symbol)} className="group cursor-pointer border-b border-apple-border last:border-0 hover:bg-black/[0.03] dark:hover:bg-white/[0.04]">
      <td className="w-11 pl-3 py-1"><StarButton symbol={coin.symbol} base={coin.base} active={favorite} onToggle={onToggle} /></td>
      <td className="px-2.5 xl:px-3 py-2">
        <span className="flex items-center gap-2.5 font-sans">
          <CoinLogo base={coin.base} />
          <CoinButton coin={coin} className="text-[14px] font-semibold text-apple-text group-hover:underline decoration-apple-dim underline-offset-4">
            {coin.base}<span className="hidden lg:inline font-normal text-apple-muted">/USDT</span>
          </CoinButton>
        </span>
      </td>
      <td className={`${td} text-apple-text`}>{price(coin.price)}</td>
      <td className={`${td} ${changeClass(coin.change)}`}>{fmtChange(coin.change)}</td>
      <td className={`${td} hidden min-[1320px]:table-cell text-apple-muted`}>{price(coin.high)}</td>
      <td className={`${td} hidden min-[1320px]:table-cell text-apple-muted`}>{price(coin.low)}</td>
      <td className={`${td} text-apple-text`}>{fmtVolume(coin.volume)}</td>
      <td className={`${td} hidden lg:table-cell ${changeClass(coin.btc7)}`}>{coin.btc7 == null ? '—' : fmtChange(coin.btc7).replace(/\d%$/, '%')}</td>
      <td className={td}><Trend trend={coin.trend} /></td>
      <td className={`${td} max-lg:pr-4 text-apple-text`}><RsiGauge rsi={coin.rsiShown} /></td>
      <td className={`${td} ${SPARK_SHOW} !pr-4`}><span className="flex justify-end"><Sparkline values={coin.spark} /></span></td>
    </tr>
  );
}, sameRow);

export function ScreenerTable({ rows, favorites, active, ema, rsiTf, onSort, onToggle, onOpen, hold }) {
  return (
    <table className="w-full border-collapse whitespace-nowrap">
      <caption className="sr-only">USDT pairs on Binance</caption>
      <thead>
        <tr className="border-b border-apple-border">
          <th scope="col" className="w-11"><span className="sr-only">Favorite</span></th>
          {columns({ ema, rsiTf }).map((c) => {
            const on = active?.key === c.key;
            const Arrow = (on ? active.dir : defaultDir(c.key)) === 'asc' ? ArrowUp : ArrowDown;
            const arrow = <Arrow className={`w-3 h-3 shrink-0 ${on ? '' : 'opacity-0 group-hover:opacity-60 group-focus-visible:opacity-60'}`} aria-hidden="true" />;
            return (
              <th key={c.key} scope="col" aria-sort={on ? (active.dir === 'asc' ? 'ascending' : 'descending') : 'none'}
                className={`px-1 xl:px-1.5 py-1 ${c.left ? 'text-left' : 'text-right'} ${c.show || ''}`}>
                <button type="button" title={c.title} onClick={() => onSort(nextSort(active, c.key))}
                  className={`group inline-flex items-center gap-1 h-8 px-1.5 rounded-lg text-[12px] cursor-pointer hover:text-apple-text ${ring} ${on ? 'font-semibold text-apple-text' : 'font-medium text-apple-dim'}`}>
                  {!c.left && arrow}{c.label}{c.left && arrow}
                </button>
                {c.trend && (
                  <span aria-hidden="true" className="flex justify-end px-1.5 pb-1 -mt-1 text-[10px] font-medium text-apple-dim">
                    {TIMEFRAMES.map((tf) => <span key={tf} className="w-[22px] text-center">{tfLabel(tf)}</span>)}
                  </span>
                )}
              </th>
            );
          })}
          <th scope="col" className={`${SPARK_SHOW} px-2.5 pr-4 text-right text-[12px] font-medium text-apple-dim`}>Last 24h</th>
        </tr>
      </thead>
      <tbody {...hold} className="font-mono text-[13px] font-medium tabular-nums">
        {rows.map((c) => <TableRow key={c.symbol} coin={c} favorite={favorites.has(c.symbol)} onToggle={onToggle} onOpen={onOpen} />)}
      </tbody>
    </table>
  );
}

const ListRow = memo(function ListRow({ coin, favorite, onToggle, onOpen }) {
  const zone = rsiZone(coin.rsiShown);
  return (
    <li onClick={() => onOpen(coin.symbol)} className="flex items-center gap-2 min-h-[56px] py-1.5 pl-1 pr-2.5 rounded-xl cursor-pointer active:bg-black/[0.05] dark:active:bg-white/[0.07]">
      <StarButton symbol={coin.symbol} base={coin.base} active={favorite} onToggle={onToggle} className="shrink-0 !w-11 !h-11 -mr-1" />
      <span className="hidden min-[360px]:block"><CoinLogo base={coin.base} /></span>
      <span className="flex-1 min-w-0">
        <CoinButton coin={coin} className="block max-w-full truncate text-[14px] font-semibold text-apple-text">{coin.base}</CoinButton>
        <span className="flex items-center gap-1.5 truncate text-[12px] tabular-nums text-apple-muted">
          <Trend trend={coin.trend} small /> RSI {coin.rsiShown == null ? '—' : coin.rsiShown.toFixed(1)}<span className="hidden min-[360px]:inline">· {fmtVolume(coin.volume)}</span>{zone && <span className="sr-only"> {zone}</span>}
        </span>
      </span>
      <span className="shrink-0 text-right font-mono font-medium tabular-nums">
        <span className="block text-[14px] text-apple-text">{fmtMarketPrice(coin.price, coin.decimals)}</span>
        <span className={`block text-[12px] ${changeClass(coin.change)}`}>{fmtChange(coin.change)}</span>
      </span>
    </li>
  );
}, sameRow);

export function ScreenerList({ rows, favorites, onToggle, onOpen, hold }) {
  return (
    <ul {...hold} aria-label="USDT pairs on Binance" className="px-1.5">
      {rows.map((c) => <ListRow key={c.symbol} coin={c} favorite={favorites.has(c.symbol)} onToggle={onToggle} onOpen={onOpen} />)}
    </ul>
  );
}
