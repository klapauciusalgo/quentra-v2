import React from 'react';
import { AlertTriangle, RefreshCw } from 'lucide-react';
import { tint } from '../portfolio/ui';
import { useAltseason } from './useAltseason';
import HeroStatus from './HeroStatus';
import ConditionCards from './ConditionCards';
import SignalChart from './SignalChart';
import EpisodeTable from './EpisodeTable';
import TrackRecord from './TrackRecord';
import { HowItWorks, ActionGuide } from './Explainer';

function Skeleton() {
  const block = (cls) => <div className={`apple-glass rounded-3xl animate-pulse motion-reduce:animate-none ${cls}`} style={{ background: tint('--apple-muted', 6) }} />;
  return (
    <div className="space-y-4" aria-busy="true" aria-label="Loading the altseason dashboard">
      {block('h-56')}
      <div className="grid sm:grid-cols-2 xl:grid-cols-4 gap-3">{[0, 1, 2, 3].map((i) => <React.Fragment key={i}>{block('h-64')}</React.Fragment>)}</div>
      {block('h-[520px]')}
    </div>
  );
}

function ErrorState({ message, onRetry, loading }) {
  return (
    <div role="alert" className="apple-glass rounded-3xl p-6 sm:p-10 text-center max-w-xl mx-auto">
      <span className="mx-auto grid place-items-center w-11 h-11 rounded-full" style={{ background: tint('--apple-orange', 14) }}>
        <AlertTriangle className="w-5 h-5 text-apple-orange" aria-hidden="true" />
      </span>
      <h2 className="mt-3 text-[17px] font-semibold text-apple-text">Altseason data is unavailable</h2>
      <p className="mt-1 text-[13px] text-apple-muted">{message}</p>
      <button type="button" onClick={onRetry} disabled={loading}
        className="mt-5 inline-flex items-center gap-2 rounded-xl px-4 py-2 text-[13px] font-semibold text-white bg-apple-blue hover:opacity-90 disabled:opacity-60 cursor-pointer focus:outline-none focus-visible:ring-2 focus-visible:ring-apple-blue focus-visible:ring-offset-2">
        <RefreshCw className={`w-4 h-4 ${loading ? 'animate-spin motion-reduce:animate-none' : ''}`} aria-hidden="true" />
        {loading ? 'Retrying…' : 'Try again'}
      </button>
    </div>
  );
}

/**
 * Altseason early-warning dashboard (GET /api/altseason).
 * WATCH = BTC season matured + alts capitulated vs BTC + alts recovering in USD; CONFIRM = optional filter.
 */
export default function AltseasonDashboard() {
  const { data, error, loading, reload } = useAltseason();

  return (
    <div className="space-y-4 sm:space-y-5">
      <header className="flex flex-wrap items-end justify-between gap-3">
        <div className="min-w-0">
          <h1 className="text-2xl sm:text-[28px] font-bold tracking-tight text-apple-text">Altseason</h1>
          <p className="mt-1 text-[12px] sm:text-[13px] text-apple-muted max-w-2xl">
            Early warning for the BTC → alt rotation. Catches the start of an altseason, before the alt/BTC ratio runs.
          </p>
        </div>
        {data && (
          <div className="flex items-center gap-2 text-[11px] text-apple-dim">
            <span className="hidden sm:inline max-w-[360px] truncate" title={data.data_source}>{data.data_source}</span>
            <button type="button" onClick={reload} disabled={loading} aria-label="Refresh altseason data"
              className="inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 font-semibold text-apple-blue hover:bg-black/[0.05] dark:hover:bg-white/[0.08] disabled:opacity-50 cursor-pointer focus:outline-none focus-visible:ring-2 focus-visible:ring-apple-blue">
              <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin motion-reduce:animate-none' : ''}`} aria-hidden="true" />
              {loading ? 'Refreshing…' : 'Refresh'}
            </button>
          </div>
        )}
      </header>

      {!data && loading && <Skeleton />}
      {!data && !loading && error && <ErrorState message={error} onRetry={reload} loading={loading} />}
      {data && error && (
        <div role="status" className="rounded-2xl px-3.5 py-2 text-[12px]" style={{ background: tint('--apple-orange', 12), color: 'var(--apple-orange)' }}>
          Refresh failed ({error}). Showing the last loaded snapshot.
        </div>
      )}

      {data && (
        <>
          <HeroStatus data={data} />
          <ConditionCards data={data} />
          <SignalChart data={data} />
          <HowItWorks />
          <EpisodeTable data={data} />
          <TrackRecord data={data} />
          <ActionGuide />
          {data.data_source && <p className="sm:hidden text-[11px] text-apple-dim px-1">Data: {data.data_source}</p>}
        </>
      )}
    </div>
  );
}
