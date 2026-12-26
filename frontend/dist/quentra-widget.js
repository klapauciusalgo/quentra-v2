// Quentra widget for iPhone. Runs in the free app Scriptable (iOS 17 or later).
// Sizes: medium, large and the three Lock Screen shapes. Read-only: it cannot trade.
// If the address of your Quentra server changes, change it on the next line.
const SERVER = '__QUENTRA_SERVER__';

const TOKEN = 'quentra.widget.token';
const REFRESH_MINUTES = 10; // iOS decides the real moment, often later
const files = FileManager.local();
const cacheFile = files.joinPath(files.cacheDirectory(), 'quentra-widget.json');

// ------------------------------------------------------------------ colours
const both = (light, dark) => Color.dynamic(new Color(light), new Color(dark));
const C = {
  bg: both('#FFFFFF', '#16171F'), text: both('#1D1D1F', '#F5F5F7'), muted: both('#66666C', '#A1A1A8'),
  line: both('#E9E9EB', '#2F3039'), soft: both('#DFE0E5', '#30323C'), bar: both('#C9CBD1', '#4A4D5A'),
  green: both('#1B8038', '#30D158'), red: both('#D02A26', '#FF6159'), orange: both('#A85300', '#FFB340'),
  greenBg: both('#DDF3E3', '#143820'), orangeBg: both('#FCEBD6', '#3B2A12'),
};
const tone = (n) => (n > 0 ? C.green : n < 0 ? C.red : C.muted);

// ------------------------------------------------------------------ numbers
const MINUS = '\u2212';
const group = (s) => s.replace(/\B(?=(\d{3})+(?!\d))/g, ',');
function fixed(n, digits) {
  const [whole, part] = Math.abs(n).toFixed(digits).split('.');
  return group(whole) + (part ? `.${part}` : '');
}
const dollars = (n, small = 2) => `$${fixed(n, Math.abs(n) >= 100 ? 0 : small)}`;
const signed = (n, text) => (n > 0 ? '+' : n < 0 ? MINUS : '') + text;
const percent = (n, digits = 2) => signed(Number(n.toFixed(digits)), `${fixed(n, digits)}%`);
const price = (n) => (n >= 1000 ? fixed(n, 0) : n >= 1 ? fixed(n, 2) : String(Number(n.toPrecision(4))));
const arrow = (n) => (n > 0 ? '▲' : n < 0 ? '▼' : '');
const today = (n) => (n == null ? 'No history yet' : Math.abs(n) < 0.005 ? '$0 today' : `${arrow(n)} ${dollars(n)} today`);
const two = (n) => String(n).padStart(2, '0');
const clock = (ms) => { const d = new Date(ms); return `${two(d.getHours())}:${two(d.getMinutes())}`; };
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
/** Time today, date otherwise. */
function when(ms) {
  const d = new Date(ms);
  return d.toDateString() === new Date().toDateString() ? clock(ms) : `${d.getDate()} ${MONTHS[d.getMonth()]}`;
}

// ------------------------------------------------------------------ server
const linked = () => Keychain.contains(TOKEN);

async function call(method, path, body) {
  const req = new Request(SERVER + path);
  req.method = method;
  req.timeoutInterval = 15;
  req.headers = { Accept: 'application/json' };
  if (body) { req.headers = { Accept: 'application/json', 'Content-Type': 'application/json' }; req.body = JSON.stringify(body); }
  else req.headers = { Accept: 'application/json', Authorization: `Bearer ${Keychain.get(TOKEN)}` };
  req.onRedirect = () => null; // never hand the token to another address
  const text = await req.loadString();
  let data = null;
  try { data = JSON.parse(text); } catch (e) { /* an error page, not an answer */ }
  return { status: req.response.statusCode, data };
}

function forget() {
  if (linked()) Keychain.remove(TOKEN);
  if (files.fileExists(cacheFile)) files.remove(cacheFile);
}

/** { data, stale } | { unlinked } | { failed }. Old numbers are always marked stale. */
async function load() {
  if (!linked()) return { unlinked: true };
  try {
    const { status, data } = await call('GET', '/api/wallet/widget');
    if (status === 401) { forget(); return { unlinked: true }; } // removed in Quentra: hide the balance too
    if (status === 200 && data && data.as_of) {
      files.writeString(cacheFile, JSON.stringify(data));
      return { data, stale: false };
    }
  } catch (e) { console.log(`Quentra: ${e}`); }
  try { return { data: JSON.parse(files.readString(cacheFile)), stale: true }; } catch (e) { return { failed: true }; }
}

// ------------------------------------------------------------------ layout
// Widget sizes per screen width in points (Apple). The nearest narrower one is used.
const SIZES = [[430, 364, 382, 170], [414, 360, 376, 169], [390, 338, 354, 158], [360, 329, 345, 155], [320, 292, 311, 141]];
function widgetSize() {
  const s = Device.screenSize();
  const width = Math.min(s.width, s.height);
  const [, w, large, medium] = SIZES.find((row) => width >= row[0]) || SIZES[SIZES.length - 1];
  return { w, large, medium };
}
const PAD = 16;

function row(parent, spacing = 0) {
  const s = parent.addStack();
  s.layoutHorizontally(); s.centerAlignContent(); s.spacing = spacing;
  return s;
}
function column(parent, size) {
  const s = parent.addStack();
  s.layoutVertically();
  if (size) s.size = size;
  return s;
}
function label(parent, text, font, color) {
  const t = parent.addText(text);
  t.font = font; t.lineLimit = 1; t.minimumScaleFactor = 0.7;
  if (color) t.textColor = color;
  return t;
}
const regular = (n) => Font.regularSystemFont(n);
const semibold = (n) => Font.semiboldSystemFont(n);
const bold = (n) => Font.boldSystemFont(n);

function tag(parent, text, color, background) {
  const s = row(parent);
  s.backgroundColor = background; s.cornerRadius = 5; s.setPadding(2, 6, 2, 6);
  label(s, text, bold(10), color);
}
const networkTag = (parent, d) => (d.network === 'LIVE' ? tag(parent, 'LIVE', C.green, C.greenBg) : tag(parent, d.network, C.orange, C.orangeBg));
function altseason(parent, d, prefix = true) {
  if (!d.altseason) return;
  const s = row(parent, 6);
  if (prefix) label(s, 'Altseason', regular(12), C.muted);
  const calm = d.altseason === 'OFF';
  tag(s, d.altseason, calm ? C.muted : C.orange, calm ? C.line : C.orangeBg);
}
function updated(parent, d, stale) {
  label(parent, stale ? `From ${when(d.as_of)}` : clock(d.as_of), stale ? semibold(12) : regular(12), stale ? C.orange : C.muted);
}
function rule(parent, width) {
  const s = parent.addStack();
  s.size = new Size(width, 1); s.backgroundColor = C.line; s.addSpacer();
}

function canvas(w, h) {
  const ctx = new DrawContext();
  ctx.size = new Size(w, h); ctx.opaque = false; ctx.respectScreenScale = true;
  return ctx;
}
function drawnImage(parent, ctx, w, h, tint) {
  const img = parent.addImage(ctx.getImage());
  img.imageSize = new Size(w, h);
  if (tint) img.tintColor = tint;
}

/** Result per day; earlier days grey, today in colour. Two images, so each can follow dark mode. */
function dayBars(parent, days, w, h) {
  const gap = 3;
  const bar = (w - gap * (days.length - 1)) / days.length;
  const up = Math.max(0, ...days.map((v) => v || 0));
  const down = Math.max(0, ...days.map((v) => -(v || 0)));
  const range = up + down || 1;
  const zero = 2 + (up / range) * (h - 4);
  const draw = (list, width) => {
    const ctx = canvas(width, h);
    ctx.setFillColor(Color.black());
    list.forEach((v, i) => {
      if (v == null) return;
      const size = Math.max(2, (Math.abs(v) / range) * (h - 4));
      const path = new Path();
      path.addRoundedRect(new Rect(i * (bar + gap), v >= 0 ? zero - size : zero, bar, size), Math.min(2, size / 2), Math.min(2, size / 2));
      ctx.addPath(path); ctx.fillPath();
    });
    return ctx;
  };
  const s = parent.addStack();
  s.layoutHorizontally();
  const last = days[days.length - 1];
  const rest = w - bar; // keeps the gap, so that rounding never cuts a bar
  drawnImage(s, draw(days.slice(0, -1), rest), rest, h, C.bar);
  drawnImage(s, draw([last], bar), bar, h, tone(last || 0));
}

const NO_ALGOS = 'Algos are starting';
const watched = (d) => (d.watch || []).flatMap((c) => c.algos);
const runningText = (a) => `${a.side === 'SHORT' ? '▼ Short' : '▲ Long'}${a.pnl_pct == null ? '' : ` ${percent(a.pnl_pct)}`}`;
const resultTone = (a) => (a.pnl_pct < 0 ? C.red : C.green);
const away = (n) => (n < 0.05 ? 'At the level' : `${fixed(n, 1)}% away`);
/** Entry and stop of a running algo, or what a waiting one still needs. */
function detail(a) {
  if (a.active) return `Entry ${price(a.entry)}${a.stop ? `, stop ${price(a.stop)}` : ''}`;
  if (a.level == null) return 'No entry level yet';
  if (a.state !== 'armed') return `Level ${price(a.level)}, filters not met`;
  return `${a.side === 'SHORT' ? 'Sells below' : 'Buys above'} ${price(a.level)}`;
}

/** Filled dot: the algo is in a trade. Ring: it is waiting. */
function dot(parent, on) {
  const s = parent.addStack();
  s.size = new Size(8, 8); s.cornerRadius = 4;
  if (on) s.backgroundColor = C.green;
  else { s.borderWidth = 1.5; s.borderColor = C.muted; }
  s.addSpacer();
}
function autoTag(parent) {
  const s = row(parent);
  s.cornerRadius = 4; s.borderWidth = 1; s.borderColor = C.soft; s.setPadding(1, 4, 1, 4);
  label(s, 'Auto', semibold(9), C.muted);
}

// ------------------------------------------------------------------ large
const INDENT = 17;
function algoRow(widget, a) {
  const top = row(widget);
  dot(top, a.active); top.addSpacer(INDENT - 8);
  label(top, a.name, semibold(14), C.text);
  if (a.auto) { top.addSpacer(6); autoTag(top); }
  top.addSpacer();
  label(top, a.active ? runningText(a) : 'Waiting', semibold(14), a.active ? resultTone(a) : C.text);
  const under = row(widget);
  under.addSpacer(INDENT);
  label(under, detail(a), regular(12), C.muted);
  under.addSpacer();
  if (a.active) label(under, a.stop ? `${fixed(a.stop_distance_pct, 1)}% to stop` : 'No stop', regular(12), a.stop && a.stop_distance_pct >= 1 ? C.muted : C.orange);
  else if (a.level != null) label(under, away(a.level_distance_pct), regular(12), C.muted);
}

function buildLarge(widget, d, stale) {
  const w = widgetSize().w - PAD * 2;
  const head = row(widget, 6);
  label(head, 'Equity', regular(12), C.muted); networkTag(head, d); head.addSpacer(); updated(head, d, stale);
  widget.addSpacer(2);
  const money = widget.addStack();
  money.layoutHorizontally(); money.bottomAlignContent();
  const left = column(money);
  label(left, dollars(d.equity), bold(29), stale ? C.muted : C.text);
  label(left, today(d.today), semibold(14), tone(d.today || 0));
  money.addSpacer();
  dayBars(money, d.days, Math.round(w * (d.equity >= 1e6 ? 0.34 : 0.45)), 46);

  (d.watch || []).forEach((c) => {
    widget.addSpacer(); rule(widget, w); widget.addSpacer();
    const title = row(widget);
    label(title, c.coin, bold(12), C.text); title.addSpacer();
    if (c.price) label(title, price(c.price), regular(12), C.muted);
    c.algos.forEach((a, i) => { widget.addSpacer(i ? null : 2); algoRow(widget, a); });
  });
  if (!d.watch) { widget.addSpacer(); rule(widget, w); widget.addSpacer(); label(widget, NO_ALGOS, regular(13), C.muted); }
  widget.addSpacer();

  const foot = row(widget, 5);
  const n = d.open_positions;
  label(foot, n ? `${n} open position${n > 1 ? 's' : ''}` : 'No open position', regular(12), C.muted);
  if (n && d.open_pnl != null) label(foot, signed(d.open_pnl, dollars(d.open_pnl)), semibold(12), tone(d.open_pnl));
  foot.addSpacer(); altseason(foot, d);
}

// ------------------------------------------------------------------ medium
function buildMedium(widget, d, stale) {
  const w = widgetSize().w - PAD * 2;
  const head = row(widget, 6);
  label(head, dollars(d.equity), bold(17), stale ? C.muted : C.text);
  if (d.today != null) label(head, `${arrow(d.today)} ${dollars(d.today)}`.trim(), semibold(13), tone(d.today));
  networkTag(head, d); head.addSpacer(); updated(head, d, stale);
  widget.addSpacer(); rule(widget, w); widget.addSpacer();
  if (!d.watch) { label(widget, NO_ALGOS, regular(13), C.muted); widget.addSpacer(); return; }
  const GAP = 12;
  const half = Math.floor((w - GAP * 2 - 1) / 2);
  const height = 82;
  const s = widget.addStack();
  s.layoutHorizontally(); s.topAlignContent();
  d.watch.forEach((c, i) => {
    if (i) {
      s.addSpacer(GAP);
      const line = s.addStack(); line.size = new Size(1, height); line.backgroundColor = C.line; line.addSpacer();
      s.addSpacer(GAP);
    }
    const col = column(s, new Size(half, height));
    const title = row(col); label(title, c.coin, bold(11), C.text); title.addSpacer();
    c.algos.forEach((a, j) => {
      col.addSpacer(j ? 4 : 1);
      const top = row(col);
      dot(top, a.active); top.addSpacer(7); label(top, a.name, semibold(13), C.text); top.addSpacer();
      if (a.auto) autoTag(top);
      const under = row(col);
      under.addSpacer(15);
      if (a.active) label(under, runningText(a), semibold(12), resultTone(a));
      else label(under, a.level == null ? 'Waiting' : `Waiting, ${away(a.level_distance_pct).toLowerCase()}`, regular(12), C.muted);
      under.addSpacer();
    });
    col.addSpacer();
  });
}

// ------------------------------------------------------------------ Lock Screen
const mark = (a) => (a.active ? (a.side === 'SHORT' ? '▼' : '▲') : '–');
function buildRectangular(widget, d, stale) {
  const change = d.today == null ? '' : ` ${arrow(d.today)} ${dollars(d.today)}`;
  const note = stale ? `From ${when(d.as_of)} ` : d.network === 'LIVE' ? '' : `${d.network} `;
  label(widget, `${note}${dollars(d.equity)}${change}`, semibold(15));
  if (!d.watch) label(widget, NO_ALGOS, regular(13));
  (d.watch || []).forEach((c) => label(widget, `${c.coin} ${c.algos.map((a) => `${a.short} ${mark(a)}`).join('  ')}`, semibold(14)));
}
function buildCircular(widget, d, stale, parameter) {
  widget.addAccessoryWidgetBackground = true;
  const p = d.position;
  let [big, small] = [String(d.open_positions), 'open'];
  if (/^alt/i.test(parameter || '')) [big, small] = ['ALT', d.altseason || MINUS];
  else if (/^algo/i.test(parameter || '')) [big, small] = [`${watched(d).filter((a) => a.active).length}/${watched(d).length}`, 'active'];
  else if (p) [big, small] = p.stop ? [`${fixed(p.stop_distance_pct, 1)}%`, 'to stop'] : ['No', 'stop'];
  if (stale) small = 'old';
  [[big, bold(16)], [small, semibold(10)]].forEach(([text, font]) => {
    const r = row(widget);
    r.addSpacer(); label(r, text, font); r.addSpacer();
  });
}
function buildInline(widget, d, stale) {
  label(widget, stale ? `Quentra: from ${when(d.as_of)}` : `${d.network === 'LIVE' ? 'Quentra' : d.network} ${today(d.today)}`, regular(14));
}

/** One short message in any size: not linked yet, no connection, wrong size. */
function buildMessage(widget, family, title, text) {
  if (family.startsWith('accessory')) {
    label(widget, family === 'accessoryCircular' ? 'Open' : `Quentra: ${title}`, semibold(13));
    return;
  }
  widget.addSpacer();
  label(widget, title, semibold(16), C.text);
  widget.addSpacer(4);
  const t = label(widget, text, regular(13), C.muted);
  t.lineLimit = 4;
  widget.addSpacer();
}

async function build(family, parameter) {
  const widget = new ListWidget();
  const lock = family.startsWith('accessory');
  if (!lock) { widget.backgroundColor = C.bg; widget.setPadding(PAD, PAD, PAD, PAD); }
  widget.refreshAfterDate = new Date(Date.now() + REFRESH_MINUTES * 60000);
  if (!lock && family !== 'medium' && family !== 'large') {
    buildMessage(widget, family, 'Quentra', 'Use the medium or large size.');
    return widget;
  }
  const { data, stale, unlinked } = await load();
  if (!data) {
    widget.url = URLScheme.forRunningScript();
    if (unlinked) buildMessage(widget, family, 'Link this iPhone', 'Tap here, then enter the code from Quentra on your computer.');
    else buildMessage(widget, family, 'No connection', 'Quentra cannot be reached. This widget tries again by itself.');
    return widget;
  }
  widget.url = `${SERVER}/app?view=portfolio`;
  if (family === 'large') buildLarge(widget, data, stale);
  else if (family === 'medium') buildMedium(widget, data, stale);
  else if (family === 'accessoryCircular') buildCircular(widget, data, stale, parameter);
  else if (family === 'accessoryInline') buildInline(widget, data, stale);
  else buildRectangular(widget, data, stale);
  return widget;
}

// ------------------------------------------------------------------ in the app
async function tell(title, message) {
  const a = new Alert();
  a.title = title; a.message = message; a.addAction('OK');
  await a.presentAlert();
}

async function enterCode() {
  const a = new Alert();
  a.title = 'Link Quentra';
  a.message = 'On your computer, open Quentra, then the bell, the gear and "iPhone widget". Enter the 8-character code shown there.';
  a.addTextField('Code');
  a.addAction('Link'); a.addCancelAction('Cancel');
  if (await a.presentAlert() !== 0) return false;
  try {
    const { status, data } = await call('POST', '/api/wallet/widget/link', { code: a.textFieldValue(0) || '-' });
    if (status !== 200 || !data || !data.token) {
      await tell('Not linked', data && typeof data.detail === 'string' ? data.detail : `Quentra did not accept the code (${status}).`);
      return false;
    }
    forget();
    Keychain.set(TOKEN, data.token);
    return true;
  } catch (e) {
    await tell('No connection', `${SERVER} cannot be reached. Check your internet connection and the address in the script.`);
    return false;
  }
}

async function runInApp() {
  if (!linked()) {
    if (!(await enterCode())) return;
    await tell('Linked', 'Now add a Scriptable widget to your Home Screen and choose this script.');
  }
  const a = new Alert();
  a.title = 'Quentra widget';
  ['Preview large', 'Preview medium', 'Preview Lock Screen', 'Enter a new code'].forEach((t) => a.addAction(t));
  a.addDestructiveAction('Unlink this iPhone'); a.addCancelAction('Close');
  const choice = await a.presentSheet();
  if (choice === 0) await (await build('large')).presentLarge();
  if (choice === 1) await (await build('medium')).presentMedium();
  if (choice === 2) await (await build('accessoryRectangular')).presentAccessoryRectangular();
  if (choice === 3 && await enterCode()) await tell('Linked', 'The widget now uses the new link.');
  if (choice === 4) {
    try { await call('DELETE', '/api/wallet/widget/link'); } catch (e) { /* offline: it can still be removed in Quentra */ }
    forget();
    await tell('Unlinked', 'The balance is no longer stored on this iPhone.');
  }
}

if (!/^https?:\/\//.test(SERVER)) {
  if (config.runsInWidget) {
    const w = new ListWidget();
    w.addText('Copy the script again from the /widget page of your Quentra.');
    Script.setWidget(w);
  } else await tell('Address missing', 'Copy the script again from the /widget page of your Quentra.');
} else if (config.runsInWidget) {
  Script.setWidget(await build(config.widgetFamily || 'medium', args.widgetParameter));
} else {
  await runInApp();
}
Script.complete();
