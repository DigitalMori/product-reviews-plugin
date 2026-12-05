from typing import Any, Dict, List, Optional

from fastapi import APIRouter
from sqlalchemy.orm import Session

from app.core.background import PeriodicJob
from app.core.i18n import N_
from app.core.plugins import BasePlugin
from app.plugins.product_reviews import runtime
from app.plugins.product_reviews.config import AUTO_PUBLISH_KEY, REQUEST_CONSENT_KEY, REQUEST_DELAY_KEY, REQUIRE_PURCHASE_KEY
from app.plugins.product_reviews.models import ProductReviewORM, ReviewOptOutORM, ReviewReplyORM, ReviewRequestORM, ReviewVoteORM
from app.plugins.product_reviews.router import MODERATE_PERMISSION
from app.plugins.product_reviews.router import router as product_reviews_router

STOREFRONT_SCRIPT = "product_reviews/templates/storefront.jinja2"
CARDS_SCRIPT = "product_reviews/templates/cards.jinja2"
ADMIN_TEMPLATE = "product_reviews/templates/admin.jinja2"


class ProductReviewsPlugin(BasePlugin):
    """Customer reviews with star ratings on product pages, moderated, with Google rich-result markup."""

    id = "product_reviews"
    name = "Product Reviews"
    version = "1.1.1"
    description = "Verified-buyer product reviews with star ratings, a moderation queue and rich-result markup for Google."
    author = "ZenShop Team"

    def __init__(self) -> None:
        runtime.subscribe()

    def on_uninstall(self, session: Session) -> None:
        runtime.unsubscribe()

    def get_background_jobs(self) -> List[Any]:
        """The core runs this one job, on one worker process per period, only while the plugin is enabled."""
        return [PeriodicJob(name="review-requests", run=runtime.send_due_requests, interval_seconds=600, first_delay_seconds=120)]

    def get_permissions(self) -> List[Dict[str, str]]:
        return [{"code": MODERATE_PERMISSION, "description": N_("Approve, reject and delete product reviews")}]

    def get_models(self) -> List[Any]:
        return [ProductReviewORM, ReviewReplyORM, ReviewVoteORM, ReviewRequestORM, ReviewOptOutORM]

    def get_api_router(self) -> Optional[APIRouter]:
        return product_reviews_router

    def get_storefront_scripts(self) -> List[str]:
        return [STOREFRONT_SCRIPT, CARDS_SCRIPT]

    def get_storefront_hooks(self) -> Dict[str, List[str]]:
        return {"storefront_scripts": [STOREFRONT_SCRIPT, CARDS_SCRIPT]}

    def get_navigation_items(self) -> List[Dict[str, Any]]:
        return [{
            "url": "/backoffice/plugins/product_reviews/reviews",
            "title": N_("Product reviews"),
            "icon": "ti ti-star",
            "active_view": "product_reviews",
            "permission": MODERATE_PERMISSION,
        }]

    def get_backoffice_pages(self) -> List[Dict[str, Any]]:
        return [{"slug": "reviews", "template": ADMIN_TEMPLATE, "permission": MODERATE_PERMISSION, "active_view": "product_reviews"}]

    def get_extra_settings_schema(self) -> List[Dict[str, Any]]:
        return [
            {"key": REQUIRE_PURCHASE_KEY, "label": N_("Only buyers can review"), "type": "boolean", "default": True,
             "description": N_("Only customers with a shipped order of the product can review it, and their review is marked as a verified purchase. Turn it off to let any signed-in customer review.")},
            {"key": AUTO_PUBLISH_KEY, "label": N_("Publish reviews without approval"), "type": "boolean", "default": False,
             "description": N_("Off: every review waits in the moderation queue. Approve or reject by the rules you state, never by how positive a review is.")},
            {"key": REQUEST_DELAY_KEY, "label": N_("Ask for a review after (days)"), "type": "text", "default": "7",
             "description": N_("Days after an order ships before the customer gets an email asking for a review. 0 turns the emails off. From 0 to 60.")},
            {"key": REQUEST_CONSENT_KEY, "label": N_("Ask only customers who accept marketing email"), "type": "boolean", "default": True,
             "description": N_("On: the review request goes only to customers who agreed to marketing email. Whether you may write to the others depends on your legal basis; confirm it before turning this off.")},
        ]
