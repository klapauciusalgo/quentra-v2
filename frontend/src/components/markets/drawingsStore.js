import { createDrawings } from '../../utils/drawingsSync';
import { changeDrawings, fetchDrawings } from '../../utils/walletApi';

/** The app's one copy; AuthContext tells it who is signed in. */
export const drawingsStore = createDrawings({
  storage: () => window.localStorage,
  api: { load: fetchDrawings, change: changeDrawings },
});

if (typeof window !== 'undefined') window.addEventListener('storage', (e) => drawingsStore.storageChanged(e.key));
