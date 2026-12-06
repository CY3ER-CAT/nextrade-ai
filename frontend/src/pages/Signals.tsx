import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { AlertTriangle, CheckCircle2, PlayCircle, RefreshCw, ShieldCheck, Sparkles, X, XCircle } from "lucide-react";
import { api, ApiError } from "../services/api";
import { useApi } from "../hooks/useApi";
import { useApp } from "../state/AppState";
import { SignalTable } from "../components/tables";
import {
  Badge,
  Card,
  CardHead,
  ConfidenceBar,
  ErrorNote,
  Field,
  InlineStat,
  KV,
  PageHeader,
  Spinner,
  StatusBadge,
  Tabs,
} from "../components/ui";
import type { Signal } from "../types";
import { dateTime, money, number, pct, titleCase } from "../lib/format";

type Filter = "all" | "approved" | "inconclusive" | "rejected" | "executed";

export function Signals() {
  const { notify } = useApp();
  const [filter, setFilter] = useState<Filter>("all");
  const [symbolFilter, setSymbolFilter] = useState("");
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [detail, setDetail] = useState<Record<string, any> | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [actionBusy, setActionBusy] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);

  const signals = useApi(
    (signal) => api.signals({ status: filter === "all" ? undefined : filter, symbol: symbolFilter || undefined, limit: 200 }, signal),
    [filter, symbolFilter],
    { interval: 25000 },
  );

  const rows = signals.data?.signals ?? [];
  const counts = {
    all: rows.length,
    approved: rows.filter((row) => row.status === "approved").length,
    inconclusive: rows.filter((row) => row.status === "inconclusive").length,
    rejected: rows.filter((row) => row.status === "rejected").length,
    executed: rows.filter((row) => row.status === "executed").length,
  };
  const buys = rows.filter((row) => row.direction === "BUY").length;
  const avgConfidence = rows.length ? rows.reduce((sum, row) => sum + row.confidence, 0) / rows.length : 0;

  const loadDetail = async (id: number) => {
    setSelectedId(id);
    setDetail(null);
    setDetailLoading(true);
    setActionError(null);
    try {
      setDetail(await api.signal(id));
    } catch (cause) {
      setActionError(cause instanceof Error ? cause.message : "Could not load signal");
    } finally {
      setDetailLoading(false);
    }
  };

  useEffect(() => {
    if (selectedId === null) return;
    const handle = (event: KeyboardEvent) => {
      if (event.key === "Escape") setSelectedId(null);
    };
    window.addEventListener("keydown", handle);
    return () => window.removeEventListener("keydown", handle);
  }, [selectedId]);

  const trade = async () => {
    if (selectedId === null) return;
    setActionBusy(true);
    setActionError(null);
    try {
      const result = await api.paperTradeSignal(selectedId);
      notify("Paper order submitted", `${result.order?.symbol} ${result.order?.side} ${result.order?.quantity} @ ${money(result.order?.fill_price)}`, "positive");
      await signals.refresh();
      await loadDetail(selectedId);
    } catch (cause) {
      const message = cause instanceof ApiError ? cause.message : cause instanceof Error ? cause.message : "Order rejected";
      setActionError(message);
      notify("Paper trade blocked", message, "negative");
    } finally {
      setActionBusy(false);
    }
  };

  const reject = async () => {
    if (selectedId === null) return;
    setActionBusy(true);
    try {
      await api.rejectSignal(selectedId);
      notify("Signal rejected", `Signal #${selectedId} marked rejected.`, "info");
      await signals.refresh();
      await loadDetail(selectedId);
    } catch (cause) {
      setActionError(cause instanceof Error ? cause.message : "Could not reject signal");
    } finally {
      setActionBusy(false);
    }
  };

  const signal: Signal | null = detail?.signal ?? null;
  const validations: Array<Record<string, any>> = detail?.validations ?? [];
  const risk: Record<string, any> | null = detail?.risk ?? null;

  return (
    <>
      <PageHeader
        eyebrow="Validated opportunities"
        title="Signals"
        description="Every signal is persisted with its evidence, validation scores and risk decision. Approval is deterministic; the LLM only produces narrative."
        actions={
          <>
            <Link className="btn" to="/analysis"><Sparkles size={14} /> New analysis</Link>
            <button className="btn" onClick={() => void signals.refresh()} disabled={signals.refreshing}>
              {signals.refreshing ? <Spinner /> : <RefreshCw size={14} />} Refresh
            </button>
          </>
        }
      />

      <ErrorNote error={signals.error} onRetry={() => void signals.refresh()} />

      <div className="grid grid-4" style={{ marginTop: 14 }}>
        <InlineStat label="Total returned" value={counts.all} />
        <InlineStat label="Approved" value={counts.approved} tone="var(--green)" />
        <InlineStat label="Inconclusive" value={counts.inconclusive} tone="var(--amber)" />
        <InlineStat label="Buy / sell mix" value={`${buys} / ${rows.length - buys}`} />
      </div>

      <Card style={{ marginTop: 14 }}>
        <div className="card-pad" style={{ display: "flex", gap: 10, alignItems: "flex-end", flexWrap: "wrap" }}>
          <Tabs
            value={filter}
            onChange={setFilter}
            tabs={[
              { value: "all", label: "All", count: signals.data?.count },
              { value: "approved", label: "Approved" },
              { value: "inconclusive", label: "Inconclusive" },
              { value: "rejected", label: "Rejected" },
              { value: "executed", label: "Executed" },
            ]}
          />
          <div style={{ marginLeft: "auto", display: "flex", gap: 8, alignItems: "center" }}>
            <Field label="Symbol" style={{ width: 150 }}>
              <input
                className="input mono"
                placeholder="e.g. NVDA"
                value={symbolFilter}
                onChange={(event) => setSymbolFilter(event.target.value.toUpperCase())}
              />
            </Field>
            <span className="faint" style={{ fontSize: 10.5, paddingBottom: 9 }}>
              {rows.length} rows · avg confidence {(avgConfidence * 100).toFixed(0)}%
            </span>
          </div>
        </div>
        <div className="divider" style={{ margin: 0 }} />
        <SignalTable signals={rows} onSelect={(row) => void loadDetail(row.id)} />
      </Card>

      <Card style={{ marginTop: 14 }}>
        <CardHead title="Signal lifecycle" subtitle="What happens after the supervisor produces a candidate" />
        <div className="card-pad" style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit,minmax(180px,1fr))", gap: 10 }}>
          {[
            ["1 · Generate", "Strategies emit a candidate with rule evidence."],
            ["2 · Validate", "Independent validator scores trend, momentum, volume, patterns, sentiment."],
            ["3 · Risk gate", "Deterministic engine enforces size, exposure, drawdown and stop rules."],
            ["4 · Persist", "Approved, inconclusive or rejected status is stored with reasons."],
            ["5 · Simulate", "Only approved BUY signals can be sent to the paper simulator."],
          ].map(([title, body]) => (
            <div key={title} style={{ padding: 12, borderRadius: 10, border: "1px solid var(--line-soft)", background: "rgba(255,255,255,.02)" }}>
              <div style={{ fontSize: 11.5, fontWeight: 600, color: "var(--green)" }}>{title}</div>
              <div className="faint" style={{ fontSize: 10.5, marginTop: 4 }}>{body}</div>
            </div>
          ))}
        </div>
      </Card>

      {selectedId !== null && (
        <>
          <div className="drawer-backdrop" onClick={() => setSelectedId(null)} />
          <aside className="drawer">
            <div className="drawer-head">
              <div>
                <div className="card-subtitle">Signal #{selectedId}</div>
                <div style={{ fontSize: 15, fontWeight: 650 }}>
                  {signal ? `${signal.symbol} · ${signal.direction}` : "Loading signal"}
                </div>
              </div>
              <div style={{ display: "flex", gap: 6 }}>
                {signal && <StatusBadge status={signal.status} />}
                <button className="btn btn-ghost btn-icon" onClick={() => setSelectedId(null)}><X size={16} /></button>
              </div>
            </div>
            <div className="drawer-body">
              {detailLoading && <Spinner label="Loading signal detail…" />}
              <ErrorNote error={actionError} />
              {signal && (
                <>
                  <div className="grid grid-2" style={{ gap: 8 }}>
                    <InlineStat label="Entry" value={money(signal.entry_price)} />
                    <InlineStat label="Confidence" value={`${(signal.confidence * 100).toFixed(0)}%`} />
                    <InlineStat label="Stop" value={money(signal.stop_loss)} tone="var(--red)" />
                    <InlineStat label="Target" value={money(signal.take_profit)} tone="var(--green)" />
                    <InlineStat label="Risk/reward" value={signal.risk_reward ? `${number(signal.risk_reward)} : 1` : "—"} />
                    <InlineStat label="Created" value={dateTime(signal.created_at)} />
                  </div>

                  <div style={{ marginTop: 14 }}>
                    <ConfidenceBar value={signal.confidence} label="Evidence score" />
                  </div>

                  <div style={{ marginTop: 14 }}>
                    <div className="field-label" style={{ marginBottom: 6 }}>Strategy & rationale</div>
                    <Badge tone="violet">{signal.strategy}</Badge>
                    <p style={{ fontSize: 12, color: "var(--muted)", lineHeight: 1.65 }}>{signal.rationale || "No rationale stored."}</p>
                  </div>

                  {validations.length > 0 && (
                    <div style={{ marginTop: 14 }}>
                      <div className="field-label" style={{ marginBottom: 6 }}>Validation passes</div>
                      {validations.map((validation, index) => (
                        <div key={index} style={{ padding: 10, borderRadius: 9, border: "1px solid var(--line-soft)", marginBottom: 8 }}>
                          <div style={{ display: "flex", justifyContent: "space-between", gap: 8 }}>
                            <strong style={{ fontSize: 11.5 }}>{validation.validator}</strong>
                            <StatusBadge status={validation.status} />
                          </div>
                          <div className="mono" style={{ fontSize: 10.5, color: "var(--muted)", marginTop: 3 }}>
                            score {number(validation.score)}
                          </div>
                          <ul style={{ margin: "6px 0 0", paddingLeft: 16, fontSize: 10.5, color: "var(--muted)" }}>
                            {(validation.reasons ?? []).slice(0, 6).map((reason: string, reasonIndex: number) => (
                              <li key={reasonIndex}>{reason}</li>
                            ))}
                          </ul>
                        </div>
                      ))}
                    </div>
                  )}

                  {risk && (
                    <div style={{ marginTop: 14 }}>
                      <div className="field-label" style={{ marginBottom: 6 }}>Risk decision</div>
                      <div className={`note ${risk.approved ? "success" : "danger"}`} style={{ marginBottom: 8 }}>
                        {risk.approved ? <CheckCircle2 size={13} /> : <XCircle size={13} />}
                        {risk.approved ? "Approved by the deterministic risk engine." : "Blocked by risk controls."}
                      </div>
                      <KV k="Suggested quantity" v={number(risk.position_size, 2)} />
                      <KV k="Risk amount" v={money(risk.risk_amount)} />
                      {risk.reasons?.map((reason: string, index: number) => (
                        <div key={index} className="faint" style={{ fontSize: 10.5, marginTop: 3 }}>• {reason}</div>
                      ))}
                      <details style={{ marginTop: 8 }}>
                        <summary className="faint" style={{ fontSize: 10.5, cursor: "pointer" }}>Raw checks</summary>
                        <pre className="mono" style={{ fontSize: 9.5, whiteSpace: "pre-wrap", color: "var(--muted)", marginTop: 6 }}>
                          {JSON.stringify(risk.metrics, null, 2)}
                        </pre>
                      </details>
                    </div>
                  )}

                  <div style={{ marginTop: 14, display: "flex", flexDirection: "column", gap: 8 }}>
                    {signal.status === "approved" && signal.direction === "BUY" && (
                      <button className="btn btn-primary" onClick={() => void trade()} disabled={actionBusy}>
                        {actionBusy ? <Spinner /> : <PlayCircle size={14} />} Send to paper simulator
                      </button>
                    )}
                    {signal.status === "approved" && signal.direction === "SELL" && (
                      <div className="note warn">
                        <AlertTriangle size={13} /> SELL signals cannot open a simulated short. Shorting is disabled.
                      </div>
                    )}
                    {signal.status !== "executed" && signal.status !== "rejected" && (
                      <button className="btn btn-danger" onClick={() => void reject()} disabled={actionBusy}>
                        <XCircle size={14} /> Reject signal
                      </button>
                    )}
                    <Link className="btn" to={`/analysis?symbol=${encodeURIComponent(signal.symbol)}`}>
                      <Sparkles size={14} /> Run fresh analysis on {signal.symbol}
                    </Link>
                  </div>

                  <div className="divider" />
                  <div className="faint" style={{ fontSize: 10.5, display: "flex", gap: 6 }}>
                    <ShieldCheck size={13} style={{ flexShrink: 0 }} />
                    Status is {titleCase(signal.status)}. Execution is simulated and long-only. {signal.is_demo ? "This signal used DEMO data." : "This signal used provider data."}
                  </div>
                </>
              )}
            </div>
          </aside>
        </>
      )}
    </>
  );
}
