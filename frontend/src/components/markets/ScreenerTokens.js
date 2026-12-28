// Darker (light theme) and lighter (dark theme) shades of the app colours, so small text
// keeps 4.5:1 contrast on cards, on hovered rows and in the tabs. Set on the page root;
// every text-apple-* class below it picks them up.
export const MARKET_TOKENS = [
  '[--apple-green:#187532] [--apple-red:#C92A20] [--apple-orange:#A84E00]',
  '[--apple-muted:#636368] [--apple-dim:#6A6A6F] [--apple-segmented-text:#636368]',
  'dark:[--apple-green:#30D158] dark:[--apple-red:#FF5A50] dark:[--apple-orange:#FF9F0A]',
  'dark:[--apple-muted:#A0A0A6] dark:[--apple-dim:#96969C] dark:[--apple-segmented-text:#A0A0A6]',
].join(' ');
