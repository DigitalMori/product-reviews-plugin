import json
from datetime import datetime
from types import SimpleNamespace

import pytest

from app.core.exceptions import BusinessRuleViolationError, DomainValidationError, EntityNotFoundError, PermissionDeniedError
from app.plugins.product_reviews.config import ReviewConfig
from app.plugins.product_reviews.models import APPROVED, PENDING, REJECTED
from app.plugins.product_reviews.service import ReviewService, clean_text, display_name, summarize

NOW = datetime(2026, 12, 5, 12, 0)


class FakeRepo:
    def __init__(self): self.rows, self.next = [], 1
    def get(self, i): return next((r for r in self.rows if r.id == i), None)
    def by_user(self, pid, uid): return next((r for r in self.rows if r.product_id == pid and r.user_id == uid), None)
    def approved(self, pid, limit, offset): return [r for r in self.rows if r.product_id == pid and r.status == APPROVED][offset:offset + limit]
    def summary(self, pid):
        out = {}
        for r in self.rows:
            if r.product_id == pid and r.status == APPROVED: out[r.rating] = out.get(r.rating, 0) + 1
        return out
    def add(self, r): r.id = self.next; self.next += 1; self.rows.append(r); return r
    def delete(self, r): self.rows.remove(r)
    def commit(self): pass


class Customers:
    def __init__(self, bought=True, exists=True): self.bought, self.exists = bought, exists
    def purchase_order(self, uid, pid): return 42 if self.bought else None
    def product_exists(self, pid): return self.exists


def _service(config=ReviewConfig(), **kw):
    repo = FakeRepo()
    return repo, ReviewService(repo, Customers(**kw), config, clock=lambda: NOW)


BODY = "Soft, well made and arrived quickly."


def test_a_buyer_review_waits_for_approval_and_is_marked_verified():
    repo, service = _service()
    review = service.submit(1, 5, 5, "  Great  ", BODY, "Mario", "Rossi")
    assert (review.status, review.verified_purchase, review.order_id, review.author_name, review.title) == (PENDING, True, 42, "Mario R.", "Great")
    assert service.published(5)["reviews"] == []
    service.moderate(review.id, APPROVED)
    assert service.published(5)["summary"] == {"count": 1, "average": 5.0, "distribution": {"5": 1, "4": 0, "3": 0, "2": 0, "1": 0}}


def test_auto_publish_setting():
    _, service = _service(ReviewConfig(auto_publish=True))
    assert service.submit(1, 5, 4, None, BODY, "A", None).status == APPROVED


def test_only_buyers_review_unless_the_store_allows_everyone():
    _, service = _service(bought=False)
    with pytest.raises(PermissionDeniedError):
        service.submit(1, 5, 5, None, BODY, "A", "B")
    assert service.eligibility(1, 5) == {"can_review": False, "reason": "purchase_required"}
    _, open_service = _service(ReviewConfig(require_purchase=False), bought=False)
    review = open_service.submit(1, 5, 3, None, BODY, "A", "B")
    assert review.verified_purchase is False  # reviewed, but never badged as a purchase


def test_one_review_per_customer_per_product_and_unknown_products():
    _, service = _service()
    service.submit(1, 5, 5, None, BODY, "A", "B")
    with pytest.raises(BusinessRuleViolationError):
        service.submit(1, 5, 4, None, BODY, "A", "B")
    assert service.eligibility(1, 5)["reason"] == "already_reviewed"
    _, ghost = _service(exists=False)
    with pytest.raises(EntityNotFoundError):
        ghost.eligibility(1, 5)


@pytest.mark.parametrize("rating,body", [(0, BODY), (6, BODY), ("x", BODY), (5, "short"), (5, "   \x00  ")])
def test_invalid_ratings_and_bodies_are_refused(rating, body):
    _, service = _service()
    with pytest.raises(DomainValidationError):
        service.submit(1, 5, rating, None, body, "A", "B")


def test_moderation_and_deletion_rules():
    repo, service = _service()
    review = service.submit(1, 5, 5, None, BODY, "A", "B")
    with pytest.raises(DomainValidationError):
        service.moderate(review.id, "WHATEVER")
    assert service.moderate(review.id, REJECTED).status == REJECTED
    with pytest.raises(EntityNotFoundError):
        service.delete(review.id, user_id=2)  # not theirs
    service.delete(review.id, user_id=1)
    assert repo.rows == []


def test_public_view_never_exposes_the_customer():
    _, service = _service(ReviewConfig(auto_publish=True))
    service.submit(7, 5, 5, "t", BODY, "Mario", "Rossi")
    view = service.published(5)["reviews"][0]
    assert set(view) == {"id", "rating", "title", "body", "author", "verified", "date"} and view["author"] == "Mario R."


def test_helpers():
    assert display_name(None, "R", "Customer") == "Customer" and display_name("Ann", None, "x") == "Ann" and display_name("ann", "lee", "x") == "ann L."
    assert clean_text("a\x00b \r\n  c   d ", 100) == "ab\nc d" and len(clean_text("x" * 50, 10)) == 10
    assert summarize({}) == {"count": 0, "average": 0.0, "distribution": {"5": 0, "4": 0, "3": 0, "2": 0, "1": 0}}
    assert summarize({5: 1, 4: 1})["average"] == 4.5


def test_config_defaults_are_the_cautious_ones():
    assert ReviewConfig.from_settings({}) == ReviewConfig(auto_publish=False, require_purchase=True)
    assert ReviewConfig.from_settings({"product_reviews_auto_publish": "true", "product_reviews_require_purchase": "0"}) == ReviewConfig(True, False)


@pytest.mark.parametrize("code", ["it", "de", "es", "fr"])
def test_every_visible_string_is_translated(code):
    import re
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent
    found = set(re.findall(r'N_\("((?:[^"\\]|\\.)*)"\)', (root / "plugin.py").read_text(encoding="utf-8")))
    found |= set(re.findall(r'\bt\("((?:[^"\\]|\\.)*)"\)', (root / "request_mailer.py").read_text(encoding="utf-8")))
    found |= set(re.findall(r"\bt\('((?:[^'\\]|\\.)*)'\)", (root / "request_mailer.py").read_text(encoding="utf-8")))
    for tpl in ("admin.jinja2", "storefront.jinja2", "unsubscribe.jinja2"):
        found |= set(re.findall(r"_\('((?:[^'\\]|\\.)*)'\)", (root / "templates" / tpl).read_text(encoding="utf-8")))
    catalog = json.loads((root / "locales" / f"{code}.json").read_text(encoding="utf-8"))
    assert not sorted(s for s in found if s not in catalog)


# ---- review request emails -----------------------------------------------------------------------

from datetime import timedelta  # noqa: E402

from app.plugins.product_reviews.models import SCHEDULED, SENT, SKIPPED  # noqa: E402
from app.plugins.product_reviews.request_mailer import RequestMailer  # noqa: E402
from app.plugins.product_reviews.requests import OrderInfo, Recipient, RequestScheduler, RequestService  # noqa: E402


class FakeRequests:
    def __init__(self): self.rows, self.out = {}, set()
    def for_order(self, oid): return self.rows.get(oid)
    def scheduled(self, limit=100): return [r for r in self.rows.values() if r.status == SCHEDULED]
    def opted_out(self, uid): return uid in self.out
    def add(self, r): self.rows[r.order_id] = r; return r
    def commit(self): pass


class Orders:
    def __init__(self, status="shipped", products=((5, "Zafu"), (6, "Mat")), reviewed=()):
        self.status, self.products, self.reviewed = status, list(products), set(reviewed)
    def info(self, oid): return OrderInfo(oid, 1, self.status, self.products)
    def unreviewed(self, uid, ids): return [i for i in ids if i not in self.reviewed]


class Recipients:
    def __init__(self, recipient=Recipient("a@x.it", "Ann")): self._r, self.asked = recipient, []
    def recipient(self, uid, needs_consent): self.asked.append(needs_consent); return self._r


class Sender:
    def __init__(self): self.sent = []
    def send(self, recipient, products, token): self.sent.append((recipient.email, [p for p, _ in products], token))


def _requests(config=ReviewConfig(), orders=None, customers=None):
    repo, sender, now = FakeRequests(), Sender(), [NOW]
    clock = lambda: now[0]
    orders = orders or Orders()
    scheduler = RequestScheduler(repo, orders, config, clock)
    service = RequestService(repo, orders, customers or Recipients(), sender, config, clock)
    return repo, scheduler, service, sender, now


def test_shipping_schedules_one_request_after_the_delay():
    repo, scheduler, service, sender, now = _requests()
    scheduler.on_order_status_changed(order_id=9, new_status="pending")
    assert repo.rows == {}
    scheduler.on_order_status_changed(order_id=9, new_status="shipped")
    scheduler.on_order_status_changed(order_id=9, new_status="completed")  # already scheduled: no second one
    assert len(repo.rows) == 1 and repo.rows[9].due_at == NOW + timedelta(days=7) and len(repo.rows[9].token) == 48
    now[0] = NOW + timedelta(days=6); service.run()
    assert sender.sent == []
    now[0] = NOW + timedelta(days=8); assert service.run().sent == 1
    assert sender.sent[0][1] == [5, 6] and repo.rows[9].status == SENT
    service.run()
    assert len(sender.sent) == 1  # once


def test_zero_days_turns_the_emails_off():
    repo, scheduler, *_ = _requests(ReviewConfig(request_delay_days=0))
    scheduler.on_order_status_changed(order_id=9, new_status="shipped")
    assert repo.rows == {}


def test_products_already_reviewed_are_left_out_and_nothing_to_ask_means_no_email():
    repo, scheduler, service, sender, now = _requests(orders=Orders(reviewed={5}))
    scheduler.on_order_status_changed(order_id=9, new_status="shipped")
    now[0] = NOW + timedelta(days=8); service.run()
    assert sender.sent[0][1] == [6]
    repo, scheduler, service, sender, now = _requests(orders=Orders(reviewed={5, 6}))
    scheduler.on_order_status_changed(order_id=9, new_status="shipped")
    now[0] = NOW + timedelta(days=8); service.run()
    assert sender.sent == [] and repo.rows[9].status == SKIPPED


def test_a_cancelled_order_an_opt_out_or_a_non_consenting_customer_get_nothing():
    for orders, customers, out in [(Orders(status="cancelled"), None, False), (None, Recipients(recipient=None), False), (None, None, True)]:
        repo, scheduler, service, sender, now = _requests(orders=orders, customers=customers)
        scheduler.on_order_status_changed(order_id=9, new_status="shipped")
        if out: repo.out.add(1)
        now[0] = NOW + timedelta(days=8); service.run()
        assert sender.sent == [] and repo.rows[9].status == SKIPPED


def test_consent_requirement_is_passed_down_and_at_most_three_products_are_asked():
    customers = Recipients()
    repo, scheduler, service, sender, now = _requests(ReviewConfig(request_requires_consent=False), Orders(products=[(i, f"P{i}") for i in range(1, 6)]), customers)
    scheduler.on_order_status_changed(order_id=9, new_status="shipped")
    now[0] = NOW + timedelta(days=8); service.run()
    assert customers.asked == [False] and sender.sent[0][1] == [1, 2, 3]


def test_a_failing_mail_server_never_causes_a_second_attempt():
    class Boom(Sender):
        def send(self, *a): raise RuntimeError("smtp down")
    repo, scheduler, _, _, now = _requests()
    service = RequestService(repo, Orders(), Recipients(), Boom(), ReviewConfig(), lambda: now[0])
    scheduler.on_order_status_changed(order_id=9, new_status="shipped")
    now[0] = NOW + timedelta(days=8); service.run(); service.run()
    assert repo.rows[9].status == SENT


def test_request_email_escapes_text_and_links_each_product_and_the_opt_out():
    mailer = RequestMailer(lambda m: None, lambda **kw: SimpleNamespace(**kw), "https://shop.test/", "Zen <Shop>")
    message = mailer.build(Recipient("a@x.it", "<b>Ann</b>"), [(5, "Zafu <x>"), (6, "Mat")], "t" * 48)
    assert "&lt;b&gt;Ann" in message.body_html and "Zafu &lt;x&gt;" in message.body_html and "<b>Ann" not in message.body_html
    assert "https://shop.test/catalog/5#zenshop-reviews" in message.body_html and "https://shop.test/catalog/6#zenshop-reviews" in message.body_text
    assert f"/api/v1/plugins/product_reviews/unsubscribe/{'t' * 48}" in message.body_html and message.to == "a@x.it"


def test_request_settings_are_bounded():
    assert ReviewConfig.from_settings({"product_reviews_request_delay_days": "999"}).request_delay_days == 60
    assert ReviewConfig.from_settings({"product_reviews_request_delay_days": "x"}).request_delay_days == 7
    assert ReviewConfig.from_settings({}).request_requires_consent is True
