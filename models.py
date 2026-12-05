"""Product reviews (the plugin owns its table)."""

from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint

from app.core.utils import utc_now
from app.db.base import Base

PENDING = "PENDING"
APPROVED = "APPROVED"
REJECTED = "REJECTED"
STATUSES = (PENDING, APPROVED, REJECTED)


class ProductReviewORM(Base):
    __tablename__ = "product_reviews"
    __table_args__ = (UniqueConstraint("product_id", "user_id", name="uq_product_review_user"),)

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    product_id = Column(Integer, ForeignKey("products.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)  # erased with the account
    order_id = Column(Integer, nullable=True)  # the order that made it a verified purchase
    rating = Column(Integer, nullable=False)  # 1..5
    title = Column(String(120), nullable=True)
    body = Column(Text, nullable=False)
    author_name = Column(String(80), nullable=False)  # "Mario R.": the full name is never published
    verified_purchase = Column(Boolean, nullable=False, default=False)
    status = Column(String(12), nullable=False, default=PENDING, index=True)
    created_at = Column(DateTime, nullable=False, default=utc_now)
    moderated_at = Column(DateTime, nullable=True)


class ReviewReplyORM(Base):
    """The shop's public answer to a review (one per review; shown only while the review is published)."""

    __tablename__ = "product_review_replies"

    review_id = Column(Integer, ForeignKey("product_reviews.id", ondelete="CASCADE"), primary_key=True)
    body = Column(Text, nullable=False)
    replied_at = Column(DateTime, nullable=False, default=utc_now)


class ReviewVoteORM(Base):
    """A customer's "helpful" vote: one per customer per review, erased with the account or the review."""

    __tablename__ = "product_review_votes"

    review_id = Column(Integer, ForeignKey("product_reviews.id", ondelete="CASCADE"), primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True, index=True)
    created_at = Column(DateTime, nullable=False, default=utc_now)


SCHEDULED = "SCHEDULED"
SENT = "SENT"
SKIPPED = "SKIPPED"


class ReviewRequestORM(Base):
    """The "how was it?" email of one order: scheduled when it ships, sent once."""

    __tablename__ = "product_review_requests"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    order_id = Column(Integer, ForeignKey("orders.id", ondelete="CASCADE"), nullable=False, unique=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    token = Column(String(64), nullable=False, unique=True, index=True)  # unguessable: the unsubscribe link
    status = Column(String(12), nullable=False, default=SCHEDULED, index=True)
    due_at = Column(DateTime, nullable=False, index=True)
    sent_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, nullable=False, default=utc_now)


class ReviewOptOutORM(Base):
    """Customers who asked not to receive review requests (survives later orders)."""

    __tablename__ = "product_review_optouts"

    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    created_at = Column(DateTime, nullable=False, default=utc_now)
