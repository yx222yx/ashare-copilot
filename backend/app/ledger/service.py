from dataclasses import dataclass
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from decimal import Decimal
from heapq import merge
from math import isclose

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from app.guardrails.models import (
    LIVE_STATUSES, DeviationType, PlanDeviation, PortfolioSettings, Track, TradePlan, WatchlistItem, utc_now,
)
from app.guardrails.schemas import DeviationRead, PlanRead, as_utc
from app.guardrails.service import (
    GuardrailConflict, GuardrailNotFound, GuardrailService, GuardrailValidationError, guardrail_write,
)
from app.ledger.models import ExecutionSource, TradeExecution
from app.ledger.parser import hash_rows
from app.ledger.schemas import (
    ExecutionInput, ExecutionRead, Holding, ImportBatch, ImportResult, LedgerSummary, RemedyPlanInput, ReviewContext,
    TrackReview, TrackSummary,
)

DEFAULT_CAPITAL = 500_000.0
TRACKS: tuple[Track, ...] = ("A", "B")


@dataclass
class Position:
    shares: int = 0
    cost: float = 0.0
    name: str = ""

    @property
    def avg_cost(self) -> float:
        return self.cost / self.shares if self.shares else 0.0

    def apply(self, row: TradeExecution) -> float:
        self.name = row.name or self.name
        if row.side == "BUY":
            self.shares += row.quantity
            self.cost += row.price * row.quantity + row.fee + row.tax
            return 0.0
        matched = min(self.shares, row.quantity)
        cost_sold = self.avg_cost * matched
        self.shares -= matched
        self.cost = self.cost - cost_sold if self.shares else 0.0
        return row.price * matched - cost_sold - (row.fee + row.tax) * matched / row.quantity


def _event_key(event: TradeExecution | PlanDeviation) -> tuple[datetime, int, int]:
    if isinstance(event, PlanDeviation):
        return as_utc(event.occurred_at), 0, event.id
    return as_utc(event.executed_at), 1, event.id


def _move_position(positions: dict[tuple[str, Track], Position], switch: PlanDeviation) -> None:
    if switch.from_track is None or switch.to_track is None:
        return
    origin = positions.pop((switch.symbol, switch.from_track), None)
    if origin and origin.shares:
        destination = positions[switch.symbol, switch.to_track]
        destination.shares += origin.shares
        destination.cost += origin.cost
        destination.name = destination.name or origin.name


class LedgerService:
    def __init__(self, db: Session):
        self.db = db

    def _capital(self) -> float:
        settings = self.db.get(PortfolioSettings, 1)
        return settings.total_capital if settings else DEFAULT_CAPITAL

    def _watchlist(self, symbol: str) -> WatchlistItem | None:
        return self.db.scalar(select(WatchlistItem).where(WatchlistItem.symbol == symbol))

    def _live_plan(
        self, symbol: str, track: Track | None = None, locked_by: datetime | None = None,
    ) -> TradePlan | None:
        query = select(TradePlan).where(TradePlan.symbol == symbol, TradePlan.status.in_(LIVE_STATUSES))
        if track is not None:
            query = query.where(TradePlan.track == track)
        if locked_by is not None:
            query = query.where(or_(TradePlan.locked_at.is_(None), TradePlan.locked_at <= locked_by))
        return self.db.scalar(query.order_by((TradePlan.status == "ACTIVE").desc(), TradePlan.id.desc()))

    def _execution_history(self, symbol: str | None):
        query = select(TradeExecution).order_by(TradeExecution.executed_at, TradeExecution.id)
        if symbol is not None:
            query = query.where(TradeExecution.symbol == symbol)
        return self.db.scalars(query)

    def _deviation_history(self, symbol: str | None):
        query = select(PlanDeviation).order_by(PlanDeviation.occurred_at, PlanDeviation.id)
        if symbol is not None:
            query = query.where(PlanDeviation.symbol == symbol)
        return self.db.scalars(query)

    def _positions(self, symbol: str, at: datetime | None = None) -> dict[tuple[str, Track], Position]:
        positions = defaultdict(Position)
        switches = (row for row in self._deviation_history(symbol) if row.deviation_type == "TRACK_SWITCH")
        for event in merge(self._execution_history(symbol), switches, key=_event_key):
            if at is not None and _event_key(event)[0] > at:
                break
            if isinstance(event, PlanDeviation):
                _move_position(positions, event)
            else:
                positions[symbol, event.track or "A"].apply(event)
        return positions

    def _position(self, symbol: str, track: Track, at: datetime | None = None) -> Position:
        return self._positions(symbol, at).get((symbol, track), Position())

    def open_track(self, symbol: str) -> Track | None:
        return next((track for (_, track), position in self._positions(symbol).items() if position.shares), None)

    def _track_at(self, symbol: str, current_track: Track, at: datetime) -> Track:
        track = current_track
        for event in reversed(list(self._deviation_history(symbol))):
            if event.deviation_type == "TRACK_SWITCH" and as_utc(event.occurred_at) > at:
                if event.to_track == track and event.from_track is not None:
                    track = event.from_track
        return track

    def _holding(self, symbol: str, track: Track, position: Position) -> Holding | None:
        if not position.shares:
            return None
        plan = self._live_plan(symbol, track)
        if plan is not None and plan.status != "ACTIVE":
            plan = None
        return Holding(
            symbol=symbol, name=position.name, track=track, shares=position.shares,
            avg_cost=position.avg_cost, cost_value=position.cost, exposure_ratio=position.cost / self._capital(),
            plan_id=plan.id if plan else None, needs_remedy_plan=plan is None,
        )

    def list_executions(
        self, symbol: str | None = None, track: Track | None = None, limit: int = 100,
    ) -> list[TradeExecution]:
        query = select(TradeExecution).order_by(TradeExecution.executed_at.desc(), TradeExecution.id.desc())
        if symbol is not None:
            query = query.where(TradeExecution.symbol == symbol)
        if track is not None:
            query = query.where(TradeExecution.track == track)
        return list(self.db.scalars(query.limit(limit)))

    def _review_plan_rows(
        self, track: Track, executions: list[TradeExecution], holdings: list[Holding],
        deviations: list[PlanDeviation], since: datetime, symbol: str | None,
    ) -> list[PlanRead]:
        linked_ids = {
            row.plan_id for row in (*executions, *holdings, *deviations) if row.plan_id is not None
        }
        query = select(TradePlan).where(or_(
            TradePlan.id.in_(linked_ids),
            and_(TradePlan.track == track, TradePlan.status == "CLOSED", TradePlan.updated_at >= since),
        )).order_by(TradePlan.id)
        if symbol is not None:
            query = query.where(TradePlan.symbol == symbol)
        return [PlanRead.model_validate(plan) for plan in self.db.scalars(query)]

    def _report(self, symbol: str | None, since: datetime | None, track: Track | None):
        positions: dict[tuple[str, Track], Position] = defaultdict(Position)
        executions = defaultdict(list)
        deviations = defaultdict(list)
        pnl = defaultdict(float)
        unmatched = defaultdict(int)
        history = merge(self._execution_history(symbol), self._deviation_history(symbol), key=_event_key)
        for row in history:
            if isinstance(row, PlanDeviation):
                if row.deviation_type == "TRACK_SWITCH":
                    _move_position(positions, row)
                if since is None or as_utc(row.occurred_at) >= since:
                    deviations[row.to_track or row.from_track or "A"].append(row)
                continue
            row_track = row.track or "A"
            position = positions[row.symbol, row_track]
            missing = max(row.quantity - position.shares, 0) if row.side == "SELL" else 0
            realized = position.apply(row)
            if since is None or as_utc(row.executed_at) >= since:
                pnl[row_track] += realized
                unmatched[row_track] += missing
                if since is not None:
                    executions[row_track].append(row)
        capital = self._capital()
        summaries = {}
        for current_track in (TRACKS if track is None else (track,)):
            holdings = [
                self._holding(ticker, current_track, position)
                for (ticker, position_track), position in sorted(positions.items())
                if position_track == current_track and position.shares
            ]
            cost = sum(holding.cost_value for holding in holdings)
            fields = dict(
                holdings=holdings, cost_value=cost, exposure_ratio=cost / capital,
                realized_pnl=pnl[current_track], unmatched_sell_shares=unmatched[current_track],
                deviation_counts=Counter(row.deviation_type for row in deviations[current_track]),
            )
            if since is None:
                summaries[current_track] = TrackSummary(**fields)
            else:
                trades = executions[current_track]
                timeline = deviations[current_track]
                summaries[current_track] = TrackReview(
                    **fields, executions=[ExecutionRead.model_validate(row) for row in trades],
                    plans=self._review_plan_rows(current_track, trades, holdings, timeline, since, symbol),
                    deviations=[DeviationRead.model_validate(row) for row in timeline],
                )
        return capital, summaries

    def get_summary(self) -> LedgerSummary:
        capital, tracks = self._report(None, None, None)
        return LedgerSummary(total_capital=capital, tracks=tracks)

    def get_review_context(
        self, days: int = 30, track: Track | None = None, symbol: str | None = None,
    ) -> ReviewContext:
        capital, tracks = self._report(symbol, utc_now() - timedelta(days=days), track)
        return ReviewContext(days=days, total_capital=capital, tracks=tracks)

    def record_execution(self, data: ExecutionInput) -> dict:
        with guardrail_write(self.db):
            row, holding = self._record(data)
            return {"execution": ExecutionRead.model_validate(row), "holding": holding}

    def _existing_hashes(self, batch: ImportBatch) -> set[str]:
        hashes = list({row.import_hash for row in batch.rows})
        existing = set()
        for offset in range(0, len(hashes), 500):
            existing.update(self.db.scalars(select(TradeExecution.import_hash).where(
                TradeExecution.import_hash.in_(hashes[offset:offset + 500]),
            )))
        return existing

    def preview_import(self, batch: ImportBatch) -> ImportBatch:
        existing = self._existing_hashes(batch)
        for row in batch.rows:
            row.duplicate = row.import_hash in existing
        return batch

    def commit_import(self, batch: ImportBatch) -> ImportResult:
        hash_rows(batch.rows)
        with guardrail_write(self.db):
            seen = self._existing_hashes(batch)
            imported = 0
            for row in sorted(batch.rows, key=lambda trade: trade.executed_at):
                if row.import_hash not in seen:
                    self._record(row, source="BROKER_IMPORT", import_hash=row.import_hash)
                    seen.add(row.import_hash)
                    imported += 1
            summary = self.get_summary()
            return ImportResult(
                imported_count=imported, duplicate_count=len(batch.rows) - imported,
                skipped_count=len(batch.skipped_rows), skipped_rows=batch.skipped_rows,
                summary=summary, needs_remedy_plan=sorted({
                    holding.symbol for track in summary.tracks.values()
                    for holding in track.holdings if holding.needs_remedy_plan
                }),
            )

    def create_remedy_plan(self, data: RemedyPlanInput) -> dict:
        with guardrail_write(self.db):
            item = self._watchlist(data.symbol)
            track = data.track or (item.track if item else "A")
            position = self._position(data.symbol, track)
            if not position.shares:
                raise GuardrailConflict("A Remedy Plan requires an open holding")
            active_plan = self._live_plan(data.symbol)
            if active_plan is not None and active_plan.status == "ACTIVE":
                raise GuardrailConflict("An Active Trade Plan already exists for this symbol")
            plan = TradePlan(
                **data.model_dump(exclude={"track"}), name=position.name, track=track,
                status="ACTIVE", is_remedy=True, locked_at=utc_now(),
                planned_position_ratio=min(position.cost / self._capital(), 1.0), first_tranche_ratio=0.0,
            )
            self.db.add(plan)
            self.db.flush()
            ratios = self.db.scalars(select(TradePlan.planned_position_ratio).where(
                TradePlan.track == track, TradePlan.status == "ACTIVE",
            ))
            allocated = sum(Decimal(str(ratio)) for ratio in ratios)
            cap = GuardrailService(self.db).track_cap(track)
            if allocated > Decimal(str(cap)):
                self.db.add(PlanDeviation(
                    symbol=plan.symbol, plan_id=plan.id, deviation_type="OVER_ALLOCATED", to_track=track,
                    reason="Remedy Plan activation exceeded the track quota",
                    occurred_at=plan.locked_at,
                    details_json={"allocated_ratio": float(allocated), "track_max_ratio": cap},
                ))
            return {"plan": PlanRead.model_validate(plan), "holding": self._holding(data.symbol, track, position)}

    def _deviation(self, row: TradeExecution, kind: DeviationType, reason: str, **details) -> None:
        self.db.add(PlanDeviation(
            symbol=row.symbol, plan_id=row.plan_id, deviation_type=kind, to_track=row.track,
            reason=reason, occurred_at=row.executed_at, details_json={"execution_id": row.id, **details},
        ))

    def _check_left_trial(self, row: TradeExecution, plan: TradePlan, unlocked: bool) -> None:
        rule = plan.rule_spec_json
        if not plan.is_left_trial or unlocked or (
            isinstance(rule, dict) and rule.get("right_side_unlocked") is True
        ):
            return
        bought = self.db.scalar(select(func.sum(TradeExecution.price * TradeExecution.quantity)).where(
            TradeExecution.plan_id == plan.id, TradeExecution.side == "BUY",
            TradeExecution.executed_at <= row.executed_at,
        ))
        ratio = bought / self._capital()
        if ratio > plan.first_tranche_ratio and not isclose(ratio, plan.first_tranche_ratio):
            self._deviation(
                row, "OVERSIZED_LEFT_TRIAL", "Cumulative buys exceeded the Left-Side Trial first tranche",
                bought_ratio=ratio, first_tranche_ratio=plan.first_tranche_ratio,
            )

    @staticmethod
    def _is_core_or_stop_exit(row: TradeExecution, plan: TradePlan) -> bool:
        return row.exit_reason in ("CORE_EXIT", "STOP_LOSS") or (
            plan.stop_loss_price is not None and row.price <= plan.stop_loss_price
        )

    def _check_relief_exit(self, row: TradeExecution, plan: TradePlan, before: Position) -> None:
        if not before.shares or not plan.relief_exit_ratio or self._is_core_or_stop_exit(row, plan):
            return

        initial_bought_shares = sold_shares = 0
        has_exit = False
        executions = self.db.scalars(select(TradeExecution).where(
            TradeExecution.plan_id == plan.id,
        ).order_by(TradeExecution.executed_at, TradeExecution.id))
        for execution in executions:
            if execution.side == "BUY":
                if not has_exit:
                    initial_bought_shares += execution.quantity
            elif initial_bought_shares:
                has_exit = True
                if not self._is_core_or_stop_exit(execution, plan):
                    sold_shares += execution.quantity

        sold_ratio = sold_shares / initial_bought_shares if initial_bought_shares else 0.0
        if row.exit_reason == "OVERRIDE" or sold_ratio > plan.relief_exit_ratio:
            self._deviation(
                row, "EARLY_BREAKEVEN_EXIT",
                "Sale overrode the planned exit rules" if row.exit_reason == "OVERRIDE"
                else "Cumulative sales exceeded the planned Two-Stage Exit relief reduction",
                sold_ratio=sold_ratio, relief_exit_ratio=plan.relief_exit_ratio, avg_cost=before.avg_cost,
            )

    def _record(
        self, data: ExecutionInput, source: ExecutionSource = "MANUAL", import_hash: str | None = None,
    ) -> tuple[TradeExecution, Holding | None]:
        item = self._watchlist(data.symbol)
        open_track = self.open_track(data.symbol)
        if data.plan_id is None:
            plan = self._live_plan(
                data.symbol, open_track, locked_by=data.executed_at if data.side == "BUY" else None,
            )
        else:
            plan = self.db.get(TradePlan, data.plan_id)
            if plan is None:
                raise GuardrailNotFound("Trade Plan not found")
            if plan.symbol != data.symbol:
                raise GuardrailValidationError("Trade Plan must match the execution symbol")
            if plan.status == "DRAFT":
                raise GuardrailValidationError("An execution cannot be linked to a Strategy Draft")
            if open_track is not None and plan.track != open_track:
                raise GuardrailConflict("Trade Plan must match the open holding's track")
            if data.side == "BUY" and plan.status in LIVE_STATUSES and plan.locked_at is not None:
                if data.executed_at < as_utc(plan.locked_at):
                    plan = None
        live_plan = plan if plan and plan.status in LIVE_STATUSES else None
        current_track = open_track or (live_plan.track if live_plan else None) or (
            item.track if item else data.track
        ) or "A"
        track = self._track_at(data.symbol, current_track, data.executed_at)
        before = self._position(data.symbol, track, data.executed_at) if data.side == "SELL" else Position()

        row = TradeExecution(
            **data.model_dump(include={"symbol", "side", "price", "quantity", "fee", "tax", "executed_at", "notes"}),
            name=data.name or (plan.name if plan else item.name if item else data.symbol),
            track=track, plan_id=plan.id if plan else None, source=source, import_hash=import_hash,
            exit_reason=data.exit_reason,
        )
        self.db.add(row)
        self.db.flush()
        after = self._position(row.symbol, current_track)

        if row.side == "BUY":
            if item is None:
                item = WatchlistItem(symbol=row.symbol, name=row.name, track=current_track)
                self.db.add(item)
            if item.track == current_track and after.shares:
                item.stage = "HOLDING"
            if live_plan is None:
                self._deviation(row, "UNPLANNED_BUY", "Buy recorded without a Locked or Active Trade Plan")
            else:
                # A backfilled buy may already have been fully sold by a recorded execution.
                live_plan.status = "ACTIVE" if after.shares else "CLOSED"
                self._check_left_trial(row, live_plan, data.right_side_unlocked)
        else:
            if live_plan and live_plan.status == "ACTIVE":
                self._check_relief_exit(row, live_plan, before)
                if before.shares and not after.shares:
                    live_plan.status = "CLOSED"
            if before.shares and not after.shares and item and item.track == current_track and item.stage == "HOLDING":
                item.stage = "OBSERVATION"
        return row, self._holding(row.symbol, current_track, after)
