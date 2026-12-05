export type PortfolioLimits = {
  revision: number;
  position_limit_pct: number | null;
  sector_limit_pct: number | null;
  top_three_limit_pct: number | null;
  updated_at: string | null;
};
export type Exposure = {
  symbol: string;
  name: string;
  sector: string;
  quantity: number;
  cost: number;
  price: number;
  price_date: string;
  value: number;
  weight_pct: number;
};
export type LimitBreach = { kind: string; name: string; observed_pct: number; limit_pct: number };
export type PortfolioReview = {
  positions: Exposure[];
  sectors: { sector: string; value: number; weight_pct: number }[];
  nav: number;
  holding_count: number;
  largest_position_pct: number | null;
  top_three_pct: number | null;
  effective_positions: number | null;
  concentration_hhi: number | null;
  limits: PortfolioLimits;
  breaches: LimitBreach[];
  portfolio_fingerprint: string;
  dataset_version: string;
  data_status: string;
  as_of: string;
  generated_at: string;
  disclaimer: string;
  limitations: string[];
};
export type StressPreview = {
  positions: (Exposure & { shock_pct: number; projected_value: number; change: number })[];
  sector_effects: {
    sector: string;
    weight_pct: number;
    shock_pct: number;
    is_override: boolean;
    current_value: number;
    market_only_value: number;
    projected_value: number;
    change: number;
    override_effect: number;
  }[];
  market_only_value: number;
  override_effect: number;
  current_value: number;
  projected_value: number;
  change: number;
  change_pct: number;
  assumptions: {
    market_shock_pct: number;
    sector_shocks: Record<string, number>;
    sector_override: string;
    quantities: string;
  };
  portfolio_fingerprint: string;
  dataset_version: string;
  as_of: string;
  data_status: string;
  disclaimer: string;
  limitations: string[];
};
export type SavedScenario = {
  request_id: string;
  name: string;
  market_shock_pct: number;
  sector_shocks: Record<string, number>;
  created_at: string;
};
export type ReviewCentre = {
  today: string;
  timezone: string;
  due_notes: {
    id: string;
    symbol: string;
    title: string;
    review_on: string;
    overdue_days: number;
  }[];
  triggered_alerts: {
    id: string;
    symbol: string;
    kind: string;
    headline: string | null;
    triggered_at: string | null;
    evaluated_at: string | null;
    data_status: string | null;
    source_url: string | null;
  }[];
  portfolio_breaches: LimitBreach[];
  portfolio_available: boolean;
  portfolio_error: { status: number; message: string } | null;
  source_version: string | null;
  generated_at: string;
  notice: string;
  disclaimer: string;
};
