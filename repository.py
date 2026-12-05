from typing import Dict, List, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.plugins.product_reviews.models import APPROVED, ProductReviewORM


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

    def delete(self, review: ProductReviewORM) -> None:
        self.db.delete(review)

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
