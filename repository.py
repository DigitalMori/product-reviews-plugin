from datetime import datetime
from typing import Dict, Iterable, List, Optional, Set, Tuple

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.plugins.product_reviews.models import APPROVED, ProductReviewORM, ReviewReplyORM, ReviewVoteORM


class ReviewRepository:
    def __init__(self, db: Session):
        self.db = db

    def get(self, review_id: int) -> Optional[ProductReviewORM]:
        return self.db.get(ProductReviewORM, review_id)

    def by_user(self, product_id: int, user_id: int) -> Optional[ProductReviewORM]:
        return self.db.query(ProductReviewORM).filter_by(product_id=product_id, user_id=user_id).first()

    def approved(self, product_id: int, limit: int, offset: int) -> List[ProductReviewORM]:
        return (
            self.db.query(ProductReviewORM).filter_by(product_id=product_id, status=APPROVED)
            .order_by(ProductReviewORM.created_at.desc(), ProductReviewORM.id.desc()).offset(offset).limit(limit).all()
        )

    def summary(self, product_id: int) -> Dict[int, int]:
        """``{rating: how many approved reviews}`` of one product."""
        rows = (
            self.db.query(ProductReviewORM.rating, func.count(ProductReviewORM.id))
            .filter_by(product_id=product_id, status=APPROVED).group_by(ProductReviewORM.rating).all()
        )
        return {int(rating): int(count) for rating, count in rows}

    def listing(self, status: Optional[str], limit: int, offset: int) -> List[ProductReviewORM]:
        query = self.db.query(ProductReviewORM)
        if status:
            query = query.filter_by(status=status)
        return query.order_by(ProductReviewORM.created_at.desc(), ProductReviewORM.id.desc()).offset(offset).limit(limit).all()

    def count_by_status(self) -> Dict[str, int]:
        rows = self.db.query(ProductReviewORM.status, func.count(ProductReviewORM.id)).group_by(ProductReviewORM.status).all()
        return {status: int(count) for status, count in rows}

    def add(self, review: ProductReviewORM) -> ProductReviewORM:
        self.db.add(review)
        return review

    def ratings(self, product_ids: Iterable[int]) -> Dict[int, Tuple[int, float]]:
        """``{product_id: (approved reviews, average)}`` of many products at once (products without reviews are absent)."""
        ids = list(product_ids)
        if not ids:
            return {}
        rows = (
            self.db.query(ProductReviewORM.product_id, func.count(ProductReviewORM.id), func.avg(ProductReviewORM.rating))
            .filter(ProductReviewORM.product_id.in_(ids), ProductReviewORM.status == APPROVED).group_by(ProductReviewORM.product_id).all()
        )
        return {int(pid): (int(count), float(avg)) for pid, count, avg in rows}

    def replies(self, review_ids: Iterable[int]) -> Dict[int, ReviewReplyORM]:
        ids = list(review_ids)
        if not ids:
            return {}
        return {r.review_id: r for r in self.db.query(ReviewReplyORM).filter(ReviewReplyORM.review_id.in_(ids)).all()}

    def set_reply(self, review_id: int, body: str, at: datetime) -> None:
        reply = self.db.get(ReviewReplyORM, review_id)
        if reply is None:
            self.db.add(ReviewReplyORM(review_id=review_id, body=body, replied_at=at))
        else:
            reply.body, reply.replied_at = body, at

    def remove_reply(self, review_id: int) -> bool:
        reply = self.db.get(ReviewReplyORM, review_id)
        if reply is not None:
            self.db.delete(reply)
        return reply is not None

    def helpful_counts(self, review_ids: Iterable[int]) -> Dict[int, int]:
        ids = list(review_ids)
        if not ids:
            return {}
        rows = (
            self.db.query(ReviewVoteORM.review_id, func.count(ReviewVoteORM.user_id))
            .filter(ReviewVoteORM.review_id.in_(ids)).group_by(ReviewVoteORM.review_id).all()
        )
        return {int(rid): int(count) for rid, count in rows}

    def voted(self, user_id: int, review_ids: Iterable[int]) -> Set[int]:
        ids = list(review_ids)
        if not ids:
            return set()
        rows = self.db.query(ReviewVoteORM.review_id).filter(ReviewVoteORM.user_id == user_id, ReviewVoteORM.review_id.in_(ids)).all()
        return {int(r[0]) for r in rows}

    def add_vote(self, review_id: int, user_id: int, at: datetime) -> None:
        if self.db.get(ReviewVoteORM, (review_id, user_id)) is None:
            self.db.add(ReviewVoteORM(review_id=review_id, user_id=user_id, created_at=at))

    def remove_vote(self, review_id: int, user_id: int) -> None:
        vote = self.db.get(ReviewVoteORM, (review_id, user_id))
        if vote is not None:
            self.db.delete(vote)

    def delete(self, review: ProductReviewORM) -> None:
        # Explicit, so it does not depend on the database enforcing the foreign-key cascade.
        self.db.query(ReviewVoteORM).filter_by(review_id=review.id).delete()
        self.db.query(ReviewReplyORM).filter_by(review_id=review.id).delete()
        self.db.delete(review)

    def flush(self) -> None:
        self.db.flush()

    def commit(self) -> None:
        self.db.commit()


class RequestRepository:
    """Review-request emails and the customers who opted out of them."""

    def __init__(self, db: Session):
        self.db = db

    def for_order(self, order_id: int):
        from app.plugins.product_reviews.models import ReviewRequestORM
        return self.db.query(ReviewRequestORM).filter_by(order_id=order_id).first()

    def by_token(self, token: str):
        from app.plugins.product_reviews.models import ReviewRequestORM
        return self.db.query(ReviewRequestORM).filter_by(token=token).first()

    def scheduled(self, limit: int = 100):
        from app.plugins.product_reviews.models import SCHEDULED, ReviewRequestORM
        return self.db.query(ReviewRequestORM).filter_by(status=SCHEDULED).order_by(ReviewRequestORM.due_at).limit(limit).all()

    def counts(self) -> Dict[str, int]:
        from app.plugins.product_reviews.models import ReviewRequestORM
        rows = self.db.query(ReviewRequestORM.status, func.count(ReviewRequestORM.id)).group_by(ReviewRequestORM.status).all()
        return {status: int(count) for status, count in rows}

    def opted_out(self, user_id: int) -> bool:
        from app.plugins.product_reviews.models import ReviewOptOutORM
        return self.db.get(ReviewOptOutORM, user_id) is not None

    def opt_out(self, user_id: int) -> None:
        from app.plugins.product_reviews.models import ReviewOptOutORM
        if not self.opted_out(user_id):
            self.db.add(ReviewOptOutORM(user_id=user_id))

    def add(self, request) -> object:
        self.db.add(request)
        return request

    def commit(self) -> None:
        self.db.commit()
