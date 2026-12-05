from datetime import UTC, date, datetime
from typing import Annotated, Literal, Self

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, field_validator, model_validator


PositivePrice = Annotated[float, Field(gt=0)]
FeeRate = Annotated[float, Field(ge=0, le=1)]
Period = Annotated[int, Field(gt=0)]
DrawdownPercent = Annotated[float, Field(gt=0, le=100)]
StockSymbol = Annotated[str, Field(pattern=r"^(?:[03468][0-9]{5}|92[0-9]{4})$")]


class RuleModel(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    def _validate_parameters(self, expected: tuple[str, ...]) -> None:
        supplied = self.model_dump(exclude_none=True).keys() - {"type"}
        if supplied != set(expected):
            raise ValueError(f"This rule requires exactly these parameters: {', '.join(expected)}")


class EntryCondition(RuleModel):
    type: Literal[
        "close_gt_ma", "close_lt_ma", "ma_cross_above", "volume_gt_ma_vol",
        "price_in_range", "no_new_low", "drawdown_from_high",
    ]
    period: Period | None = None
    fast_period: Period | None = None
    slow_period: Period | None = None
    multiplier: float | None = Field(default=None, gt=0)
    min_price: PositivePrice | None = None
    max_price: PositivePrice | None = None
    pct: DrawdownPercent | None = None

    @model_validator(mode="after")
    def validate_condition(self) -> Self:
        parameters = {
            "close_gt_ma": ("period",),
            "close_lt_ma": ("period",),
            "ma_cross_above": ("fast_period", "slow_period"),
            "volume_gt_ma_vol": ("period", "multiplier"),
            "price_in_range": ("min_price", "max_price"),
            "no_new_low": ("period",),
            "drawdown_from_high": ("period", "pct"),
        }
        self._validate_parameters(parameters[self.type])
        if self.type == "price_in_range" and self.min_price > self.max_price:
            raise ValueError("min_price must be on or below max_price")
        if self.type == "ma_cross_above" and self.fast_period >= self.slow_period:
            raise ValueError("fast_period must be shorter than slow_period")
        return self


class StopLossRule(RuleModel):
    type: Literal["fixed_price", "pct_below_entry", "close_lt_ma"]
    price: PositivePrice | None = None
    pct: DrawdownPercent | None = None
    period: Period | None = None

    @model_validator(mode="after")
    def validate_stop_loss(self) -> Self:
        parameters = {"fixed_price": ("price",), "pct_below_entry": ("pct",), "close_lt_ma": ("period",)}
        self._validate_parameters(parameters[self.type])
        return self


class ReliefExitRule(RuleModel):
    target_pct_above_entry: float | None = Field(default=None, ge=0)
    target_price: PositivePrice | None = None
    reduce_ratio: float = Field(default=0.25, ge=0.05, le=0.5)

    @model_validator(mode="after")
    def validate_target(self) -> Self:
        if (self.target_pct_above_entry is None) == (self.target_price is None):
            raise ValueError("Set exactly one of target_pct_above_entry and target_price")
        return self


class CoreExitRule(RuleModel):
    type: Literal["trailing_drawdown_pct", "close_lt_ma"]
    pct: DrawdownPercent | None = None
    period: Period | None = None

    @model_validator(mode="after")
    def validate_core_exit(self) -> Self:
        self._validate_parameters(("pct",) if self.type == "trailing_drawdown_pct" else ("period",))
        return self


class StrategyRuleSpec(RuleModel):
    """All entry rules must be true on the same day."""

    entry_rules: list[EntryCondition] = Field(min_length=1)
    stop_loss: StopLossRule | None = None
    relief_exit: ReliefExitRule | None = None
    core_exit: CoreExitRule | None = None


class BacktestRequest(RuleModel):
    symbol: StockSymbol
    start_date: date
    end_date: date
    initial_capital: PositivePrice = 100_000.0
    commission_rate: FeeRate = 0.00025
    min_commission: float = Field(default=5.0, ge=0)
    stamp_duty_rate: FeeRate = 0.0005
    transfer_fee_rate: FeeRate = 0.00001
    plan_id: int | None = None
    strategy_name: str = "Custom Strategy"
    rule_spec: StrategyRuleSpec

    @model_validator(mode="after")
    def validate_dates(self) -> Self:
        if self.start_date > self.end_date:
            raise ValueError("start_date must be on or before end_date")
        return self


class BacktestBatchDeleteRequest(BaseModel):
    symbol: StockSymbol
    ids: list[Annotated[int, Field(gt=0, strict=True)]] = Field(min_length=1, max_length=200)

    @field_validator("ids")
    @classmethod
    def deduplicate_ids(cls, ids: list[int]) -> list[int]:
        return list(dict.fromkeys(ids))


class BacktestBatchDeleteResponse(BaseModel):
    deleted_count: int


class BacktestUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    is_pinned: bool | None = None
    note: str | None = Field(default=None, max_length=200)


class BacktestPruneRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    symbol: StockSymbol
    keep_latest: int = Field(default=5, ge=0, le=100)
    dry_run: bool = True


class BacktestPruneResponse(BaseModel):
    candidate_count: int
    deleted_count: int
    skipped_pinned_count: int
    candidate_ids: list[int]


class BacktestTrade(BaseModel):
    trade_date: date
    side: Literal["BUY", "SELL"]
    price: float
    shares: int
    fees: float
    reason: Literal["entry", "stop_loss", "relief_exit", "core_exit"]
    entry_date: date
    entry_price: float
    pnl: float | None = None
    return_pct: float | None = None
    hold_days: int | None = None


class EquityPoint(BaseModel):
    trade_date: date
    equity: float
    cash: float
    shares: int


class BacktestMetrics(BaseModel):
    total_return_pct: float
    benchmark_return_pct: float
    annualized_return_pct: float
    max_drawdown_pct: float
    win_rate_pct: float
    profit_factor: float | None
    trade_count: int
    avg_hold_days: float
    total_fees: float


class BacktestResultResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    symbol: str
    plan_id: int | None
    strategy_name: str
    start_date: date
    end_date: date
    initial_capital: float
    rule_spec: StrategyRuleSpec = Field(validation_alias=AliasChoices("rule_spec", "rule_spec_json"))
    metrics: BacktestMetrics = Field(validation_alias=AliasChoices("metrics", "metrics_json"))
    equity_curve: list[EquityPoint] = Field(validation_alias=AliasChoices("equity_curve", "equity_curve_json"))
    trades: list[BacktestTrade] = Field(validation_alias=AliasChoices("trades", "trades_json"))
    created_at: datetime
    is_pinned: bool = False
    note: str = ""

    @field_validator("created_at")
    @classmethod
    def restore_utc_from_sqlite(cls, value: datetime) -> datetime:
        return value.replace(tzinfo=UTC) if value.tzinfo is None else value
