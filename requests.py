"""Review request emails: scheduled when an order ships, sent once, only to customers who may be written to."""

import logging
import secrets
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, List, Optional, Protocol

from app.core.utils import utc_now
from app.plugins.product_reviews.config import ReviewConfig
from app.plugins.product_reviews.models import SCHEDULED, SENT, SKIPPED, ReviewRequestORM
from app.plugins.product_reviews.repository import RequestRepository

logger = logging.getLogger(__name__)

SHIPPED_STATUSES = ("shipped", "completed")
MAX_PRODUCTS = 3


def as_utc(moment: datetime) -> datetime:
    """Database datetimes come back naive (they are stored in UTC): make every comparison timezone-aware."""
    return moment if moment.tzinfo is not None else moment.replace(tzinfo=timezone.utc)


@dataclass
class OrderInfo:
    order_id: int
    user_id: int
    status: str
    products: List[Any] = field(default_factory=list)  # [(product_id, name)] of live products


@dataclass
class Recipient:
    email: str
    name: str
    locale: Optional[str] = None


class IOrders(Protocol):
    def info(self, order_id: int) -> Optional[OrderInfo]: ...
    def unreviewed(self, user_id: int, product_ids: List[int]) -> List[int]:
        """The ids among ``product_ids`` the customer has not reviewed yet."""


class ICustomers(Protocol):
    def recipient(self, user_id: int, needs_marketing_consent: bool) -> Optional[Recipient]: ...


class IRequestMailer(Protocol):
    def send(self, recipient: Recipient, products: List[Any], token: str) -> None: ...


@dataclass
class PassResult:
    sent: int = 0
    skipped: int = 0


class RequestScheduler:
    """``order.status_changed`` -> one scheduled request per order."""

    def __init__(self, requests: RequestRepository, orders: IOrders, config: ReviewConfig, clock: Callable[[], datetime] = utc_now):
        self._requests, self._orders, self._config, self._clock = requests, orders, config, clock

    def on_order_status_changed(self, order_id: int, new_status: str, **_: Any) -> None:
        if self._config.request_delay_days <= 0 or new_status not in SHIPPED_STATUSES or self._requests.for_order(order_id) is not None:
            return
        order = self._orders.info(order_id)
        if order is None:
            return
        now = self._clock()
        self._requests.add(ReviewRequestORM(
            order_id=order_id, user_id=order.user_id, token=secrets.token_hex(24), status=SCHEDULED,
            due_at=now + timedelta(days=self._config.request_delay_days), created_at=now,
        ))
        self._requests.commit()


class RequestService:
    def __init__(
        self, requests: RequestRepository, orders: IOrders, customers: ICustomers, mailer: IRequestMailer,
        config: ReviewConfig, clock: Callable[[], datetime] = utc_now,
    ):
        self._requests, self._orders, self._customers, self._mailer = requests, orders, customers, mailer
        self._config, self._clock = config, clock

    def run(self, limit: int = 100) -> PassResult:
        result, now = PassResult(), as_utc(self._clock())
        for request in self._requests.scheduled(limit):
            if as_utc(request.due_at) > now:
                continue
            if self._deliver(request):
                result.sent += 1
            else:
                result.skipped += 1
        self._requests.commit()
        return result

    def _deliver(self, request: ReviewRequestORM) -> bool:
        order = self._orders.info(request.order_id)
        if order is None or order.status not in SHIPPED_STATUSES or self._requests.opted_out(request.user_id):
            request.status = SKIPPED
            return False
        recipient = self._customers.recipient(request.user_id, self._config.request_requires_consent)
        wanted = set(self._orders.unreviewed(request.user_id, [pid for pid, _ in order.products]))
        products = [(pid, name) for pid, name in order.products if pid in wanted][:MAX_PRODUCTS]
        if recipient is None or not products:
            request.status = SKIPPED
            return False
        request.status, request.sent_at = SENT, self._clock()  # recorded before sending: a failing mail server never causes a flood
        self._requests.commit()
        try:
            self._mailer.send(recipient, products, request.token)
        except Exception:
            logger.error("Review request for order %s could not be sent.", request.order_id, exc_info=True)
        return True
