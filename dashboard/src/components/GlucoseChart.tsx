import { ResponsiveContainer, Line, Area, XAxis, YAxis, ReferenceLine, ReferenceArea, Tooltip, ComposedChart, CartesianGrid } from 'recharts';
import type { GlucoseReading, GlucoseRange, ChartEventMarker, BasalPoint } from '../types/glucose';
import { getGlucoseColor, formatTimestamp, mergeReadings, DEFAULT_RANGES } from '../utils/glucose';
import { basalRows, eventSlots, glucoseRows, type EventSlot } from '../utils/chartData';
import { useTheme } from '../themes/ThemeContext';
import { useTick } from '../hooks/useTick';
import type { OverlaySettings } from '../hooks/useSettings';
import { formatGlucose, unitLabel, type GlucoseUnits } from '../units';

export type TimeRange = 3 | 6 | 12 | 24;

interface Props {
  history: GlucoseReading[];
  /** plotted as the newest point even if the series hasn't caught up yet, so
   *  the halo dot is by definition the reading shown in the sidebar */
  current?: GlucoseReading | null;
  timeRange: TimeRange;
  onTimeRangeChange: (range: TimeRange) => void;
  ranges?: GlucoseRange;
  chartEvents?: ChartEventMarker[];
  basalSeries?: BasalPoint[];
  /** the pump's last report; basal is only known up to here */
  pumpDataTime?: Date | null;
  overlays?: OverlaySettings;
  units?: GlucoseUnits;
}

interface ChartPoint {
  time: number;          // epoch ms; numeric x-axis
  value: number | null;  // null breaks the line across a data gap
  timeLabel: string;
  color: string;
  basalRate?: number;    // rate in effect at this reading, for the tooltip
}

interface EventRow extends EventSlot {
  laneY: number;  // constant, centers the glyphs in the event lane
}

const TIME_RANGES: TimeRange[] = [3, 6, 12, 24];
const HOUR_MS = 60 * 60 * 1000;
// events closer than this share of the visible range (about one glyph width)
// share a slot in the event lane
const EVENT_SLOT_FRACTION = 1 / 80;
// empty room past the newest reading, as a share of the visible range, so
// the halo dot sits the same distance off the right edge on every view
const RIGHT_PAD_FRACTION = 0.035;

// every lane shares these so their plot areas align vertically
const AXIS_WIDTH = 36;
const LANE_MARGIN = { top: 0, right: 28, left: 0, bottom: 0 };

/** clock-aligned tick positions: :00/:30 for 3h, hourly for 6h, etc. */
function buildTimeTicks(cutoff: number, now: number, timeRange: TimeRange): number[] {
  const stepMs = (timeRange <= 3 ? 0.5 : timeRange <= 6 ? 1 : timeRange <= 12 ? 2 : 4) * HOUR_MS;
  const ticks: number[] = [];
  const tzOffset = new Date(cutoff).getTimezoneOffset() * 60000;
  let t = Math.ceil((cutoff - tzOffset) / stepMs) * stepMs + tzOffset;
  for (; t <= now; t += stepMs) ticks.push(t);
  return ticks;
}

function formatTick(ms: number, timeRange: TimeRange): string {
  const d = new Date(ms);
  if (timeRange <= 3) {
    return d.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' });
  }
  return d.toLocaleTimeString([], { hour: 'numeric' });
}

function CustomDot(props: { cx?: number; cy?: number; payload?: ChartPoint; dotStyle?: string; r?: number; latestTime?: number }) {
  const { cx, cy, payload, dotStyle, r = 3, latestTime } = props;
  if (cx == null || cy == null || !payload) return null;
  const isLatest = latestTime != null && payload.time === latestTime;
  if (dotStyle === 'diamond') {
    const s = isLatest ? 5.5 : 4;
    return (
      <g>
        <polygon
          points={`${cx},${cy - s} ${cx + s},${cy} ${cx},${cy + s} ${cx - s},${cy}`}
          fill={payload.color}
        />
        {isLatest && (
          <polygon
            points={`${cx},${cy - 9} ${cx + 9},${cy} ${cx},${cy + 9} ${cx - 9},${cy}`}
            fill="none" stroke={payload.color} strokeWidth={1.25} opacity={0.6}
          />
        )}
      </g>
    );
  }
  if (isLatest) {
    // current reading: solid dot with a halo ring so the eye lands on "now"
    return (
      <g>
        <circle cx={cx} cy={cy} r={8} fill="none" stroke={payload.color} strokeWidth={1.5} opacity={0.55} />
        <circle cx={cx} cy={cy} r={4.5} fill={payload.color} stroke="none" />
      </g>
    );
  }
  return <circle cx={cx} cy={cy} r={r} fill={payload.color} stroke="none" />;
}

// ~12px glyphs, colored through the theme's css vars
const DROP = 'M6 0.5C6 0.5 1.8 5.6 1.8 8.2A4.2 4.2 0 0 0 10.2 8.2C10.2 5.6 6 0.5 6 0.5Z';

function markerTitle(m: ChartEventMarker): string {
  const time = formatTimestamp(m.t);
  switch (m.type) {
    case 'food': return `${m.units}U${m.carbs != null ? ` (${m.carbs}g)` : ''} ${time}`;
    case 'correction': return `${m.units}U correction ${time}`;
    case 'autoCorrection': return `${m.units}U auto correction ${time}`;
    case 'suspend': return `Suspended ${time}`;
    case 'siteChange': return `Site change ${time}`;
  }
}

function markerGlyph(m: ChartEventMarker) {
  switch (m.type) {
    case 'food':
      return <path d={DROP} fill="var(--accent)" />;
    case 'correction':
      return <path d={DROP} fill="none" stroke="var(--accent)" strokeWidth={1.2} />;
    case 'autoCorrection':
      return (
        <>
          <path d={DROP} fill="none" stroke="var(--accent)" strokeWidth={1.2} />
          <path d="M7.2 4.8 5.4 7H7L5 9.4" fill="none" stroke="var(--accent)" strokeWidth={1} strokeLinecap="round" strokeLinejoin="round" />
        </>
      );
    case 'suspend':
      return (
        <g fill="var(--status-danger)">
          <rect x={3} y={1.5} width={2.2} height={9} rx={0.8} />
          <rect x={6.8} y={1.5} width={2.2} height={9} rx={0.8} />
        </g>
      );
    case 'siteChange':
      return (
        <g stroke="var(--glucose-in-range)" fill="none" strokeWidth={1.2}>
          <circle cx={6} cy={6} r={5} />
          <path d="M6 3.6V8.4M3.6 6H8.4" strokeLinecap="round" />
        </g>
      );
  }
}

function MarkerDot(props: { cx?: number; cy?: number; payload?: EventRow }) {
  const { cx, cy, payload } = props;
  const markers = payload?.markers;
  if (cx == null || cy == null || !markers?.length) return null;
  return (
    <g>
      {markers.map((m, i) => (
        // events sharing a slot fan out horizontally
        <g key={i} transform={`translate(${cx + (i - (markers.length - 1) / 2) * 11 - 6}, ${cy - 6})`}>
          <title>{markerTitle(m)}</title>
          {markerGlyph(m)}
        </g>
      ))}
    </g>
  );
}

function CustomTooltip({ active, payload, units = 'mgdl' }: { active?: boolean; payload?: Array<{ payload: ChartPoint }>; units?: GlucoseUnits }) {
  const data = payload?.[0]?.payload;
  if (!active || !data || data.value == null) return null;
  return (
    <div style={{
      background: 'var(--bg-elevated)',
      border: '1px solid var(--border-strong)',
      borderRadius: 'var(--radius-md)',
      boxShadow: 'var(--shadow-pop)',
      padding: '7px 11px',
    }}>
      <div className="text-base font-semibold tabular-nums" style={{ color: data.color }}>
        {formatGlucose(data.value, units)} <span className="text-xs font-normal" style={{ color: 'var(--text-muted)' }}>{unitLabel(units)}</span>
      </div>
      <div className="text-[11px] tabular-nums" style={{ color: 'var(--text-secondary)' }}>{data.timeLabel}</div>
      {data.basalRate != null && (
        <div className="text-[11px] tabular-nums" style={{ color: 'var(--text-muted)' }}>basal {data.basalRate.toFixed(2)} U/h</div>
      )}
    </div>
  );
}

/** micro-caption in the lane's left axis gutter (which is otherwise empty) */
function LaneLabel({ text }: { text: string }) {
  return (
    <span
      className="absolute left-0 top-1/2 -translate-y-1/2 text-right text-[8px] uppercase tracking-wide select-none"
      style={{ color: 'var(--text-muted)', width: AXIS_WIDTH - 6, opacity: 0.8 }}
    >
      {text}
    </span>
  );
}

export function GlucoseChart({
  history, current, timeRange, onTimeRangeChange, ranges = DEFAULT_RANGES, chartEvents, basalSeries, pumpDataTime, overlays,
  units = 'mgdl',
}: Props) {
  const { theme } = useTheme();
  useTick(60000); // keep the time axis moving when readings stop arriving

  // eslint-disable-next-line react-hooks/purity -- useTick re-renders keep this fresh
  const now = Date.now();
  const cutoff = now - timeRange * 60 * 60 * 1000;
  // fold the current reading into the series so the chart can never trail the big number
  const series = current ? mergeReadings(history, [current]) : history;
  const filtered = series.filter(r => r.timestamp.getTime() >= cutoff);
  // every lane shares this domain; a reading dated a little ahead of the pc
  // clock widens it for all of them, never for one lane alone
  const xMax = Math.max(now, filtered.at(-1)?.timestamp.getTime() ?? now);
  const xDomain: [number, number] = [cutoff, xMax + timeRange * HOUR_MS * RIGHT_PAD_FRACTION];
  // basal is known up to the pump's last report, or its last basal change if
  // that was logged after the report
  const lastBasalChange = basalSeries?.at(-1)?.t.getTime() ?? -Infinity;
  const basalEnd = Math.min(Math.max(pumpDataTime?.getTime() ?? -Infinity, lastBasalChange), xMax);
  const basal = overlays?.basal && basalSeries ? basalRows(basalSeries, cutoff, basalEnd) : [];
  const showBasal = basal.length > 0;

  if (filtered.length === 0) {
    return (
      <div className="flex flex-col h-full">
        <ChartHeader timeRange={timeRange} onTimeRangeChange={onTimeRangeChange} showBasal={showBasal} />
        <div className="flex-1 flex items-center justify-center text-sm" style={{ color: 'var(--text-muted)' }}>
          No glucose data for this range
        </div>
      </div>
    );
  }

  const data: ChartPoint[] = glucoseRows(filtered).map(row => ({
    ...row,
    timeLabel: row.value == null ? '' : formatTimestamp(new Date(row.time)),
    color: row.value == null ? 'transparent' : getGlucoseColor(row.value, ranges),
  }));
  const latestTime = filtered[filtered.length - 1].timestamp.getTime();

  const maxBasal = Math.max(0, ...basal.map(b => b.rate));
  if (basal.length) {
    // tooltip: the rate in effect at each reading the basal lane covers
    let bi = 0;
    let rate: number | undefined;
    for (const p of data) {
      if (p.time > basalEnd) break;
      while (bi < basal.length && basal[bi].time <= p.time) rate = basal[bi++].rate;
      p.basalRate = rate;
    }
  }

  const typeVisible = (t: ChartEventMarker['type']): boolean =>
    t === 'food' ? !!overlays?.boluses
    : t === 'correction' || t === 'autoCorrection' ? !!overlays?.corrections
    : t === 'suspend' ? !!overlays?.suspends
    : !!overlays?.siteChanges;
  const events: EventRow[] = eventSlots(
    (chartEvents ?? []).filter(e => typeVisible(e.type) && e.t.getTime() >= cutoff && e.t.getTime() <= xMax),
    timeRange * HOUR_MS * EVENT_SLOT_FRACTION,
  ).map(slot => ({ ...slot, laneY: 0.5 }));
  const showEvents = events.length > 0;

  const values = filtered.map(r => r.value);
  const minVal = Math.min(40, ...values);
  const maxVal = Math.max(230, ...values);
  const yMax = maxVal > 230 ? Math.ceil((maxVal + 10) / 10) * 10 : 230;

  // y ticks: floor, thresholds, midpoint, ceiling — always meaningful lines
  const mid = Math.round((ranges.low + ranges.high) / 2 / 5) * 5;
  const yTicks = Array.from(new Set([40, ranges.low, mid, ranges.high, yMax])).sort((a, b) => a - b);

  const timeTicks = buildTimeTicks(cutoff, now, timeRange);
  const dotRadius = timeRange >= 12 ? 2 : 3;
  const axisColor = theme.vars['--text-muted'] || '#475569';

  return (
    <div className="flex flex-col h-full">
      <ChartHeader timeRange={timeRange} onTimeRangeChange={onTimeRangeChange} showBasal={showBasal} />

      {/* lane 1: glucose — the main event, gets all remaining height */}
      <div className="flex-1 min-h-0">
        <ResponsiveContainer width="100%" height="100%">
          <ComposedChart data={data} margin={{ ...LANE_MARGIN, top: 5 }}>
            {theme.chartGlow && (
              <defs>
                <filter id="chartGlow">
                  <feGaussianBlur stdDeviation="2" result="b" />
                  <feMerge><feMergeNode in="b" /><feMergeNode in="SourceGraphic" /></feMerge>
                </filter>
              </defs>
            )}

            <CartesianGrid horizontal vertical={false} stroke="var(--chart-grid)" />

            <XAxis dataKey="time" type="number" scale="time" domain={xDomain} allowDataOverflow ticks={timeTicks} hide />
            <YAxis
              domain={[minVal, yMax]} ticks={yTicks} width={AXIS_WIDTH}
              tickFormatter={(v: number) => formatGlucose(v, units)}
              stroke={axisColor} fontSize={10} tickLine={false} axisLine={false}
            />

            <ReferenceArea y1={ranges.low} y2={ranges.high} fill="var(--chart-band)" stroke="none" ifOverflow="hidden" />
            <ReferenceLine y={ranges.high} stroke="var(--glucose-high)" strokeOpacity={0.45} strokeDasharray="5 4" />
            <ReferenceLine y={ranges.low} stroke="var(--glucose-low)" strokeOpacity={0.45} strokeDasharray="5 4" />

            <Tooltip content={<CustomTooltip units={units} />} cursor={{ stroke: 'var(--border-strong)', strokeWidth: 1 }} />

            <Line
              type="monotone" dataKey="value"
              stroke="var(--chart-line)"
              strokeWidth={1.75}
              strokeOpacity={0.9}
              dot={(props: Record<string, unknown>) => (
                <CustomDot
                  {...(props as { cx?: number; cy?: number; payload?: ChartPoint })}
                  dotStyle={theme.dotStyle} r={dotRadius} latestTime={latestTime}
                />
              )}
              activeDot={{ r: 5, stroke: 'var(--chart-line)', strokeWidth: 2, fill: 'var(--bg-elevated)' }}
              filter={theme.chartGlow ? 'url(#chartGlow)' : undefined}
              isAnimationActive={false}
            />
          </ComposedChart>
        </ResponsiveContainer>
      </div>

      {/* lane 2: bolus/correction/suspend/site-change icons */}
      {showEvents && (
        <div className="relative flex-shrink-0" style={{ height: 26, borderTop: '1px solid var(--border)' }}>
          <ResponsiveContainer width="100%" height="100%">
            <ComposedChart data={events} margin={LANE_MARGIN}>
              <XAxis dataKey="time" type="number" scale="time" domain={xDomain} allowDataOverflow hide />
              <YAxis domain={[0, 1]} width={AXIS_WIDTH} tick={false} tickLine={false} axisLine={false} />
              <Line
                dataKey="laneY" stroke="none" isAnimationActive={false}
                dot={(props: Record<string, unknown>) => <MarkerDot {...(props as { cx?: number; cy?: number; payload?: EventRow })} />}
                activeDot={false}
              />
            </ComposedChart>
          </ResponsiveContainer>
          <LaneLabel text="Events" />
        </div>
      )}

      {/* lane 3: basal delivery on its own track */}
      {showBasal && (
        <div className="relative flex-shrink-0" style={{ height: 44, borderTop: '1px solid var(--border)' }}>
          <ResponsiveContainer width="100%" height="100%">
            <ComposedChart data={basal} margin={{ ...LANE_MARGIN, top: 4 }}>
              <XAxis dataKey="time" type="number" scale="time" domain={xDomain} allowDataOverflow hide />
              <YAxis domain={[0, Math.max(maxBasal, 0.1) * 1.15]} width={AXIS_WIDTH} tick={false} tickLine={false} axisLine={false} />
              <Area
                dataKey="rate" type="stepAfter"
                fill="var(--chart-basal)" fillOpacity={0.18}
                stroke="var(--chart-basal)" strokeOpacity={0.5} strokeWidth={1}
                isAnimationActive={false}
              />
            </ComposedChart>
          </ResponsiveContainer>
          <LaneLabel text="Basal" />
        </div>
      )}

      {/* time axis lane: always present, always aligned with the lanes above */}
      <div className="flex-shrink-0" style={{ height: 22 }}>
        <ResponsiveContainer width="100%" height="100%">
          <ComposedChart data={data} margin={LANE_MARGIN}>
            <XAxis
              dataKey="time" type="number" scale="time" domain={xDomain} allowDataOverflow
              ticks={timeTicks} tickFormatter={(ms: number) => formatTick(ms, timeRange)}
              stroke={axisColor} fontSize={10} tickLine={false} axisLine={false}
            />
            <YAxis domain={[0, 1]} width={AXIS_WIDTH} tick={false} tickLine={false} axisLine={false} />
          </ComposedChart>
        </ResponsiveContainer>
      </div>
    </div>
  );
}

function LegendDot({ color }: { color: string }) {
  return <span className="inline-block w-2 h-2 rounded-full" style={{ background: color }} />;
}

function ChartHeader({ timeRange, onTimeRangeChange, showBasal }: { timeRange: TimeRange; onTimeRangeChange: (r: TimeRange) => void; showBasal: boolean }) {
  return (
    <div className="flex items-center justify-between mb-1.5 px-1">
      <div className="flex items-center gap-1">
        {TIME_RANGES.map(r => (
          <button
            key={r}
            onClick={() => onTimeRangeChange(r)}
            aria-pressed={r === timeRange}
            className="px-2.5 py-1 rounded-md text-[11px] font-medium transition-colors cursor-pointer"
            style={{
              background: r === timeRange ? 'var(--pill-accent-bg)' : 'transparent',
              color: r === timeRange ? 'var(--pill-accent-text)' : 'var(--text-muted)',
              border: r === timeRange ? '1px solid var(--pill-accent-border)' : '1px solid transparent',
            }}
          >
            {r}h
          </button>
        ))}
      </div>
      <div className="flex items-center gap-3 text-[10px]" style={{ color: 'var(--text-muted)' }}>
        <span className="flex items-center gap-1"><LegendDot color="var(--glucose-in-range)" /> In range</span>
        <span className="flex items-center gap-1"><LegendDot color="var(--glucose-high)" /> High</span>
        <span className="flex items-center gap-1"><LegendDot color="var(--glucose-low)" /> Low</span>
        {showBasal && (
          <span className="flex items-center gap-1">
            <span className="inline-block w-3 h-2 rounded-[2px]" style={{ background: 'var(--chart-basal)', opacity: 0.35 }} />
            Basal
          </span>
        )}
      </div>
    </div>
  );
}
