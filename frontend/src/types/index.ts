export type Tone = "positive" | "negative" | "neutral" | "warning" | "info";

export interface Instrument {
  id: number;
  symbol: string;
  name: string;
  asset_class: string;
  exchange: string;
  currency: string;
  sector: string;
  provider: string;
  provider_symbol: string;
}

export interface Quote extends Instrument {
  price: number | null;
  previous_close?: number;
  change: number | null;
  change_pct: number | null;
  volume: number | null;
  market_state: string;
  source: string;
  is_demo: boolean;
  timestamp?: string;
  freshness_seconds: number | null;
  currency: string;
}

export interface Candle {
  time: number;
  date: string;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
}

export interface ChartPayload {
  symbol: string;
  name: string;
  timeframe: string;
  candles: Candle[];
  count: number;
  source: string;
  is_demo: boolean;
  meta: Record<string, any>;
  supported_timeframes: string[];
  updated_at: string;
  note: string;
}

export interface SeriesPoint {
  time: string;
  value: number;
}

export interface IndicatorPayload {
  symbol: string;
  timeframe: string;
  source: string;
  is_demo: boolean;
  ok: boolean;
  price?: number;
  summary: Record<string, number | null>;
  trend: { direction?: string; label?: string; strength?: number; adx?: number; ema20?: number; ema50?: number };
  levels: {
    fibonacci?: { high?: number; low?: number; levels?: Record<string, number> };
    support?: number[];
    resistance?: number[];
  };
  signals: Array<{ indicator: string; signal: string; detail: string }>;
  series: Record<string, SeriesPoint[]>;
  candles: number;
  last_timestamp?: string;
}

export interface PatternItem {
  name: string;
  type: string;
  direction: string;
  confidence: number;
  description: string;
  levels?: Record<string, number | null>;
}

export interface PatternPayload {
  symbol: string;
  timeframe: string;
  source: string;
  is_demo: boolean;
  candlestick: PatternItem[];
  chart: PatternItem[];
  combined: PatternItem[];
  bias: string;
  bullish_count: number;
  bearish_count: number;
  detected: boolean;
  support_resistance: { support: number[]; resistance: number[] };
  fibonacci: { high: number; low: number; levels: Record<string, number> };
}

export interface NewsItem {
  id: number;
  symbol: string | null;
  headline: string;
  url: string;
  source: string;
  published_at: string;
  summary: string;
  relevance: number;
  sentiment: string;
  sentiment_score: number;
  is_demo: boolean;
}

export interface SentimentPayload {
  symbol: string | null;
  label: string;
  score: number;
  positive: number;
  negative: number;
  neutral: number;
  sample_size: number;
  confidence: number;
  source: string;
  conflicting: boolean;
  items: Array<Record<string, any>>;
  history: Array<{ time: string; score: number; positive: number; negative: number; neutral: number }>;
  note?: string;
}

export interface Signal {
  id: number;
  symbol: string;
  name: string;
  strategy: string;
  strategy_version_id: number | null;
  direction: string;
  timeframe: string;
  entry_price: number | null;
  stop_loss: number | null;
  take_profit: number | null;
  risk_reward: number | null;
  confidence: number;
  rationale: string;
  indicators: Record<string, any>;
  patterns: Array<Record<string, any>>;
  news_context: string;
  status: string;
  data_timestamp: string | null;
  created_at: string;
  is_demo: boolean;
}

export interface Agent {
  id: string;
  name: string;
  role: string;
  description: string;
  mode: string;
  enabled: boolean;
  sort_order: number;
  status: string;
  current_task: string | null;
  last_activity: string | null;
  last_output: Record<string, any> | null;
  errors: number;
  runs: number;
  avg_duration_ms: number;
  last_task?: { id: number; task_type: string; status: string; duration_ms: number };
}

export interface AgentTask {
  id: number;
  agent_id: string;
  agent_name?: string;
  task_type: string;
  status: string;
  duration_ms: number;
  error: string;
  input?: Record<string, any>;
  created_at: string;
  completed_at: string | null;
}

export interface Position {
  id: number;
  symbol: string;
  name: string;
  side: string;
  quantity: number;
  avg_entry: number;
  current_price: number;
  market_value: number;
  unrealized_pnl: number;
  unrealized_pct: number;
  stop_loss: number | null;
  take_profit: number | null;
  status: string;
  opened_at: string | null;
}

export interface Order {
  id: number;
  symbol: string;
  name: string;
  side: string;
  order_type: string;
  quantity: number;
  limit_price: number | null;
  stop_loss: number | null;
  take_profit: number | null;
  status: string;
  fill_price: number | null;
  fees: number;
  slippage: number;
  reason: string;
  is_simulated: boolean;
  submitted_at: string;
  filled_at: string | null;
}

export interface Trade {
  id: number;
  symbol: string;
  side: string;
  quantity: number;
  entry_price: number;
  exit_price: number;
  pnl: number;
  fees: number;
  opened_at: string;
  closed_at: string;
  strategy: string;
  timeframe: string | null;
  exit_reason: string;
  is_simulated: boolean;
}

export interface StrategyVersion {
  id: number;
  version: number;
  parameters: Record<string, any>;
  entry_rules: Record<string, any>;
  exit_rules: Record<string, any>;
  risk_config: Record<string, any>;
  is_current: boolean;
}

export interface Strategy {
  id: number;
  name: string;
  slug: string;
  description: string;
  category: string;
  is_active: boolean;
  versions: StrategyVersion[];
}

export interface Dashboard {
  market_summary: {
    indices: Quote[];
    gainers: Quote[];
    losers: Quote[];
    source: string;
    updated_at: string;
    note: string;
  };
  portfolio: {
    id: number;
    cash: number;
    invested_value: number;
    equity: number;
    initial_balance: number;
    unrealized_pnl: number;
    realized_pnl: number;
    day_pnl: number;
    total_return_pct: number;
    open_positions: number;
    halted: boolean;
    positions: Position[];
    equity_curve: Array<{ time: string; equity: number }>;
  };
  ai: {
    agents_total: number;
    agents_running: number;
    agent_rows: Agent[];
    signals: { active: number; validated: number; rejected: number; total: number };
    model: Record<string, any>;
  };
  watchlist: Quote[];
  signals: Signal[];
  trades: Trade[];
  news: NewsItem[];
  agents: Agent[];
  generated_at: string;
}

export interface PortfolioPayload {
  portfolio: Record<string, any> & {
    cash: number;
    equity: number;
    invested_value: number;
    unrealized_pnl: number;
    realized_pnl: number;
    total_return_pct: number;
    exposure_pct: number;
    open_positions: number;
    halted: boolean;
    positions: Position[];
    diversification?: Record<string, any>;
  };
  positions: Position[];
  account: { id: number; name: string; halted: boolean; initial_balance: number };
}

export interface RiskStatus {
  halted: boolean;
  limits: Record<string, number>;
  current: Record<string, number>;
  stop_loss_coverage: Array<{ symbol: string; has_stop: boolean; stop_loss: number | null }>;
  enforcement: string;
}

export interface BacktestMetrics {
  initial_capital: number;
  final_equity: number;
  total_return_pct: number | null;
  annualized_return_pct: number | null;
  total_trades: number;
  winning_trades: number;
  losing_trades: number;
  win_rate_pct: number | null;
  profit_factor: number | null;
  max_drawdown_pct: number;
  drawdown_curve: number[];
  sharpe_ratio: number | null;
  sortino_ratio: number | null;
  average_win: number | null;
  average_loss: number | null;
  expectancy: number | null;
  gross_profit: number | null;
  gross_loss: number | null;
  equity_curve: number[];
}

export interface BacktestRun {
  run_id: number;
  status: string;
  symbol: string;
  strategy: string;
  timeframe: string;
  source: string;
  is_demo: boolean;
  ok: boolean;
  metrics: BacktestMetrics;
  trades: Array<Record<string, any>>;
  candles: number;
  first_timestamp: string;
  last_timestamp: string;
  disclaimer: string;
}

export interface ModelStatus {
  base_url: string;
  model: string;
  queue_depth: number;
  fast_requests: number;
  deep_requests: number;
  errors: number;
  truncated: number;
  avg_fast_ms: number;
  avg_deep_ms: number;
  last_success: string | null;
  last_error: string | null;
  fast_profile: Record<string, any>;
  deep_profile: Record<string, any>;
  serial_queue: boolean;
  health: Record<string, any>;
  metrics: {
    modes: Record<string, { requests: number; avg_duration_ms: number; output_tokens: number }>;
    errors_or_truncated: number;
    recent: Array<Record<string, any>>;
  };
}

export interface SystemStatus {
  timestamp: string;
  uptime_seconds: number;
  backend: Record<string, any>;
  database: Record<string, any>;
  ollama: Record<string, any>;
  market_provider: Record<string, any>;
  websocket: { connections: number; channels: Record<string, number> };
  cpu: Record<string, any>;
  memory: Record<string, any>;
  disk: Record<string, any>;
  model: Record<string, any>;
  signals_total: number;
  alerts: Array<Record<string, any>>;
}

export interface AnalysisReport {
  symbol: string;
  name: string;
  asset_class: string;
  timeframe: string;
  as_of: string;
  data_source: string;
  is_demo: boolean;
  quote: Quote | null;
  trend: Record<string, any>;
  indicators: Record<string, any>;
  patterns: { candlestick: PatternItem[]; chart: PatternItem[] };
  price_action: Record<string, any>;
  volume: Record<string, any>;
  news: Record<string, any>;
  sentiment: Record<string, any>;
  strategies: Record<string, any>;
  validation: Record<string, any> | null;
  risk: Record<string, any> | null;
  exit_plan: Record<string, any>;
  monitoring: Record<string, any>;
  signal: {
    id: number | null;
    direction: string;
    strategy: string | null;
    entry: number | null;
    stop_loss: number | null;
    take_profit: number | null;
    confidence: number;
    status: string;
  };
  explanation: string;
  agent_outputs: Record<string, any>;
  disclaimer: string;
}
