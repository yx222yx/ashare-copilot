export type Track = "A" | "B";
export type Stage = "OBSERVATION" | "READY" | "HOLDING";
export type PlanStatus = "DRAFT" | "LOCKED" | "ACTIVE" | "CLOSED" | "EXPIRED";
export type PlanSource = "manual" | "deepseek" | "antigravity" | "codex";
export type GuidanceState =
  | "WAIT_ENTRY"
  | "IN_ENTRY_ZONE"
  | "HOLD_PLAN_INTACT"
  | "TRIGGER_RELIEF_REDUCE"
  | "TRIGGER_TRAILING_STOP"
  | "TRIGGER_STOP_LOSS";

export type DeviationType =
  | "TRACK_SWITCH"
  | "UNPLANNED_BUY"
  | "OVERSIZED_LEFT_TRIAL"
  | "EARLY_BREAKEVEN_EXIT"
  | "IGNORED_STOP_LOSS"
  | "OVER_ALLOCATED";

export interface SettingsRead {
  id: number;
  total_capital: number;
  track_a_max_ratio: number;
  track_b_max_ratio: number;
  poll_interval_seconds: number;
  updated_at: string;
}

export interface WatchlistRead {
  id: number;
  symbol: string;
  name: string;
  track: Track;
  stage: Stage;
  reason: string;
  tags_json: string[];
  is_left_trial: boolean;
  created_at: string;
  updated_at: string;
}

export interface WatchlistInput {
  symbol: string;
  name: string;
  track: Track;
  stage?: Stage;
  reason?: string;
  tags_json?: string[];
  is_left_trial?: boolean;
}

export interface EntryCondition {
  type:
    | "close_gt_ma"
    | "close_lt_ma"
    | "ma_cross_above"
    | "volume_gt_ma_vol"
    | "price_in_range"
    | "no_new_low"
    | "drawdown_from_high";
  period?: number;
  fast_period?: number;
  slow_period?: number;
  multiplier?: number;
  min_price?: number;
  max_price?: number;
  pct?: number;
}

export interface StopLossRule {
  type: "fixed_price" | "pct_below_entry" | "close_lt_ma";
  price?: number;
  pct?: number;
  period?: number;
}

export interface ReliefExitRule {
  target_pct_above_entry?: number;
  target_price?: number;
  reduce_ratio: number;
}

export interface CoreExitRule {
  type: "trailing_drawdown_pct" | "close_lt_ma";
  pct?: number;
  period?: number;
}

export interface StrategyRuleSpec {
  entry_rules: EntryCondition[];
  stop_loss?: StopLossRule | null;
  relief_exit?: ReliefExitRule | null;
  core_exit?: CoreExitRule | null;
}

export interface PlanRead {
  id: number;
  symbol: string;
  name: string;
  track: Track;
  status: PlanStatus;
  is_left_trial: boolean;
  is_remedy: boolean;
  planned_position_ratio: number;
  first_tranche_ratio: number;
  entry_low: number | null;
  entry_high: number | null;
  stop_loss_price: number | null;
  logic_stop_text: string;
  relief_exit_price: number | null;
  relief_exit_ratio: number | null;
  core_exit_rule_text: string;
  trailing_drawdown_pct: number | null;
  peak_price_seen: number | null;
  rule_spec_json: StrategyRuleSpec | null;
  thesis: string;
  source: PlanSource;
  locked_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface DraftInput {
  id?: number;
  symbol: string;
  name: string;
  track: Track;
  is_left_trial?: boolean;
  is_remedy?: boolean;
  planned_position_ratio: number;
  first_tranche_ratio?: number;
  entry_low?: number | null;
  entry_high?: number | null;
  stop_loss_price?: number | null;
  logic_stop_text?: string;
  relief_exit_price?: number | null;
  relief_exit_ratio?: number | null;
  core_exit_rule_text?: string;
  trailing_drawdown_pct?: number | null;
  rule_spec_json?: StrategyRuleSpec | null;
  thesis?: string;
  source?: PlanSource;
}

export interface AlertRead {
  id: number;
  symbol: string;
  plan_id: number | null;
  signal_type: string;
  severity: "INFO" | "WARN" | "CRITICAL";
  message: string;
  trigger_price: number | null;
  guidance_state: GuidanceState;
  is_read: boolean;
  created_at: string;
}

export interface Guidance {
  symbol: string;
  plan_id: number | null;
  guidance_state: GuidanceState;
  message: string;
  price: number;
  as_of: string;
  ma5: number | null;
  ma10: number | null;
  ma20: number | null;
  vol_ratio_5: number | null;
  peak_price_seen: number | null;
}

export interface DeviationRead {
  id: number;
  symbol: string;
  plan_id: number | null;
  deviation_type: DeviationType;
  from_track: Track | null;
  to_track: Track | null;
  reason: string;
  details_json: Record<string, unknown>;
  occurred_at: string;
}

export interface DailyBar {
  symbol: string;
  trade_date: string;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
  amount: number | null;
  source: string;
}

export interface StockQuote {
  symbol: string;
  name: string;
  price: number;
  previous_close: number | null;
  change_pct: number | null;
  volume: number | null;
  open?: number | null;
  high?: number | null;
  low?: number | null;
  amount?: number | null;
  turnover_rate?: number | null;
  volume_ratio?: number | null;
  amplitude?: number | null;
  pe?: number | null;
  pb?: number | null;
  float_market_cap?: number | null;
  total_market_cap?: number | null;
  limit_up?: number | null;
  limit_down?: number | null;
  as_of: string;
  source: string;
}

export type PriceAdjustment = "raw" | "qfq";

export interface MarketCacheMeta<T> {
  data: T;
  cacheStatus: string | null;
}

export interface BacktestBatchDeleteResponse {
  deleted_count: number;
}

export interface BacktestPruneResponse {
  candidate_count: number;
  deleted_count: number;
  skipped_pinned_count: number;
  candidate_ids: number[];
}

export interface RemedyPlanResponse {
  plan: PlanRead;
  holding: Holding;
}

export interface FinancialSummary {
  symbol: string;
  report_date: string;
  revenue: number | null;
  net_profit: number | null;
  eps: number | null;
  roe_pct: number | null;
  source: string;
}

export interface MarketInstrument {
  symbol: string;
  name: string;
  category: "index" | "fx" | "commodity";
  price: number;
  change_pct: number | null;
  as_of: string | null;
  turnover?: number | null;
  source: string;
}

export interface GlobalMarket {
  as_of: string;
  instruments: MarketInstrument[];
}

export interface SectorFlow {
  name: string;
  kind: "industry" | "concept";
  net_inflow: number;
  measure: "main_fund" | "total";
  change_pct: number | null;
  code?: string | null;
  leader_symbol?: string | null;
  leader_name?: string | null;
  leader_change_pct?: number | null;
  turnover?: number | null;
}

export interface SectorConstituent {
  symbol: string;
  name: string;
  price: number;
  change_pct: number | null;
  volume: number | null;
  amount: number | null;
  turnover_rate: number | null;
  source: string;
}

export interface SectorDetail {
  code: string;
  name: string;
  kind: "industry" | "concept";
  as_of: string;
  constituents: SectorConstituent[];
  source: string;
}

export interface MarketOverview {
  as_of: string;
  indices: MarketInstrument[];
  breadth: {
    advancing: number;
    declining: number;
    unchanged: number;
    turnover: number | null;
    limit_up: number | null;
    limit_down: number | null;
  };
  sector_flows: SectorFlow[];
  source: string;
}

export interface NewsItem {
  title: string;
  summary: string;
  published_at: string;
  url: string | null;
  symbol: string | null;
  source: string;
  publisher: string | null;
}

export interface BacktestTrade {
  trade_date: string;
  side: "BUY" | "SELL";
  price: number;
  shares: number;
  fees: number;
  reason: "entry" | "stop_loss" | "relief_exit" | "core_exit";
  entry_date: string;
  entry_price: number;
  pnl: number | null;
  return_pct: number | null;
  hold_days: number | null;
}

export interface EquityPoint {
  trade_date: string;
  equity: number;
  cash: number;
  shares: number;
}

export interface BacktestMetrics {
  total_return_pct: number;
  benchmark_return_pct: number;
  annualized_return_pct: number;
  max_drawdown_pct: number;
  win_rate_pct: number;
  profit_factor: number | null;
  trade_count: number;
  avg_hold_days: number;
  total_fees: number;
}

export interface BacktestResultResponse {
  id: number;
  symbol: string;
  plan_id: number | null;
  strategy_name: string;
  start_date: string;
  end_date: string;
  initial_capital: number;
  rule_spec: StrategyRuleSpec;
  metrics: BacktestMetrics;
  equity_curve: EquityPoint[];
  trades: BacktestTrade[];
  is_pinned?: boolean;
  note?: string;
  created_at: string;
}

export interface BacktestRequest {
  symbol: string;
  start_date: string;
  end_date: string;
  initial_capital?: number;
  plan_id?: number | null;
  strategy_name?: string;
  rule_spec: StrategyRuleSpec;
}

export interface EventRead {
  id: number;
  title: string;
  summary: string;
  event_type: "MACRO" | "POLICY" | "SECTOR" | "STOCK";
  source: string;
  url: string | null;
  sectors_json: string[];
  symbols_json: string[];
  published_at: string;
  created_at: string;
}

export interface BriefRead {
  id: number;
  source: PlanSource;
  title: string;
  global_drivers: string;
  affected_sectors_json: string[];
  affected_symbols_json: string[];
  summary: string;
  risks: string;
  created_at: string;
}

export interface CatalystOverview {
  global_market: GlobalMarket | null;
  global_market_status: string;
  provider_news: NewsItem[];
  provider_news_status: string;
  manual_events: EventRead[];
  recent_briefs: BriefRead[];
}

export interface CatalystHighlight {
  kind: "event" | "brief";
  id: number;
  title: string;
  source: string;
  occurred_at: string;
}

export interface AnalysisRead {
  id: number;
  symbol: string | null;
  plan_id: number | null;
  source: PlanSource;
  topic: string;
  summary: string;
  key_points_json: string[];
  risks_json: string[];
  raw_markdown: string;
  fact_hash: string;
  created_at: string;
}

export interface QuickAssistResponse {
  configured: boolean;
  status: string;
  message: string | null;
  model: string | null;
  facts: Record<string, unknown> | null;
  fact_hash: string | null;
  result: {
    summary?: string;
    key_points_json?: string[];
    risks_json?: string[];
    raw_markdown?: string;
    rule_spec?: StrategyRuleSpec | null;
    title?: string;
    global_drivers?: string;
    affected_sectors_json?: string[];
    affected_symbols_json?: string[];
    risks?: string;
  } | null;
  analysis: AnalysisRead | null;
  brief: BriefRead | null;
  conversation_id: number | null;
}

export interface Holding {
  symbol: string;
  name: string;
  track: Track;
  shares: number;
  avg_cost: number;
  cost_value: number;
  exposure_ratio: number;
  plan_id: number | null;
  needs_remedy_plan: boolean;
}

export interface TrackSummary {
  holdings: Holding[];
  cost_value: number;
  exposure_ratio: number;
  realized_pnl: number;
  unmatched_sell_shares: number;
  deviation_counts: Partial<Record<DeviationType, number>>;
}

export interface LedgerSummary {
  total_capital: number;
  tracks: Record<Track, TrackSummary>;
}

export interface ExecutionRead {
  id: number;
  symbol: string;
  name: string;
  track: Track | null;
  side: "BUY" | "SELL";
  price: number;
  quantity: number;
  fee: number;
  tax: number;
  executed_at: string;
  plan_id: number | null;
  source: "MANUAL" | "BROKER_IMPORT";
  import_hash: string | null;
  notes: string;
  created_at: string;
}

export interface BrokerRow {
  symbol: string;
  name: string;
  track: Track | null;
  side: "BUY" | "SELL";
  price: number;
  quantity: number;
  fee: number;
  tax: number;
  executed_at: string;
  plan_id: number | null;
  notes: string;
  row_number: number | null;
  sheet: string | null;
  import_hash: string | null;
  duplicate: boolean;
}

export interface ImportBatch {
  rows: BrokerRow[];
  skipped_rows: Array<{ row_number: number; sheet: string | null; reason: string }>;
  skipped_count: number;
}

export interface ImportResult {
  imported_count: number;
  duplicate_count: number;
  skipped_count: number;
  skipped_rows: Array<{ row_number: number; sheet: string | null; reason: string }>;
  summary: LedgerSummary;
  needs_remedy_plan: string[];
}

export interface ExecutionInput {
  symbol: string;
  name?: string;
  track?: Track | null;
  side: "BUY" | "SELL";
  price: number;
  quantity: number;
  fee?: number;
  tax?: number;
  executed_at?: string;
  plan_id?: number | null;
  notes?: string;
  exit_reason?: "RELIEF" | "STOP_LOSS" | "CORE_EXIT" | "OVERRIDE" | null;
  legacy_holding?: boolean;
  init_stop_loss_price?: number | null;
  init_logic_stop_text?: string;
  init_core_exit_rule_text?: string;
  init_thesis?: string;
}

export interface ExecutionUpdate {
  name?: string;
  track?: Track;
  price?: number;
  quantity?: number;
  fee?: number;
  tax?: number;
  notes?: string;
  plan_id?: number;
  convert_to_planned?: boolean;
  correction_reason?: string;
}

export interface ExecutionMutationResponse {
  execution: ExecutionRead;
  holding: Holding | null;
}

export type ReviewPeriod = "DAILY" | "WEEKLY" | "STAGE";

export interface ReviewRead {
  id: number;
  review_date: string;
  period_type: ReviewPeriod;
  window_days: number;
  track: Track | null;
  title: string;
  summary: string;
  key_findings_json: string[];
  deviation_notes_json: string[];
  action_items_json: string[];
  symbols_json: string[];
  raw_markdown: string;
  source: PlanSource;
  created_at: string;
  updated_at: string;
}

export interface ReviewCreate {
  review_date: string;
  period_type?: ReviewPeriod;
  window_days?: number;
  track?: Track | null;
  title: string;
  summary: string;
  key_findings_json?: string[];
  deviation_notes_json?: string[];
  action_items_json?: string[];
  symbols_json?: string[];
  raw_markdown?: string;
  source?: PlanSource;
}

export interface ReviewUpdate {
  review_date?: string;
  period_type?: ReviewPeriod;
  window_days?: number;
  track?: Track | null;
  title?: string;
  summary?: string;
  key_findings_json?: string[];
  deviation_notes_json?: string[];
  action_items_json?: string[];
  symbols_json?: string[];
  raw_markdown?: string;
  source?: PlanSource;
}

export interface ReviewGenerateRequest {
  days?: number;
  period_type?: ReviewPeriod;
  review_date?: string | null;
  track?: Track | null;
  question?: string | null;
  save?: boolean;
  reasoner?: boolean;
}

export interface ReviewGenerateResponse {
  configured: boolean;
  status: "ok" | "unconfigured" | "error";
  message: string;
  model: string | null;
  review: ReviewRead | null;
  raw_markdown: string;
}

export interface StrategyTemplateRead {
  id: number;
  name: string;
  track: Track;
  description: string;
  rule_spec: StrategyRuleSpec;
  default_planned_position_ratio: number;
  default_first_tranche_ratio: number;
  is_left_trial: boolean;
  default_core_exit_rule_text: string;
  source: PlanSource;
  version: number;
  changelog: string;
  is_archived: boolean;
  created_at: string;
  updated_at: string;
}

export interface StrategyTemplateCreate {
  name: string;
  track?: Track;
  description?: string;
  rule_spec: StrategyRuleSpec;
  default_planned_position_ratio?: number;
  default_first_tranche_ratio?: number;
  is_left_trial?: boolean;
  default_core_exit_rule_text?: string;
  source?: PlanSource;
  changelog?: string;
}

export interface StrategyTemplateUpdate {
  name?: string;
  track?: Track;
  description?: string;
  rule_spec?: StrategyRuleSpec;
  default_planned_position_ratio?: number;
  default_first_tranche_ratio?: number;
  is_left_trial?: boolean;
  default_core_exit_rule_text?: string;
  source?: PlanSource;
  changelog?: string;
  is_archived?: boolean;
}
