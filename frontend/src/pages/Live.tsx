import { Activity, RefreshCw } from "lucide-react";
import { Link } from "react-router-dom";
import { api } from "../services/api";
import type { Position, Trade } from "../types";
import { useApi } from "../hooks/useApi";
import { Badge, Card, CardHead, EmptyState, ErrorNote, InlineStat, LoadingBlock, PageHeader, Spinner } from "../components/ui";
import { dateTime, money, pct, pnlClass, signed, timeAgo } from "../lib/format";

const POSITION_REFRESH_MS = 5000;
const TRADE_REFRESH_MS = 15000;

/** Percent move from the current price to a level (negative = below). */
export function distance(level: number | null, current: number): number | null {
  if (level == null || !current) return null;
  return ((level - current) / current) * 100;
}

/** Where the price sits between stop (0%) and target (100%). */
export function rangePosition(position: Position): number | null {
  const { stop_loss: stop, take_profit: target, current_price: now } = position;
  if (stop == null || target == null || target <= stop) return null;
  return Math.min(100, Math.max(0, ((now - stop) / (target - stop)) * 100));
}

function StopTargetBar({ position }: { position: Position }) {
  const at = rangePosition(position);
  if (at == null) return <span className="faint">—</span>;
  const entry = rangePosition({ ...position, current_price: position.avg_entry });
  return (
    <div style={{ position: "relative", height: 8, minWidth: 120, borderRadius: 4, background: "linear-gradient(90deg, var(--red), var(--faint) 50%, var(--green))", opacity: 0.9 }}>
      {entry != null ? (
        <div title="Bought here" style={{ position: "absolute", left: `${entry}%`, top: -2, width: 2, height: 12, background: "var(--text)", opacity: 0.5 }} />
      ) : null}
      <div
        title="Price now"
        style={{ position: "absolute", left: `calc(${at}% - 5px)`, top: -2, width: 10, height: 12, borderRadius: 3, background: "var(--text)", boxShadow: "0 0 6px rgba(0,0,0,.4)" }}
      />
    </div>
  );
}

/** Short label for why a trade closed; trades from before reasons were stored say "manual". */
export function exitLabel(reason: string): string {
  if (!reason || reason === "Simulated paper trade") return "manual";
  return reason.replace(/^autopilot exit: /, "");
}

function exitTone(reason: string): "positive" | "negative" | "neutral" {
  if (reason.includes("take-profit")) return "positive";
  if (reason.includes("stop-loss")) return "negative";
  return "neutral";
}

export function Live() {
  const portfolio = useApi((signal) => api.portfolio(signal), [], { interval: POSITION_REFRESH_MS });
  const trades = useApi((signal) => api.trades(50, signal), [], { interval: TRADE_REFRESH_MS });

  const summary = portfolio.data?.portfolio;
  const positions = portfolio.data?.positions ?? [];
  const closed: Trade[] = trades.data?.trades ?? [];

  return (
    <>
      <PageHeader
        eyebrow="Paper account · simulated money"
        title="Live"
        description="Every position the autopilot holds: what it paid, what it is worth now, and the prices where it will sell automatically. Prices are delayed market quotes, refreshed about every 20 seconds."
        actions={
          <button className="btn" onClick={() => { void portfolio.refresh(); void trades.refresh(); }} disabled={portfolio.refreshing}>
            {portfolio.refreshing ? <Spinner /> : <RefreshCw size={14} />} Refresh
          </button>
        }
      />

      <ErrorNote error={portfolio.error} onRetry={() => void portfolio.refresh()} />

      <div className="grid grid-4" style={{ marginTop: 14 }}>
        <InlineStat label="Account value" value={summary ? money(summary.equity) : "—"} />
        <InlineStat label="Cash" value={summary ? money(summary.cash) : "—"} />
        <InlineStat
          label="Open profit / loss"
          value={summary ? signed(summary.unrealized_pnl) : "—"}
          tone={summary && summary.unrealized_pnl < 0 ? "var(--red)" : "var(--green)"}
        />
        <InlineStat
          label="Closed profit / loss"
          value={summary ? signed(summary.realized_pnl) : "—"}
          tone={summary && summary.realized_pnl < 0 ? "var(--red)" : "var(--green)"}
        />
      </div>

      {summary?.halted ? (
        <Card style={{ marginTop: 14 }}>
          <Badge tone="negative">TRADING HALTED</Badge>{" "}
          <span>The risk engine stopped new trades (daily loss or drawdown limit). Review it on the <Link to="/risk">Risk</Link> page.</span>
        </Card>
      ) : null}

      <Card style={{ marginTop: 14 }}>
        <CardHead
          title={`Open positions (${positions.length})`}
          subtitle="Refreshes every 5 seconds"
          action={<Badge tone="info">PAPER</Badge>}
        />
        {portfolio.loading && !portfolio.data ? (
          <LoadingBlock />
        ) : positions.length === 0 ? (
          <EmptyState
            icon={Activity}
            title="No open positions"
            message="When the autopilot buys something it appears here with live prices. Start it on the Autopilot page."
          />
        ) : (
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>Symbol</th>
                  <th className="num">Qty</th>
                  <th className="num">Bought at</th>
                  <th className="num">Price now</th>
                  <th className="num">Value now</th>
                  <th className="num">Profit / loss</th>
                  <th className="num">Auto-sell if falls to</th>
                  <th className="num">Auto-sell if rises to</th>
                  <th>Stop ◂ now ▸ target</th>
                  <th>Opened</th>
                </tr>
              </thead>
              <tbody>
                {positions.map((position) => {
                  const toStop = distance(position.stop_loss, position.current_price);
                  const toTarget = distance(position.take_profit, position.current_price);
                  return (
                    <tr key={position.id}>
                      <td>
                        <Link to={`/analysis?symbol=${encodeURIComponent(position.symbol)}`} style={{ fontWeight: 600 }}>{position.symbol}</Link>
                        <div className="faint" style={{ fontSize: 11 }}>{position.name}</div>
                      </td>
                      <td className="num mono">{position.quantity}</td>
                      <td className="num mono">{money(position.avg_entry)}</td>
                      <td className="num mono" style={{ fontWeight: 600 }}>{money(position.current_price)}</td>
                      <td className="num mono">{money(position.market_value)}</td>
                      <td className={`num mono ${pnlClass(position.unrealized_pnl)}`}>
                        {signed(position.unrealized_pnl)}
                        <div style={{ fontSize: 11 }}>{pct(position.unrealized_pct)}</div>
                      </td>
                      <td className="num mono">
                        {position.stop_loss != null ? money(position.stop_loss) : <Badge tone="warning">NO STOP</Badge>}
                        {toStop != null ? <div className="faint" style={{ fontSize: 11 }}>{pct(toStop)} away</div> : null}
                      </td>
                      <td className="num mono">
                        {position.take_profit != null ? money(position.take_profit) : "—"}
                        {toTarget != null ? <div className="faint" style={{ fontSize: 11 }}>{pct(toTarget)} away</div> : null}
                      </td>
                      <td><StopTargetBar position={position} /></td>
                      <td className="faint" style={{ fontSize: 12, whiteSpace: "nowrap" }}>{timeAgo(position.opened_at)}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </Card>

      <Card style={{ marginTop: 14 }}>
        <CardHead title="Closed trades" subtitle="Bought at, sold at, and why it sold" />
        <ErrorNote error={trades.error} onRetry={() => void trades.refresh()} />
        {closed.length === 0 ? (
          <EmptyState icon={Activity} title="No closed trades yet" message="Sold positions appear here." />
        ) : (
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>Symbol</th>
                  <th className="num">Qty</th>
                  <th className="num">Bought at</th>
                  <th className="num">Sold at</th>
                  <th className="num">Profit / loss</th>
                  <th>Why it sold</th>
                  <th>Closed</th>
                </tr>
              </thead>
              <tbody>
                {closed.map((trade) => (
                  <tr key={trade.id}>
                    <td style={{ fontWeight: 600 }}>{trade.symbol}</td>
                    <td className="num mono">{trade.quantity}</td>
                    <td className="num mono">{money(trade.entry_price)}</td>
                    <td className="num mono">{money(trade.exit_price)}</td>
                    <td className={`num mono ${pnlClass(trade.pnl)}`}>{signed(trade.pnl)}</td>
                    <td>
                      <Badge tone={exitTone(trade.exit_reason)}>
                        {exitLabel(trade.exit_reason)}
                      </Badge>
                    </td>
                    <td className="faint" style={{ fontSize: 12, whiteSpace: "nowrap" }}>{dateTime(trade.closed_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
    </>
  );
}
