from __future__ import annotations

import logging

import uvicorn

from ivm.api import create_app
from ivm.config import Settings
from ivm.service import start_monitor

logger = logging.getLogger("ivm")


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    logging.getLogger("azure").setLevel(logging.WARNING)
    logging.getLogger("urllib3").setLevel(logging.WARNING)
    settings = Settings.from_env()
    app = create_app(settings)
    start_monitor(app.state.repo, settings, app.state.model)
    logger.info("Intelligent Vendor Management at http://%s:%s", settings.host, settings.port)
    uvicorn.run(app, host=settings.host, port=settings.port, log_level="info")


if __name__ == "__main__":
    main()
