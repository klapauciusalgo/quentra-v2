/** A small stand-in for the iOS app Scriptable: runs public/quentra-widget.js in Node
 *  and records the widget as a plain tree. Used by the tests. */
import { readFileSync } from 'node:fs';

const SOURCE = readFileSync(new URL('../public/quentra-widget.js', import.meta.url), 'utf8');
export const SERVER = 'https://quentra.test';

/** Unknown properties and methods fail, as a typo would on the phone. */
const strict = (name, target) => new Proxy(target, {
  get(t, k) { if (typeof k === 'symbol' || k === 'then' || k === 'toJSON' || k in t) return t[k]; throw new Error(`${name}.${String(k)} does not exist`); },
  set(t, k, v) { if (!(k in t)) throw new Error(`${name}.${String(k)} does not exist`); t[k] = v; return true; },
});

class Color {
  constructor(hex, alpha = 1) { if (!/^#[0-9a-f]{6}$/i.test(hex)) throw new Error(`bad colour ${hex}`); this.hex = hex; this.alpha = alpha; }
  static dynamic(light, dark) { const c = new Color(light.hex); c.dark = dark.hex; return c; }
  static black() { return new Color('#000000'); }
}
class Point { constructor(x, y) { if (!Number.isFinite(x + y)) throw new Error('bad point'); this.x = x; this.y = y; } }
class Size { constructor(width, height) { if (!(width >= 0 && height >= 0)) throw new Error(`bad size ${width}x${height}`); this.width = width; this.height = height; } }
class Rect { constructor(x, y, width, height) { if (![x, y, width, height].every(Number.isFinite)) throw new Error('bad rect'); Object.assign(this, { x, y, width, height }); } }
class Path {
  constructor() { this.d = ''; }
  addLines(p) { this.d += p.map((q, i) => `${i ? 'L' : 'M'}${q.x} ${q.y}`).join(''); }
  addRoundedRect(r, cx) { this.d += `M${r.x + cx} ${r.y}h${r.width - 2 * cx}q${cx} 0 ${cx} ${cx}v${r.height - 2 * cx}q0 ${cx} ${-cx} ${cx}h${2 * cx - r.width}q${-cx} 0 ${-cx} ${-cx}v${2 * cx - r.height}q0 ${-cx} ${cx} ${-cx}z`; }
  closeSubpath() { this.d += 'Z'; }
}
class DrawContext {
  constructor() {
    const s = { shapes: [], path: '', fill: null, stroke: null, width: 1 };
    const paint = (c) => ({ color: c.hex, alpha: c.alpha });
    return strict('DrawContext', {
      size: null, opaque: true, respectScreenScale: false,
      setFillColor(c) { s.fill = paint(c); }, setStrokeColor(c) { s.stroke = paint(c); }, setLineWidth(w) { s.width = w; },
      addPath(p) { s.path = p.d; }, fillPath() { s.shapes.push({ d: s.path, fill: s.fill }); }, strokePath() { s.shapes.push({ d: s.path, stroke: s.stroke, width: s.width }); },
      fillEllipse(r) { s.shapes.push({ ellipse: r, fill: s.fill }); },
      getImage() { return { size: this.size, shapes: s.shapes }; },
    });
  }
}
const font = (weight) => (size) => ({ weight, size });
const Font = strict('Font', { regularSystemFont: font(400), semiboldSystemFont: font(600), boldSystemFont: font(700), heavySystemFont: font(800) });

function container(name, node, extra = {}) {
  const push = (child) => { node.children.push(child); return child; };
  return strict(name, Object.assign(node, {
    children: [], spacing: 0, backgroundColor: null, url: null, padding: [0, 0, 0, 0],
    setPadding(...p) { node.padding = p; },
    addSpacer(length = null) { if (length !== null && !(length >= 0)) throw new Error(`bad spacer ${length}`); push({ type: 'spacer', length }); },
    addText(text) { if (typeof text !== 'string') throw new Error(`text must be a string: ${text}`); return strict('WidgetText', push({ type: 'text', text, font: null, textColor: null, lineLimit: 0, minimumScaleFactor: 1 })); },
    addImage(image) { return strict('WidgetImage', push({ type: 'image', image, imageSize: null, tintColor: null })); },
    addStack() {
      const s = { type: 'stack', direction: 'row', align: 'top' };
      node.children.push(s);
      return container('WidgetStack', s, { size: null, cornerRadius: 0, borderWidth: 0, borderColor: null, layoutHorizontally() { s.direction = 'row'; }, layoutVertically() { s.direction = 'column'; },
        topAlignContent() { s.align = 'top'; }, centerAlignContent() { s.align = 'center'; }, bottomAlignContent() { s.align = 'bottom'; } });
    },
  }, extra));
}

/**
 * Run the script once.
 * family: widget size, or null for "opened in the app". respond(request) -> { status, body } (throw = offline).
 * keychain and files persist between runs when passed in. answers: button index or { button, text } per alert.
 */
export async function run({ family = null, parameter = null, respond, keychain = {}, files = {}, answers = [], width = 393, server = SERVER }) {
  const out = { widget: null, requests: [], alerts: [], previews: [], completed: false, keychain, files };
  class ListWidget {
    constructor() {
      const node = { type: 'widget' };
      const preview = (name) => async () => { out.previews.push(name); out.widget = node; };
      return container('ListWidget', node, { refreshAfterDate: null, addAccessoryWidgetBackground: false, presentLarge: preview('large'), presentMedium: preview('medium'), presentAccessoryRectangular: preview('accessoryRectangular') });
    }
  }
  class Request {
    constructor(url) {
      const req = { url, method: 'GET', headers: {}, body: null, timeoutInterval: 60, response: null, onRedirect: null,
        async loadString() { out.requests.push(req); const r = await respond(req); req.response = { statusCode: r.status }; return typeof r.body === 'string' ? r.body : JSON.stringify(r.body); } };
      return strict('Request', req);
    }
  }
  class Alert {
    constructor() {
      const a = { title: '', message: '', actions: [], fields: [], text: '',
        addAction(t) { a.actions.push(t); }, addDestructiveAction(t) { a.actions.push(t); }, addCancelAction() {}, addTextField(p) { a.fields.push(p); }, textFieldValue() { return a.text; },
        async presentAlert() { out.alerts.push(a); const r = a.actions[0] === 'OK' ? 0 : answers.shift() ?? -1; if (typeof r === 'object') { a.text = r.text; return r.button; } return r; } };
      a.presentSheet = a.presentAlert;
      return strict('Alert', a);
    }
  }
  const globals = {
    Color, Point, Size, Rect, Path, DrawContext, Font, ListWidget, Request, Alert,
    Keychain: { contains: (k) => k in keychain, get: (k) => { if (!(k in keychain)) throw new Error('missing key'); return keychain[k]; }, set: (k, v) => { keychain[k] = v; }, remove: (k) => { delete keychain[k]; } },
    FileManager: { local: () => ({ joinPath: (a, b) => `${a}/${b}`, cacheDirectory: () => '/cache', fileExists: (p) => p in files, remove: (p) => { delete files[p]; }, writeString: (p, s) => { files[p] = s; }, readString: (p) => { if (!(p in files)) throw new Error('missing file'); return files[p]; } }) },
    Device: { screenSize: () => new Size(width, 852) },
    SFSymbol: { named: (symbol) => ({ applyFont() {}, image: { symbol } }) },
    URLScheme: { forRunningScript: () => 'scriptable:///run/Quentra' },
    Script: { setWidget: (w) => { out.widget = w; }, complete: () => { out.completed = true; } },
    config: { runsInWidget: family !== null, widgetFamily: family }, args: { widgetParameter: parameter }, console: { log() {} },
  };
  const AsyncFunction = (async () => {}).constructor;
  await new AsyncFunction(...Object.keys(globals), SOURCE.replace('__QUENTRA_SERVER__', server))(...Object.values(globals));
  return out;
}

export const walk = (node, seen = []) => { seen.push(node); (node.children || []).forEach((c) => walk(c, seen)); return seen; };
export const texts = (widget) => walk(widget).filter((n) => n.type === 'text').map((n) => n.text);
