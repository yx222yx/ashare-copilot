from sqlalchemy.engine import Engine

from app.ai import models as ai_models  # noqa: F401
from app.backtest import models as backtest_models  # noqa: F401
from app.catalysts import models as catalysts_models  # noqa: F401
from app.db.base import Base, engine
from app.guardrails import models as guardrails_models  # noqa: F401
from app.ledger import models as ledger_models  # noqa: F401
from app.providers import models  # noqa: F401  # Register tables with Base.metadata.


def init_db(bind: Engine = engine) -> None:
    Base.metadata.create_all(bind=bind)


if __name__ == "__main__":
    init_db()
