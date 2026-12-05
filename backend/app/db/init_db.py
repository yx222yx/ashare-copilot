from sqlalchemy import inspect
from sqlalchemy.engine import Connection, Engine

from app.ai import models as ai_models  # noqa: F401
from app.backtest import models as backtest_models  # noqa: F401
from app.catalysts import models as catalysts_models  # noqa: F401
from app.db.base import Base, engine
from app.guardrails import models as guardrails_models  # noqa: F401
from app.ledger import models as ledger_models  # noqa: F401
from app.providers import models  # noqa: F401  # Register tables with Base.metadata.
from app.reviews import models as review_models  # noqa: F401
from app.strategies import models as strategy_models  # noqa: F401


def _migrate_backtest_runs(connection: Connection) -> None:
    columns = {row["name"] for row in connection.exec_driver_sql("PRAGMA table_info(backtest_runs)").mappings()}
    if "is_pinned" not in columns:
        connection.exec_driver_sql("ALTER TABLE backtest_runs ADD COLUMN is_pinned BOOLEAN NOT NULL DEFAULT 0")
    if "note" not in columns:
        connection.exec_driver_sql("ALTER TABLE backtest_runs ADD COLUMN note TEXT NOT NULL DEFAULT ''")


def init_db(bind: Engine = engine) -> None:
    with bind.begin() as connection:
        if bind.dialect.name == "sqlite":
            # Serialize schema checks and DDL across application startups.
            connection.exec_driver_sql("BEGIN IMMEDIATE")
        Base.metadata.create_all(bind=connection)
        if bind.dialect.name == "sqlite":
            _migrate_backtest_runs(connection)
        # create_all leaves existing SQLite ledger tables at their original schema.
        columns = {column["name"] for column in inspect(connection).get_columns("trade_executions")}
        if "exit_reason" not in columns:
            connection.exec_driver_sql("ALTER TABLE trade_executions ADD COLUMN exit_reason VARCHAR(9)")
        if "right_side_unlocked" not in columns:
            connection.exec_driver_sql(
                "ALTER TABLE trade_executions ADD COLUMN right_side_unlocked BOOLEAN NOT NULL DEFAULT FALSE",
            )
        if "deleted_at" not in columns:
            connection.exec_driver_sql("ALTER TABLE trade_executions ADD COLUMN deleted_at DATETIME")


if __name__ == "__main__":
    init_db()
