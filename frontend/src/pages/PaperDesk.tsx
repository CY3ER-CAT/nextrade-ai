import { useState } from "react";
import { Link } from "react-router-dom";
import { AlertTriangle, PlayCircle, RefreshCw, ShieldCheck, Sparkles, StopCircle, Wallet } from "lucide-react";
import { api, ApiError } from "../services/api";
import { useApi, useElapsed } from "../hooks/useApi";
import { useApp } from "../state/AppState";
import { ConfirmDialog } from "../components/ConfirmDialog";
import { SignalTable } from "../components/tables";
import {
  Badge,
  Card,
  CardHead,
  EmptyState,
  ErrorNote,
  Field,
  InlineStat,
  KV,
  PageHeader,
  Spinner,
  Stat,
  StatusBadge,
} from "../components/ui";
import type { AnalysisReport } from "../types";
import { compact, money, pct, pnlClass } from "../lib/format";

export function PaperDesk() {
  const { notify } = useApp();
  const portfolio = useApi((signal) => api.portfolio(signal), [], { interval: 20000 });
  const signals = useApi((signal) => api.signals({ status: "approved", limit: 12 }, signal), [], { interval: 25000 });
  const orders = useApi((signal) => api.orders({ limit: 10 }, signal), [], { interval: 25000 });
  const instruments = useApi((signal) => api.instruments(signal), []);
  const [symbol, setSymbol] = useState("NVDA");
  const [running, setRunning] = useState(false);
  const [report, setReport] = useState<AnalysisReport | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [tradeBusy, setTradeBusy] = useState(false);
  const [tradeMessage, setTradeMessage] = useState<{ tone: "success" | "danger"; text: string } | null>(null);
  const [haltConfirm, setHaltConfirm] = useState(false);
  const [reason, setReason] = useState("");
  const [haltBusy, setHaltBusy] = useState(false);
  const elapsed = useElapsed(running);

  const account = portfolio.data?.portfolio;
  const halted = account?.halted ?? false;

  const run = async () => {
    setRunning(true);
    setError(null);
    setReport(null);
    setTradeMessage(null);
    try {
      const result = await api.analyze(symbol, "1d", false);
      setReport(result);
      notify("FAST analysis complete", `${result.symbol} · ${result.signal?.direction ?? "no trade"} · ${result.signal?.status ?? ""}`, "info");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Analysis failed");
    } finally {
      setRunning(false);
    }
  };

  const trade = async () => {
    if (!report?.signal?.id) return;
    setTradeBusy(true);
    setTradeMessage(null);
    try {
      const result = await api.paperTradeSignal(report.signal.id);
      setTradeMessage({ tone: "success", text: `Filled ${result.order?.quantity} ${result.order?.symbol} at ${money(result.order?.fill_price)} (fees ${money(result.order?.fees)}).` });
      notify("Paper fill", `${result.order?.symbol} ${result.order?.side} ${result.order?.quantity}`, "positive");
      await portfolio.refresh();
      await signals.refresh();
      await orders.refresh();
    } catch (cause) {
      const message = cause instanceof ApiError ? cause.message : cause instanceof Error ? cause.message : "Blocked";
      setTradeMessage({ tone: "danger", text: message });
    } finally {
      setTradeBusy(false);
    }
  };

  const toggleHalt = async () => {
    setHaltBusy(true);
    try {
      await api.haltPaper(!halted, reason || (halted ? "Manual resume" : "Manual halt from paper desk"));
      notify(halted ? "Paper trading resumed" : "Paper trading halted", reason || "State changed from the paper desk.", halted ? "positive" : "warning");
      setHaltConfirm(false);
      setReason("");
      await portfolio.refresh();
    } catch (cause) {
      notify("State change failed", cause instanceof Error ? cause.message : "Request failed", "negative");
    } finally {
      setHaltBusy(false);
    }
  };

  return (
    <>
      <PageHeader
        eyebrow="Simulation desk"
        title="Paper trading"
        description="A controlled loop: analyse, validate, risk-check, size, simulate. Halt the account at any time to block new orders."
        actions={
          <>
            <button className="btn" onClick={() => { void portfolio.refresh(); void signals.refresh(); void orders.refresh(); }} disabled={portfolio.refreshing}>
              {portfolio.refreshing ? <Spinner /> : <RefreshCw size={14} />} Refresh state
            </button>
            <button className={`btn ${halted ? "btn-primary" : "btn-danger"}`} onClick={() => setHaltConfirm(true)}>
              {halted ? <PlayCircle size={14} /> : <StopCircle size={14} />} {halted ? "Resume trading" : "Halt trading"}
            </button>
          </>
        }
      />

      <ErrorNote error={portfolio.error} onRetry={() => void portfolio.refresh()} />

      {account && (
        <>
          <div className="grid grid-4" style={{ marginTop: 14 }}>
            <Stat label="Equity" value={money(account.equity)} icon={Wallet} tone={account.total_return_pct >= 0 ? "positive" : "negative"} foot={<span className={pnlClass(account.total_return_pct)}>{pct(account.total_return_pct)}</span>} />
            <Stat label="Cash" value={money(account.cash)} foot={<span className="faint">{pct(account.exposure_pct)} invested</span>} />
            <Stat label="Open positions" value={account.open_positions} foot={<span className="faint">{compact(account.invested_value)} at risk</span>} />
            <Stat
              label="Trading state"
              value={halted ? "HALTED" : "ACTIVE"}
              tone={halted ? "warning" : "positive"}
              icon={ShieldCheck}
              foot={<span className="faint">server-enforced</span>}
            />
          </div>

          {halted && (
            <div className="note warn" style={{ marginTop: 12 }}>
              <AlertTriangle size={13} /> The account is halted. BUY pre-trade checks will reject every new simulated order until you resume.
            </div>
          )}

          <div className="split-wide" style={{ marginTop: 14 }}>
            <Card>
              <CardHead title="FAST analysis → paper trade" subtitle="Quick deterministic scan. Use AI Analysis for the full DEEP pipeline." action={<Badge tone="info">FAST</Badge>} />
              <div className="card-pad">
                <div style={{ display: "flex", gap: 8, alignItems: "flex-end", flexWrap: "wrap" }}>
                  <Field label="Symbol" style={{ flex: "1 1 200px" }}>
                    <select className="select" value={symbol} onChange={(event) => setSymbol(event.target.value)}>
                      {(instruments.data?.instruments ?? []).map((instrument) => (
                        <option key={instrument.symbol} value={instrument.symbol}>{instrument.symbol}</option>
                      ))}
                    </select>
                  </Field>
                  <button className="btn btn-primary" onClick={() => void run()} disabled={running}>
                    {running ? <Spinner /> : <Sparkles size={14} />} {running ? `Analysing ${elapsed}s` : "Run FAST scan"}
                  </button>
                </div>

                <ErrorNote error={error} />

                {report && (
                  <div style={{ marginTop: 14 }}>
                    <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap", marginBottom: 8 }}>
                      <Badge tone={report.signal?.direction === "BUY" ? "positive" : report.signal?.direction === "SELL" ? "negative" : "neutral"}>
                        {report.signal?.direction ?? "NO TRADE"}
                      </Badge>
                      <StatusBadge status={report.signal?.status} />
                      <span className="faint mono" style={{ fontSize: 10.5 }}>{report.symbol} · {report.timeframe} · {report.data_source}</span>
                    </div>
                    <div className="grid grid-2" style={{ gap: 8 }}>
                      <InlineStat label="Entry" value={money(report.signal?.entry)} />
                      <InlineStat label="Confidence" value={`${((report.signal?.confidence ?? 0) * 100).toFixed(0)}%`} />
                      <InlineStat label="Stop" value={money(report.signal?.stop_loss)} tone="var(--red)" />
                      <InlineStat label="Target" value={money(report.signal?.take_profit)} tone="var(--green)" />
                      <InlineStat label="Risk approved" value={report.risk?.approved ? "YES" : "NO"} tone={report.risk?.approved ? "var(--green)" : "var(--red)"} />
                      <InlineStat label="Suggested qty" value={report.risk?.suggested_quantity ? compact(Number(report.risk.suggested_quantity)) : "—"} />
                    </div>

                    <details style={{ marginTop: 10 }}>
                      <summary className="faint" style={{ fontSize: 10.5, cursor: "pointer" }}>Supervisor explanation</summary>
                      <p style={{ fontSize: 11.5, color: "var(--muted)", lineHeight: 1.65 }}>{report.explanation}</p>
                    </details>

                    {report.signal?.status === "approved" && report.signal.direction === "BUY" && (
                      <button className="btn btn-primary" style={{ marginTop: 10 }} onClick={() => void trade()} disabled={tradeBusy || halted}>
                        {tradeBusy ? <Spinner /> : <PlayCircle size={14} />} {halted ? "Account halted" : "Execute approved BUY in simulator"}
                      </button>
                    )}
                    {report.signal?.status !== "approved" && (
                      <div className="note" style={{ marginTop: 10 }}><ShieldCheck size={13} /> No executable signal. The candidate is stored for review only.</div>
                    )}
                    {report.signal?.status === "approved" && report.signal.direction !== "BUY" && (
                      <div className="note warn" style={{ marginTop: 10 }}><AlertTriangle size={13} /> SELL candidates cannot open shorts in this paper account.</div>
                    )}
                    {tradeMessage && (
                      <div className={`note ${tradeMessage.tone}`} style={{ marginTop: 10 }}>
                        {tradeMessage.tone === "success" ? <ShieldCheck size={13} /> : <AlertTriangle size={13} />} {tradeMessage.text}
                      </div>
                    )}
                  </div>
                )}
              </div>
            </Card>

            <Card>
              <CardHead title="Approved queue" subtitle="Signals waiting for a simulated entry" action={<Link className="btn btn-sm" to="/signals">Review</Link>} />
              <SignalTable signals={(signals.data?.signals ?? []).slice(0, 6)} compactView />
            </Card>
          </div>

          <Card style={{ marginTop: 14 }}>
            <CardHead title="Recent fills" subtitle="Newest simulated executions" action={<Link className="btn btn-sm" to="/orders">Order history</Link>} />
            {(orders.data?.orders ?? []).length === 0 ? (
              <EmptyState title="No simulated orders" message="Execute an approved BUY from this desk or the order ticket." />
            ) : (
              <div className="table-wrap">
                <table className="table">
                  <thead><tr><th>ID</th><th>Symbol</th><th>Side</th><th className="num">Qty</th><th>Status</th><th className="num">Fill</th><th className="num">Fees</th><th>Reason</th></tr></thead>
                  <tbody>
                    {(orders.data?.orders ?? []).map((order) => (
                      <tr key={order.id}>
                        <td className="mono">#{order.id}</td>
                        <td style={{ fontWeight: 600 }}>{order.symbol}</td>
                        <td><Badge tone={order.side === "BUY" ? "positive" : "negative"}>{order.side}</Badge></td>
                        <td className="num">{compact(order.quantity)}</td>
                        <td><StatusBadge status={order.status} /></td>
                        <td className="num">{money(order.fill_price)}</td>
                        <td className="num muted">{money(order.fees)}</td>
                        <td className="faint" style={{ fontSize: 10 }}>{order.reason}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Card>

          <Card style={{ marginTop: 14 }}>
            <CardHead title="Guardrails" subtitle="Hard limits enforced by the deterministic engine" />
            <div className="card-pad grid-2" style={{ display: "grid", gap: 8 }}>
              <div>
                <KV k="Long only" v="Enforced" />
                <KV k="Max risk per trade" v="1.0% equity" />
                <KV k="Max daily loss" v="2.0% equity" />
                <KV k="Max drawdown" v="10.0% equity" />
              </div>
              <div>
                <KV k="Max open positions" v="5" />
                <KV k="Max exposure" v="60%" />
                <KV k="Max concentration" v="25%" />
                <KV k="Leverage" v="1.0x max" />
              </div>
            </div>
            <div className="card-pad" style={{ paddingTop: 0 }}>
              <div className="note">
                <ShieldCheck size={13} /> Values above are defaults. Edit them on the Risk page. The LLM never sees an execution path and cannot override a rejection.
              </div>
            </div>
          </Card>
        </>
      )}

      <ConfirmDialog
        open={haltConfirm}
        title={halted ? "Resume paper trading" : "Halt paper trading"}
        message={
          <div>
            {halted
              ? "Resuming allows BUY pre-trade checks to pass again, subject to every other risk limit."
              : "Halting blocks all new simulated BUY orders immediately. Existing positions remain open and can still be closed."}
            <Field label="Reason" style={{ marginTop: 10 }}>
              <input className="input" value={reason} onChange={(event) => setReason(event.target.value)} placeholder={halted ? "Resume after review" : "Manual risk review"} />
            </Field>
          </div>
        }
        confirmLabel={halted ? "Resume" : "Halt trading"}
        tone={halted ? "primary" : "danger"}
        busy={haltBusy}
        onConfirm={() => void toggleHalt()}
        onCancel={() => setHaltConfirm(false)}
      />
    </>
  );
}
