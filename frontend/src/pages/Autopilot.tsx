import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Bot, Pause, Play, RefreshCw, Zap } from "lucide-react";
import { api } from "../services/api";
import type { AutopilotLogEntry, AutopilotStatus } from "../services/api";
import { useApi } from "../hooks/useApi";
import { JudgeModelCard } from "../components/JudgeModelCard";
import { AlertsCard } from "../components/AlertsCard";
import { useApp } from "../state/AppState";
import { Badge, Card, CardHead, EmptyState, ErrorNote, Field, InlineStat, PageHeader, Spinner } from "../components/ui";
import { dateTime, money, timeAgo } from "../lib/format";

const TIMEFRAMES = ["15m", "30m", "1h", "4h", "1d"] as const;

function describe(entry: AutopilotLogEntry): string {
  if (entry.kind === "entry") {
    return `Bought ${entry.quantity} ${entry.symbol} at ${money(entry.price)} · stop ${money(entry.stop_loss)} · target ${money(entry.take_profit)} (${entry.strategy})`;
  }
  if (entry.kind === "exit") {
    return `Sold ${entry.symbol} at ${money(entry.price)} · ${entry.reason}`;
  }
  const parts = [`${entry.entries ?? 0} buys`, `${entry.exits ?? 0} sells`];
  if (entry.errors) parts.push(`${entry.errors} errors`);
  if (entry.skipped) parts.push(String(entry.skipped));
  return `Cycle finished: ${parts.join(" · ")}`;
}

export function Autopilot() {
  const { notify } = useApp();
  const status = useApi((signal) => api.autopilot(signal), [], { interval: 10000 });
  const [busy, setBusy] = useState<string | null>(null);
  const [interval, setIntervalMinutes] = useState("15");
  const [timeframe, setTimeframe] = useState<string>("1d");
  const [useAi, setUseAi] = useState(true);

  const data: AutopilotStatus | null = status.data;
  const config = data?.config;

  useEffect(() => {
    if (!config) return;
    setIntervalMinutes(String(config.interval_minutes));
    setTimeframe(config.timeframe);
    setUseAi(config.use_ai_judge);
  }, [config?.interval_minutes, config?.timeframe, config?.use_ai_judge]);

  const act = async (name: string, action: () => Promise<AutopilotStatus>, done: string) => {
    setBusy(name);
    try {
      status.setData(await action());
      notify("Autopilot", done, "positive");
    } catch (cause) {
      notify("Autopilot", cause instanceof Error ? cause.message : "Request failed", "negative");
    } finally {
      setBusy(null);
    }
  };

  const save = () =>
    act(
      "save",
      () =>
        api.updateAutopilot({
          interval_minutes: Number(interval),
          timeframe,
          use_ai_judge: useAi,
        }),
      "Settings saved",
    );

  const report = data?.last_report;
  const log = [...(data?.log ?? [])].reverse();

  return (
    <>
      <PageHeader
        eyebrow="Automatic paper trading"
        title="Autopilot"
        description="Scans your watchlist, buys only what the Judge and the risk engine both approve, and sells automatically at each position's stop-loss or target. Simulated money only."
        actions={
          <>
            <button className="btn" onClick={() => void status.refresh()} disabled={status.refreshing}>
              {status.refreshing ? <Spinner /> : <RefreshCw size={14} />} Refresh
            </button>
            <button
              className="btn"
              disabled={busy !== null}
              onClick={() => void act("run", async () => (await api.runAutopilotOnce()) as AutopilotStatus, "Cycle finished")}
            >
              {busy === "run" ? <Spinner /> : <Zap size={14} />} Run one cycle now
            </button>
            {config?.enabled ? (
              <button className="btn btn-danger" disabled={busy !== null} onClick={() => void act("stop", api.stopAutopilot, "Autopilot stopped")}>
                {busy === "stop" ? <Spinner /> : <Pause size={14} />} Stop
              </button>
            ) : (
              <button className="btn btn-primary" disabled={busy !== null} onClick={() => void act("start", api.startAutopilot, "Autopilot started")}>
                {busy === "start" ? <Spinner /> : <Play size={14} />} Start
              </button>
            )}
          </>
        }
      />

      <ErrorNote error={status.error} onRetry={() => void status.refresh()} />

      <div className="grid grid-4" style={{ marginTop: 14 }}>
        <InlineStat
          label="State"
          value={data?.running ? "Running" : config?.enabled ? "Starting…" : "Stopped"}
          tone={data?.running ? "var(--green)" : "var(--faint)"}
        />
        <InlineStat label="Cycles this session" value={data?.cycles ?? 0} />
        <InlineStat label="Last cycle" value={report?.finished_at ? timeAgo(report.finished_at) : "—"} />
        <InlineStat
          label="Last cycle result"
          value={report ? `${report.entries.length} buys · ${report.exits.length} sells` : "—"}
        />
      </div>

      <div className="grid grid-2" style={{ marginTop: 14 }}>
        <Card>
          <CardHead title="Settings" subtitle="Saved immediately and used from the next cycle" action={<Badge tone="info">PAPER ONLY</Badge>} />
          <div className="grid grid-2" style={{ gap: 12 }}>
            <Field label="Check every (minutes)">
              <input className="input mono" type="number" min="1" max="1440" value={interval} onChange={(event) => setIntervalMinutes(event.target.value)} />
            </Field>
            <Field label="Candle timeframe">
              <select className="select" value={timeframe} onChange={(event) => setTimeframe(event.target.value)}>
                {TIMEFRAMES.map((value) => (
                  <option key={value} value={value}>{value}</option>
                ))}
              </select>
            </Field>
            <Field label="AI Judge" hint="Model chosen in the Judge AI model card below. It can only add caution.">
              <select className="select" value={useAi ? "on" : "off"} onChange={(event) => setUseAi(event.target.value === "on")}>
                <option value="on">On: AI explains every decision</option>
                <option value="off">Off: rules only (faster)</option>
              </select>
            </Field>
          </div>
          <div style={{ marginTop: 12 }}>
            <button className="btn btn-primary" disabled={busy !== null} onClick={() => void save()}>
              {busy === "save" ? <Spinner /> : null} Save settings
            </button>
          </div>
        </Card>

        <Card>
          <CardHead title="Last cycle" subtitle={report?.started_at ? dateTime(report.started_at) : "No cycle yet"} />
          {!report ? (
            <EmptyState icon={Bot} title="No cycle yet" message="Start the autopilot or run one cycle now." />
          ) : (
            <div className="table-wrap">
              <table className="table">
                <thead>
                  <tr>
                    <th>Symbol</th>
                    <th>Action</th>
                    <th>Why</th>
                  </tr>
                </thead>
                <tbody>
                  {report.entries.map((row) => (
                    <tr key={`e${row.order_id}`}>
                      <td style={{ fontWeight: 600 }}>{row.symbol}</td>
                      <td><Badge tone="positive">BUY</Badge></td>
                      <td>{row.judge_reason}</td>
                    </tr>
                  ))}
                  {report.exits.map((row) => (
                    <tr key={`x${row.order_id}`}>
                      <td style={{ fontWeight: 600 }}>{row.symbol}</td>
                      <td><Badge tone="warning">SELL</Badge></td>
                      <td>{row.reason}</td>
                    </tr>
                  ))}
                  {report.decisions.map((row, index) => (
                    <tr key={`d${index}`}>
                      <td style={{ fontWeight: 600 }}>{row.symbol}</td>
                      <td><Badge tone="neutral">{row.action}</Badge></td>
                      <td className="faint">{row.why}{row.reason ? ` · ${row.reason}` : ""}</td>
                    </tr>
                  ))}
                  {report.errors.map((message, index) => (
                    <tr key={`r${index}`}>
                      <td colSpan={3} className="text-red">{message}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Card>
      </div>

      <div className="grid grid-2" style={{ marginTop: 14 }}>
        <JudgeModelCard />
        <AlertsCard />
      </div>

      <Card style={{ marginTop: 14 }}>
        <CardHead
          title="Activity log"
          subtitle="Every automatic buy, sell and cycle (also recorded in the audit log)"
          action={<Link className="btn btn-sm" to="/live">Live positions</Link>}
        />
        {log.length === 0 ? (
          <EmptyState icon={Bot} title="Nothing yet" message="Activity appears here as the autopilot runs." />
        ) : (
          <div className="table-wrap">
            <table className="table">
              <tbody>
                {log.map((entry, index) => (
                  <tr key={`${entry.time}-${index}`}>
                    <td className="faint mono" style={{ whiteSpace: "nowrap", fontSize: 11 }}>{dateTime(entry.time)}</td>
                    <td>
                      <Badge tone={entry.kind === "entry" ? "positive" : entry.kind === "exit" ? "warning" : "neutral"}>
                        {entry.kind.toUpperCase()}
                      </Badge>
                    </td>
                    <td>{describe(entry)}</td>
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
