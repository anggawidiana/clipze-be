from __future__ import annotations

import logging

import uvicorn

from .config import get_settings


def main() -> None:
    settings = get_settings()
    level = getattr(logging, settings.log_level.upper(), logging.INFO)
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    uvicorn.run(
        "clipze_worker.app:create_app",
        factory=True,
        host=settings.worker_host,
        port=settings.worker_port,
        log_level=settings.log_level.lower(),
    )


if __name__ == "__main__":
    main()
