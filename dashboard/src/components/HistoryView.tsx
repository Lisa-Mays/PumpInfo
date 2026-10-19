// history: the pump's log of the last 24 hours, and the latest site change,
// sensor start and battery charge

import type { ReactNode } from 'react';
import type { ChartEventType, PumpStatus } from '../types/glucose';
import { formatTimestampFull, getTimeSinceShort, isPumpDataStale, pumpDataTime } from '../utils/glucose';
import { historyDays } from '../utils/history';
import { useTick } from '../hooks/useTick';

interface Props {
  pumpStatus: PumpStatus;
  connected: boolean;
}

const GLYPHS: Record<ChartEventType, { d: string; color: string }> = {
  food: { d: 'M7 2v8a3 3 0 0 0 3 3v9M7 2v6M10 2v6M17 2c-2 2-3 5-3 8h3v12', color: 'var(--chart-line)' },
  correction: { d: 'M18 2l4 4M15 5l4 4M3 21l6-6M9 15l7-7 3 3-7 7z', color: 'var(--glucose-high)' },
  autoCorrection: { d: 'M15 4V2M15 16v-2M8 9h2M20 9h2M17.8 11.8l1.4 1.4M17.8 6.2l1.4-1.4M3 21l9-9', color: 'var(--accent)' },
  suspend: { d: 'M10 15V9M14 15V9M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20z', color: 'var(--status-danger)' },
  siteChange: { d: 'M4 14l6-6 6 6-6 6zM14 4l6 6', color: 'var(--text-secondary)' },
};

function Glyph({ type }: { type: ChartEventType }) {
  const g = GLYPHS[type];
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke={g.color} strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
      <path d={g.d} />
    </svg>
  );
}

function Card({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="surface-card flex flex-col" style={{ padding: '10px 14px' }}>
      <h2 className="text-[11px] font-semibold uppercase tracking-[0.08em] mb-1.5" style={{ color: 'var(--text-muted)', margin: '0 0 6px' }}>{title}</h2>
      {children}
    </div>
  );
}

function Line({ title, value, hint }: { title: string; value: string; hint?: string }) {
  return (
    <div className="flex items-baseline justify-between gap-3 py-1.5" style={{ borderBottom: '1px solid var(--border)' }} title={hint}>
      <span className="text-[13px]" style={{ color: 'var(--text-primary)' }}>{title}</span>
      <span className="text-[13px] tabular-nums" style={{ color: 'var(--text-secondary)' }}>{value}</span>
    </div>
  );
}

export function HistoryView({ pumpStatus, connected }: Props) {
  useTick(30000);
  const days = historyDays(pumpStatus.chartEvents);
  const dataTime = pumpDataTime(pumpStatus);
  const stale = dataTime != null && isPumpDataStale(pumpStatus, connected);
  const hasData = dataTime != null;
  const ext = pumpStatus.activeExtendedBolus;

  return (
    <div className="flex flex-1 min-h-0 gap-3" style={{ padding: '10px 12px' }}>
      <div className="flex-1 min-w-0 surface-card flex flex-col" style={{ padding: '10px 14px' }}>
        <div className="flex-1 overflow-y-auto pr-1">
          {stale && (
            <p className="text-[12px] mb-2" style={{ color: 'var(--status-warn)', marginTop: 0 }}>
              Only events up to the pump's last report, {getTimeSinceShort(dataTime)}, are listed. Anything since then appears after the next upload.
            </p>
          )}
          {!hasData && <p className="text-[14px]" style={{ color: 'var(--text-muted)' }}>No pump data yet.</p>}
          {hasData && days.length === 0 && (
            <p className="text-[14px]" style={{ color: 'var(--text-muted)' }}>No boluses, suspends or site changes in the last 24 hours.</p>
          )}
          {days.map(day => (
            <section key={day.title} className="mb-3">
              <h2 className="text-[11px] font-semibold uppercase tracking-[0.08em] mb-1" style={{ color: 'var(--text-muted)', margin: '0 0 4px' }}>{day.title}</h2>
              {day.rows.map(row => (
                <div key={row.id} className="flex items-center gap-3 py-1.5" style={{ borderBottom: '1px solid var(--border)' }}>
                  <Glyph type={row.type} />
                  <span className="text-[13px] flex-1" style={{ color: 'var(--text-primary)' }}>{row.title}</span>
                  <span className="text-[13px] tabular-nums" style={{ color: 'var(--text-secondary)' }}>{row.detail}</span>
                  <span className="text-[12px] tabular-nums text-right" style={{ width: 72, color: 'var(--text-muted)' }}>{row.time}</span>
                </div>
              ))}
            </section>
          ))}
        </div>
      </div>
      <div className="flex flex-col gap-2.5 overflow-y-auto" style={{ width: 'clamp(240px, 26vw, 330px)', flexShrink: 0 }}>
        {ext && (
          <Card title={stale ? 'Running at last report' : 'Running now'}>
            <Line title="Extended bolus" value={`${ext.units} U`} hint={`Since ${formatTimestampFull(ext.timestamp)}`} />
          </Card>
        )}
        <Card title="Latest">
          {pumpStatus.lastSiteChange && <Line title="Site changed" value={getTimeSinceShort(pumpStatus.lastSiteChange)} hint={formatTimestampFull(pumpStatus.lastSiteChange)} />}
          {pumpStatus.cgmSessionStart && <Line title="Sensor started" value={getTimeSinceShort(pumpStatus.cgmSessionStart)} hint={formatTimestampFull(pumpStatus.cgmSessionStart)} />}
          {pumpStatus.lastChargeTime && <Line title="Battery charged" value={getTimeSinceShort(pumpStatus.lastChargeTime)} hint={formatTimestampFull(pumpStatus.lastChargeTime)} />}
          <Line title="Pump data" value={dataTime ? getTimeSinceShort(dataTime) : '---'} hint={dataTime ? formatTimestampFull(dataTime) : undefined} />
        </Card>
        <p className="text-[11px] leading-snug px-1" style={{ color: 'var(--text-muted)', margin: 0 }}>
          {hasData
            ? `The pump's log of the last 24 hours, as of pump data ${getTimeSinceShort(dataTime)} (${formatTimestampFull(dataTime)}). An extended bolus is listed as a bolus once its extended part finishes.`
            : 'No pump data yet.'}
        </p>
      </div>
    </div>
  );
}
