import { ResponsiveContainer, Line, Bar, XAxis, YAxis, ReferenceLine, Tooltip, ComposedChart } from 'recharts';
import type { GlucoseReading, GlucoseRange, ChartEventMarker, BasalPoint } from '../types/glucose';
import { getGlucoseColor, formatTimestamp, DEFAULT_RANGES } from '../utils/glucose';
import { useTheme } from '../themes/ThemeContext';
import type { OverlaySettings } from '../hooks/useSettings';

export type TimeRange = 3 | 6 | 12 | 24;

interface Props {
  history: GlucoseReading[];
  timeRange: TimeRange;
  onTimeRangeChange: (range: TimeRange) => void;
  ranges?: GlucoseRange;
  chartEvents?: ChartEventMarker[];
  basalSeries?: BasalPoint[];
  overlays?: OverlaySettings;
}

interface ChartPoint {
  timeLabel: string;
  time: number;       // epoch ms, for overlay bucketing
  value: number;
  color: string;
  basalRate?: number; // most recent basal rate at-or-before this point
  markerY?: number;   // constant, pins event markers near the chart top
  markers?: ChartEventMarker[];
}

const TIME_RANGES: TimeRange[] = [3, 6, 12, 24];

function CustomDot(props: { cx?: number; cy?: number; payload?: ChartPoint; dotStyle?: string }) {
  const { cx, cy, payload, dotStyle } = props;
  if (cx == null || cy == null || !payload) return null;
  if (dotStyle === 'diamond') {
    return (
      <polygon
        points={`${cx},${cy - 4} ${cx + 4},${cy} ${cx},${cy + 4} ${cx - 4},${cy}`}
        fill={payload.color}
      />
    );
  }
  return <circle cx={cx} cy={cy} r={3} fill={payload.color} stroke="none" />;
}

// original simple glyphs, ~12px, single accent-driven colors via css vars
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
        <g fill="var(--glucose-urgent)">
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

function MarkerDot(props: { cx?: number; cy?: number; payload?: ChartPoint }) {
  const { cx, cy, payload } = props;
  const markers = payload?.markers;
  if (cx == null || cy == null || !markers?.length) return null;
  return (
    <g>
      {markers.map((m, i) => (
        // multiple markers on one bucket fan out horizontally
        <g key={i} transform={`translate(${cx + (i - (markers.length - 1) / 2) * 11 - 6}, ${cy - 6})`}>
          <title>{markerTitle(m)}</title>
          {markerGlyph(m)}
        </g>
      ))}
    </g>
  );
}

function CustomTooltip({ active, payload }: { active?: boolean; payload?: Array<{ payload: ChartPoint }> }) {
  if (!active || !payload?.[0]) return null;
  const data = payload[0].payload;
  return (
    <div style={{ background: 'var(--bg-secondary)', border: '1px solid var(--border)', borderRadius: '8px', padding: '6px 10px' }}>
      <div className="text-lg font-semibold" style={{ color: data.color }}>{data.value} mg/dL</div>
      <div className="text-xs" style={{ color: 'var(--text-muted)' }}>{data.timeLabel}</div>
    </div>
  );
}

export function GlucoseChart({ history, timeRange, onTimeRangeChange, ranges = DEFAULT_RANGES, chartEvents, basalSeries, overlays }: Props) {
  const { theme } = useTheme();

  // eslint-disable-next-line react-hooks/purity -- re-renders on new readings keep this fresh
  const cutoff = Date.now() - timeRange * 60 * 60 * 1000;
  const filtered = history.filter(r => r.timestamp.getTime() >= cutoff);

  if (filtered.length === 0) {
    return (
      <div className="flex flex-col h-full">
        <ChartHeader timeRange={timeRange} onTimeRangeChange={onTimeRangeChange} />
        <div className="flex-1 flex items-center justify-center text-sm" style={{ color: 'var(--text-muted)' }}>
          No glucose data for this range
        </div>
      </div>
    );
  }

  const data: ChartPoint[] = filtered.map(r => ({
    timeLabel: formatTimestamp(r.timestamp),
    time: r.timestamp.getTime(),
    value: r.value,
    color: getGlucoseColor(r.value, ranges),
  }));

  // basal band: bucket the series to the chart points, each point carries the
  // most recent rate at-or-before its time (both lists are chronological)
  const showBasal = !!overlays?.basal && !!basalSeries?.length;
  let maxBasal = 0;
  if (showBasal && basalSeries) {
    let bi = 0;
    let rate: number | undefined;
    for (const p of data) {
      while (bi < basalSeries.length && basalSeries[bi].t.getTime() <= p.time) {
        rate = basalSeries[bi].rate;
        bi++;
      }
      if (rate != null) {
        p.basalRate = rate;
        if (rate > maxBasal) maxBasal = rate;
      }
    }
  }

  // event markers: bucket each visible event to the nearest chart point
  const typeVisible = (t: ChartEventMarker['type']): boolean =>
    t === 'food' ? !!overlays?.boluses
    : t === 'correction' || t === 'autoCorrection' ? !!overlays?.corrections
    : t === 'suspend' ? !!overlays?.suspends
    : !!overlays?.siteChanges;
  const visibleEvents = (chartEvents ?? []).filter(e => typeVisible(e.type) && e.t.getTime() >= cutoff);
  const showMarkers = visibleEvents.length > 0;
  if (showMarkers) {
    for (const p of data) p.markerY = 0.93;
    for (const e of visibleEvents) {
      const t = e.t.getTime();
      let best = 0;
      for (let i = 1; i < data.length; i++) {
        if (Math.abs(data[i].time - t) < Math.abs(data[best].time - t)) best = i;
      }
      (data[best].markers ??= []).push(e);
    }
  }

  const values = data.map(d => d.value);
  const minVal = values.length ? Math.min(40, ...values) : 40;
  const maxVal = values.length ? Math.max(220, ...values) : 220;
  const tickGap = timeRange <= 3 ? 60 : timeRange <= 6 ? 80 : timeRange <= 12 ? 100 : 120;
  const axisColor = theme.vars['--text-muted'] || '#475569';
  const refHighColor = (theme.vars['--glucose-high'] || '#f97316') + '80';
  const refLowColor = (theme.vars['--glucose-low'] || '#3b82f6') + '80';

  return (
    <div className="flex flex-col h-full">
      <ChartHeader timeRange={timeRange} onTimeRangeChange={onTimeRangeChange} />
      <div className="flex-1 min-h-0">
        <ResponsiveContainer width="100%" height="100%">
          <ComposedChart data={data} margin={{ top: 5, right: 28, left: -10, bottom: 0 }} barCategoryGap={0} barGap={0}>
            {theme.chartGlow && (
              <defs>
                <filter id="chartGlow">
                  <feGaussianBlur stdDeviation="2" result="b" />
                  <feMerge><feMergeNode in="b" /><feMergeNode in="SourceGraphic" /></feMerge>
                </filter>
                <linearGradient id="chartFillGrad" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="0%" stopColor={theme.chartFill} stopOpacity={0.12} />
                  <stop offset="100%" stopColor={theme.chartFill} stopOpacity={0} />
                </linearGradient>
              </defs>
            )}

            <XAxis dataKey="timeLabel" stroke={axisColor} fontSize={10} tickLine={false} axisLine={false}
              interval="preserveStartEnd" minTickGap={tickGap} />
            <YAxis domain={[minVal, maxVal]} stroke={axisColor} fontSize={10} tickLine={false}
              axisLine={false} ticks={[50, 70, 95, 140, 180, 220]} />

            <ReferenceLine y={ranges.high} stroke={refHighColor} strokeDasharray="6 3" />
            <ReferenceLine y={ranges.low} stroke={refLowColor} strokeDasharray="6 3" />

            <Tooltip content={<CustomTooltip />} />

            {/* basal band: domain 5x the max rate keeps it in the bottom fifth */}
            {showBasal && <YAxis yAxisId="basal" orientation="right" hide domain={[0, Math.max(maxBasal, 0.1) * 5]} />}
            {showBasal && (
              <Bar yAxisId="basal" dataKey="basalRate" fill="var(--accent)" fillOpacity={0.35}
                stroke="none" isAnimationActive={false} tooltipType="none" />
            )}

            <Line
              type="monotone" dataKey="value"
              stroke={theme.chartStroke}
              strokeWidth={2}
              dot={(props: Record<string, unknown>) => <CustomDot {...(props as { cx?: number; cy?: number; payload?: ChartPoint })} dotStyle={theme.dotStyle} />}
              activeDot={{ r: 5, stroke: theme.chartStroke, strokeWidth: 2, fill: '#fff' }}
              connectNulls
              filter={theme.chartGlow ? 'url(#chartGlow)' : undefined}
            />

            {/* invisible line pinned near the top carries the event glyphs */}
            {showMarkers && <YAxis yAxisId="marker" orientation="right" hide domain={[0, 1]} />}
            {showMarkers && (
              <Line yAxisId="marker" dataKey="markerY" stroke="none" isAnimationActive={false}
                dot={(props: Record<string, unknown>) => <MarkerDot {...(props as { cx?: number; cy?: number; payload?: ChartPoint })} />}
                activeDot={false} tooltipType="none" />
            )}
          </ComposedChart>
        </ResponsiveContainer>
      </div>
    </div>
  );
}

function ChartHeader({ timeRange, onTimeRangeChange }: { timeRange: TimeRange; onTimeRangeChange: (r: TimeRange) => void }) {
  return (
    <div className="flex items-center justify-between mb-1 px-1">
      <div className="flex items-center gap-1">
        {TIME_RANGES.map(r => (
          <button
            key={r}
            onClick={() => onTimeRangeChange(r)}
            className="px-2 py-0.5 rounded text-[10px] font-medium transition-colors"
            style={{
              background: r === timeRange ? 'var(--pill-accent-bg)' : 'transparent',
              color: r === timeRange ? 'var(--accent)' : 'var(--text-muted)',
              border: r === timeRange ? '1px solid var(--pill-accent-border)' : '1px solid transparent',
            }}
          >
            {r}h
          </button>
        ))}
      </div>
      <div className="flex items-center gap-2 text-[10px]" style={{ color: 'var(--text-muted)' }}>
        <span>High/Low</span>
      </div>
    </div>
  );
}