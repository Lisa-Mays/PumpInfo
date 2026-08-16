import { ResponsiveContainer, Line, XAxis, YAxis, ReferenceLine, Tooltip, ComposedChart } from 'recharts';
import type { GlucoseReading, GlucoseRange } from '../types/glucose';
import { getGlucoseColor, formatTimestamp, DEFAULT_RANGES } from '../utils/glucose';
import { useTheme } from '../themes/ThemeContext';

export type TimeRange = 3 | 6 | 12 | 24;

interface Props {
  history: GlucoseReading[];
  timeRange: TimeRange;
  onTimeRangeChange: (range: TimeRange) => void;
  ranges?: GlucoseRange;
}

interface ChartPoint {
  timeLabel: string;
  value: number;
  color: string;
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

export function GlucoseChart({ history, timeRange, onTimeRangeChange, ranges = DEFAULT_RANGES }: Props) {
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
    value: r.value,
    color: getGlucoseColor(r.value, ranges),
  }));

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
          <ComposedChart data={data} margin={{ top: 5, right: 28, left: -10, bottom: 0 }}>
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

            <Line
              type="monotone" dataKey="value"
              stroke={theme.chartStroke}
              strokeWidth={2}
              dot={(props: Record<string, unknown>) => <CustomDot {...(props as { cx?: number; cy?: number; payload?: ChartPoint })} dotStyle={theme.dotStyle} />}
              activeDot={{ r: 5, stroke: theme.chartStroke, strokeWidth: 2, fill: '#fff' }}
              connectNulls
              filter={theme.chartGlow ? 'url(#chartGlow)' : undefined}
            />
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