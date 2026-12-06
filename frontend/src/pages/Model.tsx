import { useState } from "react";
import { Activity, Cpu, Gauge, Play, RefreshCw, Server, ThermometerSun, Zap } from "lucide-react";
import { api } from "../services/api";
import { useApi } from "../hooks/useApi";
import { useApp } from "../state/AppState";
import {
  Badge,
  Card,
  CardHead,
  EmptyState,
  ErrorNote,
  InlineStat,
  KV,
  PageHeader,
  Spinner,
  Stat,
} from "../components/ui";
import { dateTime, duration, number, timeAgo, titleCase } from "../lib/format";

export function Model() {
  const { notify } = useApp();
  const model = useApi((signal) => api.modelStatus(signal), [], { interval: 12000 });
  const logs = useApi((signal) => api.inferenceLogs(80, signal), [], { interval: 15000 });
  const [warming, setWarming] = useState(false);
  const [testing, setTesting] = useState(false);
  const [testResult, setTestResult] = useState<Record<string, any> | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  const data = model.data;
  const health = data?.health;
  const connected = Boolean(health?.available);
  const modes = data?.metrics?.modes ?? {};
  const fast = modes.FAST ?? {};
  const deep = modes.DEEP ?? {};

  const warm = async () => {
    setWarming(true);
    setActionError(null);
    try {
      const result = await api.modelWarm();
      notify("Model warmed", result.warmed ? "The model is resident and ready." : "Warm-up returned without loading the model.", result.warmed ? "positive" : "warning");
      await model.refresh();
    } catch (cause) {
      setActionError(cause instanceof Error ? cause.message : "Warm-up failed");
    } finally {
      setWarming(false);
    }
  };

  const test = async () => {
    setTesting(true);
    setActionError(null);
    setTestResult(null);
    try {
      const result = await api.modelTest();
      setTestResult(result);
      notify("Model probe complete", `FAST ${result.fast?.status} · DEEP ${result.deep?.status}`, "info");
      await model.refresh();
      await logs.refresh();
    } catch (cause) {
      setActionError(cause instanceof Error ? cause.message : "Model test failed");
    } finally {
      setTesting(false);
    }
  };

  return (
    <>
      <PageHeader
        eyebrow="Local inference"
        title="AI runtime"
        description="One shared Ollama model serves 20 specialist agents through a serialized queue. FAST and DEEP are request profiles, not separate models."
        actions={
          <>
            <button className="btn" onClick={() => { void model.refresh(); void logs.refresh(); }} disabled={model.refreshing}>
              {model.refreshing ? <Spinner /> : <RefreshCw size={14} />} Refresh
            </button>
            <button className="btn" onClick={() => void warm()} disabled={warming}>
              {warming ? <Spinner /> : <ThermometerSun size={14} />} Warm model
            </button>
            <button className="btn btn-primary" onClick={() => void test()} disabled={testing}>
              {testing ? <Spinner /> : <Play size={14} />} {testing ? "Probing…" : "Run probe"}
            </button>
          </>
        }
      />

      <ErrorNote error={model.error || actionError} onRetry={() => void model.refresh()} />

      {data && (
        <>
          <div className="grid grid-5" style={{ marginTop: 14 }}>
            <Stat label="Connection" value={connected ? "ONLINE" : "OFFLINE"} tone={connected ? "positive" : "negative"} icon={Server} foot={<span className="faint mono">{health?.base_url}</span>} />
            <Stat label="Model" value={health?.model ?? data.model} icon={Cpu} foot={<span className="faint">ctx 4096 · serialized</span>} />
            <Stat label="Queue depth" value={data.queue_depth} tone={data.queue_depth > 0 ? "warning" : "positive"} icon={Activity} foot={<span className="faint">shared client</span>} />
            <Stat label="FAST latency" value={duration(data.avg_fast_ms || fast.avg_duration_ms)} icon={Zap} foot={<span className="faint">{fast.requests ?? data.fast_requests} requests</span>} />
            <Stat label="DEEP latency" value={duration(data.avg_deep_ms || deep.avg_duration_ms)} icon={Gauge} foot={<span className="faint">{deep.requests ?? data.deep_requests} requests</span>} />
          </div>

          <div className="split-2" style={{ marginTop: 14 }}>
            <Card>
              <CardHead title="Request profiles" subtitle="FAST disables thinking; DEEP allows a bounded reasoning budget" action={<Badge tone={connected ? "positive" : "negative"} dot>{connected ? "READY" : "DOWN"}</Badge>} />
              <div className="card-pad grid-2" style={{ display: "grid", gap: 14 }}>
                {[{ key: "FAST", profile: data.fast_profile, tone: "info" as const }, { key: "DEEP", profile: data.deep_profile, tone: "violet" as const }].map(({ key, profile, tone }) => (
                  <div key={key} style={{ padding: 12, borderRadius: 10, border: "1px solid var(--line-soft)", background: "rgba(255,255,255,.02)" }}>
                    <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                      <Badge tone={tone}>{key}</Badge>
                      <span className="faint mono" style={{ fontSize: 9.5 }}>{key === "FAST" ? "quick scan" : "background synthesis"}</span>
                    </div>
                    <div style={{ marginTop: 8 }}>
                      {Object.entries(profile ?? {}).map(([field, value]) => (
                        <div key={field} className="kv"><span className="k">{field}</span><span className="v">{String(value)}</span></div>
                      ))}
                    </div>
                  </div>
                ))}
              </div>
              <div className="card-pad" style={{ paddingTop: 0 }}>
                <div className="note">
                  <Zap size={13} /> `num_predict` includes thinking tokens. If DEEP reasoning fills the cap, the supervisor synthesises a final answer from the reasoning trace instead of returning empty text.
                </div>
              </div>
            </Card>

            <Card>
              <CardHead title="Runtime health" subtitle="Probed from the local Ollama API" />
              <div className="card-pad">
                <KV k="Connected" v={connected ? "yes" : "no"} tone={connected ? "var(--green)" : "var(--red)"} />
                <KV k="Model available" v={health?.available ? "yes" : "no"} />
                <KV k="Ollama version" v={health?.version ?? "—"} />
                <KV k="Probe latency" v={`${health?.latency_ms ?? "—"} ms`} />
                <KV k="Serial queue" v={data.serial_queue ? "enabled" : "disabled"} />
                <KV k="FAST requests" v={data.fast_requests} />
                <KV k="DEEP requests" v={data.deep_requests} />
                <KV k="Errors" v={data.errors} tone={data.errors > 0 ? "var(--red)" : undefined} />
                <KV k="Truncated" v={data.truncated} tone={data.truncated > 0 ? "var(--amber)" : undefined} />
                <KV k="Last success" v={data.last_success ? timeAgo(data.last_success) : "—"} />
                <KV k="Last error" v={data.last_error ?? "none"} tone={data.last_error ? "var(--red)" : undefined} />
              </div>
            </Card>
          </div>

          {testResult && (
            <Card style={{ marginTop: 14 }}>
              <CardHead title="Probe result" subtitle="Fast final-answer check and DEEP reasoning check" action={<Badge tone="info">DIAGNOSTIC</Badge>} />
              <div className="card-pad grid-2" style={{ display: "grid", gap: 12 }}>
                {[["FAST", testResult.fast], ["DEEP", testResult.deep]].map(([label, payload]) => {
                  const result = payload as Record<string, any> | undefined;
                  if (!result) return null;
                  return (
                    <div key={label as string} style={{ padding: 12, borderRadius: 10, border: "1px solid var(--line-soft)" }}>
                      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                        <strong style={{ fontSize: 12 }}>{label as string}</strong>
                        <Badge tone={result.status === "OK" ? "positive" : result.status === "TRUNCATED" ? "warning" : "negative"}>{result.status}</Badge>
                      </div>
                      <div className="mono" style={{ fontSize: 10, color: "var(--muted)", marginTop: 6 }}>
                        {result.duration_ms}ms · tokens {result.eval_count ?? result.output_tokens} · done {result.done_reason ?? "—"}
                      </div>
                      <div className="mono" style={{ fontSize: 10, color: "var(--muted)" }}>
                        thinking {result.thinking_chars ?? 0} chars · content {result.content_chars ?? 0} chars
                      </div>
                      <pre className="mono" style={{ fontSize: 10, whiteSpace: "pre-wrap", color: "#c8d4e4", marginTop: 8, maxHeight: 160, overflow: "auto" }}>
                        {result.content || "(empty content)"}
                      </pre>
                    </div>
                  );
                })}
              </div>
              <div className="card-pad" style={{ paddingTop: 0 }}>
                <div className="note">{testResult.note}</div>
              </div>
            </Card>
          )}

          <Card style={{ marginTop: 14 }}>
            <CardHead title="Recent inference telemetry" subtitle="Persisted per request" action={<Badge tone="neutral">{logs.data?.logs?.length ?? 0} rows</Badge>} />
            <ErrorNote error={logs.error} onRetry={() => void logs.refresh()} />
            {(logs.data?.logs ?? []).length === 0 ? (
              <EmptyState icon={Cpu} title="No inference yet" message="Run an analysis or a probe to populate telemetry." />
            ) : (
              <div className="table-wrap">
                <table className="table">
                  <thead>
                    <tr>
                      <th>Time</th><th>Mode</th><th>Status</th><th className="num">Duration</th><th className="num">Prompt tok</th><th className="num">Output tok</th><th className="num">Thinking chars</th><th className="num">Content chars</th><th>Done</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(logs.data?.logs ?? []).map((log: Record<string, any>, index: number) => (
                      <tr key={log.id ?? index}>
                        <td className="faint" style={{ fontSize: 10 }}>{dateTime(log.created_at)}</td>
                        <td><Badge tone={log.mode === "DEEP" ? "violet" : "info"}>{log.mode}</Badge></td>
                        <td><Badge tone={log.status === "OK" ? "positive" : log.status === "TRUNCATED" ? "warning" : "negative"}>{log.status}</Badge></td>
                        <td className="num">{duration(log.duration_ms)}</td>
                        <td className="num muted">{log.prompt_tokens ?? "—"}</td>
                        <td className="num">{log.output_tokens ?? log.eval_count ?? "—"}</td>
                        <td className="num muted">{log.thinking_chars ?? 0}</td>
                        <td className="num">{log.content_chars ?? 0}</td>
                        <td className="faint" style={{ fontSize: 10 }}>{log.done_reason ?? "—"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Card>

          <div className="grid grid-4" style={{ marginTop: 14 }}>
            <InlineStat label="FAST avg" value={duration(fast.avg_duration_ms)} />
            <InlineStat label="DEEP avg" value={duration(deep.avg_duration_ms)} />
            <InlineStat label="FAST output tokens" value={number(fast.output_tokens, 0)} />
            <InlineStat label="DEEP output tokens" value={number(deep.output_tokens, 0)} />
          </div>

          <div className="note" style={{ marginTop: 14 }}>
            <Server size={13} /> Runtime settings are read from the backend configuration and can be inspected on the Settings page. Changing the model or endpoint does not hot-swap an in-flight request.
          </div>
        </>
      )}
    </>
  );
}
