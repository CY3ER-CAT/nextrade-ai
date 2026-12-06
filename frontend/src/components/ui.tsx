import type { CSSProperties, ReactNode } from "react";
import {
  AlertTriangle,
  Inbox,
  RefreshCw,
  type LucideIcon,
} from "lucide-react";
import { titleCase } from "../lib/format";

export function Card({
  children,
  className = "",
  style,
}: {
  children: ReactNode;
  className?: string;
  style?: CSSProperties;
}) {
  return (
    <div className={`card ${className}`} style={style}>
      {children}
    </div>
  );
}

export function CardHead({
  title,
  subtitle,
  action,
}: {
  title: ReactNode;
  subtitle?: ReactNode;
  action?: ReactNode;
}) {
  return (
    <div className="card-head">
      <div style={{ minWidth: 0 }}>
        <div className="card-title">{title}</div>
        {subtitle && <div className="card-subtitle">{subtitle}</div>}
      </div>
      {action && <div style={{ display: "flex", gap: 6, alignItems: "center", flexShrink: 0 }}>{action}</div>}
    </div>
  );
}

export function PageHeader({
  eyebrow,
  title,
  description,
  actions,
}: {
  eyebrow?: string;
  title: string;
  description?: ReactNode;
  actions?: ReactNode;
}) {
  return (
    <div className="page-header">
      <div>
        {eyebrow && <div className="page-eyebrow">{eyebrow}</div>}
        <h1 className="page-title">{title}</h1>
        {description && <div className="page-desc">{description}</div>}
      </div>
      {actions && <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>{actions}</div>}
    </div>
  );
}

const TONE_CLASS: Record<string, string> = {
  positive: "badge-positive",
  negative: "badge-negative",
  warning: "badge-warning",
  info: "badge-info",
  violet: "badge-violet",
  neutral: "badge-neutral",
};

export function Badge({
  children,
  tone = "neutral",
  dot = false,
  className = "",
}: {
  children: ReactNode;
  tone?: keyof typeof TONE_CLASS;
  dot?: boolean;
  className?: string;
}) {
  return (
    <span className={`badge ${TONE_CLASS[tone] ?? "badge-neutral"} ${className}`}>
      {dot && <span className="badge-dot" />}
      {children}
    </span>
  );
}

export function statusTone(status: string | null | undefined): "positive" | "negative" | "warning" | "info" | "neutral" {
  const value = (status ?? "").toLowerCase();
  if (["approved", "filled", "completed", "healthy", "connected", "up", "active", "ok", "bullish", "open"].includes(value))
    return "positive";
  if (["rejected", "failed", "error", "down", "offline", "blocked", "bearish", "halted", "cancelled"].includes(value))
    return "negative";
  if (["inconclusive", "pending", "warning", "degraded", "connecting", "partial", "neutral"].includes(value))
    return "warning";
  if (["running", "info", "processing"].includes(value)) return "info";
  return "neutral";
}

export function StatusBadge({ status, dot = true }: { status: string | null | undefined; dot?: boolean }) {
  return (
    <Badge tone={statusTone(status)} dot={dot}>
      {titleCase(status ?? "unknown")}
    </Badge>
  );
}

export function DemoBadge({ isDemo }: { isDemo?: boolean | null }) {
  if (!isDemo) return <Badge tone="neutral">LIVE-DELAYED</Badge>;
  return <Badge tone="warning">DEMO DATA</Badge>;
}

export function Stat({
  label,
  value,
  foot,
  tone,
  icon: Icon,
  progress,
}: {
  label: string;
  value: ReactNode;
  foot?: ReactNode;
  tone?: "positive" | "negative" | "warning" | "neutral";
  icon?: LucideIcon;
  progress?: number;
}) {
  const color =
    tone === "positive"
      ? "var(--green)"
      : tone === "negative"
        ? "var(--red)"
        : tone === "warning"
          ? "var(--amber)"
          : "var(--text)";
  return (
    <div className="card stat-card">
      <div className="stat-label">
        {Icon && <Icon size={13} style={{ opacity: 0.75 }} />}
        {label}
      </div>
      <div className="stat-value" style={{ color }}>
        {value}
      </div>
      {progress !== undefined && (
        <div className={`progress ${progress > 85 ? "danger" : progress > 65 ? "warn" : ""}`}>
          <span style={{ width: `${Math.min(100, Math.max(0, progress))}%` }} />
        </div>
      )}
      {foot && <div className="stat-foot">{foot}</div>}
    </div>
  );
}

export function Spinner({ label }: { label?: string }) {
  return (
    <div style={{ display: "flex", alignItems: "center", gap: 9, color: "var(--muted)", fontSize: 12 }}>
      <span className="spinner" />
      {label && <span>{label}</span>}
    </div>
  );
}

export function LoadingBlock({ label = "Loading data…", rows = 3 }: { label?: string; rows?: number }) {
  return (
    <div style={{ padding: 18, display: "flex", flexDirection: "column", gap: 10 }}>
      <Spinner label={label} />
      {Array.from({ length: rows }).map((_, index) => (
        <div key={index} className="skeleton" style={{ height: 34, width: `${90 - index * 12}%` }} />
      ))}
    </div>
  );
}

export function EmptyState({
  title = "Nothing here yet",
  message,
  action,
  icon: Icon = Inbox,
}: {
  title?: string;
  message?: ReactNode;
  action?: ReactNode;
  icon?: LucideIcon;
}) {
  return (
    <div className="empty-state">
      <Icon />
      <strong style={{ color: "var(--text)", fontSize: 12.5 }}>{title}</strong>
      {message && <span style={{ maxWidth: 420 }}>{message}</span>}
      {action && <div style={{ marginTop: 6 }}>{action}</div>}
    </div>
  );
}

export function ErrorNote({ error, onRetry }: { error: string | null; onRetry?: () => void }) {
  if (!error) return null;
  return (
    <div
      style={{
        display: "flex",
        alignItems: "center",
        gap: 10,
        padding: "10px 12px",
        borderRadius: 10,
        border: "1px solid rgba(255,107,129,.28)",
        background: "rgba(255,107,129,.07)",
        color: "#ffb3c0",
        fontSize: 12,
      }}
    >
      <AlertTriangle size={15} style={{ flexShrink: 0 }} />
      <span style={{ flex: 1, wordBreak: "break-word" }}>{error}</span>
      {onRetry && (
        <button className="btn btn-sm" onClick={onRetry}>
          <RefreshCw size={12} /> Retry
        </button>
      )}
    </div>
  );
}

export function Field({
  label,
  children,
  hint,
  style,
}: {
  label: string;
  children: ReactNode;
  hint?: ReactNode;
  style?: CSSProperties;
}) {
  return (
    <label className="field" style={style}>
      <span className="field-label">{label}</span>
      {children}
      {hint && <span style={{ fontSize: 10.5, color: "var(--faint)" }}>{hint}</span>}
    </label>
  );
}

export function Progress({
  value,
  tone,
  label,
}: {
  value: number;
  tone?: "warn" | "danger";
  label?: string;
}) {
  return (
    <div>
      {label && (
        <div style={{ display: "flex", justifyContent: "space-between", fontSize: 10.5, color: "var(--muted)", marginBottom: 4 }}>
          <span>{label}</span>
          <span className="mono">{value.toFixed(1)}%</span>
        </div>
      )}
      <div className={`progress ${tone ?? ""}`}>
        <span style={{ width: `${Math.min(100, Math.max(0, value))}%` }} />
      </div>
    </div>
  );
}

export function KV({ k, v, tone }: { k: ReactNode; v: ReactNode; tone?: string }) {
  return (
    <div className="kv">
      <span className="k">{k}</span>
      <span className="v" style={{ color: tone }}>
        {v}
      </span>
    </div>
  );
}

export function SectionTitle({ title, hint, action }: { title: ReactNode; hint?: ReactNode; action?: ReactNode }) {
  return (
    <div className="section-title">
      <h2>{title}</h2>
      <div style={{ display: "flex", gap: 10, alignItems: "center" }}>
        {hint && <span className="hint">{hint}</span>}
        {action}
      </div>
    </div>
  );
}

export function Tabs<T extends string>({
  tabs,
  value,
  onChange,
}: {
  tabs: Array<{ value: T; label: string; count?: number }>;
  value: T;
  onChange: (value: T) => void;
}) {
  return (
    <div className="tab-row">
      {tabs.map((tab) => (
        <button
          key={tab.value}
          className={`tab ${value === tab.value ? "active" : ""}`}
          onClick={() => onChange(tab.value)}
        >
          {tab.label}
          {tab.count !== undefined && (
            <span className="mono" style={{ marginLeft: 6, opacity: 0.7 }}>
              {tab.count}
            </span>
          )}
        </button>
      ))}
    </div>
  );
}

export function InlineStat({ label, value, tone }: { label: string; value: ReactNode; tone?: string }) {
  return (
    <div style={{ padding: "10px 12px", borderRadius: 10, background: "rgba(255,255,255,.025)", border: "1px solid var(--line-soft)" }}>
      <div style={{ fontSize: 9.5, letterSpacing: "0.12em", textTransform: "uppercase", color: "var(--faint)" }}>{label}</div>
      <div className="mono" style={{ fontSize: 15, marginTop: 4, color: tone }}>
        {value}
      </div>
    </div>
  );
}

export function ConfidenceBar({ value, label = "Confidence" }: { value: number; label?: string }) {
  const percent = value <= 1 ? value * 100 : value;
  return (
    <div>
      <div style={{ display: "flex", justifyContent: "space-between", fontSize: 11, marginBottom: 4 }}>
        <span className="muted">{label}</span>
        <span className="mono">{percent.toFixed(0)}%</span>
      </div>
      <div className={`progress ${percent < 50 ? "danger" : percent < 65 ? "warn" : ""}`}>
        <span style={{ width: `${Math.min(100, percent)}%` }} />
      </div>
    </div>
  );
}
