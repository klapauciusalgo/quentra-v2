import { createMarketPrefs } from '../../utils/marketPrefs';
import { changeMarketPrefs, fetchMarketPrefs, importMarketPrefs } from '../../utils/walletApi';

/** The app's one copy; AuthContext tells it who is signed in. */
export const marketPrefs = createMarketPrefs({
  storage: () => window.localStorage,
  api: { load: fetchMarketPrefs, change: changeMarketPrefs, merge: importMarketPrefs },
});

if (typeof window !== 'undefined') {
  window.addEventListener('focus', () => marketPrefs.refresh());
  window.addEventListener('storage', (e) => marketPrefs.storageChanged(e.key));
}
