// Generated from FastAPI OpenAPI by scripts/export_evidence.py. Do not edit.
export interface AlertBody {
  "symbol": string;
  "kind"?: "price" | "score" | "event";
  "op"?: "above" | "below";
  "price"?: number | null;
  "score_threshold"?: number | null;
  "model"?: "long_term" | "swing";
  "event_type"?: "any" | "earnings" | "dividend" | "board_meeting" | "split" | "bonus" | "other";
}
export interface Archive {
  "expected_version": string;
  "reason": string;
}
export interface Ask {
  "question": string;
}
export interface Assumptions {
  "symbol": string;
  "title": string;
  "valuation_on": string;
  "currency": "INR" | "USD";
  "annual_fcfe_millions": number | string;
  "diluted_shares_millions": number | string;
  "growth_pct": number | string;
  "cost_of_equity_pct": number | string;
  "terminal_growth_pct": number | string;
  "years": 5 | 10;
  "reference_price"?: number | string | null;
  "basis_note": string;
  "acknowledged": true;
}
export interface BacktestConfig {
  "symbols"?: Array<string>;
  "start"?: string;
  "end"?: string;
  "capital"?: number;
  "lookback"?: number;
  "rebalance"?: string;
  "top_n"?: number;
  "max_exposure"?: number;
  "participation"?: number;
  "fee_bps"?: number;
  "slippage_bps"?: number;
  "spread_bps"?: number;
}
export interface BoardBody {
  "request_id"?: string;
  "title": string;
  "template": "company_grid" | "moat";
  "symbols": Array<string>;
  "questions": Array<Question>;
  "review_on"?: string | null;
}
export interface BoardReview {
  "expected_version": string;
  "conclusion": string;
  "confirmed": true;
  "next_review_on"?: string | null;
}
export interface Bootstrap {
  "email": string;
  "name": string;
  "password": string;
  "setup_key": string;
}
export interface CSVBody {
  "content": string;
}
export interface ChangesBody {
  "expected_version": string;
}
export interface ChatRequest {
  "conversation_id": string;
  "request_id"?: string;
  "symbol": string;
  "question": string;
  "horizon"?: "long_term" | "swing";
  "as_of"?: string | null;
  "dataset_version": string;
  "bullish_above"?: number;
  "bearish_below"?: number;
  "minimum_coverage"?: number;
  "criteria"?: Array<Criterion>;
}
export interface CompareBody {
  "before_id": string;
  "after_id": string;
}
export interface Comparison {
  "symbol": string;
  "metric_id": string;
  "dataset_version": string;
  "as_of": string;
  "reference_value": number;
  "reference_unit": string;
  "reference_period": string;
  "source_name": string;
  "source_url": string;
  "source_locator": string;
  "review_notes"?: string;
  "independently_sourced": boolean;
  "absolute_tolerance"?: number;
  "relative_tolerance"?: number;
}
export interface ComparisonBody {
  "symbols": Array<string>;
  "model"?: "long_term" | "swing";
  "as_of"?: string | null;
}
export interface Connection {
  "access_token": string;
  "internal_development_only": boolean;
}
export interface Credentials {
  "email": string;
  "password": string;
  "name"?: string;
  "consent"?: boolean;
  "totp_code"?: string;
}
export interface Criterion {
  "metric_id": string;
  "operator": "gte" | "lte";
  "threshold": number;
}
export interface DocumentBody {
  "symbol": string;
  "title": string;
  "kind": string;
  "source_url": string;
  "published_on": string;
  "period_end"?: string | null;
  "excerpts"?: Array<Excerpt>;
}
export interface EmailRequest {
  "email": string;
}
export interface EventBody {
  "symbol": string;
  "event_type": "earnings" | "dividend" | "board_meeting" | "split" | "bonus" | "other";
  "headline": string;
  "source_url": string;
  "published_at": string;
  "internal_use_attested": boolean;
}
export interface EvidenceQuestion {
  "symbol": string;
  "scope"?: "consolidated" | "standalone";
  "currency"?: "INR" | "USD";
  "frequency"?: "quarterly" | "annual";
  "source_family"?: "account_supplied" | "illustrative";
  "source_version": string;
  "question": string;
}
export interface Excerpt {
  "page": number;
  "text": string;
}
export interface Export {
  "symbol": string;
  "scope"?: "consolidated" | "standalone";
  "frequency"?: "quarterly" | "annual";
  "source_family"?: "account_supplied" | "illustrative";
  "expected_version": string;
}
export interface Feedback {
  "task": string;
  "completed": boolean;
  "rating": number;
  "comment"?: string;
}
export interface Figure {
  "page": number;
  "excerpt": string;
  "label": string;
  "value": number;
  "unit": string;
  "period_end": string;
  "confirmed": boolean;
}
export interface HTTPValidationError {
  "detail"?: Array<ValidationError>;
}
export interface IngestBody {
  "symbol": string;
  "content": string;
  "source_name": string;
  "licence_tag": string;
}
export interface LimitsBody {
  "revision": number;
  "position_limit_pct"?: number | null;
  "sector_limit_pct"?: number | null;
  "top_three_limit_pct"?: number | null;
}
export interface MarginScenario {
  "dataset_version": string;
  "margin_change_pp": number;
}
export interface MemoBody {
  "expected_version": string;
  "symbols"?: Array<string> | null;
}
export interface MfaCode {
  "code": string;
}
export interface MfaDisable {
  "password": string;
  "code": string;
}
export interface ModeRequest {
  "mode": string;
}
export interface NoteAction {
  "expected_hash": string;
  "reason": string;
}
export interface NoteEdit {
  "symbol": string;
  "title": string;
  "thesis"?: string;
  "risks"?: string;
  "status"?: "exploring" | "reviewing" | "archived";
  "review_on"?: string | null;
  "evidence_id"?: string | null;
  "revision": number;
}
export interface NumericTarget {
  "metric": "revenue" | "operating_profit" | "net_income" | "cfo" | "receivables" | "inventory";
  "operator": "gte" | "lte";
  "value": number | string;
  "scale": "units" | "thousands" | "lakhs" | "millions" | "crores";
  "currency": "INR" | "USD";
  "scope": "consolidated" | "standalone";
  "frequency": "quarterly" | "annual" | "ytd";
  "period_start": string;
  "period_end": string;
}
export interface Outcome {
  "document_id": string;
  "document_kind": "research_document" | "pdf_document";
  "page": number;
  "excerpt": string;
  "request_id"?: string;
  "expected_version": string;
  "decision": "met" | "partially_met" | "not_met" | "changed" | "not_assessable";
  "note": string;
  "confirmed": true;
  "actual_observation_id"?: string | null;
}
export interface PasswordCheck {
  "password": string;
}
export interface PasswordReset {
  "token": string;
  "password": string;
  "totp_code"?: string;
}
export interface Preference {
  "daily_email_enabled": boolean;
}
export interface Question {
  "key": string;
  "label": string;
  "prompt": string;
}
export interface ResearchBody {
  "use_ai"?: boolean;
  "symbols"?: Array<string>;
  "question"?: string;
  "as_of"?: string | null;
}
export interface Review {
  "expected_hash": string;
  "decision": "reviewed" | "rejected" | "withdrawn";
  "confirmed": true;
  "note": string;
}
export interface Rule {
  "mode"?: "and" | "or" | null;
  "rules"?: Array<Rule> | null;
  "metric"?: string | null;
  "op"?: "gt" | "gte" | "lt" | "lte" | "eq" | "between" | "percentile_gte" | "percentile_lte";
  "value"?: number;
  "upper"?: number | null;
}
export interface SavedModel {
  "symbol": string;
  "title": string;
  "valuation_on": string;
  "currency": "INR" | "USD";
  "annual_fcfe_millions": number | string;
  "diluted_shares_millions": number | string;
  "growth_pct": number | string;
  "cost_of_equity_pct": number | string;
  "terminal_growth_pct": number | string;
  "years": 5 | 10;
  "reference_price"?: number | string | null;
  "basis_note": string;
  "acknowledged": true;
  "request_id"?: string;
}
export interface SavedScenarioBody {
  "market_shock_pct"?: number;
  "sector_shocks"?: Record<string, number>;
  "request_id": string;
  "name": string;
}
export interface Screen {
  "rule": Rule;
  "sector"?: string;
  "name"?: string;
}
export interface Settings {
  "enabled": boolean;
  "sharing_authorized"?: boolean;
  "billable_requests_authorized"?: boolean;
}
export interface SnapshotRequest {
  "symbol": string;
  "model"?: string;
}
export interface Statement {
  "document_id": string;
  "document_kind": "research_document" | "pdf_document";
  "page": number;
  "excerpt": string;
  "request_id"?: string;
  "symbol": string;
  "label": string;
  "speaker": string;
  "category": "guidance" | "aspiration";
  "statement_on": string;
  "due_on": string;
  "target"?: NumericTarget | null;
}
export interface StressBody {
  "market_shock_pct"?: number;
  "sector_shocks"?: Record<string, number>;
  "portfolio_fingerprint": string;
}
export interface SymbolBody {
  "symbol": string;
}
export interface SyncRequest {
  "symbols": Array<string>;
}
export interface ThesisRule {
  "symbol": string;
  "criterion": Criterion;
  "label": string;
}
export interface TokenRequest {
  "token": string;
}
export interface Transaction {
  "symbol": string;
  "side": string;
  "date"?: string;
  "quantity": number;
  "price": number;
  "fees"?: number;
}
export interface ValidationError {
  "loc": Array<string | number>;
  "msg": string;
  "type": string;
  "input"?: unknown;
  "ctx"?: Record<string, unknown>;
}
export interface Withdrawal {
  "reason": string;
}
export interface alpha__financial_evidence__Candidate {
  "symbol": string;
  "metric": "revenue" | "operating_profit" | "net_income" | "cfo" | "receivables" | "inventory";
  "value": number | string;
  "scale": "units" | "thousands" | "lakhs" | "millions" | "crores";
  "currency": "INR" | "USD";
  "scope": "consolidated" | "standalone";
  "frequency": "quarterly" | "annual" | "ytd";
  "period_start": string;
  "period_end": string;
  "document_id": string;
  "document_kind": "research_document" | "pdf_document";
  "page": number;
  "excerpt": string;
  "supersedes_id"?: string | null;
}
export interface alpha__operating_metrics__Candidate {
  "request_id"?: string;
  "symbol": string;
  "metric": "cc_growth_yoy" | "operating_margin" | "attrition_ltm" | "headcount" | "nim" | "gross_npa" | "net_npa" | "casa";
  "value": number | string;
  "basis": string;
  "definition_note": string;
  "scope": "consolidated" | "standalone";
  "frequency": "quarterly" | "annual";
  "period_start": string;
  "period_end": string;
  "document_id": string;
  "document_kind": "research_document" | "pdf_document";
  "page": number;
  "excerpt": string;
  "supersedes_id"?: string | null;
}
export interface alpha__research_boards__NoteBody {
  "document_id": string;
  "document_kind": "research_document" | "pdf_document";
  "page": number;
  "excerpt": string;
  "request_id"?: string;
  "symbol": string;
  "question_key": string;
  "stance": "support" | "challenge" | "context";
  "interpretation": string;
  "as_of": string;
  "confirmed": true;
  "observation_id"?: string | null;
  "supersedes_id"?: string | null;
}
export interface alpha__workspace__NoteBody {
  "symbol": string;
  "title": string;
  "thesis"?: string;
  "risks"?: string;
  "status"?: "exploring" | "reviewing" | "archived";
  "review_on"?: string | null;
  "evidence_id"?: string | null;
}
