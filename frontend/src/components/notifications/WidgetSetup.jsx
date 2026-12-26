import React, { useCallback, useEffect, useState } from 'react';
import { LayoutGrid, Trash2 } from 'lucide-react';
import { fetchWidgets, removeWidget } from '../../utils/walletApi';
import LinkPhone from './LinkPhone';

const date = (seconds) => new Date(seconds * 1000).toLocaleDateString('en-GB', { day: '2-digit', month: 'short', timeZone: 'Asia/Jakarta' });

/** iPhone widget: link a new one (computer only) and remove linked ones. */
export default function WidgetSetup({ canLink, canRemove }) {
  const [widgets, setWidgets] = useState([]);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const load = useCallback(() => fetchWidgets().then((r) => setWidgets(r.widgets)).catch((err) => setError(err.message)), []);
  useEffect(() => { load(); }, [load]);

  const remove = async (id) => {
    setBusy(true); setError('');
    try { setWidgets((await removeWidget(id)).widgets); } catch (err) { setError(err.message); }
    setBusy(false);
  };

  return (
    <div>
      {canLink ? <LinkPhone target="widget" onLinked={load} /> : (
        <div>
          <p className="text-[12px] text-apple-muted leading-relaxed">
            Equity and four algos (B48 Runner, Aurelis V2, Aurelis) on your Home Screen. The code to link it comes from
            this menu on your computer.
          </p>
          <a href="/widget" className="mt-2 inline-flex items-center gap-1.5 min-h-[40px] text-[13px] font-semibold text-apple-blue rounded-lg focus:outline-none focus-visible:ring-2 focus-visible:ring-apple-blue">
            <LayoutGrid className="w-4 h-4" aria-hidden="true" /> Open the setup page
          </a>
        </div>
      )}
      {widgets.length > 0 && (
        <ul className="mt-3 space-y-1.5">
          {widgets.map((w) => (
            <li key={w.id} className="flex items-center justify-between gap-3 min-h-[40px] text-[13px]">
              <span>iPhone widget, linked {date(w.created_at)}</span>
              {canRemove && (
                <button type="button" aria-label={`Remove the widget linked ${date(w.created_at)}`} title="Unlink this widget" disabled={busy} onClick={() => remove(w.id)}
                  className="w-9 h-9 grid place-items-center rounded-full text-apple-dim hover:text-apple-red hover:bg-black/[0.05] dark:hover:bg-white/[0.08] cursor-pointer focus:outline-none focus-visible:ring-2 focus-visible:ring-apple-blue">
                  <Trash2 className="w-4 h-4" />
                </button>
              )}
            </li>
          ))}
        </ul>
      )}
      {error && <p role="alert" className="mt-2 text-[12px] text-apple-red">{error}</p>}
    </div>
  );
}
