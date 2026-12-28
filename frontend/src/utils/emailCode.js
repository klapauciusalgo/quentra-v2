// Email sign-in helpers. The challenge ties a code to this browser. It is kept for the tab's
// lifetime only, so that switching to the mail app and back does not lose the step.
const KEY = 'quentra:email-code';

export const looksLikeEmail = (value) => /^[^\s@,<>"]+@[^\s@,<>"]+\.[^\s@,<>"]{2,}$/.test(String(value || '').trim());
export const digitsOf = (value) => String(value || '').replace(/\D/g, '').slice(0, 6);
export const clockText = (seconds) => `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, '0')}`;

const storage = () => { try { return window.sessionStorage; } catch { return null; } };

export function saveSent(sent, store = storage()) {
  try { if (sent) store?.setItem(KEY, JSON.stringify(sent)); else store?.removeItem(KEY); } catch { /* private mode: in memory only */ }
}

/** { challenge, email, mode, expiresAt, resendAt } of a code that can still be entered, or null. */
export function loadSent(mode, now = Date.now(), store = storage()) {
  try {
    const sent = JSON.parse(store?.getItem(KEY) || 'null');
    return sent?.challenge && sent.mode === mode && sent.expiresAt > now ? sent : null;
  } catch { return null; }
}
