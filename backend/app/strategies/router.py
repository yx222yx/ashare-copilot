from fastapi import APIRouter

from app.guardrails.models import Track
from app.guardrails.router import Db
from app.strategies import service
from app.strategies.schemas import CloneRequest, StrategyTemplateCreate, StrategyTemplateRead, StrategyTemplateUpdate

router = APIRouter(prefix="/api/strategies", tags=["strategies"])


@router.get("")
def list_strategies(db: Db, track: Track | None = None, include_archived: bool = False) -> list[StrategyTemplateRead]:
    return service.list_strategies(db, track, include_archived)


@router.get("/{strategy_id}")
def get_strategy(strategy_id: int, db: Db) -> StrategyTemplateRead:
    return service.get_strategy(db, strategy_id)


@router.post("", status_code=201)
def create_strategy(data: StrategyTemplateCreate, db: Db) -> StrategyTemplateRead:
    return service.create_strategy(db, data)


@router.put("/{strategy_id}")
def update_strategy(strategy_id: int, data: StrategyTemplateUpdate, db: Db) -> StrategyTemplateRead:
    return service.update_strategy(db, strategy_id, data)


@router.post("/{strategy_id}/clone", status_code=201)
def clone_strategy(strategy_id: int, db: Db, data: CloneRequest | None = None) -> StrategyTemplateRead:
    return service.clone_strategy(db, strategy_id, data.name if data else None)


@router.delete("/{strategy_id}", status_code=204)
def delete_strategy(strategy_id: int, db: Db) -> None:
    service.delete_strategy(db, strategy_id)
