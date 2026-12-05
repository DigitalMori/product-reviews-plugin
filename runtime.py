"""Composition root: the order event subscription and the job that sends the review requests that fall due."""

import logging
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
