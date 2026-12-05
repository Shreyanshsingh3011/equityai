export interface User {
  id: string;
  email: string;
  name: string;
  role: string;
  plan: string;
  demo: boolean;
}
export interface Stock {
  symbol: string;
  name: string;
  sector: string;
  exchange: string;
  isin: string;
  price: number;
  price_as_of?: string | null;
  change: number;
  market_cap: number;
  score: number | null;
  coverage: number;
  pe: number | null;
  roe: number | null;
  revenue_growth: number | null;
  sparkline: number[];
  as_of: string;
  financial_period: string;
  warnings: string[];
  data_status: string;
  id?: string;
}
export interface Metric {
  id: string;
  name: string;
  category: string;
  value: number | null;
  unit: string;
  reason: string | null;
  validity_status: string;
  period_end: string;
}
export interface MetricSpec {
  id: string;
  name: string;
  category: string;
  formula: string;
  inputs: string[];
  unit: string;
  direction: string;
  implementation_status: string;
  horizon: string;
  economic_rationale: string;
  lag_policy: string;
  version: string;
}
export interface Bar {
  date: string;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
  published_at: string;
}
export interface Component {
  score: number | null;
  coverage: number;
  weight: number;
  effective_weight: number;
  contribution: number;
  metric_ids: string[];
}
export interface Score {
  score: number | null;
  reason: string | null;
  model: string;
  model_version: string;
  coverage: number;
  metric_coverage: number;
  components: Record<string, Component>;
  contributions: Record<string, number>;
  weights: Record<string, number>;
  warnings: string[];
  peer_universe: string[];
  as_of: string;
}
export interface Position {
  symbol: string;
  name: string;
  sector: string;
  quantity: number;
  average_cost: number;
  price: number;
  value: number;
  cost: number;
  unrealized_pnl: number;
  weight: number;
}
export interface Transaction {
  symbol: string;
  side: string;
  date: string;
  quantity: number;
  price: number;
  fees: number;
}
export interface Portfolio {
  positions: Position[];
  transactions: Transaction[];
  nav: number;
  cost_basis: number;
  unrealized_pnl: number;
  realized_pnl: number;
  dividends: number;
  fees: number;
  xirr: number | null;
  twr: number | null;
  sector_exposure: Record<string, number>;
  concentration_hhi: number;
  warnings: string[];
  as_of: string;
}
export interface Rule {
  mode?: 'and' | 'or';
  rules?: Rule[];
  metric?: string;
  op?: string;
  value?: number;
  upper?: number;
}
export interface Screen {
  name: string;
  sector: string;
  rule: Rule;
  id?: string;
}
export interface Alert {
  kind?: 'price' | 'score' | 'event';
  score_threshold?: number;
  event_type?: string;
  event_headline?: string;
  observed_value?: number | null;
  evaluation_status?: string;
  id: string;
  symbol: string;
  op: string;
  price: number;
  triggered: boolean;
  observed_price: number;
  delivery: string;
}
export interface Source {
  observation_id: string;
  source_name: string;
  period_end: string;
  published_at: string;
  licence_tag: string;
  data_status: string;
  raw_source_ref: string;
  unit: string;
  url?: string;
}
export interface ResearchSection {
  symbol: string;
  title: string;
  summary: string;
  business: string;
  fundamentals: string;
  valuation: string;
  technical: string;
  catalysts: string;
  risks: string[];
  missing_data: string[];
  contradictions: string;
  observations: {
    metric_id: string;
    name: string;
    value: number | null;
    unit: string;
    reason: string | null;
  }[];
  score: Score;
  source_ids: string[];
}
export interface Report {
  ai_error?: string;
  grounded_answer?: {
    status: string;
    claims: { text: string; evidence_ids: string[] }[];
    evidence: {
      id: string;
      symbol: string;
      metric: string;
      value: number | null;
      unit: string;
      reason: string | null;
    }[];
    model: string;
    note: string;
  };
  report_id: string;
  question: string;
  as_of: string;
  model_id: string;
  mode: string;
  sections: ResearchSection[];
  sources: Source[];
  risk_flags: string[];
  limitations: string;
}
export interface CurvePoint {
  date: string;
  equity: number;
  benchmark: number;
  cash: number;
  exposure: number;
}
export interface Trade {
  symbol: string;
  signal_date: string;
  fill_date: string;
  side: string;
  quantity: number;
  price: number;
  cost: number;
}
export interface Backtest {
  run_id: string;
  metrics: Record<string, number | null>;
  equity_curve: CurvePoint[];
  trades: Trade[];
  assumptions: Record<string, string | number | boolean>;
  warnings: string[];
  diagnostics: Record<string, boolean | number>;
  temporal_splits: Record<string, string[] | string>;
}
export interface Quality {
  dataset: string;
  as_of: string;
  data_status: string;
  symbols: number;
  registry_count: number;
  implemented_formulas: number;
  source_blocked: number;
  coverage_by_symbol: Record<string, number>;
  adapters: { name: string; status: string; mode?: string }[];
  gates: Record<string, boolean>;
  quality: Record<string, string | number>;
  staleness_days: number;
}
export interface Entitlements {
  plan: string;
  limits: Record<string, number>;
  usage: { feature: string; date: string; count: number }[];
  payments: string;
  live_execution: boolean;
  email_verification: boolean;
  plans: Record<string, Record<string, number>>;
}
