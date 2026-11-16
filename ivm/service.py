from __future__ import annotations

import logging
import threading
import time

from ivm.config import Settings
from ivm.domain import Cycle
from ivm.llm import ModelNotConfigured, ModelProvider
from ivm.repository import Repository
from ivm.supervisor import Supervisor

logger = logging.getLogger("ivm")


def run_cycle(repo: Repository, settings: Settings, model: ModelProvider) -> Cycle:
    status = model.status()
    if not status.configured:
        raise ModelNotConfigured(status.detail)
    data = repo.load_master(settings.review_date())
    cycle = Supervisor(model, settings.procurement_lead).run(data)
    repo.save_cycle(cycle)
    logger.info(
        "Monitoring cycle %s stored %s findings and %s drafts",
        cycle.id,
        len(cycle.findings),
        len(cycle.actions),
    )
    return cycle


def start_monitor(repo: Repository, settings: Settings, model: ModelProvider) -> None:
    interval = settings.monitor_interval_seconds
    if interval <= 0:
        return

    def loop() -> None:
        while True:
            try:
                run_cycle(repo, settings, model)
            except Exception:
                logger.exception("Scheduled monitoring cycle failed")
            time.sleep(interval)

    threading.Thread(target=loop, name="ivm-monitor", daemon=True).start()
    logger.info("Monitoring every %s seconds", interval)
