import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { Activity, RefreshCw, Target, TrendingDown, TrendingUp } from "lucide-react";
import { api } from "../services/api";
import { useApi } from "../hooks/useApi";
import { Scorecard } from "../components/Scorecard";
import { EquityChart, PercentLine } from "../components/charts";
import {
  Badge,
  Card,
  CardHead,
  EmptyState,
  ErrorNote,
  InlineStat,
  KV,
  PageHeader,
  Spinner,
  Stat,
} from "../components/ui";
import { dateTime, money, number, pct, pnlClass, titleCase } from "../lib/format";

export function Performance() {
  const performance = useApi((signal) => api.performance(signal), [], { interval: 30000 });

  const metrics = performance.data?.metrics ?? {};
  const statistics = performance.data?.statistics ?? {};
  const trades = performance.data?.trades ?? [];

  const equity = useMemo(() => {
    const points = performance.data?.equity_curve ?? [];
    return points.map((point: Record<string, any>) => ({
      label: new Date(point.time).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }),
      equity: point.equity,
    }));
  }, [performance.data]);

  const drawdown = metrics.drawdown_curve ?? [];
  const winners = trades.filter((trade: Record<string, any>) => trade.pnl > 0);
  const losers = trades.filter((trade: Record<string, any>) => trade.pnl < 0);
  const best = trades.reduce((top: Record<string, any> | null, trade: Record<string, any>) => (top === null || trade.pnl > top.pnl ? trade : top), null);
  const worst = trades.reduce((bottom: Record<string, any> | null, trade: Record<string, any>) => (bottom === null || trade.pnl < bottom.pnl ? trade : bottom), null);

  return (
    <>
      <PageHeader
        eyebrow="Closed-trade analytics"
        title="Performance"
        description="Metrics are computed only from completed simulated trades and captured equity snapshots. Open positions are excluded from realised statistics."
        actions={
          <>
            <Link className="btn" to="/live">Closed trades</Link>
            <button className="btn" onClick={() => void performance.refresh()} disabled={performance.refreshing}>
              {performance.refreshing ? <Spinner /> : <RefreshCw size={14} />} Refresh
            </button>
          </>
        }
      />

      <ErrorNote error={performance.error} onRetry={() => void performance.refresh()} />

      {performance.data?.scorecard ? <Scorecard data={performance.data.scorecard} /> : null}

      {performance.data && (
        <>
          <div className="grid grid-5" style={{ marginTop: 14 }}>
            <Stat
              label="Total return"
              value={pct(metrics.total_return_pct)}
              tone={(metrics.total_return_pct ?? 0) >= 0 ? "positive" : "negative"}
              icon={(metrics.total_return_pct ?? 0) >= 0 ? TrendingUp : TrendingDown}
              foot={<span className="faint">from {money(metrics.initial_capital)}</span>}
            />
            <Stat label="Win rate" value={pct(metrics.win_rate_pct)} icon={Target} foot={<span className="faint">{metrics.winning_trades}W / {metrics.losing_trades}L</span>} />
            <Stat label="Profit factor" value={metrics.profit_factor === null ? "—" : number(metrics.profit_factor)} foot={<span className="faint">gross profit / loss</span>} />
            <Stat
              label="Max drawdown"
              value={pct(-Math.abs(metrics.max_drawdown_pct ?? 0))}
              tone="negative"
              icon={TrendingDown}
              progress={Math.abs(metrics.max_drawdown_pct ?? 0) * 5}
              foot={<span className="faint">peak-to-trough</span>}
            />
            <Stat label="Expectancy" value={money(metrics.expectancy)} tone={(metrics.expectancy ?? 0) >= 0 ? "positive" : "negative"} icon={Activity} foot={<span className="faint">per closed trade</span>} />
          </div>

          <div className="split-2" style={{ marginTop: 14 }}>
            <Card>
              <CardHead title="Equity curve" subtitle="Captured portfolio snapshots" action={<Badge tone="info">SIMULATED</Badge>} />
              <div className="card-pad"><EquityChart data={equity} height={280} /></div>
            </Card>
            <Card>
              <CardHead title="Drawdown curve" subtitle="Percentage below running peak" action={<Badge tone="negative">RISK</Badge>} />
              <div className="card-pad"><PercentLine data={drawdown} invert height={280} /></div>
            </Card>
          </div>

          <div className="split-2" style={{ marginTop: 14 }}>
            <Card>
              <CardHead title="Return statistics" subtitle="Realised results only" />
              <div className="card-pad grid-2" style={{ display: "grid", gap: "0 18px" }}>
                <div>
                  <KV k="Initial capital" v={money(metrics.initial_capital)} />
                  <KV k="Final equity" v={money(metrics.final_equity)} />
                  <KV k="Total return" v={pct(metrics.total_return_pct)} tone={pnlClass(metrics.total_return_pct)} />
                  <KV k="Annualised" v={pct(metrics.annualized_return_pct)} />
                  <KV k="Sharpe" v={number(metrics.sharpe_ratio)} />
                  <KV k="Sortino" v={number(metrics.sortino_ratio)} />
                </div>
                <div>
                  <KV k="Closed trades" v={metrics.total_trades ?? 0} />
                  <KV k="Gross profit" v={money(metrics.gross_profit)} tone="var(--green)" />
                  <KV k="Gross loss" v={money(metrics.gross_loss)} tone="var(--red)" />
                  <KV k="Average win" v={money(metrics.average_win)} />
                  <KV k="Average loss" v={money(metrics.average_loss)} />
                  <KV k="Basis" v="closed simulated trades" />
                </div>
              </div>
              <div className="card-pad" style={{ paddingTop: 0 }}>
                <div className="note">{performance.data.basis}</div>
              </div>
            </Card>

            <Card>
              <CardHead title="Trade quality" subtitle="Summary of the realised distribution" />
              <div className="card-pad">
                <div style={{ display: "flex", gap: 8, marginBottom: 10 }}>
                  <Badge tone="positive">{winners.length} winners</Badge>
                  <Badge tone="negative">{losers.length} losers</Badge>
                  <Badge tone="neutral">{statistics.count ?? 0} total</Badge>
                </div>
                {best && (
                  <div className="kv"><span className="k">Best trade</span><span className="v text-green">{best.symbol} · {money(best.pnl)}</span></div>
                )}
                {worst && (
                  <div className="kv"><span className="k">Worst trade</span><span className="v text-red">{worst.symbol} · {money(worst.pnl)}</span></div>
                )}
                <div className="kv"><span className="k">Average P&L</span><span className={`v ${pnlClass(statistics.average_pnl)}`}>{money(statistics.average_pnl)}</span></div>
                <div className="kv"><span className="k">Profit factor</span><span className="v">{number(statistics.profit_factor)}</span></div>
                <div className="kv"><span className="k">Win rate</span><span className="v">{pct(statistics.win_rate_pct)}</span></div>
                <div className="kv"><span className="k">Best</span><span className="v text-green">{money(statistics.best)}</span></div>
                <div className="kv"><span className="k">Worst</span><span className="v text-red">{money(statistics.worst)}</span></div>
                <div className="note" style={{ marginTop: 12 }}>
                  A single trade can dominate these numbers. Treat small samples as noise, not evidence of edge.
                </div>
              </div>
            </Card>
          </div>

          <Card style={{ marginTop: 14 }}>
            <CardHead title="Closed trades" subtitle="Realised P&L after fees" action={<Badge tone="neutral">{trades.length} rows</Badge>} />
            {trades.length === 0 ? (
              <EmptyState title="No closed trades" message="Close a paper position to generate realised performance." />
            ) : (
              <div className="table-wrap">
                <table className="table">
                  <thead><tr><th>Symbol</th><th>Side</th><th className="num">Qty</th><th className="num">Entry</th><th className="num">Exit</th><th className="num">P&L</th><th className="num">Fees</th><th>Strategy</th><th className="num">Closed</th></tr></thead>
                  <tbody>
                    {trades.map((trade: Record<string, any>) => (
                      <tr key={trade.id}>
                        <td style={{ fontWeight: 600 }}>{trade.symbol}</td>
                        <td><Badge tone="neutral">{titleCase(trade.side ?? "long")}</Badge></td>
                        <td className="num">{number(trade.quantity, 2)}</td>
                        <td className="num">{money(trade.entry_price)}</td>
                        <td className="num">{money(trade.exit_price)}</td>
                        <td className={`num ${pnlClass(trade.pnl)}`}>{money(trade.pnl)}</td>
                        <td className="num muted">{money(trade.fees)}</td>
                        <td className="faint" style={{ fontSize: 10 }}>{trade.strategy}</td>
                        <td className="num faint" style={{ fontSize: 10 }}>{dateTime(trade.closed_at)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Card>

          <div className="grid grid-4" style={{ marginTop: 14 }}>
            <InlineStat label="Winning trades" value={winners.length} tone="var(--green)" />
            <InlineStat label="Losing trades" value={losers.length} tone="var(--red)" />
            <InlineStat label="Best trade" value={best ? money(best.pnl) : "—"} tone="var(--green)" />
            <InlineStat label="Worst trade" value={worst ? money(worst.pnl) : "—"} tone="var(--red)" />
          </div>
        </>
      )}
    </>
  );
}
