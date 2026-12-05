"""Composition root: the order event subscription and the thread that sends the review requests that fall due."""

import logging
import threading
from functools import lru_cache
from typing import Any, Optional

from app.core.collaborators import get_event_bus
from app.plugins.product_reviews import core_adapter as core
from app.plugins.product_reviews.repository import RequestRepository
from app.plugins.product_reviews.requests import PassResult, RequestScheduler, RequestService

logger = logging.getLogger(__name__)

ORDER_STATUS_CHANGED = "order.status_changed"
INTERVAL_SECONDS = 600


def on_order_status_changed(**event: Any) -> None:
    with core.unit_of_work() as uow:
        session = uow.session
        if core.plugin_enabled(session):
            RequestScheduler(RequestRepository(session), core.CoreOrders(session), core.config_of(session)).on_order_status_changed(**event)


def subscribe(bus: Optional[Any] = None) -> None:
    (bus or get_event_bus()).subscribe(ORDER_STATUS_CHANGED, on_order_status_changed)


def unsubscribe(bus: Optional[Any] = None) -> None:
    (bus or get_event_bus()).unsubscribe(ORDER_STATUS_CHANGED, on_order_status_changed)


def send_due_requests() -> Optional[PassResult]:
    """One pass (also the 'send now' button). ``None`` while the plugin is disabled."""
    with core.unit_of_work() as uow:
        session = uow.session
        if not core.plugin_enabled(session):
            return None
        return RequestService(
            RequestRepository(session), core.CoreOrders(session), core.CoreRecipients(session), core.mailer_for(session), core.config_of(session),
        ).run()


class _Worker:
    def __init__(self) -> None:
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._lock = threading.Lock()

    def start(self) -> None:
        with self._lock:
            if self._thread is None or not self._thread.is_alive():
                self._stop.clear()
                self._thread = threading.Thread(target=self._loop, name="product-review-requests", daemon=True)
                self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _loop(self) -> None:
        while not self._stop.wait(INTERVAL_SECONDS):
            try:
                send_due_requests()
            except Exception as exc:  # the thread must survive database or mail errors
                logger.error("Review requests pass failed: %s", exc, exc_info=True)


@lru_cache(maxsize=1)
def worker() -> _Worker:
    return _Worker()
