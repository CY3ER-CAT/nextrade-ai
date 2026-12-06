import { useState } from "react";
import { Link } from "react-router-dom";
import { Briefcase, RefreshCw, XCircle } from "lucide-react";
import { api } from "../services/api";
import { useApi } from "../hooks/useApi";
import { useApp } from "../state/AppState";
import { ConfirmDialog } from "../components/ConfirmDialog";
import { Badge, Card, CardHead, EmptyState, ErrorNote, InlineStat, PageHeader, Spinner } from "../components/ui";
import { compact, dateTime, money, pct, pnlClass } from "../lib/format";

export function Positions() {
  const { notify } = useApp();
  const positions = useApi((signal) => api.positions(signal), [], { interval: 20000 });
  const [target, setTarget] = useState<Record<string, any> | null>(null);
  const [busy, setBusy] = useState(false);

  const rows = positions.data?.positions ?? [];
  const totalValue = rows.reduce((sum, row) => sum + row.market_value, 0);
  const totalPnl = rows.reduce((sum, row) => sum + row.unrealized_pnl, 0);
  const withStops = rows.filter((row) => row.stop_loss !== null).length;

  const close = async () => {
    if (!target) return;
    setBusy(true);
    try {
      const result = await api.closePosition(target.id);
      notify("Position closed", `${target.symbol} · fill ${money(result.order?.fill_price)}`, "positive");
      setTarget(null);
      await positions.refresh();
    } catch (cause) {
      notify("Close blocked", cause instanceof Error ? cause.message : "Request failed", "negative");
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <PageHeader
        eyebrow="Open risk"
        title="Positions"
        description="Long-only paper positions. Values are marked to the most recent provider price; DEMO symbols cannot be filled."
        actions={
          <>
            <Link className="btn" to="/orders">New order</Link>
            <button className="btn" onClick={() => void positions.refresh()} disabled={positions.refreshing}>
              {positions.refreshing ? <Spinner /> : <RefreshCw size={14} />} Refresh
            </button>
          </>
        }
      />

      <ErrorNote error={positions.error} onRetry={() => void positions.refresh()} />

      <div className="grid grid-4" style={{ marginTop: 14 }}>
        <InlineStat label="Open positions" value={rows.length} />
        <InlineStat label="Market value" value={money(totalValue)} />
        <InlineStat label="Unrealised P&L" value={money(totalPnl)} tone={totalPnl >= 0 ? "var(--green)" : "var(--red)"} />
        <InlineStat label="Stop coverage" value={`${withStops}/${rows.length}`} tone={withStops === rows.length ? "var(--green)" : "var(--amber)"} />
      </div>

      <Card style={{ marginTop: 14 }}>
        <CardHead
          title="Position ledger"
          subtitle="Slippage and fees are already reflected in the cash balance"
          action={<Badge tone="neutral">LONG ONLY</Badge>}
        />
        {rows.length === 0 ? (
          <EmptyState
            icon={Briefcase}
            title="No open positions"
            message="Simulated fills create positions here. Close them from this table or from the portfolio page."
            action={<Link className="btn btn-sm" to="/analysis">Analyse a symbol</Link>}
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
                  <th className="num">Market value</th>
                  <th className="num">Unrealised</th>
                  <th className="num">Return</th>
                  <th className="num">Stop</th>
                  <th className="num">Target</th>
                  <th className="num">Opened</th>
                  <th className="center">Action</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((row) => (
                  <tr key={row.id}>
                    <td>
                      <Link to={`/analysis?symbol=${row.symbol}`} style={{ fontWeight: 600 }}>{row.symbol}</Link>
                      <div className="faint" style={{ fontSize: 10 }}>{row.name}</div>
                    </td>
                    <td className="num">{compact(row.quantity)}</td>
                    <td className="num">{money(row.avg_entry)}</td>
                    <td className="num">{money(row.current_price)}</td>
                    <td className="num">{money(row.market_value)}</td>
                    <td className={`num ${pnlClass(row.unrealized_pnl)}`}>{money(row.unrealized_pnl)}</td>
                    <td className={`num ${pnlClass(row.unrealized_pct)}`}>{pct(row.unrealized_pct)}</td>
                    <td className="num text-red">{row.stop_loss ? money(row.stop_loss) : "—"}</td>
                    <td className="num text-green">{row.take_profit ? money(row.take_profit) : "—"}</td>
                    <td className="num faint" style={{ fontSize: 10 }}>{dateTime(row.opened_at)}</td>
                    <td className="center">
                      <button className="btn btn-sm btn-danger" onClick={() => setTarget(row)}><XCircle size={12} /> Close</button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>

      <ConfirmDialog
        open={Boolean(target)}
        title={`Close ${target?.symbol ?? ""}`}
        message="A simulated MARKET SELL will be submitted for the full quantity. Shorting is disabled, so this can only reduce the existing long."
        confirmLabel="Confirm close"
        tone="danger"
        busy={busy}
        onConfirm={() => void close()}
        onCancel={() => setTarget(null)}
      />
    </>
  );
}
