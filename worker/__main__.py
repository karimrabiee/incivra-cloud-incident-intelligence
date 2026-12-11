"""Entry point:  python -m worker"""

from __future__ import annotations

import sys

from sqlalchemy.orm import sessionmaker

from app.core.config import get_settings
from app.core.logging import configure_logging
from app.db.session import build_engine
from worker.runner import Worker


def main() -> int:
    settings = get_settings()
    configure_logging(settings.log_level)
    # Every check thread records its own result, plus the loop thread: size the
    # pool so a result never waits for a free connection.
    pool_size = max(settings.db_pool_size, settings.worker_concurrency + 2)
    engine = build_engine(settings.model_copy(update={"db_pool_size": pool_size}))
    worker = Worker(settings, sessionmaker(bind=engine, expire_on_commit=False, autoflush=False))
    worker.install_signal_handlers()
    try:
        worker.run()
    finally:
        engine.dispose()
    return 0


if __name__ == "__main__":
    sys.exit(main())
