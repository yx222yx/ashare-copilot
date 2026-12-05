import type {
  AlertRead,
  AnalysisRead,
  BacktestBatchDeleteResponse,
  BacktestPruneResponse,
  BacktestRequest,
  BacktestResultResponse,
  BriefRead,
  CatalystHighlight,
  CatalystOverview,
  DailyBar,
  DeviationRead,
  DraftInput,
  EventRead,
  ExecutionInput,
  ExecutionMutationResponse,
  ExecutionRead,
  ExecutionUpdate,
  FinancialSummary,
  GlobalMarket,
  Guidance,
  ImportBatch,
  ImportResult,
  LedgerSummary,
  MarketCacheMeta,
  MarketOverview,
  NewsItem,
  PlanRead,
  PriceAdjustment,
  QuickAssistResponse,
  RemedyPlanResponse,
  ReviewCreate,
  ReviewGenerateRequest,
  ReviewGenerateResponse,
  ReviewPeriod,
  ReviewRead,
  ReviewUpdate,
  SectorDetail,
  SectorFlow,
  SettingsRead,
  StockQuote,
  StrategyTemplateCreate,
  StrategyTemplateRead,
  StrategyTemplateUpdate,
  Track,
  WatchlistInput,
  WatchlistRead,
} from "../types/api";

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

async function requestWithMeta<T>(path: string, init?: RequestInit): Promise<MarketCacheMeta<T>> {
  const res = await fetch(path, {
    ...init,
    headers: {
      ...(init?.body instanceof FormData ? {} : { "Content-Type": "application/json" }),
      ...(init?.headers ?? {}),
    },
  });
  if (!res.ok) {
    let message = `HTTP ${res.status}`;
    try {
      const data = (await res.json()) as { detail?: unknown };
      if (typeof data.detail === "string") message = data.detail;
      else if (Array.isArray(data.detail)) {
        message = data.detail.map((item: { msg?: string }) => item.msg ?? JSON.stringify(item)).join("; ");
      }
    } catch {
      // ignore non-json body
    }
    throw new ApiError(res.status, message);
  }
  const cacheStatus = res.headers.get("X-Market-Cache");
  if (res.status === 204) return { data: undefined as T, cacheStatus };
  return { data: (await res.json()) as T, cacheStatus };
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const { data } = await requestWithMeta<T>(path, init);
  return data;
}

export const api = {
  health: () => request<{ status: string }>("/api/health"),
  getSettings: () => request<SettingsRead>("/api/settings"),
  updateSettings: (body: Partial<SettingsRead>) =>
    request<SettingsRead>("/api/settings", { method: "PUT", body: JSON.stringify(body) }),

  getMarketOverview: (refresh = false) =>
    request<MarketOverview>(`/api/market/overview?refresh=${refresh}`),
  getIndexBars: (indexCode: string, days = 120, refresh = false) =>
    request<DailyBar[]>(`/api/market/indices/${encodeURIComponent(indexCode)}/bars?days=${days}&refresh=${refresh}`),
  getSectors: (kind: "industry" | "concept" = "industry", limit = 30, refresh = false) =>
    request<SectorFlow[]>(`/api/market/sectors?kind=${kind}&limit=${limit}&refresh=${refresh}`),
  getSectorDetail: (
    code: string,
    kind: "industry" | "concept" = "industry",
    name = "",
    limit = 30,
    refresh = false,
    order: "desc" | "asc" = "desc"
  ) => {
    const q = new URLSearchParams({
      kind,
      limit: String(limit),
      refresh: String(refresh),
      order,
    });
    if (name) q.set("name", name);
    return request<SectorDetail>(`/api/market/sectors/${encodeURIComponent(code)}/constituents?${q.toString()}`);
  },
  getGlobalMarket: (refresh = false) =>
    request<GlobalMarket>(`/api/market/global?refresh=${refresh}`),
  getMarketNews: (symbol = "", limit = 30, refresh = false) =>
    request<NewsItem[]>(`/api/market/news?symbol=${encodeURIComponent(symbol)}&limit=${limit}&refresh=${refresh}`),

  getBars: (symbol: string, days = 180, refresh = false, adj: PriceAdjustment = "raw") =>
    request<DailyBar[]>(`/api/stocks/${symbol}/bars?days=${days}&refresh=${refresh}&adj=${adj}`),
  getBarsWithMeta: (symbol: string, days = 180, refresh = false, adj: PriceAdjustment = "raw") =>
    requestWithMeta<DailyBar[]>(`/api/stocks/${symbol}/bars?days=${days}&refresh=${refresh}&adj=${adj}`),
  getQuote: (symbol: string, refresh = false) =>
    request<StockQuote>(`/api/stocks/${symbol}/quote?refresh=${refresh}`),
  getQuoteWithMeta: (symbol: string, refresh = false) =>
    requestWithMeta<StockQuote>(`/api/stocks/${symbol}/quote?refresh=${refresh}`),
  getFinancials: (symbol: string, refresh = false) =>
    request<FinancialSummary[]>(`/api/stocks/${symbol}/financials?refresh=${refresh}`),

  listWatchlist: (track?: Track, stage?: string) => {
    const q = new URLSearchParams();
    if (track) q.set("track", track);
    if (stage) q.set("stage", stage);
    const qs = q.toString();
    return request<WatchlistRead[]>(`/api/watchlist${qs ? `?${qs}` : ""}`);
  },
  upsertWatchlist: (input: WatchlistInput) =>
    request<WatchlistRead>("/api/watchlist", { method: "POST", body: JSON.stringify(input) }),
  patchWatchlist: (symbol: string, patch: Partial<WatchlistInput>) =>
    request<WatchlistRead>(`/api/watchlist/${symbol}`, { method: "PATCH", body: JSON.stringify(patch) }),
  deleteWatchlist: (symbol: string) =>
    request<void>(`/api/watchlist/${symbol}`, { method: "DELETE" }),

  listPlans: (params?: { symbol?: string; status?: string; track?: Track }) => {
    const q = new URLSearchParams();
    if (params?.symbol) q.set("symbol", params.symbol);
    if (params?.status) q.set("status", params.status);
    if (params?.track) q.set("track", params.track);
    const qs = q.toString();
    return request<PlanRead[]>(`/api/plans${qs ? `?${qs}` : ""}`);
  },
  saveDraft: (input: DraftInput) =>
    request<PlanRead>("/api/plans/draft", { method: "POST", body: JSON.stringify(input) }),
  deleteDraft: (planId: number) =>
    request<void>(`/api/plans/${planId}`, { method: "DELETE" }),
  lockPlan: (planId: number) =>
    request<PlanRead>(`/api/plans/${planId}/lock`, { method: "POST" }),
  revisePlan: (livePlanId: number, draftId: number, reason = "") =>
    request<PlanRead>(`/api/plans/${livePlanId}/revise`, {
      method: "POST",
      body: JSON.stringify({ draft_id: draftId, reason }),
    }),
  closePlan: (planId: number, force = false) =>
    request<PlanRead>(`/api/plans/${planId}/close${force ? "?force=true" : ""}`, { method: "POST" }),
  switchTrack: (symbol: string, to_track: Track, reason: string) =>
    request<DeviationRead>(`/api/plans/${symbol}/switch-track`, {
      method: "POST",
      body: JSON.stringify({ to_track, reason }),
    }),
  listDeviations: (symbol?: string) =>
    request<DeviationRead[]>(`/api/deviations${symbol ? `?symbol=${symbol}` : ""}`),

  listAlerts: (isRead?: boolean) =>
    request<AlertRead[]>(`/api/alerts${isRead === undefined ? "" : `?is_read=${isRead}`}`),
  scanAlerts: () => request<AlertRead[]>("/api/alerts/scan", { method: "POST" }),
  readAlert: (alertId: number) =>
    request<AlertRead>(`/api/alerts/${alertId}/read`, { method: "POST" }),
  getGuidance: (symbol: string) => request<Guidance>(`/api/guardrails/guidance/${symbol}`),

  runBacktest: (body: BacktestRequest) =>
    request<BacktestResultResponse>("/api/backtests/run", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  listBacktests: (symbol?: string, limit = 50) => {
    const q = new URLSearchParams({ limit: String(limit) });
    if (symbol) q.set("symbol", symbol);
    return request<BacktestResultResponse[]>(`/api/backtests/?${q.toString()}`);
  },
  deleteBacktest: (runId: number) =>
    request<void>(`/api/backtests/${runId}`, { method: "DELETE" }),
  batchDeleteBacktests: (symbol: string, ids: number[]) =>
    request<BacktestBatchDeleteResponse>("/api/backtests/batch-delete", {
      method: "POST",
      body: JSON.stringify({ symbol, ids }),
    }),
  updateBacktest: (runId: number, body: { is_pinned?: boolean; note?: string }) =>
    request<BacktestResultResponse>(`/api/backtests/${runId}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  pruneBacktests: (symbol: string, keepLatest: number, dryRun = true) =>
    request<BacktestPruneResponse>("/api/backtests/prune", {
      method: "POST",
      body: JSON.stringify({ symbol, keep_latest: keepLatest, dry_run: dryRun }),
    }),

  getCatalystOverview: (refresh = false) =>
    request<CatalystOverview>(`/api/catalysts/overview?refresh=${refresh}`),
  createCatalystEvent: (body: {
    title: string;
    summary: string;
    event_type: "MACRO" | "POLICY" | "SECTOR" | "STOCK";
    sectors_json: string[];
    symbols_json: string[];
    published_at: string;
    url?: string | null;
  }) => request<EventRead>("/api/catalysts/events", { method: "POST", body: JSON.stringify(body) }),
  createCatalystBrief: (body: {
    source?: "manual" | "deepseek" | "antigravity" | "codex";
    title: string;
    global_drivers: string;
    affected_sectors_json: string[];
    affected_symbols_json: string[];
    summary: string;
    risks: string;
  }) => request<BriefRead>("/api/catalysts/briefs", { method: "POST", body: JSON.stringify(body) }),
  getCatalystHighlights: () =>
    request<Record<string, CatalystHighlight[]>>("/api/catalysts/highlights"),

  listAnalyses: (symbol = "", limit = 20) =>
    request<AnalysisRead[]>(`/api/ai/analyses?symbol=${encodeURIComponent(symbol)}&limit=${limit}`),
  aiStockCheck: (symbol: string, question?: string, reasoner = false) =>
    request<QuickAssistResponse>("/api/ai/stock-check", {
      method: "POST",
      body: JSON.stringify({ symbol, question: question || null, save: true, reasoner }),
    }),
  aiHoldingCheck: (symbol: string, question?: string, reasoner = false) =>
    request<QuickAssistResponse>("/api/ai/holding-check", {
      method: "POST",
      body: JSON.stringify({ symbol, question: question || null, save: true, reasoner }),
    }),
  aiCatalystBrief: (question?: string, reasoner = false) =>
    request<QuickAssistResponse>("/api/ai/catalyst-brief", {
      method: "POST",
      body: JSON.stringify({ question: question || null, save: true, reasoner }),
    }),
  aiDraftTweak: (symbol: string, question: string, draft_id?: number) =>
    request<QuickAssistResponse>("/api/ai/draft-tweak", {
      method: "POST",
      body: JSON.stringify({ symbol, question, draft_id: draft_id ?? null, save: true }),
    }),

  getLedgerSummary: () => request<LedgerSummary>("/api/ledger/summary"),
  listExecutions: (symbol?: string, track?: Track, limit = 100) => {
    const q = new URLSearchParams({ limit: String(limit) });
    if (symbol) q.set("symbol", symbol);
    if (track) q.set("track", track);
    return request<ExecutionRead[]>(`/api/ledger/executions?${q.toString()}`);
  },
  recordExecution: (body: ExecutionInput) =>
    request<ExecutionMutationResponse>("/api/ledger/executions", { method: "POST", body: JSON.stringify(body) }),
  updateExecution: (executionId: number, body: ExecutionUpdate) =>
    request<ExecutionMutationResponse>(`/api/ledger/executions/${executionId}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  deleteExecution: (executionId: number, reason = "误录成交撤销") =>
    request<void>(`/api/ledger/executions/${executionId}?reason=${encodeURIComponent(reason)}`, {
      method: "DELETE",
    }),
  previewBrokerImport: (file: File) => {
    const form = new FormData();
    form.append("file", file);
    return request<ImportBatch>("/api/ledger/import/preview", { method: "POST", body: form });
  },
  commitBrokerImport: (batch: ImportBatch) =>
    request<ImportResult>("/api/ledger/import/commit", {
      method: "POST",
      body: JSON.stringify(batch),
    }),
  createRemedyPlan: (body: {
    symbol: string;
    track?: Track | null;
    stop_loss_price?: number | null;
    logic_stop_text?: string;
    core_exit_rule_text: string;
  }) => request<RemedyPlanResponse>("/api/ledger/remedy-plan", { method: "POST", body: JSON.stringify(body) }),

  listReviews: (params?: {
    start_date?: string;
    end_date?: string;
    source?: string;
    period_type?: ReviewPeriod;
    limit?: number;
  }) => {
    const q = new URLSearchParams();
    if (params?.start_date) q.set("start_date", params.start_date);
    if (params?.end_date) q.set("end_date", params.end_date);
    if (params?.source) q.set("source", params.source);
    if (params?.period_type) q.set("period_type", params.period_type);
    if (params?.limit) q.set("limit", String(params.limit));
    const qs = q.toString();
    return request<ReviewRead[]>(`/api/reviews${qs ? `?${qs}` : ""}`);
  },
  getReview: (reviewId: number) => request<ReviewRead>(`/api/reviews/${reviewId}`),
  createReview: (body: ReviewCreate) =>
    request<ReviewRead>("/api/reviews", { method: "POST", body: JSON.stringify(body) }),
  updateReview: (reviewId: number, body: ReviewUpdate) =>
    request<ReviewRead>(`/api/reviews/${reviewId}`, { method: "PATCH", body: JSON.stringify(body) }),
  deleteReview: (reviewId: number) => request<void>(`/api/reviews/${reviewId}`, { method: "DELETE" }),
  generateReview: (body: ReviewGenerateRequest) =>
    request<ReviewGenerateResponse>("/api/reviews/generate", {
      method: "POST",
      body: JSON.stringify(body),
    }),

  listStrategies: (track?: Track, includeArchived = false) => {
    const q = new URLSearchParams();
    if (track) q.set("track", track);
    if (includeArchived) q.set("include_archived", "true");
    const qs = q.toString();
    return request<StrategyTemplateRead[]>(`/api/strategies${qs ? `?${qs}` : ""}`);
  },
  getStrategy: (strategyId: number) => request<StrategyTemplateRead>(`/api/strategies/${strategyId}`),
  createStrategy: (body: StrategyTemplateCreate) =>
    request<StrategyTemplateRead>("/api/strategies", { method: "POST", body: JSON.stringify(body) }),
  updateStrategy: (strategyId: number, body: StrategyTemplateUpdate) =>
    request<StrategyTemplateRead>(`/api/strategies/${strategyId}`, {
      method: "PUT",
      body: JSON.stringify(body),
    }),
  cloneStrategy: (strategyId: number, name?: string) =>
    request<StrategyTemplateRead>(`/api/strategies/${strategyId}/clone`, {
      method: "POST",
      body: name ? JSON.stringify({ name }) : undefined,
    }),
  deleteStrategy: (strategyId: number) => request<void>(`/api/strategies/${strategyId}`, { method: "DELETE" }),
};
