import { useState } from "react";
import { Link } from "react-router-dom";
import { AlertTriangle, ListOrdered, RefreshCw, Send } from "lucide-react";
import { api, ApiError } from "../services/api";
import { useApi } from "../hooks/useApi";
import { useApp } from "../state/AppState";
import {
  Badge,
  Card,
  CardHead,
  EmptyState,
  ErrorNote,
  Field,
  InlineStat,
  PageHeader,
  Spinner,
  StatusBadge,
  Tabs,
} from "../components/ui";
import { compact, dateTime, money } from "../lib/format";

const TIMEFRAMES = ["1d"];

export function Orders() {
  const { notify } = useApp();
  const instruments = useApi((signal) => api.instruments(signal), []);
  const orders = useApi((signal) => api.orders({ limit: 200 }, signal), [], { interval: 25000 });
  const [filter, setFilter] = useState("all");
  const [symbol, setSymbol] = useState("AAPL");
  const [side, setSide] = useState<"BUY" | "SELL">("BUY");
  const [quantity, setQuantity] = useState("1");
  const [orderType, setOrderType] = useState<"MARKET" | "LIMIT">("MARKET");
  const [limitPrice, setLimitPrice] = useState("");
  const [stopLoss, setStopLoss] = useState("");
  const [takeProfit, setTakeProfit] = useState("");
  const [confirm, setConfirm] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [reasons, setReasons] = useState<string[]>([]);
  const [cancelling, setCancelling] = useState<number | null>(null);
  const [lastOrder, setLastOrder] = useState<Record<string, any> | null>(null);

  const rows = (orders.data?.orders ?? []).filter((order) => filter === "all" || order.status === filter);
  const filled = rows.filter((order) => order.status === "FILLED").length;
  const rejected = rows.filter((order) => order.status === "REJECTED").length;
  const open = rows.filter((order) => order.status === "OPEN" || order.status === "PENDING").length;

  const cancel = async (id: number) => {
    setCancelling(id);
    try {
      await api.cancelOrder(id);
      notify("Order cancelled", `Order #${id} will not fill.`, "info");
    } catch (cause) {
      notify("Could not cancel", cause instanceof Error ? cause.message : "Request failed", "negative");
    } finally {
      setCancelling(null);
      await orders.refresh();
    }
  };

  const submit = async (event: React.FormEvent) => {
    event.preventDefault();
    setError(null);
    setReasons([]);
    setLastOrder(null);
    if (!confirm) {
      setError("Confirm that this is a simulated order before submitting.");
      return;
    }
    setSubmitting(true);
    try {
      const result = await api.createOrder({
        symbol,
        side,
        quantity: Number(quantity),
        order_type: orderType,
        limit_price: orderType === "LIMIT" && limitPrice ? Number(limitPrice) : undefined,
        stop_loss: stopLoss ? Number(stopLoss) : undefined,
        take_profit: takeProfit ? Number(takeProfit) : undefined,
        strategy: "manual-terminal",
        confirm_simulation: true,
      });
      setLastOrder(result.order);
      notify(
        result.order?.status === "FILLED" ? "Paper order filled" : "Paper order resting",
        `${result.order?.symbol} ${result.order?.side} ${result.order?.quantity} · ${result.order?.status}`,
        result.order?.status === "REJECTED" ? "negative" : "positive",
      );
      await orders.refresh();
    } catch (cause) {
      const apiError = cause instanceof ApiError ? cause : null;
      const detail = apiError?.detail as Record<string, any> | string | undefined;
      if (detail && typeof detail === "object" && Array.isArray(detail.reasons)) {
        setReasons(detail.reasons as string[]);
        setError(String(detail.message ?? "Risk checks rejected the order."));
      } else {
        setError(cause instanceof Error ? cause.message : "Order failed");
      }
      notify("Order rejected", cause instanceof Error ? cause.message : "Request failed", "negative");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <>
      <PageHeader
        eyebrow="Execution simulator"
        title="Orders"
        description="Market and limit orders are filled against delayed provider prices with explicit slippage and fees. Risk checks run before every BUY."
        actions={
          <>
            <Link className="btn" to="/positions">Positions</Link>
            <button className="btn" onClick={() => void orders.refresh()} disabled={orders.refreshing}>
              {orders.refreshing ? <Spinner /> : <RefreshCw size={14} />} Refresh
            </button>
          </>
        }
      />

      <div className="split-wide">
        <Card>
          <CardHead title="Order ticket" subtitle="Simulation only — no broker connection" action={<Badge tone="warning">PAPER</Badge>} />
          <form className="card-pad" onSubmit={submit} style={{ display: "flex", flexDirection: "column", gap: 12 }}>
            <ErrorNote error={error} />
            {reasons.length > 0 && (
              <div className="note danger" style={{ flexDirection: "column", alignItems: "flex-start" }}>
                <span style={{ display: "flex", gap: 6, alignItems: "center" }}><AlertTriangle size={13} /> Risk checks blocked this order:</span>
                <ul style={{ margin: "4px 0 0", paddingLeft: 18 }}>
                  {reasons.map((reason, index) => <li key={index}>{reason}</li>)}
                </ul>
              </div>
            )}
            <div className="form-grid">
              <Field label="Symbol">
                <select className="select" value={symbol} onChange={(event) => setSymbol(event.target.value)}>
                  {(instruments.data?.instruments ?? []).map((instrument) => (
                    <option key={instrument.symbol} value={instrument.symbol}>{instrument.symbol} — {instrument.name}</option>
                  ))}
                </select>
              </Field>
              <Field label="Side">
                <div style={{ display: "flex", gap: 6 }}>
                  <button type="button" className={`btn ${side === "BUY" ? "btn-primary" : ""}`} style={{ flex: 1 }} onClick={() => setSide("BUY")}>BUY</button>
                  <button type="button" className={`btn ${side === "SELL" ? "btn-danger" : ""}`} style={{ flex: 1 }} onClick={() => setSide("SELL")}>SELL</button>
                </div>
              </Field>
              <Field label="Quantity">
                <input className="input mono" type="number" min="0.000001" step="any" value={quantity} onChange={(event) => setQuantity(event.target.value)} required />
              </Field>
              <Field label="Order type">
                <select className="select" value={orderType} onChange={(event) => setOrderType(event.target.value as "MARKET" | "LIMIT")}>
                  <option value="MARKET">MARKET</option>
                  <option value="LIMIT">LIMIT</option>
                </select>
              </Field>
              {orderType === "LIMIT" && (
                <Field label="Limit price">
                  <input className="input mono" type="number" min="0.0001" step="any" value={limitPrice} onChange={(event) => setLimitPrice(event.target.value)} required />
                </Field>
              )}
              <Field label="Stop loss" hint="Used by the risk engine to size and validate the trade.">
                <input className="input mono" type="number" min="0.0001" step="any" value={stopLoss} onChange={(event) => setStopLoss(event.target.value)} />
              </Field>
              <Field label="Take profit">
                <input className="input mono" type="number" min="0.0001" step="any" value={takeProfit} onChange={(event) => setTakeProfit(event.target.value)} />
              </Field>
            </div>

            <label style={{ display: "flex", gap: 8, alignItems: "flex-start", fontSize: 11.5, color: "var(--muted)" }}>
              <input type="checkbox" checked={confirm} onChange={(event) => setConfirm(event.target.checked)} style={{ marginTop: 2 }} />
              I understand this is a simulated order filled from delayed data. Fees and slippage are applied. Short selling is disabled.
            </label>

            <div style={{ display: "flex", gap: 8 }}>
              <button className="btn btn-primary" type="submit" disabled={submitting}>
                {submitting ? <Spinner /> : <Send size={14} />} Submit simulated order
              </button>
              <button className="btn" type="button" onClick={() => { setQuantity("1"); setLimitPrice(""); setStopLoss(""); setTakeProfit(""); setError(null); setReasons([]); }}>Reset</button>
            </div>

            {lastOrder && (
              <div className="note success" style={{ flexDirection: "column", alignItems: "flex-start", gap: 3 }}>
                <span style={{ fontWeight: 600 }}>Order #{lastOrder.id} · {lastOrder.status}</span>
                <span className="mono" style={{ fontSize: 10.5 }}>
                  {lastOrder.side} {compact(lastOrder.quantity)} {lastOrder.symbol} @ {money(lastOrder.fill_price)} · fees {money(lastOrder.fees)} · slippage {money(lastOrder.slippage)}
                </span>
              </div>
            )}
          </form>
        </Card>

        <Card>
          <CardHead title="Execution rules" subtitle="What the simulator actually does" />
          <div className="card-pad" style={{ fontSize: 11.5, color: "var(--muted)", display: "grid", gap: 10 }}>
            <div><strong style={{ color: "var(--text)" }}>Market:</strong> fills immediately at the last provider price plus configured slippage.</div>
            <div><strong style={{ color: "var(--text)" }}>Limit BUY:</strong> fills only when the last price is at or below your limit; otherwise the order rests as OPEN and is checked every 30 seconds, with a fresh risk check before it fills.</div>
            <div><strong style={{ color: "var(--text)" }}>Limit SELL:</strong> fills only when the last price is at or above your limit.</div>
            <div><strong style={{ color: "var(--text)" }}>SELL:</strong> can only reduce an existing long position. Shorting is rejected deterministically.</div>
            <div><strong style={{ color: "var(--text)" }}>Risk:</strong> position size, daily loss, drawdown, exposure, concentration and leverage are checked server-side.</div>
            <div className="note warn"><AlertTriangle size={13} /> If provider data is unavailable and the service only has DEMO candles, execution is blocked rather than filled on synthetic prices.</div>
          </div>
        </Card>
      </div>

      <Card style={{ marginTop: 14 }}>
        <CardHead
          title="Order history"
          subtitle={`${rows.length} orders · ${filled} filled · ${open} resting · ${rejected} rejected`}
          action={
            <Tabs
              value={filter}
              onChange={setFilter}
              tabs={[
                { value: "all", label: "All" },
                { value: "FILLED", label: "Filled" },
                { value: "OPEN", label: "Open" },
                { value: "REJECTED", label: "Rejected" },
                { value: "CANCELLED", label: "Cancelled" },
              ]}
            />
          }
        />
        <ErrorNote error={orders.error} onRetry={() => void orders.refresh()} />
        {rows.length === 0 ? (
          <EmptyState icon={ListOrdered} title="No orders" message="Submit a simulated order from the ticket above." />
        ) : (
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>ID</th>
                  <th>Symbol</th>
                  <th>Side</th>
                  <th>Type</th>
                  <th className="num">Qty</th>
                  <th className="num">Limit</th>
                  <th>Status</th>
                  <th className="num">Fill</th>
                  <th className="num">Fees</th>
                  <th className="num">Slippage</th>
                  <th>Reason</th>
                  <th className="num">Submitted</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((order) => (
                  <tr key={order.id}>
                    <td className="mono">#{order.id}</td>
                    <td style={{ fontWeight: 600 }}>{order.symbol}</td>
                    <td><Badge tone={order.side === "BUY" ? "positive" : "negative"}>{order.side}</Badge></td>
                    <td className="faint">{order.order_type}</td>
                    <td className="num">{compact(order.quantity)}</td>
                    <td className="num">{order.limit_price ? money(order.limit_price) : "—"}</td>
                    <td>
                      <StatusBadge status={order.status} />
                      {order.status === "OPEN" && (
                        <button className="btn btn-sm" style={{ marginLeft: 6 }} disabled={cancelling !== null} onClick={() => void cancel(order.id)}>
                          {cancelling === order.id ? <Spinner /> : "Cancel"}
                        </button>
                      )}
                    </td>
                    <td className="num">{money(order.fill_price)}</td>
                    <td className="num muted">{money(order.fees)}</td>
                    <td className="num muted">{money(order.slippage)}</td>
                    <td className="faint" style={{ fontSize: 10, maxWidth: 170 }}>{order.reason}</td>
                    <td className="num faint" style={{ fontSize: 10 }}>{dateTime(order.submitted_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>

      <div className="grid grid-4" style={{ marginTop: 14 }}>
        <InlineStat label="Filled" value={filled} tone="var(--green)" />
        <InlineStat label="Resting" value={open} tone="var(--amber)" />
        <InlineStat label="Rejected" value={rejected} tone="var(--red)" />
        <InlineStat label="Universe timeframes" value={TIMEFRAMES.join(", ")} />
      </div>
    </>
  );
}
