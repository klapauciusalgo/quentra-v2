import React from 'react';
import { changeClass, fmtChange, fmtMarketPrice, fmtVolume } from '../../utils/markets';
import { CoinLogo, Sparkline } from './parts';

function HighlightCard({ title, coin, empty, detail, onOpen }) {
  const box = 'apple-glass rounded-[20px] p-4 text-left min-w-0 w-[204px] shrink-0 snap-start sm:w-auto';
  if (!coin) {
    return (
      <div className={box}>
        <p className="text-[12.5px] font-medium text-apple-muted">{title}</p>
        <p className="mt-3 text-[13px] text-apple-muted">{empty}</p>
      </div>
    );
  }
  return (
    <button type="button" onClick={() => onOpen(coin.symbol)} title={`Open ${coin.base}/USDT chart`}
      className={`${box} block cursor-pointer hover:border-apple-borderHover focus:outline-none focus-visible:ring-2 focus-visible:ring-apple-blue`}>
      <span className="block text-[12.5px] font-medium text-apple-muted">{title}</span>
      <span className="mt-2 flex items-center gap-2.5 min-w-0">
        <CoinLogo base={coin.base} />
        <span className="flex-1 min-w-0 truncate text-[15px] font-semibold text-apple-text">{coin.base}</span>
        <Sparkline values={coin.spark} change={coin.change} width={60} height={26} />
      </span>
      <span className="mt-2 block truncate font-mono text-[18px] font-semibold tabular-nums text-apple-text">{fmtMarketPrice(coin.price, coin.decimals)}</span>
      <span className="mt-0.5 block font-mono text-[12.5px] font-medium tabular-nums">{detail(coin)}</span>
    </button>
  );
}

const change = (c) => <span className={changeClass(c.change)}>{fmtChange(c.change)}</span>;

export default function ScreenerCards({ highlights, rsiPending, onOpen }) {
  const cards = [
    { title: 'Top gainer, 24h', coin: highlights.gainer, empty: 'No coin is up', detail: change },
    { title: 'Top loser, 24h', coin: highlights.loser, empty: 'No coin is down', detail: change },
    { title: 'Most traded, 24h', coin: highlights.traded, empty: 'No volume data', detail: (c) => <span className="text-apple-muted">{fmtVolume(c.volume)} volume</span> },
    { title: 'Lowest RSI, 4H', coin: highlights.rsi, empty: rsiPending ? 'Calculating RSI…' : 'No RSI data', detail: (c) => <span className="text-apple-muted">RSI {c.rsi.toFixed(1)}</span> },
  ];
  return (
    <section aria-label="Highlights">
      {/* Phones: swipe sideways, edge to edge; the vertical padding leaves room for the shadow. */}
      <div className="-mx-3 px-3 -my-5 py-5 flex gap-3 overflow-x-auto no-scrollbar snap-x scroll-px-3 sm:m-0 sm:p-0 sm:grid sm:grid-cols-2 lg:grid-cols-4 sm:gap-3.5 sm:overflow-visible">
        {cards.map((c) => <HighlightCard key={c.title} {...c} onOpen={onOpen} />)}
      </div>
    </section>
  );
}
