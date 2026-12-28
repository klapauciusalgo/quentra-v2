import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  createChart, ColorType, CrosshairMode, CandlestickSeries, HistogramSeries, LineSeries, AreaSeries,
} from 'lightweight-charts';
import { CANDLE_COLORS, PRICE_LINE_COLOR, calculateRsiData, volumeColor } from '../TradingChart';
import { formatUtcPlus7Time, formatUtcPlus7Tick } from '../../utils/chartTime';
import { fmtMarketPrice, movingAverage } from '../../utils/markets';

export const MOVING_AVERAGES = [25, 50, 55, 111];
const MA_COLORS = {
  25: { light: '#0071E3', dark: '#0A84FF' },
  50: { light: '#D97706', dark: '#FFD60A' },
  55: { light: '#8E44AD', dark: '#BF5AF2' },
  111: { light: '#F57C00', dark: '#FF9F0A' },
};
const VIEW = { barSpacing: 7, rightOffset: 10 };
const quiet = { priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false };
const compact = new Intl.NumberFormat('en-US', { notation: 'compact', maximumFractionDigits: 2 });

const themeOptions = (isDark) => {
  const line = (a) => (isDark ? `rgba(255, 255, 255, ${a})` : `rgba(0, 0, 0, ${a})`);
  const cross = { color: isDark ? '#0A84FF' : '#0071E3', width: 1, style: 3, labelBackgroundColor: isDark ? '#3A3C48' : '#4A4A50' };
  return {
    layout: {
      background: { type: ColorType.Solid, color: 'transparent' },
      textColor: isDark ? '#98989F' : '#6E6E73',
      fontFamily: '-apple-system, BlinkMacSystemFont, "SF Pro Text", "Geist", monospace',
      fontSize: 11,
      panes: { separatorColor: line(0.08), separatorHoverColor: line(0.12), enableResize: false },
    },
    grid: { vertLines: { color: line(0.05) }, horzLines: { color: line(0.05) } },
    crosshair: { mode: CrosshairMode.Normal, vertLine: cross, horzLine: cross },
    rightPriceScale: { borderColor: line(0.08), scaleMargins: { top: 0.08, bottom: 0.2 }, minimumWidth: 60 },
    timeScale: { borderColor: line(0.08) },
  };
};

/** Values of the bar under the crosshair, or of the running bar. */
function Legend({ bar, decimals, base }) {
  const tone = !bar ? '' : bar.close >= bar.open ? 'text-apple-green' : 'text-apple-red';
  const item = (label, value, cls = 'text-apple-text') => (
    <span><span className="text-apple-dim">{label} </span><span className={cls}>{value}</span></span>
  );
  return (
    <div className="flex flex-wrap gap-x-3 gap-y-0.5 min-h-[18px] font-mono tabular-nums text-[11px]">
      {bar && (
        <>
          <span className="text-apple-muted">{bar.hovered ? `${formatUtcPlus7Time(bar.time)} WIB` : 'Latest bar'}</span>
          {item('O', fmtMarketPrice(bar.open, decimals))}
          {item('H', fmtMarketPrice(bar.high, decimals))}
          {item('L', fmtMarketPrice(bar.low, decimals))}
          {item('C', fmtMarketPrice(bar.close, decimals), tone)}
          {item('Vol', `${compact.format(bar.volume)} ${base}`)}
          {bar.rsi != null && item('RSI', bar.rsi.toFixed(1))}
        </>
      )}
    </div>
  );
}

/**
 * Candles, volume and RSI in the style of the Execution Chart, for any coin.
 * `viewKey` identifies coin + timeframe: a new one resets the zoom, live updates keep it.
 */
export default function MarketChart({ viewKey, candles, base, decimals, isDark, averages, fitSignal, onNeedOlder, label }) {
  const box = useRef(null);
  const api = useRef(null);
  const [hoverTime, setHoverTime] = useState(null);
  const needOlder = useRef(onNeedOlder);
  needOlder.current = onNeedOlder;
  const rsi = useMemo(() => calculateRsiData(candles), [candles]);

  useEffect(() => {
    const chart = createChart(box.current, {
      autoSize: true,
      localization: { timeFormatter: formatUtcPlus7Time },
      ...themeOptions(false),
      timeScale: { timeVisible: true, secondsVisible: false, tickMarkFormatter: formatUtcPlus7Tick, ...VIEW },
    });
    const candle = chart.addSeries(CandlestickSeries, {});
    const volume = chart.addSeries(HistogramSeries, { priceFormat: { type: 'volume' }, priceScaleId: '', priceLineVisible: false, lastValueVisible: false });
    volume.priceScale().applyOptions({ scaleMargins: { top: 0.82, bottom: 0 } });
    const ma = Object.fromEntries(MOVING_AVERAGES.map((n) => [n, chart.addSeries(LineSeries, { ...quiet, lineWidth: 1.5, visible: false })]));
    const rsiBg = chart.addSeries(AreaSeries, {
      ...quiet, lineVisible: false,
      autoscaleInfoProvider: () => ({ priceRange: { minValue: 0, maxValue: 100 } }),
    }, 1);
    const levels = [30, 50, 70].map((value) => ({ value, series: chart.addSeries(LineSeries, { ...quiet, lineWidth: 1, lineStyle: 2 }, 1) }));
    const rsiMa = chart.addSeries(LineSeries, { ...quiet, color: '#F2C94C', lineWidth: 2, lastValueVisible: true }, 1);
    const rsiLine = chart.addSeries(LineSeries, { ...quiet, lineWidth: 2, lastValueVisible: true, crosshairMarkerVisible: true, crosshairMarkerRadius: 3 }, 1);
    const [main, osc] = chart.panes();
    main.setStretchFactor(0.76);
    osc.setStretchFactor(0.24);
    osc.priceScale('right').applyOptions({ scaleMargins: { top: 0.08, bottom: 0.08 } });

    chart.subscribeCrosshairMove((p) => setHoverTime(p.point && p.time ? p.time : null));
    chart.timeScale().subscribeVisibleLogicalRangeChange((r) => {
      if (r && r.from < 60 && Date.now() > api.current.quietUntil) needOlder.current?.();
    });
    api.current = { chart, candle, volume, ma, rsiBg, levels, rsiMa, rsiLine, drawn: null, quietUntil: 0 };
    return () => { chart.remove(); api.current = null; };
  }, []);

  useEffect(() => {
    const a = api.current, mode = isDark ? 'dark' : 'light';
    a.chart.applyOptions(themeOptions(isDark));
    a.candle.applyOptions({ ...CANDLE_COLORS[mode], priceLineColor: PRICE_LINE_COLOR[mode] });
    MOVING_AVERAGES.forEach((n) => a.ma[n].applyOptions({ color: MA_COLORS[n][mode] }));
    const bg = isDark ? 'rgba(38, 32, 62, 0.46)' : 'rgba(239, 236, 250, 0.92)';
    a.rsiBg.applyOptions({ topColor: bg, bottomColor: bg });
    const guide = isDark ? 'rgba(210, 207, 220, 0.55)' : 'rgba(95, 91, 105, 0.65)';
    a.levels.forEach(({ value, series }) => series.applyOptions({ color: value === 50 ? (isDark ? '#FF5268' : '#A52C44') : guide }));
    a.rsiLine.applyOptions({ color: isDark ? '#F5F5F7' : '#111111' });
    a.drawn = null; // volume colours are per bar
  }, [isDark]);

  useEffect(() => {
    api.current.candle.applyOptions({ priceFormat: { type: 'price', precision: decimals, minMove: 1 / 10 ** decimals } });
  }, [decimals]);

  useEffect(() => {
    const a = api.current, prev = a.drawn, last = candles.at(-1);
    const vol = (c) => ({ time: c.time, value: c.volume, color: volumeColor(c, isDark) });
    const averagesOf = (list) => MOVING_AVERAGES.map((n) => [a.ma[n], averages.has(n) ? movingAverage(list, n) : []]);
    MOVING_AVERAGES.forEach((n) => a.ma[n].applyOptions({ visible: averages.has(n), lastValueVisible: averages.has(n) }));
    const lines = [...averagesOf(candles), [a.rsiLine, rsi.rsi], [a.rsiMa, rsi.ma], [a.rsiBg, rsi.rsi.map((p) => ({ time: p.time, value: 100 }))]];

    // A live tick touches only the last bar; anything else redraws the series.
    const sameHistory = prev && last && prev.viewKey === viewKey && prev.averages === averages && prev.first === candles[0].time
      && (candles.length === prev.length ? last.time === prev.last : candles.length === prev.length + 1 && candles.at(-2).time === prev.last);
    if (sameHistory && candles.length === prev.length && candles.at(-2) === prev.beforeLast) {
      a.candle.update(last);
      a.volume.update(vol(last));
      lines.forEach(([series, data]) => { if (data.length) series.update(data.at(-1)); });
    } else {
      a.candle.setData(candles);
      a.volume.setData(candles.map(vol));
      lines.forEach(([series, data]) => series.setData(data));
      a.levels.forEach(({ value, series }) => series.setData(rsi.rsi.length > 1 ? [rsi.rsi[0], rsi.rsi.at(-1)].map((p) => ({ time: p.time, value })) : []));
    }
    if (last && prev?.viewKey !== viewKey && a.shownKey !== viewKey) {
      a.shownKey = viewKey;
      a.quietUntil = Date.now() + 400;
      a.chart.priceScale('right').applyOptions({ autoScale: true });
      a.chart.timeScale().applyOptions(VIEW);
      a.chart.timeScale().scrollToPosition(VIEW.rightOffset, false);
    }
    a.drawn = last ? { viewKey, averages, first: candles[0].time, last: last.time, beforeLast: candles.at(-2), length: candles.length } : null;
  }, [candles, rsi, viewKey, averages, isDark]);

  useEffect(() => {
    if (!fitSignal) return;
    api.current.quietUntil = Date.now() + 400;
    api.current.chart.priceScale('right').applyOptions({ autoScale: true });
    api.current.chart.timeScale().fitContent();
  }, [fitSignal]);

  const bar = useMemo(() => {
    const hovered = hoverTime != null && candles.find((c) => c.time === hoverTime);
    const c = hovered || candles.at(-1);
    if (!c) return null;
    const i = rsi.rsi.length - (candles.length - candles.indexOf(c));
    return { ...c, hovered: Boolean(hovered), rsi: rsi.rsi[i]?.value ?? null };
  }, [hoverTime, candles, rsi]);

  return (
    <div className="flex flex-col flex-1 min-h-0 gap-2">
      <Legend bar={bar} decimals={decimals} base={base} />
      <div className="relative flex-1 min-h-0">
        <div ref={box} role="img" aria-label={label} className="absolute inset-0" />
        <div aria-hidden="true" className={`absolute left-2 z-[3] pointer-events-none text-[11px] font-semibold text-apple-text ${candles.length > 14 ? '' : 'hidden'}`} style={{ top: 'calc((100% - 28px) * 0.76 + 6px)' }}>
          RSI 14 <span className="ml-1.5" style={{ color: isDark ? '#F2C94C' : '#8A6A00' }}>MA 9</span>
        </div>
      </div>
    </div>
  );
}
