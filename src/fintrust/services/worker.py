"""Investigation worker: drains the durable case queue (cases in status QUEUED).

The case table is the queue, so queued work survives restarts. A case is claimed with an atomic
conditional UPDATE (QUEUED -> INVESTIGATING), so several workers/processes never run the same case.
Run standalone with ``python -m fintrust.services.worker`` or embedded in the API (async mode).
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable

from sqlalchemy import select, update

from fintrust.domain.schemas import CaseStatus
from fintrust.persistence.db import CaseRecord, Database
from fintrust.security.auth import Principal, Role
from fintrust.services.case_service import CaseService

log = logging.getLogger(__name__)
WORKER = Principal(user_id="svc.investigation-worker", role=Role.SYSTEM)


class InvestigationWorker:
    def __init__(self, database: Database, service_factory: Callable[..., CaseService]) -> None:
        self.database = database
        self.service_factory = service_factory
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def _claim(self) -> str | None:
        with self.database.SessionLocal() as db:
            ids = db.execute(
                select(CaseRecord.case_id).where(CaseRecord.status == CaseStatus.QUEUED.value).order_by(CaseRecord.created_at).limit(5)
            ).scalars()
            for cid in ids:
                res = db.execute(
                    update(CaseRecord)
                    .where(CaseRecord.case_id == cid, CaseRecord.status == CaseStatus.QUEUED.value)
                    .values(status=CaseStatus.INVESTIGATING.value)
                )
                db.commit()
                if res.rowcount == 1:
                    return cid
        return None

    def process_next(self) -> str | None:
        """Claim and investigate one queued case. Returns its id, or None if the queue is empty."""
        cid = self._claim()
        if cid is None:
            return None
        with self.database.SessionLocal() as db:
            svc = self.service_factory(db)
            rec = svc._get(cid)
            svc._run_investigation(rec, rec.runtime, WORKER, primary=True)
        log.info("Worker processed %s", cid)
        return cid

    def drain(self) -> list[str]:
        done: list[str] = []
        while (cid := self.process_next()) is not None:
            done.append(cid)
        return done

    def run_forever(self, poll_seconds: float = 1.0) -> None:
        while not self._stop.is_set():
            try:
                if self.process_next() is None:
                    self._stop.wait(poll_seconds)
            except Exception:  # keep the worker alive; the failing case is marked by the service
                log.exception("Worker iteration failed")
                self._stop.wait(poll_seconds)

    def start(self, poll_seconds: float = 1.0) -> None:
        self._thread = threading.Thread(target=self.run_forever, args=(poll_seconds,), name="investigation-worker", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=10)


def build_worker() -> InvestigationWorker:
    from fintrust.api.deps import get_database
    from fintrust.config import get_settings
    from fintrust.runtimes.factory import get_runtime

    s = get_settings()
    return InvestigationWorker(get_database(), lambda db: CaseService(db, get_runtime, s.default_runtime, s.outage_set or None))


if __name__ == "__main__":  # pragma: no cover
    logging.basicConfig(level=logging.INFO)
    from fintrust.config import get_settings

    build_worker().run_forever(get_settings().worker_poll_seconds)
