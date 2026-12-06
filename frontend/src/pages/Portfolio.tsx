import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { ArrowDownRight, ArrowUpRight, Briefcase, PieChart, RefreshCw, ShieldCheck, Wallet, XCircle } from "lucide-react";
import { api } from "../services/api";
import { useApi } from "../hooks/useApi";
import { useApp } from "../state/AppState";
import { AllocationPie, EquityChart } from "../components/charts";
import { ConfirmDialog } from "../components/ConfirmDialog";
import {
  Badge,
  Card,
  CardHead,
  EmptyState,
  ErrorNote,
  KV,
  PageHeader,
  Spinner,
  Stat,
} from "../components/ui";
import { compact, dateTime, money, pct, pnlClass } from "../lib/format";

export function Portfolio() {
  const { notify } = useApp();
  const portfolio = useApi((signal) => api.portfolio(signal), [], { interval: 20000 });
  const history = useApi((signal) => api.portfolioHistory(signal), [], { interval: 30000 });
  const orders = useApi((signal) => api.orders({ limit: 8 }, signal), [], { interval: 30000 });
  const [closeTarget, setCloseTarget] = useState<Record<string, any> | null>(null);
  const [closing, setClosing] = useState(false);

  const account = portfolio.data?.portfolio;
  const positions = portfolio.data?.positions ?? [];

  const historyData = useMemo(() => {
    return (history.data?.history ?? []).map((point) => ({
      label: new Date(point.time).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }),
      equity: point.equity,
    }));
  }, [history.data]);

  const allocation = positions.map((position) => ({ name: position.symbol, value: position.market_value }));
  const diversification = account?.diversification;

  const close = async () => {
    if (!closeTarget) return;
    setClosing(true);
    try {
      const result = await api.closePosition(closeTarget.id);
      notify("Position closed", `${closeTarget.symbol} closed at ${money(result.order?.fill_price)}.`, "positive");
      setCloseTarget(null);
      await portfolio.refresh();
      await history.refresh();
      await orders.refresh();
    } catch (cause) {
      notify("Close blocked", cause instanceof Error ? cause.message : "Request failed", "negative");
    } finally {
      setClosing(false);
    }
  };

  return (
    <>
      <PageHeader
        eyebrow="Simulated account"
        title="Portfolio"
        description="Every fill, fee and mark-to-market valuation comes from the paper ledger. No broker is connected."
        actions={
          <>
            <Link className="btn" to="/orders">New order</Link>
            <button className="btn" onClick={() => { void portfolio.refresh(); void history.refresh(); }} disabled={portfolio.refreshing}>
              {portfolio.refreshing ? <Spinner /> : <RefreshCw size={14} />} Refresh
            </button>
          </>
        }
      />

      <ErrorNote error={portfolio.error} onRetry={() => void portfolio.refresh()} />

      {account && (
        <>
          <div className="grid grid-5" style={{ marginTop: 14 }}>
            <Stat label="Equity" value={money(account.equity)} icon={Wallet} foot={<span className={pnlClass(account.total_return_pct)}>{pct(account.total_return_pct)}</span>} />
            <Stat label="Cash" value={money(account.cash)} icon={Wallet} foot={<span className="faint">available</span>} />
            <Stat label="Invested" value={money(account.invested_value)} icon={Briefcase} foot={<span className="faint">{account.open_positions} open</span>} />
            <Stat
              label="Unrealised P&L"
              value={money(account.unrealized_pnl)}
              tone={account.unrealized_pnl >= 0 ? "positive" : "negative"}
              icon={account.unrealized_pnl >= 0 ? ArrowUpRight : ArrowDownRight}
              foot={<span className="faint">{pct(account.exposure_pct)} exposure</span>}
            />
            <Stat
              label="Realised P&L"
              value={money(account.realized_pnl)}
              tone={account.realized_pnl >= 0 ? "positive" : "negative"}
              foot={<span className="faint">closed trades</span>}
            />
          </div>

          {account.halted && (
            <div className="note warn" style={{ marginTop: 12 }}>
              <ShieldCheck size={13} /> Paper trading is halted. New orders will be rejected until you resume from the Paper Desk.
            </div>
          )}

          <div className="split-wide" style={{ marginTop: 14 }}>
            <Card>
              <CardHead
                title="Equity history"
                subtitle="Snapshots are written when the portfolio is marked to market"
                action={<Badge tone="info">SIMULATED</Badge>}
              />
              <div className="card-pad">
                <EquityChart data={historyData} height={280} />
              </div>
            </Card>
            <Card>
              <CardHead title="Allocation" subtitle="Market value by open position" />
              <div className="card-pad">
                <AllocationPie data={allocation} height={250} />
                {diversification && (
                  <div style={{ marginTop: 8 }}>
                    <KV k="Largest position" v={diversification.largest ? `${diversification.largest}%` : "—"} />
                    <KV k="Herfindahl index" v={diversification.herfindahl ?? diversification.hhi ?? "—"} />
                    <KV k="Effective positions" v={diversification.effective_positions ?? diversification.effective ?? "—"} />
                  </div>
                )}
              </div>
            </Card>
          </div>

          <Card style={{ marginTop: 14 }}>
            <CardHead
              title="Open positions"
              subtitle={`${positions.length} position${positions.length === 1 ? "" : "s"} marked to delayed prices`}
              action={<Link className="btn btn-sm" to="/positions">Manage</Link>}
            />
            {positions.length === 0 ? (
              <EmptyState
                icon={Briefcase}
                title="No open positions"
                message="Approved BUY signals or manual paper orders will appear here after a simulated fill."
                action={<Link className="btn btn-sm" to="/analysis">Find a setup</Link>}
              />
            ) : (
              <div className="table-wrap">
                <table className="table">
                  <thead>
                    <tr>
                      <th>Symbol</th>
                      <th className="num">Qty</th>
                      <th className="num">Avg entry</th>
                      <th className="num">Last</th>
                      <th className="num">Value</th>
                      <th className="num">Unrealised</th>
                      <th className="num">Stop</th>
                      <th className="center">Action</th>
                    </tr>
                  </thead>
                  <tbody>
                    {positions.map((position) => (
                      <tr key={position.id}>
                        <td>
                          <Link to={`/analysis?symbol=${position.symbol}`} style={{ fontWeight: 600 }}>{position.symbol}</Link>
                          <div className="faint" style={{ fontSize: 10 }}>{position.name}</div>
                        </td>
                        <td className="num">{compact(position.quantity)}</td>
                        <td className="num">{money(position.avg_entry)}</td>
                        <td className="num">{money(position.current_price)}</td>
                        <td className="num">{money(position.market_value)}</td>
                        <td className={`num ${pnlClass(position.unrealized_pnl)}`}>
                          {money(position.unrealized_pnl)}
                          <div style={{ fontSize: 9.5 }}>{pct(position.unrealized_pct)}</div>
                        </td>
                        <td className="num text-red">{position.stop_loss ? money(position.stop_loss) : "—"}</td>
                        <td className="center">
                          <button className="btn btn-sm btn-danger" onClick={() => setCloseTarget(position)}>
                            <XCircle size={12} /> Close
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Card>

          <div className="split-2" style={{ marginTop: 14 }}>
            <Card>
              <CardHead title="Recent simulated orders" subtitle="Fills, resting limit orders and rejections" action={<Link className="btn btn-sm" to="/orders">All orders</Link>} />
              <div className="table-wrap">
                <table className="table">
                  <thead><tr><th>Symbol</th><th>Side</th><th className="num">Qty</th><th>Status</th><th className="num">Filled</th></tr></thead>
                  <tbody>
                    {(orders.data?.orders ?? []).map((order) => (
                      <tr key={order.id}>
                        <td style={{ fontWeight: 600 }}>{order.symbol}</td>
                        <td><Badge tone={order.side === "BUY" ? "positive" : "negative"}>{order.side}</Badge></td>
                        <td className="num">{compact(order.quantity)}</td>
                        <td><Badge tone={order.status === "FILLED" ? "positive" : order.status === "REJECTED" ? "negative" : "warning"}>{order.status}</Badge></td>
                        <td className="num">{money(order.fill_price)}</td>
                      </tr>
                    ))}
                    {(orders.data?.orders ?? []).length === 0 && <tr><td colSpan={5} className="muted" style={{ textAlign: "center", padding: 20 }}>No orders yet.</td></tr>}
                  </tbody>
                </table>
              </div>
            </Card>
            <Card>
              <CardHead title="Account details" subtitle="Local SQLite ledger" action={<PieChart size={15} style={{ color: "var(--muted)" }} />} />
              <div className="card-pad">
                <KV k="Account" v={portfolio.data?.account?.name ?? "Paper Portfolio"} />
                <KV k="Initial balance" v={money(account.initial_balance)} />
                <KV k="Day P&L" v={money(account.day_pnl)} tone={account.day_pnl >= 0 ? "var(--green)" : "var(--red)"} />
                <KV k="Exposure" v={pct(account.exposure_pct)} />
                <KV k="Open positions" v={account.open_positions} />
                <KV k="Trading state" v={account.halted ? "HALTED" : "ACTIVE"} tone={account.halted ? "var(--amber)" : "var(--green)"} />
                <KV k="Started" v={dateTime(history.data?.history?.[0]?.time)} />
                <div className="note" style={{ marginTop: 12 }}>
                  <ShieldCheck size={13} /> Shorting is disabled. SELL orders can only reduce an existing long. Fees and slippage are applied to every fill.
                </div>
              </div>
            </Card>
          </div>
        </>
      )}

      <ConfirmDialog
        open={Boolean(closeTarget)}
        title={`Close ${closeTarget?.symbol ?? ""} position`}
        message={
          closeTarget ? (
            <div>
              This submits a simulated MARKET SELL for <strong className="mono">{compact(closeTarget.quantity)}</strong> units at the current delayed bid reference.
              <div className="kv" style={{ marginTop: 8 }}><span className="k">Average entry</span><span className="v">{money(closeTarget.avg_entry)}</span></div>
              <div className="kv"><span className="k">Unrealised P&L</span><span className={`v ${pnlClass(closeTarget.unrealized_pnl)}`}>{money(closeTarget.unrealized_pnl)}</span></div>
              <div className="kv"><span className="k">Slippage + fees</span><span className="v">applied on fill</span></div>
            </div>
          ) : null
        }
        confirmLabel="Close position"
        tone="danger"
        busy={closing}
        onConfirm={() => void close()}
        onCancel={() => setCloseTarget(null)}
      />
    </>
  );
}
