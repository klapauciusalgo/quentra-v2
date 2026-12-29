import { useCallback, useEffect, useMemo, useRef, useState, useSyncExternalStore } from 'react';
import { MAX_DRAWINGS, cleanStyle } from '../../utils/drawings';
import { drawingsStore } from './drawingsStore';

const PREFS_KEY = 'quentra_drawing_style'; // colour, width, dash and magnet of the next drawing
const WIDE = '(min-width: 640px)'; // Tailwind `sm`: the toolbar is always there

const readPrefs = () => {
  try { const v = JSON.parse(localStorage.getItem(PREFS_KEY)); return { ...cleanStyle(v), magnet: v?.magnet !== false }; } catch { return { ...cleanStyle(null), magnet: true }; }
};

/** The drawings of one coin and everything the drawing tools need. */
export function useDrawings(symbol) {
  const { drawings, canUndo, canRedo, error } = useSyncExternalStore(drawingsStore.subscribe, () => drawingsStore.snapshot(symbol));
  const [prefs, setPrefs] = useState(readPrefs);
  const [tool, setTool] = useState(null);
  const [picked, setPicked] = useState(null);
  const [phase, setPhase] = useState(0);
  const [measured, setMeasured] = useState(false); // a measurement is on the chart
  const [hidden, setHidden] = useState(false);
  const [open, setOpen] = useState(false); // phones: the toolbar is shown on request
  const [wide, setWide] = useState(() => window.matchMedia(WIDE).matches);
  const [notice, setNotice] = useState(null); // { text, undo }
  const layer = useRef(null);

  useEffect(() => {
    const m = window.matchMedia(WIDE), on = () => setWide(m.matches);
    m.addEventListener('change', on);
    return () => m.removeEventListener('change', on);
  }, []);
  useEffect(() => { try { localStorage.setItem(PREFS_KEY, JSON.stringify(prefs)); } catch { /* storage blocked */ } }, [prefs]);

  // The server's copy: on opening a coin, after signing in, and on coming back to the page.
  useEffect(() => {
    const load = () => { if (!document.hidden) drawingsStore.refresh(symbol); };
    load();
    const off = drawingsStore.onOwner(load);
    window.addEventListener('focus', load);
    document.addEventListener('visibilitychange', load);
    return () => { off(); window.removeEventListener('focus', load); document.removeEventListener('visibilitychange', load); };
  }, [symbol]);
  useEffect(() => { setPicked(null); setTool(null); setNotice(null); drawingsStore.clearError(); }, [symbol]);

  useEffect(() => {
    if (!notice) return undefined;
    const t = setTimeout(() => setNotice(null), 8000);
    return () => clearTimeout(t);
  }, [notice]);

  const selected = (!hidden && drawings.find((d) => d.id === picked)) || null;
  const style = useMemo(() => cleanStyle(prefs), [prefs]);
  const full = drawings.length >= MAX_DRAWINGS;

  const commit = useCallback((op) => { setNotice(null); drawingsStore.change(symbol, op); }, [symbol]);
  const undo = useCallback(() => { setNotice(null); drawingsStore.undo(symbol); }, [symbol]);
  const redo = useCallback(() => { setNotice(null); drawingsStore.redo(symbol); }, [symbol]);
  const select = useCallback((id) => setPicked(id), []);
  const finish = useCallback((id) => { setTool(null); setPicked(id); }, []);
  const chooseTool = (id) => {
    if (id && id !== 'measure' && full) { setNotice({ text: `One coin can hold ${MAX_DRAWINGS} drawings. Delete some first.` }); return; }
    setPicked(null);
    setNotice(null);
    if (id) setHidden(false);
    setTool((now) => (now === id ? null : id));
  };
  const restyle = (patch) => {
    setPrefs((p) => ({ ...p, ...patch })); // the next drawing starts with the same look
    if (selected) commit({ put: [{ ...selected, ...patch }] });
  };
  const remove = () => { if (selected) { commit({ del: [selected.id] }); setPicked(null); } };
  const removeAll = () => {
    const n = drawings.length;
    commit({ del: drawings.map((d) => d.id) });
    setPicked(null); setTool(null);
    setNotice({ text: n === 1 ? 'Drawing deleted.' : `${n} drawings deleted.`, undo: true });
  };

  const keys = useRef(null);
  keys.current = (e) => {
    if (e.defaultPrevented || e.target.closest?.('input, textarea, select, [contenteditable="true"]') || document.querySelector('dialog[open], [aria-modal="true"]')) return;
    const key = e.key.toLowerCase(), mod = e.ctrlKey || e.metaKey;
    if (mod && !e.altKey && (key === 'z' || key === 'y')) {
      const again = key === 'y' || e.shiftKey;
      if (again ? canRedo : canUndo) { e.preventDefault(); if (again) redo(); else undo(); }
    } else if (!mod && (key === 'delete' || key === 'backspace') && selected) {
      e.preventDefault();
      remove();
    } else if (key === 'escape') {
      // One step back at a time: the line in progress, the tool, the selection.
      if (layer.current?.cancel()) return;
      if (tool) setTool(null); else setPicked(null);
    }
  };
  useEffect(() => {
    const on = (e) => keys.current(e);
    window.addEventListener('keydown', on);
    return () => window.removeEventListener('keydown', on);
  }, []);

  return {
    drawings, tool, phase, selected, selectedId: selected?.id ?? null, style, magnet: prefs.magnet, hidden, open, canUndo, canRedo, layer,
    notice: error ? { text: error, error: true } : notice,
    // On a phone the chart moves freely while the toolbar is closed.
    interactive: wide || open,
    commit, undo, redo, select, finish, setPhase, measured, setMeasured, chooseTool, restyle, remove, removeAll,
    toggleLock: () => selected && commit({ put: [{ ...selected, locked: !selected.locked }] }),
    toggleMagnet: () => setPrefs((p) => ({ ...p, magnet: !p.magnet })),
    toggleHidden: () => { setPicked(null); setTool(null); setHidden((h) => !h); },
    toggleOpen: () => { setTool(null); setPicked(null); setOpen((o) => !o); },
    closeNotice: () => { setNotice(null); drawingsStore.clearError(); },
  };
}
