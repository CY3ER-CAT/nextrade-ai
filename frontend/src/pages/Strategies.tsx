import { useState } from "react";
import { Link } from "react-router-dom";
import { CornerDownRight, FlaskConical, Layers, Play, Plus, RefreshCw, Settings2, X } from "lucide-react";
import { api } from "../services/api";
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
  KV,
  PageHeader,
  Spinner,
  StatusBadge,
} from "../components/ui";
import type { Strategy } from "../types";
import { money, number, titleCase } from "../lib/format";
import { TIMEFRAMES } from "../lib/timeframes";

const CATEGORY_TONE: Record<string, "positive" | "info" | "violet" | "warning" | "neutral"> = {
  trend: "positive",
  momentum: "info",
  mean_reversion: "violet",
  breakout: "warning",
  volatility: "neutral",
  composite: "info",
};

export function Strategies() {
  const { notify } = useApp();
  const strategies = useApi((signal) => api.strategies(signal), []);
  const instruments = useApi((signal) => api.instruments(signal), []);
  const [evaluating, setEvaluating] = useState<Strategy | null>(null);
  const [symbol, setSymbol] = useState("AAPL");
  const [timeframe, setTimeframe] = useState("1d");
  const [result, setResult] = useState<Record<string, any> | null>(null);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [showCreate, setShowCreate] = useState(false);

  const rows = strategies.data?.strategies ?? [];
  const categories = [...new Set(rows.map((row) => row.category))];

  const evaluate = async (strategy: Strategy, overrideSymbol = symbol, overrideTimeframe = timeframe) => {
    setEvaluating(strategy);
    setRunning(true);
    setResult(null);
    setError(null);
    try {
      setResult(await api.evaluateStrategy(strategy.slug, overrideSymbol, overrideTimeframe));
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Evaluation failed");
    } finally {
      setRunning(false);
    }
  };

  return (
    <>
      <PageHeader
        eyebrow="Rule library"
        title="Strategies"
        description="Deterministic strategy definitions evaluated on closed candles. Confidence is an evidence score, not a probability of profit."
        actions={
          <>
            <button className="btn" onClick={() => void strategies.refresh()} disabled={strategies.refreshing}>
              {strategies.refreshing ? <Spinner /> : <RefreshCw size={14} />} Refresh
            </button>
            <button className="btn btn-primary" onClick={() => setShowCreate(true)}><Plus size={14} /> New strategy</button>
          </>
        }
      />

      <ErrorNote error={strategies.error} onRetry={() => void strategies.refresh()} />

      <div className="grid grid-4" style={{ marginTop: 14 }}>
        <InlineStat label="Strategies" value={rows.length} />
        <InlineStat label="Categories" value={categories.length} />
        <InlineStat label="Active" value={rows.filter((row) => row.is_active).length} tone="var(--green)" />
        <InlineStat label="Versions" value={rows.reduce((sum, row) => sum + row.versions.length, 0)} />
      </div>

      <div className="grid grid-3" style={{ marginTop: 14 }}>
        {rows.map((strategy) => {
          const current = strategy.versions.find((version) => version.is_current) ?? strategy.versions[0];
          return (
            <Card key={strategy.slug} className="card-hover">
              <div className="card-pad" style={{ display: "flex", flexDirection: "column", gap: 10, minHeight: 220 }}>
                <div style={{ display: "flex", justifyContent: "space-between", gap: 8 }}>
                  <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                    <span style={{ width: 30, height: 30, borderRadius: 8, display: "grid", placeItems: "center", background: "var(--violet-soft)", border: "1px solid rgba(167,139,250,.2)" }}>
                      <Layers size={15} style={{ color: "var(--violet)" }} />
                    </span>
                    <div>
                      <div style={{ fontSize: 12.5, fontWeight: 600 }}>{strategy.name}</div>
                      <div className="faint mono" style={{ fontSize: 9.5 }}>{strategy.slug}</div>
                    </div>
                  </div>
                  <Badge tone={CATEGORY_TONE[strategy.category] ?? "neutral"}>{titleCase(strategy.category)}</Badge>
                </div>
                <p className="muted" style={{ fontSize: 11.5, margin: 0, flex: 1 }}>{strategy.description}</p>
                <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                  <Badge tone={strategy.is_active ? "positive" : "neutral"}>{strategy.is_active ? "enabled" : "disabled"}</Badge>
                  <Badge tone="neutral">v{current?.version ?? "—"}</Badge>
                  <Badge tone="neutral">{Object.keys(current?.parameters ?? {}).length} params</Badge>
                </div>
                <div style={{ display: "flex", gap: 6 }}>
                  <button className="btn btn-sm btn-primary" style={{ flex: 1 }} onClick={() => { setEvaluating(strategy); setResult(null); setError(null); }}>
                    <Play size={12} /> Evaluate now
                  </button>
                  <Link className="btn btn-sm" to={`/backtesting?strategy=${strategy.slug}`}><FlaskConical size={12} /> Backtest</Link>
                </div>
              </div>
            </Card>
          );
        })}
        {rows.length === 0 && !strategies.loading && (
          <Card style={{ gridColumn: "1 / -1" }}>
            <EmptyState title="No strategies" message="Seed the backend or create a strategy definition." />
          </Card>
        )}
      </div>

      {showCreate && <CreateStrategyDrawer onClose={() => setShowCreate(false)} onCreated={() => void strategies.refresh()} />}

      {evaluating && (
        <>
          <div className="drawer-backdrop" onClick={() => setEvaluating(null)} />
          <aside className="drawer">
            <div className="drawer-head">
              <div>
                <div className="card-subtitle">Evaluate strategy</div>
                <div style={{ fontSize: 15, fontWeight: 650 }}>{evaluating.name}</div>
              </div>
              <button className="btn btn-ghost btn-icon" onClick={() => setEvaluating(null)}><X size={16} /></button>
            </div>
            <div className="drawer-body">
              <div style={{ display: "flex", gap: 8, alignItems: "flex-end", flexWrap: "wrap" }}>
                <Field label="Symbol" style={{ flex: "1 1 150px" }}>
                  <select className="select" value={symbol} onChange={(event) => setSymbol(event.target.value)}>
                    {(instruments.data?.instruments ?? []).map((instrument) => (
                      <option key={instrument.symbol} value={instrument.symbol}>{instrument.symbol}</option>
                    ))}
                  </select>
                </Field>
                <Field label="Timeframe" style={{ flex: "0 1 100px" }}>
                  <select className="select" value={timeframe} onChange={(event) => setTimeframe(event.target.value)}>
                    {TIMEFRAMES.map((value) => <option key={value} value={value}>{value}</option>)}
                  </select>
                </Field>
                <button className="btn btn-primary" onClick={() => void evaluate(evaluating)} disabled={running}>
                  {running ? <Spinner /> : <Play size={14} />} Run
                </button>
              </div>

              <ErrorNote error={error} />

              {running && <div style={{ marginTop: 14 }}><Spinner label="Evaluating closed candles…" /></div>}

              {result && !running && (
                <div style={{ marginTop: 16 }}>
                  {result.signal ? (
                    <>
                      <div style={{ display: "flex", alignItems: "center", gap: 10, marginBottom: 10 }}>
                        <Badge tone={result.signal.direction === "BUY" ? "positive" : "negative"}>{result.signal.direction}</Badge>
                        <Badge tone={result.is_demo ? "warning" : "info"}>{result.is_demo ? "DEMO DATA" : result.source}</Badge>
                        <span className="faint mono" style={{ fontSize: 10.5 }}>{result.symbol} · {result.timeframe}</span>
                      </div>
                      <div className="grid grid-2" style={{ gap: 8 }}>
                        <InlineStat label="Entry" value={money(result.signal.entry)} />
                        <InlineStat label="Confidence" value={`${(result.signal.confidence * 100).toFixed(0)}%`} />
                        <InlineStat label="Stop" value={money(result.signal.stop_loss)} tone="var(--red)" />
                        <InlineStat label="Target" value={money(result.signal.take_profit)} tone="var(--green)" />
                        <InlineStat label="Risk/reward" value={`${number(result.signal.risk_reward)} : 1`} />
                        <InlineStat label="Conditions" value={`${result.signal.conditions_met}/${result.signal.conditions_total}`} />
                      </div>
                      <div style={{ marginTop: 12 }}>
                        <div className="field-label">Evidence</div>
                        <ul style={{ margin: "6px 0 0", paddingLeft: 16, fontSize: 11.5, color: "var(--muted)" }}>
                          {(result.signal.reasons ?? []).map((reason: string, index: number) => <li key={index}>{reason}</li>)}
                        </ul>
                      </div>
                      <details style={{ marginTop: 12 }}>
                        <summary className="faint" style={{ fontSize: 10.5, cursor: "pointer" }}>Indicator snapshot</summary>
                        <pre className="mono" style={{ fontSize: 9.5, whiteSpace: "pre-wrap", color: "var(--muted)", marginTop: 6 }}>
                          {JSON.stringify(result.signal.indicators, null, 2)}
                        </pre>
                      </details>
                      <div className="note" style={{ marginTop: 12 }}>
                        This is an offline rule evaluation. It does not create a signal or place an order. Use the AI Analysis page for the validated pipeline.
                      </div>
                    </>
                  ) : (
                    <EmptyState
                      icon={CornerDownRight}
                      title="No entry candidate"
                      message={result.message ?? "Current conditions do not satisfy this strategy."}
                    />
                  )}
                </div>
              )}
            </div>
          </aside>
        </>
      )}
    </>
  );
}

function CreateStrategyDrawer({ onClose, onCreated }: { onClose: () => void; onCreated: () => void }) {
  const { notify } = useApp();
  const [name, setName] = useState("");
  const [slug, setSlug] = useState("");
  const [description, setDescription] = useState("");
  const [category, setCategory] = useState("technical");
  const [parameters, setParameters] = useState("{}");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const submit = async (event: React.FormEvent) => {
    event.preventDefault();
    setSaving(true);
    setError(null);
    try {
      let parsed: Record<string, unknown> = {};
      try {
        parsed = JSON.parse(parameters || "{}");
      } catch {
        throw new Error("Parameters must be valid JSON.");
      }
      await api.createStrategy({
        name,
        slug: slug || name.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/(^-|-$)/g, ""),
        description,
        category,
        parameters: parsed,
        entry_rules: {},
        exit_rules: {},
        risk_config: {},
      });
      notify("Strategy saved", `${name} added to the rule library.`, "positive");
      onCreated();
      onClose();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not save strategy");
    } finally {
      setSaving(false);
    }
  };

  return (
    <>
      <div className="drawer-backdrop" onClick={onClose} />
      <aside className="drawer">
        <div className="drawer-head">
          <div>
            <div className="card-subtitle">Rule library</div>
            <div style={{ fontSize: 15, fontWeight: 650 }}>Create strategy version</div>
          </div>
          <button className="btn btn-ghost btn-icon" onClick={onClose}><X size={16} /></button>
        </div>
        <form className="drawer-body" onSubmit={submit} style={{ display: "flex", flexDirection: "column", gap: 12 }}>
          <ErrorNote error={error} />
          <Field label="Name">
            <input className="input" value={name} onChange={(event) => setName(event.target.value)} required minLength={2} placeholder="Opening Range Breakout" />
          </Field>
          <Field label="Slug" hint="Lowercase letters, numbers and dashes. Existing slugs create a new version.">
            <input className="input mono" value={slug} onChange={(event) => setSlug(event.target.value)} placeholder="opening-range-breakout" pattern="[a-z0-9-]+" />
          </Field>
          <Field label="Category">
            <select className="select" value={category} onChange={(event) => setCategory(event.target.value)}>
              {["technical", "trend", "momentum", "mean_reversion", "breakout", "volatility", "composite"].map((value) => (
                <option key={value} value={value}>{value}</option>
              ))}
            </select>
          </Field>
          <Field label="Description">
            <textarea className="textarea" value={description} onChange={(event) => setDescription(event.target.value)} placeholder="What edge does this rule set express?" />
          </Field>
          <Field label="Parameters (JSON)" hint="Saved but not yet wired into the evaluation engine unless supported by the slug.">
            <textarea className="textarea mono" style={{ minHeight: 140 }} value={parameters} onChange={(event) => setParameters(event.target.value)} />
          </Field>
          <div className="note">
            <Settings2 size={13} /> Custom strategies are versioned. The built-in evaluators only run for known slugs, so a new slug is stored for research rather than silently producing signals.
          </div>
          <button className="btn btn-primary" type="submit" disabled={saving || !name.trim()}>
            {saving ? <Spinner /> : <Plus size={14} />} Save strategy
          </button>
        </form>
      </aside>
    </>
  );
}
