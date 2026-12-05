from collections.abc import Iterator
from contextlib import contextmanager
from decimal import Decimal

from sqlalchemy import case, delete, select, update
from sqlalchemy.orm import Session

from app.config import settings as defaults
from app.guardrails.models import (
    LIVE_STATUSES, AlertEvent, PlanDeviation, PlanDeviationCorrection, PlanRevision, PlanStatus, PortfolioSettings,
    Stage, Track, TradePlan, WatchlistItem, utc_now,
)
from app.guardrails.schemas import DraftInput, SettingsUpdate, WatchlistInput, WatchlistUpdate


class GuardrailConflict(ValueError):
    """The requested change conflicts with current guardrail state."""


class GuardrailNotFound(LookupError):
    """The requested guardrail record does not exist."""


class GuardrailValidationError(ValueError):
    """The requested operation fails a guardrail validation rule."""


@contextmanager
def guardrail_write(db: Session) -> Iterator[None]:
    # Serialize guardrail writers before reading quotas or checking alert cooldowns.
    # SQLite takes a write lock even before the singleton row has been seeded.
    try:
        db.execute(
            update(PortfolioSettings).where(PortfolioSettings.id == 1)
            .values(updated_at=PortfolioSettings.updated_at)
            .execution_options(synchronize_session=False)
        )
        yield
        db.commit()
    except Exception:
        db.rollback()
        raise


class GuardrailService:
    def __init__(self, db: Session):
        self.db = db

    def _settings(self) -> PortfolioSettings:
        settings = self.db.get(PortfolioSettings, 1, populate_existing=True)
        if settings is None:
            settings = PortfolioSettings(
                id=1, track_a_max_ratio=defaults.track_a_max_ratio,
                track_b_max_ratio=defaults.track_b_max_ratio,
                poll_interval_seconds=defaults.intraday_poll_interval_seconds,
            )
            self._validate_settings_ratios(settings.track_a_max_ratio, settings.track_b_max_ratio)
            self.db.add(settings)
            self.db.flush()
        return settings

    @staticmethod
    def _validate_settings_ratios(track_a: float, track_b: float) -> None:
        for ratio in (track_a, track_b):
            if Decimal(str(ratio)) < 0 or Decimal(str(ratio)) > 1:
                raise GuardrailValidationError("Track A and Track B maximum ratios must each be between 0.0 and 1.0")

    def get_settings(self) -> PortfolioSettings:
        settings = self.db.get(PortfolioSettings, 1, populate_existing=True)
        if settings is None:
            self.db.rollback()
            with guardrail_write(self.db):
                settings = self._settings()
        return settings

    def update_settings(self, data: SettingsUpdate) -> PortfolioSettings:
        changes = data.model_dump(exclude_unset=True)
        with guardrail_write(self.db):
            settings = self._settings()
            track_a = changes.get("track_a_max_ratio", settings.track_a_max_ratio)
            track_b = changes.get("track_b_max_ratio", settings.track_b_max_ratio)
            self._validate_settings_ratios(track_a, track_b)
            self._check_quota("A", [], track_a)
            self._check_quota("B", [], track_b)
            for key, value in changes.items():
                setattr(settings, key, value)
        return settings

    def _plan(self, plan_id: int) -> TradePlan:
        plan = self.db.get(TradePlan, plan_id, populate_existing=True)
        if plan is None:
            raise GuardrailNotFound("Trade Plan not found")
        return plan

    def _check_quota(
        self, track: Track, additional: list[float], cap: float, exclude_plan_ids: set[int] | None = None,
    ) -> None:
        query = select(TradePlan.planned_position_ratio).where(
            TradePlan.track == track, TradePlan.status.in_(LIVE_STATUSES),
        )
        if exclude_plan_ids:
            query = query.where(TradePlan.id.not_in(exclude_plan_ids))
        ratios = self.db.scalars(query)
        # Sum the stored decimal ratios without binary floating-point boundary errors.
        allocated = sum(Decimal(str(ratio)) for ratio in [*ratios, *additional])
        if allocated > Decimal(str(cap)):
            raise GuardrailConflict(f"Track {track} quota exceeded")

    def _watchlist_item(self, symbol: str) -> WatchlistItem | None:
        return self.db.scalar(
            select(WatchlistItem).where(WatchlistItem.symbol == symbol)
            .execution_options(populate_existing=True)
        )

    def live_plans(self, symbol: str) -> list[TradePlan]:
        return list(self.db.scalars(
            select(TradePlan).where(TradePlan.symbol == symbol, TradePlan.status.in_(LIVE_STATUSES))
            .order_by((TradePlan.status == "ACTIVE").desc(), TradePlan.id.desc())
            .execution_options(populate_existing=True)
        ))

    def _require_same_track(self, symbol: str, track: Track, item: WatchlistItem | None) -> None:
        if (item is not None and item.track != track) or any(
            plan.track != track for plan in self.live_plans(symbol)
        ):
            raise GuardrailConflict("Use the explicit track switch to change the symbol's track")

    def list_watchlist(self, track: Track | None = None, stage: Stage | None = None) -> list[WatchlistItem]:
        query = select(WatchlistItem).order_by(WatchlistItem.symbol)
        if track is not None:
            query = query.where(WatchlistItem.track == track)
        if stage is not None:
            query = query.where(WatchlistItem.stage == stage)
        return list(self.db.scalars(query))

    def upsert_watchlist(self, data: WatchlistInput) -> WatchlistItem:
        with guardrail_write(self.db):
            item = self._watchlist_item(data.symbol)
            self._require_same_track(data.symbol, data.track, item)
            if item is None:
                item = WatchlistItem(**data.model_dump())
                self.db.add(item)
            else:
                self._update_watchlist(item, data.model_dump(exclude={"symbol"}))
        return item

    def patch_watchlist(self, symbol: str, data: WatchlistUpdate) -> WatchlistItem:
        changes = data.model_dump(exclude_unset=True)
        with guardrail_write(self.db):
            item = self._watchlist_item(symbol)
            if item is None:
                raise GuardrailNotFound("Watchlist item not found")
            self._require_same_track(symbol, changes.get("track", item.track), item)
            self._update_watchlist(item, changes)
        return item

    @staticmethod
    def _update_watchlist(item: WatchlistItem, changes: dict) -> None:
        for key, value in changes.items():
            setattr(item, key, value)

    def delete_watchlist(self, symbol: str) -> None:
        from app.ledger.service import LedgerService

        with guardrail_write(self.db):
            if self.live_plans(symbol) or LedgerService(self.db).open_track(symbol) is not None:
                raise GuardrailConflict("Cannot delete a watchlist item with a live Trade Plan or open holding")
            result = self.db.execute(delete(WatchlistItem).where(WatchlistItem.symbol == symbol))
            if not result.rowcount:
                raise GuardrailNotFound("Watchlist item not found")

    def list_plans(
        self, symbol: str | None = None, status: PlanStatus | None = None, track: Track | None = None,
    ) -> list[TradePlan]:
        status_order = case({"ACTIVE": 0, "LOCKED": 1, "DRAFT": 2}, value=TradePlan.status, else_=3)
        query = select(TradePlan).order_by(status_order, TradePlan.id.desc())
        if symbol is not None:
            query = query.where(TradePlan.symbol == symbol)
        if status is not None:
            query = query.where(TradePlan.status == status)
        if track is not None:
            query = query.where(TradePlan.track == track)
        return list(self.db.scalars(query))

    def create_or_update_draft(self, draft: DraftInput) -> TradePlan:
        fields = draft.model_dump(exclude={"id"})
        with guardrail_write(self.db):
            if draft.id is None:
                plan = TradePlan(**fields)
                self.db.add(plan)
            else:
                plan = self._plan(draft.id)
                if plan.status != "DRAFT":
                    raise GuardrailConflict("Only a Strategy Draft can be edited")
                if plan.symbol != draft.symbol:
                    raise GuardrailConflict("Strategy Draft symbol cannot be changed")
                for key, value in fields.items():
                    setattr(plan, key, value)
        return plan

    def delete_draft(self, plan_id: int) -> None:
        with guardrail_write(self.db):
            plan = self._plan(plan_id)
            if plan.status != "DRAFT":
                raise GuardrailConflict("Only a Strategy Draft can be deleted")
            self.db.delete(plan)

    def lock_plan(self, plan_id: int) -> TradePlan:
        with guardrail_write(self.db):
            plan = self._plan(plan_id)
            if plan.status != "DRAFT":
                raise GuardrailConflict("Only a Strategy Draft can be locked")
            if self.live_plans(plan.symbol):
                raise GuardrailConflict("A live Trade Plan already exists for this symbol; use revise to replace it")
            self._validate_for_lock(plan)
            self._require_same_track(plan.symbol, plan.track, self._watchlist_item(plan.symbol))
            self._check_quota(plan.track, [plan.planned_position_ratio], self.track_cap(plan.track))
            plan.status = "LOCKED"
            plan.locked_at = utc_now()
        return plan

    def revise_plan(self, live_plan_id: int, draft_id: int, reason: str = "") -> TradePlan:
        with guardrail_write(self.db):
            live_plan = self._plan(live_plan_id)
            if live_plan.status not in LIVE_STATUSES:
                raise GuardrailConflict("Only a live Trade Plan can be revised")
            draft = self._plan(draft_id)
            if draft.status != "DRAFT":
                raise GuardrailConflict("The replacement must be a Strategy Draft")
            if draft.symbol != live_plan.symbol:
                raise GuardrailConflict("Strategy Draft symbol does not match the live Trade Plan")
            if draft.track != live_plan.track:
                raise GuardrailConflict("Use the explicit track switch to change the symbol's track")
            self._validate_for_lock(draft)
            self._check_quota(
                draft.track, [draft.planned_position_ratio], self.track_cap(draft.track),
                exclude_plan_ids={live_plan.id},
            )
            draft.status = live_plan.status
            if draft.status == "ACTIVE":
                draft.peak_price_seen = live_plan.peak_price_seen
            live_plan.status = "CLOSED"
            draft.locked_at = utc_now()
            self.db.add(PlanRevision(replaced_plan_id=live_plan.id, replacement_plan_id=draft.id, reason=reason))
        return draft

    def track_cap(self, track: Track) -> float:
        settings = self._settings()
        return settings.track_a_max_ratio if track == "A" else settings.track_b_max_ratio

    def close_plan(self, plan_id: int, force: bool = False) -> TradePlan:
        from app.ledger.service import LedgerService

        with guardrail_write(self.db):
            plan = self._plan(plan_id)
            if (
                plan.status in LIVE_STATUSES and not force
                and LedgerService(self.db).open_track(plan.symbol) is not None
                and not any(other.id != plan.id for other in self.live_plans(plan.symbol))
            ):
                raise GuardrailConflict(
                    "Open holding exists for this symbol; confirm force=true to close the live Trade Plan without coverage"
                )
            plan.status = "CLOSED"
        return plan

    def switch_track(self, symbol: str, to_track: Track, reason: str) -> PlanDeviation:
        reason = reason.strip()
        if not reason:
            raise GuardrailValidationError("A track switch reason is required")
        with guardrail_write(self.db):
            item = self._watchlist_item(symbol)
            plans = self.live_plans(symbol)
            if item is None and not plans:
                raise GuardrailNotFound("No watchlist item or live Trade Plan for this symbol")
            from_track = item.track if item is not None else plans[0].track
            if from_track == to_track:
                raise GuardrailConflict("The symbol is already in the destination track")
            self._check_quota(
                to_track, [plan.planned_position_ratio for plan in plans if plan.track != to_track],
                self.track_cap(to_track),
            )
            if item is not None:
                item.track = to_track
            for plan in plans:
                plan.track = to_track
            deviation = PlanDeviation(
                symbol=symbol, plan_id=plans[0].id if plans else None, deviation_type="TRACK_SWITCH",
                from_track=from_track, to_track=to_track, reason=reason,
                details_json={"plan_ids": [plan.id for plan in plans]},
            )
            self.db.add(deviation)
        return deviation

    def list_deviations(self, symbol: str | None = None, include_corrected: bool = False) -> list[PlanDeviation]:
        query = select(PlanDeviation).order_by(PlanDeviation.id.desc())
        if symbol is not None:
            query = query.where(PlanDeviation.symbol == symbol)
        if not include_corrected:
            query = query.where(PlanDeviation.id.not_in(select(PlanDeviationCorrection.deviation_id)))
        return list(self.db.scalars(query))

    def list_alerts(self, symbol: str | None = None, is_read: bool | None = None) -> list[AlertEvent]:
        query = select(AlertEvent).order_by(AlertEvent.created_at.desc(), AlertEvent.id.desc())
        if symbol is not None:
            query = query.where(AlertEvent.symbol == symbol)
        if is_read is not None:
            query = query.where(AlertEvent.is_read == is_read)
        return list(self.db.scalars(query))

    def read_alert(self, alert_id: int) -> AlertEvent:
        with guardrail_write(self.db):
            alert = self.db.get(AlertEvent, alert_id, populate_existing=True)
            if alert is None:
                raise GuardrailNotFound("Alert not found")
            alert.is_read = True
        return alert

    @staticmethod
    def _validate_for_lock(plan: TradePlan) -> None:
        if plan.planned_position_ratio <= 0:
            raise GuardrailValidationError("Planned position ratio must be greater than 0")
        if plan.first_tranche_ratio > plan.planned_position_ratio + 1e-6:
            raise GuardrailValidationError("First tranche ratio must be at most the planned position ratio")
        if plan.stop_loss_price is None and not plan.logic_stop_text.strip():
            raise GuardrailValidationError("A stop-loss price or logic stop text is required")
        if not plan.core_exit_rule_text.strip():
            raise GuardrailValidationError("A core exit rule is required")
        if plan.is_left_trial and plan.first_tranche_ratio > plan.planned_position_ratio / 3 + 1e-6:
            raise GuardrailValidationError("Left-Side Trial first tranche must be at most 1/3 of the planned position")
        if (plan.relief_exit_price is None) != (plan.relief_exit_ratio is None):
            raise GuardrailValidationError("Two-Stage Exit relief price and ratio must both be set or both omitted")
        if plan.relief_exit_ratio is not None and not 0 < plan.relief_exit_ratio <= 0.35:
            raise GuardrailValidationError("Two-Stage Exit relief ratio must be greater than 0 and at most 0.35")
