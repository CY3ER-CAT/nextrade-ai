import { useState } from "react";
import { Activity, AlertTriangle, Database, HardDrive, RefreshCw, ServerCog, Wifi } from "lucide-react";
import { api } from "../services/api";
import { useApi } from "../hooks/useApi";
import {
  Badge,
  Card,
  CardHead,
  EmptyState,
  ErrorNote,
  InlineStat,
  KV,
  PageHeader,
  Progress,
  Spinner,
  Stat,
  StatusBadge,
} from "../components/ui";
import { dateTime, duration, number, timeAgo, titleCase } from "../lib/format";

export function Monitoring() {
  const monitoring = useApi((signal) => api.monitoring(signal), [], { interval: 10000 });
  const alerts = useApi((signal) => api.alerts(signal), [], { interval: 20000 });
  const logs = useApi((signal) => api.monitoringLogs(300, signal), [], { interval: 15000 });
  const [logFilter, setLogFilter] = useState("");

  const data = monitoring.data;
  const logLines = (logs.data?.lines ?? []).filter((line) => !logFilter || line.toLowerCase().includes(logFilter.toLowerCase()));

  return (
    <>
      <PageHeader
        eyebrow="System health"
        title="Monitoring"
        description="Backend, database, model, provider and resource telemetry from this machine. No external observability service is required."
        actions={
          <>
            <button className="btn" onClick={() => { void monitoring.refresh(); void alerts.refresh(); void logs.refresh(); }} disabled={monitoring.refreshing}>
              {monitoring.refreshing ? <Spinner /> : <RefreshCw size={14} />} Refresh all
            </button>
          </>
        }
      />

      <ErrorNote error={monitoring.error} onRetry={() => void monitoring.refresh()} />

      {data && (
        <>
          <div className="grid grid-5" style={{ marginTop: 14 }}>
            <Stat label="Backend" value={titleCase(data.backend?.status)} tone={data.backend?.status === "healthy" ? "positive" : "negative"} icon={ServerCog} foot={<span className="faint">uptime {duration((data.uptime_seconds ?? 0) * 1000)}</span>} />
            <Stat label="Database" value={titleCase(data.database?.status)} tone={data.database?.status === "healthy" ? "positive" : "negative"} icon={Database} foot={<span className="faint">{data.database?.engine} · {data.database?.latency_ms}ms</span>} />
            <Stat label="Ollama" value={data.ollama?.connected ? "ONLINE" : "OFFLINE"} tone={data.ollama?.connected ? "positive" : "negative"} icon={Activity} foot={<span className="faint">{data.ollama?.model}</span>} />
            <Stat label="Provider" value={titleCase(data.market_provider?.status)} tone={data.market_provider?.status === "connected" ? "positive" : "warning"} icon={Wifi} foot={<span className="faint">{data.market_provider?.provider}</span>} />
            <Stat label="WebSocket" value={data.websocket?.connections ?? 0} icon={ServerCog} foot={<span className="faint">{Object.keys(data.websocket?.channels ?? {}).length} channels</span>} />
          </div>

          <div className="split-2" style={{ marginTop: 14 }}>
            <Card>
              <CardHead title="Host resources" subtitle="CPU, memory and disk pressure" action={<Badge tone="info">M5 · 16 GB</Badge>} />
              <div className="card-pad" style={{ display: "flex", flexDirection: "column", gap: 14 }}>
                <div>
                  <Progress value={data.cpu?.load_pct ?? 0} label={`CPU load · ${data.cpu?.cores ?? "—"} cores`} tone={(data.cpu?.load_pct ?? 0) > 85 ? "danger" : (data.cpu?.load_pct ?? 0) > 65 ? "warn" : undefined} />
                  <div className="faint" style={{ fontSize: 10, marginTop: 3 }}>
                    1m {number(data.cpu?.load_1m)} · 5m {number(data.cpu?.load_5m)} · 15m {number(data.cpu?.load_15m)}
                  </div>
                </div>
                <div>
                  <Progress value={data.memory?.used_pct ?? 0} label="Memory used" tone={(data.memory?.used_pct ?? 0) > 90 ? "danger" : (data.memory?.used_pct ?? 0) > 75 ? "warn" : undefined} />
                  <div className="faint" style={{ fontSize: 10, marginTop: 3 }}>
                    {(data.memory?.used_bytes / 1e9).toFixed(1)} GB used · {(data.memory?.free_bytes / 1e9).toFixed(1)} GB free
                  </div>
                </div>
                <div>
                  <Progress value={data.disk?.used_pct ?? 0} label="Disk used" tone={(data.disk?.used_pct ?? 0) > 90 ? "danger" : undefined} />
                  <div className="faint" style={{ fontSize: 10, marginTop: 3 }}>
                    {(data.disk?.free_bytes / 1e9).toFixed(0)} GB free of {(data.disk?.total_bytes / 1e9).toFixed(0)} GB
                  </div>
                </div>
                <div className="divider" style={{ margin: 0 }} />
                <div className="grid grid-3" style={{ gap: 8 }}>
                  <InlineStat label="CPU" value={`${number(data.cpu?.load_pct, 1)}%`} />
                  <InlineStat label="Memory" value={`${number(data.memory?.used_pct, 1)}%`} />
                  <InlineStat label="Disk" value={`${number(data.disk?.used_pct, 1)}%`} />
                </div>
              </div>
            </Card>

            <Card>
              <CardHead title="Service detail" subtitle="Configuration and live latency" />
              <div className="card-pad">
                <KV k="Backend version" v={data.backend?.version ?? "—"} />
                <KV k="Uptime" v={duration((data.uptime_seconds ?? 0) * 1000)} />
                <KV k="Database engine" v={data.database?.engine ?? "—"} />
                <KV k="DB latency" v={`${data.database?.latency_ms ?? "—"} ms`} />
                <KV k="Ollama model" v={data.ollama?.model ?? "—"} />
                <KV k="Ollama version" v={data.ollama?.version ?? "—"} />
                <KV k="Ollama latency" v={`${data.ollama?.latency_ms ?? "—"} ms`} />
                <KV k="Provider" v={data.market_provider?.provider ?? "—"} />
                <KV k="Signals stored" v={data.signals_total ?? 0} />
                <KV k="Inference errors / truncated" v={data.model?.errors_or_truncated ?? 0} tone={(data.model?.errors_or_truncated ?? 0) > 0 ? "var(--amber)" : undefined} />
                <div className="divider" />
                <div className="field-label" style={{ marginBottom: 6 }}>WebSocket channels</div>
                <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                  {Object.entries(data.websocket?.channels ?? {}).map(([channel, count]) => (
                    <Badge key={channel} tone="info">{channel} · {count}</Badge>
                  ))}
                  {Object.keys(data.websocket?.channels ?? {}).length === 0 && <span className="faint" style={{ fontSize: 10.5 }}>No active subscribers.</span>}
                </div>
              </div>
            </Card>
          </div>

          <div className="split-2" style={{ marginTop: 14 }}>
            <Card>
              <CardHead
                title="System alerts"
                subtitle="Persisted by the monitoring service"
                action={<Badge tone={(alerts.data?.alerts?.length ?? 0) > 0 ? "warning" : "positive"}>{alerts.data?.alerts?.length ?? 0} alerts</Badge>}
              />
              <ErrorNote error={alerts.error} onRetry={() => void alerts.refresh()} />
              {(alerts.data?.alerts ?? []).length === 0 ? (
                <EmptyState icon={AlertTriangle} title="No alerts" message="No system alerts have been recorded." />
              ) : (
                <div className="card-pad" style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                  {(alerts.data?.alerts ?? []).map((alert: Record<string, any>) => (
                    <div key={alert.id} style={{ padding: 10, borderRadius: 9, border: "1px solid var(--line-soft)" }}>
                      <div style={{ display: "flex", justifyContent: "space-between", gap: 8 }}>
                        <StatusBadge status={alert.severity} />
                        <span className="faint" style={{ fontSize: 10 }}>{timeAgo(alert.created_at)}</span>
                      </div>
                      <div style={{ fontSize: 11.5, marginTop: 4 }}>{alert.message}</div>
                      <div className="faint" style={{ fontSize: 10 }}>{alert.source}</div>
                    </div>
                  ))}
                </div>
              )}
            </Card>

            <Card>
              <CardHead title="Inference activity" subtitle="FAST and DEEP request mix" />
              <div className="card-pad">
                <KV k="FAST requests" v={data.model?.modes?.FAST?.requests ?? 0} />
                <KV k="FAST avg duration" v={duration(data.model?.modes?.FAST?.avg_duration_ms)} />
                <KV k="FAST output tokens" v={data.model?.modes?.FAST?.output_tokens ?? 0} />
                <KV k="DEEP requests" v={data.model?.modes?.DEEP?.requests ?? 0} />
                <KV k="DEEP avg duration" v={duration(data.model?.modes?.DEEP?.avg_duration_ms)} />
                <KV k="DEEP output tokens" v={data.model?.modes?.DEEP?.output_tokens ?? 0} />
                <div className="divider" />
                <div className="faint" style={{ fontSize: 10.5 }}>
                  Timestamp {dateTime(data.timestamp)}
                </div>
                <div className="note" style={{ marginTop: 10 }}>
                  <HardDrive size={13} /> All telemetry is stored locally in SQLite and the application log file.
                </div>
              </div>
            </Card>
          </div>

          <Card style={{ marginTop: 14 }}>
            <CardHead
              title="Application log"
              subtitle="Tail of logs/nextrade.log"
              action={
                <div style={{ display: "flex", gap: 6 }}>
                  <input className="input" style={{ width: 180, padding: "5px 9px", fontSize: 11 }} placeholder="Filter lines…" value={logFilter} onChange={(event) => setLogFilter(event.target.value)} />
                  <button className="btn btn-sm" onClick={() => void logs.refresh()} disabled={logs.refreshing}>{logs.refreshing ? <Spinner /> : <RefreshCw size={12} />}</button>
                </div>
              }
            />
            <ErrorNote error={logs.error} onRetry={() => void logs.refresh()} />
            <pre
              className="mono"
              style={{
                margin: 0,
                padding: 14,
                maxHeight: 380,
                overflow: "auto",
                fontSize: 10,
                lineHeight: 1.6,
                color: "#9fb0c6",
                background: "rgba(3,6,11,.5)",
              }}
            >
              {logLines.length > 0 ? logLines.join("\n") : "No log lines available."}
            </pre>
          </Card>
        </>
      )}
    </>
  );
}
