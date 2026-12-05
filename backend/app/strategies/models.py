from sqlalchemy import JSON
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.guardrails.models import PlanSource, Timestamped, Track, enum_column

DEFAULT_CORE_EXIT_RULE_TEXT = "跌破 20 日均线或主线退潮时全部离场"


class StrategyMeta(Base):
    __tablename__ = "strategy_meta"

    key: Mapped[str] = mapped_column(primary_key=True)


class StrategyTemplate(Timestamped, Base):
    __tablename__ = "strategy_templates"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(unique=True, index=True)
    track: Mapped[Track] = mapped_column(enum_column(Track), default="A")
    description: Mapped[str] = mapped_column(default="")
    rule_spec_json: Mapped[dict] = mapped_column(JSON)
    default_planned_position_ratio: Mapped[float] = mapped_column(default=0.2)
    default_first_tranche_ratio: Mapped[float] = mapped_column(default=0.1)
    is_left_trial: Mapped[bool] = mapped_column(default=False)
    default_core_exit_rule_text: Mapped[str] = mapped_column(default=DEFAULT_CORE_EXIT_RULE_TEXT)
    source: Mapped[PlanSource] = mapped_column(enum_column(PlanSource), default="manual")
    version: Mapped[int] = mapped_column(default=1)
    changelog: Mapped[str] = mapped_column(default="")
    is_archived: Mapped[bool] = mapped_column(default=False)

    __mapper_args__ = {"version_id_col": version}
