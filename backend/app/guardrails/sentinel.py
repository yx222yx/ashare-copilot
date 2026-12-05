import logging
from collections.abc import Callable, Sequence
from datetime import date, datetime, timedelta
from decimal import Decimal
from statistics import fmean

from apscheduler.job import Job
from apscheduler.schedulers.base import BaseScheduler
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.guardrails.models import (
    LIVE_STATUSES, MARKET_TIMEZONE, AlertEvent, GuidanceState, Severity, TradePlan, utc_now,
)
from app.guardrails.schemas import Guidance, PlanRead, as_utc
from app.guardrails.service import GuardrailService, guardrail_write
from app.providers.base import DailyBar, MarketDataProvider, StockQuote, UpstreamError
from app.providers.cache_service import MarketCache

logger = logging.getLogger(__name__)
BAR_COUNT = 21  # Twenty completed closes even when the provider includes today's partial bar.

SIGNAL_SEVERITIES: dict[GuidanceState, Severity] = {
    "IN_ENTRY_ZONE": "INFO",
    "TRIGGER_RELIEF_REDUCE": "INFO",
    "TRIGGER_TRAILING_STOP": "WARN",
    "TRIGGER_STOP_LOSS": "CRITICAL",
}


def trading_date(quote: StockQuote) -> date:
    return as_utc(quote.as_of).astimezone(MARKET_TIMEZONE).date()


def market_snapshot(market_cache: MarketCache, symbol: str) -> tuple[StockQuote, list[DailyBar]]:
    quote = market_cache.quote(symbol, refresh=False)
    if quote.status == "STALE":
        raise UpstreamError(f"Latest quote unavailable for {symbol}")
    try:
        bars = market_cache.bars(symbol, days=BAR_COUNT, refresh=False).data
    except UpstreamError:
        logger.warning("Sentinel daily bars unavailable for %s", symbol)
        bars = []
    return quote.data, bars


class SignalSentinel:
    def __init__(self, cooldown: timedelta = timedelta(minutes=5)):
        self.cooldown = cooldown

    @staticmethod
    def evaluate(quote: StockQuote, bars: Sequence[DailyBar], plan: TradePlan | PlanRead) -> Guidance:
        """Evaluate a live plan without mutating it or writing any alert."""
        if plan.status not in LIVE_STATUSES or quote.symbol != plan.symbol:
            raise ValueError("Guidance requires a live plan and a quote for its symbol")
        quote_date = trading_date(quote)
        completed = sorted(
            (bar for bar in bars if bar.symbol == quote.symbol and bar.trade_date < quote_date),
            key=lambda bar: bar.trade_date,
        )
        ma5, ma10, ma20 = (
            fmean(bar.close for bar in completed[-days:]) if len(completed) >= days else None
            for days in (5, 10, 20)
        )
        baseline_volume = fmean(bar.volume for bar in completed[-5:]) if len(completed) >= 5 else 0
        volume_ratio = quote.volume / baseline_volume if quote.volume is not None and baseline_volume > 0 else None
        peak = plan.peak_price_seen
        if plan.status == "ACTIVE":
            peak = quote.price if peak is None else max(quote.price, peak)
        state, message = SignalSentinel._guidance_state(quote.price, plan, peak)
        return Guidance(
            symbol=plan.symbol, plan_id=plan.id, guidance_state=state, message=message,
            price=quote.price, as_of=quote.as_of, ma5=ma5, ma10=ma10, ma20=ma20,
            vol_ratio_5=volume_ratio, peak_price_seen=peak,
        )

    @staticmethod
    def _guidance_state(price: float, plan: TradePlan | PlanRead, peak: float | None) -> tuple[GuidanceState, str]:
        if plan.status == "LOCKED":
            low, high = plan.entry_low, plan.entry_high
            if (low is not None or high is not None) and (low is None or low <= price) and (high is None or price <= high):
                message = "Price reached the planned entry zone."
                if plan.is_left_trial:
                    message += f" Left-Side Trial first tranche cap is {plan.first_tranche_ratio:.2%} of portfolio capital."
                return "IN_ENTRY_ZONE", message
            return "WAIT_ENTRY", "Waiting for the planned entry zone."

        if plan.stop_loss_price is not None and price <= plan.stop_loss_price:
            return "TRIGGER_STOP_LOSS", "Price reached the Locked Plan stop-loss."
        if peak is not None and plan.trailing_drawdown_pct is not None:
            threshold = Decimal(str(peak)) * (1 - Decimal(str(plan.trailing_drawdown_pct)) / 100)
            if Decimal(str(price)) <= threshold:
                return "TRIGGER_TRAILING_STOP", "The core position reached its trailing drawdown threshold."
        if plan.relief_exit_price is not None and plan.relief_exit_ratio is not None and price >= plan.relief_exit_price:
            return "TRIGGER_RELIEF_REDUCE", (
                f"Relief target reached for {plan.relief_exit_ratio:.2%} of the position. "
                "The core position remains subject to its exit rule."
            )
        return "HOLD_PLAN_INTACT", "Continue holding under the Locked Plan."

    def scan_all(
        self, db: Session, market_cache: MarketCache, *, now: datetime | None = None,
    ) -> list[AlertEvent]:
        symbols = list(db.scalars(
            select(TradePlan.symbol).where(TradePlan.status.in_(LIVE_STATUSES))
            .distinct().order_by(TradePlan.symbol)
        ))
        db.rollback()
        alerts = []
        service = GuardrailService(db)
        for symbol in symbols:
            try:
                quote, bars = market_snapshot(market_cache, symbol)
            except UpstreamError:
                logger.warning("Sentinel quote unavailable for %s", symbol)
                continue
            scanned_at = as_utc(now) if now is not None else utc_now()
            signal_date = trading_date(quote)
            # MarketCache can commit or roll back. Keep its calls outside the guardrail write.
            with guardrail_write(db):
                for plan in service.live_plans(symbol):
                    guidance = self.evaluate(quote, bars, plan)
                    if plan.status == "ACTIVE":
                        plan.peak_price_seen = guidance.peak_price_seen
                    alert = self._record_signal(db, guidance, signal_date, scanned_at)
                    if alert is not None:
                        alerts.append(alert)
        return alerts

    def _record_signal(
        self, db: Session, guidance: Guidance, signal_date: date, now: datetime,
    ) -> AlertEvent | None:
        severity = SIGNAL_SEVERITIES.get(guidance.guidance_state)
        if severity is None:
            return None
        recent = db.scalar(select(AlertEvent.id).where(
            AlertEvent.symbol == guidance.symbol,
            AlertEvent.signal_type == guidance.guidance_state,
            AlertEvent.signal_date == signal_date,
            AlertEvent.created_at > now - self.cooldown,
        ).limit(1))
        if recent is not None:
            return None
        alert = AlertEvent(
            symbol=guidance.symbol, plan_id=guidance.plan_id,
            signal_type=guidance.guidance_state, severity=severity, message=guidance.message,
            trigger_price=guidance.price, guidance_state=guidance.guidance_state,
            signal_date=signal_date, created_at=now,
        )
        db.add(alert)
        return alert


def configure_sentinel_scheduler(
    scheduler: BaseScheduler, session_factory: Callable[[], Session],
    provider: MarketDataProvider, *, sentinel: SignalSentinel | None = None,
) -> Job:
    """Register a single interval job. The application owns the scheduler lifecycle."""
    sentinel = sentinel or SignalSentinel()
    job_id = "guardrails-sentinel"
    with session_factory() as db:
        interval = GuardrailService(db).get_settings().poll_interval_seconds

    def scan() -> None:
        nonlocal interval
        with session_factory() as db:
            configured_interval = GuardrailService(db).get_settings().poll_interval_seconds
            if configured_interval != interval:
                scheduler.reschedule_job(job_id, trigger="interval", seconds=configured_interval)
                interval = configured_interval
            sentinel.scan_all(db, MarketCache(db, provider, quote_ttl=interval))

    return scheduler.add_job(
        scan, trigger="interval", seconds=interval, id=job_id,
        replace_existing=True, coalesce=True, max_instances=1,
    )
