from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from app.guardrails.models import Track
from app.strategies.models import StrategyMeta, StrategyTemplate
from app.strategies.schemas import StrategyTemplateCreate, StrategyTemplateRead, StrategyTemplateUpdate, validate_left_trial

DEFAULT_PRESETS = (
    StrategyTemplateCreate(
        name="均线金叉趋势（5/20日金叉 + 止损-7% + 两段止盈）",
        rule_spec={
            "entry_rules": [{"type": "ma_cross_above", "fast_period": 5, "slow_period": 20}],
            "stop_loss": {"type": "pct_below_entry", "pct": 7},
            "relief_exit": {"target_pct_above_entry": 10, "reduce_ratio": 0.25},
            "core_exit": {"type": "close_lt_ma", "period": 20},
        },
    ),
    StrategyTemplateCreate(
        name="量价突破跟随（5日放量1.5x + 站上MA20）",
        rule_spec={
            "entry_rules": [
                {"type": "volume_gt_ma_vol", "period": 5, "multiplier": 1.5},
                {"type": "close_gt_ma", "period": 20},
            ],
            "stop_loss": {"type": "pct_below_entry", "pct": 8},
            "relief_exit": {"target_pct_above_entry": 8, "reduce_ratio": 0.25},
            "core_exit": {"type": "trailing_drawdown_pct", "pct": 10},
        },
    ),
    StrategyTemplateCreate(
        name="右侧企稳回踩（20日无新低 + 站上10日均线）",
        rule_spec={
            "entry_rules": [
                {"type": "no_new_low", "period": 20},
                {"type": "close_gt_ma", "period": 10},
            ],
            "stop_loss": {"type": "pct_below_entry", "pct": 6},
            "relief_exit": {"target_pct_above_entry": 6, "reduce_ratio": 0.3},
            "core_exit": {"type": "trailing_drawdown_pct", "pct": 8},
        },
        is_left_trial=True, default_planned_position_ratio=0.24, default_first_tranche_ratio=0.08,
    ),
    StrategyTemplateCreate(
        name="主线龙头强动量（站上5日均线 + 1.8x放量 + 紧止损5%）",
        track="B",
        rule_spec={
            "entry_rules": [
                {"type": "close_gt_ma", "period": 5},
                {"type": "volume_gt_ma_vol", "period": 5, "multiplier": 1.8},
            ],
            "stop_loss": {"type": "pct_below_entry", "pct": 5},
            "core_exit": {"type": "close_lt_ma", "period": 5},
        },
        default_planned_position_ratio=0.15, default_first_tranche_ratio=0.15,
        default_core_exit_rule_text="跌破 5 日均线或龙头断板分歧走弱时全部离场",
    ),
)
PRESETS_INITIALIZED = "presets_initialized"


def _fields(data: StrategyTemplateCreate | StrategyTemplateUpdate) -> dict:
    fields = data.model_dump(exclude={"rule_spec"}, exclude_unset=isinstance(data, StrategyTemplateUpdate))
    if data.rule_spec is not None:
        fields["rule_spec_json"] = data.rule_spec.model_dump(mode="json", exclude_none=True)
    return fields


def _seed_defaults(db: Session) -> None:
    if db.get(StrategyMeta, PRESETS_INITIALIZED) is not None:
        return
    try:
        db.add(StrategyMeta(key=PRESETS_INITIALIZED))
        # Claim initialization before checking the collection or adding presets.
        db.flush()
        if db.scalar(select(StrategyTemplate.id).limit(1)) is None:
            db.add_all(StrategyTemplate(**_fields(preset)) for preset in DEFAULT_PRESETS)
        db.commit()
    except IntegrityError:
        db.rollback()
        if db.get(StrategyMeta, PRESETS_INITIALIZED) is None:
            raise


def list_strategies(db: Session, track: Track | None = None, include_archived: bool = False) -> list[StrategyTemplateRead]:
    _seed_defaults(db)
    query = select(StrategyTemplate).order_by(StrategyTemplate.id)
    if track is not None:
        query = query.where(StrategyTemplate.track == track)
    if not include_archived:
        query = query.where(StrategyTemplate.is_archived.is_(False))
    return [StrategyTemplateRead.model_validate(row) for row in db.scalars(query)]


def _get_strategy(db: Session, strategy_id: int) -> StrategyTemplate:
    strategy = db.get(StrategyTemplate, strategy_id)
    if strategy is None:
        raise HTTPException(404, "Strategy Template not found")
    return strategy


def _find_by_name(db: Session, name: str) -> StrategyTemplate | None:
    return db.scalar(select(StrategyTemplate).where(StrategyTemplate.name == name))


def _save(db: Session, strategy: StrategyTemplate) -> StrategyTemplateRead:
    try:
        db.flush()
        result = StrategyTemplateRead.model_validate(strategy)
        db.commit()
    except IntegrityError as error:
        db.rollback()
        raise HTTPException(409, "A Strategy Template with this name already exists") from error
    except StaleDataError as error:
        db.rollback()
        raise HTTPException(409, "Strategy Template changed. Retry the update.") from error
    return result


def get_strategy(db: Session, strategy_id: int) -> StrategyTemplateRead:
    return StrategyTemplateRead.model_validate(_get_strategy(db, strategy_id))


def create_strategy(db: Session, data: StrategyTemplateCreate) -> StrategyTemplateRead:
    strategy = StrategyTemplate(**_fields(data))
    db.add(strategy)
    return _save(db, strategy)


def update_strategy(db: Session, strategy_id: int, data: StrategyTemplateUpdate) -> StrategyTemplateRead:
    strategy = _get_strategy(db, strategy_id)
    fields = _fields(data)
    try:
        validate_left_trial(
            fields.get("is_left_trial", strategy.is_left_trial),
            fields.get("default_planned_position_ratio", strategy.default_planned_position_ratio),
            fields.get("default_first_tranche_ratio", strategy.default_first_tranche_ratio),
        )
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    for field, value in fields.items():
        setattr(strategy, field, value)
    strategy.version += 1
    return _save(db, strategy)


def clone_strategy(db: Session, strategy_id: int, new_name: str | None = None) -> StrategyTemplateRead:
    original = get_strategy(db, strategy_id)
    if new_name is None:
        base_name = f"{original.name} (副本)"
        new_name = base_name
        number = 2
        while _find_by_name(db, new_name) is not None:
            new_name = f"{base_name} {number}"
            number += 1

    clone_data = StrategyTemplateCreate(**{
        **original.model_dump(include=set(StrategyTemplateCreate.model_fields)),
        "name": new_name, "source": "manual",
    })
    clone = StrategyTemplate(**_fields(clone_data), is_archived=original.is_archived)
    db.add(clone)
    return _save(db, clone)


def delete_strategy(db: Session, strategy_id: int) -> None:
    strategy = _get_strategy(db, strategy_id)
    _seed_defaults(db)
    db.delete(strategy)
    try:
        db.commit()
    except StaleDataError as error:
        db.rollback()
        raise HTTPException(409, "Strategy Template changed. Retry the deletion.") from error


def upsert_strategy(
    db: Session, data: StrategyTemplateCreate, strategy_id: int | None = None,
) -> StrategyTemplateRead:
    if strategy_id is None:
        strategy = _find_by_name(db, data.name)
        if strategy is None:
            return create_strategy(db, data)
        strategy_id = strategy.id
    return update_strategy(db, strategy_id, StrategyTemplateUpdate(**data.model_dump()))
