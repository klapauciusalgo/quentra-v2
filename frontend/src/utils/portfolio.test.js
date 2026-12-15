import test from 'node:test';
import assert from 'node:assert/strict';
import {
  fmtUsd, fmtPctSigned, fmtUsdCompact, shiftMonth, monthLabel, calendarWeeks, heatIntensity,
  summarizeDaily, linePoints, drawdowns, demoPortfolio,
} from './portfolio.js';

test('money and percent formatting', () => {
  assert.equal(fmtUsd(48215.4), '$48,215.40');
  assert.equal(fmtUsd(-96.3), '−$96.30');
  assert.equal(fmtUsd(201.17, { sign: true }), '+$201.17');
  assert.equal(fmtUsd(NaN), '—');
  assert.equal(fmtPctSigned(8.834), '+8.83%');
  assert.equal(fmtPctSigned(-0.3, 1), '−0.3%');
  assert.equal(fmtUsdCompact(1234), '+$1.2k');
  assert.equal(fmtUsdCompact(-15400), '−$15k');
  assert.equal(fmtUsdCompact(2.4e6), '+$2.4M');
});

test('month navigation and labels', () => {
  assert.equal(shiftMonth('2026-12', 1), '2027-01');
  assert.equal(shiftMonth('2026-01', -1), '2025-12');
  assert.equal(monthLabel('2026-12'), 'December 2026');
});

test('calendar grid is Monday-first and covers every day', () => {
  const weeks = calendarWeeks('2026-12', [{ date: '2026-12-04', pnl: 120, trades: 2 }]);
  // 1 Dec 2026 is a Tuesday -> one leading blank
  assert.equal(weeks[0][0], null);
  assert.equal(weeks[0][1].date, '2026-12-01');
  assert.ok(weeks.every((w) => w.length === 7));
  const cells = weeks.flat().filter(Boolean);
  assert.equal(cells.length, 31);
  assert.equal(cells.find((c) => c.date === '2026-12-04').pnl, 120);
  assert.equal(cells.find((c) => c.date === '2026-12-05').empty, true);
});

test('daily summary ignores future and inactive days', () => {
  const s = summarizeDaily([
    { date: 'a', pnl: 100, trades: 1 }, { date: 'b', pnl: -40, trades: 2 }, { date: 'c', pnl: 0, trades: 0 },
    { date: 'd', pnl: 500, trades: 1, future: true }, { date: 'e', pnl: 5, trades: 0, funding: 5 },
  ]);
  assert.equal(s.total, 65);
  assert.equal(s.activeDays, 3);
  assert.equal(s.greenDays, 2);
  assert.equal(s.redDays, 1);
  assert.equal(s.best.date, 'a');
  assert.equal(s.worst.date, 'b');
  assert.equal(s.maxAbs, 100);
  assert.equal(heatIntensity(-40, 100), 0.4);
  assert.equal(heatIntensity(0, 100), 0);
});

test('chart helpers', () => {
  assert.equal(linePoints([0, 10], 100, 50, { pt: 0 }), '0.0,50.0 100.0,0.0');
  assert.deepEqual(drawdowns([100, 120, 90, 130]).map((v) => Math.round(v)), [0, 0, -25, 0]);
});

test('demo portfolio follows the report contract and ends at the account value', () => {
  const d = demoPortfolio(new Date(Date.UTC(2026, 11, 6, 12)));
  assert.equal(d.source, 'demo');
  assert.equal(Math.round(d.period.series.at(-1).value * 100) / 100, 48215.4);
  assert.equal(Object.keys(d.daily).length, 12);
  const dec = d.daily['2026-12'];
  assert.equal(dec.days.length, 31);
  assert.ok(dec.days.slice(6).every((x) => x.future && x.trades === 0));
  assert.equal(d.monthly.length, 12);
  assert.equal(d.monthly.at(-1).month, '2026-12');
  for (const p of d.positions) assert.ok(['LONG', 'SHORT'].includes(p.side) && p.liq_distance_pct > 0);
});

test('live report adapter: equity excludes deposits, empty algo fields stay empty', async () => {
  const { fromHyperliquidReport, recentMonths } = await import('./portfolio.js');
  const report = {
    network: 'testnet', as_of: 1000,
    account: { value: 908.76, margin_usage_pct: 0, leverage: 0, unrealized_pnl: 0 },
    period: { name: 'month', start_value: 500, pnl: 20, return_pct: 4, series: [
      { t: 1, value: 500, pnl: 0, btc_pct: 0 }, { t: 2, value: 1520, pnl: 20, btc_pct: -10 }] },
    periods: { allTime: { start_value: 100, series: [{ t: 1, value: 100, pnl: 0, btc_pct: null }] } },
    positions: [], exposure: { long: 0, short: 0 }, monthly: [{ month: '2026-12', return_pct: null }],
    daily: { month: '2026-12', days: [{ date: '2026-12-01', pnl: 5 }], realized: 30, fees: 2.5, funding: -1, closed_trades: 4, winning_trades: 3 },
    activity: [{ time: 400, coin: 'ETH', dir: 'Close Long', side: 'SELL', size: 0.1, price: 2425, fee: 0.12, closed_pnl: 42.9, fills: 1 }],
  };
  const m = fromHyperliquidReport(report, 1000);
  assert.equal(m.source, 'live');
  assert.deepEqual(m.period.series.map((p) => p.value), [500, 520]); // the $1,000 deposit is not a gain
  assert.equal(m.period.series[1].btc_value, 450);
  assert.equal(m.periods.allTime.series[0].btc_value, null);
  assert.equal(m.period.win_rate_pct, 75);
  assert.equal(m.costs.fees, -2.5);
  assert.ok(m.automation.every((a) => !a.enabled && a.pnl_30d === null));
  assert.equal(m.activity[0].kind, 'close');
  assert.match(m.activity[0].title, /Close Long 0.1 ETH @ \$2,425.00/);
  assert.equal(m.daily['2026-12'].days.length, 1);
  const months = recentMonths(new Date(Date.UTC(2026, 11, 6)), 3);
  assert.deepEqual(months, ['2026-10', '2026-11', '2026-12']);
});

test('day detail helpers: WIB clock, breakdown and stepping between active days', async () => {
  const { fmtWibTime, dayBreakdown, stepActiveDay } = await import('./portfolio.js');
  assert.equal(fmtWibTime(Date.UTC(2026, 11, 14, 6, 5, 9)), '13:05:09');
  assert.equal(fmtWibTime(Date.UTC(2026, 11, 14, 18, 0, 0)), '01:00:00'); // next WIB day
  const day = {
    pnl: 97.9, realized: 100, fees: 2.3, funding: 0.2, trades: 2,
    orders: [
      { coin: 'ETH', kind: 'open', size: 1, price: 2000, notional: 2000, fee: 0.8, closed_pnl: 0, net: -0.8, algo: 'B48 Runner' },
      { coin: 'ETH', kind: 'close', size: 1, price: 2100, notional: 2100, fee: 1.5, closed_pnl: 100, net: 98.5, algo: null },
    ],
  };
  const b = dayBreakdown(day);
  assert.equal(b.net, 97.9); assert.equal(b.opens, 1); assert.equal(b.closes, 1); assert.equal(b.wins, 1);
  assert.equal(b.volume, 4100); assert.equal(b.algoNet, -0.8); assert.equal(b.manualNet, 98.5); assert.deepEqual(b.coins, ['ETH']);
  const days = [
    { date: '2026-12-01', trades: 1 }, { date: '2026-12-02', trades: 0 }, { date: '2026-12-03', funding: -1 },
    { date: '2026-12-04', trades: 0 }, { date: '2026-12-05', trades: 3, future: true },
  ];
  assert.equal(stepActiveDay(days, '2026-12-03', -1), '2026-12-01');
  assert.equal(stepActiveDay(days, '2026-12-01', 1), '2026-12-03');
  assert.equal(stepActiveDay(days, '2026-12-03', 1), null); // future days are skipped
  assert.equal(stepActiveDay(days, '2026-12-01', -1), null);
});

test('demo days carry orders that add up to the day PnL', () => {
  const d = demoPortfolio(new Date(Date.UTC(2026, 11, 6, 12)));
  for (const m of Object.values(d.daily)) {
    for (const day of m.days) {
      assert.equal(day.orders.length, day.trades);
      if (!day.trades) continue;
      const realized = day.orders.reduce((a, o) => a + o.closed_pnl, 0);
      assert.ok(Math.abs(realized - (day.pnl + day.fees - day.funding)) < 1e-6, day.date);
      assert.ok(day.orders.every((o, i, arr) => i === 0 || arr[i - 1].time <= o.time));
    }
  }
});
