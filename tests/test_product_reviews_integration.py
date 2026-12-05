"""The plugin through the real application."""

import pytest

from datetime import timedelta

from app.core.utils import utc_now
from app.db.models import OrderItemORM, OrderORM, UserORM
from app.plugins.product_reviews import core_adapter, runtime
from app.plugins.product_reviews.models import ReviewOptOutORM, ReviewRequestORM
from tests.conftest import admin_headers, client, customer_headers, db_session, registered_customer, setup_test_db, test_product  # noqa: F401

BASE = "/api/v1/plugins/product_reviews"
BODY = "Soft, well made and arrived quickly."


def _verified(db_session):
    user = db_session.query(UserORM).filter(UserORM.email == "luigi@zenshop.com").one()
    from app.core.utils import utc_now
    user.email_verified_at = utc_now()
    db_session.query(OrderORM).filter(OrderORM.user_id == user.id).update({"status": "cancelled"})
    db_session.commit()
    return user


def _bought(db_session, user, product, status="shipped"):
    order = OrderORM(order_number=f"T-{status}-{product.id}", user_id=user.id, status=status, total_amount=10.0)
    db_session.add(order)
    db_session.flush()
    db_session.add(OrderItemORM(order_id=order.id, product_id=product.id, product_name=product.name, unit_price=10.0, quantity=1))
    db_session.commit()
    return order


def test_the_whole_review_life(client, customer_headers, admin_headers, test_product, db_session):
    user = _verified(db_session)
    url = f"{BASE}/products/{test_product.id}/reviews"
    assert client.get(url).json()["summary"]["count"] == 0
    assert client.get(f"{url}/eligibility", headers=customer_headers).json()["reason"] == "purchase_required"
    assert client.post(url, headers=customer_headers, json={"rating": 5, "body": BODY}).status_code == 403

    _bought(db_session, user, test_product)
    assert client.get(f"{url}/eligibility", headers=customer_headers).json()["can_review"] is True
    created = client.post(url, headers=customer_headers, json={"rating": 5, "title": "Lovely", "body": BODY})
    assert created.status_code == 201 and created.json()["status"] == "PENDING"
    assert client.get(url).json()["reviews"] == []  # not public before approval
    assert client.post(url, headers=customer_headers, json={"rating": 4, "body": BODY}).status_code == 409

    queue = client.get(f"{BASE}/admin/reviews?status=PENDING", headers=admin_headers).json()
    assert queue["counts"] == {"PENDING": 1} and queue["reviews"][0]["product"] == test_product.name
    review_id = queue["reviews"][0]["id"]
    assert client.post(f"{BASE}/admin/reviews/{review_id}/status", headers=admin_headers, json={"status": "APPROVED"}).status_code == 200

    public = client.get(url).json()
    assert public["summary"]["count"] == 1 and public["summary"]["average"] == 5.0
    assert public["reviews"][0]["verified"] is True and public["reviews"][0]["author"].startswith("Luigi")
    assert "user_id" not in public["reviews"][0]

    assert client.delete(f"{BASE}/reviews/{review_id}", headers=customer_headers).json() == {"deleted": True}
    assert client.get(url).json()["summary"]["count"] == 0


def test_only_shipped_orders_count_as_a_purchase(client, customer_headers, test_product, db_session):
    user = _verified(db_session)
    _bought(db_session, user, test_product, status="pending")
    assert client.get(f"{BASE}/products/{test_product.id}/reviews/eligibility", headers=customer_headers).json()["reason"] == "purchase_required"


def test_guests_and_unverified_customers_cannot_write(client, customer_headers, test_product, db_session):
    url = f"{BASE}/products/{test_product.id}/reviews"
    assert client.post(url, json={"rating": 5, "body": BODY}).status_code in (401, 403)
    assert client.get(f"{url}/eligibility").status_code in (401, 403)
    user = db_session.query(UserORM).filter(UserORM.email == "luigi@zenshop.com").one()
    user.email_verified_at = None
    db_session.commit()
    _bought(db_session, user, test_product)
    assert client.post(url, headers=customer_headers, json={"rating": 5, "body": BODY}).status_code == 403


def test_input_is_validated(client, customer_headers, test_product, db_session):
    user = _verified(db_session)
    _bought(db_session, user, test_product)
    url = f"{BASE}/products/{test_product.id}/reviews"
    assert client.post(url, headers=customer_headers, json={"rating": 9, "body": BODY}).status_code == 422
    assert client.post(url, headers=customer_headers, json={"rating": 5, "body": "short"}).status_code == 422
    assert client.get(f"{BASE}/products/99999/reviews/eligibility", headers=customer_headers).status_code == 404


def test_moderation_is_staff_only(client, customer_headers):
    assert client.get(f"{BASE}/admin/reviews").status_code in (401, 403)
    assert client.get(f"{BASE}/admin/reviews", headers=customer_headers).status_code == 403
    assert client.post(f"{BASE}/admin/reviews/1/status", headers=customer_headers, json={"status": "APPROVED"}).status_code == 403
    assert client.delete(f"{BASE}/admin/reviews/1", headers=customer_headers).status_code == 403


def test_the_product_page_loads_the_reviews_panel(client, test_product):
    page = client.get(f"/catalog/{test_product.id}")
    assert page.status_code == 200
    assert "zenshop-reviews" in page.text and f"/api/v1/plugins/product_reviews/products/{test_product.id}/reviews" in page.text
    assert "zenshop-reviews" not in client.get("/").text  # only on product pages


@pytest.fixture
def outbox(monkeypatch):
    sent = []
    real = core_adapter.mailer_for

    def capture(session):
        mailer = real(session)
        mailer._deliver = sent.append
        return mailer

    monkeypatch.setattr(core_adapter, "mailer_for", capture)
    return sent


def _consenting(db_session, consent=True):
    user = _verified(db_session)
    user.newsletter_opt_in, user.is_active = consent, True
    db_session.commit()
    return user


def _due(db_session, order_id):
    db_session.query(ReviewRequestORM).filter_by(order_id=order_id).update({"due_at": utc_now() - timedelta(hours=1)})
    db_session.query(OrderORM).filter_by(id=order_id).update({"status": "shipped"})  # what the core did when the event fired
    db_session.commit()


def test_shipping_an_order_leads_to_one_review_request_email(client, test_product, db_session, outbox):
    user = _consenting(db_session)
    order = _bought(db_session, user, test_product, status="processing")
    runtime.on_order_status_changed(order_id=order.id, new_status="shipped")
    runtime.on_order_status_changed(order_id=order.id, new_status="completed")
    assert db_session.query(ReviewRequestORM).filter_by(order_id=order.id).count() == 1
    assert runtime.send_due_requests().sent == 0  # not due yet
    _due(db_session, order.id)
    assert runtime.send_due_requests().sent == 1
    assert len(outbox) == 1 and outbox[0].to == user.email
    assert f"/catalog/{test_product.id}#zenshop-reviews" in outbox[0].body_html and "/product_reviews/unsubscribe/" in outbox[0].body_html
    assert runtime.send_due_requests().sent == 0


def test_no_marketing_consent_no_request_unless_the_store_allows_it(client, test_product, db_session, outbox):
    user = _consenting(db_session, consent=False)
    order = _bought(db_session, user, test_product, status="processing")
    runtime.on_order_status_changed(order_id=order.id, new_status="shipped")
    _due(db_session, order.id)
    assert runtime.send_due_requests().sent == 0 and outbox == []


def test_unsubscribe_needs_a_post_and_stops_every_future_request(client, test_product, db_session, outbox):
    user = _consenting(db_session)
    order = _bought(db_session, user, test_product, status="processing")
    runtime.on_order_status_changed(order_id=order.id, new_status="shipped")
    token = db_session.query(ReviewRequestORM).filter_by(order_id=order.id).one().token
    url = f"{BASE}/unsubscribe/{token}"
    page = client.get(url)
    assert page.status_code == 200 and 'name="referrer" content="no-referrer"' in page.text
    assert db_session.query(ReviewOptOutORM).count() == 0  # a GET changes nothing
    assert client.post(url).status_code == 200 and db_session.query(ReviewOptOutORM).count() == 1
    _due(db_session, order.id)
    assert runtime.send_due_requests().sent == 0 and outbox == []
    assert client.get(f"{BASE}/unsubscribe/{'0' * 48}").status_code == 404 and client.post(f"{BASE}/unsubscribe/bad").status_code == 404


def test_request_admin_endpoints_are_staff_only(client, customer_headers, admin_headers):
    assert client.post(f"{BASE}/admin/requests/run", headers=customer_headers).status_code == 403
    assert client.get(f"{BASE}/admin/requests", headers=customer_headers).status_code == 403
    assert client.get(f"{BASE}/admin/requests", headers=admin_headers).status_code == 200


def test_stars_replies_and_helpful_votes_end_to_end(client, customer_headers, admin_headers, test_product, db_session):
    from app.core.security import create_access_token  # noqa: F401  (documents that the voter is a second customer)
    user = _verified(db_session)
    _bought(db_session, user, test_product)
    url = f"{BASE}/products/{test_product.id}/reviews"
    assert client.get(f"{BASE}/ratings?ids={test_product.id}").json() == {}
    review_id = None
    client.post(url, headers=customer_headers, json={"rating": 4, "body": BODY})
    review_id = client.get(f"{BASE}/admin/reviews?status=PENDING", headers=admin_headers).json()["reviews"][0]["id"]
    assert client.get(f"{BASE}/ratings?ids={test_product.id}").json() == {}  # pending reviews show no stars
    client.post(f"{BASE}/admin/reviews/{review_id}/status", headers=admin_headers, json={"status": "APPROVED"})
    assert client.get(f"{BASE}/ratings?ids={test_product.id},abc,-3,{test_product.id}").json() == {str(test_product.id): {"average": 4.0, "count": 1}}

    assert client.put(f"{BASE}/admin/reviews/{review_id}/reply", headers=customer_headers, json={"body": "Thanks!"}).status_code == 403
    assert client.put(f"{BASE}/admin/reviews/{review_id}/reply", headers=admin_headers, json={"body": "Thank you, enjoy it!"}).status_code == 200
    public = client.get(url).json()["reviews"][0]
    assert public["reply"]["body"] == "Thank you, enjoy it!" and public["helpful"] == 0

    assert client.post(f"{BASE}/reviews/{review_id}/helpful").status_code == 401  # guests cannot vote
    assert client.post(f"{BASE}/reviews/{review_id}/helpful", headers=customer_headers).status_code == 409  # own review
    assert client.delete(f"{BASE}/admin/reviews/{review_id}/reply", headers=admin_headers).json() == {"deleted": True}
    assert client.get(url).json()["reviews"][0]["reply"] is None


def test_the_cards_script_is_part_of_every_storefront_page(client, test_product):
    page = client.get("/catalog").text
    assert "zenshopCardRatings" in page and "data-product-card-extras" in page
