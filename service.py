"""Review rules: who may review, what is stored, what the summary says (no framework)."""

import re
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional, Protocol

from app.core.exceptions import BusinessRuleViolationError, DomainValidationError, EntityNotFoundError, PermissionDeniedError
from app.core.utils import utc_now
from app.plugins.product_reviews.config import ReviewConfig
from app.plugins.product_reviews.models import APPROVED, PENDING, REJECTED, STATUSES, ProductReviewORM
from app.plugins.product_reviews.repository import ReviewRepository

TITLE_MAX = 120
BODY_MIN = 10
BODY_MAX = 2000
REPLY_MIN = 2
REPLY_MAX = 1000
RATINGS_MAX_IDS = 60
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


class ICustomers(Protocol):
    def purchase_order(self, user_id: int, product_id: int) -> Optional[int]:
        """Id of an order of ``user_id`` that shipped ``product_id`` (not cancelled or refunded), else ``None``."""

    def product_exists(self, product_id: int) -> bool: ...


def clean_text(value: Any, limit: int) -> str:
    text = _CONTROL.sub("", str(value or "")).replace("\r\n", "\n").strip()
    return "\n".join(" ".join(line.split()) for line in text.split("\n"))[:limit]


def display_name(first: Optional[str], last: Optional[str], fallback: str) -> str:
    """"Mario R.": a first name and the initial of the surname, never more."""
    first, last = (first or "").strip(), (last or "").strip()
    if not first:
        return fallback
    return f"{first[:40]} {last[0].upper()}." if last else first[:40]


def summarize(counts: Dict[int, int]) -> Dict[str, Any]:
    total = sum(counts.values())
    average = round(sum(rating * n for rating, n in counts.items()) / total, 1) if total else 0.0
    return {"count": total, "average": average, "distribution": {str(r): counts.get(r, 0) for r in range(5, 0, -1)}}


class ReviewService:
    def __init__(
        self, reviews: ReviewRepository, customers: ICustomers, config: ReviewConfig,
        clock: Callable[[], datetime] = utc_now, anonymous_label: str = "Customer",
    ):
        self._reviews, self._customers, self._config = reviews, customers, config
        self._clock, self._anonymous = clock, anonymous_label

    def eligibility(self, user_id: int, product_id: int) -> Dict[str, Any]:
        if not self._customers.product_exists(product_id):
            raise EntityNotFoundError("Product not found.")
        existing = self._reviews.by_user(product_id, user_id)
        if existing is not None:
            return {"can_review": False, "reason": "already_reviewed", "status": existing.status}
        if self._config.require_purchase and self._customers.purchase_order(user_id, product_id) is None:
            return {"can_review": False, "reason": "purchase_required"}
        return {"can_review": True, "reason": None}

    def submit(self, user_id: int, product_id: int, rating: Any, title: Any, body: Any, first_name: Optional[str], last_name: Optional[str]) -> ProductReviewORM:
        state = self.eligibility(user_id, product_id)
        if state["reason"] == "already_reviewed":
            raise BusinessRuleViolationError("You have already reviewed this product.")
        if state["reason"] == "purchase_required":
            raise PermissionDeniedError("Only customers who bought this product can review it.")
        try:
            stars = int(rating)
        except (TypeError, ValueError):
            raise DomainValidationError("The rating must be a number from 1 to 5.")
        if not 1 <= stars <= 5:
            raise DomainValidationError("The rating must be a number from 1 to 5.")
        text, heading = clean_text(body, BODY_MAX), clean_text(title, TITLE_MAX).replace("\n", " ")
        if len(text) < BODY_MIN:
            raise DomainValidationError("The review is too short.")
        order_id = self._customers.purchase_order(user_id, product_id)
        review = self._reviews.add(ProductReviewORM(
            product_id=product_id, user_id=user_id, order_id=order_id, rating=stars, title=heading or None, body=text,
            author_name=display_name(first_name, last_name, self._anonymous), verified_purchase=order_id is not None,
            status=APPROVED if self._config.auto_publish else PENDING, created_at=self._clock(),
        ))
        self._reviews.commit()
        return review

    def moderate(self, review_id: int, status: str) -> ProductReviewORM:
        if status not in (APPROVED, REJECTED, PENDING):
            raise DomainValidationError(f"Status must be one of {', '.join(STATUSES)}.")
        review = self._reviews.get(review_id)
        if review is None:
            raise EntityNotFoundError("Review not found.")
        review.status, review.moderated_at = status, self._clock()
        self._reviews.commit()
        return review

    def delete(self, review_id: int, user_id: Optional[int] = None) -> None:
        """Staff delete any review; a customer (``user_id``) only their own."""
        review = self._reviews.get(review_id)
        if review is None or (user_id is not None and review.user_id != user_id):
            raise EntityNotFoundError("Review not found.")
        self._reviews.delete(review)
        self._reviews.commit()

    def published(self, product_id: int, limit: int = 10, offset: int = 0) -> Dict[str, Any]:
        items = self._reviews.approved(product_id, min(max(limit, 1), 50), max(offset, 0))
        return {"summary": summarize(self._reviews.summary(product_id)), "reviews": self.views(items)}

    def views(self, reviews: List[ProductReviewORM]) -> List[Dict[str, Any]]:
        """Public view of each review plus the shop's reply and the helpful count (read in two queries, not per review)."""
        ids = [r.id for r in reviews]
        replies, helpful = self._reviews.replies(ids), self._reviews.helpful_counts(ids)
        out = []
        for review in reviews:
            view = self.public_view(review)
            reply = replies.get(review.id)
            view["reply"] = {"body": reply.body, "date": reply.replied_at.date().isoformat()} if reply else None
            view["helpful"] = helpful.get(review.id, 0)
            out.append(view)
        return out

    def ratings(self, product_ids: List[int]) -> Dict[str, Dict[str, Any]]:
        """Average and count of the published reviews of up to ``RATINGS_MAX_IDS`` products (for the listing cards)."""
        ids = list(dict.fromkeys(i for i in product_ids if isinstance(i, int) and i > 0))[:RATINGS_MAX_IDS]
        return {str(pid): {"average": round(avg, 1), "count": count} for pid, (count, avg) in self._reviews.ratings(ids).items() if count}

    def reply(self, review_id: int, body: Any) -> Dict[str, Any]:
        review = self._reviews.get(review_id)
        if review is None:
            raise EntityNotFoundError("Review not found.")
        text = clean_text(body, REPLY_MAX)
        if len(text) < REPLY_MIN:
            raise DomainValidationError("The reply is too short.")
        now = self._clock()
        self._reviews.set_reply(review_id, text, now)
        self._reviews.commit()
        return {"body": text, "date": now.date().isoformat()}

    def remove_reply(self, review_id: int) -> None:
        if self._reviews.get(review_id) is None:
            raise EntityNotFoundError("Review not found.")
        self._reviews.remove_reply(review_id)
        self._reviews.commit()

    def vote(self, review_id: int, user_id: int, helpful: bool = True) -> int:
        """Mark a published review of someone else as helpful (or take the vote back); returns the new count."""
        review = self._reviews.get(review_id)
        if review is None or review.status != APPROVED:
            raise EntityNotFoundError("Review not found.")
        if review.user_id == user_id:
            raise BusinessRuleViolationError("You cannot vote for your own review.")
        if helpful:
            self._reviews.add_vote(review_id, user_id, self._clock())
        else:
            self._reviews.remove_vote(review_id, user_id)
        self._reviews.commit()
        return self._reviews.helpful_counts([review_id]).get(review_id, 0)

    def my_votes(self, user_id: int, review_ids: List[int]) -> List[int]:
        return sorted(self._reviews.voted(user_id, review_ids[:50]))

    @staticmethod
    def public_view(review: ProductReviewORM) -> Dict[str, Any]:
        return {
            "id": review.id, "rating": review.rating, "title": review.title, "body": review.body, "author": review.author_name,
            "verified": bool(review.verified_purchase), "date": review.created_at.date().isoformat() if review.created_at else None,
        }
