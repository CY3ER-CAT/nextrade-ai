import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Legend,
  Line,
  LineChart,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { money, number, pct } from "../lib/format";

const GRID = "rgba(26,38,56,.55)";
const AXIS = "#6f8098";
const TOOLTIP_STYLE = {
  background: "#0b1421",
  border: "1px solid #1a2638",
  borderRadius: 10,
  fontSize: 11,
  color: "#e8eef8",
};

export function EquityChart({
  data,
  height = 260,
  color = "#35e6ac",
  valueKey = "equity",
}: {
  data: Array<Record<string, any>>;
  height?: number;
  color?: string;
  valueKey?: string;
}) {
  if (!data || data.length === 0) {
    return <div className="empty-state" style={{ minHeight: height }}>No history captured yet.</div>;
  }
  return (
    <ResponsiveContainer width="100%" height={height}>
      <AreaChart data={data} margin={{ top: 8, right: 10, left: 0, bottom: 0 }}>
        <defs>
          <linearGradient id={`fill-${valueKey}`} x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor={color} stopOpacity={0.32} />
            <stop offset="100%" stopColor={color} stopOpacity={0.01} />
          </linearGradient>
        </defs>
        <CartesianGrid stroke={GRID} strokeDasharray="3 3" vertical={false} />
        <XAxis dataKey="label" tick={{ fill: AXIS, fontSize: 10 }} axisLine={false} tickLine={false} minTickGap={40} />
        <YAxis
          domain={["auto", "auto"]}
          tick={{ fill: AXIS, fontSize: 10 }}
          axisLine={false}
          tickLine={false}
          width={62}
          tickFormatter={(value: number) => `$${number(value, 0)}`}
        />
        <Tooltip
          contentStyle={TOOLTIP_STYLE}
          formatter={(value: number) => [money(value), valueKey]}
          labelStyle={{ color: "#8090a8" }}
        />
        <Area
          type="monotone"
          dataKey={valueKey}
          stroke={color}
          strokeWidth={1.8}
          fill={`url(#fill-${valueKey})`}
          dot={false}
          isAnimationActive={false}
        />
      </AreaChart>
    </ResponsiveContainer>
  );
}

export function SparkLine({
  data,
  color = "#35e6ac",
  height = 46,
}: {
  data: Array<{ value: number }>;
  color?: string;
  height?: number;
}) {
  if (!data || data.length === 0) return <div style={{ height }} />;
  return (
    <ResponsiveContainer width="100%" height={height}>
      <LineChart data={data}>
        <Line type="monotone" dataKey="value" stroke={color} strokeWidth={1.6} dot={false} isAnimationActive={false} />
      </LineChart>
    </ResponsiveContainer>
  );
}

export function DistributionBar({
  positive,
  neutral,
  negative,
}: {
  positive: number;
  neutral: number;
  negative: number;
}) {
  const total = Math.max(1, positive + neutral + negative);
  return (
    <div style={{ display: "flex", height: 10, borderRadius: 99, overflow: "hidden", background: "rgba(255,255,255,.05)" }}>
      <span style={{ width: `${(positive / total) * 100}%`, background: "var(--green)" }} />
      <span style={{ width: `${(neutral / total) * 100}%`, background: "#52627a" }} />
      <span style={{ width: `${(negative / total) * 100}%`, background: "var(--red)" }} />
    </div>
  );
}

const ALLOCATION_COLORS = ["#35e6ac", "#79d4fb", "#a78bfa", "#f2c45a", "#ff9a6b", "#4ade80", "#f472b6"];

export function AllocationPie({
  data,
  height = 240,
}: {
  data: Array<{ name: string; value: number }>;
  height?: number;
}) {
  if (!data || data.length === 0) {
    return <div className="empty-state" style={{ minHeight: height }}>No open positions to allocate.</div>;
  }
  return (
    <ResponsiveContainer width="100%" height={height}>
      <PieChart>
        <Pie data={data} dataKey="value" nameKey="name" innerRadius="58%" outerRadius="82%" paddingAngle={3}>
          {data.map((entry, index) => (
            <Cell key={entry.name} fill={ALLOCATION_COLORS[index % ALLOCATION_COLORS.length]} stroke="transparent" />
          ))}
        </Pie>
        <Tooltip contentStyle={TOOLTIP_STYLE} formatter={(value: number) => money(value)} />
        <Legend
          verticalAlign="bottom"
          iconType="circle"
          formatter={(value: string) => <span style={{ fontSize: 10.5, color: "#9fb0c6" }}>{value}</span>}
        />
      </PieChart>
    </ResponsiveContainer>
  );
}

export function PercentLine({
  data,
  height = 200,
  color = "#ff6b81",
  invert = false,
}: {
  data: number[];
  height?: number;
  color?: string;
  invert?: boolean;
}) {
  if (!data || data.length === 0) {
    return <div className="empty-state" style={{ minHeight: height }}>No curve captured.</div>;
  }
  const points = data.map((value, index) => ({ index, value: invert ? -Math.abs(value) : value }));
  return (
    <ResponsiveContainer width="100%" height={height}>
      <AreaChart data={points} margin={{ top: 6, right: 8, left: -20, bottom: 0 }}>
        <defs>
          <linearGradient id={`pct-fill-${invert}`} x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor={color} stopOpacity={0.3} />
            <stop offset="100%" stopColor={color} stopOpacity={0.01} />
          </linearGradient>
        </defs>
        <CartesianGrid stroke={GRID} strokeDasharray="3 3" vertical={false} />
        <XAxis dataKey="index" tick={{ fill: AXIS, fontSize: 9 }} axisLine={false} tickLine={false} minTickGap={50} />
        <YAxis tick={{ fill: AXIS, fontSize: 10 }} axisLine={false} tickLine={false} tickFormatter={(value: number) => `${value.toFixed(1)}%`} />
        <Tooltip contentStyle={TOOLTIP_STYLE} formatter={(value: number) => pct(value)} labelFormatter={(value) => `Point ${value}`} />
        <Area type="monotone" dataKey="value" stroke={color} strokeWidth={1.6} fill={`url(#pct-fill-${invert})`} dot={false} isAnimationActive={false} />
      </AreaChart>
    </ResponsiveContainer>
  );
}

export function MetricBars({
  data,
  height = 200,
}: {
  data: Array<{ name: string; value: number }>;
  height?: number;
}) {
  return (
    <ResponsiveContainer width="100%" height={height}>
      <BarChart data={data} margin={{ top: 8, right: 8, left: -18, bottom: 0 }}>
        <CartesianGrid stroke={GRID} strokeDasharray="3 3" vertical={false} />
        <XAxis dataKey="name" tick={{ fill: AXIS, fontSize: 9.5 }} axisLine={false} tickLine={false} />
        <YAxis tick={{ fill: AXIS, fontSize: 10 }} axisLine={false} tickLine={false} tickFormatter={(value: number) => pct(value, 0)} />
        <Tooltip contentStyle={TOOLTIP_STYLE} formatter={(value: number) => pct(value)} />
        <Bar dataKey="value" radius={[4, 4, 0, 0]}>
          {data.map((entry) => (
            <Cell key={entry.name} fill={entry.value >= 0 ? "#35e6ac" : "#ff6b81"} />
          ))}
        </Bar>
      </BarChart>
    </ResponsiveContainer>
  );
}
