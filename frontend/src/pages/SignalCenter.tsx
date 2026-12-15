import { useEffect, useState } from "react";
import { Crosshair, FlaskConical, Pause, Play, RefreshCw, ShieldAlert, Zap } from "lucide-react";
import { api } from "../services/api";
import type { BacktestSummary, BinaryBacktest, BinarySignal, BinaryStatus, RateRow } from "../services/api";
import { useApi } from "../hooks/useApi";
import { useApp } from "../state/AppState";
import { Badge, Card, CardHead, EmptyState, ErrorNote, Field, InlineStat, PageHeader, Spinner } from "../components/ui";
import { dateTime } from "../lib/format";

const TIMEFRAMES = ["1m", "5m", "15m"] as const;

/** Seconds until ``iso``, never negative. */
export function secondsUntil(iso: string, now: number): number {
  return Math.max(0, Math.round((new Date(iso).getTime() - now) / 1000));
}

export function formatCountdown(seconds: number): string {
  const m = Math.floor(seconds / 60);
  const s = seconds % 60;
  return `${m}:${String(s).padStart(2, "0")}`;
}

function useNow(intervalMs = 1000): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const id = window.setInterval(() => setNow(Date.now()), intervalMs);
    return () => window.clearInterval(id);
  }, [intervalMs]);
  return now;
}

function rate(row: { win_rate_pct: number | null } | undefined): string {
  return row?.win_rate_pct == null ? "—" : `${row.win_rate_pct.toFixed(1)}%`;
}

function DirectionBadge({ direction }: { direction: string }) {
  return <Badge tone={direction === "CALL" ? "positive" : "negative"}>{direction === "CALL" ? "▲ CALL" : "▼ PUT"}</Badge>;
}

function ResultBadge({ status }: { status: BinarySignal["status"] }) {
  const tone = status === "WIN" ? "positive" : status === "LOSS" ? "negative" : status === "OPEN" ? "info" : "neutral";
  return <Badge tone={tone}>{status}</Badge>;
}

function RateTable({ title, rows, breakEven, extra }: { title: string; rows: RateRow[]; breakEven: number; extra?: (row: any) => React.ReactNode }) {
  return (
    <Card>
      <CardHead title={title} />
      {rows.length === 0 ? (
        <p className="faint" style={{ fontSize: 13 }}>No measured signals yet.</p>
      ) : (
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th>Name</th>
                <th className="num">Decided</th>
                <th className="num">Win rate</th>
                <th className="num">Lower 95%</th>
                <th className="num">Net (stakes)</th>
                {extra ? <th>Status</th> : null}
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr key={row.name}>
                  <td style={{ fontWeight: 600 }}>{row.name}</td>
                  <td className="num mono">{row.decided}</td>
                  <td className={`num mono ${row.win_rate_pct != null && row.win_rate_pct >= breakEven ? "text-green" : row.win_rate_pct != null ? "text-red" : ""}`}>{rate(row)}</td>
                  <td className="num mono faint">{row.win_rate_lower_95_pct == null ? "—" : `${row.win_rate_lower_95_pct.toFixed(1)}%`}</td>
                  <td className={`num mono ${row.net_units >= 0 ? "text-green" : "text-red"}`}>{row.net_units >= 0 ? "+" : ""}{row.net_units.toFixed(2)}</td>
                  {extra ? <td>{extra(row)}</td> : null}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  );
}

function SummaryRow({ label, s, breakEven }: { label: string; s: BacktestSummary; breakEven: number }) {
  return (
    <tr>
      <td style={{ fontWeight: 600 }}>{label}</td>
      <td className="num mono">{s.signals}</td>
      <td className="num mono">{s.wins}/{s.losses}/{s.ties}</td>
      <td className={`num mono ${s.win_rate_pct != null && s.win_rate_pct >= breakEven ? "text-green" : "text-red"}`}>{rate(s)}</td>
      <td className="num mono faint">{s.win_rate_lower_95_pct == null ? "—" : `${s.win_rate_lower_95_pct.toFixed(1)}%`}</td>
      <td className={`num mono ${s.net_units >= 0 ? "text-green" : "text-red"}`}>{s.net_units >= 0 ? "+" : ""}{s.net_units.toFixed(2)}</td>
      <td className="num mono">{s.worst_losing_streak}</td>
    </tr>
  );
}

function BacktestLab({ defaultPayout }: { defaultPayout: number }) {
  const { notify } = useApp();
  const [symbol, setSymbol] = useState("EURUSD=X");
  const [timeframe, setTimeframe] = useState<string>("5m");
  const [expiry, setExpiry] = useState("1");
  const [payout, setPayout] = useState(String(defaultPayout));
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<BinaryBacktest | null>(null);

  const run = async () => {
    setBusy(true);
    try {
      setResult(await api.binaryBacktest({ symbol: symbol.trim().toUpperCase(), timeframe, expiry_candles: Number(expiry), payout_pct: Number(payout) }));
    } catch (cause) {
      notify("Backtest", cause instanceof Error ? cause.message : "Backtest failed", "negative");
    } finally {
      setBusy(false);
    }
  };

  return (
    <Card style={{ marginTop: 14 }}>
      <CardHead title="Backtest lab" subtitle="Replays the exact live rules on real past candles, with payout maths. Rules are never tuned to the data." action={<FlaskConical size={16} className="faint" />} />
      <div className="grid grid-4" style={{ gap: 12 }}>
        <Field label="Asset (Yahoo symbol)"><input className="input mono" value={symbol} onChange={(e) => setSymbol(e.target.value)} /></Field>
        <Field label="Candles">
          <select className="select" value={timeframe} onChange={(e) => setTimeframe(e.target.value)}>
            {TIMEFRAMES.map((tf) => <option key={tf} value={tf}>{tf}</option>)}
          </select>
        </Field>
        <Field label="Expiry (candles)"><input className="input mono" type="number" min="1" max="5" value={expiry} onChange={(e) => setExpiry(e.target.value)} /></Field>
        <Field label="Payout %"><input className="input mono" type="number" min="50" max="100" value={payout} onChange={(e) => setPayout(e.target.value)} /></Field>
      </div>
      <div style={{ marginTop: 12 }}>
        <button className="btn btn-primary" disabled={busy} onClick={() => void run()}>{busy ? <Spinner /> : <FlaskConical size={14} />} Run backtest</button>
      </div>
      {result ? (
        <div style={{ marginTop: 14 }}>
          <p style={{ marginBottom: 8 }}>
            <Badge tone={result.has_edge ? "positive" : "warning"}>{result.has_edge ? "EDGE FOUND" : "NO PROVEN EDGE"}</Badge>{" "}
            {result.verdict}
          </p>
          <p className="faint" style={{ fontSize: 12, marginBottom: 8 }}>
            {result.symbol} {result.timeframe} · {result.bars} candles from {dateTime(result.first_bar)} to {dateTime(result.last_bar)} · break-even {result.break_even_pct}% at {result.payout_pct}% payout · {result.profitable_folds}/5 walk-forward periods profitable
          </p>
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr><th>Period</th><th className="num">Signals</th><th className="num">W/L/T</th><th className="num">Win rate</th><th className="num">Lower 95%</th><th className="num">Net (stakes)</th><th className="num">Worst streak</th></tr>
              </thead>
              <tbody>
                <SummaryRow label="All" s={result.overall} breakEven={result.break_even_pct} />
                <SummaryRow label="In-sample (first 70%)" s={result.in_sample} breakEven={result.break_even_pct} />
                <SummaryRow label="Out-of-sample (last 30%)" s={result.out_of_sample} breakEven={result.break_even_pct} />
                {result.walk_forward.map((fold) => <SummaryRow key={fold.fold} label={`Period ${fold.fold}`} s={fold} breakEven={result.break_even_pct} />)}
                {Object.entries(result.by_strategy).map(([name, s]) => <SummaryRow key={name} label={`Strategy: ${name}`} s={s} breakEven={result.break_even_pct} />)}
              </tbody>
            </table>
          </div>
        </div>
      ) : null}
    </Card>
  );
}

export function SignalCenter() {
  const { notify } = useApp();
  const now = useNow();
  const status = useApi((signal) => api.binary(signal), [], { interval: 5000 });
  const history = useApi((signal) => api.binarySignals(100, signal), [], { interval: 15000 });
  const stats = useApi((signal) => api.binaryStats(signal), [], { interval: 30000 });
  const [busy, setBusy] = useState<string | null>(null);

  const data: BinaryStatus | null = status.data;
  const config = data?.config;
  const [symbols, setSymbols] = useState("");
  const [timeframes, setTimeframes] = useState<string[]>(["5m"]);
  const [expiry, setExpiry] = useState("1");
  const [payout, setPayout] = useState("85");
  const [aiReview, setAiReview] = useState(true);
  const [aiMax, setAiMax] = useState("10");
  const [alerts, setAlerts] = useState(true);

  useEffect(() => {
    if (!config) return;
    setSymbols(config.symbols.join(", "));
    setTimeframes(config.timeframes);
    setExpiry(String(config.expiry_candles));
    setPayout(String(config.payout_pct));
    setAiReview(config.ai_review);
    setAiMax(String(config.ai_max_per_hour));
    setAlerts(config.alerts);
  }, [JSON.stringify(config)]);

  const act = async (name: string, action: () => Promise<BinaryStatus>, done: string) => {
    setBusy(name);
    try {
      status.setData(await action());
      void history.refresh();
      notify("Signal Center", done, "positive");
    } catch (cause) {
      notify("Signal Center", cause instanceof Error ? cause.message : "Request failed", "negative");
    } finally {
      setBusy(null);
    }
  };

  const save = () =>
    act(
      "save",
      () =>
        api.updateBinary({
          symbols: symbols.split(",").map((s) => s.trim().toUpperCase()).filter(Boolean),
          timeframes: timeframes as Array<"1m" | "5m" | "15m">,
          expiry_candles: Number(expiry),
          payout_pct: Number(payout),
          ai_review: aiReview,
          ai_max_per_hour: Number(aiMax),
          alerts,
        }),
      "Settings saved",
    );

  const breakEven = data?.break_even_pct ?? 54.05;
  const live = (data?.open ?? []).filter((s) => !s.shadow);
  const shadowOpen = (data?.open ?? []).filter((s) => s.shadow);
  const resolved = (history.data?.signals ?? []).filter((s) => s.status !== "OPEN");
  const report = stats.data;

  return (
    <>
      <PageHeader
        eyebrow="Signal-only · you decide every trade"
        title="Signal Center"
        description="CALL / PUT signals with an expiry on forex and crypto. Every signal is checked against the real price at expiry, and strategies that fall below break-even are suspended automatically."
        actions={
          <>
            <button className="btn" onClick={() => { void status.refresh(); void history.refresh(); void stats.refresh(); }} disabled={status.refreshing}>
              {status.refreshing ? <Spinner /> : <RefreshCw size={14} />} Refresh
            </button>
            <button className="btn" disabled={busy !== null || data?.busy} onClick={() => void act("scan", async () => (await api.scanBinary()).status, "Scan finished")}>
              {busy === "scan" ? <Spinner /> : <Zap size={14} />} Scan now
            </button>
            {config?.enabled ? (
              <button className="btn btn-danger" disabled={busy !== null} onClick={() => void act("stop", api.stopBinary, "Signal engine stopped")}>
                {busy === "stop" ? <Spinner /> : <Pause size={14} />} Stop
              </button>
            ) : (
              <button className="btn btn-primary" disabled={busy !== null} onClick={() => void act("start", api.startBinary, "Signal engine started")}>
                {busy === "start" ? <Spinner /> : <Play size={14} />} Start
              </button>
            )}
          </>
        }
      />

      <ErrorNote error={status.error} onRetry={() => void status.refresh()} />

      {data ? (
        <Card style={{ marginTop: 14 }}>
          <div style={{ display: "flex", gap: 10, alignItems: "flex-start" }}>
            <ShieldAlert size={18} className="text-amber" style={{ flexShrink: 0, marginTop: 2 }} />
            <div style={{ fontSize: 13 }}>
              <Badge tone="warning">QUOTEX: {data.quotex.state}</Badge>{" "}
              {data.quotex.reason}
              <div className="faint" style={{ marginTop: 6 }}>{data.quotex.regulatory_note} Prices: {data.quotex.data_source}.</div>
            </div>
          </div>
        </Card>
      ) : null}

      <div className="grid grid-4" style={{ marginTop: 14 }}>
        <InlineStat label="Engine" value={data?.running ? "Running" : "Stopped"} tone={data?.running ? "var(--green)" : "var(--faint)"} />
        <InlineStat label="Break-even win rate" value={`${breakEven.toFixed(2)}%`} />
        <InlineStat label="Live win rate" value={report ? `${rate(report.live)} of ${report.live.decided}` : "—"} tone={report?.live.win_rate_pct != null ? (report.live.win_rate_pct >= breakEven ? "var(--green)" : "var(--red)") : undefined} />
        <InlineStat label="Live net (stakes)" value={report ? `${report.live.net_units >= 0 ? "+" : ""}${report.live.net_units.toFixed(2)}` : "—"} />
      </div>

      <Card style={{ marginTop: 14 }}>
        <CardHead title={`Active signals (${live.length})`} subtitle="Prices from the data feed; your broker's prices may differ slightly. Act only if you agree." />
        {live.length === 0 ? (
          <EmptyState icon={Crosshair} title="No active signal" message={config?.enabled ? "Waiting for a setup. Most candles are NO TRADE by design." : "Press Start to begin scanning."} />
        ) : (
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr><th>Signal</th><th>Asset</th><th className="num">Entry</th><th>Expires in</th><th>Strategy</th><th className="num">Confidence</th><th>Track record</th><th>AI review</th></tr>
              </thead>
              <tbody>
                {live.map((s) => (
                  <tr key={s.id}>
                    <td><DirectionBadge direction={s.direction} /></td>
                    <td style={{ fontWeight: 600 }}>{s.symbol} <span className="faint">{s.timeframe}</span></td>
                    <td className="num mono">{s.entry_price}</td>
                    <td className="mono" style={{ fontWeight: 600 }}>{formatCountdown(secondsUntil(s.expiry_at, now))}</td>
                    <td>{s.strategy}<div className="faint" style={{ fontSize: 11 }}>{s.regime}</div></td>
                    <td className="num mono">{Math.round(s.confidence * 100)}%</td>
                    <td className="faint" style={{ fontSize: 12 }}>{s.features?.track_record ?? "—"}</td>
                    <td style={{ fontSize: 12 }}>{s.ai_decision ? <><Badge tone={s.ai_decision === "TAKE" ? "positive" : "neutral"}>{s.ai_decision}</Badge> <span className="faint">{s.ai_reason}</span></> : <span className="faint">off</span>}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {shadowOpen.length ? (
          <p className="faint" style={{ fontSize: 12, marginTop: 8 }}>
            Also measuring {shadowOpen.length} shadow signal{shadowOpen.length > 1 ? "s" : ""} (vetoed by the AI or from a suspended strategy). They are not advice.
          </p>
        ) : null}
      </Card>

      <div className="grid grid-2" style={{ marginTop: 14 }}>
        <Card>
          <CardHead title="Settings" subtitle="Used from the next scan" />
          <div className="grid grid-2" style={{ gap: 12 }}>
            <Field label="Assets (Yahoo symbols, comma separated)" hint="Forex: EURUSD=X. Crypto: BTC-USD. Max 12.">
              <input className="input mono" value={symbols} onChange={(e) => setSymbols(e.target.value)} />
            </Field>
            <Field label="Candle timeframes">
              <div style={{ display: "flex", gap: 12, paddingTop: 6 }}>
                {TIMEFRAMES.map((tf) => (
                  <label key={tf} style={{ display: "flex", gap: 4, alignItems: "center", fontSize: 13 }}>
                    <input type="checkbox" checked={timeframes.includes(tf)} onChange={(e) => setTimeframes(e.target.checked ? [...timeframes, tf] : timeframes.filter((t) => t !== tf))} />
                    {tf}
                  </label>
                ))}
              </div>
            </Field>
            <Field label="Expiry (candles)" hint="1 candle of 5m = 5 minutes"><input className="input mono" type="number" min="1" max="5" value={expiry} onChange={(e) => setExpiry(e.target.value)} /></Field>
            <Field label="Your broker's payout %" hint={`Break-even win rate: ${(100 / (1 + Number(payout || 85) / 100)).toFixed(2)}%`}><input className="input mono" type="number" min="50" max="100" value={payout} onChange={(e) => setPayout(e.target.value)} /></Field>
            <Field label="AI review (Judge AI model)" hint="Can only veto. Vetoed signals are still measured.">
              <select className="select" value={aiReview ? "on" : "off"} onChange={(e) => setAiReview(e.target.value === "on")}>
                <option value="on">On</option>
                <option value="off">Off: rules only</option>
              </select>
            </Field>
            <Field label="AI reviews per hour (max)" hint="Protects your Claude plan limit"><input className="input mono" type="number" min="0" max="60" value={aiMax} onChange={(e) => setAiMax(e.target.value)} /></Field>
            <Field label="Alerts for active signals" hint="Uses the Alerts settings (Mac, Telegram)">
              <select className="select" value={alerts ? "on" : "off"} onChange={(e) => setAlerts(e.target.value === "on")}>
                <option value="on">On</option>
                <option value="off">Off</option>
              </select>
            </Field>
          </div>
          <div style={{ marginTop: 12 }}>
            <button className="btn btn-primary" disabled={busy !== null || timeframes.length === 0} onClick={() => void save()}>{busy === "save" ? <Spinner /> : null} Save settings</button>
          </div>
        </Card>

        <Card>
          <CardHead title="Scan log" subtitle={data?.last_tick_at ? `Last scan ${dateTime(data.last_tick_at)}` : "No scan yet"} />
          <div className="table-wrap" style={{ maxHeight: 360, overflowY: "auto" }}>
            <table className="table">
              <tbody>
                {[...(data?.log ?? [])].reverse().map((entry, index) => (
                  <tr key={`${entry.time}-${index}`}>
                    <td className="faint mono" style={{ fontSize: 11, whiteSpace: "nowrap" }}>{dateTime(entry.time)}</td>
                    <td><Badge tone={entry.kind === "signal" ? "positive" : entry.kind === "result" ? "info" : entry.kind === "error" ? "negative" : "neutral"}>{entry.kind.replace("_", " ").toUpperCase()}</Badge></td>
                    <td style={{ fontSize: 12 }}>{entry.symbol} {entry.timeframe ?? ""} {entry.direction ?? ""} {entry.status ?? ""} {entry.shadow ? "(shadow)" : ""} <span className="faint">{entry.why ?? entry.message ?? ""}</span></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      </div>

      <Card style={{ marginTop: 14 }}>
        <CardHead title="Results" subtitle="Every signal checked against the real price at expiry" />
        {resolved.length === 0 ? (
          <EmptyState icon={Crosshair} title="No results yet" message="Results appear here as signals expire." />
        ) : (
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr><th>Time</th><th>Signal</th><th>Asset</th><th className="num">Entry</th><th className="num">At expiry</th><th>Result</th><th>Strategy</th><th>Type</th></tr>
              </thead>
              <tbody>
                {resolved.map((s) => (
                  <tr key={s.id} style={s.shadow ? { opacity: 0.6 } : undefined}>
                    <td className="faint mono" style={{ fontSize: 11, whiteSpace: "nowrap" }}>{dateTime(s.entry_time)}</td>
                    <td><DirectionBadge direction={s.direction} /></td>
                    <td style={{ fontWeight: 600 }}>{s.symbol} <span className="faint">{s.expiry_minutes}m</span></td>
                    <td className="num mono">{s.entry_price}</td>
                    <td className="num mono">{s.exit_price ?? "—"}</td>
                    <td><ResultBadge status={s.status} /></td>
                    <td>{s.strategy}</td>
                    <td className="faint" style={{ fontSize: 12 }}>{s.shadow ? `shadow: ${s.shadow_reason}` : "live"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>

      {report ? (
        <>
          <div style={{ marginTop: 14 }}>
            <RateTable
              title="Self-learning: strategy track records"
              rows={report.buckets}
              breakEven={report.break_even_pct}
              extra={(row) => (
                <>
                  <Badge tone={row.status === "PROVEN" ? "positive" : row.status === "SUSPENDED" ? "negative" : "neutral"}>{row.status}</Badge>
                  {row.drift ? <div className="text-amber" style={{ fontSize: 11 }}>drift: {row.drift}</div> : null}
                </>
              )}
            />
          </div>
          <div className="grid grid-2" style={{ marginTop: 14 }}>
            <RateTable title="By market regime" rows={report.by_regime} breakEven={report.break_even_pct} />
            <RateTable title="Confidence calibration (does higher confidence win more?)" rows={report.calibration} breakEven={report.break_even_pct} />
            <RateTable title="Does the AI review help?" rows={[report.ai_review.approved, report.ai_review.vetoed]} breakEven={report.break_even_pct} />
            <RateTable title="By asset (live)" rows={report.by_symbol} breakEven={report.break_even_pct} />
          </div>
        </>
      ) : null}

      <BacktestLab defaultPayout={config?.payout_pct ?? 85} />
    </>
  );
}
