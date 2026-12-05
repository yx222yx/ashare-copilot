from sqlalchemy.engine import Engine

from app.db.base import Base, engine
from app.providers import models  # Register the cache tables with Base.metadata.


def init_db(bind: Engine = engine) -> None:
    Base.metadata.create_all(bind=bind)


if __name__ == "__main__":
    init_db()
