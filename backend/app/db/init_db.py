from sqlalchemy import inspect
from sqlalchemy.engine import Engine

from app.ai import models as ai_models  # noqa: F401
from app.backtest import models as backtest_models  # noqa: F401
from app.catalysts import models as catalysts_models  # noqa: F401
from app.db.base import Base, engine
from app.guardrails import models as guardrails_models  # noqa: F401
from app.ledger import models as ledger_models  # noqa: F401
from app.providers import models  # noqa: F401  # Register tables with Base.metadata.


def init_db(bind: Engine = engine) -> None:
    with bind.begin() as connection:
        Base.metadata.create_all(bind=connection)
        # create_all leaves existing SQLite ledger tables at their original schema.
        columns = inspect(connection).get_columns("trade_executions")
        if not any(column["name"] == "exit_reason" for column in columns):
            connection.exec_driver_sql("ALTER TABLE trade_executions ADD COLUMN exit_reason VARCHAR(9)")


if __name__ == "__main__":
    init_db()
