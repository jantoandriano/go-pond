"use client";

import { useEffect, useState } from "react";
import {
  Area,
  CartesianGrid,
  ComposedChart,
  Line,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { METRICS, type HistoryPoint, type Metric } from "../../api";

const HOUR = 3_600_000;

type Props = { points: HistoryPoint[]; start: string; end: string; slotSeconds: number };
type Row = { at: number; avg: number | null; range: [number, number] | null };

const time = (at: number) =>
  new Date(at).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" });
const day = (at: number) =>
  new Date(at).toLocaleDateString("en-GB", { day: "numeric", month: "short" });

/** Every 4 hours for a day, every midnight for a week, on the viewer's clock. */
function ticks(start: number, end: number, week: boolean) {
  const result = [];
  const at = new Date(start);
  at.setHours(0, 0, 0, 0);
  while (at.getTime() <= end) {
    if (at.getTime() >= start) result.push(at.getTime());
    at.setHours(at.getHours() + (week ? 24 : 4));
  }
  return result;
}

/** Round axis values (steps of 1, 2 or 5) that cover every reading. */
function valueTicks(rows: Row[]) {
  const values = rows.flatMap((row) => row.range ?? []);
  const low = Math.min(...values);
  const high = Math.max(...values);
  const rough = (high - low || 1) / 4;
  const power = 10 ** Math.floor(Math.log10(rough));
  const step = power * ([1, 2, 5].find((size) => size * power >= rough) ?? 10);
  const first = Math.floor(low / step);
  const last = Math.max(Math.ceil(high / step), first + 1);
  return Array.from({ length: last - first + 1 }, (_, i) =>
    Number(((first + i) * step).toPrecision(6)),
  );
}

function MetricChart({ metric, points, start, end, slotSeconds }: Props & { metric: Metric }) {
  const { key, label, unit, digits } = metric;
  const from = Date.parse(start);
  const to = Date.parse(end);
  const week = to - from > 25 * HOUR;
  const rows: Row[] = points.map((point) => {
    const value = point[key];
    return {
      at: Date.parse(point.at),
      avg: value && value.avg,
      range: value && [value.min, value.max],
    };
  });
  const yTicks = valueTicks(rows);
  const show = (value: number) => `${value.toFixed(digits)} ${unit}`.trim();

  return (
    <section className="card chart">
      <h2>
        {label} {unit && <small>{unit}</small>}
      </h2>
      <ResponsiveContainer width="100%" height={200}>
        <ComposedChart data={rows} syncId="pond" syncMethod="value" margin={{ top: 8, right: 8 }}>
          <CartesianGrid vertical={false} stroke="var(--line)" />
          <XAxis
            dataKey="at"
            type="number"
            domain={[from, to]}
            ticks={ticks(from, to, week)}
            tickFormatter={week ? day : time}
            stroke="var(--line)"
            tick={{ fill: "var(--muted)", fontSize: 12 }}
          />
          <YAxis
            domain={[yTicks[0], yTicks[yTicks.length - 1]]}
            ticks={yTicks}
            interval={0}
            width={44}
            axisLine={false}
            tickLine={false}
            tick={{ fill: "var(--muted)", fontSize: 12 }}
          />
          <Tooltip
            cursor={{ stroke: "var(--muted)" }}
            content={({ active, payload }) => {
              const row = payload?.[0]?.payload as Row | undefined;
              if (!active || !row || row.avg === null || !row.range) return null;
              return (
                <div className="tooltip">
                  <strong>{show(row.avg)}</strong>
                  <div>
                    {show(row.range[0])} to {show(row.range[1])}
                  </div>
                  <div>
                    {day(row.at)}, {time(row.at)} to {time(row.at + slotSeconds * 1000)}
                  </div>
                </div>
              );
            }}
          />
          <Area
            dataKey="range"
            stroke="none"
            fill="var(--series)"
            fillOpacity={0.15}
            activeDot={false}
            isAnimationActive={false}
          />
          <Line
            dataKey="avg"
            stroke="var(--series)"
            strokeWidth={2}
            isAnimationActive={false}
            // A lone value between two gaps has no line to sit on, so draw it as a dot.
            dot={({ key: dotKey, cx, cy, index }) =>
              rows[index]?.avg != null && rows[index - 1]?.avg == null && rows[index + 1]?.avg == null ? (
                <circle key={dotKey} cx={cx} cy={cy} r={4} fill="var(--series)" />
              ) : (
                <g key={dotKey} />
              )
            }
          />
        </ComposedChart>
      </ResponsiveContainer>
    </section>
  );
}

export function Charts(props: Props) {
  // Times use the viewer's time zone, which the server doesn't know.
  const [ready, setReady] = useState(false);
  useEffect(() => setReady(true), []);
  if (!ready) return <p>Loading charts…</p>;

  const measured = METRICS.filter(({ key }) => props.points.some((point) => point[key]));
  const missing = METRICS.filter((metric) => !measured.includes(metric));
  return (
    <>
      <div className="charts">
        {measured.map((metric) => (
          <MetricChart key={metric.key} metric={metric} {...props} />
        ))}
      </div>
      {missing.length > 0 && (
        <p className="note">No data in this period: {missing.map((m) => m.label).join(", ")}.</p>
      )}
      <details className="note">
        <summary>Show averages as a table</summary>
        <div className="scroll">
          <table>
            <thead>
              <tr>
                <th>From</th>
                {measured.map(({ key, label, unit }) => (
                  <th key={key}>
                    {label} {unit}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {props.points.toReversed().map((point) => (
                <tr key={point.at}>
                  <td>
                    {day(Date.parse(point.at))}, {time(Date.parse(point.at))}
                  </td>
                  {measured.map(({ key, digits }) => (
                    <td key={key}>{point[key]?.avg.toFixed(digits) ?? "no data"}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
    </>
  );
}
