import { Link } from "react-router-dom";
import { ExternalLink, Sparkles, Trash2 } from "lucide-react";
import type { Quote, Signal } from "../types";
import { compact, money, pct, pnlClass, timeAgo } from "../lib/format";
import { Badge, DemoBadge, StatusBadge } from "./ui";

export function SourceBadge({ source, isDemo }: { source?: string | null; isDemo?: boolean | null }) {
  if (isDemo) return <Badge tone="warning">DEMO DATA</Badge>;
  if (!source) return <Badge tone="neutral">NO DATA</Badge>;
  return <Badge tone="info">{source}</Badge>;
}

export function QuoteTable({
  rows,
  showVolume = true,
  onRemove,
  showSource = false,
}: {
  rows: Quote[];
  showVolume?: boolean;
  onRemove?: (symbol: string) => void;
  showSource?: boolean;
}) {
  return (
    <div className="table-wrap">
      <table className="table">
        <thead>
          <tr>
            <th>Symbol</th>
            <th className="num">Last</th>
            <th className="num">Change</th>
            <th className="num">Change %</th>
            {showVolume && <th className="num">Volume</th>}
            {showSource && <th>Source</th>}
            <th className="center">Actions</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.symbol}>
              <td>
                <div style={{ display: "flex", flexDirection: "column", gap: 1 }}>
                  <Link to={`/analysis?symbol=${row.symbol}`} style={{ fontWeight: 600, fontSize: 12.5 }}>
                    {row.symbol}
                  </Link>
                  <span className="faint" style={{ fontSize: 10.5, maxWidth: 240, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                    {row.name}
                  </span>
                </div>
              </td>
              <td className="num">{money(row.price)}</td>
              <td className={`num ${pnlClass(row.change)}`}>{row.change === null ? "—" : money(row.change)}</td>
              <td className={`num ${pnlClass(row.change_pct)}`}>{pct(row.change_pct)}</td>
              {showVolume && <td className="num muted">{compact(row.volume)}</td>}
              {showSource && (
                <td>
                  <div style={{ display: "flex", gap: 4, flexWrap: "wrap" }}>
                    <SourceBadge source={row.source} isDemo={row.is_demo} />
                  </div>
                </td>
              )}
              <td>
                <div style={{ display: "flex", gap: 4, justifyContent: "center" }}>
                  <Link className="btn btn-ghost btn-sm btn-icon" to={`/analysis?symbol=${row.symbol}`} title="Analyze">
                    <Sparkles size={13} />
                  </Link>
                  <Link className="btn btn-ghost btn-sm btn-icon" to={`/technical?symbol=${row.symbol}`} title="Technical lab">
                    <ExternalLink size={13} />
                  </Link>
                  {onRemove && (
                    <button
                      className="btn btn-ghost btn-sm btn-icon"
                      onClick={() => onRemove(row.symbol)}
                      title="Remove from watchlist"
                    >
                      <Trash2 size={13} />
                    </button>
                  )}
                </div>
              </td>
            </tr>
          ))}
          {rows.length === 0 && (
            <tr>
              <td colSpan={showVolume && showSource ? 7 : 6} className="muted" style={{ textAlign: "center", padding: 22 }}>
                No instruments returned.
              </td>
            </tr>
          )}
        </tbody>
      </table>
    </div>
  );
}

export function SignalTable({
  signals,
  onSelect,
  compactView = false,
}: {
  signals: Signal[];
  onSelect?: (signal: Signal) => void;
  compactView?: boolean;
}) {
  return (
    <div className="table-wrap">
      <table className="table">
        <thead>
          <tr>
            <th>Symbol</th>
            <th>Direction</th>
            <th>Strategy</th>
            <th className="num">Conf.</th>
            {!compactView && <th className="num">Entry</th>}
            {!compactView && <th className="num">Stop</th>}
            {!compactView && <th className="num">Target</th>}
            <th>Status</th>
            <th className="num">Created</th>
          </tr>
        </thead>
        <tbody>
          {signals.map((signal) => (
            <tr
              key={signal.id}
              onClick={() => onSelect?.(signal)}
              style={{ cursor: onSelect ? "pointer" : "default" }}
            >
              <td style={{ fontWeight: 600 }}>
                {signal.symbol}
                {signal.is_demo && <span style={{ marginLeft: 6 }}><Badge tone="warning">DEMO</Badge></span>}
              </td>
              <td>
                <Badge tone={signal.direction === "BUY" ? "positive" : "negative"}>{signal.direction}</Badge>
              </td>
              <td className="muted" style={{ fontSize: 11 }}>{signal.strategy}</td>
              <td className="num">{(signal.confidence * 100).toFixed(0)}%</td>
              {!compactView && <td className="num">{money(signal.entry_price)}</td>}
              {!compactView && <td className="num text-red">{money(signal.stop_loss)}</td>}
              {!compactView && <td className="num text-green">{money(signal.take_profit)}</td>}
              <td><StatusBadge status={signal.status} /></td>
              <td className="num faint" style={{ fontSize: 10.5 }}>{timeAgo(signal.created_at)}</td>
            </tr>
          ))}
          {signals.length === 0 && (
            <tr>
              <td colSpan={compactView ? 6 : 9} className="muted" style={{ textAlign: "center", padding: 22 }}>
                No signals yet. Run an AI analysis to generate a validated candidate.
              </td>
            </tr>
          )}
        </tbody>
      </table>
    </div>
  );
}

export function InstrumentLink({ symbol }: { symbol: string }) {
  return (
    <Link to={`/analysis?symbol=${symbol}`} className="mono" style={{ fontSize: 12, fontWeight: 600 }}>
      {symbol}
    </Link>
  );
}
