// trends: the glucose chart at full height, the description of the recent
// pattern, the 24-hour average and time in range, and the zones the chart is
// coloured by with the share of the day spent in each

import type { ReactNode } from 'react';
import type { GlucoseRange, GlucoseReading } from '../types/glucose';
import { calculateAverageBG, calculateTimeInRange, coverageHours, zoneShares, DEFAULT_RANGES } from '../utils/glucose';
import { formatGlucose, unitLabel, type GlucoseUnits } from '../units';
import { zoneRows } from '../utils/zones';

const FULL_COVERAGE_HOURS = 20;

interface Props {
  chart: ReactNode;
  history: GlucoseReading[];
  current: GlucoseReading | null;
  summary: string | null;
  ranges?: GlucoseRange;
  units: GlucoseUnits;
}

function Card({ title, aside, children }: { title: string; aside?: ReactNode; children: ReactNode }) {
  return (
    <div className="surface-card flex flex-col gap-2" style={{ padding: '10px 14px' }}>
      <div className="flex items-baseline justify-between">
        <h2 className="text-[11px] font-semibold uppercase tracking-[0.08em]" style={{ color: 'var(--text-muted)', margin: 0 }}>{title}</h2>
        {aside && <span className="text-[11px]" style={{ color: 'var(--text-muted)' }}>{aside}</span>}
      </div>
      {children}
    </div>
  );
}

export function TrendsView({ chart, history, current, summary, ranges = DEFAULT_RANGES, units }: Props) {
  // eslint-disable-next-line react-hooks/purity -- re-renders on new readings keep this fresh
  const now = Date.now();
  const day = history.filter(r => now - r.timestamp.getTime() <= 24 * 3600_000);
  const avg = calculateAverageBG(day);
  const tir = calculateTimeInRange(day, ranges);
  const shares = zoneShares(day, ranges);
  const hours = coverageHours(day, now);
  const partial = hours < FULL_COVERAGE_HOURS;
  const unit = unitLabel(units);
  const pattern = summary
    ?? (!current ? 'No readings yet.' : 'No clear pattern to describe right now.');

  return (
    <div className="flex flex-1 min-h-0 gap-3" style={{ padding: '10px 12px' }}>
      <div className="flex-1 min-w-0 surface-card" style={{ padding: '10px 12px 8px 8px' }}>{chart}</div>
      <div className="flex flex-col gap-2.5 overflow-y-auto" style={{ width: 'clamp(260px, 28vw, 360px)', flexShrink: 0 }}>
        <Card title="Recent pattern">
          <p className="text-[14px] leading-snug" style={{ margin: 0, color: summary ? 'var(--text-primary)' : 'var(--text-secondary)' }}>{pattern}</p>
        </Card>
        <div className="grid grid-cols-2 gap-2.5">
          <Card title="24-hour average">
            <span className="text-[22px] font-semibold tabular-nums" style={{ color: avg == null ? 'var(--text-muted)' : 'var(--text-primary)' }}>
              {avg == null ? '---' : formatGlucose(avg, units)}
              {avg != null && <span className="ml-1 text-[12px] font-normal" style={{ color: 'var(--text-muted)' }}>{unit}</span>}
            </span>
            <span className="text-[11px]" style={{ color: 'var(--text-muted)' }}>
              {avg == null ? 'Not enough readings' : partial ? `From ${hours} h of readings` : 'Last 24 hours'}
            </span>
          </Card>
          <Card title="Time in range">
            <span className="text-[22px] font-semibold tabular-nums"
              style={{ color: tir == null ? 'var(--text-muted)' : tir >= 70 ? 'var(--glucose-in-range)' : 'var(--text-primary)' }}>
              {tir == null ? '---' : `${tir}`}
              {tir != null && <span className="ml-0.5 text-[12px] font-normal" style={{ color: 'var(--text-muted)' }}>%</span>}
            </span>
            {tir != null && (
              <div className="rounded-full overflow-hidden" style={{ height: 5, background: 'var(--pill-border)' }} aria-hidden>
                <div style={{ width: `${Math.min(100, Math.max(0, tir))}%`, height: '100%', background: 'var(--glucose-in-range)' }} />
              </div>
            )}
            <span className="text-[11px]" style={{ color: 'var(--text-muted)' }}>
              {tir == null ? 'Not enough readings' : `${formatGlucose(ranges.low, units)}–${formatGlucose(ranges.high, units)} · goal 70%+`}
            </span>
          </Card>
        </div>
        <Card title="Glucose zones" aside={`${unit} · share of last 24 h`}>
          <div className="flex flex-col gap-1.5">
            {zoneRows(ranges, units).map(row => (
              <div key={row.zone} className="flex items-center gap-2.5">
                <span className="rounded-full flex-shrink-0" style={{ width: 9, height: 9, background: row.color }} aria-hidden />
                <span className="text-[13px] flex-1" style={{ color: 'var(--text-primary)' }}>{row.title}</span>
                <span className="text-[12px] tabular-nums" style={{ color: 'var(--text-secondary)' }}>{row.range}</span>
                <span className="text-[12px] font-semibold tabular-nums text-right" style={{ width: 38, color: 'var(--text-primary)' }}>
                  {shares ? `${shares[row.zone]}%` : '---'}
                </span>
              </div>
            ))}
          </div>
          <p className="text-[11px] leading-snug" style={{ margin: 0, color: 'var(--text-muted)' }}>
            The chart's colours and the time-in-range figure use these. Low and high come from your pump profile when it reports them.
          </p>
        </Card>
      </div>
    </div>
  );
}
