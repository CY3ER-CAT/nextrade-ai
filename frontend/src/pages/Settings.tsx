import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import {
  Bell,
  CheckCircle2,
  Cpu,
  Database,
  KeyRound,
  Lock,
  RefreshCw,
  Save,
  ServerCog,
  Settings2,
  ShieldCheck,
  SlidersHorizontal,
  Wallet,
} from "lucide-react";
import { api } from "../services/api";
import { useApi } from "../hooks/useApi";
import { useApp } from "../state/AppState";
import {
  Badge,
  Card,
  CardHead,
  ErrorNote,
  Field,
  InlineStat,
  KV,
  PageHeader,
  Spinner,
  Stat,
  Tabs,
} from "../components/ui";
import { money, number } from "../lib/format";
import { TIMEFRAMES } from "../lib/timeframes";

type Tab = "model" | "defaults" | "paper" | "provider";

interface SettingsState {
  ollama_endpoint: string;
  ollama_model: string;
  default_market: string;
  default_timeframe: string;
  theme: string;
  fast_think: boolean;
  fast_num_predict: string;
  fast_temperature: string;
  fast_timeout: string;
  deep_think: boolean;
  deep_num_predict: string;
  deep_temperature: string;
  deep_timeout: string;
  notifications_signals: boolean;
  notifications_risk: boolean;
  notifications_system: boolean;
  paper_initial_balance: string;
  paper_fee_bps: string;
  paper_slippage_bps: string;
  provider_key: string;
}

const DEFAULTS: SettingsState = {
  ollama_endpoint: "http://127.0.0.1:11434",
  ollama_model: "qwen3.5:9b",
  default_market: "US",
  default_timeframe: "1d",
  theme: "dark",
  fast_think: false,
  fast_num_predict: "128",
  fast_temperature: "0.1",
  fast_timeout: "12",
  deep_think: true,
  deep_num_predict: "1024",
  deep_temperature: "1",
  deep_timeout: "90",
  notifications_signals: true,
  notifications_risk: true,
  notifications_system: true,
  paper_initial_balance: "100000",
  paper_fee_bps: "5",
  paper_slippage_bps: "2",
  provider_key: "",
};

export function SettingsPage() {
  const { notify } = useApp();
  const settings = useApi((signal) => api.settings(signal), []);
  const [form, setForm] = useState<SettingsState>(DEFAULTS);
  const [tab, setTab] = useState<Tab>("model");
  const [dirty, setDirty] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const data = settings.data;
    if (!data || dirty) return;
    setForm({
      ollama_endpoint: String(data.ollama_endpoint ?? DEFAULTS.ollama_endpoint),
      ollama_model: String(data.ollama_model ?? DEFAULTS.ollama_model),
      default_market: String(data.default_market ?? DEFAULTS.default_market),
      default_timeframe: String(data.default_timeframe ?? DEFAULTS.default_timeframe),
      theme: String(data.theme ?? DEFAULTS.theme),
      fast_think: Boolean(data.fast_mode?.think ?? false),
      fast_num_predict: String(data.fast_mode?.num_predict ?? 128),
      fast_temperature: String(data.fast_mode?.temperature ?? 0.1),
      fast_timeout: String(data.fast_mode?.timeout_s ?? 12),
      deep_think: Boolean(data.deep_mode?.think ?? true),
      deep_num_predict: String(data.deep_mode?.num_predict ?? 1024),
      deep_temperature: String(data.deep_mode?.temperature ?? 1),
      deep_timeout: String(data.deep_mode?.timeout_s ?? 90),
      notifications_signals: Boolean(data.notifications?.signals ?? true),
      notifications_risk: Boolean(data.notifications?.risk ?? true),
      notifications_system: Boolean(data.notifications?.system ?? true),
      paper_initial_balance: String(data.paper_account?.initial_balance ?? 100000),
      paper_fee_bps: String(data.paper_account?.fee_bps ?? 5),
      paper_slippage_bps: String(data.paper_account?.slippage_bps ?? 2),
      provider_key: "",
    });
  }, [settings.data, dirty]);

  const update = <K extends keyof SettingsState>(key: K, value: SettingsState[K]) => {
    setForm((current) => ({ ...current, [key]: value }));
    setDirty(true);
  };

  const save = async (event: React.FormEvent) => {
    event.preventDefault();
    setSaving(true);
    setError(null);
    try {
      await api.updateSettings({
        ollama_endpoint: form.ollama_endpoint.trim(),
        ollama_model: form.ollama_model.trim(),
        default_market: form.default_market,
        default_timeframe: form.default_timeframe,
        theme: form.theme,
        fast_mode: {
          think: form.fast_think,
          num_predict: Number(form.fast_num_predict),
          temperature: Number(form.fast_temperature),
          timeout_s: Number(form.fast_timeout),
        },
        deep_mode: {
          think: form.deep_think,
          num_predict: Number(form.deep_num_predict),
          temperature: Number(form.deep_temperature),
          timeout_s: Number(form.deep_timeout),
        },
        notifications: {
          signals: form.notifications_signals,
          risk: form.notifications_risk,
          system: form.notifications_system,
        },
        paper_account: {
          initial_balance: Number(form.paper_initial_balance),
          fee_bps: Number(form.paper_fee_bps),
          slippage_bps: Number(form.paper_slippage_bps),
        },
        ...(form.provider_key.trim()
          ? { provider_api_keys: { yahoo: form.provider_key.trim() } }
          : {}),
      });
      notify("Settings saved", "Runtime configuration updated and applied to new requests.", "positive");
      setDirty(false);
      setForm((current) => ({ ...current, provider_key: "" }));
      await settings.refresh();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not save settings");
    } finally {
      setSaving(false);
    }
  };

  const data = settings.data;
  const environment = data?.environment ?? {};
  const risk = data?.risk ?? {};

  const endpointValid = useMemo(() => /^https?:\/\/.+/.test(form.ollama_endpoint), [form.ollama_endpoint]);
  const predictValid = Number(form.fast_num_predict) > 0 && Number(form.deep_num_predict) > 0;

  return (
    <>
      <PageHeader
        eyebrow="Runtime configuration"
        title="Settings"
        description="Local-first configuration. Changes are stored in SQLite and applied to subsequent requests. No paid credential is required for the default setup."
        actions={
          <button className="btn" onClick={() => void settings.refresh()} disabled={settings.refreshing}>
            {settings.refreshing ? <Spinner /> : <RefreshCw size={14} />} Reload
          </button>
        }
      />

      <ErrorNote error={settings.error} onRetry={() => void settings.refresh()} />

      {data && (
        <>
          <div className="grid grid-4" style={{ marginTop: 14 }}>
            <Stat
              label="Model"
              value={data.ollama_model ?? "—"}
              icon={Cpu}
              foot={<span className="faint mono">{data.ollama_endpoint}</span>}
            />
            <Stat
              label="Database"
              value={environment.database ?? "SQLite"}
              icon={Database}
              foot={<span className="faint">local file storage</span>}
            />
            <Stat
              label="Live broker"
              value={environment.live_broker ? "CONNECTED" : "DISABLED"}
              tone={environment.live_broker ? "warning" : "positive"}
              icon={ShieldCheck}
              foot={<span className="faint">paper simulation only</span>}
            />
            <Stat
              label="Synthetic prices"
              value={environment.fake_live_data ? "ENABLED" : "BLOCKED"}
              tone={environment.fake_live_data ? "negative" : "positive"}
              icon={Lock}
              foot={<span className="faint">DEMO data is labelled</span>}
            />
          </div>

          <Card style={{ marginTop: 14 }}>
            <div className="card-head" style={{ paddingBottom: 10 }}>
              <Tabs
                value={tab}
                onChange={setTab}
                tabs={[
                  { value: "model", label: "Local model" },
                  { value: "defaults", label: "Defaults" },
                  { value: "paper", label: "Paper account" },
                  { value: "provider", label: "Provider keys" },
                ]}
              />
            </div>

            <form onSubmit={save} className="card-pad" style={{ display: "flex", flexDirection: "column", gap: 14 }}>
              <ErrorNote error={error} />

              {tab === "model" && (
                <>
                  <div className="form-grid">
                    <Field label="Ollama endpoint" hint="Local HTTP endpoint. The backend probes /api/tags on startup.">
                      <input className="input mono" value={form.ollama_endpoint} onChange={(event) => update("ollama_endpoint", event.target.value)} />
                    </Field>
                    <Field label="Model name" hint="Must already be pulled locally. No model is downloaded automatically.">
                      <input className="input mono" value={form.ollama_model} onChange={(event) => update("ollama_model", event.target.value)} />
                    </Field>
                  </div>
                  {!endpointValid && <div className="note warn">The endpoint must start with http:// or https://.</div>}

                  <div className="split-2">
                    <div style={{ padding: 13, borderRadius: 10, border: "1px solid var(--line-soft)", background: "rgba(255,255,255,.02)" }}>
                      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 10 }}>
                        <strong style={{ fontSize: 12.5 }}>FAST profile</strong>
                        <Badge tone="info">quick scan</Badge>
                      </div>
                      <div className="form-grid">
                        <Field label="Think"><select className="select" value={form.fast_think ? "on" : "off"} onChange={(event) => update("fast_think", event.target.value === "on")}><option value="off">off</option><option value="on">on</option></select></Field>
                        <Field label="num_predict"><input className="input mono" type="number" min="16" max="4096" value={form.fast_num_predict} onChange={(event) => update("fast_num_predict", event.target.value)} /></Field>
                        <Field label="Temperature"><input className="input mono" type="number" step="0.05" min="0" max="2" value={form.fast_temperature} onChange={(event) => update("fast_temperature", event.target.value)} /></Field>
                        <Field label="Timeout (s)"><input className="input mono" type="number" step="1" min="1" max="600" value={form.fast_timeout} onChange={(event) => update("fast_timeout", event.target.value)} /></Field>
                      </div>
                    </div>
                    <div style={{ padding: 13, borderRadius: 10, border: "1px solid var(--line-soft)", background: "rgba(255,255,255,.02)" }}>
                      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 10 }}>
                        <strong style={{ fontSize: 12.5 }}>DEEP profile</strong>
                        <Badge tone="violet">background synthesis</Badge>
                      </div>
                      <div className="form-grid">
                        <Field label="Think"><select className="select" value={form.deep_think ? "on" : "off"} onChange={(event) => update("deep_think", event.target.value === "on")}><option value="on">on</option><option value="off">off</option></select></Field>
                        <Field label="num_predict"><input className="input mono" type="number" min="128" max="2048" value={form.deep_num_predict} onChange={(event) => update("deep_num_predict", event.target.value)} /></Field>
                        <Field label="Temperature"><input className="input mono" type="number" step="0.05" min="0" max="2" value={form.deep_temperature} onChange={(event) => update("deep_temperature", event.target.value)} /></Field>
                        <Field label="Timeout (s)"><input className="input mono" type="number" step="5" min="10" max="600" value={form.deep_timeout} onChange={(event) => update("deep_timeout", event.target.value)} /></Field>
                      </div>
                    </div>
                  </div>
                  {!predictValid && <div className="note warn">Both profiles need a positive token budget.</div>}
                  <div className="note">
                    <Cpu size={13} /> One shared model serves every agent through a serialized queue. `num_predict` includes reasoning tokens. Context is fixed at 4096 to fit 16 GB unified memory.
                  </div>
                  <div style={{ display: "flex", gap: 8 }}>
                    <Link className="btn" to="/model"><ServerCog size={14} /> Open AI runtime</Link>
                    <Link className="btn" to="/monitoring"><SlidersHorizontal size={14} /> System monitoring</Link>
                  </div>
                </>
              )}

              {tab === "defaults" && (
                <>
                  <div className="form-grid">
                    <Field label="Default market">
                      <select className="select" value={form.default_market} onChange={(event) => update("default_market", event.target.value)}>
                        {["US", "CRYPTO", "FOREX", "INDEX"].map((value) => <option key={value} value={value}>{value}</option>)}
                      </select>
                    </Field>
                    <Field label="Default timeframe">
                      <select className="select" value={form.default_timeframe} onChange={(event) => update("default_timeframe", event.target.value)}>
                        {TIMEFRAMES.map((value) => <option key={value} value={value}>{value}</option>)}
                      </select>
                    </Field>
                    <Field label="Theme">
                      <select className="select" value={form.theme} onChange={(event) => update("theme", event.target.value)}>
                        <option value="dark">Dark terminal</option>
                      </select>
                    </Field>
                  </div>
                  <div className="divider" />
                  <div className="field-label" style={{ marginBottom: 4 }}>Notifications</div>
                  <div className="split-3" style={{ display: "grid", gridTemplateColumns: "repeat(3, minmax(0, 1fr))", gap: 8 }}>
                    {[
                      { key: "notifications_signals" as const, label: "Signal events", icon: Bell, hint: "Approvals, rejections and executions." },
                      { key: "notifications_risk" as const, label: "Risk events", icon: ShieldCheck, hint: "Limit breaches and blocked orders." },
                      { key: "notifications_system" as const, label: "System events", icon: Settings2, hint: "Provider, model and scheduler health." },
                    ].map(({ key, label, icon: Icon, hint }) => (
                      <label key={key} style={{ display: "flex", gap: 9, alignItems: "flex-start", padding: 11, borderRadius: 9, border: "1px solid var(--line-soft)", cursor: "pointer" }}>
                        <input type="checkbox" checked={form[key]} onChange={(event) => update(key, event.target.checked)} style={{ marginTop: 2 }} />
                        <span>
                          <span style={{ display: "flex", gap: 6, alignItems: "center", fontSize: 11.5, fontWeight: 550 }}><Icon size={13} /> {label}</span>
                          <span className="faint" style={{ fontSize: 10.5 }}>{hint}</span>
                        </span>
                      </label>
                    ))}
                  </div>
                  <div className="note">
                    <Bell size={13} /> The dashboard keeps a local notification feed and a WebSocket channel. Notifications never claim an order or signal exists unless the backend recorded it.
                  </div>
                </>
              )}

              {tab === "paper" && (
                <>
                  <div className="form-grid">
                    <Field label="Initial balance" hint="Applied to new paper portfolios. Existing accounts keep their ledger.">
                      <input className="input mono" type="number" min="1000" step="1000" value={form.paper_initial_balance} onChange={(event) => update("paper_initial_balance", event.target.value)} />
                    </Field>
                    <Field label="Fees (bps)" hint="Charged on entry and exit notional.">
                      <input className="input mono" type="number" min="0" max="200" value={form.paper_fee_bps} onChange={(event) => update("paper_fee_bps", event.target.value)} />
                    </Field>
                    <Field label="Slippage (bps)" hint="Applied against the fill in the adverse direction.">
                      <input className="input mono" type="number" min="0" max="200" value={form.paper_slippage_bps} onChange={(event) => update("paper_slippage_bps", event.target.value)} />
                    </Field>
                  </div>
                  <div className="split-2">
                    <div>
                      <div className="field-label">Current risk limits</div>
                      <KV k="Risk per trade" v={`${number(risk.max_risk_per_trade_pct)}%`} />
                      <KV k="Daily loss" v={`${number(risk.max_daily_loss_pct)}%`} />
                      <KV k="Max drawdown" v={`${number(risk.max_drawdown_pct)}%`} />
                      <KV k="Max open positions" v={number(risk.max_open_positions, 0)} />
                      <KV k="Max exposure" v={`${number(risk.max_exposure_pct)}%`} />
                      <Link className="btn btn-sm" style={{ marginTop: 10 }} to="/risk"><ShieldCheck size={12} /> Edit on the Risk page</Link>
                    </div>
                    <div className="note" style={{ alignSelf: "start" }}>
                      <Wallet size={13} /> The paper account is long-only and simulated. Fees and slippage are applied on every fill. Shorting and live broker routing are not available in this build.
                    </div>
                  </div>
                </>
              )}

              {tab === "provider" && (
                <>
                  <div className="note">
                    <KeyRound size={13} /> No provider key is required for the default configuration. Market data uses the public delayed feed, and news uses the configured public endpoint. Optional keys are stored locally and masked on read.
                  </div>
                  <Field label="Yahoo Finance key (optional)" hint="Only used if the provider adapter supports an authenticated endpoint. Stored as a secret row.">
                    <input className="input mono" type="password" autoComplete="off" value={form.provider_key} onChange={(event) => update("provider_key", event.target.value)} placeholder="leave blank to keep the existing secret" />
                  </Field>
                  <div className="split-2">
                    <div>
                      <div className="field-label">Environment</div>
                      <KV k="API prefix" v={environment.api_prefix ?? "/api/v1"} />
                      <KV k="Database" v={environment.database ?? "SQLite"} />
                      <KV k="Ollama URL" v={environment.ollama_url ?? form.ollama_endpoint} />
                      <KV k="Fake live data" v={environment.fake_live_data ? "enabled" : "disabled"} tone={environment.fake_live_data ? "var(--red)" : "var(--green)"} />
                      <KV k="Live broker" v={environment.live_broker ? "enabled" : "disabled"} tone={environment.live_broker ? "var(--amber)" : "var(--green)"} />
                    </div>
                    <div className="note" style={{ alignSelf: "start" }}>
                      <Lock size={13} /> Secrets are never returned. Saving a new key replaces the stored value; submitting the mask or an empty field leaves it untouched.
                    </div>
                  </div>
                </>
              )}

              <div className="divider" style={{ margin: 0 }} />
              <div style={{ display: "flex", gap: 10, alignItems: "center", flexWrap: "wrap" }}>
                <button className="btn btn-primary" type="submit" disabled={saving || !dirty || !endpointValid || !predictValid}>
                  {saving ? <Spinner /> : <Save size={14} />} Save settings
                </button>
                <button
                  className="btn"
                  type="button"
                  disabled={!dirty}
                  onClick={() => {
                    setDirty(false);
                    setError(null);
                    if (settings.data) void settings.refresh();
                  }}
                >
                  Discard changes
                </button>
                {dirty && <span className="faint" style={{ fontSize: 10.5 }}>Unsaved changes</span>}
              </div>
            </form>
          </Card>

          <div className="split-2" style={{ marginTop: 14 }}>
            <Card>
              <CardHead title="Runtime facts" subtitle="Read directly from the backend configuration" action={<CheckCircle2 size={15} style={{ color: "var(--green)" }} />} />
              <div className="card-pad">
                <KV k="Model" v={data.ollama_model} />
                <KV k="Endpoint" v={data.ollama_endpoint} />
                <KV k="FAST tokens" v={data.fast_mode?.num_predict} />
                <KV k="DEEP tokens" v={data.deep_mode?.num_predict} />
                <KV k="Shared queue" v="enabled" tone="var(--green)" />
                <KV k="Context window" v="4096" />
                <KV k="Paper fees" v={`${number(data.paper_account?.fee_bps)} bps`} />
                <KV k="Paper slippage" v={`${number(data.paper_account?.slippage_bps)} bps`} />
              </div>
            </Card>
            <Card>
              <CardHead title="What requires credentials" subtitle="Honest capability matrix" />
              <div className="card-pad" style={{ display: "grid", gap: 9, fontSize: 11.5 }}>
                <div style={{ display: "flex", justifyContent: "space-between", gap: 10 }}>
                  <span>Local AI model</span><Badge tone="positive">no key</Badge>
                </div>
                <div style={{ display: "flex", justifyContent: "space-between", gap: 10 }}>
                  <span>Delayed market data</span><Badge tone="positive">no key</Badge>
                </div>
                <div style={{ display: "flex", justifyContent: "space-between", gap: 10 }}>
                  <span>Stored news headlines</span><Badge tone="positive">no key</Badge>
                </div>
                <div style={{ display: "flex", justifyContent: "space-between", gap: 10 }}>
                  <span>Live broker execution</span><Badge tone="negative">unavailable</Badge>
                </div>
                <div style={{ display: "flex", justifyContent: "space-between", gap: 10 }}>
                  <span>Real-time price feed</span><Badge tone="negative">unavailable</Badge>
                </div>
                <div style={{ display: "flex", justifyContent: "space-between", gap: 10 }}>
                  <span>Cloud LLM fallback</span><Badge tone="warning">optional key</Badge>
                </div>
                <div className="note" style={{ marginTop: 4 }}>
                  <ShieldCheck size={13} /> NEXTRADE never fabricates a live price or a filled order. When provider data is unavailable, DEMO candles are labelled and execution is blocked.
                </div>
              </div>
            </Card>
          </div>

          <div className="grid grid-3" style={{ marginTop: 14 }}>
            <InlineStat label="Initial paper balance" value={money(data.paper_account?.initial_balance)} />
            <InlineStat label="FAST budget" value={`${data.fast_mode?.num_predict ?? 0} tokens`} />
            <InlineStat label="DEEP budget" value={`${data.deep_mode?.num_predict ?? 0} tokens`} />
          </div>
        </>
      )}
    </>
  );
}
