"""The only module of the plugin that touches ZenShop internals (orders, products, store settings)."""

from typing import Any, Dict, List, Optional

from app.core.collaborators import get_plugin_manager
from app.core.config import settings
from app.core.uow import SqlAlchemyUnitOfWork
from app.db.models import OrderItemORM, OrderORM, ProductORM, UserORM
from app.plugins.product_reviews.config import ReviewConfig
from app.plugins.product_reviews.models import ProductReviewORM
from app.plugins.product_reviews.request_mailer import RequestMailer
from app.plugins.product_reviews.requests import OrderInfo, Recipient

PLUGIN_ID = "product_reviews"


def unit_of_work() -> SqlAlchemyUnitOfWork:
    return SqlAlchemyUnitOfWork()


def plugin_enabled(session: Any) -> bool:
    return get_plugin_manager().is_enabled(PLUGIN_ID, session=session)

SHIPPED_STATUSES = ("shipped", "completed")


def config_of(session: Any) -> ReviewConfig:
    from app.repositories.settings import SettingsRepository
    return ReviewConfig.from_settings(getattr(SettingsRepository(session).get_settings(1), "extra_settings", None) or {})


class CoreCustomers:
    def __init__(self, session: Any):
        self._session = session

    def purchase_order(self, user_id: int, product_id: int) -> Optional[int]:
        row = (
            self._session.query(OrderORM.id).join(OrderItemORM, OrderItemORM.order_id == OrderORM.id)
            .filter(OrderORM.user_id == user_id, OrderItemORM.product_id == product_id, OrderORM.status.in_(SHIPPED_STATUSES))
            .order_by(OrderORM.id.desc()).first()
        )
        return row[0] if row else None

    def product_exists(self, product_id: int) -> bool:
        product = self._session.get(ProductORM, product_id)
        return product is not None and bool(product.is_active) and getattr(product, "archived_at", None) is None


def product_names(session: Any, product_ids: List[int]) -> Dict[int, str]:
    if not product_ids:
        return {}
    return {pid: name for pid, name in session.query(ProductORM.id, ProductORM.name).filter(ProductORM.id.in_(product_ids)).all()}


class CoreOrders:
    def __init__(self, session: Any):
        self._session = session

    def info(self, order_id: int) -> Optional[OrderInfo]:
        order = self._session.get(OrderORM, order_id)
        if order is None:
            return None
        rows = (
            self._session.query(ProductORM.id, ProductORM.name)
            .join(OrderItemORM, OrderItemORM.product_id == ProductORM.id)
            .filter(OrderItemORM.order_id == order_id, ProductORM.is_active.is_(True), ProductORM.archived_at.is_(None))
            .order_by(OrderItemORM.id).all()
        )
        seen, products = set(), []
        for pid, name in rows:
            if pid not in seen:
                seen.add(pid)
                products.append((pid, name))
        return OrderInfo(order_id=order.id, user_id=order.user_id, status=order.status, products=products)

    def unreviewed(self, user_id: int, product_ids: List[int]) -> List[int]:
        if not product_ids:
            return []
        done = {pid for (pid,) in self._session.query(ProductReviewORM.product_id).filter(ProductReviewORM.user_id == user_id, ProductReviewORM.product_id.in_(product_ids))}
        return [pid for pid in product_ids if pid not in done]


class CoreRecipients:
    def __init__(self, session: Any):
        self._session = session

    def recipient(self, user_id: int, needs_marketing_consent: bool) -> Optional[Recipient]:
        """Active customers with a verified address (and, when required, marketing consent); nobody else."""
        user = self._session.get(UserORM, user_id)
        if user is None or not user.is_active or not user.email or user.email_verified_at is None:
            return None
        if needs_marketing_consent and not user.newsletter_opt_in:
            return None
        from app.repositories.settings import SettingsRepository
        from app.services.email.recipient_locale import store_recipient_locale_resolver
        locale = store_recipient_locale_resolver(self._session, SettingsRepository(self._session).get_settings(1)).resolve(user_id=user_id)
        return Recipient(email=user.email, name=user.first_name or "", locale=locale)


def mailer_for(session: Any) -> RequestMailer:
    import app.services.email as email_module
    from app.repositories.settings import SettingsRepository
    from app.services.email.models import EmailMessage
    store = SettingsRepository(session).get_settings(1)
    return RequestMailer(
        deliver=email_module.get_email_service(db=session).send, message_factory=EmailMessage,
        base_url=str(settings.PUBLIC_BASE_URL), store_name=str(getattr(store, "store_name", "") or ""),
    )
