"""The monitoring worker loop.

One loop thread does the bookkeeping (lease, heartbeat, retention); a bounded
thread pool runs the HTTP checks. Shutdown on SIGTERM / SIGINT:

1. stop leasing new checks,
2. wait up to ``worker_shutdown_grace_seconds`` (default 20 s, below the 30 s
   that ECS and Kubernetes allow by default) for running checks to finish,
3. release the leases of anything still running so another worker can pick
   it up at once, then exit.

If the process is killed outright, leases simply expire after
``worker_lease_seconds`` and another worker takes over.
"""

from __future__ import annotations

import logging
import os
import signal
import socket
import threading
import time
import uuid
from concurrent.futures import Future, ThreadPoolExecutor, wait
from datetime import timedelta
from types import FrameType

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings
from app.core.time import utcnow
from app.models import CheckResult, Incident, WorkerHeartbeat
from app.monitoring.checker import CheckOutcome, run_check
from app.monitoring.safe_transport import Resolver, system_resolver
from app.services.health_stats import scheduler_lag_seconds, seconds_since_last_check
from app.services.monitors import url_policy
from app.services.recording import record_outcome
from app.services.scheduling import LeasedCheck, lease_due_monitors, release_leases
from worker import telemetry

logger = logging.getLogger("worker")
BUSY_POLL_SECONDS = 0.25
MAX_BACKOFF_SECONDS = 30.0


class Worker:
    def __init__(
        self,
        settings: Settings,
        sessions: sessionmaker[Session],
        *,
        resolver: Resolver = system_resolver,
        check_fn=run_check,
    ) -> None:
        self.settings = settings
        self.sessions = sessions
        self.resolver = resolver
        self.check_fn = check_fn
        self.worker_id = f"{socket.gethostname()[:40]}-{os.getpid()}-{uuid.uuid4().hex[:8]}"
        self.stop_event = threading.Event()
        self.pool = ThreadPoolExecutor(
            max_workers=settings.worker_concurrency, thread_name_prefix="check"
        )
        self.in_flight: dict[Future[None], LeasedCheck] = {}
        self._lock = threading.Lock()
        self._started_at = utcnow()
        self._last_heartbeat = 0.0
        self._last_retention = 0.0
        self._last_metrics = 0.0
        self.liveness = telemetry.Liveness()
        # Counters since the last metrics line (written by check threads, so under the lock).
        self._recorded = 0
        self._crashed = 0

    # --- signals --------------------------------------------------------
    def install_signal_handlers(self) -> None:
        signal.signal(signal.SIGTERM, self._on_signal)
        signal.signal(signal.SIGINT, self._on_signal)

    def _on_signal(self, signum: int, _frame: FrameType | None) -> None:
        logger.info("signal received signal=%s, stopping", signal.Signals(signum).name)
        self.stop_event.set()

    # --- one check (runs in the pool) -------------------------------------
    def _run_one(self, leased: LeasedCheck) -> None:
        try:
            outcome: CheckOutcome = self.check_fn(
                leased.url,
                policy=url_policy(self.settings),
                timeout_seconds=self.settings.check_timeout_seconds,
                resolver=self.resolver,
            )
            with self.sessions() as session:
                record_outcome(
                    session,
                    leased.monitor_id,
                    outcome,
                    lease_token=leased.lease_token,
                    threshold=self.settings.failure_threshold,
                )
            with self._lock:
                self._recorded += 1
        except Exception:
            with self._lock:
                self._crashed += 1
            # One bad check must never kill the worker. The lease expires and
            # the monitor is retried on a later cycle.
            logger.exception("check crashed monitor_id=%s", leased.monitor_id)

    def _done(self, future: Future[None]) -> None:
        with self._lock:
            self.in_flight.pop(future, None)

    # --- periodic duties ----------------------------------------------------
    def heartbeat(self) -> None:
        now = utcnow()
        with self.sessions() as session, session.begin():
            session.execute(
                insert(WorkerHeartbeat)
                .values(
                    worker_id=self.worker_id,
                    hostname=socket.gethostname()[:255],
                    started_at=self._started_at,
                    last_seen_at=now,
                )
                .on_conflict_do_update(
                    index_elements=[WorkerHeartbeat.worker_id], set_={"last_seen_at": now}
                )
            )
            # Forget workers that have been silent for a day.
            session.execute(
                delete(WorkerHeartbeat).where(
                    WorkerHeartbeat.last_seen_at < now - timedelta(days=1)
                )
            )

    def purge_old_results(self) -> int:
        """Delete expired check results in small batches so no long lock is held."""
        cutoff = utcnow() - timedelta(days=self.settings.retention_days)
        total = 0
        while not self.stop_event.is_set():
            with self.sessions() as session, session.begin():
                ids = (
                    select(CheckResult.id)
                    .where(CheckResult.checked_at < cutoff)
                    .limit(self.settings.retention_batch_size)
                )
                deleted = session.execute(
                    delete(CheckResult).where(CheckResult.id.in_(ids))
                ).rowcount
            total += deleted or 0
            if not deleted or deleted < self.settings.retention_batch_size:
                break
            self._heartbeat_if_due()  # a long purge must not look like a dead worker
        if total:
            logger.info(
                "retention purged rows=%s older_than_days=%s", total, self.settings.retention_days
            )
        self._purge_old_incidents()
        return total

    def _purge_old_incidents(self) -> None:
        """Resolved incidents are tiny but would otherwise grow without bound."""
        cutoff = utcnow() - timedelta(days=self.settings.incident_retention_days)
        with self.sessions() as session, session.begin():
            deleted = session.execute(
                delete(Incident).where(
                    Incident.resolved_at.is_not(None), Incident.resolved_at < cutoff
                )
            ).rowcount
        if deleted:
            logger.info("retention purged incidents=%s", deleted)

    def _heartbeat_if_due(self) -> None:
        self.liveness.touch()  # a long purge must not look like a stuck worker either
        mono = time.monotonic()
        if mono - self._last_heartbeat >= self.settings.worker_heartbeat_seconds:
            self.heartbeat()
            self._last_heartbeat = mono

    def publish_metrics_if_due(self) -> None:
        """Print one CloudWatch metric line. Never raises: telemetry must not stop checks."""
        deployment = self.settings.metrics_deployment
        mono = time.monotonic()
        if deployment is None or mono - self._last_metrics < self.settings.metrics_every_seconds:
            return
        self._last_metrics = mono
        with self._lock:
            recorded, self._recorded = self._recorded, 0
            crashed, self._crashed = self._crashed, 0
            in_flight = len(self.in_flight)
        values: dict[str, float] = {
            "LoopAlive": 1,
            "DatabaseUp": 0,
            "ChecksRecorded": recorded,
            "CheckCrashes": crashed,
            "ChecksInFlight": in_flight,
        }
        try:
            now = utcnow()
            with self.sessions() as session, session.begin():
                values["SchedulerLagSeconds"] = round(scheduler_lag_seconds(session, now), 1)
                values["SecondsSinceLastCheck"] = round(seconds_since_last_check(session, now), 1)
            values["DatabaseUp"] = 1
        except SQLAlchemyError:
            logger.warning("metrics: database unavailable")
        telemetry.emit(deployment, values)

    def tick(self) -> int:
        """One scheduling cycle. Returns how many checks were dispatched."""
        self._heartbeat_if_due()
        mono = time.monotonic()
        if mono - self._last_retention >= self.settings.retention_every_seconds:
            self.purge_old_results()
            self._last_retention = mono

        with self._lock:
            free = self.settings.worker_concurrency - len(self.in_flight)
        if free <= 0:
            return 0
        with self.sessions() as session:
            leased = lease_due_monitors(
                session, limit=free, lease_seconds=self.settings.worker_lease_seconds
            )
        for item in leased:
            future = self.pool.submit(self._run_one, item)
            with self._lock:
                self.in_flight[future] = item
            future.add_done_callback(self._done)
        return len(leased)

    # --- main loop ------------------------------------------------------------
    def run(self) -> None:
        logger.info(
            "worker started id=%s concurrency=%s poll=%ss",
            self.worker_id,
            self.settings.worker_concurrency,
            self.settings.worker_poll_seconds,
        )
        backoff = self.settings.worker_poll_seconds
        server = telemetry.serve_liveness(
            self.liveness,
            port=self.settings.worker_health_port,
            max_age=self.settings.worker_liveness_max_age_seconds,
        )
        while not self.stop_event.is_set():
            try:
                dispatched = self.tick()
                # Work was found: come back quickly instead of idling a full poll
                # interval, otherwise throughput is capped at concurrency / poll.
                backoff = (
                    min(self.settings.worker_poll_seconds, BUSY_POLL_SECONDS)
                    if dispatched
                    else self.settings.worker_poll_seconds
                )
            except SQLAlchemyError:
                # Database down or restarting: keep running, retry with backoff.
                logger.warning("database unavailable, retrying in %.0fs", backoff)
                backoff = min(backoff * 2, MAX_BACKOFF_SECONDS)
            except Exception:
                # An unexpected bug in one cycle must not take the worker down.
                logger.exception("scheduling cycle failed, retrying in %.0fs", backoff)
                backoff = min(backoff * 2, MAX_BACKOFF_SECONDS)
            self.liveness.touch()  # the loop turned, even if this cycle failed
            self.publish_metrics_if_due()  # also while the database is down: that is the news
            self.stop_event.wait(backoff)
        if server is not None:
            server.shutdown()
            server.server_close()
        self.shutdown()

    def shutdown(self) -> None:
        with self._lock:
            pending = dict(self.in_flight)
        logger.info(
            "draining in_flight=%s grace=%ss",
            len(pending),
            self.settings.worker_shutdown_grace_seconds,
        )
        _done, not_done = wait(pending, timeout=self.settings.worker_shutdown_grace_seconds)
        unfinished = [pending[f] for f in not_done]
        if unfinished:
            try:
                with self.sessions() as session:
                    release_leases(session, unfinished)
            except SQLAlchemyError:
                logger.warning("could not release leases; they expire on their own")
        self.pool.shutdown(wait=False, cancel_futures=True)
        logger.info("worker stopped released=%s", len(unfinished))
