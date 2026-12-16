const API_BASE = import.meta.env.VITE_API_BASE ?? "/api/v1";

export class ApiError extends Error {
  status: number;
  detail: unknown;

  constructor(message: string, status: number, detail: unknown) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.detail = detail;
  }
}

async function request<T>(
  path: string,
  options: RequestInit = {},
  signal?: AbortSignal,
): Promise<T> {
  const response = await fetch(`${API_BASE}${path}`, {
    ...options,
    signal,
    headers: {
      "Content-Type": "application/json",
      ...(options.headers ?? {}),
    },
  });
  const text = await response.text();
  let body: any = null;
  try {
    body = text ? JSON.parse(text) : null;
  } catch {
    // An HTML or plain-text error page, usually because the backend is not running.
    throw new ApiError(`The NEXTRADE backend is not responding (HTTP ${response.status}).`, response.status, text);
  }
  if (!response.ok) {
    // An empty error body is what the dev proxy sends when the backend is down.
    const detail = body?.detail ?? body ?? (response.statusText || `Request failed (HTTP ${response.status})`);
    const message =
      typeof detail === "string"
        ? detail
        : Array.isArray(detail) && detail.every((item) => item?.msg)
          ? detail.map((item) => `${(item.loc ?? []).slice(1).join(".") || "request"}: ${item.msg}`).join("; ")
        : detail?.message
          ? String(detail.message)
          : JSON.stringify(detail);
    throw new ApiError(message, response.status, detail);
  }
  return body as T;
}

function query(params: Record<string, string | number | boolean | undefined | null>): string {
  const search = new URLSearchParams();
  Object.entries(params).forEach(([key, value]) => {
    if (value !== undefined && value !== null && value !== "") search.set(key, String(value));
  });
  const suffix = search.toString();
  return suffix ? `?${suffix}` : "";
}

export type ClaudeModel = "opus" | "sonnet" | "haiku";

export interface JudgeModel {
  provider: "ollama" | "claude";
  claude_model: ClaudeModel;
  claude: { available: boolean; path?: string; version?: string; reason?: string };
}

export interface JudgeModelTest {
  ok: boolean;
  provider: string;
  claude_model: string;
  duration_ms?: number;
  decision?: string;
  reason?: string;
  error?: string;
}

export interface AlertSettings {
  mac: boolean;
  telegram: boolean;
  telegram_chat_id: string;
  telegram_token_set: boolean;
  mac_supported: boolean;
}

export interface BinaryConfig {
  enabled: boolean;
  symbols: string[];
  timeframes: Array<"1m" | "5m" | "15m">;
  expiry_candles: number;
  payout_pct: number;
  ai_review: boolean;
  ai_max_per_hour: number;
  alerts: boolean;
}

export interface BinarySignal {
  id: number;
  symbol: string;
  timeframe: string;
  expiry_minutes: number;
  direction: "CALL" | "PUT";
  strategy: string;
  confidence: number;
  regime: string;
  entry_price: number;
  entry_time: string;
  expiry_at: string;
  status: "OPEN" | "WIN" | "LOSS" | "TIE" | "VOID";
  exit_price: number | null;
  resolved_at: string | null;
  shadow: boolean;
  shadow_reason: string;
  ai_decision: string;
  ai_reason: string;
  payout_pct: number;
  features: Record<string, any>;
}

export interface BinaryStatus {
  config: BinaryConfig;
  running: boolean;
  busy: boolean;
  ticks: number;
  last_tick_at: string | null;
  break_even_pct: number;
  open: BinarySignal[];
  log: Array<Record<string, any> & { time: string; kind: string }>;
  strategies: string[];
  quotex: { connected: boolean; state: string; reason: string; regulatory_note: string; data_source: string };
}

export interface RateRow {
  name: string;
  signals: number;
  decided: number;
  wins: number;
  win_rate_pct: number | null;
  win_rate_lower_95_pct: number | null;
  net_units: number;
}

export interface BinaryStats {
  break_even_pct: number;
  payout_pct: number;
  live: RateRow;
  all_rules: RateRow;
  buckets: Array<RateRow & { symbol: string; timeframe: string; strategy: string; status: string; recent_win_rate_pct: number | null; drift: string | null }>;
  by_symbol: RateRow[];
  by_timeframe: RateRow[];
  by_strategy: RateRow[];
  by_regime: RateRow[];
  calibration: RateRow[];
  ai_review: { approved: RateRow; vetoed: RateRow };
}

export interface BacktestSummary {
  signals: number;
  wins: number;
  losses: number;
  ties: number;
  win_rate_pct: number | null;
  win_rate_lower_95_pct: number | null;
  net_units: number;
  return_per_signal_pct: number | null;
  worst_losing_streak: number;
}

export interface BinaryBacktest {
  symbol: string;
  timeframe: string;
  bars: number;
  first_bar: string | null;
  last_bar: string | null;
  payout_pct: number;
  break_even_pct: number;
  overall: BacktestSummary;
  in_sample: BacktestSummary;
  out_of_sample: BacktestSummary;
  walk_forward: Array<BacktestSummary & { fold: number; from: string }>;
  profitable_folds: number;
  by_strategy: Record<string, BacktestSummary>;
  by_regime: Record<string, BacktestSummary>;
  has_edge: boolean;
  verdict: string;
}

export interface AutopilotConfig {
  enabled: boolean;
  interval_minutes: number;
  timeframe: string;
  use_ai_judge: boolean;
  max_quote_age_minutes: number;
}

export interface AutopilotLogEntry {
  time: string;
  kind: "entry" | "exit" | "cycle";
  [key: string]: any;
}

export interface AutopilotReport {
  started_at: string;
  finished_at: string | null;
  skipped: string | null;
  entries: Record<string, any>[];
  exits: Record<string, any>[];
  decisions: Record<string, any>[];
  errors: string[];
}

export interface AutopilotStatus {
  config: AutopilotConfig;
  running: boolean;
  cycles: number;
  last_report: AutopilotReport | null;
  last_error: string | null;
  log: AutopilotLogEntry[];
  paper_only: boolean;
}

export const api = {
  get: <T>(path: string, signal?: AbortSignal) => request<T>(path, {}, signal),
  post: <T>(path: string, body?: unknown) =>
    request<T>(path, { method: "POST", body: body === undefined ? undefined : JSON.stringify(body) }),
  put: <T>(path: string, body?: unknown) =>
    request<T>(path, { method: "PUT", body: body === undefined ? undefined : JSON.stringify(body) }),
  delete: <T>(path: string) => request<T>(path, { method: "DELETE" }),

  judgeModel: (signal?: AbortSignal) => request<JudgeModel>("/ai/judge-model", {}, signal),
  setJudgeModel: (body: { provider: JudgeModel["provider"]; claude_model: ClaudeModel }) =>
    request<JudgeModel>("/ai/judge-model", { method: "PUT", body: JSON.stringify(body) }),
  testJudgeModel: () => request<JudgeModelTest>("/ai/judge-model/test", { method: "POST" }),
  alertSettings: (signal?: AbortSignal) => request<AlertSettings>("/alerts", {}, signal),
  updateAlerts: (body: Partial<Omit<AlertSettings, "telegram_token_set" | "mac_supported">> & { telegram_token?: string }) =>
    request<AlertSettings>("/alerts", { method: "PUT", body: JSON.stringify(body) }),
  testAlerts: () => request<{ ok: boolean; results: Record<string, string> }>("/alerts/test", { method: "POST" }),
  findTelegramChat: () => request<AlertSettings>("/alerts/telegram/find-chat", { method: "POST" }),
  binary: (signal?: AbortSignal) => request<BinaryStatus>("/binary", {}, signal),
  updateBinary: (body: Partial<Omit<BinaryConfig, "enabled">>) =>
    request<BinaryStatus>("/binary", { method: "PUT", body: JSON.stringify(body) }),
  startBinary: () => request<BinaryStatus>("/binary/start", { method: "POST" }),
  stopBinary: () => request<BinaryStatus>("/binary/stop", { method: "POST" }),
  scanBinary: () => request<{ created: number[]; resolved: number[]; status: BinaryStatus }>("/binary/scan-once", { method: "POST" }),
  binarySignals: (limit = 100, signal?: AbortSignal) =>
    request<{ signals: BinarySignal[] }>(`/binary/signals${query({ limit })}`, {}, signal),
  binaryStats: (signal?: AbortSignal) => request<BinaryStats>("/binary/stats", {}, signal),
  binaryBacktest: (body: { symbol: string; timeframe: string; expiry_candles: number; payout_pct: number }) =>
    request<BinaryBacktest>("/binary/backtest", { method: "POST", body: JSON.stringify(body) }),
  autopilot: (signal?: AbortSignal) => request<AutopilotStatus>("/autopilot", {}, signal),
  updateAutopilot: (payload: Partial<AutopilotConfig>) =>
    request<AutopilotStatus>("/autopilot", { method: "PUT", body: JSON.stringify(payload) }),
  startAutopilot: () => request<AutopilotStatus>("/autopilot/start", { method: "POST" }),
  stopAutopilot: () => request<AutopilotStatus>("/autopilot/stop", { method: "POST" }),
  runAutopilotOnce: () =>
    request<AutopilotStatus & { report: AutopilotReport }>("/autopilot/run-once", { method: "POST" }),
  dashboard: (signal?: AbortSignal) => request<import("../types").Dashboard>("/dashboard", {}, signal),
  markets: (params: Record<string, any> = {}, signal?: AbortSignal) =>
    request<{
      rows: import("../types").Quote[];
      count: number;
      asset_classes: string[];
      supported_timeframes?: string[];
      provider?: Record<string, any>;
      updated_at?: string;
    }>(`/markets${query(params)}`, {}, signal),
  instruments: (signal?: AbortSignal) =>
    request<{ instruments: import("../types").Instrument[] }>("/instruments", {}, signal),
  instrument: (symbol: string) => request<Record<string, any>>(`/instruments/${symbol}`),
  chart: (symbol: string, timeframe: string, limit = 320, signal?: AbortSignal) =>
    request<import("../types").ChartPayload>(
      `/charts/${symbol}${query({ timeframe, limit })}`,
      {},
      signal,
    ),
  indicators: (symbol: string, timeframe: string, signal?: AbortSignal) =>
    request<import("../types").IndicatorPayload>(
      `/indicators/${symbol}${query({ timeframe })}`,
      {},
      signal,
    ),
  patterns: (symbol: string, timeframe: string, signal?: AbortSignal) =>
    request<import("../types").PatternPayload>(
      `/patterns/${symbol}${query({ timeframe })}`,
      {},
      signal,
    ),
  news: (params: Record<string, any> = {}, signal?: AbortSignal) =>
    request<{ items: import("../types").NewsItem[]; count: number }>(`/news${query(params)}`, {}, signal),
  refreshNews: (symbols?: string) =>
    request<Record<string, any>>(`/news/refresh${query({ symbols })}`, { method: "POST" }),
  sentiment: (params: Record<string, any> = {}, signal?: AbortSignal) =>
    request<import("../types").SentimentPayload>(`/sentiment${query(params)}`, {}, signal),
  refreshSentiment: (symbol?: string) =>
    request<Record<string, any>>(`/sentiment/refresh${query({ symbol })}`, { method: "POST" }),

  watchlist: (signal?: AbortSignal) =>
    request<{ rows: import("../types").Quote[]; count: number }>("/watchlists", {}, signal),
  addWatchlist: (symbol: string) => request<Record<string, any>>("/watchlists", { method: "POST", body: JSON.stringify({ symbol }) }),
  removeWatchlist: (symbol: string) => request<Record<string, any>>(`/watchlists/${symbol}`, { method: "DELETE" }),

  agents: (signal?: AbortSignal) =>
    request<{ agents: import("../types").Agent[]; running: number; idle: number; completed_tasks: number; failed_tasks: number }>(
      "/agents",
      {},
      signal,
    ),
  agent: (id: string) => request<Record<string, any>>(`/agents/${id}`),
  agentTasks: (params: Record<string, any> = {}, signal?: AbortSignal) =>
    request<{ tasks: import("../types").AgentTask[] }>(`/agents/tasks${query(params)}`, {}, signal),
  analyze: (symbol: string, timeframe = "1d", deep = true) =>
    request<import("../types").AnalysisReport>("/agents/analyze", {
      method: "POST",
      body: JSON.stringify({ symbol, timeframe, deep }),
    }),
  ask: (message: string) =>
    request<Record<string, any>>("/agents/ask", { method: "POST", body: JSON.stringify({ message }) }),

  signals: (params: Record<string, any> = {}, signal?: AbortSignal) =>
    request<{ signals: import("../types").Signal[]; count: number }>(`/signals${query(params)}`, {}, signal),
  signal: (id: number) => request<Record<string, any>>(`/signals/${id}`),
  paperTradeSignal: (id: number, quantity?: number) =>
    request<Record<string, any>>(`/signals/${id}/paper-trade`, {
      method: "POST",
      body: JSON.stringify({ quantity, confirm_simulation: true }),
    }),
  rejectSignal: (id: number) => request<Record<string, any>>(`/signals/${id}/reject`, { method: "POST" }),

  strategies: (signal?: AbortSignal) =>
    request<{ strategies: import("../types").Strategy[] }>("/strategies", {}, signal),
  strategy: (slug: string) => request<Record<string, any>>(`/strategies/${slug}`),
  evaluateStrategy: (slug: string, symbol: string, timeframe = "1d") =>
    request<Record<string, any>>(`/strategies/${slug}/evaluate${query({ symbol, timeframe })}`),
  createStrategy: (payload: Record<string, any>) =>
    request<Record<string, any>>("/strategies", { method: "POST", body: JSON.stringify(payload) }),

  portfolio: (signal?: AbortSignal) =>
    request<import("../types").PortfolioPayload>("/portfolio", {}, signal),
  portfolioHistory: (signal?: AbortSignal) =>
    request<{ history: Array<Record<string, any>> }>("/portfolio/history", {}, signal),
  positions: (signal?: AbortSignal) =>
    request<{ positions: import("../types").Position[] }>("/positions", {}, signal),
  orders: (params: Record<string, any> = {}, signal?: AbortSignal) =>
    request<{ orders: import("../types").Order[] }>(`/orders${query(params)}`, {}, signal),
  createOrder: (payload: Record<string, any>) =>
    request<Record<string, any>>("/orders", { method: "POST", body: JSON.stringify(payload) }),
  cancelOrder: (id: number) =>
    request<{ order: import("../types").Order }>(`/orders/${id}/cancel`, { method: "POST" }),
  closePosition: (id: number) =>
    request<Record<string, any>>(`/positions/${id}/close`, {
      method: "POST",
      body: JSON.stringify({ confirm_simulation: true }),
    }),
  haltPaper: (halted: boolean, reason: string) =>
    request<Record<string, any>>("/paper-trading/halt", {
      method: "POST",
      body: JSON.stringify({ halted, reason }),
    }),

  riskStatus: (signal?: AbortSignal) =>
    request<import("../types").RiskStatus>("/risk/status", {}, signal),
  updateRiskLimits: (payload: Record<string, any>) =>
    request<Record<string, any>>("/risk/limits", { method: "PUT", body: JSON.stringify(payload) }),
  performance: (signal?: AbortSignal) => request<Record<string, any>>("/analytics/performance", {}, signal),
  trades: (limit = 200, signal?: AbortSignal) =>
    request<{ trades: import("../types").Trade[] }>(`/trades${query({ limit })}`, {}, signal),

  backtestRun: (payload: Record<string, any>) =>
    request<import("../types").BacktestRun>("/backtesting/run", { method: "POST", body: JSON.stringify(payload) }),
  backtestRuns: (signal?: AbortSignal) =>
    request<{ runs: Array<Record<string, any>> }>("/backtesting/runs", {}, signal),
  backtestRunDetail: (id: number) => request<Record<string, any>>(`/backtesting/runs/${id}`),

  modelStatus: (signal?: AbortSignal) =>
    request<import("../types").ModelStatus>("/model/status", {}, signal),
  modelWarm: () => request<Record<string, any>>("/model/warm", { method: "POST" }),
  modelTest: () => request<Record<string, any>>("/model/test", { method: "POST" }),
  inferenceLogs: (limit = 100, signal?: AbortSignal) =>
    request<{ logs: Array<Record<string, any>> }>(`/ai/inference-logs${query({ limit })}`, {}, signal),
  monitoring: (signal?: AbortSignal) =>
    request<import("../types").SystemStatus>("/monitoring/status", {}, signal),
  monitoringLogs: (lines = 200, signal?: AbortSignal) =>
    request<{ lines: string[] }>(`/monitoring/logs${query({ lines })}`, {}, signal),
  alerts: (signal?: AbortSignal) => request<{ alerts: Array<Record<string, any>> }>("/monitoring/alerts", {}, signal),

  audit: (limit = 200, signal?: AbortSignal) =>
    request<{ records: Array<Record<string, any>> }>(`/audit${query({ limit })}`, {}, signal),
  settings: (signal?: AbortSignal) => request<Record<string, any>>("/settings", {}, signal),
  updateSettings: (payload: Record<string, any>) =>
    request<Record<string, any>>("/settings", { method: "PUT", body: JSON.stringify(payload) }),
  health: (signal?: AbortSignal) => request<Record<string, any>>("/health", {}, signal),
};
