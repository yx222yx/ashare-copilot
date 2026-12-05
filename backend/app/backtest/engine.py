from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from math import fsum
from typing import Literal

from app.providers.base import DailyBar

from .schemas import BacktestMetrics, BacktestRequest, BacktestTrade, EntryCondition, EquityPoint, StrategyRuleSpec


LOT_SIZE = 100
ExitReason = Literal["stop_loss", "relief_exit", "core_exit"]


@dataclass
class Position:
    entry_date: date
    entry_price: Decimal
    shares: int
    cost_per_share: Decimal
    peak_price: Decimal
    relief_shares: int


def _board_limit(symbol: str, is_st: bool) -> Decimal:
    if is_st:
        return Decimal("0.05")
    if symbol.startswith(("300", "301", "688", "689")):
        return Decimal("0.20")
    if symbol.startswith(("8", "43", "92")):
        return Decimal("0.30")
    return Decimal("0.10")


def _one_word_change(bar: DailyBar, previous_close: Decimal | None) -> Decimal:
    if previous_close is not None and bar.open == bar.high == bar.low == bar.close:
        return (Decimal(str(bar.close)) - previous_close) / previous_close
    return Decimal(0)


def _affordable_shares(cash: Decimal, price: Decimal, request: BacktestRequest) -> int:
    transfer = Decimal(str(request.transfer_fee_rate))
    commission = Decimal(str(request.commission_rate))
    minimum = Decimal(str(request.min_commission))
    lot_value = price * LOT_SIZE
    # The purchase must fit the cash balance under both commission formulas.
    lots_with_minimum = (cash - minimum) // (lot_value * (1 + transfer))
    lots_with_rate = cash // (lot_value * (1 + transfer + commission))
    return max(0, int(min(lots_with_minimum, lots_with_rate))) * LOT_SIZE


def _fees(amount: Decimal, request: BacktestRequest, *, sell: bool = False) -> Decimal:
    commission = max(Decimal(str(request.min_commission)), amount * Decimal(str(request.commission_rate)))
    transfer = amount * Decimal(str(request.transfer_fee_rate))
    stamp_duty = amount * Decimal(str(request.stamp_duty_rate)) if sell else Decimal(0)
    return commission + transfer + stamp_duty


def _average(
    bars: list[DailyBar], index: int, period: int, field: Literal["close", "volume"] = "close",
) -> Decimal | None:
    start = index + 1 - period
    if start < 0:
        return None
    values = (Decimal(str(getattr(bar, field))) for bar in bars[start:index + 1])
    return sum(values, Decimal(0)) / period


def _close_below_ma(bars: list[DailyBar], index: int, period: int) -> bool:
    average = _average(bars, index, period)
    return average is not None and Decimal(str(bars[index].close)) < average


def _at_drawdown(close: Decimal, peak: Decimal, pct: float) -> bool:
    return close <= peak * (1 - Decimal(str(pct)) / 100)


def _entry_matches(rule: EntryCondition, bars: list[DailyBar], index: int) -> bool:
    bar = bars[index]
    match rule.type:
        case "price_in_range":
            return rule.min_price <= bar.close <= rule.max_price
        case "close_gt_ma":
            average = _average(bars, index, rule.period)
            return average is not None and Decimal(str(bar.close)) > average
        case "close_lt_ma":
            return _close_below_ma(bars, index, rule.period)
        case "ma_cross_above":
            previous_slow = _average(bars, index - 1, rule.slow_period)
            if previous_slow is None:
                return False
            previous_fast = _average(bars, index - 1, rule.fast_period)
            fast = _average(bars, index, rule.fast_period)
            slow = _average(bars, index, rule.slow_period)
            return previous_fast <= previous_slow and fast > slow
        case "volume_gt_ma_vol":
            average = _average(bars, index, rule.period, "volume")
            return average is not None and bar.volume > average * Decimal(str(rule.multiplier))
        case "no_new_low":
            return index >= rule.period and bar.low >= min(
                item.low for item in bars[index - rule.period:index]
            )
        case "drawdown_from_high":
            if index + 1 < rule.period:
                return False
            high = max(item.high for item in bars[index + 1 - rule.period:index + 1])
            return _at_drawdown(Decimal(str(bar.close)), Decimal(str(high)), rule.pct)


def _exit_signal(
    position: Position, close: Decimal, rules: StrategyRuleSpec, bars: list[DailyBar], index: int,
) -> ExitReason | None:
    stop = rules.stop_loss
    if stop:
        match stop.type:
            case "fixed_price":
                triggered = close <= Decimal(str(stop.price))
            case "pct_below_entry":
                triggered = _at_drawdown(close, position.entry_price, stop.pct)
            case "close_lt_ma":
                triggered = _close_below_ma(bars, index, stop.period)
        if triggered:
            return "stop_loss"
    core = rules.core_exit
    if core:
        if core.type == "trailing_drawdown_pct" and _at_drawdown(close, position.peak_price, core.pct):
            return "core_exit"
        if core.type == "close_lt_ma" and _close_below_ma(bars, index, core.period):
            return "core_exit"
    if rules.relief_exit and position.relief_shares:
        relief = rules.relief_exit
        if relief.target_price is not None:
            target = Decimal(str(relief.target_price))
        else:
            target = position.entry_price * (1 + Decimal(str(relief.target_pct_above_entry)) / 100)
        if close >= target:
            return "relief_exit"
    return None


def _calculate_metrics(
    bars: list[DailyBar], equity_curve: list[EquityPoint], trades: list[BacktestTrade], initial_capital: float,
) -> BacktestMetrics:
    ending_equity = equity_curve[-1].equity if equity_curve else initial_capital
    growth = ending_equity / initial_capital
    days = (bars[-1].trade_date - bars[0].trade_date).days if bars else 0
    peak_equity = initial_capital
    max_drawdown = 0.0
    for point in equity_curve:
        peak_equity = max(peak_equity, point.equity)
        max_drawdown = max(max_drawdown, (peak_equity - point.equity) / peak_equity)

    realized_pnls = [trade.pnl for trade in trades if trade.pnl is not None]
    wins = [pnl for pnl in realized_pnls if pnl > 0]
    gross_loss = -fsum(pnl for pnl in realized_pnls if pnl < 0)
    count = len(realized_pnls)
    return BacktestMetrics(
        total_return_pct=(growth - 1) * 100,
        benchmark_return_pct=(bars[-1].close / bars[0].close - 1) * 100 if bars else 0,
        annualized_return_pct=(max(0, growth) ** (365 / days) - 1) * 100 if days else 0,
        max_drawdown_pct=max_drawdown * 100,
        win_rate_pct=len(wins) / count * 100 if count else 0,
        profit_factor=fsum(wins) / gross_loss if gross_loss else None,
        trade_count=count,
        avg_hold_days=fsum(trade.hold_days for trade in trades if trade.hold_days is not None) / count if count else 0,
        total_fees=fsum(trade.fees for trade in trades),
    )


def run_single_stock_backtest(
    bars: list[DailyBar], request: BacktestRequest, is_st: bool = False,
) -> tuple[BacktestMetrics, list[EquityPoint], list[BacktestTrade]]:
    """Evaluate completed bars and fill at the next trading day's open."""
    bars = sorted(
        (bar for bar in bars if request.start_date <= bar.trade_date <= request.end_date),
        key=lambda bar: bar.trade_date,
    )
    cash = Decimal(str(request.initial_capital))
    equity_curve: list[EquityPoint] = []
    trades: list[BacktestTrade] = []
    position: Position | None = None
    pending_entry = False
    pending_exit: ExitReason | None = None
    rules = request.rule_spec
    limit_threshold = _board_limit(request.symbol, is_st) - Decimal("0.002")
    previous_close = None
    reduce_ratio = Decimal(str(rules.relief_exit.reduce_ratio)) if rules.relief_exit else Decimal(0)

    for index, bar in enumerate(bars):
        price = Decimal(str(bar.open))
        close = Decimal(str(bar.close))
        change = _one_word_change(bar, previous_close)
        previous_close = close
        if position and pending_exit and bar.trade_date > position.entry_date and change > -limit_threshold:
            sell_shares = position.relief_shares if pending_exit == "relief_exit" else position.shares
            amount = price * sell_shares
            fees = _fees(amount, request, sell=True)
            proceeds = amount - fees
            cost = position.cost_per_share * sell_shares
            trades.append(BacktestTrade(
                trade_date=bar.trade_date, side="SELL", price=bar.open, shares=sell_shares,
                fees=float(fees), reason=pending_exit, entry_date=position.entry_date,
                entry_price=float(position.entry_price), pnl=float(proceeds - cost),
                return_pct=float((proceeds / cost - 1) * 100),
                hold_days=(bar.trade_date - position.entry_date).days,
            ))
            cash += proceeds
            position.shares -= sell_shares
            position.relief_shares = 0
            if position.shares == 0:
                position = None
            pending_exit = None
        elif position is None and pending_entry and change < limit_threshold:
            shares = _affordable_shares(cash, price, request)
            if shares:
                fees = _fees(price * shares, request)
                position = Position(
                    entry_date=bar.trade_date, entry_price=price, shares=shares,
                    cost_per_share=price + fees / shares, peak_price=price,
                    relief_shares=int((shares * reduce_ratio) // LOT_SIZE) * LOT_SIZE,
                )
                cash -= price * shares + fees
                trades.append(BacktestTrade(
                    trade_date=bar.trade_date, side="BUY", price=bar.open, shares=shares,
                    fees=float(fees), reason="entry", entry_date=bar.trade_date, entry_price=bar.open,
                ))

        shares = position.shares if position else 0
        equity_curve.append(EquityPoint(
            trade_date=bar.trade_date, equity=float(cash + close * shares),
            cash=float(cash), shares=shares,
        ))
        pending_entry = position is None and all(
            _entry_matches(rule, bars, index) for rule in rules.entry_rules
        )
        if position:
            position.peak_price = max(position.peak_price, Decimal(str(bar.high)))
            if pending_exit in (None, "relief_exit"):
                pending_exit = _exit_signal(position, close, rules, bars, index) or pending_exit

    metrics = _calculate_metrics(bars, equity_curve, trades, request.initial_capital)
    return metrics, equity_curve, trades
