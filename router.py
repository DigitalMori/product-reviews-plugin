"""HTTP adapter of the Product Reviews plugin, mounted under /api/v1/plugins/product_reviews."""

from typing import Any, Dict, Optional

import re

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.exceptions import BusinessRuleViolationError, DomainValidationError, EntityNotFoundError, PermissionDeniedError
from app.core.permissions import get_storefront_user, require_permission
from app.core.rate_limit import InMemoryRateLimiter
from app.db.session import get_db
from app.plugins.product_reviews import core_adapter as core
from app.plugins.product_reviews.models import STATUSES
from app.plugins.product_reviews import runtime
from app.plugins.product_reviews.repository import RequestRepository, ReviewRepository
from app.plugins.product_reviews.service import ReviewService
from app.schemas.user import UserInternal
from app.services.auth.email_verification import ensure_email_verified

router = APIRouter(prefix="/product_reviews", tags=["Plugin: Product Reviews"])

MODERATE_PERMISSION = "product_reviews:moderate"
read_limiter = InMemoryRateLimiter(requests_limit=120, window_seconds=60, name="product_reviews_read")
write_limiter = InMemoryRateLimiter(requests_limit=10, window_seconds=3600, name="product_reviews_write")
vote_limiter = InMemoryRateLimiter(requests_limit=60, window_seconds=3600, name="product_reviews_vote")


def _ids(raw: str, limit: int) -> list:
    """``"1,2,3"`` -> ``[1, 2, 3]``: numbers only, at most ``limit``."""
    out = []
    for part in (raw or "").split(","):
        part = part.strip()
        if part.isdigit() and len(part) <= 9:
            out.append(int(part))
    return out[:limit]


class ReviewPayload(BaseModel):
    rating: int = Field(..., ge=1, le=5)
    title: Optional[str] = Field(default=None, max_length=300)
    body: str = Field(..., max_length=6000)


class ReplyPayload(BaseModel):
    body: str = Field(..., max_length=3000)


class StatusPayload(BaseModel):
    status: str = Field(..., max_length=12)


def get_service(db: Session = Depends(get_db)) -> ReviewService:
    return ReviewService(ReviewRepository(db), core.CoreCustomers(db), core.config_of(db))


def _http(exc: Exception) -> HTTPException:
    if isinstance(exc, EntityNotFoundError):
        return HTTPException(status.HTTP_404_NOT_FOUND, detail=str(exc))
    if isinstance(exc, PermissionDeniedError):
        return HTTPException(status.HTTP_403_FORBIDDEN, detail=str(exc))
    if isinstance(exc, BusinessRuleViolationError):
        return HTTPException(status.HTTP_409_CONFLICT, detail=str(exc))
    return HTTPException(422, detail=str(exc))


_DOMAIN_ERRORS = (EntityNotFoundError, PermissionDeniedError, BusinessRuleViolationError, DomainValidationError)


@router.get("/ratings", dependencies=[Depends(read_limiter)])
def ratings(response: Response, ids: str = Query("", max_length=700), service: ReviewService = Depends(get_service)) -> Dict[str, Any]:
    """Stars of many products in one call, for the cards of a listing: ``{product_id: {average, count}}``."""
    response.headers["Cache-Control"] = "public, max-age=60"
    return service.ratings(_ids(ids, 60))


@router.get("/reviews/votes", dependencies=[Depends(read_limiter)])
def my_votes(ids: str = Query("", max_length=400), user: UserInternal = Depends(get_storefront_user), service: ReviewService = Depends(get_service)) -> Dict[str, Any]:
    return {"voted": service.my_votes(user.id, _ids(ids, 50))}


@router.post("/reviews/{review_id}/helpful", dependencies=[Depends(vote_limiter)])
def mark_helpful(review_id: int, user: UserInternal = Depends(get_storefront_user), service: ReviewService = Depends(get_service)) -> Dict[str, Any]:
    try:
        return {"helpful": service.vote(review_id, user.id, True)}
    except _DOMAIN_ERRORS as exc:
        raise _http(exc)


@router.delete("/reviews/{review_id}/helpful", dependencies=[Depends(vote_limiter)])
def unmark_helpful(review_id: int, user: UserInternal = Depends(get_storefront_user), service: ReviewService = Depends(get_service)) -> Dict[str, Any]:
    try:
        return {"helpful": service.vote(review_id, user.id, False)}
    except _DOMAIN_ERRORS as exc:
        raise _http(exc)


@router.get("/products/{product_id}/reviews", dependencies=[Depends(read_limiter)])
def published_reviews(product_id: int, limit: int = Query(10, ge=1, le=50), offset: int = Query(0, ge=0, le=100000), service: ReviewService = Depends(get_service)) -> Dict[str, Any]:
    return service.published(product_id, limit, offset)


@router.get("/products/{product_id}/reviews/eligibility", dependencies=[Depends(read_limiter)])
def eligibility(product_id: int, user: UserInternal = Depends(get_storefront_user), service: ReviewService = Depends(get_service)) -> Dict[str, Any]:
    try:
        return service.eligibility(user.id, product_id)
    except _DOMAIN_ERRORS as exc:
        raise _http(exc)


@router.post("/products/{product_id}/reviews", status_code=status.HTTP_201_CREATED, dependencies=[Depends(write_limiter)])
def submit_review(product_id: int, payload: ReviewPayload, user: UserInternal = Depends(get_storefront_user), service: ReviewService = Depends(get_service)) -> Dict[str, Any]:
    ensure_email_verified(user)
    try:
        review = service.submit(user.id, product_id, payload.rating, payload.title, payload.body, getattr(user, "first_name", None), getattr(user, "last_name", None))
    except _DOMAIN_ERRORS as exc:
        raise _http(exc)
    return {"id": review.id, "status": review.status}


@router.delete("/reviews/{review_id}", dependencies=[Depends(write_limiter)])
def delete_own_review(review_id: int, user: UserInternal = Depends(get_storefront_user), service: ReviewService = Depends(get_service)) -> Dict[str, bool]:
    try:
        service.delete(review_id, user_id=user.id)
    except _DOMAIN_ERRORS as exc:
        raise _http(exc)
    return {"deleted": True}


@router.get("/admin/reviews", dependencies=[Depends(require_permission(MODERATE_PERMISSION))])
def admin_list(status_filter: Optional[str] = Query(None, alias="status", max_length=12), limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0, le=100000), db: Session = Depends(get_db), service: ReviewService = Depends(get_service)) -> Dict[str, Any]:
    if status_filter and status_filter not in STATUSES:
        raise HTTPException(422, detail="Unknown status.")
    repo = ReviewRepository(db)
    rows = repo.listing(status_filter, limit, offset)
    names = core.product_names(db, sorted({r.product_id for r in rows}))
    return {
        "counts": repo.count_by_status(),
        "reviews": [
            {**view, "status": r.status, "product_id": r.product_id, "product": names.get(r.product_id, ""), "created_at": r.created_at.isoformat() if r.created_at else None}
            for r, view in zip(rows, service.views(rows))
        ],
    }


@router.post("/admin/reviews/{review_id}/status", dependencies=[Depends(require_permission(MODERATE_PERMISSION))])
def admin_moderate(review_id: int, payload: StatusPayload, service: ReviewService = Depends(get_service)) -> Dict[str, Any]:
    try:
        review = service.moderate(review_id, payload.status)
    except _DOMAIN_ERRORS as exc:
        raise _http(exc)
    return {"id": review.id, "status": review.status}


@router.put("/admin/reviews/{review_id}/reply", dependencies=[Depends(require_permission(MODERATE_PERMISSION))])
def admin_reply(review_id: int, payload: ReplyPayload, service: ReviewService = Depends(get_service)) -> Dict[str, Any]:
    try:
        return service.reply(review_id, payload.body)
    except _DOMAIN_ERRORS as exc:
        raise _http(exc)


@router.delete("/admin/reviews/{review_id}/reply", dependencies=[Depends(require_permission(MODERATE_PERMISSION))])
def admin_remove_reply(review_id: int, service: ReviewService = Depends(get_service)) -> Dict[str, bool]:
    try:
        service.remove_reply(review_id)
    except _DOMAIN_ERRORS as exc:
        raise _http(exc)
    return {"deleted": True}


@router.delete("/admin/reviews/{review_id}", dependencies=[Depends(require_permission(MODERATE_PERMISSION))])
def admin_delete(review_id: int, service: ReviewService = Depends(get_service)) -> Dict[str, bool]:
    try:
        service.delete(review_id)
    except _DOMAIN_ERRORS as exc:
        raise _http(exc)
    return {"deleted": True}


TOKEN_RE = re.compile(r"^[0-9a-f]{48}$")
UNSUBSCRIBE_TEMPLATE = "product_reviews/templates/unsubscribe.jinja2"


def _unsubscribe_page(request: Request, mode: str) -> HTMLResponse:
    from app.core.i18n import get_current_locale
    from app.routes.web_common import templates
    response = templates.TemplateResponse(request=request, name=UNSUBSCRIBE_TEMPLATE, context={"mode": mode, "lang": get_current_locale()})
    response.headers["Cache-Control"] = "no-store"
    return response


def _request_of(token: str, db: Session):
    found = RequestRepository(db).by_token(token) if TOKEN_RE.fullmatch(token or "") else None
    if found is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Not found.")
    return found


@router.get("/unsubscribe/{token}", response_class=HTMLResponse, include_in_schema=False, dependencies=[Depends(read_limiter)])
def unsubscribe_page(token: str, request: Request, db: Session = Depends(get_db)) -> HTMLResponse:
    _request_of(token, db)
    return _unsubscribe_page(request, "confirm")


@router.post("/unsubscribe/{token}", response_class=HTMLResponse, include_in_schema=False, dependencies=[Depends(read_limiter)])
def unsubscribe(token: str, request: Request, db: Session = Depends(get_db)) -> HTMLResponse:
    """Needs a POST (the page's button): a mail scanner that merely opens the link must not unsubscribe anyone."""
    found = _request_of(token, db)
    repo = RequestRepository(db)
    repo.opt_out(found.user_id)
    repo.commit()
    return _unsubscribe_page(request, "done")


@router.post("/admin/requests/run", dependencies=[Depends(require_permission(MODERATE_PERMISSION))])
def admin_run_requests() -> Dict[str, int]:
    """One pass of the review requests that are due, to see the outcome right away."""
    result = runtime.send_due_requests()
    if result is None:
        raise HTTPException(status.HTTP_409_CONFLICT, detail="The plugin is disabled.")
    return {"sent": result.sent, "skipped": result.skipped}


@router.get("/admin/requests", dependencies=[Depends(require_permission(MODERATE_PERMISSION))])
def admin_requests(db: Session = Depends(get_db)) -> Dict[str, int]:
    return RequestRepository(db).counts()
