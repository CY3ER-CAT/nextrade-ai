import { useEffect, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import {
  AlertTriangle,
  ArrowRight,
  BrainCircuit,
  CheckCircle2,
  Clock,
  Gauge,
  Landmark,
  MessageSquare,
  Newspaper,
  PlayCircle,
  RefreshCw,
  ShieldCheck,
  Sparkles,
  Target,
  TrendingDown,
  TrendingUp,
  XCircle,
} from "lucide-react";
import { api, ApiError } from "../services/api";
import { useApi, useElapsed } from "../hooks/useApi";
import { useApp } from "../state/AppState";
import { PriceChart } from "../components/PriceChart";
import { DistributionBar } from "../components/charts";
import {
  Badge,
  Card,
  CardHead,
  ConfidenceBar,
  EmptyState,
  ErrorNote,
  Field,
  InlineStat,
  KV,
  PageHeader,
  Spinner,
  StatusBadge,
  Tabs,
} from "../components/ui";
import type { AnalysisReport } from "../types";
import { dateTime, money, number, pct, pnlClass, titleCase } from "../lib/format";
import { TIMEFRAMES } from "../lib/timeframes";

type Tab = "overview" | "indicators" | "patterns" | "news" | "agents";

export function Analysis() {
  const [params, setParams] = useSearchParams();
  const { notify } = useApp();
  const instruments = useApi((signal) => api.instruments(signal), []);
  const [symbol, setSymbol] = useState((params.get("symbol") ?? "AAPL").toUpperCase());
  const [timeframe, setTimeframe] = useState(params.get("timeframe") ?? "1d");
  const [deep, setDeep] = useState(true);
  const [report, setReport] = useState<AnalysisReport | null>(null);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [tab, setTab] = useState<Tab>("overview");
  const [trading, setTrading] = useState(false);
  const [tradeResult, setTradeResult] = useState<Record<string, any> | null>(null);
  const [question, setQuestion] = useState("");
  const [asking, setAsking] = useState(false);
  const [answer, setAnswer] = useState<Record<string, any> | null>(null);
  const elapsed = useElapsed(running);

  const chart = useApi(
    (signal) => api.chart(symbol, timeframe, 320, signal),
    [symbol, timeframe],
  );

  useEffect(() => {
    const querySymbol = (params.get("symbol") ?? "").toUpperCase();
    if (querySymbol && querySymbol !== symbol) {
      setSymbol(querySymbol);
      setReport(null);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [params]);

  const timeframes = chart.data?.supported_timeframes ?? [...TIMEFRAMES];

  const updateSymbol = (value: string) => {
    const next = value.toUpperCase();
    setSymbol(next);
    setReport(null);
    setParams({ symbol: next, timeframe });
  };

  const runAnalysis = async () => {
    setRunning(true);
    setError(null);
    setTradeResult(null);
    const started = Date.now();
    try {
      const result = await api.analyze(symbol, timeframe, deep);
      setReport(result);
      // The backend publishes analysis_complete/signal_update over the event
      // stream, which already produces the notification. Only add the local
      // timing note here to avoid duplicate toasts.
      notify("Inference finished", `Local ${deep ? "DEEP" : "FAST"} pass took ${((Date.now() - started) / 1000).toFixed(1)}s.`, "info");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Analysis failed");
    } finally {
      setRunning(false);
    }
  };

  const paperTrade = async () => {
    if (!report?.signal?.id) return;
    setTrading(true);
    try {
      const result = await api.paperTradeSignal(report.signal.id);
      setTradeResult(result);
      notify("Paper order filled", `${result.order?.symbol} ${result.order?.side} ${result.order?.quantity} @ ${money(result.order?.fill_price)}`, "positive");
    } catch (cause) {
      const detail = cause instanceof ApiError ? cause.message : cause instanceof Error ? cause.message : "Order rejected";
      setTradeResult({ error: detail, detail: cause instanceof ApiError ? cause.detail : undefined });
      notify("Paper trade blocked", detail, "negative");
    } finally {
      setTrading(false);
    }
  };

  const ask = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!question.trim()) return;
    setAsking(true);
    setAnswer(null);
    try {
      const result = await api.ask(question.trim());
      setAnswer(result);
    } catch (cause) {
      setAnswer({ answer: cause instanceof Error ? cause.message : "The assistant could not answer." });
    } finally {
      setAsking(false);
    }
  };

  const overlays = useMemo(() => {
    if (!chart.data || !report?.indicators) return [];
    const candles = chart.data.candles;
    if (candles.length === 0) return [];
    const ema20 = Number(report.indicators.ema20);
    const ema50 = Number(report.indicators.ema50);
    const lines = [];
    if (Number.isFinite(ema20)) {
      lines.push({ label: "EMA 20", color: "#79d4fb", data: candles.map((candle) => ({ time: candle.time, value: ema20 })) });
    }
    if (Number.isFinite(ema50)) {
      lines.push({ label: "EMA 50", color: "#a78bfa", data: candles.map((candle) => ({ time: candle.time, value: ema50 })) });
    }
    return lines;
  }, [chart.data, report]);

  const validation = report?.validation;
  const risk = report?.risk;
  const signal = report?.signal;

  return (
    <>
      <PageHeader
        eyebrow="Supervisor pipeline"
        title="AI market analysis"
        description="One local model runs 20 specialist workflows under a serialized queue. The supervisor aggregates evidence, validates it, then asks the deterministic risk engine for a decision."
        actions={<Link className="btn" to="/agents"><BrainCircuit size={14} /> View swarm</Link>}
      />

      <Card>
        <div className="card-pad" style={{ display: "flex", gap: 10, flexWrap: "wrap", alignItems: "flex-end" }}>
          <Field label="Instrument" style={{ flex: "1 1 220px" }}>
            <select className="select" value={symbol} onChange={(event) => updateSymbol(event.target.value)}>
              {!(instruments.data?.instruments ?? []).some((instrument) => instrument.symbol === symbol) && (
                <option value={symbol}>{symbol}</option>
              )}
              {(instruments.data?.instruments ?? []).map((instrument) => (
                <option key={instrument.symbol} value={instrument.symbol}>
                  {instrument.symbol} — {instrument.name}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Timeframe" style={{ flex: "0 1 120px" }}>
            <select
              className="select"
              value={timeframe}
              onChange={(event) => {
                setTimeframe(event.target.value);
                setParams({ symbol, timeframe: event.target.value });
              }}
            >
              {timeframes.map((value) => (
                <option key={value} value={value}>{value}</option>
              ))}
            </select>
          </Field>
          <Field label="Reasoning" style={{ flex: "0 1 170px" }}>
            <select className="select" value={deep ? "deep" : "fast"} onChange={(event) => setDeep(event.target.value === "deep")}>
              <option value="deep">DEEP · background synthesis</option>
              <option value="fast">FAST · quick scan</option>
            </select>
          </Field>
          <button className="btn btn-primary" onClick={() => void runAnalysis()} disabled={running}>
            {running ? <Spinner /> : <Sparkles size={14} />}
            {running ? `Analysing ${elapsed}s` : "Run full analysis"}
          </button>
          <div className="faint" style={{ fontSize: 10.5, paddingBottom: 9, maxWidth: 260 }}>
            DEEP passes can take 40–90s on this machine. The run is serialized to protect the shared model.
          </div>
        </div>
        {running && (
          <div className="card-pad" style={{ borderTop: "1px solid var(--line-soft)", display: "flex", gap: 12, alignItems: "center", flexWrap: "wrap" }}>
            <Spinner label="Specialists working:" />
            <Badge tone="info">Market data</Badge>
            <Badge tone="info">Indicators</Badge>
            <Badge tone="info">Patterns</Badge>
            <Badge tone="info">News</Badge>
            <Badge tone="info">Sentiment</Badge>
            <Badge tone="info">Strategies</Badge>
            <Badge tone="info">Validation</Badge>
            <Badge tone="info">Risk</Badge>
            <span className="faint" style={{ fontSize: 10.5 }}>{elapsed}s elapsed</span>
          </div>
        )}
      </Card>

      <ErrorNote error={error} onRetry={() => void runAnalysis()} />

      {!report && !running && (
        <Card style={{ marginTop: 14 }}>
          <div className="card-pad" style={{ display: "grid", gap: 12 }}>
            <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
              <BrainCircuit size={18} style={{ color: "var(--green)" }} />
              <strong style={{ fontSize: 13 }}>Ready to analyse {symbol}</strong>
            </div>
            <p className="muted" style={{ margin: 0, fontSize: 12, maxWidth: 760 }}>
              The pipeline fetches provider candles, computes technical indicators and patterns, pulls stored headlines,
              scores sentiment deterministically, evaluates every enabled strategy, validates the strongest candidate,
              then applies the hard risk limits. It stores a signal only when the candidate passes validation.
            </p>
            <div>
              <button className="btn btn-primary" onClick={() => void runAnalysis()}><Sparkles size={14} /> Run full analysis</button>
            </div>
          </div>
        </Card>
      )}

      {report && (
        <>
          <div className="grid grid-4" style={{ marginTop: 14 }}>
            <InlineStat
              label="Verdict"
              value={signal?.direction ?? "NO TRADE"}
              tone={signal?.direction === "BUY" ? "var(--green)" : signal?.direction === "SELL" ? "var(--red)" : "var(--muted)"}
            />
            <InlineStat label="Evidence score" value={signal ? `${(signal.confidence * 100).toFixed(0)}%` : "—"} />
            <InlineStat
              label="Validation"
              value={titleCase(validation?.status ?? "none")}
              tone={validation?.status === "approved" ? "var(--green)" : validation?.status === "inconclusive" ? "var(--amber)" : "var(--red)"}
            />
            <InlineStat
              label="Risk gate"
              value={risk?.approved ? "APPROVED" : risk ? "BLOCKED" : "—"}
              tone={risk?.approved ? "var(--green)" : "var(--red)"}
            />
          </div>

          <div className="split-wide" style={{ marginTop: 14 }}>
            <Card>
              <CardHead
                title={`${report.symbol} · ${report.name}`}
                subtitle={`${report.timeframe} · ${report.data_source} · as of ${dateTime(report.as_of)}`}
                action={<Badge tone={report.is_demo ? "warning" : "info"}>{report.is_demo ? "DEMO DATA" : "DELAYED"}</Badge>}
              />
              <div className="card-pad">
                <div style={{ display: "flex", alignItems: "baseline", gap: 12, flexWrap: "wrap" }}>
                  <span className="mono" style={{ fontSize: 26, fontWeight: 650 }}>{money(report.quote?.price)}</span>
                  <span className={`mono ${pnlClass(report.quote?.change_pct)}`} style={{ fontSize: 13 }}>
                    {report.quote?.change_pct === undefined ? "—" : pct(report.quote?.change_pct)}
                  </span>
                  <span className="faint" style={{ fontSize: 10.5 }}>
                    prev close {money(report.quote?.previous_close)} · vol {number(report.quote?.volume, 0)}
                  </span>
                </div>
                <div style={{ marginTop: 10 }}>
                  <PriceChart candles={chart.data?.candles ?? []} overlays={overlays} height={330} />
                </div>
              </div>
            </Card>

            <Card>
              <CardHead
                title="Trade plan"
                subtitle={signal?.strategy ?? "No strategy candidate"}
                action={<StatusBadge status={signal?.status} />}
              />
              <div className="card-pad" style={{ display: "flex", flexDirection: "column", gap: 12 }}>
                {signal?.direction ? (
                  <>
                    <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
                      <span
                        style={{
                          display: "grid",
                          placeItems: "center",
                          width: 42,
                          height: 42,
                          borderRadius: 11,
                          background: signal.direction === "BUY" ? "var(--green-soft)" : "var(--red-soft)",
                          color: signal.direction === "BUY" ? "var(--green)" : "var(--red)",
                        }}
                      >
                        {signal.direction === "BUY" ? <TrendingUp size={20} /> : <TrendingDown size={20} />}
                      </span>
                      <div>
                        <div style={{ fontSize: 16, fontWeight: 700 }}>{signal.direction}</div>
                        <div className="faint" style={{ fontSize: 10.5 }}>{signal.strategy ?? "strategy"}</div>
                      </div>
                    </div>
                    <KV k="Entry reference" v={money(signal.entry)} />
                    <KV k="Stop loss" v={money(signal.stop_loss)} tone="var(--red)" />
                    <KV k="Take profit" v={money(signal.take_profit)} tone="var(--green)" />
                    <KV k="Risk / reward" v={risk?.risk_reward ? `${number(risk.risk_reward, 2)} : 1` : "—"} />
                    <KV k="Suggested size" v={risk?.suggested_quantity ? number(risk.suggested_quantity, 2) : "—"} />
                    <ConfidenceBar value={signal.confidence} label="Evidence score" />
                    {validation?.reasons && validation.reasons.length > 0 && (
                      <div style={{ fontSize: 11, color: "var(--muted)", display: "grid", gap: 4 }}>
                        {validation.reasons.slice(0, 4).map((reason: string) => (
                          <div key={reason} style={{ display: "flex", gap: 6 }}>
                            <ArrowRight size={11} style={{ marginTop: 3, flexShrink: 0 }} />
                            <span>{reason}</span>
                          </div>
                        ))}
                      </div>
                    )}
                    {signal.status === "approved" && signal.direction === "BUY" && (
                      <button className="btn btn-primary" onClick={() => void paperTrade()} disabled={trading}>
                        {trading ? <Spinner /> : <PlayCircle size={14} />} Simulate approved BUY
                      </button>
                    )}
                    {signal.status === "approved" && signal.direction === "SELL" && (
                      <div className="note warn">
                        <AlertTriangle size={13} /> Short selling is disabled in this paper account. The SELL candidate can only be opened when a long position exists.
                      </div>
                    )}
                    {signal.status !== "approved" && (
                      <div className="note">
                        <ShieldCheck size={13} /> Validation did not approve this candidate. It is persisted for review but cannot be executed.
                      </div>
                    )}
                    {tradeResult && (
                      <div className={`note ${tradeResult.error ? "danger" : "success"}`} style={{ flexDirection: "column", alignItems: "flex-start", gap: 4 }}>
                        {tradeResult.error ? (
                          <><AlertTriangle size={13} /> {tradeResult.error}</>
                        ) : (
                          <>
                            <span style={{ display: "flex", gap: 6, alignItems: "center" }}><CheckCircle2 size={13} /> Simulated order {tradeResult.order?.status}</span>
                            <span className="mono" style={{ fontSize: 10.5 }}>
                              {tradeResult.order?.symbol} · {tradeResult.order?.side} · qty {tradeResult.order?.quantity} @ {money(tradeResult.order?.fill_price)} · fees {money(tradeResult.order?.fees)}
                            </span>
                          </>
                        )}
                      </div>
                    )}
                  </>
                ) : (
                  <EmptyState
                    icon={Target}
                    title="No entry candidate"
                    message="Current strategy conditions are not satisfied. Wait for confirmation rather than forcing a trade."
                  />
                )}
              </div>
            </Card>
          </div>

          <Card style={{ marginTop: 14 }}>
            <div className="card-head" style={{ paddingBottom: 10 }}>
              <Tabs
                value={tab}
                onChange={setTab}
                tabs={[
                  { value: "overview", label: "Overview" },
                  { value: "indicators", label: "Indicators", count: Object.keys(report.indicators ?? {}).length },
                  { value: "patterns", label: "Patterns", count: (report.patterns?.candlestick?.length ?? 0) + (report.patterns?.chart?.length ?? 0) },
                  { value: "news", label: "News & sentiment", count: report.news?.count ?? 0 },
                  { value: "agents", label: "Agent outputs", count: Object.keys(report.agent_outputs ?? {}).length },
                ]}
              />
            </div>

            {tab === "overview" && (
              <div className="card-pad grid-2" style={{ display: "grid", gap: 16 }}>
                <div>
                  <div className="field-label" style={{ marginBottom: 6 }}>Supervisor narrative</div>
                  <p style={{ margin: 0, fontSize: 12.5, lineHeight: 1.7, color: "#c8d4e4" }}>{report.explanation}</p>
                  <div className="note" style={{ marginTop: 12 }}>{report.disclaimer}</div>
                </div>
                <div>
                  <div className="field-label" style={{ marginBottom: 6 }}>Structure & volume</div>
                  <KV k="Trend" v={report.trend?.label ?? "—"} />
                  <KV k="Trend strength" v={number(report.trend?.strength, 0)} />
                  <KV k="ADX" v={number(report.trend?.adx)} />
                  <KV k="Structure" v={report.price_action?.structure ?? "—"} />
                  <KV k="Volume confirmation" v={report.volume?.confirmation ?? "—"} />
                  <KV k="Relative volume" v={report.volume?.relative_volume ? `${number(report.volume.relative_volume, 2)}x` : "—"} />
                  <KV k="Data health" v={report.monitoring?.healthy ? "Healthy" : "Issues detected"} tone={report.monitoring?.healthy ? "var(--green)" : "var(--amber)"} />
                  <KV k="Candles analysed" v={report.monitoring?.candles ?? "—"} />
                </div>
              </div>
            )}

            {tab === "indicators" && (
              <div className="card-pad">
                <div className="grid grid-4" style={{ gap: 8 }}>
                  {Object.entries(report.indicators ?? {}).map(([key, value]) => (
                    <div key={key} style={{ padding: 10, borderRadius: 9, border: "1px solid var(--line-soft)", background: "rgba(255,255,255,.02)" }}>
                      <div className="faint" style={{ fontSize: 9.5, letterSpacing: "0.1em", textTransform: "uppercase" }}>{key.replace(/_/g, " ")}</div>
                      <div className="mono" style={{ fontSize: 14, marginTop: 3 }}>
                        {typeof value === "number" ? number(value, value > 1000 ? 0 : 2) : String(value ?? "—")}
                      </div>
                    </div>
                  ))}
                </div>
                <div className="divider" />
                <div className="field-label">Support & resistance</div>
                <div className="grid grid-2" style={{ gap: 10, marginTop: 6 }}>
                  <div>
                    <span className="text-green" style={{ fontSize: 11 }}>Support</span>
                    <div style={{ display: "flex", gap: 6, flexWrap: "wrap", marginTop: 5 }}>
                      {(report.price_action?.support ?? []).map((level: number, index: number) => (
                        <Badge key={`s${index}`} tone="positive">{money(level)}</Badge>
                      ))}
                    </div>
                  </div>
                  <div>
                    <span className="text-red" style={{ fontSize: 11 }}>Resistance</span>
                    <div style={{ display: "flex", gap: 6, flexWrap: "wrap", marginTop: 5 }}>
                      {(report.price_action?.resistance ?? []).map((level: number, index: number) => (
                        <Badge key={`r${index}`} tone="negative">{money(level)}</Badge>
                      ))}
                    </div>
                  </div>
                </div>
              </div>
            )}

            {tab === "patterns" && (
              <div className="card-pad">
                {((report.patterns?.candlestick?.length ?? 0) + (report.patterns?.chart?.length ?? 0)) === 0 ? (
                  <EmptyState title="No patterns detected" message="The detector found no high-confidence candlestick or chart formations in the current window." />
                ) : (
                  <div className="grid grid-3" style={{ gap: 10 }}>
                    {[...(report.patterns?.candlestick ?? []), ...(report.patterns?.chart ?? [])].map((pattern, index) => (
                      <div key={`${pattern.name}-${index}`} style={{ padding: 12, borderRadius: 10, border: "1px solid var(--line-soft)", background: "rgba(255,255,255,.02)" }}>
                        <div style={{ display: "flex", justifyContent: "space-between", gap: 8 }}>
                          <strong style={{ fontSize: 12 }}>{pattern.name}</strong>
                          <Badge tone={pattern.direction === "bullish" ? "positive" : pattern.direction === "bearish" ? "negative" : "neutral"}>
                            {pattern.direction}
                          </Badge>
                        </div>
                        <div className="faint" style={{ fontSize: 10.5, marginTop: 4 }}>{pattern.description}</div>
                        <div className="mono" style={{ fontSize: 10, marginTop: 6, color: "var(--muted)" }}>
                          confidence {(pattern.confidence * 100).toFixed(0)}%
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            )}

            {tab === "news" && (
              <div className="card-pad grid-2" style={{ display: "grid", gap: 16 }}>
                <div>
                  <div className="field-label" style={{ marginBottom: 6 }}>Headline summary</div>
                  <p style={{ fontSize: 12.5, color: "#c8d4e4", lineHeight: 1.7, marginTop: 0 }}>{report.news?.summary}</p>
                  <div style={{ display: "flex", gap: 8, flexWrap: "wrap", marginBottom: 10 }}>
                    <Badge tone="info">{report.news?.count ?? 0} headlines</Badge>
                    <Badge tone={report.news?.llm_summary ? "positive" : "neutral"}>{report.news?.llm_summary ? "LLM summarised" : "deterministic summary"}</Badge>
                  </div>
                  <div style={{ display: "grid", gap: 8 }}>
                    {(report.news?.items ?? []).map((item: Record<string, any>, index: number) => (
                      <a key={index} href={item.url} target="_blank" rel="noreferrer" style={{ padding: 9, borderRadius: 9, border: "1px solid var(--line-soft)" }}>
                        <div style={{ display: "flex", gap: 7, alignItems: "center", marginBottom: 2 }}>
                          <Badge tone={item.sentiment === "bullish" ? "positive" : item.sentiment === "bearish" ? "negative" : "neutral"}>{item.sentiment ?? "neutral"}</Badge>
                          <span className="faint" style={{ fontSize: 10 }}>{item.source}</span>
                        </div>
                        <div style={{ fontSize: 11.5 }}>{item.headline}</div>
                      </a>
                    ))}
                    {(report.news?.items ?? []).length === 0 && <span className="muted" style={{ fontSize: 12 }}>No headlines stored for this symbol.</span>}
                  </div>
                </div>
                <div>
                  <div className="field-label" style={{ marginBottom: 6 }}>Deterministic sentiment</div>
                  <div style={{ display: "flex", alignItems: "baseline", gap: 10 }}>
                    <span className="mono" style={{ fontSize: 28 }}>{number(report.sentiment?.score)}</span>
                    <Badge tone={report.sentiment?.label === "bullish" ? "positive" : report.sentiment?.label === "bearish" ? "negative" : "neutral"}>
                      {report.sentiment?.label ?? "neutral"}
                    </Badge>
                  </div>
                  <div style={{ marginTop: 10 }}>
                    <DistributionBar
                      positive={report.sentiment?.positive ?? 0}
                      neutral={report.sentiment?.neutral ?? 0}
                      negative={report.sentiment?.negative ?? 0}
                    />
                  </div>
                  <KV k="Sample size" v={report.sentiment?.sample_size ?? 0} />
                  <KV k="Confidence" v={number(report.sentiment?.confidence)} />
                  <KV k="Source" v={report.sentiment?.source ?? "—"} />
                  <KV k="Conflict flag" v={report.sentiment?.conflicting ? "YES" : "No"} tone={report.sentiment?.conflicting ? "var(--amber)" : undefined} />
                  <div className="note" style={{ marginTop: 12 }}>
                    Sentiment uses only stored headlines with identified sources. It never invents news or confidence.
                  </div>
                </div>
              </div>
            )}

            {tab === "agents" && (
              <div className="card-pad">
                <div className="grid grid-2" style={{ gap: 10 }}>
                  {Object.entries(report.agent_outputs ?? {}).map(([id, output]) => (
                    <details key={id} style={{ padding: 11, borderRadius: 10, border: "1px solid var(--line-soft)", background: "rgba(255,255,255,.02)" }}>
                      <summary style={{ cursor: "pointer", fontSize: 11.5, fontWeight: 600 }}>
                        Agent {id} · {AGENT_LABELS[id] ?? "specialist"}
                      </summary>
                      <pre className="mono" style={{ fontSize: 10, whiteSpace: "pre-wrap", wordBreak: "break-word", color: "var(--muted)", marginTop: 8, maxHeight: 260, overflow: "auto" }}>
                        {JSON.stringify(output, null, 2)}
                      </pre>
                    </details>
                  ))}
                </div>
              </div>
            )}
          </Card>

          <Card style={{ marginTop: 14 }}>
            <CardHead
              title="Ask NEXTRADE"
              subtitle="Routing uses the supervisor intent parser. Analysis requests reuse the full pipeline."
              action={<MessageSquare size={15} style={{ color: "var(--muted)" }} />}
            />
            <div className="card-pad">
              <form onSubmit={ask} style={{ display: "flex", gap: 8 }}>
                <input
                  className="input"
                  placeholder="e.g. Analyse NVDA, explain the risk limits, or ask about the paper portfolio"
                  value={question}
                  onChange={(event) => setQuestion(event.target.value)}
                />
                <button className="btn btn-primary" type="submit" disabled={asking || !question.trim()}>
                  {asking ? <Spinner /> : <Gauge size={14} />} Ask
                </button>
              </form>
              {answer && (
                <div style={{ marginTop: 12, padding: 12, borderRadius: 10, background: "rgba(121,212,251,.06)", border: "1px solid rgba(121,212,251,.18)" }}>
                  <div style={{ display: "flex", gap: 8, alignItems: "center", marginBottom: 6 }}>
                    <Badge tone="info">{answer.intent ?? "general"}</Badge>
                    {answer.symbol && <Badge tone="neutral">{answer.symbol}</Badge>}
                  </div>
                  <p style={{ margin: 0, fontSize: 12.5, color: "#c8d4e4", whiteSpace: "pre-wrap" }}>{answer.answer}</p>
                </div>
              )}
              {asking && (
                <div style={{ marginTop: 10, display: "flex", alignItems: "center", gap: 8 }}>
                  <Spinner label="Local model is thinking…" />
                  <span className="faint" style={{ fontSize: 10.5 }}>Queued behind any active inference.</span>
                </div>
              )}
            </div>
          </Card>

          <div style={{ display: "flex", gap: 8, flexWrap: "wrap", marginTop: 14 }}>
            <Badge tone="neutral"><Clock size={11} /> {dateTime(report.as_of)}</Badge>
            <Badge tone="neutral"><Landmark size={11} /> {report.asset_class}</Badge>
            <Badge tone={report.is_demo ? "warning" : "info"}><Newspaper size={11} /> {report.is_demo ? "DEMO data" : report.data_source}</Badge>
            <Badge tone="neutral"><ShieldCheck size={11} /> risk enforced server-side</Badge>
            <Badge tone="neutral"><RefreshCw size={11} /> serialized inference</Badge>
            {!report.monitoring?.healthy && (
              <Badge tone="warning"><AlertTriangle size={11} /> data health: {String(report.monitoring?.issues?.[0] ?? "issue")}</Badge>
            )}
          </div>
        </>
      )}
    </>
  );
}

const AGENT_LABELS: Record<string, string> = {
  A02: "Market Intelligence",
  A03: "Technical Indicators",
  A04: "Price Action",
  A05: "Candlestick Patterns",
  A06: "Chart Patterns",
  A07: "Volume Analysis",
  A08: "Trend Analysis",
  A09: "News Analysis",
  A10: "Market Sentiment",
  A11: "Strategy Research",
  A12: "Signal Validation",
  A13: "Risk Management",
  A14: "Portfolio Management",
  A16: "Exit Strategy",
  A20: "Monitoring",
};
