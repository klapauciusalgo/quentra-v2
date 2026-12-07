import React from 'react';
import { fmtUsd } from '../../utils/portfolio';
import { Card, Pill, Toggle, signClass } from './ui';
import { ExperimentalChip } from '../ExperimentalBadge';

/**
 * Which algos may place orders, with their allocation and live status.
 * `onToggle(id, enabled)` is optional; without it the switches are read-only.
 */
export default function AutomationCard({ automation, onToggle }) {
  const enabled = automation.filter((a) => a.enabled).length;
  return (
    <Card title="Automation" note={`${enabled} of ${automation.length} algos may place orders`}>
      <ul className="space-y-1">
        {automation.map((a) => (
          <li key={a.id} className={`flex items-center gap-3 rounded-2xl px-2 py-2.5 -mx-2 ${a.enabled ? '' : 'opacity-60'}`}>
            <span className="w-1.5 self-stretch rounded-full shrink-0" style={{ background: `var(${a.color})` }} aria-hidden="true" />
            <div className="min-w-0 flex-1">
              <div className="flex items-center gap-1.5 flex-wrap">
                <span className="text-[13px] font-semibold text-apple-text">{a.name}</span>
                <span className="text-[10px] text-apple-dim">{a.asset} · {a.alloc_pct}% · {a.leverage}×</span>
                {a.experimental && <ExperimentalChip />}
              </div>
              <div className="flex items-center gap-1.5 mt-1 min-w-0">
                <Pill tone={a.tone}>{a.status}</Pill>
                <span className="text-[11px] text-apple-dim truncate">{a.note}</span>
              </div>
            </div>
            <div className="text-right shrink-0 hidden sm:block">
              <div className={`font-mono tabular-nums text-[12px] font-semibold ${signClass(a.pnl_30d)}`}>{fmtUsd(a.pnl_30d, { sign: true })}</div>
              <div className="text-[10px] text-apple-dim">30d</div>
            </div>
            <Toggle checked={a.enabled} label={`Allow ${a.name} to place orders`} disabled={!onToggle} onChange={(v) => onToggle?.(a.id, v)} />
          </li>
        ))}
      </ul>
    </Card>
  );
}
