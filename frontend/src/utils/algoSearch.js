// Algo search for the header search bar (pure, unit-tested).

const fold = (s) => String(s ?? '').normalize('NFKD').replace(/[̀-ͯ]/g, '').toLowerCase();

const side = (s) => String(s.direction || s.type || '').toUpperCase();
const isLive = (s) => Boolean(s.has_active_signal || s.active_ticket);

/** State words test the algo, not its text ("live" must not match "deliver"). */
const STATE_WORDS = {
  live: isLive, active: isLive, signal: isLive, open: isLive,
  exp: (s) => Boolean(s.experimental), experimental: (s) => Boolean(s.experimental),
};

/** Query → lowercase tokens; empty query → []. */
export const searchTokens = (query) => fold(query).split(/\s+/).filter(Boolean);

const haystack = (s) => fold([s.name, s.short_name, side(s), s.timeframe, s.id, s.category, s.subtitle].join(' '));

/** Every token must hit the name, side, timeframe, id, category or subtitle (or be a true state word). */
export function matchesAlgo(algo, query) {
  const tokens = searchTokens(query);
  if (!tokens.length) return true;
  const hay = haystack(algo);
  return tokens.every((t) => (STATE_WORDS[t] ? STATE_WORDS[t](algo) || hay.includes(t) : hay.includes(t)));
}

/**
 * Matching algos, best first: name starts with the query, then a word of the
 * name does, then other hits; ties by total return. Empty query → all, by return.
 */
export function searchAlgos(algos = [], query) {
  const q = searchTokens(query).join(' ');
  const rank = (s) => {
    if (!q) return 0;
    const name = fold(s.name);
    if (name.startsWith(q)) return 0;
    if (name.split(/\s+/).some((w) => w.startsWith(q))) return 1;
    return name.includes(q) ? 2 : 3;
  };
  return algos
    .filter((s) => s && s.id && matchesAlgo(s, query))
    .map((s) => ({ s, r: rank(s), ret: Number(s.total_return_pct) || 0 }))
    .sort((a, b) => a.r - b.r || b.ret - a.ret || String(a.s.name).localeCompare(String(b.s.name)))
    .map((x) => x.s);
}

/**
 * Split `text` into [{ text, hit }] parts marking where the query's tokens
 * occur, for highlighting. Case/accent-insensitive; overlapping hits merge.
 */
export function highlightParts(text, query) {
  const src = String(text ?? '');
  const folded = fold(src);
  const tokens = searchTokens(query);
  if (!tokens.length || folded.length !== src.length) return [{ text: src, hit: false }];
  const marks = new Array(src.length).fill(false);
  for (const t of tokens) {
    for (let i = folded.indexOf(t); i !== -1; i = folded.indexOf(t, i + 1)) marks.fill(true, i, i + t.length);
  }
  const parts = [];
  for (let i = 0; i < src.length; i += 1) {
    const last = parts[parts.length - 1];
    if (last && last.hit === marks[i]) last.text += src[i];
    else parts.push({ text: src[i], hit: marks[i] });
  }
  return parts;
}
