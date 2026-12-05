from dataclasses import dataclass
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from decimal import Decimal
from heapq import merge
from math import isclose

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from app.guardrails.models import (
    LIVE_STATUSES, DeviationType, PlanDeviation, PlanDeviationCorrection, PlanRevision, PortfolioSettings, Track,
    TradePlan, WatchlistItem, utc_now,
)
from app.guardrails.schemas import DeviationRead, PlanRead, as_utc
from app.guardrails.service import (
    GuardrailConflict, GuardrailNotFound, GuardrailService, GuardrailValidationError, guardrail_write,
)
from app.ledger.models import ExecutionSource, TradeExecution
from app.ledger.parser import hash_rows
from app.ledger.schemas import (
    ExecutionInput, ExecutionRead, ExecutionUpdate, Holding, ImportBatch, ImportResult, LedgerSummary,
    RemedyPlanInput, ReviewContext, TrackReview, TrackSummary,
)

DEFAULT_CAPITAL = 500_000.0
DEFAULT_DELETE_REASON = "误录成交撤销"
LEGACY_STOP_PLACEHOLDER = "历史存量持仓初始化（待补充止损条件）"
TRACKS: tuple[Track, ...] = ("A", "B")


def _buy_cost(row: TradeExecution) -> float:
    return row.price * row.quantity + row.fee + row.tax


def _has_stop_loss(plan: TradePlan) -> bool:
    return plan.stop_loss_price is not None or (plan.logic_stop_text or "").strip() not in ("", LEGACY_STOP_PLACEHOLDER)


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
            self.cost += _buy_cost(row)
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
        query = select(TradeExecution).where(TradeExecution.deleted_at.is_(None)).order_by(
            TradeExecution.executed_at, TradeExecution.id,
        )
        if symbol is not None:
            query = query.where(TradeExecution.symbol == symbol)
        return self.db.scalars(query)

    def _deviation_history(self, symbol: str | None):
        query = select(PlanDeviation).where(
            PlanDeviation.id.not_in(select(PlanDeviationCorrection.deviation_id)),
        ).order_by(PlanDeviation.occurred_at, PlanDeviation.id)
        if symbol is not None:
            query = query.where(PlanDeviation.symbol == symbol)
        return self.db.scalars(query)

    def _positions(
        self, symbol: str, at: datetime | None = None, *, before: TradeExecution | None = None,
    ) -> dict[tuple[str, Track], Position]:
        positions = defaultdict(Position)
        switches = (row for row in self._deviation_history(symbol) if row.deviation_type == "TRACK_SWITCH")
        before_key = _event_key(before) if before is not None else None
        for event in merge(self._execution_history(symbol), switches, key=_event_key):
            key = _event_key(event)
            if (at is not None and key[0] > at) or (before_key is not None and key >= before_key):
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
            plan_id=plan.id if plan else None, needs_remedy_plan=plan is None or not _has_stop_loss(plan),
        )

    def list_executions(
        self, symbol: str | None = None, track: Track | None = None, limit: int = 100,
    ) -> list[TradeExecution]:
        query = select(TradeExecution).where(TradeExecution.deleted_at.is_(None)).order_by(
            TradeExecution.executed_at.desc(), TradeExecution.id.desc(),
        )
        if symbol is not None:
            query = query.where(TradeExecution.symbol == symbol)
        if track is not None:
            query = query.where(TradeExecution.track == track)
        return list(self.db.scalars(query.limit(limit)))

    def _review_plan_rows(
        self, track: Track, executions: list[TradeExecution], holdings: list[Holding],
        deviations: list[PlanDeviation], since: datetime, symbol: str | None, end: datetime | None,
    ) -> list[PlanRead]:
        linked_ids = {
            row.plan_id for row in (*executions, *holdings, *deviations) if row.plan_id is not None
        }
        recently_closed = and_(TradePlan.track == track, TradePlan.status == "CLOSED", TradePlan.updated_at >= since)
        if end is not None:
            recently_closed = and_(recently_closed, TradePlan.updated_at < end)
        query = select(TradePlan).where(or_(TradePlan.id.in_(linked_ids), recently_closed)).order_by(TradePlan.id)
        if symbol is not None:
            query = query.where(TradePlan.symbol == symbol)
        return [PlanRead.model_validate(plan) for plan in self.db.scalars(query)]

    def _report(self, symbol: str | None, since: datetime | None, track: Track | None, end: datetime | None = None):
        positions: dict[tuple[str, Track], Position] = defaultdict(Position)
        executions = defaultdict(list)
        deviations = defaultdict(list)
        pnl = defaultdict(float)
        unmatched = defaultdict(int)
        history = merge(self._execution_history(symbol), self._deviation_history(symbol), key=_event_key)
        for row in history:
            if end is not None and _event_key(row)[0] >= end:
                break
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
                    plans=self._review_plan_rows(current_track, trades, holdings, timeline, since, symbol, end),
                    deviations=[DeviationRead.model_validate(row) for row in timeline],
                )
        return capital, summaries

    def get_summary(self) -> LedgerSummary:
        capital, tracks = self._report(None, None, None)
        return LedgerSummary(total_capital=capital, tracks=tracks)

    def get_review_context(
        self, days: int = 30, track: Track | None = None, symbol: str | None = None, *, end: datetime | None = None,
    ) -> ReviewContext:
        end = as_utc(end) if end is not None else None
        capital, tracks = self._report(symbol, (end or utc_now()) - timedelta(days=days), track, end)
        return ReviewContext(days=days, total_capital=capital, tracks=tracks)

    def record_execution(self, data: ExecutionInput) -> dict:
        with guardrail_write(self.db):
            row, holding = self._record(data)
            return {"execution": ExecutionRead.model_validate(row), "holding": holding}

    def _execution(self, execution_id: int) -> TradeExecution:
        row = self.db.get(TradeExecution, execution_id, populate_existing=True)
        if row is None or row.deleted_at is not None:
            raise GuardrailNotFound("Trade Execution not found")
        return row

    def _correct_execution_deviations(
        self, row: TradeExecution, reason: str, kind: DeviationType | None = None,
    ) -> None:
        for deviation in self._deviation_history(row.symbol):
            details = deviation.details_json
            if (kind is None or deviation.deviation_type == kind) and (
                isinstance(details, dict) and details.get("execution_id") == row.id
            ):
                self.db.add(PlanDeviationCorrection(deviation_id=deviation.id, reason=reason))

    def _sync_watchlist_stage(self, symbol: str, positions: dict[tuple[str, Track], Position]) -> None:
        item = self._watchlist(symbol)
        if item is not None:
            if positions.get((symbol, item.track), Position()).shares:
                item.stage = "HOLDING"
            elif item.stage == "HOLDING":
                item.stage = "OBSERVATION"

    def _sync_plan_statuses(
        self, symbol: str, positions: dict[tuple[str, Track], Position], plan_ids: set[int],
    ) -> None:
        live_plan = self._live_plan(symbol)
        plans = self.db.scalars(select(TradePlan).where(
            TradePlan.symbol == symbol, or_(TradePlan.id.in_(plan_ids), TradePlan.status == "ACTIVE"),
            TradePlan.id.not_in(select(PlanRevision.replaced_plan_id)),
        ).order_by(TradePlan.id.desc())).all()
        for plan in plans:
            shares = positions.get((symbol, plan.track), Position()).shares
            if shares and plan.status not in ("LOCKED", "CLOSED"):
                continue
            if not shares and plan.status != "ACTIVE":
                continue
            if plan.status == "CLOSED" and live_plan is not None:
                continue
            has_buy = self.db.scalar(select(select(TradeExecution.id).where(
                TradeExecution.plan_id == plan.id, TradeExecution.side == "BUY", TradeExecution.deleted_at.is_(None),
            ).exists()))
            if shares and (plan.status == "CLOSED" or has_buy):
                plan.status = "ACTIVE"
                live_plan = plan
            elif not shares:
                plan.status = "CLOSED" if has_buy or plan.is_remedy else "LOCKED"

    def update_execution(self, execution_id: int, data: ExecutionUpdate) -> dict:
        with guardrail_write(self.db):
            row = self._execution(execution_id)
            old_plan_id = row.plan_id
            old_track = row.track or "A"
            original_buy = (row.plan_id, row.quantity, row.price)
            correction_reason = data.correction_reason.strip()
            plan = None
            if data.plan_id is not None:
                plan = self.db.get(TradePlan, data.plan_id, populate_existing=True)
                if plan is None:
                    raise GuardrailNotFound("Trade Plan not found")
                if plan.symbol != row.symbol:
                    raise GuardrailValidationError("Trade Plan must match the execution symbol")
                if plan.status == "DRAFT":
                    raise GuardrailValidationError("An execution cannot be linked to a Strategy Draft")

            check_track = data.track is not None or plan is not None
            open_track = self.open_track(row.symbol) if check_track else None
            execution_track = (self._track_at(row.symbol, plan.track, as_utc(row.executed_at)) if plan is not None
                               else data.track or old_track)
            if execution_track != old_track:
                prior_positions = self._positions(row.symbol, before=row)
                if any(track != execution_track and position.shares for (_, track), position in prior_positions.items()):
                    raise GuardrailConflict("Execution correction conflicts with the holding's track at execution time")
            changes = data.model_dump(
                include={"name", "price", "quantity", "fee", "tax", "notes"}, exclude_none=True,
            )
            for field, value in changes.items():
                setattr(row, field, value)
            if plan is not None:
                row.plan_id = plan.id
            if check_track:
                row.track = execution_track

            self.db.flush()
            positions = self._positions(row.symbol)
            open_tracks = {track for (_, track), position in positions.items() if position.shares}
            if len(open_tracks) > 1 or (
                execution_track != old_track and open_tracks != ({open_track} if open_track else set())
            ) or (
                plan is None and execution_track != old_track and open_track is not None
                and execution_track != self._track_at(row.symbol, open_track, as_utc(row.executed_at))
            ) or (plan is not None and open_track is not None and plan.track != open_track):
                raise GuardrailConflict("Execution correction conflicts with the open holding's track. Use a track switch.")

            track = next(iter(open_tracks), execution_track)
            position = positions.get((row.symbol, track), Position())

            if plan is None and data.convert_to_planned and row.side == "BUY":
                if row.plan_id is None:
                    cost = position.cost or _buy_cost(row)
                    plan = self._live_plan(row.symbol, track)
                    if plan is None:
                        if position.shares and self._live_plan(row.symbol) is not None:
                            raise GuardrailConflict("Use the explicit track switch to change the symbol's track")
                        plan = self._initialize_holding_plan(
                            row, track, cost, open_shares=position.shares,
                            stop_loss_price=data.init_stop_loss_price, logic_stop_text=data.init_logic_stop_text,
                            thesis="成交更正为计划内",
                        )
                    elif plan.is_remedy:
                        plan.is_remedy = False
                        plan.planned_position_ratio = plan.first_tranche_ratio = self._holding_ratio(cost)
                    row.plan_id = plan.id
            if row.plan_id is not None and (plan is not None or data.convert_to_planned):
                self._correct_execution_deviations(row, correction_reason, "UNPLANNED_BUY")

            plan_ids = {plan_id for plan_id in (old_plan_id, row.plan_id) if plan_id is not None}
            self.db.flush()
            if row.side == "BUY" and original_buy != (row.plan_id, row.quantity, row.price):
                self._recheck_left_trials(row, plan_ids, correction_reason)
            self._sync_plan_statuses(row.symbol, positions, plan_ids)
            self._sync_watchlist_stage(row.symbol, positions)
            self.db.flush()
            return {
                "execution": ExecutionRead.model_validate(row),
                "holding": self._holding(row.symbol, track, position),
            }

    def delete_execution(self, execution_id: int, reason: str = DEFAULT_DELETE_REASON) -> None:
        with guardrail_write(self.db):
            row = self._execution(execution_id)
            row.deleted_at = utc_now()
            row.import_hash = None  # A withdrawn imported fill can be imported again with a new ID.
            self.db.flush()
            correction_reason = reason.strip() or DEFAULT_DELETE_REASON
            self._correct_execution_deviations(row, correction_reason)
            plan_ids = {row.plan_id} if row.plan_id is not None else set()
            self.db.flush()
            if row.side == "BUY":
                self._recheck_left_trials(row, plan_ids, correction_reason)
            positions = self._positions(row.symbol)
            self._sync_plan_statuses(row.symbol, positions, plan_ids)
            self._sync_watchlist_stage(row.symbol, positions)

    def _existing_hashes(self, batch: ImportBatch) -> set[str]:
        hashes = list({row.import_hash for row in batch.rows})
        existing = set()
        for offset in range(0, len(hashes), 500):
            existing.update(self.db.scalars(select(TradeExecution.import_hash).where(
                TradeExecution.import_hash.in_(hashes[offset:offset + 500]),
                TradeExecution.deleted_at.is_(None),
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
            live_plan = self._live_plan(data.symbol)
            if live_plan is not None and live_plan.track != track:
                raise GuardrailConflict("Use the explicit track switch to change the symbol's track")
            if live_plan is not None and live_plan.status == "ACTIVE":
                if _has_stop_loss(live_plan):
                    raise GuardrailConflict("An Active Trade Plan already exists for this symbol")
                live_plan.stop_loss_price = data.stop_loss_price
                live_plan.logic_stop_text = data.logic_stop_text.strip()
                live_plan.core_exit_rule_text = data.core_exit_rule_text
                self.db.flush()
                return {"plan": PlanRead.model_validate(live_plan), "holding": self._holding(data.symbol, track, position)}
            plan = TradePlan(
                **data.model_dump(exclude={"track"}), name=position.name, track=track,
                status="ACTIVE", is_remedy=True, locked_at=utc_now(),
                planned_position_ratio=min(position.cost / self._capital(), 1.0), first_tranche_ratio=0.0,
            )
            self.db.add(plan)
            self.db.flush()
            if live_plan is not None:
                live_plan.status = "CLOSED"
                self.db.add(PlanRevision(
                    replaced_plan_id=live_plan.id, replacement_plan_id=plan.id,
                    reason="Remedy Plan created for an open holding",
                ))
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

    def _holding_ratio(self, cost: float) -> float:
        return min(max(cost / self._capital(), 0.01), 1.0)

    def _initialize_holding_plan(
        self, row: TradeExecution, track: Track, cost: float, *, open_shares: int, stop_loss_price: float | None = None,
        logic_stop_text: str = "", core_exit_rule_text: str = "", thesis: str = "",
    ) -> TradePlan:
        ratio = self._holding_ratio(cost)
        plan = TradePlan(
            symbol=row.symbol, name=(row.name or "").strip() or row.symbol, track=track,
            status="ACTIVE" if open_shares else "CLOSED", is_remedy=False,
            locked_at=row.executed_at, planned_position_ratio=ratio, first_tranche_ratio=ratio,
            stop_loss_price=stop_loss_price, source="manual",
            logic_stop_text=logic_stop_text.strip(),
            core_exit_rule_text=core_exit_rule_text.strip() or "跌破 20 日均线或主线逻辑破坏离场",
            thesis=thesis.strip() or "历史存量持仓初始化",
        )
        # The plan represents a fill that already occurred, even when the track is over quota.
        self.db.add(plan)
        self.db.flush()
        return plan

    @staticmethod
    def _left_trial_applies(row: TradeExecution, plan: TradePlan) -> bool:
        rule = plan.rule_spec_json
        return plan.is_left_trial and not row.right_side_unlocked and not (
            isinstance(rule, dict) and rule.get("right_side_unlocked") is True
        )

    def _log_left_trial(self, row: TradeExecution, details: dict) -> None:
        self._deviation(row, "OVERSIZED_LEFT_TRIAL", "Cumulative buys exceeded the Left-Side Trial first tranche", **details)

    def _left_trial_details(self, row: TradeExecution, plan: TradePlan, bought: float, capital: float) -> dict | None:
        ratio = bought / capital
        if (self._left_trial_applies(row, plan) and ratio > plan.first_tranche_ratio
                and not isclose(ratio, plan.first_tranche_ratio)):
            return {"bought_ratio": ratio, "first_tranche_ratio": plan.first_tranche_ratio}
        return None

    def _check_left_trial(self, row: TradeExecution, plan: TradePlan) -> None:
        if not self._left_trial_applies(row, plan):
            return
        bought = self.db.scalar(select(func.sum(TradeExecution.price * TradeExecution.quantity)).where(
            TradeExecution.plan_id == plan.id, TradeExecution.side == "BUY", TradeExecution.deleted_at.is_(None),
            or_(TradeExecution.executed_at < row.executed_at,
                and_(TradeExecution.executed_at == row.executed_at, TradeExecution.id <= row.id)),
        ))
        details = self._left_trial_details(row, plan, bought, self._capital())
        if details is not None:
            self._log_left_trial(row, details)

    def _recheck_left_trials(self, changed: TradeExecution, plan_ids: set[int], reason: str) -> None:
        if not plan_ids:
            return
        existing = defaultdict(list)
        for deviation in self._deviation_history(changed.symbol):
            if deviation.deviation_type == "OVERSIZED_LEFT_TRIAL" and isinstance(deviation.details_json, dict):
                existing[deviation.details_json.get("execution_id")].append(deviation)

        capital = self._capital()
        bought = defaultdict(float)
        buys = [row for row in self._execution_history(changed.symbol) if row.side == "BUY" and row.plan_id in plan_ids]
        for row in buys:
            bought[row.plan_id] += row.price * row.quantity
            if _event_key(row) < _event_key(changed):
                continue
            plan = self.db.get(TradePlan, row.plan_id)
            details = self._left_trial_details(row, plan, bought[row.plan_id], capital)
            recorded = existing[row.id]
            matching = next((deviation for deviation in recorded if deviation.plan_id == row.plan_id
                             and deviation.details_json == {"execution_id": row.id, **(details or {})}), None)
            for deviation in recorded:
                if deviation is not matching:
                    self.db.add(PlanDeviationCorrection(deviation_id=deviation.id, reason=reason))
            if details is not None and matching is None:
                self._log_left_trial(row, details)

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
            TradeExecution.plan_id == plan.id, TradeExecution.deleted_at.is_(None),
        ).order_by(TradeExecution.executed_at, TradeExecution.id)).all()
        if executions and self.db.scalar(select(select(PlanRevision.replaced_plan_id).where(
            PlanRevision.replacement_plan_id == plan.id,
        ).exists())):
            # The replacement monitors the carried shares while earlier fills retain their original plan IDs.
            first = executions[0]
            positions = self._positions(row.symbol, before=first)
            initial_bought_shares = positions.get((row.symbol, first.track or "A"), Position()).shares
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
        legacy_buy = data.side == "BUY" and data.legacy_holding
        if data.plan_id is None:
            lookup_track = open_track
            if legacy_buy and lookup_track is None:
                lookup_track = item.track if item else data.track
            plan = self._live_plan(
                data.symbol, lookup_track, locked_by=data.executed_at if data.side == "BUY" and not legacy_buy else None,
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
            if data.side == "BUY" and not legacy_buy and plan.status in LIVE_STATUSES and plan.locked_at is not None:
                if data.executed_at < as_utc(plan.locked_at):
                    plan = None
        live_plan = plan if plan and plan.status in LIVE_STATUSES else None
        current_track = open_track or (live_plan.track if live_plan else None) or (
            item.track if item else data.track
        ) or "A"
        if legacy_buy and live_plan is None and data.plan_id is not None:
            live_plan = self._live_plan(data.symbol, current_track)
            plan = live_plan or plan
        track = self._track_at(data.symbol, current_track, data.executed_at)
        before = self._position(data.symbol, track, data.executed_at) if data.side == "SELL" else Position()

        row = TradeExecution(
            **data.model_dump(include={"symbol", "side", "price", "quantity", "fee", "tax", "executed_at", "notes"}),
            name=(data.name or "").strip() or (plan.name if plan else item.name if item else data.symbol),
            track=track, plan_id=plan.id if plan else None, source=source, import_hash=import_hash,
            exit_reason=data.exit_reason, right_side_unlocked=data.right_side_unlocked,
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
            if live_plan is None and legacy_buy and (not after.shares or self._live_plan(row.symbol) is None):
                live_plan = self._initialize_holding_plan(
                    row, current_track, _buy_cost(row), open_shares=after.shares, stop_loss_price=data.init_stop_loss_price,
                    logic_stop_text=data.init_logic_stop_text, core_exit_rule_text=data.init_core_exit_rule_text,
                    thesis=data.init_thesis,
                )
                row.plan_id = live_plan.id
            elif live_plan is None:
                self._deviation(row, "UNPLANNED_BUY", "Buy recorded without a Locked or Active Trade Plan")
            else:
                # A backfilled buy may already have been fully sold by a recorded execution.
                live_plan.status = "ACTIVE" if after.shares else "CLOSED"
                self._check_left_trial(row, live_plan)
        else:
            if live_plan and live_plan.status == "ACTIVE":
                self._check_relief_exit(row, live_plan, before)
                if before.shares and not after.shares:
                    live_plan.status = "CLOSED"
            if before.shares and not after.shares and item and item.track == current_track and item.stage == "HOLDING":
                item.stage = "OBSERVATION"
        return row, self._holding(row.symbol, current_track, after)
